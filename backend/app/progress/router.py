"""Phase 4 endpoints for saving quiz attempts and querying weak topics."""

import json
import uuid
from typing import List
from fastapi import APIRouter, Depends, HTTPException, Request
from psycopg import AsyncConnection

from ..auth.service import get_current_user
from ..database import get_db
from ..models import QuizAttemptCreate, QuizAttemptResponse, WeakTopicResponse

quiz_router = APIRouter()
progress_router = APIRouter()


async def record_quiz_attempt(
    db: AsyncConnection,
    user_id: str,
    payload: QuizAttemptCreate,
) -> QuizAttemptResponse:
    """Persist a completed quiz attempt after verifying session ownership."""
    if payload.session_id:
        cursor = await db.execute(
            "SELECT user_id FROM sessions WHERE id = %s",
            (payload.session_id,),
        )
        row = await cursor.fetchone()
        if not row or row["user_id"] != user_id:
            raise HTTPException(status_code=404, detail="Session not found")

    attempt_id = str(uuid.uuid4())
    await db.execute(
        """
        INSERT INTO quiz_attempts (id, user_id, session_id, standard, subject, topic, score, total)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            attempt_id,
            user_id,
            payload.session_id or None,
            payload.standard,
            payload.subject,
            payload.topic,
            payload.score,
            payload.total,
        ),
    )
    if payload.message_id and payload.session_id:
        result = json.dumps({"responses": payload.responses or {}, "score": payload.score})
        await db.execute(
            """
            UPDATE messages
            SET extra_json = (COALESCE(extra_json, '{}')::jsonb || jsonb_build_object('quiz_result', %s::jsonb))::text
            WHERE id = %s AND session_id = %s
            """,
            (result, payload.message_id, payload.session_id),
        )
    await db.commit()
    return QuizAttemptResponse(id=attempt_id)


async def fetch_weak_topics(
    db: AsyncConnection,
    user_id: str,
    limit: int = 5,
) -> List[WeakTopicResponse]:
    """Return up to 5 lowest average-score topics for the user in the last 30 days."""
    cursor = await db.execute(
        """
        SELECT
            standard,
            subject,
            topic,
            COUNT(*)::int AS attempts,
            ROUND(AVG(score::numeric / NULLIF(total, 0)), 4)::float AS avg_score
        FROM quiz_attempts
        WHERE user_id = %s
          AND created_at >= CURRENT_TIMESTAMP - INTERVAL '30 days'
          AND total > 0
        GROUP BY standard, subject, topic
        ORDER BY avg_score ASC, attempts DESC, topic ASC
        LIMIT %s
        """,
        (user_id, limit),
    )
    rows = await cursor.fetchall()
    return [
        WeakTopicResponse(
            standard=int(r["standard"]),
            subject=r["subject"],
            topic=r["topic"],
            attempts=int(r["attempts"]),
            avg_score=round(float(r["avg_score"]), 4),
        )
        for r in rows
    ]


@quiz_router.post("/attempts", status_code=201, response_model=QuizAttemptResponse)
@quiz_router.post("/attempts/", status_code=201, response_model=QuizAttemptResponse, include_in_schema=False)
async def create_quiz_attempt(
    req: QuizAttemptCreate,
    request: Request,
    db: AsyncConnection = Depends(get_db),
):
    """Save a graded quiz attempt for the authenticated user."""
    user = await get_current_user(request, db)
    return await record_quiz_attempt(db, user["id"], req)


@progress_router.get("/weak-topics", response_model=List[WeakTopicResponse])
@progress_router.get("/weak-topics/", response_model=List[WeakTopicResponse], include_in_schema=False)
async def get_weak_topics(
    request: Request,
    db: AsyncConnection = Depends(get_db),
):
    """Return up to 5 weakest topics over the last 30 days, worst avg_score first."""
    user = await get_current_user(request, db)
    return await fetch_weak_topics(db, user["id"], limit=5)
