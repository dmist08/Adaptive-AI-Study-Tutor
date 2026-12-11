from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from contextlib import asynccontextmanager
import logging
import asyncio
from pathlib import Path
from .database import init_db, pool
from .config import settings

# Import routers
from .auth.router import router as auth_router
from .sessions.router import router as sessions_router
from .documents.router import router as documents_router
from .chat.router import router as chat_router
from .progress.router import quiz_router, progress_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


async def warmup_retrieval_models():
    """Load the embedding model before serving requests."""
    try:
        from .retrieval.embeddings import embed
        await asyncio.to_thread(embed, ["warmup"], "query: ")
        logger.info("Embedding model loaded.")
    except Exception as e:
        logger.warning(f"Retrieval warmup notice: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown lifecycle."""
    logger.info("Starting up Adaptive AI Study Tutor backend")

    # Keep ONNX initialization separate from database and request client startup.
    await warmup_retrieval_models()
    init_db()
    await pool.open()

    yield
    await pool.close()
    logger.info("Shutting down Adaptive AI Study Tutor backend")


app = FastAPI(
    title="Adaptive AI Study Tutor API",
    description="Conversational RAG for Gujarat State Board Textbooks",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router, prefix="/api/auth", tags=["Auth"])
app.include_router(sessions_router, prefix="/api/sessions", tags=["Sessions"])
app.include_router(documents_router, prefix="/api/documents", tags=["Documents"])
app.include_router(chat_router, prefix="/api/chat", tags=["Chat"])
app.include_router(quiz_router, prefix="/api/quiz", tags=["Quiz"])
app.include_router(progress_router, prefix="/api/progress", tags=["Progress"])


@app.get("/api/health")
async def health_check():
    """Health check endpoint for monitoring."""
    return {"status": "ok", "service": "adaptive-ai-study-tutor-backend"}


# Serve frontend SPA static files if dist directory exists (e.g. in Docker / production)
frontend_dist_dirs = [
    Path(__file__).resolve().parents[2] / "frontend" / "dist",
    Path(__file__).resolve().parents[1] / "dist",
]

dist_path = next((d.resolve() for d in frontend_dist_dirs if (d / "index.html").is_file()), None)

if dist_path:
    assets_path = dist_path / "assets"
    if assets_path.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_path), name="assets")

    @app.get("/{full_path:path}")
    async def serve_frontend(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        file_path = (dist_path / full_path).resolve()
        if not file_path.is_relative_to(dist_path):
            raise HTTPException(status_code=404)
        if file_path.is_file():
            return FileResponse(file_path)
        return FileResponse(dist_path / "index.html")
