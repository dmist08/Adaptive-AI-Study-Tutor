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
        {"id": "1", "language": "en", "must_refuse": False, "refused": False, "expected_book": "std10-en-science", "recall_at_5": True, "recall_at_5_book": True, "citation_accurate": True, "faithfulness": {"score": 1.0}, "latency_ms": 100.0, "llm_calls": 4},
        {"id": "2", "language": "gu", "must_refuse": False, "refused": True, "expected_book": "std10-gu-science", "recall_at_5": False, "recall_at_5_book": False, "citation_accurate": False, "faithfulness": None, "latency_ms": 50.0, "llm_calls": 1},
        {"id": "3", "language": "en", "must_refuse": True, "refused": True, "expected_book": None, "recall_at_5": False, "recall_at_5_book": False, "citation_accurate": False, "faithfulness": None, "latency_ms": 60.0, "llm_calls": 2},
        {"id": "4", "language": "gujlish", "must_refuse": False, "refused": False, "expected_book": "std10-en-science", "recall_at_5": True, "recall_at_5_book": True, "citation_accurate": True, "faithfulness": {"score": 1.0}, "latency_ms": 80.0, "llm_calls": 4},
    ]
    s = compute_summary(records, indexed_book_ids={"std10-en-science"})
    assert s["overall"]["refusal_accuracy"] == pytest.approx(3 / 4, rel=1e-3)
    assert s["en"]["recall_at_5"] == 1.0
    assert s["en_digital"]["recall_at_5"] == 1.0
    assert s["en"]["faithfulness"] == 1.0
    assert s["gu"]["recall_at_5"] == 0.0
    assert s["gujlish"]["recall_at_5"] == 1.0


@pytest.mark.asyncio
async def test_judge_quiz_validation_and_score_qa():
    from unittest.mock import AsyncMock, MagicMock
    from eval.run import FaithfulnessJudgment, ClaimVerdict, _score_qa_item, judge_quiz

    # Invalid quiz structure fails cleanly without calling LLM
    bad = await judge_quiz(MagicMock(), {"topic": "x"}, [], "")
    assert not bad["valid_structure"]

    # Valid quiz + mocked grounded LLM judge passes
    mock_structured = MagicMock()
    mock_structured.ainvoke = AsyncMock(return_value=MagicMock(grounded=True, reason="ok"))
    mock_judge = MagicMock()
    mock_judge.with_structured_output.return_value = mock_structured

    quiz = {
        "topic": "Acids",
        "standard": 10,
        "subject": "science",
        "questions": [
            {
                "id": "q1",
                "type": "mcq",
                "question": "Which gas?",
                "options": ["A", "B", "C", "D"],
                "answer": "A",
                "explanation": "CO2",
                "citation_n": 1,
            }
        ],
    }
    res = await judge_quiz(mock_judge, quiz, [{"n": 1}], "[1] CO2 is formed")
    assert res["valid_structure"] and res["grounded"]

    # _score_qa_item checks inline [n] markers & expected book/page
    faith_struct = MagicMock()
    faith_struct.ainvoke = AsyncMock(
        return_value=FaithfulnessJudgment(claims=[ClaimVerdict(claim="c1", supported=True, reason="ok")])
    )
    mock_judge.with_structured_output.return_value = faith_struct
    sources = {
        "std10-en-science": {"id": "std10-en-science", "standard": 10, "subject": "science", "medium": "en", "part": None, "file": "f.pdf"}
    }
    item = {"id": "q1", "language": "en", "standard": 10, "subject": "science", "expected_book": "std10-en-science", "expected_pages": [49], "must_refuse": False}
    out = {
        "generation": "CO2 is formed [1].",
        "citations": [{"n": 1, "document_id": "std10-en-science", "textbook_name": "Science", "page_number": 49, "snippet": "CO2"}],
        "refused": False,
        "retrieved_docs": [SimpleNamespace(page_content="CO2", metadata={"document_id": "std10-en-science", "page_number": 49})],
        "docs_for_gen": [SimpleNamespace(page_content="CO2", metadata={"document_id": "std10-en-science", "page_number": 49})],
        "latency_ms": 120.0,
        "llm_calls": 4,
        "nodes_executed": ["retrieve", "grade_documents", "generate", "check_hallucination"],
    }
    scored = await _score_qa_item(item, out, mock_judge, sources, {})
    assert scored["recall_at_5"] and scored["citation_accurate"] and scored["has_inline_markers"] and scored["markers_valid"]
    assert scored["faithfulness"]["score"] == 1.0


