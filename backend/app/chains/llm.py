"""LangChain chat models for answers and helper calls."""

from typing import Optional

from langchain_core.runnables import RunnableWithFallbacks
from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI

from ..config import settings


class _ChatWithFallbacks(RunnableWithFallbacks):
    """Apply the same output schema to each provider before trying the fallback."""

    def with_structured_output(self, schema, **kwargs):
        primary = self.runnable.with_structured_output(schema, **kwargs)
        return primary.with_fallbacks([
            model.with_structured_output(schema, **kwargs) for model in self.fallbacks
        ])


def _with_modal(
    groq: ChatGroq,
    temperature: float,
    streaming: bool,
    reasoning_effort: Optional[str] = None,
    max_tokens: Optional[int] = None,
    *,
    modal_first: bool = True,
) -> ChatGroq | _ChatWithFallbacks:
    if not settings.MODAL_LLM_URL:
        return groq
    if not settings.MODAL_LLM_API_KEY:
        raise ValueError("MODAL_LLM_API_KEY is required when MODAL_LLM_URL is set.")

    modal_kwargs: dict = {}
    if reasoning_effort is not None:
        modal_kwargs["reasoning_effort"] = reasoning_effort
    if max_tokens is not None:
        modal_kwargs["max_tokens"] = max_tokens
    modal = ChatOpenAI(
        base_url=settings.MODAL_LLM_URL,
        api_key=settings.MODAL_LLM_API_KEY,
        model=settings.MODAL_LLM_MODEL,
        temperature=temperature,
        streaming=streaming,
        timeout=180,
        max_retries=0,
        **modal_kwargs,
    )
    primary, fallback = (modal, groq) if modal_first else (groq, modal)
    return _ChatWithFallbacks(runnable=primary, fallbacks=[fallback])


def get_llm(
    temperature: float = 0.2,
    streaming: bool = True,
    reasoning_effort: Optional[str] = None,
    max_tokens: Optional[int] = None,
) -> ChatGroq | _ChatWithFallbacks:
    groq_kwargs: dict = {}
    if reasoning_effort is not None:
        groq_kwargs["reasoning_effort"] = reasoning_effort
    if max_tokens is not None:
        groq_kwargs["max_tokens"] = max_tokens
    groq = ChatGroq(
        api_key=settings.GROQ_API_KEY,
        model=settings.GROQ_MODEL,
        temperature=temperature,
        streaming=streaming,
        **groq_kwargs,
    )
    return (
        _with_modal(
            groq,
            temperature,
            streaming,
            reasoning_effort=reasoning_effort,
            max_tokens=max_tokens,
        )
        if settings.MODAL_LLM_FOR_ANSWERS
        else groq
    )


def get_structured_llm(
    temperature: float = 0.0,
    reasoning_effort: Optional[str] = "low",
) -> ChatGroq | _ChatWithFallbacks:
    groq = ChatGroq(
        api_key=settings.GROQ_API_KEY,
        model=settings.GROQ_FAST_MODEL,
        temperature=temperature,
        streaming=False,
        reasoning_effort=reasoning_effort,
    )
    return _with_modal(
        groq, temperature, False, reasoning_effort=reasoning_effort,
        modal_first=settings.HELPER_LLM_PRIMARY == "modal",
    )
