"""Unit and API contract tests for Phase 4 (modes, scope, quiz attempts, weak topics)."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.database import get_db
from app.graph.nodes import (
    AnswerCheckOutput,
    GroundingCheckResult,
    QueryAnalysis,
    QuizOutput,
    QuizQuestionOutput,
)
from app.graph.rag_graph import run_rag_agent
from app.main import app


SAMPLE_DOC = {
    "chunk_id": "c10-light",
    "text": (
        "The angle of incidence is equal to the angle of reflection. "
        "The incident ray, the normal to the mirror at the point of incidence, "
        "and the reflected ray all lie in the same plane. "
        "A concave mirror converges parallel light rays to its principal focus."
    ),
    "metadata": {
        "document_id": "std10-en-science",
        "textbook_name": "Science (Std 10, English)",
        "standard": 10,
        "subject": "science",
        "medium": "en",
        "page_number": 144,
        "official_url": "https://example.org/std10-science.pdf",
    },
    "rrf_score": 0.04,
}


def _mock_retrieval_and_fast(monkeypatch, *, grounded: bool = True, query: str = "laws of reflection"):
    async def fake_hybrid(q, filters, **kwargs):
        return ([SAMPLE_DOC], False)

    monkeypatch.setattr("app.chains.retriever.hybrid_search_with_meta", fake_hybrid)

    def make_structured(schema):
        m = MagicMock()
        if schema is QueryAnalysis:
            m.ainvoke = AsyncMock(return_value=QueryAnalysis(
                rewritten_query=query,
                language="en",
                standards=[],
                subjects=["science"],
            ))
        elif schema is GroundingCheckResult:
            m.ainvoke = AsyncMock(return_value=GroundingCheckResult(
                is_grounded=grounded,
                reason="" if grounded else "unsupported claim",
            ))
        return m

    mock_fast = MagicMock()
    mock_fast.with_structured_output.side_effect = make_structured
    monkeypatch.setattr("app.graph.nodes.get_structured_llm", lambda temperature=0.0: mock_fast)


@pytest.mark.asyncio
async def test_hint_mode_generates_guiding_hint_without_quiz_or_verdict(monkeypatch):
    _mock_retrieval_and_fast(monkeypatch, grounded=True)

    hint_text = (
        "Think about the ray striking the mirror and the normal drawn at the point of incidence [1]. "
        "How should the angle it makes coming in compare to the angle going out [1]?"
    )
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=SimpleNamespace(content=hint_text))
    monkeypatch.setattr("app.graph.nodes.get_llm", lambda **kwargs: mock_llm)

    out = await run_rag_agent(
        "What is the relation between angle of incidence and angle of reflection?",
        [],
        scope={"standard": 10},
        mode="hint",
    )
    assert out["refused"] is False
    assert out["mode"] == "hint"
    assert out["quiz"] is None
    assert out["verdict"] is None
    assert "[1]" in out["generation"]
    assert "equal to" not in out["generation"].lower()


@pytest.mark.asyncio
async def test_quiz_mode_normalizes_contract_and_refuses_if_ungrounded(monkeypatch):
    _mock_retrieval_and_fast(monkeypatch, grounded=True)

    raw_quiz = QuizOutput(
        intro="Here is a 2-question quiz on reflection.",
        topic="Light: reflection",
        standard=10,
        subject="physics",  # should normalize to 'science' for Std 10
        questions=[
            QuizQuestionOutput(
                id="q1",
                type="mcq",
                question="How does the angle of incidence compare to the angle of reflection?",
                options=["Greater", "Equal", "Half", "Zero"],
                answer="B",  # single letter should resolve to clean option "Equal"
                explanation="The angle of incidence equals the angle of reflection.",
                citation_n=99,  # out-of-range citation_n should clamp to 1
            ),
            QuizQuestionOutput(
                id="q2",
                type="short",
                question="Which mirror converges parallel light rays to its principal focus?",
                options=["dummy"],  # should be omitted for short type
                answer="A concave mirror",
                explanation="A concave mirror converges parallel rays.",
                citation_n=1,
            ),
        ],
    )

    mock_structured_gen = MagicMock()
    mock_structured_gen.ainvoke = AsyncMock(return_value=raw_quiz)
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = mock_structured_gen
    monkeypatch.setattr("app.graph.nodes.get_llm", lambda **kwargs: mock_llm)

    out = await run_rag_agent(
        "Quiz me on laws of reflection",
        [],
        scope={"standard": 10},
        mode="quiz",
    )
    assert out["refused"] is False
    assert out["mode"] == "quiz"
    assert out["verdict"] is None
    assert "\n" not in out["generation"]
    assert "[1]" in out["generation"]
    quiz = out["quiz"]
    assert quiz is not None
    assert quiz["standard"] == 10
    assert quiz["subject"] == "science"
    assert len(quiz["questions"]) == 2
    q1, q2 = quiz["questions"]
    assert q1["answer"] == "Equal"
    assert q1["citation_n"] == 1
    assert "options" in q1 and len(q1["options"]) == 4
    assert "options" not in q2

    # Ungrounded after 1 retry -> refused=True and quiz cleared
    _mock_retrieval_and_fast(monkeypatch, grounded=False)
    out_refused = await run_rag_agent("Quiz me on laws of reflection", [], scope={"standard": 10}, mode="quiz")
    assert out_refused["refused"] is True
    assert out_refused["quiz"] is None
    assert out_refused["citations"] == []


@pytest.mark.asyncio
async def test_check_answer_mode_returns_verdict_and_citations(monkeypatch):
    _mock_retrieval_and_fast(monkeypatch, grounded=True)

    mock_structured_gen = MagicMock()
    mock_structured_gen.ainvoke = AsyncMock(return_value=AnswerCheckOutput(
        verdict="incorrect",
        explanation=(
            "Your answer is incorrect. The angle of incidence is equal to the angle of reflection, "
            "not twice as large [1]."
        ),
    ))
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = mock_structured_gen
    monkeypatch.setattr("app.graph.nodes.get_llm", lambda **kwargs: mock_llm)

    out = await run_rag_agent(
        "Question: State the law of reflection. Student answer: Angle of incidence is twice the angle of reflection.",
        [],
        scope={"standard": 10},
        mode="check_answer",
    )
    assert out["refused"] is False
    assert out["mode"] == "check_answer"
    assert out["verdict"] == "incorrect"
    assert out["quiz"] is None
    assert "[1]" in out["generation"]
    assert out["citations"][0]["n"] == 1


@pytest.mark.asyncio
async def test_chat_stream_contract_mode_and_scope(monkeypatch):
    captured_calls = []

    saved_extras = []

    async def fake_add_message(db, session_id, role, content, citations=None, refused=False, extra=None):
        if role == "assistant":
            saved_extras.append(extra)
        return "msg-1"

    async def fake_get_history(db, session_id, user_id, limit=50):
        return []

    async def fake_run_rag(question, chat_history, scope=None, mode="answer"):
        captured_calls.append({"question": question, "scope": scope, "mode": mode})
        quiz_payload = (
            {
                "topic": "Light: reflection",
                "standard": 10,
                "subject": "science",
                "questions": [{
                    "id": "q1",
                    "type": "short",
                    "question": "State the law of reflection.",
                    "answer": "Angle of incidence equals angle of reflection.",
                    "explanation": "Direct law.",
                    "citation_n": 1,
                }],
            }
            if mode == "quiz"
            else None
        )
        return {
            "generation": "Angle of incidence equals angle of reflection [1].",
            "citations": [{
                "n": 1,
                "document_id": "std10-en-science",
                "textbook_name": "Science (Std 10, English)",
                "standard": 10,
                "subject": "science",
                "medium": "en",
                "page_number": 144,
                "snippet": "The angle of incidence is equal...",
                "official_url": None,
            }],
            "refused": False,
            "mode": mode,
            "quiz": quiz_payload,
            "verdict": None,
        }

    monkeypatch.setattr("app.chat.router.get_current_user", AsyncMock(return_value={"id": "user-1"}))
    monkeypatch.setattr("app.chat.service.add_message", fake_add_message)
    monkeypatch.setattr("app.chat.service.get_session_history", fake_get_history)
    monkeypatch.setattr("app.chat.service.update_session_title", AsyncMock())
    monkeypatch.setattr("app.chat.service.run_rag_agent", fake_run_rag)

    mock_cursor = MagicMock()
    mock_cursor.fetchone = AsyncMock(return_value={"title": "New Chat"})
    mock_db = MagicMock()
    mock_db.execute = AsyncMock(return_value=mock_cursor)

    async def override_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1) Explicit mode + scope.standard
            r1 = await client.post("/api/chat/stream", json={
                "session_id": "sess-1",
                "content": "Quiz me on light reflection",
                "mode": "quiz",
                "scope": {"standard": 10},
            })
            assert r1.status_code == 200
            done_events = []
            for line in r1.text.splitlines():
                if line.startswith("data: "):
                    ev = json.loads(line[6:])
                    if ev.get("event") == "done":
                        done_events.append(ev["data"])
            assert len(done_events) == 1
            d1 = done_events[0]
            assert set(d1.keys()) >= {"citations", "refused", "session_title", "mode", "quiz", "verdict"}
            assert d1["mode"] == "quiz"
            assert d1["quiz"]["standard"] == 10
            assert d1["verdict"] is None

            # 2) Omitted mode and omitted scope
            r2 = await client.post("/api/chat/stream", json={
                "session_id": "sess-1",
                "content": "What is reflection?",
            })
            assert r2.status_code == 200

        assert captured_calls[0] == {"question": "Quiz me on light reflection", "scope": {"standard": 10}, "mode": "quiz"}
        assert captured_calls[1] == {"question": "What is reflection?", "scope": {}, "mode": "answer"}
        # the quiz payload is saved with the message so a reloaded chat shows the quiz card again
        assert saved_extras[0]["mode"] == "quiz" and saved_extras[0]["quiz"]["standard"] == 10
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_quiz_attempts_and_weak_topics_endpoints(monkeypatch):
    mock_db = MagicMock()
    executed_queries = []

    async def fake_execute(query, params=None):
        executed_queries.append((query, params))
        cur = MagicMock()
        if "SELECT user_id FROM sessions" in query:
            cur.fetchone = AsyncMock(return_value={"user_id": "user-1"})
        elif "FROM quiz_attempts" in query:
            cur.fetchall = AsyncMock(return_value=[
                {"standard": 10, "subject": "science", "topic": "Light: reflection", "attempts": 2, "avg_score": 0.4},
                {"standard": 10, "subject": "science", "topic": "Acids and Bases", "attempts": 1, "avg_score": 0.6},
            ])
        return cur

    mock_db.execute = AsyncMock(side_effect=fake_execute)
    mock_db.commit = AsyncMock()

    async def override_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Unauthenticated check before mocking auth
            unauth = await client.get("/api/progress/weak-topics")
            assert unauth.status_code == 401

            monkeypatch.setattr("app.progress.router.get_current_user", AsyncMock(return_value={"id": "user-1"}))

            # Validation: score > total -> 422
            bad = await client.post("/api/quiz/attempts", json={
                "session_id": "sess-1",
                "standard": 10,
                "subject": "science",
                "topic": "Light: reflection",
                "score": 6,
                "total": 5,
            })
            assert bad.status_code == 422

            # Valid save -> 201 {id}
            ok = await client.post("/api/quiz/attempts", json={
                "session_id": "sess-1",
                "standard": 10,
                "subject": "science",
                "topic": "Light: reflection",
                "score": 3,
                "total": 5,
            })
            assert ok.status_code == 201
            assert "id" in ok.json() and ok.json()["id"]

            # Populated weak topics -> ordered worst first with exact fields
            wt = await client.get("/api/progress/weak-topics")
            assert wt.status_code == 200
            data = wt.json()
            assert data == [
                {"standard": 10, "subject": "science", "topic": "Light: reflection", "attempts": 2, "avg_score": 0.4},
                {"standard": 10, "subject": "science", "topic": "Acids and Bases", "attempts": 1, "avg_score": 0.6},
            ]
            weak_sql = [q for q, _ in executed_queries if "FROM quiz_attempts" in q][0]
            assert "INTERVAL '30 days'" in weak_sql
            assert "ORDER BY avg_score ASC" in weak_sql
            assert "LIMIT %s" in weak_sql

            # Empty weak topics -> []
            async def empty_execute(query, params=None):
                cur = MagicMock()
                cur.fetchall = AsyncMock(return_value=[])
                return cur

            mock_db.execute = AsyncMock(side_effect=empty_execute)
            wt_empty = await client.get("/api/progress/weak-topics")
            assert wt_empty.status_code == 200
            assert wt_empty.json() == []
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_daily_message_limit_enforced_per_user_ist(monkeypatch):
    from app.config import settings

    executed_sql = []
    mock_db = MagicMock()

    async def fake_execute(query, params=None):
        executed_sql.append((query, params))
        cur = MagicMock()
        if "FROM messages" in query:
            cur.fetchone = AsyncMock(return_value={"cnt": 50})
        else:
            cur.fetchone = AsyncMock(return_value={"title": "New Chat"})
        return cur

    mock_db.execute = AsyncMock(side_effect=fake_execute)
    mock_rag = AsyncMock()
    monkeypatch.setattr("app.chat.router.get_current_user", AsyncMock(return_value={"id": "user-limit"}))
    monkeypatch.setattr("app.chat.service.run_rag_agent", mock_rag)
    monkeypatch.setattr(settings, "DAILY_MESSAGE_LIMIT", 50)

    async def override_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            blocked = await client.post("/api/chat/stream", json={
                "session_id": "sess-1",
                "content": "One message too many",
                "mode": "answer",
            })
            assert blocked.status_code == 429
            assert blocked.json()["detail"] == "Daily limit reached, try again tomorrow"
            assert mock_rag.await_count == 0

            count_sql, count_params = executed_sql[0]
            assert "FROM messages" in count_sql
            assert "s.user_id = %s" in count_sql
            assert "m.role = 'user'" in count_sql
            assert "Asia/Kolkata" in count_sql
            assert count_params == ("user-limit",)

            # Under limit (49 < 50) succeeds
            async def allow_execute(query, params=None):
                cur = MagicMock()
                if "FROM messages" in query:
                    cur.fetchone = AsyncMock(return_value={"cnt": 49})
                else:
                    cur.fetchone = AsyncMock(return_value={"title": "Allowed"})
                return cur

            mock_db.execute = AsyncMock(side_effect=allow_execute)
            monkeypatch.setattr("app.chat.service.add_message", AsyncMock(return_value="m1"))
            monkeypatch.setattr("app.chat.service.get_session_history", AsyncMock(return_value=[]))
            mock_rag.return_value = {
                "generation": "Grounded [1].",
                "citations": [],
                "refused": False,
                "mode": "answer",
                "quiz": None,
                "verdict": None,
            }
            allowed = await client.post("/api/chat/stream", json={
                "session_id": "sess-1",
                "content": "Within limit",
                "mode": "answer",
            })
            assert allowed.status_code == 200
            assert mock_rag.await_count == 1
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_run_rag_agent_logs_and_returns_node_timings(monkeypatch, caplog):
    _mock_retrieval_and_fast(monkeypatch, grounded=True)
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=SimpleNamespace(content="Grounded answer [1]."))
    monkeypatch.setattr("app.graph.nodes.get_llm", lambda **kwargs: mock_llm)

    with caplog.at_level("INFO"):
        out = await run_rag_agent("What is reflection?", [], scope={"standard": 10}, mode="answer")

    timings = out.get("node_timings_ms")
    assert set(timings.keys()) == {"rewrite", "retrieve", "grade", "generate", "grounding"}
    assert all(isinstance(v, float) and v >= 0.0 for v in timings.values())
    assert out["latency_ms"] >= 0.0
    assert any("RAG latency breakdown (ms):" in rec.message for rec in caplog.records)


@pytest.mark.asyncio
async def test_no_grader_passes_full_chunks_to_generate_and_handles_refusals(monkeypatch):
    tail_fact = "TAIL_KEYWORD_KOHLRAUSCH_LAW_PAST_700"
    long_doc = {
        "chunk_id": "c12-chem-65",
        "text": ("Intro filler words. " * 45) + tail_fact,
        "metadata": {"document_id": "std12-en-chemistry-p1", "textbook_name": "Chemistry", "standard": 12, "subject": "chemistry", "medium": "en", "page_number": 65},
        "rrf_score": 0.04,
    }
    assert len(long_doc["text"]) > 700

    # 1) Non-empty retrieval -> full chunk passes straight to generate (0 grader calls)
    async def fake_hybrid_hit(q, filters, **kwargs):
        return ([long_doc], False)

    monkeypatch.setattr("app.chains.retriever.hybrid_search_with_meta", fake_hybrid_hit)
    mock_struct_ground = MagicMock()
    mock_struct_ground.ainvoke = AsyncMock(return_value=GroundingCheckResult(is_grounded=True, reason=""))
    mock_fast = MagicMock()
    mock_fast.with_structured_output.side_effect = lambda schema: (
        mock_struct_ground if schema is GroundingCheckResult
        else (_ for _ in ()).throw(AssertionError(f"Unexpected helper schema {schema}"))
    )
    monkeypatch.setattr("app.graph.nodes.get_structured_llm", lambda temperature=0.0: mock_fast)

    gen_prompts = []
    mock_gen = MagicMock()

    async def fake_gen(pv):
        gen_prompts.append(str(pv))
        return SimpleNamespace(content="Kohlrausch's law answer [1].")

    mock_gen.ainvoke = AsyncMock(side_effect=fake_gen)
    monkeypatch.setattr("app.graph.nodes.get_llm", lambda **kwargs: mock_gen)

    ok = await run_rag_agent("What is Kohlrausch law?", [], scope={"standard": 12}, mode="answer")
    assert ok["refused"] is False
    assert tail_fact in gen_prompts[0]

    # 2) Generator emits REFUSE when retrieved chunks are all irrelevant -> refuses cleanly
    mock_gen.ainvoke = AsyncMock(return_value=SimpleNamespace(content="REFUSE"))
    ref_model = await run_rag_agent("Who won IPL 2024?", [], scope={"standard": 12}, mode="answer")
    assert ref_model["refused"] is True
    assert ref_model["citations"] == []

    # 3) Zero retrieved chunks -> refuses immediately without calling generate or grounding
    async def fake_hybrid_empty(q, filters, **kwargs):
        return ([], False)

    monkeypatch.setattr("app.chains.retriever.hybrid_search_with_meta", fake_hybrid_empty)
    mock_gen.ainvoke.reset_mock()
    ref_empty = await run_rag_agent("Unknown empty query", [], scope={"standard": 10}, mode="answer")
    assert ref_empty["refused"] is True
    assert ref_empty["citations"] == []
    assert mock_gen.ainvoke.await_count == 0


def test_helper_llm_primary_defaults_to_modal(monkeypatch):
    from app.config import Settings

    monkeypatch.delenv("HELPER_LLM_PRIMARY", raising=False)
    assert Settings(_env_file=None).HELPER_LLM_PRIMARY == "modal"


@pytest.mark.parametrize("provider,primary_type", [("groq", "ChatGroq"), ("modal", "ChatOpenAI")])
def test_helper_primary_order_and_low_reasoning_effort(monkeypatch, provider, primary_type):
    from app.chains.llm import get_llm, get_structured_llm
    from app.config import settings

    monkeypatch.setattr(settings, "GROQ_API_KEY", "test-groq-key")
    monkeypatch.setattr(settings, "MODAL_LLM_URL", "https://modal.example/v1")
    monkeypatch.setattr(settings, "MODAL_LLM_API_KEY", "test-modal-key")
    monkeypatch.setattr(settings, "HELPER_LLM_PRIMARY", provider)

    helper_llm = get_structured_llm(temperature=0.0)
    assert type(helper_llm.runnable).__name__ == primary_type
    assert {type(model).__name__ for model in [helper_llm.runnable, *helper_llm.fallbacks]} == {
        "ChatGroq", "ChatOpenAI",
    }
    assert helper_llm.runnable.reasoning_effort == "low"
    assert helper_llm.fallbacks[0].reasoning_effort == "low"

    monkeypatch.setattr(settings, "MODAL_LLM_FOR_ANSWERS", False)
    groq_answer_llm = get_llm(temperature=0.2, streaming=False)
    assert groq_answer_llm.reasoning_effort is None

    monkeypatch.setattr(settings, "MODAL_LLM_FOR_ANSWERS", True)
    modal_answer_llm = get_llm(temperature=0.2, streaming=False)
    assert modal_answer_llm.runnable.reasoning_effort is None
    assert modal_answer_llm.fallbacks[0].reasoning_effort is None

    monkeypatch.setattr(settings, "MODAL_LLM_URL", "")
    assert type(get_structured_llm()).__name__ == "ChatGroq"


@pytest.mark.parametrize("primary,fallback", [("modal", "groq"), ("groq", "modal")])
def test_structured_helper_falls_back_with_the_same_schema(monkeypatch, primary, fallback):
    from langchain_core.runnables import RunnableLambda
    from langchain_groq import ChatGroq
    from langchain_openai import ChatOpenAI

    from app.chains.llm import get_structured_llm
    from app.config import settings

    monkeypatch.setattr(settings, "GROQ_API_KEY", "test-groq-key")
    monkeypatch.setattr(settings, "MODAL_LLM_URL", "https://modal.example/v1")
    monkeypatch.setattr(settings, "MODAL_LLM_API_KEY", "test-modal-key")
    monkeypatch.setattr(settings, "HELPER_LLM_PRIMARY", primary)
    calls = []

    def bind(provider):
        def with_schema(_model, schema, **_kwargs):
            assert schema is QuizOutput

            def invoke(_input):
                calls.append(provider)
                if provider == primary:
                    raise RuntimeError("test provider unavailable")
                return provider

            return RunnableLambda(invoke)

        return with_schema

    monkeypatch.setattr(ChatGroq, "with_structured_output", bind("groq"))
    monkeypatch.setattr(ChatOpenAI, "with_structured_output", bind("modal"))
    assert get_structured_llm().with_structured_output(QuizOutput).invoke("test") == fallback
    assert calls == [primary, fallback]


@pytest.mark.asyncio
async def test_quiz_empty_questions_rejected_retried_and_refused(monkeypatch):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        QuizOutput(
            intro="Here is a quiz [1].",
            topic="Reflection",
            standard=10,
            subject="science",
            questions=[],
        )

    _mock_retrieval_and_fast(monkeypatch, grounded=True)
    empty_quiz = QuizOutput.model_construct(
        intro="Only one topic is covered in Context.",
        topic="Reflection",
        standard=10,
        subject="science",
        questions=[],
    )
    valid_quiz = QuizOutput(
        intro="Here is a 1-question quiz on reflection [1].",
        topic="Light: reflection",
        standard=10,
        subject="science",
        questions=[
            QuizQuestionOutput(
                id="q1",
                type="short",
                question="How does the angle of incidence compare to the angle of reflection?",
                options=None,
                answer="They are equal.",
                explanation="The angle of incidence is equal to the angle of reflection.",
                citation_n=1,
            )
        ],
    )

    mock_structured_gen = MagicMock()
    mock_structured_gen.ainvoke = AsyncMock(side_effect=[empty_quiz, valid_quiz])
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = mock_structured_gen
    monkeypatch.setattr("app.graph.nodes.get_llm", lambda **kwargs: mock_llm)

    # First attempt empty -> retried once and succeeds on valid second attempt
    out_recovered = await run_rag_agent("Quiz me on reflection and refraction", [], scope={"standard": 10}, mode="quiz")
    assert out_recovered["refused"] is False
    assert len(out_recovered["quiz"]["questions"]) == 1
    assert mock_structured_gen.ainvoke.await_count == 2

    # Two empty attempts in a row -> refused=True and quiz=None (never leaks questions=[])
    mock_structured_gen.ainvoke = AsyncMock(side_effect=[empty_quiz, empty_quiz])
    out_refused = await run_rag_agent("Quiz me on reflection and refraction", [], scope={"standard": 10}, mode="quiz")
    assert out_refused["refused"] is True
    assert out_refused["quiz"] is None
    assert out_refused["citations"] == []


@pytest.mark.asyncio
async def test_zero_valid_citations_in_answer_hint_check_retries_then_refuses(monkeypatch):
    for mode in ("answer", "hint", "check_answer"):
        _mock_retrieval_and_fast(monkeypatch, grounded=True)
        # Keep handle on grounding checker mock to verify LLM grounding isn't even passed un-cited output
        mock_llm = MagicMock()
        if mode == "check_answer":
            # Out-of-range [99] and uncited explanation both have 0 valid [n] markers
            no_cit = AnswerCheckOutput(verdict="correct", explanation="Your answer matches the law.")
            bad_cit = AnswerCheckOutput(verdict="correct", explanation="Your answer matches the law [99].")
            good_cit = AnswerCheckOutput(verdict="correct", explanation="Your answer matches the law [1].")
            mock_struct = MagicMock()
            mock_struct.ainvoke = AsyncMock(side_effect=[no_cit, good_cit])
            mock_llm.with_structured_output.return_value = mock_struct
            target_mock = mock_struct
        else:
            no_cit = SimpleNamespace(content="The angle of incidence equals the angle of reflection.")
            bad_cit = SimpleNamespace(content="The angle of incidence equals the angle of reflection [99].")
            good_cit = SimpleNamespace(content="The angle of incidence equals the angle of reflection [1].")
            mock_llm.ainvoke = AsyncMock(side_effect=[no_cit, good_cit])
            target_mock = mock_llm
        monkeypatch.setattr("app.graph.nodes.get_llm", lambda **kwargs: mock_llm)

        # Retry once and succeed when second attempt provides valid [1]
        out_ok = await run_rag_agent("What is reflection?", [], scope={"standard": 10}, mode=mode)
        assert out_ok["refused"] is False
        assert "[1]" in out_ok["generation"]
        assert target_mock.ainvoke.await_count == 2

        # Retry once and refuse cleanly if both attempts lack valid [n] markers (including invalid [99])
        target_mock.ainvoke = AsyncMock(side_effect=[bad_cit, no_cit])
        out_ref = await run_rag_agent("What is reflection?", [], scope={"standard": 10}, mode=mode)
        assert out_ref["refused"] is True
        assert out_ref["citations"] == []
        assert out_ref["quiz"] is None
        assert out_ref["verdict"] is None
        assert target_mock.ainvoke.await_count == 2


@pytest.mark.asyncio
async def test_get_llm_and_generate_forward_reasoning_effort_and_max_tokens(monkeypatch):
    from app.chains.llm import get_llm
    from app.config import settings

    monkeypatch.setattr(settings, "GROQ_API_KEY", "test-groq-key")
    monkeypatch.setattr(settings, "MODAL_LLM_URL", "https://modal.example/v1")
    monkeypatch.setattr(settings, "MODAL_LLM_API_KEY", "test-modal-key")

    monkeypatch.setattr(settings, "MODAL_LLM_FOR_ANSWERS", False)
    groq_only = get_llm(temperature=0.2, streaming=False, reasoning_effort="low", max_tokens=700)
    assert groq_only.reasoning_effort == "low"
    assert groq_only.max_tokens == 700

    monkeypatch.setattr(settings, "MODAL_LLM_FOR_ANSWERS", True)
    modal_first = get_llm(temperature=0.1, streaming=False, reasoning_effort="low", max_tokens=1200)
    assert modal_first.runnable.reasoning_effort == "low"
    assert modal_first.runnable.max_tokens == 1200
    assert modal_first.fallbacks[0].reasoning_effort == "low"
    assert modal_first.fallbacks[0].max_tokens == 1200

    _mock_retrieval_and_fast(monkeypatch, grounded=True)
    seen_calls = []
    valid_quiz = QuizOutput(
        intro="Quiz [1].",
        topic="Reflection",
        standard=10,
        subject="science",
        questions=[
            QuizQuestionOutput(
                id="q1",
                type="short",
                question="What is the law of reflection?",
                options=None,
                answer="Angle i equals angle r.",
                explanation="Angle of incidence equals angle of reflection.",
                citation_n=1,
            )
        ],
    )
    valid_check = AnswerCheckOutput(verdict="correct", explanation="Correct [1].")

    def fake_get_llm(**kwargs):
        seen_calls.append(kwargs)
        mock_llm = MagicMock()
        mock_llm.ainvoke = AsyncMock(return_value=SimpleNamespace(content="Answer [1]."))

        def with_schema(schema, **_wkwargs):
            mock_struct = MagicMock()
            result = valid_quiz if schema is QuizOutput else valid_check
            mock_struct.ainvoke = AsyncMock(return_value=result)
            return mock_struct

        mock_llm.with_structured_output.side_effect = with_schema
        return mock_llm

    monkeypatch.setattr("app.graph.nodes.get_llm", fake_get_llm)

    await run_rag_agent("What is reflection?", [], scope={"standard": 10}, mode="answer")
    await run_rag_agent("What is reflection?", [], scope={"standard": 10}, mode="hint")
    await run_rag_agent("Quiz me", [], scope={"standard": 10}, mode="quiz")
    await run_rag_agent("My answer: i = r", [], scope={"standard": 10}, mode="check_answer")

    # Quiz gets max_tokens=1200; answer, hint, check_answer get 700; all use reasoning_effort="low"
    assert [c["max_tokens"] for c in seen_calls] == [700, 700, 1200, 700]
    assert all(c["reasoning_effort"] == "low" for c in seen_calls)


@pytest.mark.asyncio
async def test_mode_fixes_router_refusal_schemas_and_retry_feedback(monkeypatch):
    from langchain_core.documents import Document
    from pydantic import ValidationError

    from app.graph.nodes import generate, rewrite_and_route

    # 1) Refusal outputs with omitted fields validate cleanly when can_answer=False
    assert QuizOutput(can_answer=False).can_answer is False
    assert AnswerCheckOutput(can_answer=False).can_answer is False
    with pytest.raises(ValidationError):
        QuizOutput(can_answer=True, questions=[])

    # 2) Plain English answer/hint skip router LLM; quiz and check_answer invoke QueryAnalysis
    monkeypatch.setattr(
        "app.graph.nodes.get_structured_llm",
        MagicMock(side_effect=AssertionError("Router LLM must skip plain EN answer/hint")),
    )
    assert (await rewrite_and_route({"question": "What is Ohm's law?", "chat_history": [], "scope": {"standard": 10}, "mode": "answer"}))["rewritten_query"] == "What is Ohm's law?"
    assert (await rewrite_and_route({"question": "What is Ohm's law?", "chat_history": [], "scope": {"standard": 10}, "mode": "hint"}))["rewritten_query"] == "What is Ohm's law?"

    router_calls = []
    mock_router_struct = MagicMock()
    mock_router_struct.ainvoke = AsyncMock(side_effect=[
        QueryAnalysis(rewritten_query="Quiz me on the van't Hoff factor and Kohlrausch's law", language="en", standards=[], subjects=["chemistry"]),
        QueryAnalysis(rewritten_query="phase relationship purely inductive AC circuit", language="en", standards=[], subjects=["physics"]),
    ])
    mock_router = MagicMock()
    mock_router.with_structured_output.side_effect = lambda schema: (router_calls.append(schema), mock_router_struct)[1]
    monkeypatch.setattr("app.graph.nodes.get_structured_llm", lambda temperature=0.0: mock_router)

    rw_quiz = await rewrite_and_route({"question": "Quiz me on the van't Hoff factor and Kohlrausch's law", "chat_history": [], "scope": {"standard": 12}, "mode": "quiz"})
    rw_chk = await rewrite_and_route({
        "question": "Question: Purely inductive AC circuit?\nStudent's answer: current leads voltage",
        "chat_history": [],
        "scope": {"standard": 12},
        "mode": "check_answer",
    })
    assert len(router_calls) == 2 and all(s is QueryAnalysis for s in router_calls)
    assert rw_quiz["rewritten_query"] == "van't Hoff factor and Kohlrausch's law"
    assert rw_chk["rewritten_query"] == "phase relationship purely inductive AC circuit"

    # 3) Scoped retry feedback leaves answer mode unchanged while dropping REFUSE trap in hint/check_answer
    doc = Document(page_content=SAMPLE_DOC["text"], metadata=SAMPLE_DOC["metadata"])
    captured = {}

    def fake_get_llm(**kwargs):
        mock_llm = MagicMock()

        async def cap_plain(pv):
            captured[mode_cur] = str(pv)
            return SimpleNamespace(content="Grounded [1].")

        def with_schema(schema, **_wkwargs):
            ms = MagicMock()

            async def cap_chk(pv):
                captured[mode_cur] = str(pv)
                return AnswerCheckOutput(verdict="correct", explanation="Correct [1].")

            ms.ainvoke = AsyncMock(side_effect=cap_chk)
            return ms

        mock_llm.ainvoke = AsyncMock(side_effect=cap_plain)
        mock_llm.with_structured_output.side_effect = with_schema
        return mock_llm

    monkeypatch.setattr("app.graph.nodes.get_llm", fake_get_llm)
    for mode_cur in ("answer", "hint", "check_answer"):
        await generate({
            "question": "What is reflection?",
            "language": "en",
            "mode": mode_cur,
            "documents": [doc],
            "chat_history": [],
            "scope": {"standard": 10},
            "grounding_feedback": "Response has zero valid inline [n] citation markers.",
        })

    assert "if NONE of the Context excerpts contain the answer, respond with ONLY: REFUSE." in captured["answer"]
    assert "contain the answer, respond with ONLY: REFUSE" not in captured["hint"]
    assert "respond with ONLY: REFUSE" not in captured["check_answer"]


