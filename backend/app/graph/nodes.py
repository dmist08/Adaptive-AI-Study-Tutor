"""Async node functions for the LangGraph RAG agent."""

import asyncio
import logging
from typing import List, Literal, Optional
from langchain_core.documents import Document
from pydantic import BaseModel, Field
from ..chains.llm import get_llm, get_structured_llm
from ..chains.retriever import HybridRetriever
from ..chains.prompts import (
    rag_prompt,
    rewrite_route_prompt,
    batch_grader_prompt,
    hallucination_prompt,
)

logger = logging.getLogger(__name__)

# Filter vocabulary, same as sources.yaml
STANDARDS = {9, 10, 11, 12}
SUBJECTS = {"maths", "science", "social_science", "physics", "chemistry", "biology"}

REFUSAL_MESSAGES = {
    "en": (
        "The requested information is unavailable in the provided "
        "Gujarat State Board textbooks."
    ),
    "gu": (
        "પૂછવામાં આવેલી માહિતી ઉપલબ્ધ ગુજરાત રાજ્ય બોર્ડનાં "
        "પાઠ્યપુસ્તકોમાં મળી નથી."
    ),
    "gujlish": (
        "Aapeli mahiti Gujarat State Board ni textbooks ma available nathi."
    ),
}
REFUSAL_MESSAGE = REFUSAL_MESSAGES["en"]

LANGUAGE_INSTRUCTIONS = {
    "en": "Answer in clear English.",
    "gu": "Answer completely in natural, clear Gujarati script (ગુજરાતી). Use standard Gujarati textbook terminology.",
    "gujlish": (
        "Answer in Gujlish (conversational Gujarati written in the Latin alphabet mixed with English), "
        "keeping scientific and technical terms in English."
    ),
}

STANDARD_FALLBACK_NOTES = {
    "en": (
        "- IMPORTANT: No matching passages were found in Std {std} textbooks, so these excerpts come from "
        "other standards. Explicitly mention this at the start of your answer."
    ),
    "gu": (
        "- મહત્ત્વપૂર્ણ: ધોરણ {std} નાં પાઠ્યપુસ્તકોમાં આ વિષયની માહિતી મળી નથી, તેથી આ જવાબ અન્ય ધોરણનાં "
        "પાઠ્યપુસ્તકોના આધારે આપ્યો છે. જવાબની શરૂઆતમાં આ સ્પષ્ટ જણાવો."
    ),
    "gujlish": (
        "- IMPORTANT: Std {std} ni textbooks ma aa topic na passages nathi malya, etle aa jawab bija standards "
        "ni textbooks mathi aapyo che. Jawab ni shuruat ma aa clearly lakho."
    ),
}


def has_gujarati_script(text: str) -> bool:
    """Detect Gujarati Unicode block (U+0A80-U+0AFF)."""
    return any("\u0A80" <= ch <= "\u0AFF" for ch in text)


def get_refusal_message(language: str) -> str:
    return REFUSAL_MESSAGES.get(language, REFUSAL_MESSAGES["en"])


def _is_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "429" in msg or "rate_limit" in msg or "rate limit" in msg or "too many requests" in msg


class QueryAnalysis(BaseModel):
    rewritten_query: str = Field(
        description="Standalone search query resolving conversational references."
    )
    language: Literal["en", "gu", "gujlish"] = Field(
        description="'gu' for Gujarati script, 'gujlish' for romanised Gujarati+English, 'en' for English."
    )
    query_en: Optional[str] = Field(
        default=None,
        description="English standalone search query (required when language='gujlish').",
    )
    query_gu: Optional[str] = Field(
        default=None,
        description="Gujarati Unicode standalone search query (required when language='gujlish').",
    )
    standards: List[int] = Field(
        default_factory=list,
        description="Standards (9-12) ONLY if explicitly named in the query.",
    )
    subjects: List[str] = Field(
        default_factory=list,
        description="Subjects from maths, science, social_science, physics, chemistry, biology.",
    )


class GraderResult(BaseModel):
    relevant_doc_numbers: List[int] = Field(
        default_factory=list,
        description="1-indexed numbers of relevant candidate documents.",
    )


