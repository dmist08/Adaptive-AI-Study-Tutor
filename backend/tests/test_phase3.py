"""Unit and regression tests for Phase 3 core fixes (mocked LLMs/DB, zero network calls)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import pytest
from langchain_core.documents import Document

from app.graph.nodes import (
    GraderResult,
    GroundingCheckResult,
    QueryAnalysis,
    has_gujarati_script,
    rewrite_and_route,
    retrieve,
)
from app.graph.rag_graph import run_rag_agent


def test_script_detection_gujarati_unicode():
    assert has_gujarati_script("પ્રકાશનું પરાવર્તન એટલે શું?") is True
    assert has_gujarati_script("What is the law of reflection?") is False
    assert has_gujarati_script("photosynthesis ma chlorophyll nu kaam shu che?") is False


def _mock_structured_router(monkeypatch, analysis: QueryAnalysis):
    mock_structured = MagicMock()
    mock_structured.ainvoke = AsyncMock(return_value=analysis)
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = mock_structured
    monkeypatch.setattr("app.graph.nodes.get_structured_llm", lambda temperature=0.0: mock_llm)


@pytest.mark.asyncio
async def test_rewrite_and_route_overrides_standard_and_forces_gujarati_script(monkeypatch):
    # Router returns wrong standard 12 and physics; explicit scope.standard=10 overrides & maps to science
    _mock_structured_router(
        monkeypatch,
        QueryAnalysis(
            rewritten_query="What is the law of reflection?",
            language="en",
            standards=[12],
            subjects=["physics"],
        ),
    )
    res = await rewrite_and_route(
        {"question": "What is the law of reflection?", "chat_history": [], "scope": {"standard": 10}}
    )
    assert res["language"] == "en"
    assert res["filters"] == {"standard": [10], "subject": ["science"], "medium": ["en"]}

    # Gujarati script always resolves to language="gu" even if mocked LLM said "en"
    _mock_structured_router(
        monkeypatch,
        QueryAnalysis(
            rewritten_query="પરાવર્તનનો નિયમ શું છે?",
            language="en",
            standards=[],
            subjects=["science"],
        ),
    )
    res_gu = await rewrite_and_route(
        {"question": "પરાવર્તનનો નિયમ શું છે?", "chat_history": [], "scope": {}}
    )
    assert res_gu["language"] == "gu"
    assert res_gu["filters"]["medium"] == ["gu"]


@pytest.mark.asyncio
async def test_gujlish_dual_query_retrieval(monkeypatch):
    _mock_structured_router(
        monkeypatch,
        QueryAnalysis(
            rewritten_query="photosynthesis ma chlorophyll nu kaam shu che?",
            language="gujlish",
            query_en="role of chlorophyll in photosynthesis",
            query_gu="પ્રકાશસંશ્લેષણમાં ક્લોરોફિલનું કાર્ય",
            standards=[],
            subjects=["science"],
        ),
    )
    route_out = await rewrite_and_route(
        {"question": "photosynthesis ma chlorophyll nu kaam shu che?", "chat_history": [], "scope": {}}
    )
    assert route_out["language"] == "gujlish"
    assert route_out["query_en"] == "role of chlorophyll in photosynthesis"
    assert route_out["query_gu"] == "પ્રકાશસંશ્લેષણમાં ક્લોરોફિલનું કાર્ય"

    seen_calls = []

    async def fake_hybrid(query, filters, **kwargs):
        seen_calls.append((query, filters))
        if filters.get("medium") == ["en"]:
            return ([{
                "chunk_id": "en-1",
                "text": "Chlorophyll absorbs light energy.",
                "metadata": {"document_id": "std10-en-science", "textbook_name": "Science", "standard": 10, "subject": "science", "medium": "en", "page_number": 96},
                "rrf_score": 0.03,
            }], False)
        return ([{
            "chunk_id": "gu-1",
            "text": "ક્લોરોફિલ પ્રકાશ ઊર્જા શોષે છે.",
            "metadata": {"document_id": "std10-gu-science", "textbook_name": "વિજ્ઞાન", "standard": 10, "subject": "science", "medium": "gu", "page_number": 84},
            "rrf_score": 0.02,
        }], False)

    monkeypatch.setattr("app.chains.retriever.hybrid_search_with_meta", fake_hybrid)
    ret_out = await retrieve({
        "question": "photosynthesis ma chlorophyll nu kaam shu che?",
        "scope": {},
        **route_out,
    })
    assert len(seen_calls) == 2
    assert {q for q, _ in seen_calls} == {route_out["query_en"], route_out["query_gu"]}
    assert [d.metadata["chunk_id"] for d in ret_out["documents"]] == ["en-1", "gu-1"]


@pytest.mark.asyncio
async def test_regression_law_of_reflection_scope_std10_citations_and_refuse_after_retry(monkeypatch):
    """Regression for UI lane live test:
    1) scope={"standard": 10} yields Std 10 citations only, with inline [n] matching citations[].n.
    2) If grounding fails after 1 retry, returns refused=True and never leaks ungrounded answer.
    """
    std10_doc = {
        "chunk_id": "c10",
        "text": "The angle of incidence is equal to the angle of reflection.",
        "metadata": {
            "document_id": "std10-en-science",
            "textbook_name": "Science (Std 10, English)",
            "standard": 10,
            "subject": "science",
            "medium": "en",
            "page_number": 144,
            "official_url": None,
        },
        "rrf_score": 0.033,
    }

    async def fake_hybrid(query, filters, **kwargs):
        assert filters.get("standard") == [10]
        return ([std10_doc], False)

    monkeypatch.setattr("app.chains.retriever.hybrid_search_with_meta", fake_hybrid)

    def make_structured_llm(schema):
        m = MagicMock()
        if schema is QueryAnalysis:
            m.ainvoke = AsyncMock(return_value=QueryAnalysis(
                rewritten_query="What is the law of reflection?",
                language="en",
                standards=[],
                subjects=["physics"],
            ))
        elif schema is GraderResult:
            m.ainvoke = AsyncMock(return_value=GraderResult(relevant_doc_numbers=[1]))
        elif schema is GroundingCheckResult:
            m.ainvoke = AsyncMock(return_value=GroundingCheckResult(is_grounded=True, reason=""))
        return m

    mock_fast = MagicMock()
    mock_fast.with_structured_output.side_effect = make_structured_llm
    monkeypatch.setattr("app.graph.nodes.get_structured_llm", lambda temperature=0.0: mock_fast)

    mock_gen = MagicMock()
    mock_gen.ainvoke = AsyncMock(return_value=SimpleNamespace(
        content="The angle of incidence equals the angle of reflection 【1】."
    ))
    monkeypatch.setattr("app.graph.nodes.get_llm", lambda **kwargs: mock_gen)

    out = await run_rag_agent("What is the law of reflection?", [], scope={"standard": 10})
    assert out["refused"] is False
    assert all(c["standard"] == 10 for c in out["citations"])
    assert [c["n"] for c in out["citations"]] == [1]
    assert "[1]" in out["generation"]
    assert "【1】" not in out["generation"]

    # Now simulate grounding failing twice -> MUST refuse after 1 retry
    def make_ungrounded_llm(schema):
        m = MagicMock()
        if schema is QueryAnalysis:
            m.ainvoke = AsyncMock(return_value=QueryAnalysis(
                rewritten_query="What is the law of reflection?",
                language="en",
                standards=[],
                subjects=["science"],
            ))
        elif schema is GraderResult:
            m.ainvoke = AsyncMock(return_value=GraderResult(relevant_doc_numbers=[1]))
        elif schema is GroundingCheckResult:
            m.ainvoke = AsyncMock(return_value=GroundingCheckResult(is_grounded=False, reason="unsupported claim"))
        return m

    mock_fast_fail = MagicMock()
    mock_fast_fail.with_structured_output.side_effect = make_ungrounded_llm
    monkeypatch.setattr("app.graph.nodes.get_structured_llm", lambda temperature=0.0: mock_fast_fail)

    mock_gen_bad = MagicMock()
    mock_gen_bad.ainvoke = AsyncMock(return_value=SimpleNamespace(content="UNGROUNDED HALLUCINATION"))
    monkeypatch.setattr("app.graph.nodes.get_llm", lambda **kwargs: mock_gen_bad)

    out_refused = await run_rag_agent("What is the law of reflection?", [], scope={"standard": 10})
    assert out_refused["refused"] is True
    assert out_refused["citations"] == []
    assert "UNGROUNDED HALLUCINATION" not in out_refused["generation"]
    assert mock_gen_bad.ainvoke.await_count == 2  # initial generate + 1 retry


@pytest.mark.asyncio
async def test_chat_service_excludes_current_message_by_id_not_content(monkeypatch):
    from app.models import ChatMessage
    from app.chat.service import process_chat

    saved_messages = []

    async def fake_add_message(db, session_id, role, content, citations=None, refused=False):
        msg_id = f"msg-{len(saved_messages) + 1}"
        saved_messages.append(
            ChatMessage(id=msg_id, role=role, content=content, citations=citations, refused=refused, created_at="now")
        )
        return msg_id

    async def fake_get_history(db, session_id, user_id, limit=50):
        # Earlier user message has the IDENTICAL content "explain again"
        return [
            ChatMessage(id="old-1", role="user", content="explain again", created_at="t1"),
            ChatMessage(id="old-2", role="assistant", content="Previous explanation.", created_at="t2"),
            *saved_messages,
        ]

    captured_history = []

    async def fake_run_rag(question, chat_history, **kwargs):
        captured_history.extend(chat_history)
        return {"generation": "Grounded [1].", "citations": [], "refused": False}

    monkeypatch.setattr("app.chat.service.add_message", fake_add_message)
    monkeypatch.setattr("app.chat.service.get_session_history", fake_get_history)
    monkeypatch.setattr("app.chat.service.run_rag_agent", fake_run_rag)

    mock_cursor = MagicMock()
    mock_cursor.fetchone = AsyncMock(return_value={"title": "Session"})
    mock_db = MagicMock()
    mock_db.execute = AsyncMock(return_value=mock_cursor)

    stream = await process_chat(mock_db, "sess-1", "explain again", "user-1")
    events = [ev async for ev in stream]
    assert len(events) >= 2
    # Both old-1 ("explain again") and old-2 must remain in history; only current msg-1 excluded
    assert len(captured_history) == 2
    assert captured_history[0].content == "explain again"
