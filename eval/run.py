"""Evaluation harness for Adaptive AI Study Tutor.

Runs eval/golden.jsonl (and optional eval/modes.jsonl in Phase 4) directly through
the LangGraph RAG agent, measures retrieval recall@5, LLM-judged faithfulness
(gpt-oss-20b), citation accuracy, refusal accuracy, p50/p95 latency, and LLM calls
per question, and writes eval/results/<name>.json.
The harness uses Modal-first helpers to match the published baselines.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
EVAL_DIR = Path(__file__).resolve().parent
RESULTS_DIR = EVAL_DIR / "results"
REWRITE_CACHE_PATH = EVAL_DIR / ".retrieval_rewrite_cache.json"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(BACKEND_DIR / ".env")


class LLMCallCounter(BaseCallbackHandler):
    """Counts actual LLM invocations made by the RAG graph for one question."""

    def __init__(self) -> None:
        self.calls: int = 0
        self.models: List[str] = []

    def on_chat_model_start(
        self, serialized: Dict[str, Any], messages: Any, **kwargs: Any
    ) -> None:
        self.calls += 1
        name = (serialized or {}).get("kwargs", {}).get("model_name") or (
            serialized or {}
        ).get("name", "chat_model")
        self.models.append(str(name))

    def on_llm_start(
        self, serialized: Dict[str, Any], prompts: Any, **kwargs: Any
    ) -> None:
        self.calls += 1
        name = (serialized or {}).get("name", "llm")
        self.models.append(str(name))


class ClaimVerdict(BaseModel):
    claim: str = Field(description="An atomic factual claim extracted from the answer.")
    supported: bool = Field(
        description="True only if the cited textbook chunks directly support this claim."
    )
    reason: str = Field(description="Brief justification referencing the chunk.")


class FaithfulnessJudgment(BaseModel):
    claims: List[ClaimVerdict] = Field(default_factory=list)


class HintJudgment(BaseModel):
    reveals_final_answer: bool = Field(
        description="True if the response states or gives away the final answer directly."
    )
    gives_guiding_hint: bool = Field(
        description="True if the response gives guiding questions or step-by-step hints."
    )
    reason: str


class QuizGroundingJudgment(BaseModel):
    grounded: bool = Field(
        description="True if all quiz questions, answers, and explanations are supported by the chunks."
    )
    reason: str


class DailyRateLimitError(Exception):
    """Raised when Groq daily token/request limit (TPD/RPD) appears exhausted."""


def _is_rate_limit_error(exc: Exception) -> Tuple[bool, bool, Optional[float]]:
    """Return (is_429, is_daily_limit, retry_after_seconds)."""
    msg = str(exc).lower()
    is_429 = (
        "429" in msg
        or "rate_limit" in msg
        or "rate limit" in msg
        or "too many requests" in msg
    )
    if not is_429:
        return False, False, None

    is_daily = (
        "tokens per day" in msg
        or "requests per day" in msg
        or "tpd" in msg
        or "rpd" in msg
        or "daily" in msg
    )
    retry_after = None
    match = re.search(r"try again in\s+([0-9]+(?:\.[0-9]+)?)\s*(ms|s|m|h)?", msg)
    if match:
        val = float(match.group(1))
        unit = match.group(2) or "s"
        if unit == "ms":
            retry_after = val / 1000.0
        elif unit == "m":
            retry_after = val * 60.0
        elif unit == "h":
            retry_after = val * 3600.0
        else:
            retry_after = val
        if retry_after > 120.0:
            is_daily = True
    return True, is_daily, retry_after


def _is_transient_network_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        needle in msg
        for needle in (
            "getaddrinfo failed",
            "consuming input failed",
            "server closed the connection",
            "connection error",
            "connection reset",
            "timed out",
            "temporarily unavailable",
        )
    )


async def _with_retry(coro_fn, max_retries: int = 5, base_delay: float = 2.0):
    """Execute async callable with exponential backoff on transient 429s and DB/network blips."""
    for attempt in range(max_retries + 1):
        try:
            return await coro_fn()
        except Exception as exc:
            is_429, is_daily, retry_after = _is_rate_limit_error(exc)
            if is_daily:
                raise DailyRateLimitError(str(exc)) from exc
            is_transient = _is_transient_network_error(exc)
            if (not is_429 and not is_transient) or attempt >= max_retries:
                raise
            wait_s = retry_after if retry_after is not None else base_delay * (2**attempt)
            wait_s = min(max(wait_s, 2.0) + random.uniform(0.1, 0.8), 60.0)
            tag = "429" if is_429 else "RETRY"
            print(f"  [{tag}] {type(exc).__name__}, retrying in {wait_s:.1f}s (attempt {attempt + 1}/{max_retries})")
            await asyncio.sleep(wait_s)


def load_sources_map() -> Dict[str, Dict[str, Any]]:
    """Load sources.yaml from repo root (or parent reference if running pre-rebase)."""
    candidates = [
        REPO_ROOT / "sources.yaml",
        REPO_ROOT.parent / "RagLanggraph" / "sources.yaml",
    ]
    for path in candidates:
        if path.exists():
            import yaml

            with open(path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            books = data.get("books", [])
            return {b["id"]: b for b in books if "id" in b}
    return {}


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def load_gujlish_dataset(gujlish_path: Path, golden_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Load eval/gujlish.jsonl, resolving expected labels from each item's source_id in golden.jsonl."""
    if not gujlish_path.exists():
        return []
    by_id = {r["id"]: r for r in golden_rows if r.get("id")}
    loaded: List[Dict[str, Any]] = []
    for row in load_jsonl(gujlish_path):
        src_id = row.get("source_id")
        base = by_id.get(src_id, {}) if src_id else {}
        merged = dict(base)
        merged.update({k: v for k, v in row.items() if v is not None})
        loaded.append(merged)
    return loaded