class GroundingCheckResult(BaseModel):
    is_grounded: bool = Field(
        description="True only if every factual claim in the answer is supported by source documents."
    )
    reason: str = Field(
        default="",
        description="Brief reason if not grounded.",
    )


def _normalize_subjects(subjects: List[str], standards: List[int]) -> List[str]:
    """Keep subject vocabulary consistent with the target standard(s)."""
    valid = [s for s in subjects if s in SUBJECTS]
    if not standards or not valid:
        return valid

    all_lower = all(s in (9, 10) for s in standards)
    all_higher = all(s in (11, 12) for s in standards)

    if all_lower:
        mapped = ["science" if s in ("physics", "chemistry", "biology") else s for s in valid]
        return list(dict.fromkeys(mapped))
    if all_higher:
        # Std 11-12 do not have a combined 'science' book; drop generic 'science' so Phy/Chem/Bio can match
        return [s for s in valid if s != "science"]
    return valid


async def rewrite_and_route(state: dict) -> dict:
    """Single structured call to rewrite the query, detect language/Gujlish, and extract filters."""
    question = state["question"]
    chat_history = state.get("chat_history", [])
    scope = state.get("scope") or {}

    script_is_gu = has_gujarati_script(question)
    rewritten_query = question
    language = "gu" if script_is_gu else "en"
    query_en: Optional[str] = None
    query_gu: Optional[str] = None
    standards: List[int] = []
    subjects: List[str] = []

    try:
        llm = get_structured_llm(temperature=0.0).with_structured_output(QueryAnalysis)
        prompt_value = await rewrite_route_prompt.ainvoke({
            "chat_history": chat_history,
            "question": question,
        })
        analysis: QueryAnalysis = await llm.ainvoke(prompt_value)
        rewritten_query = (analysis.rewritten_query or question).strip()
        if script_is_gu:
            language = "gu"
        elif analysis.language in ("en", "gujlish"):
            language = analysis.language
        elif analysis.language == "gu":
            # Guard: Latin-only input shouldn't be labeled pure 'gu' script
            language = "gujlish"
        query_en = analysis.query_en.strip() if analysis.query_en else None
        query_gu = analysis.query_gu.strip() if analysis.query_gu else None
        standards = [int(s) for s in analysis.standards if s in STANDARDS]
        subjects = [s for s in analysis.subjects if s in SUBJECTS]
    except Exception as exc:
        if _is_rate_limit_error(exc):
            raise
        logger.warning(f"Structured rewrite_and_route fallback: {exc}")

    # Explicit scope.standard always overrides router standards
    explicit_std = scope.get("standard")
    if explicit_std is not None:
        try:
            std_int = int(explicit_std)
            if std_int in STANDARDS:
                standards = [std_int]
        except (TypeError, ValueError):
            pass

    if scope.get("subject") in SUBJECTS:
        subjects = [scope["subject"]]
    else:
        subjects = _normalize_subjects(subjects, standards)

    filters: dict = {}
    if standards:
        filters["standard"] = standards
    if subjects:
        filters["subject"] = subjects

    explicit_medium = scope.get("medium")
    if explicit_medium in ("en", "gu"):
        filters["medium"] = [explicit_medium]
    elif language in ("en", "gu"):
        filters["medium"] = [language]

    if language == "gujlish":
        query_en = query_en or rewritten_query
        query_gu = query_gu or rewritten_query

    logger.info(
        f"rewrite_and_route: lang={language}, filters={filters}, "
        f"query='{rewritten_query[:60]}'"
    )
    return {
        "rewritten_query": rewritten_query,
        "language": language,
        "query_en": query_en,
        "query_gu": query_gu,
        "filters": filters,
    }


def _merge_dual_results(docs_a: List[Document], docs_b: List[Document], top_k: int = 5) -> List[Document]:
    """Merge and deduplicate English + Gujarati retrieval results for Gujlish queries."""
    best_by_id: dict[str, Document] = {}
    for doc in docs_a + docs_b:
        cid = str(doc.metadata.get("chunk_id") or id(doc))
        prev = best_by_id.get(cid)
        if prev is None or doc.metadata.get("rrf_score", 0.0) > prev.metadata.get("rrf_score", 0.0):
            best_by_id[cid] = doc
    ranked = sorted(best_by_id.values(), key=lambda d: d.metadata.get("rrf_score", 0.0), reverse=True)
    return ranked[:top_k]


