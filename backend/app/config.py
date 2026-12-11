from typing import List, Literal
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # LLMs (Flagship 120B for answer synthesis, Fast 20B for helper routing/grading)
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    GROQ_FAST_MODEL: str = "openai/gpt-oss-20b"
    HELPER_LLM_PRIMARY: Literal["groq", "modal"] = "modal"
    MODAL_LLM_URL: str = Field(default="", validation_alias=AliasChoices("MODAL_LLM_BASE_URL", "MODAL_LLM_URL"))
    MODAL_LLM_API_KEY: str = ""
    MODAL_LLM_MODEL: str = "openai/gpt-oss-20b"
    MODAL_LLM_FOR_ANSWERS: bool = False

    # Firebase
    FIREBASE_PROJECT_ID: str = ""

    # Database: Neon Postgres + pgvector
    DATABASE_URL: str = ""

    # Embeddings: multilingual-e5-small int8 ONNX (downloaded by the Dockerfile)
    EMBED_MODEL_DIR: str = "./models/multilingual-e5-small"

    # Retrieval tuning
    TOP_K_VECTOR: int = 10
    TOP_K_TEXT: int = 10
    DAILY_MESSAGE_LIMIT: int = 50

    # Chunking, in e5 tokens (e5 reads at most 512)
    CHUNK_SIZE: int = 400
    CHUNK_OVERLAP: int = 50

    # Server
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"
    HOST: str = "0.0.0.0"
    PORT: int = 8000

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> List[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",")]


settings = Settings()
