import logging
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from .config import settings

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

# prepare_threshold=None: no server-side prepared statements, so Neon's pooled endpoint (PgBouncer) works too.
CONN_KWARGS = {"row_factory": dict_row, "prepare_threshold": None}

# A chat holds one connection for its whole run and retrieval takes two more (vector + text), so 5 deadlocked
# at 3 simultaneous questions.
# shortcut: about 6 simultaneous chats fit; release the request connection during the graph run if more are needed.
pool = AsyncConnectionPool(settings.DATABASE_URL, min_size=1, max_size=20, kwargs=CONN_KWARGS, open=False)


def init_db():
    """Apply the idempotent schema."""
    with psycopg.connect(settings.DATABASE_URL, autocommit=True) as conn:
        conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
    logger.info("Database schema applied.")


async def get_db():
    async with pool.connection() as conn:
        yield conn


if __name__ == "__main__":
    init_db()
    print("Schema applied.")