async def retrieve(state: dict) -> dict:
    """Retrieve relevant documents asynchronously using hybrid search (vector + full-text + RRF)."""
    query = state.get("rewritten_query", state["question"])
    language = state.get("language", "en")
    filters = dict(state.get("filters") or {})
    scope = state.get("scope") or {}

    hard_standard: Optional[int] = None
    if scope.get("standard") is not None:
        try:
            std_val = int(scope["standard"])
            if std_val in STANDARDS:
                hard_standard = std_val
        except (TypeError, ValueError):
            pass

    if language == "gujlish" and not scope.get("medium"):
        q_en = state.get("query_en") or query
        q_gu = state.get("query_gu") or query
        r_en = HybridRetriever(filters={**filters, "medium": ["en"]}, top_k=5, hard_standard=hard_standard)
        r_gu = HybridRetriever(filters={**filters, "medium": ["gu"]}, top_k=5, hard_standard=hard_standard)
        docs_en, docs_gu = await asyncio.gather(r_en.ainvoke(q_en), r_gu.ainvoke(q_gu))
        documents = _merge_dual_results(docs_en, docs_gu, top_k=5)
        standard_fallback = bool(
            hard_standard is not None
            and documents
            and not any(d.metadata.get("standard") == hard_standard for d in documents)
        )
    else:
        retriever = HybridRetriever(filters=filters, top_k=5, hard_standard=hard_standard)
        documents = await retriever.ainvoke(query)
        standard_fallback = bool(
            retriever.used_standard_fallback
            or (
                hard_standard is not None
                and documents
                and not any(d.metadata.get("standard") == hard_standard for d in documents)
            )
        )

    logger.info(f"Retrieved {len(documents)} documents (standard_fallback={standard_fallback})")

    if not documents:
        return {
            "documents": [],
            "standard_fallback": False,
            "is_relevant": False,
            "refused": True,
            "generation": get_refusal_message(language),
            "citations": [],
        }

    return {"documents": documents, "standard_fallback": standard_fallback}


async def grade_documents(state: dict) -> dict:
    """Grade all retrieved documents in a single structured async LLM call."""
    question = state.get("rewritten_query", state["question"])
    language = state.get("language", "en")
    if language == "gujlish" and state.get("query_en"):
        question = f"{question} ({state['query_en']})"
    documents = state.get("documents", [])

    if not documents:
        return {
            "is_relevant": False,
            "refused": True,
            "generation": get_refusal_message(language),
            "citations": [],
        }

    docs_block = "\n\n".join([
        f"[Doc {i + 1}]\n{doc.page_content[:700]}"
        for i, doc in enumerate(documents)
    ])

    try:
        llm = get_structured_llm(temperature=0.0).with_structured_output(GraderResult)
        prompt_value = await batch_grader_prompt.ainvoke({
            "question": question,
            "documents": docs_block,
        })
        result: GraderResult = await llm.ainvoke(prompt_value)
        relevant_docs = [
            documents[idx - 1]
            for idx in dict.fromkeys(result.relevant_doc_numbers)
            if isinstance(idx, int) and 1 <= idx <= len(documents)
        ]
    except Exception as exc:
        if _is_rate_limit_error(exc):
            raise
        logger.warning(f"Structured grading fallback to full set: {exc}")
        relevant_docs = documents

    logger.info(f"Document grading: {len(relevant_docs)}/{len(documents)} relevant")

    if not relevant_docs:
        return {
            "documents": [],
            "is_relevant": False,
            "refused": True,
            "generation": get_refusal_message(language),
            "citations": [],
        }

    return {"documents": relevant_docs, "is_relevant": True}