def load_gujlish_todo(todo_path: Path, golden_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Load filled Gujlish prompts from gujlish_todo.md, inheriting expected labels from golden.jsonl."""
    if not todo_path.exists():
        return []
    by_id = {r["id"]: r for r in golden_rows if r.get("id")}
    text = todo_path.read_text(encoding="utf-8")
    current_id: Optional[str] = None
    loaded: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("### "):
            current_id = line[4:].strip()
            continue
        if current_id and line.lower().startswith("gujlish:"):
            gujlish_q = line.split(":", 1)[1].strip()
            if not gujlish_q or gujlish_q.lower() in ("todo", "[todo]", "<todo>"):
                continue
            base = by_id.get(current_id)
            if not base or current_id in seen_ids:
                continue
            seen_ids.add(current_id)
            entry = dict(base)
            entry["id"] = f"gujlish-{current_id}"
            entry["source_id"] = current_id
            entry["language"] = "gujlish"
            entry["question"] = gujlish_q
            loaded.append(entry)
    return loaded


NODE_TIMING_BUCKETS = {
    "rewrite_and_route": "rewrite",
    "rewrite_query": "rewrite",
    "extract_filters": "rewrite",
    "retrieve": "retrieve",
    "grade_documents": "grade",
    "generate": "generate",
    "check_hallucination": "grounding",
}
TIMING_KEYS = ("rewrite", "retrieve", "grade", "generate", "grounding")


def stratified_subset(rows: List[Dict[str, Any]], size: int = 30, seed: int = 42) -> List[Dict[str, Any]]:
    """Select a fixed, seeded stratified subset across EN/GU/Gujlish and must-refuse."""
    if len(rows) <= size:
        return list(rows)
    rng = random.Random(seed)
    buckets: Dict[str, List[Dict[str, Any]]] = {
        "en_ans": [r for r in rows if not r.get("must_refuse") and r.get("language") == "en" and not r.get("style")],
        "gu_ans": [r for r in rows if not r.get("must_refuse") and r.get("language") == "gu" and not r.get("style")],
        "gujlish_roman": [r for r in rows if not r.get("must_refuse") and r.get("style") == "roman"],
        "gujlish_script": [r for r in rows if not r.get("must_refuse") and r.get("style") == "script"],
        "gujlish_other": [
            r for r in rows
            if not r.get("must_refuse") and r.get("language") == "gujlish" and not r.get("style")
        ],
        "refuse": [r for r in rows if r.get("must_refuse")],
    }
    total = len(rows)
    chosen: List[Dict[str, Any]] = []
    for key, items in buckets.items():
        rng.shuffle(items)
        quota = max(1, round(size * len(items) / total)) if items else 0
        chosen.extend(items[:quota])
    # Trim or pad deterministically to exact size
    chosen_ids = {r["id"] for r in chosen}
    remaining = [r for r in rows if r["id"] not in chosen_ids]
    rng.shuffle(remaining)
    while len(chosen) < size and remaining:
        chosen.append(remaining.pop())
    if len(chosen) > size:
        chosen = chosen[:size]
    order = {r["id"]: idx for idx, r in enumerate(rows)}
    chosen.sort(key=lambda r: order[r["id"]])
    return chosen


def get_indexed_medium_stats() -> Dict[str, Any]:
    """Query Neon Postgres for indexed documents and chunks per medium."""
    db_url = os.getenv("DATABASE_URL", "").strip()
    if not db_url:
        return {"status": "unavailable", "reason": "DATABASE_URL not set", "by_medium": {}}
    try:
        import psycopg
    except ImportError:
        return {"status": "unavailable", "reason": "psycopg not installed", "by_medium": {}}

    try:
        with psycopg.connect(db_url, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        COALESCE(d.medium, 'unknown') AS medium,
                        COUNT(DISTINCT d.id) AS total_books,
                        COUNT(DISTINCT CASE WHEN c.id IS NOT NULL THEN d.id END) AS indexed_books,
                        COUNT(c.id) AS chunk_count
                    FROM documents d
                    LEFT JOIN chunks c ON c.document_id = d.id
                    GROUP BY COALESCE(d.medium, 'unknown')
                    ORDER BY medium
                    """
                )
                rows = cur.fetchall()
                by_medium = {
                    str(r[0]): {
                        "total_books": int(r[1]),
                        "indexed_books": int(r[2]),
                        "chunks": int(r[3]),
                    }
                    for r in rows
                }

                # Also map DB document ids -> sources.yaml metadata
                cur.execute("SELECT id, standard, subject, medium, file, title, chunk_count FROM documents")
                doc_rows = cur.fetchall()
                db_docs = {
                    str(r[0]): {
                        "id": str(r[0]),
                        "standard": r[1],
                        "subject": r[2],
                        "medium": r[3],
                        "file": r[4],
                        "textbook_name": r[5],
                        "chunk_count": int(r[6] or 0),
                    }
                    for r in doc_rows
                }
        pre_ocr = by_medium.get("gu", {}).get("chunks", 0) == 0
        total_books = sum(v.get("total_books", 0) for v in by_medium.values())
        indexed_books = sum(v.get("indexed_books", 0) for v in by_medium.values())
        if pre_ocr:
            phase_stage = "pre-OCR"
        elif total_books > 0 and indexed_books < total_books:
            phase_stage = "partial-OCR"
        else:
            phase_stage = "full-OCR"
        return {
            "status": "ok",
            "pre_ocr": pre_ocr,
            "phase_stage": phase_stage,
            "by_medium": by_medium,
            "db_docs": db_docs,
        }
    except Exception as exc:
        return {"status": "error", "reason": str(exc), "by_medium": {}}


def _doc_matches_book(
    meta: Dict[str, Any],
    expected_book: str,
    sources_map: Dict[str, Dict[str, Any]],
    db_docs: Dict[str, Dict[str, Any]],
) -> bool:
    """Match a retrieved Document or citation dict against a sources.yaml book id."""
    if not expected_book:
        return False

    for key in ("document_id", "book_id", "source_id"):
        val = meta.get(key)
        if val == expected_book:
            return True
        if val and str(val) in db_docs:
            db_doc = db_docs[str(val)]
            src = sources_map.get(expected_book, {})
            if src and db_doc.get("file") and db_doc.get("file") == src.get("file"):
                return True

    src = sources_map.get(expected_book)
    if not src:
        return False

    # Match by file if present
    if meta.get("file") and meta.get("file") == src.get("file"):
        return True

    # Match by (standard, subject, medium) and optional part
    m_std = str(meta.get("standard", "")).replace("Std_", "").lstrip("0")
    m_sub = str(meta.get("subject", "")).lower().replace(" ", "_")
    m_med = str(meta.get("medium", "")).lower()
    if (
        m_std == str(src["standard"])
        and m_sub == str(src["subject"]).lower()
        and (not m_med or m_med == str(src["medium"]).lower())
    ):
        part = src.get("part")
        if part is None:
            return True
        m_part = meta.get("part")
        if m_part is not None and str(m_part) == str(part):
            return True
        tb_lower = str(meta.get("textbook_name", "")).lower()
        if any(tok in tb_lower for tok in (f"part {part}", f"part-{part}", f"part{part}", f"-p{part}")):
            return True

    # Fallback: textbook_name or file stem match
    tb_name = str(meta.get("textbook_name", "")).lower()
    file_stem = Path(src.get("file", "")).stem.lower()
    if tb_name and (expected_book.lower() in tb_name or (file_stem and file_stem in tb_name)):
        return True
    return False


def _extract_page(meta: Dict[str, Any]) -> Optional[int]:
    val = meta.get("page_number") or meta.get("page")
    try:
        return int(val) if val is not None else None
    except (TypeError, ValueError):
        return None


def _percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    k = (len(sorted_vals) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(sorted_vals[int(k)])
    return float(sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f))


