# Adaptive AI Study Tutor

An AI tutor for **Gujarat Board (GSEB) students, Std 9–12, in English and Gujarati medium**.
It answers only from the official textbooks, cites the exact page, and goes beyond Q&A:
it can give **hints instead of answers**, **quiz you**, **check your answers**, and **track your weak topics**.


## Features

| Feature | Status |
|---|---|
| Answers grounded in textbooks, with page citations | ✅ working |
| Hybrid retrieval (vector + keyword, Reciprocal Rank Fusion) | ✅ working |
| Refuses when the textbooks don't contain the answer | ✅ working, being hardened |
| Multi-turn conversation | ✅ working |
| **English + Gujarati**: ask in either language, get answers in that language | 🔨 planned |
| **OCR pipeline for scanned textbooks** (~4,200 pages) on Modal GPUs | 🔨 planned |
| **Tutor modes**: Answer · Hint · Quiz · Check my answer | 🔨 planned |
| **Weak-topic tracking** from quiz results | 🔨 planned |
| **Evaluation suite**: faithfulness, citation accuracy, refusal accuracy, latency | 🔨 planned |
| **Fine-tuned open model** served with vLLM on Modal, Groq as fallback | 🔨 planned |

## Architecture

```
React (Vite) ──► FastAPI ──► LangGraph pipeline
                              rewrite+route ─► retrieve ─► grade ─► generate(mode) ─► grounding check
                   │
                   ├── Postgres + pgvector (chunks, embeddings, full-text, users, sessions, quizzes)
                   ├── LLM: Groq gpt-oss  →  fine-tuned model on Modal (planned)
                   └── Firebase Google Auth

Offline (Modal): textbook manifest ─► extract / OCR ─► chunk ─► embed ─► Postgres
```

**How an answer is produced:**
1. The question is rewritten into a standalone query, and the standard, subject and language are detected, all in one LLM call.
2. Hybrid search runs over that textbook subset.
3. An LLM grades the retrieved passages for relevance; if none are relevant, the tutor refuses.
4. The answer is generated in the selected mode.
5. A grounding check verifies the answer against the sources and retries or refuses if it isn't supported.

## Corpus

Official GSEB textbooks, **English and Gujarati medium**:

- **Std 9–10:** Mathematics, Science, Social Science
- **Std 11–12:** Physics, Chemistry, Biology, Mathematics

That's 37 books and about 7,700 pages; most Gujarati-medium books are scanned and need OCR.
The textbooks are copyrighted by the board, so **PDFs are not included in this repo**.
Download them from the official GSEB/GSSTB textbook portal; the manifest (`sources.yaml`, planned) lists every book.

## Tech stack

**Backend:** Python, FastAPI, LangGraph, LangChain · **LLMs:** Groq (gpt-oss-120b / 20b), vLLM on Modal ·
**Retrieval:** Postgres + pgvector, multilingual-e5 embeddings, BM25-style full-text, RRF ·
**Ingestion:** PyMuPDF + OCR on Modal GPUs · **Frontend:** React, Vite, Tailwind · **Auth:** Firebase ·
**Deploy:** Docker, Render, Neon, Modal

## Roadmap

- [ ] **Phase 0:** Cleanup: remove dead code and legacy config, pin dependencies
- [ ] **Phase 1:** Corpus: book manifest, OCR engine benchmark, Modal ingestion, Postgres + pgvector
- [ ] **Phase 2:** Evaluation baseline: ~100 hand-written English/Gujarati questions and metrics
- [ ] **Phase 3:** Core fixes: async pipeline, structured outputs, strict grounding, fewer LLM calls
- [ ] **Phase 4:** Tutor modes: hint, quiz, answer checking, weak-topic tracking
- [ ] **Phase 5:** Fine-tuned model: synthetic bilingual training data, LoRA on Modal, vLLM serving, comparison vs gpt-oss-120b
- [ ] **Phase 6:** Ship: tests, CI, rate limits, deployment, results

Results (baseline → final metrics) will be published here as each phase lands.

## Running locally

Setup instructions will be added once Phase 1 replaces the storage layer.
