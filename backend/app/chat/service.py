import json
import logging
from fastapi import HTTPException
from langchain_core.messages import HumanMessage, AIMessage
from ..config import settings
from ..graph.rag_graph import run_rag_agent
from ..sessions.service import add_message, get_session_history, update_session_title

logger = logging.getLogger(__name__)

REFUSAL_MESSAGE = (
    "The requested information is unavailable in the provided "
    "Gujarat State Board textbooks."
)


def _convert_to_langchain_messages(history: list) -> list:
    """Convert DB chat history (ChatMessage objects) to LangChain message format."""
    messages = []
    for msg in history:
        content = msg.content if hasattr(msg, 'content') else str(msg)
        role = msg.role if hasattr(msg, 'role') else 'user'
        if role in ('assistant', 'ai'):
            messages.append(AIMessage(content=content))
        else:
            messages.append(HumanMessage(content=content))
    return messages


def _generate_session_title(query: str) -> str:
    """Generate a clean session title from the query."""
    stop_words = {
        "what", "are", "the", "is", "can", "you", "please", "pls",
        "tell", "me", "about", "how", "to", "explain", "provide",
    }
    clean_words = [
        w for w in query.replace("?", "").replace(".", "").split()
        if w.lower() not in stop_words
    ]
    if not clean_words:
        clean_words = query.split()[:4]
    clean_title = " ".join([w.capitalize() for w in clean_words[:5]])
    if len(clean_title) > 35:
        clean_title = clean_title[:35].rstrip()
    return clean_title


async def check_daily_message_limit(db, user_id: str) -> None:
    """Enforce per-user daily message cap since midnight IST (Asia/Kolkata)."""
    limit = int(getattr(settings, "DAILY_MESSAGE_LIMIT", 50))
    cursor = await db.execute(
        """
        SELECT COUNT(*)::int AS cnt
        FROM messages m
        JOIN sessions s ON s.id = m.session_id
        WHERE s.user_id = %s
          AND m.role = 'user'
          AND m.created_at >= (
              (date_trunc('day', timezone('Asia/Kolkata', CURRENT_TIMESTAMP)) AT TIME ZONE 'Asia/Kolkata')
              AT TIME ZONE current_setting('TIMEZONE')
          )
        """,
        (user_id,),
    )
    row = await cursor.fetchone()
    if isinstance(row, dict):
        used = int(row.get("cnt") or 0)
    elif isinstance(row, (tuple, list)) and row:
        used = int(row[0] or 0)
    else:
        used = 0
    if used >= limit:
        raise HTTPException(
            status_code=429,
            detail="Daily limit reached, try again tomorrow",
        )


async def process_chat(
    db,
    session_id: str,
    user_message: str,
    user_id: str,
    mode: str = "answer",
    scope: dict | None = None,
):
    """
    Full RAG pipeline orchestration using LangGraph agent:
    1. Save user message to DB
    2. Get conversation history and convert to LangChain format
    3. Auto-update session title if default
    4. Run the LangGraph RAG agent
    5. Save assistant response to DB immediately (persists even if user leaves the tab)
    6. Stream the response via SSE events
    """
    mode = mode or "answer"
    scope = scope or {}
    # 1. Save user message immediately and keep its ID for deduplication
    user_msg_id = await add_message(db, session_id, "user", user_message)

    # 2. Get conversation history, excluding the message just saved by ID (not content)
    history = await get_session_history(db, session_id, user_id, limit=11)
    history_for_agent = [m for m in history if m.id != user_msg_id][-10:]
    lc_history = _convert_to_langchain_messages(history_for_agent)

    # 3. Auto-update session title if still default
    current_title = "New Research"
    cursor = await db.execute("SELECT title FROM sessions WHERE id = %s", (session_id,))
    s_row = await cursor.fetchone()
    if s_row and s_row["title"]:
        current_title = s_row["title"]

    new_session_title = None
    if current_title in ("New Research", "Research Session", "New Chat", "New chat") or not current_title:
        clean_title = _generate_session_title(user_message)
        if clean_title:
            await update_session_title(db, session_id, clean_title)
            new_session_title = clean_title
            current_title = clean_title

    # 4. Run the LangGraph RAG agent
    try:
        result = await run_rag_agent(
            question=user_message,
            chat_history=lc_history,
            scope=scope,
            mode=mode,
        )
    except Exception as e:
        logger.error(f"LangGraph agent error: {e}")
        result = {
            "generation": REFUSAL_MESSAGE,
            "citations": [],
            "refused": True,
            "mode": mode,
            "quiz": None,
            "verdict": None,
        }

    generation = result.get("generation", REFUSAL_MESSAGE)
    citations = result.get("citations", [])
    refused = result.get("refused", False)
    resolved_mode = result.get("mode", mode)
    quiz = result.get("quiz")
    verdict = result.get("verdict")

    # 5. CRITICAL: Save assistant response to SQLite immediately so that even if the user
    # switches tabs or navigates away during stream, the message is permanently saved!
    assistant_msg_id = await add_message(
        db, session_id, "assistant", generation,
        citations=citations, refused=refused,
        extra={"mode": resolved_mode, "quiz": quiz, "verdict": verdict},
    )

    # 6. Stream the response via SSE
    async def generation_stream():
        # Stream the generation in small word-chunks for smooth SSE streaming
        chunk_size = 4  # words per chunk
        words = generation.split(" ")
        for i in range(0, len(words), chunk_size):
            chunk = " ".join(words[i:i + chunk_size])
            if i > 0:
                chunk = " " + chunk
            yield json.dumps({"event": "token", "data": {"text": chunk}})

        # Final event matching contract.md done payload
        yield json.dumps({
            "event": "done",
            "data": {
                "citations": citations,
                "refused": refused,
                "session_title": new_session_title or current_title,
                "mode": resolved_mode,
                "quiz": quiz,
                "verdict": verdict,
                "message_id": assistant_msg_id,
            },
        })

    return generation_stream()
