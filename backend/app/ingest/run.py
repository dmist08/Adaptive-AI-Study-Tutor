"""Ingest the core books listed in sources.yaml into Postgres.

    python -m app.ingest.run --all
    python -m app.ingest.run --book std10-en-science --book std12-en-biology

Per book: read each page's text layer, keep the pages that pass the script check (the rest need OCR),
chunk, embed and write. Idempotent: a book whose sha256 matches the stored one is skipped; a changed
book has its chunks replaced.
"""

import argparse
import hashlib
from pathlib import Path
import psycopg
import yaml
from ..config import settings
from ..database import init_db
from ..retrieval.embeddings import embed
from .chunker import process_chunks
from .pdf_extractor import extract_text_from_pdf, page_text_ok

REPO = Path(__file__).resolve().parents[3]
SOURCES = REPO / "sources.yaml"
PDF_DIR = REPO / "backend" / "seed_data" / "pdfs"
SUBJECT_NAMES = {
    "maths": "Maths", "science": "Science", "social_science": "Social Science",
    "physics": "Physics", "chemistry": "Chemistry", "biology": "Biology",
}
MEDIUM_NAMES = {"en": "English", "gu": "Gujarati"}
EMBED_BATCH = 32


def load_sources() -> list[dict]:
    return yaml.safe_load(SOURCES.read_text(encoding="utf-8"))["books"]


def book_title(book: dict) -> str:
    name = SUBJECT_NAMES[book["subject"]] + (f" Part {book['part']}" if book.get("part") else "")
    return f"{name} (Std {book['standard']}, {MEDIUM_NAMES[book['medium']]})"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def vector_literal(vec) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def write_chunks(conn, document_id: str, chunks: list[dict]):
    """Embed chunks ({"page", "text"}) and COPY them into the chunks table. Shared with the OCR job."""
    with conn.cursor().copy("COPY chunks (document_id, page, text, embedding) FROM STDIN") as copy:
        for i in range(0, len(chunks), EMBED_BATCH):
            batch = chunks[i:i + EMBED_BATCH]
            for c, vec in zip(batch, embed([c["text"] for c in batch], "passage: ")):
                copy.write_row((document_id, c["page"], c["text"], vector_literal(vec)))


def upsert_document(conn, book: dict, **counts):
    conn.execute(
        """
        INSERT INTO documents (id, file, title, standard, subject, medium, part, sha256, official_url,
                               page_count, pages_used, pages_needs_ocr, chunk_count)
        VALUES (%(id)s, %(file)s, %(title)s, %(standard)s, %(subject)s, %(medium)s, %(part)s, %(sha256)s,
                %(official_url)s, %(page_count)s, %(pages_used)s, %(pages_needs_ocr)s, %(chunk_count)s)
        ON CONFLICT (id) DO UPDATE SET
            file = excluded.file, title = excluded.title, standard = excluded.standard,
            subject = excluded.subject, medium = excluded.medium, part = excluded.part,
            sha256 = excluded.sha256, official_url = excluded.official_url, page_count = excluded.page_count,
            pages_used = excluded.pages_used, pages_needs_ocr = excluded.pages_needs_ocr,
            chunk_count = excluded.chunk_count
        """,
        {**book, "title": book_title(book), "official_url": book.get("official_url") or None, **counts},
    )


def ingest_book(book: dict) -> dict | None:
    path = PDF_DIR / book["file"]
    digest = file_sha256(path)
    if digest != book["sha256"]:
        raise SystemExit(f"{book['id']}: the PDF's sha256 differs from sources.yaml; update the manifest first")

    with psycopg.connect(settings.DATABASE_URL, autocommit=True, prepare_threshold=None) as conn:
        row = conn.execute("SELECT sha256 FROM documents WHERE id = %s", (book["id"],)).fetchone()
    if row and row[0] == digest:
        print(f"{book['id']}: unchanged, skipped")
        return None

    pages = extract_text_from_pdf(str(path))
    usable = [p for p in pages if page_text_ok(p["text"], book["medium"])]
    chunks = [
        {"page": c["metadata"]["page_number"], "text": c["text"].replace("\x00", "")}
        for c in process_chunks(usable, {"textbook_name": book["id"]})
    ]
    counts = {
        "page_count": len(pages), "pages_used": len(usable),
        "pages_needs_ocr": len(pages) - len(usable), "chunk_count": len(chunks),
    }

    # Fresh connection for the write: Neon may drop a connection left idle during extraction and embedding.
    with psycopg.connect(settings.DATABASE_URL, autocommit=True, prepare_threshold=None) as conn:
        with conn.transaction():
            upsert_document(conn, book, **counts)
            conn.execute("DELETE FROM chunks WHERE document_id = %s", (book["id"],))
            write_chunks(conn, book["id"], chunks)

    print(f"{book['id']}: pages={counts['page_count']} used={counts['pages_used']} "
          f"needs_ocr={counts['pages_needs_ocr']} chunks={counts['chunk_count']}")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--book", action="append", default=[], help="book id from sources.yaml (repeatable)")
    parser.add_argument("--all", action="store_true", help="every book in sources.yaml")
    args = parser.parse_args()

    books = load_sources()
    if not args.all:
        unknown = set(args.book) - {b["id"] for b in books}
        if unknown or not args.book:
            parser.error(f"unknown book ids: {sorted(unknown)}" if unknown else "give --book ID or --all")
        books = [b for b in books if b["id"] in args.book]

    init_db()
    for book in books:
        ingest_book(book)

    with psycopg.connect(settings.DATABASE_URL, prepare_threshold=None) as conn:
        totals = conn.execute(
            "SELECT count(*), sum(page_count), sum(pages_used), sum(pages_needs_ocr), sum(chunk_count), "
            "pg_size_pretty(pg_database_size(current_database())) FROM documents"
        ).fetchone()
    print("books={} pages={} used={} needs_ocr={} chunks={} db_size={}".format(*totals))


if __name__ == "__main__":
    main()
