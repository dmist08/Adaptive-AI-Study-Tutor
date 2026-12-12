import pytest
from app.retrieval.hybrid import hybrid_search_with_meta


def _hit(cid):
    return {"chunk_id": cid, "text": cid, "metadata": {}}


@pytest.mark.asyncio
async def test_rrf_fuses_both_rankings(monkeypatch):
    async def mock_vector(q, f, k):
        return [_hit("a"), _hit("b"), _hit("c")]

    async def mock_text(q, f, k):
        return [_hit("d"), _hit("b")]

    monkeypatch.setattr("app.retrieval.hybrid.vector_search", mock_vector)
    monkeypatch.setattr("app.retrieval.hybrid.text_search", mock_text)
    results, _ = await hybrid_search_with_meta("q", {})
    assert [r["chunk_id"] for r in results][:1] == ["b"]
    assert {r["chunk_id"] for r in results} == {"a", "b", "c", "d"}
    assert results[0]["rrf_score"] == 2 / 62


@pytest.mark.asyncio
async def test_filtered_search_falls_back_to_unfiltered(monkeypatch):
    calls = []

    async def fake_vector(q, filters, k):
        calls.append(filters)
        return [_hit("x")] if not filters else []

    async def fake_text(q, filters, k):
        return []

    monkeypatch.setattr("app.retrieval.hybrid.vector_search", fake_vector)
    monkeypatch.setattr("app.retrieval.hybrid.text_search", fake_text)
    results, _ = await hybrid_search_with_meta("q", {"standard": [10]})
    assert calls == [{"standard": [10]}, {}]
    assert [r["chunk_id"] for r in results] == ["x"]


@pytest.mark.asyncio
async def test_hard_standard_keeps_standard_across_subject_drop_and_flags_global_fallback(monkeypatch):
    calls = []

    async def fake_vector(q, filters, k):
        calls.append(filters)
        if filters == {"standard": [10]}:
            return [_hit("std10_chunk")]
        return []

    async def fake_text(q, filters, k):
        return []

    monkeypatch.setattr("app.retrieval.hybrid.vector_search", fake_vector)
    monkeypatch.setattr("app.retrieval.hybrid.text_search", fake_text)
    results, std_fb = await hybrid_search_with_meta(
        "q",
        {"standard": [10], "subject": ["science"], "medium": ["en"]},
        hard_standard=10,
    )
    assert calls == [
        {"standard": [10], "subject": ["science"], "medium": ["en"]},
        {"standard": [10], "medium": ["en"]},
        {"standard": [10]},
    ]
    assert not std_fb
    assert [r["chunk_id"] for r in results] == ["std10_chunk"]

    # If Std 10 has literally nothing, global fallback triggers and sets std_fb=True
    calls.clear()

    async def fake_vector_empty_std10(q, filters, k):
        calls.append(filters)
        return [_hit("other_std")] if not filters else []

    monkeypatch.setattr("app.retrieval.hybrid.vector_search", fake_vector_empty_std10)
    results2, std_fb2 = await hybrid_search_with_meta(
        "q",
        {"standard": [10], "subject": ["science"], "medium": ["en"]},
        hard_standard=10,
    )
    assert std_fb2 is True
    assert [r["chunk_id"] for r in results2] == ["other_std"]


@pytest.mark.asyncio
async def test_text_search_strips_en_gu_stopwords_and_skips_when_empty(monkeypatch):
    from app.retrieval.search import _strip_stopwords, text_search

    assert _strip_stopwords("What is the role of chlorophyll in photosynthesis?") == "role chlorophyll photosynthesis"
    assert _strip_stopwords("In Activity 1.1, what is FeSO4?") == "Activity 1.1 FeSO4"
    assert _strip_stopwords("પ્રકાશસંશ્લેષણ શું છે અને તેમાં ક્લોરોફિલની ભૂમિકા કઈ છે?") == "પ્રકાશસંશ્લેષણ ક્લોરોફિલની ભૂમિકા"

    seen_sql_params = []

    async def fake_run(sql, params):
        seen_sql_params.append((sql, params))
        return [_hit("c1")]

    monkeypatch.setattr("app.retrieval.search._run", fake_run)

    # All-stopword (or punctuation-only) query skips Postgres entirely and returns []
    assert await text_search("What is the of in છે અને શું ના નો ની?", {}, 10) == []
    assert seen_sql_params == []

    # Content words are forwarded cleanly without stopwords
    hits = await text_search("What is FeSO4 in Std 10?", {"standard": [10]}, 10)
    assert len(hits) == 1
    _, params = seen_sql_params[0]
    assert params[0] == "FeSO4 Std 10"
    assert params[2] == "FeSO4 Std 10"

