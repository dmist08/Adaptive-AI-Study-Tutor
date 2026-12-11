from fastapi import APIRouter, Depends, Request
from psycopg import AsyncConnection
from sse_starlette.sse import EventSourceResponse
from ..database import get_db
from ..auth.service import get_current_user
from ..models import MessageCreate
from .service import check_daily_message_limit, process_chat

router = APIRouter()


@router.post("/stream")
@router.post("/stream/")
async def chat_endpoint(
    req: MessageCreate,
    request: Request,
    db: AsyncConnection = Depends(get_db),
):
    """
    Chat endpoint that streams the RAG response via SSE.
    Accepts: {session_id: str, content: str, mode?: str, scope?: {standard?, subject?, medium?}}
    Returns: SSE stream of token events followed by a done event with citations.
    """
    user = await get_current_user(request, db)
    await check_daily_message_limit(db, user["id"])
    scope = req.scope.model_dump(exclude_none=True) if req.scope else {}
    generator = await process_chat(
        db,
        req.session_id,
        req.content,
        user["id"],
        mode=req.mode,
        scope=scope,
    )
    return EventSourceResponse(generator)
