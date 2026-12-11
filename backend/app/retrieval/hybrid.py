"""Async hybrid retrieval combining pgvector cosine search and Postgres full-text with RRF."""

import asyncio
import logging
from typing import Optional
from .search import vector_search, text_search
from ..config import settings

logger = logging.getLogger(__name__)


async def _perform_search(query: str, filters: dict, top_k_vector: int, top_k_text: int) -> list[dict]:
    vector_results, text_results = await asyncio.gather(
        vector_search(query, filters, top_k_vector),
        text_search(query, filters, top_k_text),
    )

    # Reciprocal Rank Fusion (RRF)
    k = 60
    rrf_scores: dict[str, float] = {}
    chunk_map: dict[str, dict] = {}

    for rank, doc in enumerate(vector_results):
        cid = doc["chunk_id"]
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (k + rank + 1)
        chunk_map[cid] = doc

    for rank, doc in enumerate(text_results):
        cid = doc["chunk_id"]
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (k + rank + 1)
        if cid not in chunk_map:
            chunk_map[cid] = doc

    sorted_chunks = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)
    final_results = []
    for cid, score in sorted_chunks:
        doc = dict(chunk_map[cid])
        doc["rrf_score"] = score
        final_results.append(doc)
    return final_results


def _build_filter_ladder(filters: dict, hard_standard: Optional[int]) -> list[dict]:
    """Build ordered filter relaxation ladder, keeping explicit hard_standard until last resort."""
    if not filters:
        return [{}]

    clean = {k: v for k, v in filters.items() if v}
    if not clean:
        return [{}]

    candidates: list[dict] = [clean]

    # Drop subject before dropping medium/standard
    if "subject" in clean:
        without_subject = {k: v for k, v in clean.items() if k != "subject"}
        if without_subject:
            candidates.append(without_subject)

    # If an explicit scope.standard was set, keep it across medium drops before cross-standard fallback
    if hard_standard is not None:
        candidates.append({"standard": [hard_standard]})
    else:
        if "medium" in clean:
            candidates.append({"medium": clean["medium"]})
            without_medium = {k: v for k, v in clean.items() if k != "medium"}
            if without_medium:
                candidates.append(without_medium)

    candidates.append({})

    deduped: list[dict] = []
    for c in candidates:
        if c not in deduped:
            deduped.append(c)
    return deduped


async def hybrid_search_with_meta(
    query: str,
    filters: dict,
    top_k_vector: int = settings.TOP_K_VECTOR,
    top_k_text: int = settings.TOP_K_TEXT,
    hard_standard: Optional[int] = None,
) -> tuple[list[dict], bool]:
    """Run hybrid search with fallback ladder. Returns (results, used_standard_fallback)."""
    ladder = _build_filter_ladder(filters, hard_standard)
    for idx, f in enumerate(ladder):
        results = await _perform_search(query, f, top_k_vector, top_k_text)
        if results:
            used_std_fallback = bool(
                hard_standard is not None
                and "standard" not in f
            )
            if idx > 0:
                logger.info(
                    f"Filter fallback step {idx} ({f}) returned {len(results)} chunks "
                    f"(standard_fallback={used_std_fallback})."
                )
            return results, used_std_fallback
    return [], False


async def hybrid_search(
    query: str,
    filters: dict,
    top_k_vector: int = settings.TOP_K_VECTOR,
    top_k_text: int = settings.TOP_K_TEXT,
    hard_standard: Optional[int] = None,
) -> list[dict]:
    results, _ = await hybrid_search_with_meta(
        query, filters, top_k_vector=top_k_vector, top_k_text=top_k_text, hard_standard=hard_standard
    )
    return results
