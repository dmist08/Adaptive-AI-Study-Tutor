# The RAG pipeline

This document explains how the tutor turns 38 textbooks into page-cited answers: what happens offline
when the books are indexed, and what happens online for every question. File paths are relative to the
repository root.

- [Design principles](#design-principles)
- [Part 1: Offline indexing](#part-1-offline-indexing)
- [Part 2: The question graph (LangGraph)](#part-2-the-question-graph-langgraph)
- [Part 3: Models and fallbacks](#part-3-models-and-fallbacks)
- [Part 4: From graph result to the student](#part-4-from-graph-result-to-the-student)
- [Part 5: Evaluation](#part-5-evaluation)
- [Decisions and what was left out](#decisions-and-what-was-left-out)

## Design principles

1. **Answer only from the textbooks.** Every answer carries `[n]` markers that point to retrieved pages.
   An answer that the sources do not support is retried once and then replaced by a refusal.
2. **A fixed graph, not a free agent.** The path is always the same four nodes in the same order.
   The tutor modes (hint, quiz, check my answer) are branches inside one node, not tools an agent may pick.
   A fixed path is predictable, cheap and easy to measure.
3. **Two languages and a mix of both.** Students write in English, in Gujarati script, or in *Gujlish*
   (Gujarati typed in Latin letters, such as "photosynthesis ma chlorophyll nu kaam shu che?").
   The pipeline handles all three with no translation library and no extra model call.
4. **Few LLM calls.** A plain English question costs two calls: the answer and the grounding judge.
5. **Every change is measured.** The evaluation suite in `eval/` is run before and after each change.

## Part 1: Offline indexing

```mermaid
flowchart LR
    M[sources.yaml<br/>38 books] --> P[Read each PDF page]
    P --> C{Script check:<br/>real Unicode text<br/>in the book's language?}
    C -- yes --> T[Use the text layer]
    C -- no --> O[OCR with Surya<br/>on a Modal L4 GPU]
    T --> S[Split into chunks<br/>400 e5 tokens, overlap 50]
    O --> S
    S --> E[Embed with<br/>multilingual-e5-small]
    E --> DB[(Neon Postgres<br/>pgvector + full-text)]
```

### 1.1 The book manifest

`sources.yaml` lists every indexed book with its `id`, file path, `standard` (9–12), `subject`
(`maths`, `science`, `social_science`, `physics`, `chemistry`, `biology`), `medium` (`en` or `gu`),
`part`, the PDF's `sha256` and an optional `official_url`. Book metadata comes from this file, never from
file names, because the original file names are inconsistent. The PDFs themselves are copyrighted and are
not part of this repository.

### 1.2 Text layer or OCR: the per-page script check

Many "digital" PDFs have a text layer that is unreadable. All Gujarati books use legacy, non-Unicode fonts,
and the English maths books use custom font encodings. So each page is checked
(`backend/app/ingest/pdf_extractor.py`, `page_text_ok`):

| Medium | The text layer is used when |
|---|---|
| Gujarati | at least 50% of its letters are in the Gujarati Unicode block (U+0A80–U+0AFF) |
| English | it contains at least 5 common English words, and they make up at least 8% of its words |

Pages that fail go to OCR. Of 7,852 pages, 1,808 had a usable text layer and 6,044 needed OCR.

### 1.3 OCR on Modal

`modal/ingest.py` runs [Surya](https://github.com/VikParuchuri/surya) 0.17.1 on L4 GPUs. It renders
pages at 200 dpi, works in batches of 50 pages, and runs up to six workers at once. It reads only pages that have no chunks yet, so a stopped run
resumes where it left off. Surya was chosen by measured character error rate (CER) on sample pages:

| Engine | English CER | Gujarati CER | Seconds per page |
|---|---:|---:|---:|
| Tesseract `eng` / `guj+eng` | 0.151 | 0.0117 | 2.84 / 1.26 |
| **Surya 0.17.1** | 0.181 | **0.0004** | 3.91 / 3.17 |
| EasyOCR 1.7.2 | 0.153 | no Gujarati model | 3.98 |

English scores are dominated by formula pages, where every engine scores 0.14–0.73 because the reading order
differs from the text layer. On prose pages all engines are near 1%. On scanned Gujarati pages Surya is close to perfect
and writes mathematics as LaTeX. The benchmark code is in `modal/ocr_bench.py`.

### 1.4 Chunking

`backend/app/ingest/chunker.py` uses LangChain's `RecursiveCharacterTextSplitter`. Its length function
counts **e5 tokens**, not characters:

- chunk size 400 tokens, overlap 50 tokens;
- separators tried in order: paragraph, line, sentence (`. `), `; `, `, `, word, character.

e5 reads at most 512 tokens. A character-based limit would cut Gujarati badly, because Gujarati needs far more
tokens per character than English. Measured with prefix and special tokens, 100% of chunks fit in 512 tokens
(English p95 402, Gujarati p95 398). Each chunk keeps its book and **page number**, which later become the citation.

### 1.5 Embeddings

`backend/app/retrieval/embeddings.py` runs `intfloat/multilingual-e5-small` (384 dimensions), quantised to
int8 and run with ONNX Runtime. The tokenizer is `sentencepiece`. This keeps PyTorch out of the web server: the
whole backend stays under Render's 512 MB limit (437 MB peak measured). e5 needs prefixes. Chunks are embedded
as `passage: <text>` and questions as `query: <text>`.

### 1.6 Storage

`backend/app/schema.sql` (idempotent, applied at startup):

| Table | Holds | Indexes |
|---|---|---|
| `documents` | one row per book from `sources.yaml` | primary key |
| `chunks` | `document_id`, `page`, `text`, `embedding vector(384)`, generated `tsv tsvector('simple')` | HNSW (cosine) on `embedding`, GIN on `tsv`, `(document_id, page)` |

The full-text column uses the `simple` configuration (no stemming), because Postgres has no Gujarati stemmer
and one configuration must serve both scripts. Ingestion is idempotent per book: an unchanged `sha256` is
skipped, and a changed book has its chunks replaced. The current index has 38 books, 7,815 of 7,852 pages,
and 19,404 chunks. The 37 missing pages are blank front matter.

Run it locally for books with a text layer (`python -m app.ingest.run --all` from `backend/`), or on Modal
for OCR (commands at the top of `modal/ingest.py`).

## Part 2: The question graph (LangGraph)

```mermaid
flowchart TD
    Q([question + last 10 messages<br/>+ mode + standard]) --> R[rewrite_and_route]
    R --> RT[retrieve]
    RT -- no chunks --> REF([refusal])
    RT -- chunks --> G[generate<br/>answer / hint / quiz / check_answer]
    G --> H[check_hallucination]
    H -- grounded --> OUT([answer + citations])
    H -- not grounded,<br/>first time --> G
    H -- not grounded,<br/>second time --> REF
```

The graph is built in `backend/app/graph/rag_graph.py`, the nodes live in `backend/app/graph/nodes.py`, and
the prompts are in `backend/app/chains/prompts.py`. All nodes are `async` and the graph runs with
`astream(..., stream_mode="updates")` so the time spent in each node is logged.

### 2.1 The state

Every node reads and returns parts of one `GraphState` (`backend/app/graph/state.py`):

| Group | Fields |
|---|---|
| Input | `question`, `chat_history` (LangChain messages), `scope` (`standard` from Settings), `mode` |
| Query | `rewritten_query`, `language` (`en`, `gu`, `gujlish`), `query_en`, `query_gu`, `subject`, `filters` |
| Retrieval | `documents` (LangChain `Document`s), `standard_fallback` |
| Output | `generation`, `citations`, `quiz`, `verdict` |
| Control | `is_grounded`, `refused`, `retry_count`, `grounding_feedback` |

### 2.2 Node 1: `rewrite_and_route`

One **structured** LLM call (Pydantic schema `QueryAnalysis`, through `with_structured_output`) does four
jobs at once:

1. rewrites a follow-up into a standalone question, using the chat history ("and its function?" becomes
   "What is the function of chlorophyll?");
2. detects the language: `en`, `gu` or `gujlish`;
3. for Gujlish, returns the question twice: in English (`query_en`) and in Gujarati script (`query_gu`);
4. extracts the `standards` and `subjects` the question names.

**Skipping the call.** A plain English, first-turn question in answer or hint mode needs none of this, so
`_needs_rewrite_and_route` skips the LLM. The call runs only when the mode is quiz or check_answer, when there
is chat history, when the question contains Gujarati script, or when it contains a Gujlish marker word
(`che`, `shu`, `ma`, `nu`, `kem`, ...). This removed one LLM call from most English questions.

**Language rules that do not trust the model.** If the question contains any character in U+0A80–U+0AFF, the
language is `gu`, whatever the model says. A Latin-only question that the model labels `gu` becomes `gujlish`.

**Filters.** `_apply_scope_overrides` turns the analysis into retrieval filters:

- the standard chosen in Settings overrides the model's guess;
- the medium follows the language (`gu` questions search Gujarati books, `en` questions search English books);
- subjects are normalised to the books that exist: Std 9–10 have one `science` book, so `physics` maps to
  `science`; Std 11–12 have no `science` book, so that subject is dropped.

### 2.3 Node 2: `retrieve` (hybrid search)

```mermaid
flowchart LR
    Q[query] --> V["Vector search<br/>e5 'query:' embedding<br/>pgvector cosine, top 10"]
    Q --> SW[strip EN + GU<br/>stopwords] --> T["Full-text search<br/>OR of terms, ts_rank_cd<br/>top 10"]
    V --> F[Reciprocal Rank Fusion<br/>k = 60]
    T --> F
    F --> K[top 5 chunks]
```

`HybridRetriever` (`backend/app/chains/retriever.py`) is a LangChain `BaseRetriever`, so the node calls
`ainvoke(query)`. Under it, `backend/app/retrieval/hybrid.py` and `search.py` run two searches **in
parallel** (`asyncio.gather`) over the filtered books:

**Vector search** finds chunks with the same meaning. The query is embedded as `query: <text>` and ranked
by cosine distance (`<=>`) on the HNSW index. With pgvector 0.8, `SET LOCAL hnsw.iterative_scan = relaxed_order`
keeps scanning the index until enough rows pass the book filters, so a narrow filter still returns 10 rows.

**Full-text search** finds chunks with the same exact words: formulas, named activities ("Activity 1.1"),
technical terms. Two details matter:

- English and Gujarati **stopwords are removed first**. Without this, `the`, `is`, `છે` and `માં` matched
  almost every chunk and keyword search alone found the right page only 32% of the time.
- `websearch_to_tsquery` joins all words with AND, and a full question rarely matches every word. The query
  is rewritten to **OR** the terms, and `ts_rank_cd` ranks chunks that contain more of them, closer together,
  higher.

**Reciprocal Rank Fusion (RRF)** merges the two ranked lists without comparing their incompatible scores:

```
score(chunk) = Σ over both lists  1 / (60 + rank)
```

A chunk found by both searches beats a chunk found by one. The five best chunks go to the next node.

**The filter ladder.** If the filtered search finds nothing, the filters are relaxed step by step. Subject
is dropped first, then medium, and the standard last. A standard picked in Settings is kept until the last
step. When the answer had to come from another standard, `standard_fallback` is set and the answer says so.

**Gujlish searches twice.** Romanised Gujarati matches neither the English nor the Gujarati text in the
index. So a Gujlish question searches English books with `query_en` and Gujarati books with `query_gu`, at the
same time, and the two result lists are merged by RRF score into the top 5.

If no chunk is found at all, the graph ends with a refusal in the student's language.

**Why hybrid.** The retrieval-only ablation on 136 questions (100 golden questions, 5 exact-term questions and 31 Gujlish questions):

| Retrieval | Right page in top 5 | Right book in top 5 | MRR | p50 latency |
|---|---:|---:|---:|---:|
| Hybrid before stopword stripping | 85.7% | 92.9% | 0.671 | 651 ms |
| Vector only | 87.5% | 92.9% | 0.697 | 401 ms |
| Full-text only, raw | 32.1% | 45.5% | 0.211 | 651 ms |
| Full-text only, stopwords stripped | 68.8% | 77.7% | 0.515 | 465 ms |
| **Hybrid, stopwords stripped (used)** | **92.0%** | **95.5%** | **0.742** | **416 ms** |

By language the final setup reaches 96.1% (English), 94.1% (Gujarati) and 81.5% (Gujlish). Exact-term
questions rose from 60% to 80%. MRR (mean reciprocal rank) is the average of 1 / rank of the first correct
page.

### 2.4 Node 3: `generate` (four modes)

The five chunks are numbered `[1]`…`[5]` and put into the prompt with their book and page. The same numbers
become the citations shown under the answer. The prompt also gets a language instruction (English,
Gujarati, or Gujlish with English technical terms), a note when the answer came from another standard,
and, on a retry, the grounding judge's reason.

| Mode | Prompt | Output | What the student gets |
|---|---|---|---|
| `answer` | `rag_prompt` | text with `[n]` markers | an explanation from the textbook |
| `hint` | `hint_prompt` | text with `[n]` markers | a guiding question and the relevant fact, without the final answer |
| `quiz` | `quiz_prompt` | structured `QuizOutput` | 3–5 MCQ or short-answer questions, each with an answer, explanation and citation |
| `check_answer` | `check_answer_prompt` | structured `AnswerCheckOutput` | a verdict (`correct`, `partially_correct`, `incorrect`) and an explanation |

If none of the chunks contains the answer, the model replies `REFUSE` (or sets `can_answer=false` for the
structured modes), and the node returns the refusal message. Quiz output is normalised: the correct choice is
checked against the options, citations are mapped to real chunks, and the standard and subject are attached
so the score can be saved as a weak topic.

### 2.5 Node 4: `check_hallucination` (grounding check)

The check runs in two steps, cheap first:

1. **Citation check, no LLM.** An answer, hint or check without a single valid `[n]` marker is not
   grounded. A quiz with no questions is not grounded.
2. **LLM judge.** A structured call (`GroundingCheckResult`: `is_grounded`, `reason`) compares the full text of
   the five chunks with the generated output. A per-mode note tells the judge what is allowed: a hint may hide
   the final answer, and a quiz is checked question by question.

If the output is not grounded, the graph goes back to `generate` once with the judge's reason as feedback. If
the second draft also fails, the student gets a refusal instead of an unsupported answer.

A separate LLM node that graded each chunk before generation was removed in Phase 4. It cost one call per
question, and the grounding check already catches answers built on irrelevant chunks.

**LLM calls per question:** 1 (judge) + 1 (answer) + 1 if the rewrite call runs + 2 more on a retry.
The last measured average was 2.73.

## Part 3: Models and fallbacks

`backend/app/chains/llm.py` builds two kinds of model:

| Factory | Used by | Primary | Fallback |
|---|---|---|---|
| `get_structured_llm` | rewrite_and_route, grounding judge | gpt-oss-20b on Modal (vLLM) | gpt-oss-20b on Groq |
| `get_llm` | generate | gpt-oss-120b on Groq, or gpt-oss-20b on Modal when `MODAL_LLM_FOR_ANSWERS=1` | the other one |

- **Modal** serves pinned gpt-oss-20b weights with vLLM on one L40S GPU (`modal/serve.py`). It exposes an
  OpenAI-compatible API, so LangChain's `ChatOpenAI` talks to it. It scales to zero when idle, which saves
  money but costs a cold start of about 2–3 minutes. When a signed-in student opens the chat, the frontend
  calls `POST /api/warmup`, and the backend pings Modal's `/health` at most once every 240 seconds.
- **Groq** is the fallback, through LangChain's `with_fallbacks`. Structured output needs care here: the schema
  must be bound to each provider *before* the fallback is attached. `_ChatWithFallbacks` does exactly that, so a
  fallback answer is still parsed into the same Pydantic model.

## Part 4: From graph result to the student

`backend/app/chat/service.py` runs one question:

1. check the daily message limit (50 per student per IST day);
2. save the student's message;
3. load the last 10 messages of the chat as history, excluding the message just saved;
4. name the chat from its first question;
5. run the graph;
6. **save the answer before sending it**, so it survives a closed tab, together with its mode, quiz and verdict;
7. send it over Server-Sent Events in four-word pieces, then a `done` event with citations, quiz, verdict and
   the message id.

The answer is generated in full, checked, and only then streamed. Real token streaming would show words to the
student before the grounding check could reject them.

## Part 5: Evaluation

`eval/run.py` sends questions through the same graph and writes `eval/results/<name>.json`.

| Dataset | Size | Contents |
|---|---:|---|
| `eval/golden.jsonl` | 105 | English and Gujarati questions across Std 9–12, each with the expected book and pages, including questions the tutor must refuse and 5 exact-term questions |
| `eval/gujlish.jsonl` | 31 | Gujlish questions, each paired with its English or Gujarati source question |
| `eval/modes.jsonl` | 19 | hint, quiz and check-my-answer cases with pass rules |

| Metric | Meaning |
|---|---|
| Recall@5 | the expected page is among the five retrieved chunks |
| Book@5 | the expected book is among them |
| Faithfulness | share of the answer's claims that an LLM judge finds supported by the cited chunks |
| Citation accuracy | the answer has valid `[n]` markers and at least one citation from the expected book and page |
| Refusal accuracy | the tutor refuses exactly the questions it must refuse |
| p50 / p95 latency, LLM calls per question | cost and speed |

Results on the same seeded 30-question subset, with gpt-oss-20b on Modal:

| Run | Recall@5 | Book@5 | Faithfulness | Citation acc. | Refusal acc. | p50 | LLM calls |
|---|---:|---:|---:|---:|---:|---:|---:|
| Baseline (before Phase 3) | 68.0% | 76.0% | 80.7% | 61.9% | 86.7% | 23.7 s | 4.60 |
| Phase 4 | 84.0% | 84.0% | 88.0% | 100.0% | 66.7% | 25.4 s | 3.93 |
| Phase 4e (current graph) | 84.0% | 96.0% | 96.8% | 90.0% | 83.3% | 10.3 s | 2.73 |

The mode cases went from 0 of 19 passing at baseline to 15 of 19 in Phase 4e: check 9 of 10, quiz 3 of 4 and hint 3 of 5.

```bash
# full run (needs backend/.env)
python eval/run.py --name my-run --include-modes
# the same seeded 30-question subset used above
python eval/run.py --name my-run --subset 30 --seed 42 --include-modes
# retrieval only: no generation, no judge, no LLM cost for English
python eval/run.py --name my-run --retrieval-only --retrieval-mode hybrid
```

## Decisions and what was left out

| Choice | Reason |
|---|---|
| Postgres + pgvector on Neon for vectors, full-text, users and chats | Render's free disk is wiped on every deploy; one managed database replaces Chroma, a BM25 pickle and SQLite |
| No cross-encoder reranker | the small rerankers available are English-only; RRF plus the grounding judge work for both languages |
| No tool-calling agent, checkpointer or history summarisation | a fixed path is easier to ground and to evaluate; the last 10 messages are enough for students |
| Gujlish inside the existing rewrite call | Latin script cannot tell English from Gujlish, and no transliteration library is needed |
| `simple` full-text configuration | Postgres has no Gujarati stemmer, and one configuration must serve both scripts |
| Grounding judge on the 20B model | it is a yes/no check, and the smaller model is fast and cheap enough |
