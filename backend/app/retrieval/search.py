"""Async pgvector cosine search and Postgres full-text search over chunks."""

import asyncio
from ..database import pool
from .embeddings import embed

_pool_lock = asyncio.Lock()

_PUNCT_STRIP = ".,?!:;()[]{}\"'“”‘’—–-/\\|<>`~@#$%^&*+_="

_EN_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "between", "by",
    "can", "could", "did", "do", "does", "for", "from", "had", "has", "have",
    "how", "i", "if", "in", "into", "is", "it", "its", "made", "may", "might",
    "no", "not", "of", "on", "or", "shall", "should", "so", "such", "than",
    "that", "the", "their", "them", "then", "there", "these", "they", "this",
    "those", "through", "to", "under", "was", "we", "were", "what", "what's",
    "when", "where", "which", "who", "whom", "whose", "why", "will", "with",
    "would", "you", "your",
})

_GU_STOPWORDS = frozenset({
    "છે", "માં", "શું", "ના", "નો", "ની", "નું", "નાં", "ને", "થી", "પર",
    "અને", "કઈ", "કેવી", "કે", "તે", "આ", "એ", "જ", "હોય", "થાય", "એટલે",
    "રીતે", "કેમ", "કયા", "કયો", "કયું", "ક્યાં", "ક્યારે", "કેટલા", "કેટલી",
    "કેટલું", "માટે", "અથવા", "તથા", "વચ્ચે", "મુજબ", "દ્વારા", "જે", "તેમ",
    "તેની", "તેના", "તેનો", "તેમાં", "તેમજ", "એક", "હોઈ", "શકે", "હતું",
    "હતી", "હતા", "હતો",
})

_STOPWORDS = _EN_STOPWORDS | _GU_STOPWORDS


def _strip_stopwords(query: str) -> str:
    """Remove EN/GU stopwords before building a tsquery while keeping formulas/decimals/Gujarati script intact."""
    kept: list[str] = []
    for raw in query.split():
        tok = raw.strip(_PUNCT_STRIP)
        if not tok or not any(ch.isalnum() for ch in tok):
            continue
        if tok.lower() in _STOPWORDS:
            continue
        kept.append(tok)
    return " ".join(kept)

_SELECT = """
    SELECT c.id, c.text, c.page, d.id AS document_id, d.title, d.standard, d.subject, d.medium, d.official_url
    FROM chunks c JOIN documents d ON d.id = c.document_id
"""


async def _ensure_pool_open() -> None:
    """Open the shared async pool lazily when called outside FastAPI lifespan."""
    if pool.closed:
        async with _pool_lock:
            if pool.closed:
                await pool.open()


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


async def _run(sql: str, params: list) -> list[dict]:
    await _ensure_pool_open()
    async with pool.connection() as conn:
        async with conn.transaction():
            # pgvector >= 0.8: keep scanning the HNSW index until LIMIT rows pass the filters
            await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
            cur = await conn.execute(sql, params)
            rows = await cur.fetchall()
            return [_to_result(r) for r in rows]


async def vector_search(query: str, filters: dict, top_k: int) -> list[dict]:
    vec = (await asyncio.to_thread(embed, [query], "query: "))[0]
    clauses, params = _filter_sql(filters)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    literal = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
    return await _run(
        f"{_SELECT} {where} ORDER BY c.embedding <=> %s::vector LIMIT %s",
        [*params, literal, top_k],
    )


async def text_search(query: str, filters: dict, top_k: int) -> list[dict]:
    cleaned = _strip_stopwords(query)
    if not cleaned:
        return []
    clauses, params = _filter_sql(filters)
    # websearch_to_tsquery ANDs every word; a full question rarely matches all of them, so OR the terms.
    tsq = "replace(websearch_to_tsquery('simple', %s)::text, ' & ', ' | ')::tsquery"
    clauses.insert(0, f"c.tsv @@ {tsq}")
    sql = f"{_SELECT} WHERE {' AND '.join(clauses)} ORDER BY ts_rank_cd(c.tsv, {tsq}) DESC LIMIT %s"
    return await _run(sql, [cleaned, *params, cleaned, top_k])
