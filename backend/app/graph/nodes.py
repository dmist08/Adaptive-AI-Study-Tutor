"""Async node functions for the LangGraph RAG agent."""

import asyncio
import json
import logging
import re
from typing import List, Literal, Optional
from langchain_core.documents import Document
from pydantic import BaseModel, Field, model_validator
from ..chains.llm import get_llm, get_structured_llm
from ..chains.retriever import HybridRetriever
from ..chains.prompts import (
    rag_prompt,
    hint_prompt,
    quiz_prompt,
    check_answer_prompt,
    rewrite_route_prompt,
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
        description="'gu' ONLY for Gujarati Unicode script, 'gujlish' for Gujarati words in Latin script (with or without English), 'en' for pure English."
    )
    query_en: Optional[str] = Field(
        default=None,
        description="Pure English standalone search query (required when language='gujlish' or 'gu').",
    )
    query_gu: Optional[str] = Field(
        default=None,
        description="Gujarati Unicode standalone search query (required when language='gujlish' or 'gu').",
    )
    standards: List[int] = Field(
        default_factory=list,
        description="Standards (9-12) ONLY if explicitly named in the query.",
    )
    subjects: List[str] = Field(
        default_factory=list,
        description="Subjects from maths, science, social_science, physics, chemistry, biology.",
    )


class GroundingCheckResult(BaseModel):
    is_grounded: bool = Field(
        description="True only if every factual claim in the answer is supported by source documents."
    )
    reason: str = Field(
        default="",
        description="Brief reason if not grounded.",
    )


class QuizQuestionOutput(BaseModel):
    id: str = Field(description="Question ID such as q1..q5")
    type: Literal["mcq", "short"] = Field(description="Question type: mcq or short")
    question: str = Field(description="Question prompt in target language")
    options: Optional[List[str]] = Field(
        default=None,
        description="4 options for mcq, null for short questions",
    )
    answer: str = Field(description="Correct answer (exact matching option text for mcq)")
    explanation: str = Field(description="Concise textbook-grounded explanation")
    citation_n: int = Field(description="1-indexed source number [n] from Context")


class QuizOutput(BaseModel):
    can_answer: bool = Field(
        default=True,
        description="True if relevant Context excerpts cover the topic; False only if NONE relate to the request.",
    )
    intro: str = Field(default="", description="Single-line friendly intro sentence citing [n]")
    topic: str = Field(default="", description="Concise quiz topic title")
    standard: int = Field(default=10, description="Textbook standard (9-12)")
    subject: str = Field(default="", description="Subject key from allowed vocabulary")
    questions: List[QuizQuestionOutput] = Field(
        default_factory=list,
        description="1 to 5 non-empty practice questions grounded in Context when can_answer is True",
    )

    @model_validator(mode="after")
    def validate_nonempty_when_answerable(self):
        if self.can_answer and not self.questions:
            raise ValueError("questions must not be empty when can_answer is True")
        return self