def test_load_gujlish_todo_and_node_latency_summary(tmp_path):
    from pathlib import Path
    from eval.run import load_gujlish_todo, load_jsonl

    repo_eval = Path(__file__).resolve().parent
    golden = load_jsonl(repo_eval / "golden.jsonl")
    # Unfilled todo file yields 0 rows cleanly
    assert load_gujlish_todo(repo_eval / "gujlish_todo.md", golden) == []

    # Filled todo rows inherit labels and become language="gujlish"
    todo_file = tmp_path / "gujlish_todo.md"
    todo_file.write_text(
        "### gu-std09-math-01\n"
        "- original: test\n"
        "gujlish: irrational numbers shu che ane real numbers na exponent laws lakho?\n\n"
        "### en-std10-sci-04\n"
        "gujlish:\n\n"
        "### ref-en-05\n"
        "gujlish: 2024 IPL final kon jityu hatu?\n",
        encoding="utf-8",
    )
    loaded = load_gujlish_todo(todo_file, golden)
    assert len(loaded) == 2
    assert loaded[0]["id"] == "gujlish-gu-std09-math-01"
    assert loaded[0]["language"] == "gujlish"
    assert loaded[0]["expected_book"] == "std9-gu-maths"
    assert loaded[0]["must_refuse"] is False
    assert loaded[1]["id"] == "gujlish-ref-en-05"
    assert loaded[1]["language"] == "gujlish"
    assert loaded[1]["must_refuse"] is True

    records = [
        {
            "id": "1",
            "language": "en",
            "must_refuse": False,
            "refused": False,
            "recall_at_5": True,
            "recall_at_5_book": True,
            "citation_accurate": True,
            "expected_book": "b1",
            "faithfulness": {"score": 1.0},
            "latency_ms": 5000.0,
            "llm_calls": 4,
            "node_timings_ms": {
                "rewrite": 800.0,
                "retrieve": 300.0,
                "grade": 1000.0,
                "generate": 2000.0,
                "grounding": 900.0,
            },
        }
    ]
    summary = compute_summary(records)
    assert summary["overall"]["node_latency_ms"]["biggest_bottleneck"] == "generate"
    assert summary["overall"]["node_latency_ms"]["retrieve"]["mean_ms"] == 300.0


def test_load_gujlish_dataset_and_roman_script_slices():
    from pathlib import Path
    from eval.run import load_gujlish_dataset, load_jsonl

    repo_eval = Path(__file__).resolve().parent
    golden = load_jsonl(repo_eval / "golden.jsonl")
    gujlish_rows = load_gujlish_dataset(repo_eval / "gujlish.jsonl", golden)
    assert len(gujlish_rows) == 31
    assert sum(1 for r in gujlish_rows if r.get("style") == "roman") == 26
    assert sum(1 for r in gujlish_rows if r.get("style") == "script") == 5
    gl01 = next(r for r in gujlish_rows if r["id"] == "gl-01")
    assert gl01["expected_book"] == "std9-gu-maths"
    assert gl01["must_refuse"] is False
    gl21 = next(r for r in gujlish_rows if r["id"] == "gl-21")
    assert gl21["must_refuse"] is True
    gl29 = next(r for r in gujlish_rows if r["id"] == "gl-29")
    assert gl29["source_id"] == "gu-std10-sci-02"
    assert gl29["expected_book"] == "std10-gu-science"
    gl30 = next(r for r in gujlish_rows if r["id"] == "gl-30")
    assert gl30["source_id"] == "gu-std12-bio-02"
    assert gl30["expected_book"] == "std12-gu-biology"

    fake_records = [
        {"id": "gu-std09-math-01", "language": "gu", "must_refuse": False, "refused": False,
         "recall_at_5": True, "recall_at_5_book": True, "citation_accurate": True,
         "expected_book": "std9-gu-maths", "faithfulness": {"score": 1.0}, "latency_ms": 100.0, "llm_calls": 4},
        {"id": "gu-std10-sci-01", "language": "gu", "must_refuse": False, "refused": False,
         "recall_at_5": True, "recall_at_5_book": True, "citation_accurate": True,
         "expected_book": "std10-gu-science", "faithfulness": {"score": 1.0}, "latency_ms": 100.0, "llm_calls": 4},
        {"id": "gl-01", "source_id": "gu-std09-math-01", "style": "roman", "language": "gujlish",
         "must_refuse": False, "refused": False, "recall_at_5": False, "recall_at_5_book": False,
         "citation_accurate": False, "expected_book": "std9-gu-maths", "faithfulness": {"score": 0.5},
         "latency_ms": 120.0, "llm_calls": 4},
        {"id": "gl-27", "source_id": "gu-std10-sci-01", "style": "script", "language": "gu",
         "must_refuse": False, "refused": False, "recall_at_5": True, "recall_at_5_book": True,
         "citation_accurate": True, "expected_book": "std10-gu-science", "faithfulness": {"score": 1.0},
         "latency_ms": 110.0, "llm_calls": 4},
    ]
    s = compute_summary(fake_records)
    assert s["gu"]["count"] == 2
    assert s["gujlish-roman"]["recall_at_5"] == 0.0
    assert s["gujlish-roman"]["source_recall_at_5"] == 1.0
    assert s["gujlish-roman"]["recall_gap_pp"] == -100.0
    assert s["gujlish-script"]["recall_at_5"] == 1.0
    assert s["gujlish-script"]["source_recall_at_5"] == 1.0
    assert s["gujlish-script"]["recall_gap_pp"] == 0.0


