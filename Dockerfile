# Multi-stage build for Adaptive AI Study Tutor on Render
# Stage 1: Build React Frontend
FROM node:20-slim AS frontend-builder
WORKDIR /app/frontend

COPY frontend/package*.json ./
RUN npm ci

COPY frontend/ ./
# Vite bakes these into the bundle at build time; Render passes service env vars as build args.
# They are Firebase web config (public by design), not secrets.
ARG VITE_FIREBASE_API_KEY
ARG VITE_FIREBASE_AUTH_DOMAIN
ARG VITE_FIREBASE_PROJECT_ID
ARG VITE_FIREBASE_STORAGE_BUCKET
ARG VITE_FIREBASE_MESSAGING_SENDER_ID
ARG VITE_FIREBASE_APP_ID
RUN npm run build

# Stage 2: Python backend
FROM python:3.11-slim AS runner
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Embedding model (multilingual-e5-small, int8 ONNX), fetched at build time, pinned to a commit
ARG E5_URL=https://huggingface.co/Xenova/multilingual-e5-small/resolve/761b726dd34fb83930e26aab4e9ac3899aa1fa78
RUN mkdir -p /app/backend/models/multilingual-e5-small \
    && curl -fsSL -o /app/backend/models/multilingual-e5-small/model_quantized.onnx $E5_URL/onnx/model_quantized.onnx \
    && curl -fsSL -o /app/backend/models/multilingual-e5-small/sentencepiece.bpe.model $E5_URL/sentencepiece.bpe.model

# Copy backend code
COPY backend/ /app/backend/

# Copy the compiled frontend beside backend/ for FastAPI to serve.
COPY --from=frontend-builder /app/frontend/dist /app/frontend/dist

# Set working directory to backend
WORKDIR /app/backend

# Low-memory environment optimizations
ENV PORT=8000
ENV PYTHONUNBUFFERED=1
ENV OMP_NUM_THREADS=1
ENV MKL_NUM_THREADS=1

EXPOSE 8000

# Start Uvicorn single-worker server on assigned Render PORT
CMD ["sh", "-c", "exec uvicorn app.main:app --host ${HOST:-0.0.0.0} --port ${PORT:-8000} --workers 1 --loop asyncio"]