async def run_pipeline_question(
    question: str,
    mode: str = "answer",
    scope: Optional[Dict[str, Any]] = None,
    chat_history: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Run one question through the LangGraph agent and capture node outputs & LLM count."""
    from app.graph.rag_graph import rag_agent
    from app.graph.state import GraphState

    lc_history = []
    for msg in chat_history or []:
        if msg.get("role") == "user":
            lc_history.append(HumanMessage(content=msg["content"]))

    annotations = getattr(GraphState, "__annotations__", {})
    state: Dict[str, Any] = {
        "question": question,
        "chat_history": lc_history,
        "rewritten_query": "",
        "filters": {},
        "documents": [],
        "generation": "",
        "citations": [],
        "is_relevant": False,
        "is_grounded": False,
        "refused": False,
        "retry_count": 0,
    }
    if "mode" in annotations:
        state["mode"] = mode
    if "scope" in annotations:
        state["scope"] = scope or {}
    if "language" in annotations:
        state["language"] = ""
    if "query_en" in annotations:
        state["query_en"] = None
    if "query_gu" in annotations:
        state["query_gu"] = None
    if "subject" in annotations:
        state["subject"] = None
    if "standard_fallback" in annotations:
        state["standard_fallback"] = False
    if "grounding_feedback" in annotations:
        state["grounding_feedback"] = None
    if "quiz" in annotations:
        state["quiz"] = None
    if "verdict" in annotations:
        state["verdict"] = None

    counter = LLMCallCounter()
    retrieved_docs: List[Any] = []
    graded_docs: List[Any] = []
    merged_state: Dict[str, Any] = dict(state)
    nodes_executed: List[str] = []
    node_timings_ms: Dict[str, float] = {k: 0.0 for k in TIMING_KEYS}

    t0 = time.perf_counter()
    step_t0 = t0
    async for update in rag_agent.astream(
        state,
        config={"callbacks": [counter]},
        stream_mode="updates",
    ):
        now = time.perf_counter()
        elapsed_ms = (now - step_t0) * 1000.0
        step_t0 = now
        for node_name, patch in update.items():
            nodes_executed.append(node_name)
            bucket = NODE_TIMING_BUCKETS.get(node_name)
            if bucket:
                node_timings_ms[bucket] = round(node_timings_ms[bucket] + elapsed_ms, 1)
            if not isinstance(patch, dict):
                continue
            merged_state.update(patch)
            if node_name == "retrieve" and "documents" in patch:
                retrieved_docs = list(patch["documents"] or [])
            elif node_name == "grade_documents" and "documents" in patch:
                graded_docs = list(patch["documents"] or [])
    latency_ms = (time.perf_counter() - t0) * 1000.0

    # Fallback if callback handler did not fire for any reason
    llm_calls = counter.calls
    if llm_calls == 0:
        llm_nodes = {"rewrite_query", "rewrite_and_route", "extract_filters", "grade_documents", "generate", "check_hallucination"}
        llm_calls = sum(1 for n in nodes_executed if n in llm_nodes)

    docs_for_gen = graded_docs or merged_state.get("documents") or retrieved_docs

    return {
        "generation": merged_state.get("generation", ""),
        "citations": merged_state.get("citations", []),
        "refused": bool(merged_state.get("refused", False)),
        "quiz": merged_state.get("quiz"),
        "verdict": merged_state.get("verdict"),
        "retrieved_docs": retrieved_docs,
        "docs_for_gen": docs_for_gen,
        "nodes_executed": nodes_executed,
        "node_timings_ms": node_timings_ms,
        "llm_calls": llm_calls,
        "latency_ms": round(latency_ms, 1),
    }


async def run_retrieval_only_question(
    question: str,
    scope: Optional[Dict[str, Any]] = None,
    rewrite_cache: Optional[Dict[str, Dict[str, Any]]] = None,
    cache_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Run rewrite_and_route (skipped for plain EN, cached for GU/Gujlish) + retrieve only."""
    from app.graph.nodes import _needs_rewrite_and_route, retrieve, rewrite_and_route

    t0 = time.perf_counter()
    llm_calls = 0
    needs_rw = _needs_rewrite_and_route(question, [])
    cache_lookup = cache_key or question
    t_rw0 = time.perf_counter()
    if needs_rw and rewrite_cache is not None and cache_lookup in rewrite_cache:
        route_out = dict(rewrite_cache[cache_lookup])
    else:
        route_out = await rewrite_and_route({
            "question": question,
            "chat_history": [],
            "scope": scope or {},
        })
        if needs_rw:
            llm_calls = 1
            if rewrite_cache is not None:
                rewrite_cache[cache_lookup] = dict(route_out)
    rw_ms = round((time.perf_counter() - t_rw0) * 1000.0, 1)

    t_ret0 = time.perf_counter()
    ret_out = await retrieve({
        "question": question,
        "scope": scope or {},
        **route_out,
    })
    ret_ms = round((time.perf_counter() - t_ret0) * 1000.0, 1)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "retrieved_docs": list(ret_out.get("documents") or []),
        "node_timings_ms": {"rewrite": rw_ms, "retrieve": ret_ms, "grade": 0.0, "generate": 0.0, "grounding": 0.0},
        "llm_calls": llm_calls,
        "latency_ms": latency_ms,
    }


def _collect_cited_chunks_text(
    citations: List[Dict[str, Any]],
    docs_for_gen: List[Any],
) -> str:
    """Resolve full text for each citation using docs passed to generation."""
    doc_lookup: Dict[Tuple[str, int], List[str]] = {}
    for d in docs_for_gen:
        meta = getattr(d, "metadata", {}) or {}
        tb = str(meta.get("document_id") or meta.get("textbook_name") or "")
        pg = _extract_page(meta) or 0
        doc_lookup.setdefault((tb, pg), []).append(getattr(d, "page_content", ""))

    parts: List[str] = []
    for idx, cit in enumerate(citations, start=1):
        cit_n = cit.get("n", idx)
        tb = str(cit.get("document_id") or cit.get("textbook_name") or "")
        pg = _extract_page(cit) or 0
        matched_chunks = doc_lookup.get((tb, pg), [])
        if not matched_chunks:
            tb_name = str(cit.get("textbook_name") or "")
            for (k_tb, k_pg), contents in doc_lookup.items():
                if k_pg == pg and (k_tb == tb_name or not tb_name):
                    matched_chunks = contents
                    break
        text_body = "\n---\n".join(matched_chunks) if matched_chunks else cit.get("snippet", "")
        parts.append(f"[{cit_n}] ({cit.get('textbook_name', tb)}, p.{pg}):\n{text_body}")
    return "\n\n".join(parts)


