-- Idempotent schema: applied on every app start (init_db) and by `python -m app.database`.
-- Only creates; never drops or alters existing data.

CREATE EXTENSION IF NOT EXISTS vector;

-- One row per book in sources.yaml
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,                      -- sources.yaml id, e.g. std10-en-science
    file TEXT NOT NULL,                       -- path under backend/seed_data/pdfs/
    title TEXT NOT NULL,                      -- display name, e.g. "Science (Std 10, English)"
    standard SMALLINT NOT NULL,               -- 9-12
    subject TEXT NOT NULL,                    -- maths | science | social_science | physics | chemistry | biology
    medium TEXT NOT NULL,                     -- en | gu
    part SMALLINT,
    sha256 TEXT NOT NULL,
    official_url TEXT,
    page_count INTEGER NOT NULL DEFAULT 0,
    pages_used INTEGER NOT NULL DEFAULT 0,    -- pages whose text layer passed the script check
    pages_needs_ocr INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS chunks (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page INTEGER NOT NULL,
    text TEXT NOT NULL,
    embedding vector(384) NOT NULL,           -- multilingual-e5-small, unit length
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED  -- 'simple': no English stemming, works for Gujarati
);

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_tsv_gin ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_document_page ON chunks (document_id, page);

-- App tables, ported from the old SQLite schema
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    firebase_uid TEXT UNIQUE,
    email TEXT UNIQUE,
    role TEXT,
    name TEXT DEFAULT '',
    username TEXT DEFAULT '',
    standard TEXT DEFAULT '',
    school TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT REFERENCES users(id),
    title TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT REFERENCES sessions(id),
    role TEXT,
    content TEXT,
    citations_json TEXT,
    refused BOOLEAN,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
-- mode, quiz and verdict of an assistant message, so a reloaded chat shows the quiz card again
ALTER TABLE messages ADD COLUMN IF NOT EXISTS extra_json TEXT;

CREATE TABLE IF NOT EXISTS quiz_attempts (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    standard SMALLINT NOT NULL,
    subject TEXT NOT NULL,
    topic TEXT NOT NULL,
    score INTEGER NOT NULL,
    total INTEGER NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS quiz_attempts_user_created_idx ON quiz_attempts (user_id, created_at DESC);