def _build_citations_and_context(documents: List[Document]) -> tuple[list[dict], str]:
    """Assign 1-indexed citation numbers [n] per unique page and format numbered context."""
    citations: list[dict] = []
    page_to_n: dict[str, int] = {}
    context_parts: list[str] = []

    for doc in documents:
        meta = doc.metadata
        doc_key = f"{meta.get('document_id') or meta.get('textbook_name', '')}_{meta.get('page_number', '')}"
        if doc_key not in page_to_n:
            n = len(citations) + 1
            page_to_n[doc_key] = n
            citations.append({
                "n": n,
                "document_id": meta.get("document_id", ""),
                "textbook_name": meta.get("textbook_name", ""),
                "standard": meta.get("standard", ""),
                "subject": meta.get("subject", ""),
                "medium": meta.get("medium", ""),
                "page_number": meta.get("page_number", 0),
                "snippet": doc.page_content[:300],
                "official_url": meta.get("official_url"),
            })
        else:
            n = page_to_n[doc_key]

        header = f"[{n}] ({meta.get('textbook_name', 'Unknown')}, Std {meta.get('standard', '?')}, Page {meta.get('page_number', '?')})"
        context_parts.append(f"{header}\n{doc.page_content}")

    return citations, "\n\n".join(context_parts)


async def generate(state: dict) -> dict:
    """Generate a grounded answer with [n] inline citations in the question's language."""
    question = state["question"]
    language = state.get("language", "en")
    documents = state.get("documents", [])
    chat_history = state.get("chat_history", [])
    scope = state.get("scope") or {}

    if not documents:
        return {"generation": get_refusal_message(language), "refused": True, "citations": []}

    citations, context_str = _build_citations_and_context(documents)

    language_instruction = LANGUAGE_INSTRUCTIONS.get(language, LANGUAGE_INSTRUCTIONS["en"])
    std_note = ""
    if state.get("standard_fallback") and scope.get("standard") is not None:
        tpl = STANDARD_FALLBACK_NOTES.get(language, STANDARD_FALLBACK_NOTES["en"])
        std_note = tpl.format(std=scope["standard"])

    fb = state.get("grounding_feedback")
    fb_note = (
        f"- STRICT CORRECTION: A previous draft was rejected for unsupported claims ({fb}). "
        "Include ONLY claims explicitly stated in the Context sources."
        if fb else ""
    )

    llm = get_llm(temperature=0.2, streaming=False)
    prompt_value = await rag_prompt.ainvoke({
        "context": context_str,
        "chat_history": chat_history,
        "question": question,
        "language_instruction": language_instruction,
        "standard_fallback_note": std_note,
        "grounding_feedback_note": fb_note,
    })
    response = await llm.ainvoke(prompt_value)
    generation = str(getattr(response, "content", response)).strip()

    logger.info(f"Generated response ({len(generation)} chars, lang={language}) with {len(citations)} citations")
    return {"generation": generation, "citations": citations, "refused": False}


async def check_hallucination(state: dict) -> dict:
    """Structured grounding check against full retrieved chunks; refuse if still ungrounded after 1 retry."""
    generation = state.get("generation", "")
    documents = state.get("documents", [])
    retry_count = state.get("retry_count", 0)
    language = state.get("language", "en")

    if state.get("refused") or not generation or not documents:
        return {"is_grounded": True}

    docs_text = "\n\n".join([
        f"[Source {i + 1}]\n{doc.page_content}"
        for i, doc in enumerate(documents)
    ])

    try:
        llm = get_structured_llm(temperature=0.0).with_structured_output(GroundingCheckResult)
        prompt_value = await hallucination_prompt.ainvoke({
            "documents": docs_text,
            "generation": generation,
        })
        result: GroundingCheckResult = await llm.ainvoke(prompt_value)
        is_grounded = bool(result.is_grounded)
        logger.info(
            f"Grounding check: {'grounded' if is_grounded else 'NOT grounded'} "
            f"(retry={retry_count}, reason={result.reason[:100]!r})"
        )

        if is_grounded:
            return {"is_grounded": True, "grounding_feedback": None}

        if retry_count < 1:
            return {
                "is_grounded": False,
                "retry_count": retry_count + 1,
                "grounding_feedback": result.reason,
            }

        # Still ungrounded after 1 retry -> refuse rather than leak unsupported claims
        return {
            "is_grounded": False,
            "refused": True,
            "retry_count": retry_count + 1,
            "generation": get_refusal_message(language),
            "citations": [],
        }
    except Exception as exc:
        if _is_rate_limit_error(exc):
            raise
        logger.warning(f"Grounding check failed ({exc}); refusing unverified response.")
        return {
            "is_grounded": False,
            "refused": True,
            "retry_count": retry_count + 1,
            "generation": get_refusal_message(language),
            "citations": [],
        }