class AnswerCheckOutput(BaseModel):
    can_answer: bool = Field(
        default=True,
        description="True if relevant Context excerpts relate to the textbook concept; False only if NONE do.",
    )
    verdict: Literal["correct", "partially_correct", "incorrect"] = Field(
        default="incorrect",
        description="Student answer evaluation verdict",
    )
    explanation: str = Field(
        default="",
        description="Textbook-grounded explanation with mandatory inline [n] citations",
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


GUJLISH_MARKERS = frozenset({
    "che", "chhe", "6e", "shu", "su", "ma", "nu", "ni", "na", "no",
    "kem", "kevi", "rite", "etle", "thay", "hoy", "ane", "kai",
})


def _needs_rewrite_and_route(question: str, chat_history: list, mode: str = "answer") -> bool:
    """Run router LLM for quiz/check_answer or non-plain-English/multi-turn queries; skip plain EN answer/hint."""
    if mode in ("quiz", "check_answer"):
        return True
    if chat_history or has_gujarati_script(question):
        return True
    words = set(re.findall(r"[a-z0-9]+", question.lower()))
    return bool(words & GUJLISH_MARKERS)


def _apply_scope_overrides(
    standards: List[int],
    subjects: List[str],
    scope: dict,
    language: str,
) -> tuple[Optional[str], dict]:
    """Resolve subject and build standard/medium retrieval filters with explicit scope overrides."""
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

    resolved_subject: Optional[str] = subjects[0] if subjects else None

    filters: dict = {}
    if standards:
        filters["standard"] = standards

    explicit_medium = scope.get("medium")
    if explicit_medium in ("en", "gu"):
        filters["medium"] = [explicit_medium]
    elif language in ("en", "gu"):
        filters["medium"] = [language]

    return resolved_subject, filters


async def rewrite_and_route(state: dict) -> dict:
    """Single structured call to rewrite the query, detect language/Gujlish, and extract filters."""
    question = state["question"]
    chat_history = state.get("chat_history", [])
    scope = state.get("scope") or {}
    mode = state.get("mode", "answer") or "answer"

    if not _needs_rewrite_and_route(question, chat_history, mode=mode):
        resolved_subject, filters = _apply_scope_overrides([], [], scope, "en")
        logger.info(
            f"rewrite_and_route: skipped LLM (lang=en, subject={resolved_subject}, filters={filters})"
        )
        return {
            "rewritten_query": question,
            "language": "en",
            "query_en": None,
            "query_gu": None,
            "subject": resolved_subject,
            "filters": filters,
        }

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
        if mode == "quiz":
            stripped = re.sub(
                r"^(?:please\s+)?(?:quiz\s+me\s+(?:on|about)|(?:generate|create|make|give\s+me)\s+a\s+(?:short\s+|practice\s+)?quiz\s+(?:on|about))(?:\s+the)?\s+",
                "",
                rewritten_query,
                flags=re.IGNORECASE,
            ).strip()
            if stripped:
                rewritten_query = stripped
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

    resolved_subject, filters = _apply_scope_overrides(standards, subjects, scope, language)

    if language == "gujlish":
        query_en = query_en or rewritten_query
        query_gu = query_gu or rewritten_query

    logger.info(
        f"rewrite_and_route: lang={language}, subject={resolved_subject}, filters={filters}, "
        f"query='{rewritten_query[:60]}'"
    )
    return {
        "rewritten_query": rewritten_query,
        "language": language,
        "query_en": query_en,
        "query_gu": query_gu,
        "subject": resolved_subject,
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
            "refused": True,
            "generation": get_refusal_message(language),
            "citations": [],
            "quiz": None,
            "verdict": None,
        }

    return {"documents": documents, "standard_fallback": standard_fallback}


def _is_model_refusal(text: str) -> bool:
    """Detect explicit refusal sentinels or canonical refusal messages from generate."""
    cleaned = text.strip()
    if not cleaned:
        return True
    upper = cleaned.upper()
    if upper == "REFUSE" or upper.startswith(("REFUSE:", "REFUSE\n", "REFUSE.")):
        return True
    lower = cleaned.lower()
    return any(lower == msg.lower() for msg in REFUSAL_MESSAGES.values())


def _build_citations_and_context(
    documents: List[Document],
    fallback_subject: Optional[str] = None,
) -> tuple[list[dict], str]:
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
                "subject": meta.get("subject") or fallback_subject or "",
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


def _normalize_quiz(
    raw: QuizOutput,
    citations: List[dict],
    documents: List[Document],
    scope: dict,
    language: str,
    standard_fallback: bool,
    state_subject: Optional[str] = None,
) -> tuple[str, dict]:
    """Enforce contract.md quiz invariants: valid citation_n, options only for mcq, one-line intro."""
    valid_ns = [c["n"] for c in citations if c.get("n") is not None]
    default_n = valid_ns[0] if valid_ns else 1

    meta0 = documents[0].metadata if documents else {}
    std = None
    for candidate in (scope.get("standard"), meta0.get("standard"), raw.standard):
        try:
            cand_int = int(candidate)
            if cand_int in STANDARDS:
                std = cand_int
                break
        except (TypeError, ValueError):
            continue
    if std is None:
        std = 10

    raw_subj = scope.get("subject") or meta0.get("subject") or state_subject or raw.subject
    subj_list = _normalize_subjects([str(raw_subj).lower()], [std]) if raw_subj else []
    subj = subj_list[0] if subj_list else ("science" if std in (9, 10) else "physics")

    questions_out = []
    letter_to_idx = {"A": 0, "B": 1, "C": 2, "D": 3}
    for idx, q in enumerate(raw.questions[:5], start=1):
        qid = (q.id or f"q{idx}").strip()
        cit_n = q.citation_n if q.citation_n in valid_ns else default_n
        qtype = q.type if q.type in ("mcq", "short") else "short"
        clean_opts = [str(o).strip() for o in (q.options or []) if str(o).strip()]
        ans = q.answer.strip()

        item: dict = {
            "id": qid,
            "type": qtype,
            "question": q.question.strip(),
            "answer": ans,
            "explanation": q.explanation.strip(),
            "citation_n": cit_n,
        }
        if qtype == "mcq" and len(clean_opts) >= 2:
            if ans not in clean_opts and ans.upper() in letter_to_idx:
                opt_i = letter_to_idx[ans.upper()]
                if opt_i < len(clean_opts):
                    item["answer"] = clean_opts[opt_i]
            item["options"] = clean_opts
        else:
            item["type"] = "short"
        questions_out.append(item)

    intro = " ".join((raw.intro or "").splitlines()).strip()
    if not intro:
        topic_label = (raw.topic or "this topic").strip()
        if language == "gu":
            intro = f"અહીં {topic_label} પર પાઠ્યપુસ્તક આધારિત ક્વિઝ છે [{default_n}]."
        elif language == "gujlish":
            intro = f"Ahiya {topic_label} par textbook mathi practice quiz aapi che [{default_n}]."
        else:
            intro = f"Here is a practice quiz on {topic_label} based on your textbook [{default_n}]."
    elif valid_ns and not re.search(r"\[\d+\]", intro):
        intro = f"{intro} [{default_n}]"

    if standard_fallback and scope.get("standard") is not None:
        intro = f"(Std {scope['standard']} lacked passages; drawn from other standards.) {intro}"

    quiz_dict = {
        "topic": (raw.topic or "Practice Quiz").strip(),
        "standard": int(std),
        "subject": subj,
        "questions": questions_out,
    }
    return intro, quiz_dict


async def generate(state: dict) -> dict:
    """Generate response branched on Phase 4 mode (answer | hint | quiz | check_answer)."""
    question = state["question"]
    language = state.get("language", "en")
    mode = state.get("mode", "answer") or "answer"
    documents = state.get("documents", [])
    chat_history = state.get("chat_history", [])
    scope = state.get("scope") or {}

    if not documents:
        return {
            "generation": get_refusal_message(language),
            "refused": True,
            "citations": [],
            "quiz": None,
            "verdict": None,
        }

    citations, context_str = _build_citations_and_context(documents, fallback_subject=state.get("subject"))

    language_instruction = LANGUAGE_INSTRUCTIONS.get(language, LANGUAGE_INSTRUCTIONS["en"])
    std_note = ""
    if state.get("standard_fallback") and scope.get("standard") is not None:
        tpl = STANDARD_FALLBACK_NOTES.get(language, STANDARD_FALLBACK_NOTES["en"])
        std_note = tpl.format(std=scope["standard"])

    fb = state.get("grounding_feedback")
    if not fb:
        fb_note = ""
    elif mode == "hint":
        fb_note = (
            f"- STRICT CORRECTION: A previous draft was rejected ({fb}). "
            "Do NOT reply REFUSE when any Context excerpt mentions the topic: use ONLY facts explicitly printed in Context "
            "with inline [1], [2] citations and ask one simple Socratic guiding question without revealing the final answer."
        )
    elif mode == "check_answer":
        fb_note = (
            f"- STRICT CORRECTION: A previous draft was rejected ({fb}). "
            "Keep can_answer=true when Context relates to the textbook concept, compare the student's answer strictly against Context facts, "
            "and include inline [1], [2] citations matching Context source numbers."
        )
    elif mode == "quiz":
        fb_note = (
            f"- STRICT CORRECTION: A previous draft was rejected ({fb}). "
            "Set can_answer=true when any Context excerpt relates to the topic and generate 3-5 grounded questions with valid citation_n numbers."
        )
    else:
        fb_note = (
            f"- STRICT CORRECTION: A previous draft was rejected ({fb}). "
            "Include ONLY claims explicitly stated in relevant Context excerpts and cite them inline with [1], [2]; "
            "if NONE of the Context excerpts contain the answer, respond with ONLY: REFUSE."
        )

    prompt_vars = {
        "context": context_str,
        "chat_history": chat_history,
        "question": question,
        "language_instruction": language_instruction,
        "standard_fallback_note": std_note,
        "grounding_feedback_note": fb_note,
    }

    quiz_dict = None
    verdict = None
    model_refused = False

    if mode == "quiz":
        llm = get_llm(
            temperature=0.1, streaming=False, reasoning_effort="low", max_tokens=1200,
        ).with_structured_output(QuizOutput)
        prompt_value = await quiz_prompt.ainvoke(prompt_vars)
        raw_quiz: QuizOutput = await llm.ainvoke(prompt_value)
        if not raw_quiz.can_answer:
            model_refused = True
        else:
            generation, quiz_dict = _normalize_quiz(
                raw_quiz,
                citations=citations,
                documents=documents,
                scope=scope,
                language=language,
                standard_fallback=bool(state.get("standard_fallback")),
                state_subject=state.get("subject"),
            )
    elif mode == "check_answer":
        llm = get_llm(
            temperature=0.0, streaming=False, reasoning_effort="low", max_tokens=700,
        ).with_structured_output(AnswerCheckOutput)
        prompt_value = await check_answer_prompt.ainvoke(prompt_vars)
        raw_check: AnswerCheckOutput = await llm.ainvoke(prompt_value)
        if not raw_check.can_answer or _is_model_refusal(raw_check.explanation or ""):
            model_refused = True
        else:
            verdict = raw_check.verdict
            generation = (raw_check.explanation or "").strip()
    elif mode == "hint":
        llm = get_llm(temperature=0.2, streaming=False, reasoning_effort="low", max_tokens=700)
        prompt_value = await hint_prompt.ainvoke(prompt_vars)
        response = await llm.ainvoke(prompt_value)
        generation = str(getattr(response, "content", response)).strip()
        model_refused = _is_model_refusal(generation)
    else:
        llm = get_llm(temperature=0.2, streaming=False, reasoning_effort="low", max_tokens=700)
        prompt_value = await rag_prompt.ainvoke(prompt_vars)
        response = await llm.ainvoke(prompt_value)
        generation = str(getattr(response, "content", response)).strip()
        model_refused = _is_model_refusal(generation)

    if model_refused:
        logger.info(f"Generator refused (mode={mode}, lang={language}): none of Context answered")
        return {
            "generation": get_refusal_message(language),
            "citations": [],
            "refused": True,
            "quiz": None,
            "verdict": None,
        }

    # Normalize fullwidth brackets (e.g. 【1】 -> [1])
    generation = re.sub(
        r"【([\d\s,]+)】",
        lambda m: " ".join(f"[{tok.strip()}]" for tok in m.group(1).split(",") if tok.strip().isdigit()),
        generation,
    )

    logger.info(
        f"Generated response (mode={mode}, {len(generation)} chars, lang={language}) "
        f"with {len(citations)} citations"
    )
    return {
        "generation": generation,
        "citations": citations,
        "refused": False,
        "quiz": quiz_dict,
        "verdict": verdict,
    }


MODE_GROUNDING_NOTES = {
    "answer": "",
    "hint": (
        "Mode is HINT: Socratic guiding questions, paraphrased reasoning steps, and deliberately omitting/masking "
        "the final answer (using phrases like 'that gas' or 'that reagent' instead of naming it) are expected and allowed. "
        "Set is_grounded=false ONLY if the hint states a contradictory or fabricated scientific claim unsupported by Source documents."
    ),
    "quiz": (
        "Mode is QUIZ: Verify every quiz question, option, correct answer, and explanation in the quiz JSON "
        "is factually supported by Source documents."
    ),
    "check_answer": (
        "Mode is CHECK_ANSWER: Summarizing or pointing out errors in the student's stated claim is allowed, "
        "provided all stated textbook facts and corrections match Source documents."
    ),
}


async def check_hallucination(state: dict) -> dict:
    """Structured grounding check against full retrieved chunks; refuse if still ungrounded after 1 retry."""
    generation = state.get("generation", "")
    documents = state.get("documents", [])
    retry_count = state.get("retry_count", 0)
    language = state.get("language", "en")
    mode = state.get("mode", "answer") or "answer"
    quiz = state.get("quiz")

    if state.get("refused") or not generation or not documents:
        return {"is_grounded": True}

    if mode in ("answer", "hint", "check_answer"):
        valid_ns = {
            int(c["n"])
            for c in (state.get("citations") or [])
            if c.get("n") is not None
        }
        found_valid = [
            int(m)
            for m in re.findall(r"\[(\d+)\]", generation)
            if int(m) in valid_ns
        ]
        if not found_valid:
            reason = (
                f"Response has zero valid inline [n] citation markers matching {sorted(valid_ns)}."
                if valid_ns
                else "Response has zero valid inline [n] citation markers."
            )
            logger.info(
                f"Grounding check: NOT grounded (mode={mode}, retry={retry_count}, reason={reason!r})"
            )
            if retry_count < 1:
                return {
                    "is_grounded": False,
                    "retry_count": retry_count + 1,
                    "grounding_feedback": reason,
                }
            return {
                "is_grounded": False,
                "refused": True,
                "retry_count": retry_count + 1,
                "generation": get_refusal_message(language),
                "citations": [],
                "quiz": None,
                "verdict": None,
            }

    if mode == "quiz" and (not isinstance(quiz, dict) or not quiz.get("questions")):
        reason = "Quiz questions list was empty; generate 3-5 grounded questions from Context facts."
        if retry_count < 1:
            return {
                "is_grounded": False,
                "retry_count": retry_count + 1,
                "grounding_feedback": reason,
            }
        return {
            "is_grounded": False,
            "refused": True,
            "retry_count": retry_count + 1,
            "generation": get_refusal_message(language),
            "citations": [],
            "quiz": None,
            "verdict": None,
        }

    docs_text = "\n\n".join([
        f"[Source {i + 1}]\n{doc.page_content}"
        for i, doc in enumerate(documents)
    ])

    output_to_check = generation
    if mode == "quiz" and isinstance(quiz, dict):
        output_to_check = f"Intro: {generation}\nQuiz JSON:\n{json.dumps(quiz, ensure_ascii=False)}"

    try:
        llm = get_structured_llm(temperature=0.0).with_structured_output(GroundingCheckResult)
        prompt_value = await hallucination_prompt.ainvoke({
            "mode_note": MODE_GROUNDING_NOTES.get(mode, ""),
            "documents": docs_text,
            "generation": output_to_check,
        })
        result: GroundingCheckResult = await llm.ainvoke(prompt_value)
        is_grounded = bool(result.is_grounded)
        logger.info(
            f"Grounding check: {'grounded' if is_grounded else 'NOT grounded'} "
            f"(mode={mode}, retry={retry_count}, reason={result.reason[:100]!r})"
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
            "quiz": None,
            "verdict": None,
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
            "quiz": None,
            "verdict": None,
        }
