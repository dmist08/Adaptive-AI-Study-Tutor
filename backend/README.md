# Backend

FastAPI service that runs the LangGraph RAG pipeline, stores users, chats and quiz results in Postgres, and
serves the built frontend in production. How the pipeline works is explained in
[../docs/rag-pipeline.md](../docs/rag-pipeline.md); this file covers the code layout, setup and operations.

## Layout

```
app/
  main.py              app startup (embedding warm-up, schema, DB pool), routers, /api/health,
                       /api/warmup, serves frontend/dist in production
  config.py            every setting, read from environment variables
  database.py          psycopg 3 async connection pool, schema bootstrap
  schema.sql           idempotent schema: documents, chunks (+ HNSW and GIN indexes), users,
                       sessions, messages, quiz_attempts
  models.py            Pydantic request and response models
  graph/
    rag_graph.py       builds the StateGraph and runs it (run_rag_agent), logs per-node timings
    nodes.py           rewrite_and_route, retrieve, generate, check_hallucination
    state.py           GraphState
  chains/
    prompts.py         ChatPromptTemplates: rewrite/route, answer, hint, quiz, check, grounding judge
    llm.py             model factories: Modal vLLM and Groq with fallbacks
    retriever.py       HybridRetriever, a LangChain BaseRetriever over the hybrid search
  retrieval/
    embeddings.py      multilingual-e5-small int8 ONNX + sentencepiece
    search.py          pgvector cosine search, full-text search, stopword stripping
    hybrid.py          Reciprocal Rank Fusion and the filter relaxation ladder
  ingest/
    run.py             CLI: index the books in sources.yaml that have a text layer
    pdf_extractor.py   PyMuPDF text extraction and the per-page script check
    chunker.py         400-token chunks measured in e5 tokens
  chat/                POST /api/chat/stream: daily limit, history, graph run, SSE
  sessions/            chats and their messages
  progress/            quiz attempts and weak topics
  auth/                Firebase ID-token verification (PyJWT + Google JWKS), user sync, profile
  documents/           the library list
scripts/smoke_rag.py   runs real questions through the graph without HTTP
tests/                 unit tests with mocked database and models
```

## Setup

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate                  # Windows; source .venv/bin/activate elsewhere
pip install -r requirements.txt
cp .env.example .env
```

The embedding model is not in git. Download its two files once (the Dockerfile does the same at build time):

```bash
E5=https://huggingface.co/Xenova/multilingual-e5-small/resolve/761b726dd34fb83930e26aab4e9ac3899aa1fa78
mkdir -p models/multilingual-e5-small
curl -fsSL -o models/multilingual-e5-small/model_quantized.onnx $E5/onnx/model_quantized.onnx
curl -fsSL -o models/multilingual-e5-small/sentencepiece.bpe.model $E5/sentencepiece.bpe.model
```

Run the server:

```bash
uvicorn app.main:app --port 8000 --reload
```

On Windows keep `--reload`: without it uvicorn picks the Proactor event loop, which psycopg's async pool
cannot use. The schema is applied at every start; `python -m app.database` applies it on its own.

### Environment variables

| Variable | Required | Meaning |
|---|---|---|
| `DATABASE_URL` | yes | Postgres with the pgvector extension, e.g. Neon `postgresql://...?sslmode=require` |
| `GROQ_API_KEY` | yes | Groq key; Groq is the answer model or the fallback |
| `FIREBASE_PROJECT_ID` | yes | the project whose ID tokens are accepted |
| `CORS_ORIGINS` | yes | comma-separated allowed origins; the Render URL in production, never `*` |
| `GROQ_MODEL` / `GROQ_FAST_MODEL` | no | default `openai/gpt-oss-120b` / `openai/gpt-oss-20b` |
| `MODAL_LLM_URL`, `MODAL_LLM_API_KEY` | no | the vLLM endpoint from `modal/serve.py`, ending in `/v1` |
| `HELPER_LLM_PRIMARY` | no | `modal` (default) or `groq`: which provider runs rewrite and grounding first |
| `MODAL_LLM_FOR_ANSWERS` | no | `1` to generate answers on Modal too, with Groq as fallback |
| `DAILY_MESSAGE_LIMIT` | no | questions per student per IST day, default 50 |

Retrieval and chunking settings (`TOP_K_VECTOR`, `TOP_K_TEXT`, `CHUNK_SIZE`, `CHUNK_OVERLAP`) keep their
defaults in `app/config.py`.

## Indexing the textbooks

Put the PDFs at the paths listed in `../sources.yaml`, under `seed_data/pdfs/` (git-ignored), then:

```bash
python -m app.ingest.run --all                    # every book
python -m app.ingest.run --book std10-en-science  # one book
```

This indexes every page that has a usable text layer and reports the pages that need OCR. A book whose
`sha256` has not changed is skipped. Scanned pages are indexed on a GPU by `../modal/ingest.py`, which shares
the same chunking and write code; the commands are at the top of that file.

## API

All routes except health need `Authorization: Bearer <Firebase ID token>`.

| Method and path | Purpose |
|---|---|
| `GET /api/health` | liveness check for Render |
| `POST /api/warmup` | wakes the Modal model in the background, at most once per 240 s; returns 202 |
| `POST /api/auth/sync`, `PUT /api/auth/profile` | user record (created on first sign-in) and profile (standard, school) |
| `POST /api/auth/validate-email` | email syntax, disposable-domain and DNS check before sign-up |
| `GET/POST /api/sessions`, `GET /api/sessions/{id}/history`, `DELETE /api/sessions/{id}` | chats |
| `POST /api/chat/stream` | one question: `{session_id, content, mode, scope}`; answers with SSE `token` events and one `done` event |
| `POST /api/quiz/attempts` | saves a graded quiz and the student's answers |
| `GET /api/progress/weak-topics` | the five topics with the lowest quiz average in the last 30 days |
| `GET /api/documents` | the indexed books |

The `done` event carries `citations` (book, standard, subject, medium, page, snippet, link), `refused`,
`mode`, `quiz`, `verdict`, `session_title` and `message_id`.

## Tests

```bash
python -m pytest tests -q          # from backend/
python -m ruff check backend eval modal  # from the repository root
python -m scripts.smoke_rag        # real questions against your database and models (uses API credit)
```

The unit tests mock the database and the models, so they need no keys. They cover the chunker, the script
check, RRF and the filter ladder, mode routing and refusals, the API contract, the daily limit and the warm-up.

## Deployment

The root `Dockerfile` builds the frontend, downloads the embedding model and runs one uvicorn worker.
`render.yaml` describes the Render service (Singapore, next to the Neon database). Secrets are set in the
Render dashboard. The `VITE_FIREBASE_*` values are passed as Docker build arguments, because Vite bakes them
into the bundle. These Firebase web values are public by design.

Memory: one worker peaks at about 437 MB, within Render's 512 MB free instance. The ONNX model is loaded
before the database pool opens to keep that peak down.
