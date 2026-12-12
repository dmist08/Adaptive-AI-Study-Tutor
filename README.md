# Adaptive AI Study Tutor

A retrieval-augmented tutor for Gujarat Board (GSEB) students in Std 9–12. It answers **only from the
official textbooks**, cites the **page** every fact comes from, and works in **English, Gujarati and Gujlish**
(Gujarati typed in Latin letters). Besides answering, it can give a hint instead of the answer, quiz the student,
check a written answer, and track weak topics.

Built with **LangGraph + LangChain**, hybrid retrieval on **Postgres + pgvector**, multilingual **e5**
embeddings, **gpt-oss** models on **Modal (vLLM)** and **Groq**, and an evaluation suite that measures
every change.

## Results

Measured on the evaluation suite in [`eval/`](eval/). The full method is in [docs/rag-pipeline.md](docs/rag-pipeline.md#part-5-evaluation).

**Retrieval** (136 questions, the right page among the top 5 chunks):

| Retrieval | Recall@5 | MRR | p50 |
|---|---:|---:|---:|
| Keyword search only | 32.1% | 0.211 | 651 ms |
| Vector search only | 87.5% | 0.697 | 401 ms |
| **Hybrid, with stopword stripping** | **92.0%** | **0.742** | **416 ms** |

By language: English 96.1%, Gujarati 94.1%, Gujlish 81.5%.

**End to end** (same seeded 30 questions, gpt-oss-20b on Modal):

| Run | Recall@5 | Faithfulness | Citation acc. | Refusal acc. | p50 latency | LLM calls / question |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 68.0% | 80.7% | 61.9% | 86.7% | 23.7 s | 4.60 |
| **Current** | **84.0%** | **96.8%** | **90.0%** | **83.3%** | **10.3 s** | **2.73** |

Tutor modes (19 cases): 0 of 19 passing at baseline, 15 of 19 now.

## Architecture

```mermaid
flowchart LR
    subgraph Offline["Offline indexing (once per book)"]
        Y[sources.yaml] --> X[Text layer<br/>or Surya OCR on Modal GPU]
        X --> CH[400-token chunks] --> EM[e5 embeddings]
    end
    EM --> DB[(Neon Postgres<br/>pgvector + full-text)]

    subgraph Online["Per question"]
        UI[React app] -->|SSE| API[FastAPI]
        API --> G[LangGraph pipeline]
        G <--> DB
        G <--> LLM[gpt-oss-20b on Modal vLLM<br/>Groq fallback]
    end
    API <--> DB
```

The backend is one Docker image on Render (Singapore), next to the Neon database in the same region. Firebase
handles sign-in.

## The RAG pipeline

```mermaid
flowchart TD
    Q([question]) --> R[rewrite_and_route<br/>1 structured LLM call, skipped for plain English]
    R --> RT[retrieve<br/>vector + full-text, fused by RRF]
    RT -- nothing found --> REF([refuse])
    RT --> G[generate<br/>answer / hint / quiz / check_answer]
    G --> H[check_hallucination<br/>citation check + LLM judge]
    H -- grounded --> OUT([answer with page citations])
    H -- not grounded --> G
    H -- still not grounded --> REF
```

| Step | What it does |
|---|---|
| **rewrite_and_route** | Turns a follow-up into a standalone question, detects English / Gujarati / Gujlish, writes Gujlish in both English and Gujarati script, and picks the standard and subject. One Pydantic-structured call. |
| **retrieve** | Runs pgvector cosine search and Postgres full-text search in parallel, strips English and Gujarati stopwords, and fuses both lists with Reciprocal Rank Fusion into 5 chunks. Relaxes filters step by step if nothing matches. |
| **generate** | Numbers the chunks `[1]`–`[5]` and writes in the student's language. Answer and hint return text; quiz and check-answer return Pydantic objects. |
| **check_hallucination** | Rejects output with no valid citation, then asks an LLM judge whether every claim is supported. Retries once with the judge's reason, then refuses. |

Every step is explained, with the reasons behind it, in **[docs/rag-pipeline.md](docs/rag-pipeline.md)**:
OCR choice, chunking in e5 tokens, the filter ladder, Gujlish dual retrieval, model fallbacks and the
evaluation method.

## Tech stack

| Layer | Tools |
|---|---|
| Orchestration | LangGraph (async `StateGraph`), LangChain (prompts, retriever, structured output, fallbacks) |
| Retrieval | Postgres 18 + pgvector 0.8 (HNSW) on Neon, `tsvector` full-text, Reciprocal Rank Fusion |
| Embeddings | `multilingual-e5-small`, int8 ONNX Runtime + sentencepiece (no PyTorch in the server) |
| LLMs | gpt-oss-20b on Modal with vLLM (OpenAI-compatible), gpt-oss-120b / 20b on Groq |
| OCR | Surya 0.17.1 on Modal L4 GPUs |
| API | FastAPI, Server-Sent Events, psycopg 3 async pool |
| Frontend | React 18, Vite, KaTeX for maths |
| Auth / deploy | Firebase Auth, Docker, Render, GitHub Actions |

## Repository layout

```
backend/     FastAPI app, LangGraph pipeline, retrieval, ingestion   → backend/README.md
frontend/    React chat app                                          → frontend/README.md
eval/        evaluation datasets, runner and saved results
modal/       GPU jobs: OCR ingestion, OCR benchmark, vLLM model server
docs/        rag-pipeline.md: the RAG pipeline in detail
sources.yaml manifest of the 38 indexed textbooks
Dockerfile   one image: builds the frontend, serves it from FastAPI
render.yaml  Render blueprint
```

## Quick start

You need Python 3.11, Node 20, a Neon (or any Postgres with pgvector) database, a Groq API key and a
Firebase project.

```bash
# backend: see backend/README.md for environment variables and ingestion
cd backend
python -m venv .venv && .venv/Scripts/activate      # Windows; use .venv/bin/activate elsewhere
pip install -r requirements.txt
cp .env.example .env                                 # fill in the values
uvicorn app.main:app --port 8000 --reload

# frontend, in a second terminal
cd frontend
npm ci
cp .env.example .env                                 # Firebase web config
npm run dev                                          # http://localhost:5174, proxies /api to :8000
```

The textbooks are copyrighted by the board and are **not included**. Download the PDFs listed in
`sources.yaml` from the official textbook portal into `backend/seed_data/pdfs/`, then index them (see
[backend/README.md](backend/README.md#indexing-the-textbooks)).

## Tests and CI

```bash
python -m ruff check backend eval modal
cd backend && python -m pytest tests -q        # mocked, no keys needed
python -m pytest eval/test_run.py -q           # from the repository root
cd frontend && npm test && npm run build
```

GitHub Actions runs ruff and both test suites on every push.

## Limitations

- **Cold starts.** The Modal model scales to zero; the first question after about 5 idle minutes can wait
  2–3 minutes. Opening the chat sends a warm-up request to shorten this.
- **Free quotas.** Each student gets 50 questions per day, and Groq's free tier caps daily tokens.
- **Gujlish retrieval** is weaker than English or Gujarati (81.5% vs 96.1% and 94.1% recall@5).
- **Typed quiz answers** are graded by key-word match, not meaning.

## License

MIT, see [LICENSE](LICENSE). The textbooks remain the property of the Gujarat State Board of School Textbooks.
