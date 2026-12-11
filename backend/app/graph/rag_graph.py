"""LangGraph RAG agent - compiles the stateful async graph and provides a runner."""

import logging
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


async def run_rag_agent(
    question: str,
    chat_history: list,
    scope: Optional[dict] = None,
    mode: str = "answer",
) -> dict:
    """Run the async RAG agent and return the final state."""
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

    final_state = await rag_agent.ainvoke(initial_state)

    return {
        "generation": final_state.get("generation", ""),
        "citations": final_state.get("citations", []),
        "refused": final_state.get("refused", False),
        "language": final_state.get("language", "en"),
        "standard_fallback": final_state.get("standard_fallback", False),
        "mode": final_state.get("mode", resolved_mode),
        "quiz": final_state.get("quiz"),
        "verdict": final_state.get("verdict"),
    }
