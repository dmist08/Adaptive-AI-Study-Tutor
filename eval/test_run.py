"""Unit tests for the evaluation harness (eval/run.py)."""

from types import SimpleNamespace
import pytest

from eval.run import (
    _collect_cited_chunks_text,
    _doc_matches_book,
    _is_rate_limit_error,
    compute_summary,
    stratified_subset,
)


def test_stratified_subset_size_and_determinism():
    rows = (
        [{"id": f"en-{i}", "language": "en", "must_refuse": False} for i in range(48)]
        + [{"id": f"gu-{i}", "language": "gu", "must_refuse": False} for i in range(32)]
        + [{"id": f"ref-{i}", "language": "en", "must_refuse": True} for i in range(20)]
    )
    s1 = stratified_subset(rows, size=30, seed=42)
    s2 = stratified_subset(rows, size=30, seed=42)
    assert len(s1) == 30
    assert [r["id"] for r in s1] == [r["id"] for r in s2]
    assert sum(1 for r in s1 if r["must_refuse"]) >= 5
    assert sum(1 for r in s1 if not r["must_refuse"] and r["language"] == "gu") >= 8


def test_rate_limit_detection():
    is429, daily, sec = _is_rate_limit_error(Exception("Error code: 429 - Rate limit reached. Please try again in 4.5s"))
    assert is429 and not daily and sec == pytest.approx(4.5)

    is429, daily, _ = _is_rate_limit_error(Exception("429 Too Many Requests: tokens per day (TPD) limit exceeded"))
    assert is429 and daily


def test_doc_matches_book_with_parts_and_metadata():
    sources = {
        "std10-en-science": {"id": "std10-en-science", "standard": 10, "subject": "science", "medium": "en", "part": None, "file": "STD_10/English/Std-10_Science_English Medium.pdf"},
        "std11-en-physics-p1": {"id": "std11-en-physics-p1", "standard": 11, "subject": "physics", "medium": "en", "part": 1, "file": "STD_11/English/Std-11_Physics Part 1_English Medium.pdf"},
        "std11-en-physics-p2": {"id": "std11-en-physics-p2", "standard": 11, "subject": "physics", "medium": "en", "part": 2, "file": "STD_11/English/Std-11_Physics Part 2_English Medium.pdf"},
    }
    assert _doc_matches_book({"document_id": "std10-en-science"}, "std10-en-science", sources, {})
    assert _doc_matches_book({"standard": 10, "subject": "science", "medium": "en"}, "std10-en-science", sources, {})
    assert not _doc_matches_book({"standard": 11, "subject": "physics", "medium": "en", "textbook_name": "Physics Part 2"}, "std11-en-physics-p1", sources, {})
    assert _doc_matches_book({"standard": 11, "subject": "physics", "medium": "en", "textbook_name": "Physics Part 1"}, "std11-en-physics-p1", sources, {})


def test_collect_cited_chunks_and_summary():
    docs = [
        SimpleNamespace(page_content="Full chunk A on p49", metadata={"document_id": "std10-en-science", "page_number": 49}),
        SimpleNamespace(page_content="Full chunk B on p49", metadata={"document_id": "std10-en-science", "page_number": 49}),
    ]
    cits = [{"n": 1, "document_id": "std10-en-science", "textbook_name": "Science", "page_number": 49, "snippet": "short"}]
    text = _collect_cited_chunks_text(cits, docs)
    assert "Full chunk A" in text and "Full chunk B" in text

    records = [
        {"id": "1", "language": "en", "must_refuse": False, "refused": False, "recall_at_5": True, "recall_at_5_book": True, "citation_accurate": True, "faithfulness": {"score": 1.0}, "latency_ms": 100.0, "llm_calls": 4},
        {"id": "2", "language": "gu", "must_refuse": False, "refused": True, "recall_at_5": False, "recall_at_5_book": False, "citation_accurate": False, "faithfulness": None, "latency_ms": 50.0, "llm_calls": 1},
        {"id": "3", "language": "en", "must_refuse": True, "refused": True, "recall_at_5": False, "recall_at_5_book": False, "citation_accurate": False, "faithfulness": None, "latency_ms": 60.0, "llm_calls": 2},
    ]
    s = compute_summary(records)
    assert s["overall"]["refusal_accuracy"] == pytest.approx(2 / 3, rel=1e-3)
    assert s["en"]["recall_at_5"] == 1.0
    assert s["en"]["faithfulness"] == 1.0
    assert s["gu"]["recall_at_5"] == 0.0
