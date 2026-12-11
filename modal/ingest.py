"""Phase 1b: OCR the pages that have no usable text layer, then chunk, embed and write them to Neon.

    MODAL_PROFILE=ednilfire modal run --detach modal/ingest.py --stds 9,10,11,12   # books in standard order
    MODAL_PROFILE=ednilfire modal run modal/ingest.py --book std9-gu-maths --max-pages 20

Per book: `plan` lists the pages that fail the script check and have no chunks yet (so a rerun resumes
where it stopped), `ocr` reads them in batches on a GPU, and `store` chunks, embeds and writes each batch
with the same code as the local ingestion (app.ingest.chunker / app.ingest.run.write_chunks).
Append-only: nothing is deleted. Stops when the database passes 450 MB.
"""

import time
from pathlib import Path
import modal

REPO = Path(__file__).resolve().parents[1]
BATCH = 20  # pages per OCR call
DB_LIMIT = 450 * 1024 * 1024

app = modal.App("tutor-ingest")
pdfs = modal.Volume.from_name("tutor-pdfs")
db = modal.Secret.from_name("tutor-db")

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libgl1", "libglib2.0-0")
    .add_local_file(REPO / "backend" / "requirements.txt", "/tmp/req/requirements.txt", copy=True)
    .add_local_file(REPO / "backend" / "requirements-ingest.txt", "/tmp/req/requirements-ingest.txt", copy=True)
    .run_commands("pip install -r /tmp/req/requirements-ingest.txt")
    .env({"EMBED_MODEL_DIR": "/root/backend/models/multilingual-e5-small", "PYTHONPATH": "/root/backend"})
    .add_local_file(REPO / "sources.yaml", "/root/sources.yaml")
    .add_local_dir(REPO / "backend" / "models" / "multilingual-e5-small", "/root/backend/models/multilingual-e5-small")
    .add_local_dir(REPO / "backend" / "app", "/root/backend/app", ignore=["**/__pycache__"])
)


def connect():
    import os
    import psycopg
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=True, prepare_threshold=None)


@app.function(image=image, volumes={"/pdfs": pdfs}, secrets=[db], timeout=1800)
def plan(book: dict) -> list[int]:
    """1-based page numbers that need OCR and have no chunks yet."""
    from app.ingest.pdf_extractor import extract_text_from_pdf, page_text_ok
    pages = extract_text_from_pdf("/pdfs/" + book["file"])
    with connect() as conn:
        done = {r[0] for r in conn.execute("SELECT DISTINCT page FROM chunks WHERE document_id = %s", (book["id"],))}
    return [p["page_number"] for p in pages if not page_text_ok(p["text"], book["medium"]) and p["page_number"] not in done]


@app.function(image=image, volumes={"/pdfs": pdfs}, gpu="L4", timeout=3600, max_containers=8)
def ocr(file: str, pages: list[int]) -> list[dict]:
    """Surya OCR of the given pages at 200 dpi. Returns [{"page_number", "text"}]."""
    import pymupdf
    from PIL import Image
    global _surya
    if "_surya" not in globals():
        from surya.foundation import FoundationPredictor
        from surya.recognition import RecognitionPredictor
        from surya.detection import DetectionPredictor
        _surya = (RecognitionPredictor(FoundationPredictor()), DetectionPredictor())
    rec, det = _surya
    with pymupdf.open("/pdfs/" + file) as doc:
        images = []
        for p in pages:
            pix = doc[p - 1].get_pixmap(dpi=200)
            images.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    preds = rec(images, det_predictor=det)
    return [{"page_number": p, "text": "\n".join(line.text for line in pred.text_lines).strip()}
            for p, pred in zip(pages, preds)]


@app.function(image=image, secrets=[db], cpu=2, timeout=1800)
def store(book_id: str, pages: list[dict]) -> int:
    """Chunk, embed and write one batch; refresh the book's counts. Returns the database size in bytes."""
    import re
    from app.ingest.chunker import process_chunks
    from app.ingest.run import write_chunks
    pages = [{**p, "text": re.sub(r"<[^>]+>", "", p["text"]).replace("\x00", "")} for p in pages]
    chunks = [{"page": c["metadata"]["page_number"], "text": c["text"]}
              for c in process_chunks(pages, {"textbook_name": book_id})]
    with connect() as conn:
        with conn.transaction():
            write_chunks(conn, book_id, chunks)
            conn.execute(
                """
                UPDATE documents d SET chunk_count = s.n, pages_used = s.p, pages_needs_ocr = d.page_count - s.p
                FROM (SELECT count(*) n, count(DISTINCT page) p FROM chunks WHERE document_id = %(id)s) s
                WHERE d.id = %(id)s
                """,
                {"id": book_id},
            )
        return conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]


@app.function(image=image, timeout=24 * 3600)
def run(books: list[dict], max_pages: int = 0):
    """Orchestrates on Modal, so a `modal run --detach` keeps going after the local client exits."""
    jobs = []
    for b, pending in zip(books, list(plan.map(books))):
        print(f"{b['id']}: {len(pending)} pages to OCR")
        jobs += [(b, pending[i:i + BATCH]) for i in range(0, len(pending), BATCH)]
    if max_pages:
        kept, n = [], 0
        for j in jobs:
            if n >= max_pages:
                break
            kept.append(j)
            n += len(j[1])
        jobs = kept
    print(f"{sum(len(p) for _, p in jobs)} pages in {len(jobs)} batches")

    t0, stores, size = time.time(), [], 0
    for i, result in enumerate(ocr.starmap([(b["file"], p) for b, p in jobs], return_exceptions=True)):
        if isinstance(result, Exception):  # skipped; a rerun picks these pages up again
            print(f"ocr failed: {jobs[i][0]['id']} pages {jobs[i][1][0]}-{jobs[i][1][-1]}: {result}")
            continue
        stores.append((i, store.spawn(jobs[i][0]["id"], result)))
    for i, s in stores:
        try:
            size = s.get()
        except Exception as e:
            print(f"store failed: {jobs[i][0]['id']} pages {jobs[i][1][0]}-{jobs[i][1][-1]}: {e}")
            continue
        if size > DB_LIMIT:
            print(f"database at {size / 2**20:.0f} MB > 450 MB, stopping")
            break
    print(f"done in {time.time() - t0:.0f} s; database {size / 2**20:.0f} MB")


@app.local_entrypoint()
def main(stds: str = "9,10", book: str = "", max_pages: int = 0):
    import yaml
    books = yaml.safe_load((REPO / "sources.yaml").read_text(encoding="utf-8"))["books"]
    wanted = {int(s) for s in stds.split(",")}
    books = sorted((b for b in books if (b["id"] == book if book else b["standard"] in wanted)),
                   key=lambda b: b["standard"])
    run.remote(books, max_pages)
