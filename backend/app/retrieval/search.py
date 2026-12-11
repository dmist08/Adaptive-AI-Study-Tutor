"""pgvector cosine search and Postgres full-text search over chunks."""

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from ..config import settings
from .embeddings import embed

_pool = None


def _get_pool() -> ConnectionPool:
    # shortcut: a sync pool because the graph nodes are sync; Phase 3 makes them async and can share the app's pool.
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            settings.DATABASE_URL, min_size=1, max_size=4,
            kwargs={"row_factory": dict_row, "prepare_threshold": None}, open=True,
        )
    return _pool


_SELECT = """
    SELECT c.id, c.text, c.page, d.id AS document_id, d.title, d.standard, d.subject, d.medium, d.official_url
    FROM chunks c JOIN documents d ON d.id = c.document_id
"""


def _filter_sql(filters: dict) -> tuple[list[str], list]:
    """filters: {"standard": [10], "subject": ["science"], "medium": ["en"]}; values may be lists or scalars."""
    clauses, params = [], []
    for col in ("standard", "subject", "medium"):
        vals = filters.get(col)
        if vals:
            clauses.append(f"d.{col} = ANY(%s)")
            params.append(list(vals) if isinstance(vals, (list, tuple)) else [vals])
    return clauses, params


def _to_result(r: dict) -> dict:
    return {
        "chunk_id": str(r["id"]),
        "text": r["text"],
        "metadata": {
            "document_id": r["document_id"],
            "textbook_name": r["title"],
            "page_number": r["page"],
            "standard": r["standard"],
            "subject": r["subject"],
            "medium": r["medium"],
            "official_url": r["official_url"] or None,
        },
    }


def _run(sql: str, params: list) -> list[dict]:
    with _get_pool().connection() as conn:
        # pgvector >= 0.8: keep scanning the HNSW index until LIMIT rows pass the filters
        conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        return [_to_result(r) for r in conn.execute(sql, params).fetchall()]


def vector_search(query: str, filters: dict, top_k: int) -> list[dict]:
    vec = embed([query], "query: ")[0]
    clauses, params = _filter_sql(filters)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    literal = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
    return _run(f"{_SELECT} {where} ORDER BY c.embedding <=> %s::vector LIMIT %s", [*params, literal, top_k])


def text_search(query: str, filters: dict, top_k: int) -> list[dict]:
    clauses, params = _filter_sql(filters)
    # websearch_to_tsquery ANDs every word; a full question rarely matches all of them, so OR the terms.
    tsq = "replace(websearch_to_tsquery('simple', %s)::text, ' & ', ' | ')::tsquery"
    clauses.insert(0, f"c.tsv @@ {tsq}")
    sql = f"{_SELECT} WHERE {' AND '.join(clauses)} ORDER BY ts_rank_cd(c.tsv, {tsq}) DESC LIMIT %s"
    return _run(sql, [query, *params, query, top_k])