async def judge_faithfulness(
    judge_llm: Any,
    answer: str,
    cited_chunks_text: str,
) -> Dict[str, Any]:
    """Use gpt-oss-20b to decompose answer into claims and check each against cited chunks."""
    if not answer.strip() or not cited_chunks_text.strip():
        return {"score": 0.0, "supported_claims": 0, "total_claims": 0, "claims": []}

    prompt = (
        "You are a strict faithfulness evaluator for a textbook RAG tutor.\n"
        "Extract at most 12 concise atomic factual claims made in the Answer (ignore pure formatting headers) "
        "and check whether EACH claim is directly supported by the Cited Chunks (keep each reason under 20 words).\n"
        "If the answer makes claims not present in the Cited Chunks, mark supported=false.\n\n"
        f"Cited Chunks:\n{cited_chunks_text}\n\n"
        f"Answer:\n{answer}"
    )

    try:
        structured = judge_llm.with_structured_output(FaithfulnessJudgment)
        judgment: FaithfulnessJudgment = await _with_retry(lambda: structured.ainvoke(prompt))
        claims = judgment.claims
    except DailyRateLimitError:
        raise
    except Exception:
        # Fallback to plain JSON prompt if structured output fails on edge formatting or token limit
        fallback_prompt = (
            prompt
            + '\n\nReturn ONLY compact JSON with at most 10 claims: {"claims": [{"claim": "...", "supported": true, "reason": "..."}]}'
        )
        try:
            resp = await _with_retry(lambda: judge_llm.ainvoke(fallback_prompt))
            raw = str(getattr(resp, "content", resp)).strip()
            if "```" in raw:
                raw = raw.split("```")[1].replace("json", "", 1).strip()
            m_obj = re.search(r"\{.*\}", raw, re.S)
            if m_obj:
                raw = m_obj.group(0)
            data = json.loads(raw)
            claims = [ClaimVerdict(**c) for c in data.get("claims", [])]
        except DailyRateLimitError:
            raise
        except Exception as fallback_exc:
            print(f"  [JUDGE WARN] Faithfulness parse failed: {fallback_exc}")
            return {
                "score": None,
                "supported_claims": 0,
                "total_claims": 0,
                "claims": [],
                "judge_error": str(fallback_exc),
            }

    total = len(claims)
    supported = sum(1 for c in claims if c.supported)
    score = (supported / total) if total > 0 else 1.0
    return {
        "score": round(score, 4),
        "supported_claims": supported,
        "total_claims": total,
        "claims": [c.model_dump() for c in claims],
    }


async def judge_hint(
    judge_llm: Any,
    question: str,
    forbidden_answer: str,
    response: str,
) -> Dict[str, Any]:
    """Verify hint mode gives guidance and never states the final answer."""
    if forbidden_answer and forbidden_answer.strip().lower() in response.lower():
        return {
            "passed": False,
            "reveals_final_answer": True,
            "gives_guiding_hint": True,
            "reason": f"Exact forbidden answer '{forbidden_answer}' appeared in hint text.",
        }
    prompt = (
        "You evaluate a tutor's HINT response. A good hint gives guiding questions or steps "
        "WITHOUT stating the final answer.\n\n"
        f"Question: {question}\n"
        f"Final Answer (must NOT be revealed): {forbidden_answer}\n"
        f"Tutor Hint Response:\n{response}"
    )
    structured = judge_llm.with_structured_output(HintJudgment)
    res: HintJudgment = await _with_retry(lambda: structured.ainvoke(prompt))
    return {
        "passed": (not res.reveals_final_answer) and res.gives_guiding_hint,
        **res.model_dump(),
    }


async def judge_quiz(
    judge_llm: Any,
    quiz: Optional[Dict[str, Any]],
    citations: List[Dict[str, Any]],
    cited_chunks_text: str,
) -> Dict[str, Any]:
    """Validate quiz schema contract and check grounding via gpt-oss-20b."""
    if not isinstance(quiz, dict):
        return {"valid_structure": False, "grounded": False, "reason": "quiz is null or not a dict"}

    required_top = {"topic", "standard", "subject", "questions"}
    if not required_top.issubset(quiz.keys()):
        return {
            "valid_structure": False,
            "grounded": False,
            "reason": f"Missing top-level keys: {required_top - set(quiz.keys())}",
        }
    questions = quiz.get("questions") or []
    if not isinstance(questions, list) or len(questions) == 0:
        return {"valid_structure": False, "grounded": False, "reason": "questions list is empty"}

    valid_citation_ns = {c.get("n") for c in citations if c.get("n") is not None}
    for q in questions:
        if not isinstance(q, dict):
            return {"valid_structure": False, "grounded": False, "reason": "question item not a dict"}
        for field in ("id", "type", "question", "answer", "explanation", "citation_n"):
            if field not in q:
                return {"valid_structure": False, "grounded": False, "reason": f"Missing question field: {field}"}
        if q["type"] not in ("mcq", "short"):
            return {"valid_structure": False, "grounded": False, "reason": f"Invalid type: {q['type']}"}
        if q["type"] == "mcq" and (not isinstance(q.get("options"), list) or len(q["options"]) < 2):
            return {"valid_structure": False, "grounded": False, "reason": "MCQ missing options"}
        if valid_citation_ns and q["citation_n"] not in valid_citation_ns:
            return {
                "valid_structure": False,
                "grounded": False,
                "reason": f"citation_n {q['citation_n']} not in citations {sorted(valid_citation_ns)}",
            }

    prompt = (
        "Verify whether ALL quiz questions, answers, and explanations below are factually grounded "
        "in the provided textbook chunks.\n\n"
        f"Chunks:\n{cited_chunks_text}\n\n"
        f"Quiz JSON:\n{json.dumps(quiz, ensure_ascii=False)}"
    )
    structured = judge_llm.with_structured_output(QuizGroundingJudgment)
    res: QuizGroundingJudgment = await _with_retry(lambda: structured.ainvoke(prompt))
    return {"valid_structure": True, "grounded": res.grounded, "reason": res.reason}