@pytest.mark.asyncio
async def test_retrieval_only_mrr_exact_term_slice_and_rewrite_cache(monkeypatch):
    from pathlib import Path
    from unittest.mock import AsyncMock
    from eval.run import compute_summary, load_jsonl, run_retrieval_only_question

    repo_eval = Path(__file__).resolve().parent
    golden = load_jsonl(repo_eval / "golden.jsonl")
    exact_items = [r for r in golden if "exact_term" in (r.get("tags") or [])]
    assert len(exact_items) == 5

    # Mock retrieve + rewrite_and_route to verify EN skips LLM and GU caches rewrites
    mock_rw = AsyncMock(return_value={
        "rewritten_query": "isotopes examples",
        "language": "gu",
        "query_en": "isotopes examples",
        "query_gu": "સમસ્થાનિકો ઉદાહરણો",
        "subject": "science",
        "filters": {"medium": ["gu"]},
    })
    mock_ret = AsyncMock(return_value={"documents": [], "standard_fallback": False})
    monkeypatch.setattr("app.graph.nodes.rewrite_and_route", mock_rw)
    monkeypatch.setattr("app.graph.nodes.retrieve", mock_ret)

    cache = {}
    # 1) Plain EN calls rewrite_and_route directly (0 LLM calls) without polluting cache
    out_en = await run_retrieval_only_question("What is Ohm's law?", rewrite_cache=cache, cache_key="en-1::What is Ohm's law?")
    assert out_en["llm_calls"] == 0 and cache == {}

    # 2) GU first call invokes rewrite_and_route and populates cache; second call reuses cache (0 LLM calls)
    out_gu1 = await run_retrieval_only_question("સમસ્થાનિકો એટલે શું?", rewrite_cache=cache, cache_key="gu-1::સમસ્થાનિકો")
    assert out_gu1["llm_calls"] == 1 and "gu-1::સમસ્થાનિકો" in cache
    mock_rw.reset_mock()
    out_gu2 = await run_retrieval_only_question("સમસ્થાનિકો એટલે શું?", rewrite_cache=cache, cache_key="gu-1::સમસ્થાનિકો")
    assert out_gu2["llm_calls"] == 0 and mock_rw.await_count == 0

    # 3) compute_summary calculates MRR and exact_term slice
    recs = [
        {"id": "a", "language": "en", "must_refuse": False, "refused": None, "recall_at_5": True, "recall_at_5_book": True, "mrr_at_5": 1.0, "tags": ["exact_term"], "latency_ms": 10.0, "llm_calls": 0},
        {"id": "b", "language": "gu", "must_refuse": False, "refused": None, "recall_at_5": True, "recall_at_5_book": True, "mrr_at_5": 0.5, "tags": ["exact_term"], "latency_ms": 20.0, "llm_calls": 0},
        {"id": "c", "language": "en", "must_refuse": False, "refused": None, "recall_at_5": False, "recall_at_5_book": False, "mrr_at_5": 0.0, "latency_ms": 30.0, "llm_calls": 0},
    ]
    summary = compute_summary(recs)
    assert summary["overall"]["mrr"] == pytest.approx(0.5, rel=1e-3)
    assert summary["overall"]["citation_accuracy"] is None
    assert summary["exact_term"]["count"] == 2
    assert summary["exact_term"]["mrr"] == pytest.approx(0.75, rel=1e-3)

