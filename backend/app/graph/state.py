"""State definition for the LangGraph RAG agent."""

from typing import TypedDict, List, Optional, Dict, Any
from langchain_core.documents import Document
from langchain_core.messages import BaseMessage


class GraphState(TypedDict):
    """State that flows through the LangGraph RAG agent nodes."""

    # Input
    question: str
    chat_history: List[BaseMessage]
    scope: dict
    mode: str

    # Query processing
    rewritten_query: str
    language: str
    query_en: Optional[str]
    query_gu: Optional[str]
    subject: Optional[str]
    filters: dict

    # Retrieval
    documents: List[Document]
    standard_fallback: bool

    # Generation
    generation: str
    citations: list
    quiz: Optional[Dict[str, Any]]
    verdict: Optional[str]

    # Control flow
    is_relevant: bool
    is_grounded: bool
    refused: bool
    retry_count: int
    grounding_feedback: Optional[str]
