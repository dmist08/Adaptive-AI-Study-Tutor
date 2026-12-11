from app.retrieval.hybrid import hybrid_search


def _hit(cid):
    return {"chunk_id": cid, "text": cid, "metadata": {}}


def test_rrf_fuses_both_rankings(monkeypatch):
    # "b" is 2nd in both lists, so it beats "a" (1st in only one); "c" and "d" appear once each.
    monkeypatch.setattr("app.retrieval.hybrid.vector_search", lambda q, f, k: [_hit("a"), _hit("b"), _hit("c")])
    monkeypatch.setattr("app.retrieval.hybrid.text_search", lambda q, f, k: [_hit("d"), _hit("b")])
    results = hybrid_search("q", {})
    assert [r["chunk_id"] for r in results][:1] == ["b"]
    assert {r["chunk_id"] for r in results} == {"a", "b", "c", "d"}
    assert results[0]["rrf_score"] == 2 / 62


def test_filtered_search_falls_back_to_unfiltered(monkeypatch):
    calls = []

    def fake_vector(q, filters, k):
        calls.append(filters)
        return [_hit("x")] if not filters else []

    monkeypatch.setattr("app.retrieval.hybrid.vector_search", fake_vector)
    monkeypatch.setattr("app.retrieval.hybrid.text_search", lambda q, f, k: [])
    results = hybrid_search("q", {"standard": [10]})
    assert calls == [{"standard": [10]}, {}]
    assert [r["chunk_id"] for r in results] == ["x"]
