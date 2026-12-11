"""LangGraph RAG agent - compiles the stateful async graph and provides a runner."""

import logging
import time
from typing import Optional
from langgraph.graph import StateGraph, END
from .state import GraphState
from .nodes import (
    rewrite_and_route,
    retrieve,
    grade_documents,
    generate,
    check_hallucination,
)

logger = logging.getLogger(__name__)


def _should_continue_after_retrieval(state: dict) -> str:
    """Route after retrieval: if no documents found, go to END (refusal already set)."""
    if state.get("refused", False):
        return "end"
    return "grade_documents"


def _should_continue_after_grading(state: dict) -> str:
    """Route after grading: if no relevant docs, go to END (refusal already set)."""
    if not state.get("is_relevant", False):
        return "end"
    return "generate"


def _should_continue_after_hallucination(state: dict) -> str:
    """Route after hallucination check: retry once if ungrounded, refuse and end otherwise."""
    if not state.get("is_grounded", True) and not state.get("refused", False) and state.get("retry_count", 0) <= 1:
        return "generate"
    return "end"


def build_rag_graph():
    """Build and compile the async LangGraph RAG agent."""
    workflow = StateGraph(GraphState)

    workflow.add_node("rewrite_and_route", rewrite_and_route)
    workflow.add_node("retrieve", retrieve)
    workflow.add_node("grade_documents", grade_documents)
    workflow.add_node("generate", generate)
    workflow.add_node("check_hallucination", check_hallucination)

    workflow.set_entry_point("rewrite_and_route")
    workflow.add_edge("rewrite_and_route", "retrieve")

    workflow.add_conditional_edges(
        "retrieve",
        _should_continue_after_retrieval,
        {
            "grade_documents": "grade_documents",
            "end": END,
        },
    )

    workflow.add_conditional_edges(
        "grade_documents",
        _should_continue_after_grading,
        {
            "generate": "generate",
            "end": END,
        },
    )

    workflow.add_edge("generate", "check_hallucination")

    workflow.add_conditional_edges(
        "check_hallucination",
        _should_continue_after_hallucination,
        {
            "generate": "generate",
            "end": END,
        },
    )

    graph = workflow.compile()
    logger.info("LangGraph RAG agent compiled successfully")
    return graph


rag_agent = build_rag_graph()

_NODE_TIMING_BUCKETS = {
    "rewrite_and_route": "rewrite",
    "rewrite_query": "rewrite",
    "extract_filters": "rewrite",
    "retrieve": "retrieve",
    "grade_documents": "grade",
    "generate": "generate",
    "check_hallucination": "grounding",
}


async def run_rag_agent(
    question: str,
    chat_history: list,
    scope: Optional[dict] = None,
    mode: str = "answer",
) -> dict:
    """Run the async RAG agent, log per-node timings, and return the final state."""
    resolved_mode = mode if mode in ("answer", "hint", "quiz", "check_answer") else "answer"
    initial_state = {
        "question": question,
        "chat_history": chat_history,
        "scope": scope or {},
        "mode": resolved_mode,
        "rewritten_query": "",
        "language": "en",
        "query_en": None,
        "query_gu": None,
        "subject": None,
        "filters": {},
        "documents": [],
        "standard_fallback": False,
        "generation": "",
        "citations": [],
        "quiz": None,
        "verdict": None,
        "is_relevant": False,
        "is_grounded": False,
        "refused": False,
        "retry_count": 0,
        "grounding_feedback": None,
    }

    node_timings_ms = {
        "rewrite": 0.0,
        "retrieve": 0.0,
        "grade": 0.0,
        "generate": 0.0,
        "grounding": 0.0,
    }
    final_state = dict(initial_state)
    total_t0 = time.perf_counter()
    step_t0 = total_t0
    async for update in rag_agent.astream(initial_state, stream_mode="updates"):
        now = time.perf_counter()
        elapsed_ms = (now - step_t0) * 1000.0
        step_t0 = now
        for node_name, patch in update.items():
            if isinstance(patch, dict):
                final_state.update(patch)
            bucket = _NODE_TIMING_BUCKETS.get(node_name)
            if bucket:
                node_timings_ms[bucket] = round(node_timings_ms[bucket] + elapsed_ms, 1)

    total_ms = round((time.perf_counter() - total_t0) * 1000.0, 1)
    logger.info(
        "RAG latency breakdown (ms): total=%.1f rewrite=%.1f retrieve=%.1f grade=%.1f generate=%.1f grounding=%.1f",
        total_ms,
        node_timings_ms["rewrite"],
        node_timings_ms["retrieve"],
        node_timings_ms["grade"],
        node_timings_ms["generate"],
        node_timings_ms["grounding"],
    )

    return {
        "generation": final_state.get("generation", ""),
        "citations": final_state.get("citations", []),
        "refused": final_state.get("refused", False),
        "language": final_state.get("language", "en"),
        "subject": final_state.get("subject"),
        "standard_fallback": final_state.get("standard_fallback", False),
        "mode": final_state.get("mode", resolved_mode),
        "quiz": final_state.get("quiz"),
        "verdict": final_state.get("verdict"),
        "latency_ms": total_ms,
        "node_timings_ms": node_timings_ms,
    }