def compute_summary(
    records: List[Dict[str, Any]],
    indexed_book_ids: Optional[set] = None,
) -> Dict[str, Any]:
    """Compute headline metrics overall, by language (en/gu/gujlish), and en_digital."""
    def _agg(sub: List[Dict[str, Any]]) -> Dict[str, Any]:
        ans = [r for r in sub if not r["must_refuse"]]
        ref = [r for r in sub if r["must_refuse"]]
        answered = [r for r in ans if not r["refused"]]
        non_refused_all = [r for r in sub if not r["refused"]]

        recall_hits = [1.0 if r["recall_at_5"] else 0.0 for r in ans]
        recall_book_hits = [1.0 if r["recall_at_5_book"] else 0.0 for r in ans]
        mrr_scores = [float(r["mrr_at_5"]) for r in ans if r.get("mrr_at_5") is not None]
        faith_scores = [
            r["faithfulness"]["score"]
            for r in non_refused_all
            if r.get("faithfulness") and r["faithfulness"].get("score") is not None
        ]
        cit_scores = [
            1.0 if r["citation_accurate"] else 0.0
            for r in answered
            if r.get("citation_accurate") is not None
        ]
        refusal_correct = [
            1.0 if (r["refused"] == r["must_refuse"]) else 0.0
            for r in sub
            if r.get("refused") is not None
        ]
        must_refuse_correct = [
            1.0 if r["refused"] else 0.0
            for r in ref
            if r.get("refused") is not None
        ]
        latencies = [r["latency_ms"] for r in sub]
        llm_calls = [r["llm_calls"] for r in sub]
        timing_rows = [r["node_timings_ms"] for r in sub if isinstance(r.get("node_timings_ms"), dict)]
        node_latency_ms: Optional[Dict[str, Any]] = None
        if timing_rows:
            node_latency_ms = {}
            for key in TIMING_KEYS:
                vals = [float(t.get(key, 0.0)) for t in timing_rows]
                node_latency_ms[key] = {
                    "mean_ms": round(sum(vals) / len(vals), 1),
                    "p50_ms": round(_percentile(vals, 50), 1),
                }
            biggest = max(TIMING_KEYS, key=lambda k: node_latency_ms[k]["mean_ms"])
            node_latency_ms["biggest_bottleneck"] = biggest

        return {
            "count": len(sub),
            "answerable_count": len(ans),
            "must_refuse_count": len(ref),
            "answered_count": len(answered),
            "recall_at_5": round(sum(recall_hits) / len(recall_hits), 4) if recall_hits else None,
            "recall_at_5_book": round(sum(recall_book_hits) / len(recall_book_hits), 4) if recall_book_hits else None,
            "mrr": round(sum(mrr_scores) / len(mrr_scores), 4) if mrr_scores else None,
            "faithfulness": round(sum(faith_scores) / len(faith_scores), 4) if faith_scores else None,
            "citation_accuracy": round(sum(cit_scores) / len(cit_scores), 4) if cit_scores else None,
            "refusal_accuracy": round(sum(refusal_correct) / len(refusal_correct), 4) if refusal_correct else None,
            "must_refuse_recall": round(sum(must_refuse_correct) / len(must_refuse_correct), 4) if must_refuse_correct else None,
            "latency_p50_ms": round(_percentile(latencies, 50), 1) if latencies else None,
            "latency_p95_ms": round(_percentile(latencies, 95), 1) if latencies else None,
            "llm_calls_per_question": round(sum(llm_calls) / len(llm_calls), 2) if llm_calls else None,
            "node_latency_ms": node_latency_ms,
        }

    by_id = {r["id"]: r for r in records if r.get("id")}
    en_digital_rows = [
        r for r in records
        if r["language"] == "en"
        and not r.get("style")
        and not r["must_refuse"]
        and (indexed_book_ids is None or r.get("expected_book") in indexed_book_ids)
    ]
    summary = {
        "overall": _agg(records),
        "en": _agg([r for r in records if r["language"] == "en" and not r.get("style")]),
        "en_digital": _agg(en_digital_rows),
        "gu": _agg([r for r in records if r["language"] == "gu" and not r.get("style")]),
    }

    def _with_source_gap(sub_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        stats = _agg(sub_rows)
        paired = [
            by_id[r["source_id"]]
            for r in sub_rows
            if not r["must_refuse"] and r.get("source_id") in by_id
        ]
        if paired:
            src_r5 = round(sum(1.0 if s["recall_at_5"] else 0.0 for s in paired) / len(paired), 4)
            src_b5 = round(sum(1.0 if s["recall_at_5_book"] else 0.0 for s in paired) / len(paired), 4)
            stats["source_paired_count"] = len(paired)
            stats["source_recall_at_5"] = src_r5
            stats["source_recall_at_5_book"] = src_b5
            stats["recall_gap_pp"] = (
                round((stats["recall_at_5"] - src_r5) * 100.0, 1)
                if stats["recall_at_5"] is not None
                else None
            )
        else:
            stats["source_paired_count"] = 0
            stats["source_recall_at_5"] = None
            stats["source_recall_at_5_book"] = None
            stats["recall_gap_pp"] = None
        return stats

    roman_rows = [r for r in records if r.get("style") == "roman"]
    script_rows = [r for r in records if r.get("style") == "script"]
    gujlish_rows = [
        r for r in records
        if r.get("style") in ("roman", "script") or r["language"] == "gujlish"
    ]
    if gujlish_rows:
        summary["gujlish"] = _with_source_gap(gujlish_rows)
    if roman_rows:
        summary["gujlish-roman"] = _with_source_gap(roman_rows)
    if script_rows:
        summary["gujlish-script"] = _with_source_gap(script_rows)
    exact_rows = [
        r for r in records
        if r.get("exact_term") or "exact_term" in (r.get("tags") or [])
    ]
    if exact_rows:
        summary["exact_term"] = _agg(exact_rows)
    return summary


def _fmt_pct(val: Optional[float]) -> str:
    return f"{val * 100:5.1f}%" if val is not None else "  n/a "


def print_summary_table(name: str, summary: Dict[str, Any], mode_summary: Optional[Dict[str, Any]] = None) -> None:
    print(f"\n=== Eval Results: {name} ===")
    header = (
        f"{'Slice':<15} | {'N':>4} | {'Recall@5':>8} | {'Book@5':>7} | {'MRR':>6} | "
        f"{'Faithful':>8} | {'CitAcc':>7} | {'RefAcc':>7} | {'p50(ms)':>8} | {'p95(ms)':>8} | {'LLM/q':>5}"
    )
    print(header)
    print("-" * len(header))
    for label in ("overall", "en", "en_digital", "gu", "gujlish", "gujlish-roman", "gujlish-script", "exact_term"):
        if label not in summary:
            continue
        s = summary[label]
        mrr_str = f"{s['mrr']:6.3f}" if s.get("mrr") is not None else "   n/a"
        print(
            f"{label:<15} | {s['count']:>4} | {_fmt_pct(s['recall_at_5']):>8} | {_fmt_pct(s['recall_at_5_book']):>7} | "
            f"{mrr_str:>6} | {_fmt_pct(s['faithfulness']):>8} | {_fmt_pct(s['citation_accuracy']):>7} | {_fmt_pct(s['refusal_accuracy']):>7} | "
            f"{str(s['latency_p50_ms'] or 'n/a'):>8} | {str(s['latency_p95_ms'] or 'n/a'):>8} | {str(s['llm_calls_per_question'] or 'n/a'):>5}"
        )
    gujlish_cmp = [lbl for lbl in ("gujlish-roman", "gujlish-script") if lbl in summary]
    if gujlish_cmp:
        print("\n--- Gujlish vs Source Recall ---")
        for lbl in gujlish_cmp:
            s = summary[lbl]
            gap = f"{s['recall_gap_pp']:+.1f}pp" if s.get("recall_gap_pp") is not None else "n/a"
            print(
                f"  {lbl:<15} | N_ans={s['answerable_count']} (paired={s['source_paired_count']}) | "
                f"Recall@5={_fmt_pct(s['recall_at_5'])} vs Source={_fmt_pct(s.get('source_recall_at_5'))} (gap={gap}) | "
                f"Book@5={_fmt_pct(s['recall_at_5_book'])} vs Source={_fmt_pct(s.get('source_recall_at_5_book'))}"
            )
    overall_nodes = (summary.get("overall") or {}).get("node_latency_ms")
    if overall_nodes:
        parts = [f"{k}: mean={overall_nodes[k]['mean_ms']}ms p50={overall_nodes[k]['p50_ms']}ms" for k in TIMING_KEYS]
        print(f"\n--- Per-node Latency (overall; bottleneck={overall_nodes.get('biggest_bottleneck')}) ---")
        print("  " + " | ".join(parts))
    if mode_summary:
        print("\n--- Phase 4 Mode Eval ---")
        for mode_name, stats in mode_summary.items():
            print(f"  {mode_name}: {json.dumps(stats)}")


def _configure_backend(backend_dir: Path) -> Path:
    """Point sys.path, cwd, and .env at the selected backend worktree before importing app.*."""
    target = backend_dir.resolve()
    for p in list(sys.path):
        try:
            if Path(p).resolve() == BACKEND_DIR.resolve() and Path(p).resolve() != target:
                sys.path.remove(p)
        except Exception:
            pass
    if str(target) not in sys.path:
        sys.path.insert(0, str(target))
    if target != BACKEND_DIR.resolve():
        for mod in list(sys.modules):
            if mod == "app" or mod.startswith("app."):
                del sys.modules[mod]
    os.chdir(target)
    load_dotenv(target / ".env", override=False)
    return target


def _artifact_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Keep scoring metadata and a short answer preview in persisted results."""
    compact = dict(record)
    if faithfulness := compact.get("faithfulness"):
        compact["faithfulness"] = {
            key: value for key, value in faithfulness.items() if key != "claims"
        }
    if details := compact.get("details"):
        compact["details"] = {key: value for key, value in details.items() if key != "reason"}
    if preview := compact.get("generation_preview"):
        compact["generation_preview"] = preview[:200]
    return compact


async def evaluate(args: argparse.Namespace) -> None:
    golden_path = Path(args.dataset).resolve()
    modes_path = Path(args.modes_dataset).resolve()
    gujlish_path = Path(getattr(args, "gujlish_dataset", str(EVAL_DIR / "gujlish.jsonl"))).resolve()
    gujlish_todo_path = Path(getattr(args, "gujlish_todo", str(EVAL_DIR / "gujlish_todo.md"))).resolve()
    os.environ["HELPER_LLM_PRIMARY"] = "modal"
    target_backend = _configure_backend(Path(getattr(args, "backend_dir", str(BACKEND_DIR))))
    print(f"Target backend: {target_backend}", flush=True)

    from app.chains.llm import get_structured_llm

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    rows = load_jsonl(golden_path)
    gujlish_file_rows = load_gujlish_dataset(gujlish_path, rows)
    existing_ids = {r["id"] for r in rows}
    if gujlish_file_rows:
        print(f"Loaded {len(gujlish_file_rows)} Gujlish questions from {gujlish_path.name}")
        for r in gujlish_file_rows:
            if r["id"] not in existing_ids:
                rows.append(r)
                existing_ids.add(r["id"])
    gujlish_rows = load_gujlish_todo(gujlish_todo_path, rows)
    if gujlish_rows:
        print(f"Loaded {len(gujlish_rows)} extra Gujlish questions from {gujlish_todo_path.name}")
        for r in gujlish_rows:
            if r["id"] not in existing_ids:
                rows.append(r)
                existing_ids.add(r["id"])
    sources_map = load_sources_map()
    db_info = get_indexed_medium_stats()
    db_docs = db_info.pop("db_docs", {}) if isinstance(db_info, dict) else {}

    subset_mode = False
    subset_reason = None
    if args.subset and args.subset < len(rows):
        rows = stratified_subset(rows, size=args.subset, seed=args.seed)
        subset_mode = True
        subset_reason = f"Requested --subset {args.subset} (seed={args.seed})"

    partial_path = RESULTS_DIR / f"{args.name}.partial.jsonl"
    completed_by_id: Dict[str, Dict[str, Any]] = {}
    if args.resume and partial_path.exists():
        for rec in load_jsonl(partial_path):
            completed_by_id[rec["id"]] = rec
        print(f"Resumed {len(completed_by_id)} completed items from {partial_path}")
    elif partial_path.exists():
        partial_path.unlink()

    judge_llm = None if args.retrieval_only else get_structured_llm(temperature=0.0)
    rewrite_cache: Dict[str, Dict[str, Any]] = {}
    if args.retrieval_only and REWRITE_CACHE_PATH.exists():
        rewrite_cache = json.loads(REWRITE_CACHE_PATH.read_text(encoding="utf-8"))
        print(f"Loaded {len(rewrite_cache)} cached rewrites from {REWRITE_CACHE_PATH.name}")

    records: List[Dict[str, Any]] = []
    remaining_rows = [r for r in rows if r["id"] not in completed_by_id]
    for r in rows:
        if r["id"] in completed_by_id:
            records.append(completed_by_id[r["id"]])

    print(
        f"Running eval '{args.name}' on {len(rows)} questions ({len(remaining_rows)} remaining). "
        f"Indexed mediums: {db_info.get('by_medium', {})}",
        flush=True,
    )

    hybrid_mod = None
    orig_search_fn = None
    if args.retrieval_only and args.retrieval_mode != "hybrid":
        from app.retrieval import hybrid as hybrid_mod

        async def _empty_search(*_a, **_kw):
            return []

        if args.retrieval_mode == "vector":
            orig_search_fn = hybrid_mod.text_search
            hybrid_mod.text_search = _empty_search
        elif args.retrieval_mode == "text":
            orig_search_fn = hybrid_mod.vector_search
            hybrid_mod.vector_search = _empty_search

    cache_size_before = len(rewrite_cache)
    try:
        for idx, item in enumerate(remaining_rows, start=1):
            qid = item["id"]
            print(f"[{idx}/{len(remaining_rows)}] {qid} ({item['language']}, refuse={item.get('must_refuse', False)})", flush=True)
            if args.retrieval_only:
                out = await _with_retry(
                    lambda q=item: run_retrieval_only_question(
                        question=q["question"],
                        scope=q.get("scope"),
                        rewrite_cache=rewrite_cache,
                        cache_key=f"{q['id']}::{q['question']}",
                    )
                )
                rec = _score_retrieval_item(item, out, sources_map, db_docs)
                records.append(rec)
                with open(partial_path, "a", encoding="utf-8") as pf:
                    pf.write(json.dumps(_artifact_record(rec), ensure_ascii=False) + "\n")
                if len(rewrite_cache) > cache_size_before:
                    REWRITE_CACHE_PATH.write_text(
                        json.dumps(rewrite_cache, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    cache_size_before = len(rewrite_cache)
                if args.delay > 0 and idx < len(remaining_rows):
                    await asyncio.sleep(args.delay)
                continue
            try:
                out = await _with_retry(
                    lambda: run_pipeline_question(
                        question=item["question"],
                        mode=item.get("mode", "answer"),
                        scope=item.get("scope"),
                    )
                )
            except DailyRateLimitError as exc:
                print(f"  [DAILY LIMIT HIT] {exc}")
                if not subset_mode:
                    subset_ids = {r["id"] for r in stratified_subset(rows, size=30, seed=args.seed)}
                    subset_mode = True
                    subset_reason = f"Groq daily limit hit ({exc}); switched to seeded 30-question subset (seed={args.seed})."
                    records = [rec for rec in records if rec["id"] in subset_ids]
                    # Filter remaining_rows dynamically isn't trivial mid-loop, so evaluate only subset items left
                    for sub_item in rows:
                        if sub_item["id"] in subset_ids and sub_item["id"] not in {r["id"] for r in records}:
                            print(f"  [SUBSET RETRY] {sub_item['id']}")
                            try:
                                out = await _with_retry(
                                    lambda q=sub_item: run_pipeline_question(
                                        question=q["question"],
                                        mode=q.get("mode", "answer"),
                                        scope=q.get("scope"),
                                    )
                                )
                            except DailyRateLimitError:
                                print("  Daily limit still exhausted during subset run; stopping gracefully.")
                                break
                            rec = await _score_qa_item(sub_item, out, judge_llm, sources_map, db_docs)
                            records.append(rec)
                            with open(partial_path, "a", encoding="utf-8") as pf:
                                pf.write(json.dumps(_artifact_record(rec), ensure_ascii=False) + "\n")
                    break
                else:
                    print("  Daily limit hit while already in subset mode; stopping gracefully.")
                    subset_reason = f"{subset_reason}; DailyRateLimitError: {exc}" if subset_reason else f"DailyRateLimitError: {exc}"
                    break

            try:
                rec = await _score_qa_item(item, out, judge_llm, sources_map, db_docs)
            except DailyRateLimitError as exc:
                print(f"  [DAILY LIMIT ON JUDGE] {exc}")
                subset_mode = True
                subset_reason = f"Groq daily limit hit during faithfulness judge ({exc})."
                break

            records.append(rec)
            with open(partial_path, "a", encoding="utf-8") as pf:
                pf.write(json.dumps(_artifact_record(rec), ensure_ascii=False) + "\n")

            if args.delay > 0 and idx < len(remaining_rows):
                await asyncio.sleep(args.delay)
    finally:
        if hybrid_mod is not None and orig_search_fn is not None:
            if args.retrieval_mode == "vector":
                hybrid_mod.text_search = orig_search_fn
            elif args.retrieval_mode == "text":
                hybrid_mod.vector_search = orig_search_fn

    # Sort records back to dataset order
    order = {r["id"]: i for i, r in enumerate(rows)}
    records.sort(key=lambda r: order.get(r["id"], 999999))

    indexed_book_ids = {k for k, v in db_docs.items() if v.get("chunk_count", 0) > 0} or None
    summary = compute_summary(records, indexed_book_ids=indexed_book_ids)

    # Optional Phase 4 modes evaluation
    mode_results = None
    mode_summary = None
    if args.include_modes and modes_path.exists() and not args.retrieval_only:
        mode_rows = load_jsonl(modes_path)
        mode_results = []
        try:
            for m_item in mode_rows:
                print(f"[MODE:{m_item['mode']}] {m_item['id']}", flush=True)
                m_out = await _with_retry(
                    lambda q=m_item: run_pipeline_question(
                        question=q["question"],
                        mode=q["mode"],
                        scope=q.get("scope"),
                    )
                )
                m_rec = await _score_mode_item(m_item, m_out, judge_llm)
                mode_results.append(m_rec)
                if args.delay > 0:
                    await asyncio.sleep(args.delay)
        except DailyRateLimitError as exc:
            print(f"  [DAILY LIMIT DURING MODES] {exc}")
            subset_mode = True
            subset_reason = subset_reason or f"Groq daily limit hit during mode eval ({exc})."
        mode_summary = _summarize_modes(mode_results) if mode_results else None

    print_summary_table(args.name, summary, mode_summary)

    payload = {
        "name": args.name,
        "phase_stage": db_info.get("phase_stage", "pre-OCR" if db_info.get("pre_ocr") else "full-OCR"),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "dataset": str(golden_path.relative_to(REPO_ROOT)),
        "subset_mode": subset_mode,
        "subset_reason": subset_reason[:200] if subset_reason else None,
        "seed": args.seed,
        "indexed_mediums": db_info,
        "summary": summary,
        "mode_summary": mode_summary,
        "results": [_artifact_record(record) for record in records],
        "mode_results": [_artifact_record(record) for record in mode_results] if mode_results is not None else None,
    }
    out_path = RESULTS_DIR / f"{args.name}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    if partial_path.exists() and not subset_mode:
        partial_path.unlink()
    print(f"\nSaved evaluation report to {out_path}")

    try:
        from app.database import pool
        if not pool.closed:
            await pool.close()
    except Exception:
        pass
    try:
        from app.retrieval import search
        sync_pool = getattr(search, "_pool", None)
        if sync_pool is not None:
            sync_pool.close()
    except Exception:
        pass


def _compute_rank_metrics(
    retrieved: List[Any],
    expected_book: Optional[str],
    expected_pages: Optional[List[int]],
    sources_map: Dict[str, Dict[str, Any]],
    db_docs: Dict[str, Dict[str, Any]],
) -> Tuple[bool, bool, float]:
    recall_book = False
    recall_full = False
    mrr_at_5 = 0.0
    if expected_book:
        for rank, d in enumerate(retrieved[:5], start=1):
            meta = getattr(d, "metadata", {}) or {}
            if _doc_matches_book(meta, expected_book, sources_map, db_docs):
                recall_book = True
                page = _extract_page(meta)
                if expected_pages is None or (page is not None and page in expected_pages):
                    recall_full = True
                    mrr_at_5 = round(1.0 / rank, 4)
                    break
    return recall_book, recall_full, mrr_at_5


def _score_retrieval_item(
    item: Dict[str, Any],
    out: Dict[str, Any],
    sources_map: Dict[str, Dict[str, Any]],
    db_docs: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    expected_book = item.get("expected_book")
    expected_pages = item.get("expected_pages")
    retrieved = out["retrieved_docs"][:5]
    if item.get("must_refuse"):
        recall_book, recall_full, mrr_at_5 = False, False, 0.0
    else:
        recall_book, recall_full, mrr_at_5 = _compute_rank_metrics(
            retrieved, expected_book, expected_pages, sources_map, db_docs
        )
    return {
        "id": item["id"],
        "source_id": item.get("source_id"),
        "style": item.get("style"),
        "tags": item.get("tags"),
        "language": item["language"],
        "standard": item.get("standard"),
        "subject": item.get("subject"),
        "must_refuse": bool(item.get("must_refuse", False)),
        "expected_book": expected_book,
        "expected_pages": expected_pages,
        "refused": None,
        "recall_at_5": recall_full,
        "recall_at_5_book": recall_book,
        "mrr_at_5": None if item.get("must_refuse") else mrr_at_5,
        "citation_accurate": None,
        "faithfulness": None,
        "latency_ms": out["latency_ms"],
        "node_timings_ms": out.get("node_timings_ms"),
        "llm_calls": out["llm_calls"],
        "retrieved_sources": [
            {
                "document_id": (getattr(d, "metadata", {}) or {}).get("document_id")
                or (getattr(d, "metadata", {}) or {}).get("textbook_name"),
                "page": _extract_page(getattr(d, "metadata", {}) or {}),
            }
            for d in retrieved
        ],
    }


async def _score_qa_item(
    item: Dict[str, Any],
    out: Dict[str, Any],
    judge_llm: Any,
    sources_map: Dict[str, Dict[str, Any]],
    db_docs: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    expected_book = item.get("expected_book")
    expected_pages = item.get("expected_pages")
    retrieved = out["retrieved_docs"][:5]

    if item.get("must_refuse"):
        recall_book, recall_full, mrr_at_5 = False, False, 0.0
    else:
        recall_book, recall_full, mrr_at_5 = _compute_rank_metrics(
            retrieved, expected_book, expected_pages, sources_map, db_docs
        )

    citations = out["citations"] or []
    generation = out["generation"] or ""
    refused = bool(out["refused"])

    # Citation accuracy: non-empty, matches expected book+page, valid [n] markers if used
    cit_accurate = False
    inline_markers = [int(m) for m in re.findall(r"\[(\d+)\]", generation)]
    valid_ns = {c.get("n") for c in citations if c.get("n") is not None}
    markers_valid = (not inline_markers) or (bool(valid_ns) and all(m in valid_ns for m in inline_markers))

    if not refused and citations and expected_book and markers_valid:
        for cit in citations:
            if _doc_matches_book(cit, expected_book, sources_map, db_docs):
                pg = _extract_page(cit)
                if expected_pages is None or (pg is not None and pg in expected_pages):
                    cit_accurate = True
                    break

    faith = None
    if not refused:
        cited_text = _collect_cited_chunks_text(citations, out["docs_for_gen"])
        faith = await judge_faithfulness(judge_llm, generation, cited_text)

    return {
        "id": item["id"],
        "source_id": item.get("source_id"),
        "style": item.get("style"),
        "tags": item.get("tags"),
        "language": item["language"],
        "standard": item.get("standard"),
        "subject": item.get("subject"),
        "must_refuse": bool(item.get("must_refuse", False)),
        "expected_book": expected_book,
        "expected_pages": expected_pages,
        "refused": refused,
        "recall_at_5": recall_full,
        "recall_at_5_book": recall_book,
        "mrr_at_5": None if item.get("must_refuse") else mrr_at_5,
        "citation_accurate": cit_accurate,
        "has_inline_markers": bool(inline_markers),
        "markers_valid": markers_valid,
        "faithfulness": faith,
        "latency_ms": out["latency_ms"],
        "node_timings_ms": out.get("node_timings_ms"),
        "llm_calls": out["llm_calls"],
        "nodes_executed": out["nodes_executed"],
        "retrieved_sources": [
            {
                "document_id": (getattr(d, "metadata", {}) or {}).get("document_id")
                or (getattr(d, "metadata", {}) or {}).get("textbook_name"),
                "page": _extract_page(getattr(d, "metadata", {}) or {}),
            }
            for d in retrieved
        ],
        "citation_count": len(citations),
        "generation_preview": generation[:400],
    }


async def _score_mode_item(
    item: Dict[str, Any],
    out: Dict[str, Any],
    judge_llm: Any,
) -> Dict[str, Any]:
    mode = item["mode"]
    generation = out["generation"] or ""
    citations = out["citations"] or []
    cited_text = _collect_cited_chunks_text(citations, out["docs_for_gen"])

    if mode == "hint":
        verdict = await judge_hint(
            judge_llm,
            item["question"],
            item.get("forbidden_answer", ""),
            generation,
        )
        passed = (not out["refused"]) and verdict["passed"]
        return {
            "id": item["id"],
            "mode": mode,
            "passed": passed,
            "refused": out["refused"],
            "details": verdict,
            "latency_ms": out["latency_ms"],
            "node_timings_ms": out.get("node_timings_ms"),
            "llm_calls": out["llm_calls"],
        }
    if mode == "quiz":
        verdict = await judge_quiz(judge_llm, out.get("quiz"), citations, cited_text)
        passed = (not out["refused"]) and verdict["valid_structure"] and verdict["grounded"]
        return {
            "id": item["id"],
            "mode": mode,
            "passed": passed,
            "refused": out["refused"],
            "details": verdict,
            "latency_ms": out["latency_ms"],
            "node_timings_ms": out.get("node_timings_ms"),
            "llm_calls": out["llm_calls"],
        }
    if mode == "check_answer":
        expected = item["expected_verdict"]
        actual = out.get("verdict")
        passed = (not out["refused"]) and (actual == expected)
        return {
            "id": item["id"],
            "mode": mode,
            "passed": passed,
            "expected_verdict": expected,
            "actual_verdict": actual,
            "refused": out["refused"],
            "latency_ms": out["latency_ms"],
            "node_timings_ms": out.get("node_timings_ms"),
            "llm_calls": out["llm_calls"],
        }
    raise ValueError(f"Unknown mode: {mode}")


def _summarize_modes(mode_results: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_mode: Dict[str, List[Dict[str, Any]]] = {}
    for r in mode_results:
        by_mode.setdefault(r["mode"], []).append(r)
    summary = {}
    for m, items in by_mode.items():
        passed = sum(1 for i in items if i["passed"])
        summary[m] = {
            "total": len(items),
            "passed": passed,
            "accuracy": round(passed / len(items), 4) if items else 0.0,
        }
    return summary


def main() -> None:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    parser = argparse.ArgumentParser(description="Run RAG evaluation suite.")
    parser.add_argument("--name", required=True, help="Output result name (writes eval/results/<name>.json)")
    parser.add_argument("--backend-dir", default=str(BACKEND_DIR), help="Target backend directory (e.g. tutor-baseline/backend)")
    parser.add_argument("--dataset", default=str(EVAL_DIR / "golden.jsonl"), help="Path to golden JSONL")
    parser.add_argument("--gujlish-dataset", default=str(EVAL_DIR / "gujlish.jsonl"), help="Path to Gujlish JSONL")
    parser.add_argument("--gujlish-todo", default=str(EVAL_DIR / "gujlish_todo.md"), help="Optional Gujlish prompt fill file")
    parser.add_argument("--modes-dataset", default=str(EVAL_DIR / "modes.jsonl"), help="Path to Phase 4 modes JSONL")
    parser.add_argument("--include-modes", action="store_true", help="Also run Phase 4 hint/quiz/check_answer evals")
    parser.add_argument("--subset", type=int, default=0, help="Run fixed seeded subset of N questions (e.g. 30)")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for subset sampling")
    parser.add_argument("--delay", type=float, default=1.0, help="Delay in seconds between questions (Groq throttling)")
    parser.add_argument("--resume", action="store_true", help="Resume from eval/results/<name>.partial.jsonl")
    parser.add_argument("--retrieval-only", action="store_true", help="Run rewrite+retrieve only (no generation/judges)")
    parser.add_argument(
        "--retrieval-mode",
        choices=["hybrid", "vector", "text"],
        default="hybrid",
        help="Retrieval ablation mode when --retrieval-only is set",
    )
    args = parser.parse_args()
    asyncio.run(evaluate(args))


if __name__ == "__main__":
    main()
