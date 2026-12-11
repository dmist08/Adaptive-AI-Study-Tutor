import os
from fastapi import APIRouter, Depends, Request
from psycopg import AsyncConnection
from ..database import get_db
from ..auth.service import get_current_user
from ..models import DocumentResponse

router = APIRouter()


@router.get("", response_model=list[DocumentResponse])
@router.get("/", response_model=list[DocumentResponse])
async def list_documents(request: Request, db: AsyncConnection = Depends(get_db)):
    # Any authenticated user can view the library (metadata only; the PDFs are not hosted)
    await get_current_user(request, db)
    cursor = await db.execute("SELECT * FROM documents ORDER BY standard, medium, subject, part")
    rows = await cursor.fetchall()
    return [
        DocumentResponse(
            id=r["id"], filename=os.path.basename(r["file"]), textbook_name=r["title"],
            standard=str(r["standard"]), subject=r["subject"],
            status="Completed" if r["chunk_count"] else "Needs OCR",
            page_count=r["page_count"], chunk_count=r["chunk_count"], created_at=str(r["created_at"]),
        ) for r in rows
    ]
