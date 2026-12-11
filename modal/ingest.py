"""Phase 1b: OCR the pages that have no usable text layer, then chunk, embed and write them to Neon.

    MODAL_PROFILE=ednilfire modal run modal/ingest.py --setup-cache
    MODAL_PROFILE=ednilfire modal run modal/ingest.py --book std9-gu-maths --max-pages 100 --compare-pages 13,14,16
    MODAL_PROFILE=ednilfire modal run --detach modal/ingest.py --stds 9,10 --background --stop-key phase-1b-9-10

Per book: `plan` lists the pages that fail the script check and have no chunks yet (so a rerun resumes
where it stopped), `ocr` reads them in batches on a GPU, and `store` chunks, embeds and writes each batch
with the same code as the local ingestion (app.ingest.chunker / app.ingest.run.write_chunks).
Comparison runs leave Neon unchanged. Ingestion is append-only and stops at the 450 MiB limit.
"""

import os
import re
import time
from pathlib import Path
import modal

REPO = Path(__file__).resolve().parents[1]
BATCH = 50
DPI = 200
WORKERS = 6
DB_LIMIT = 450 * 1024 * 1024
MODEL_VOLUME_PATH = "/models"

app = modal.App("tutor-ingest")
pdfs = modal.Volume.from_name("tutor-pdfs")
models = modal.Volume.from_name("tutor-surya-models", create_if_missing=True)
db = modal.Secret.from_name("tutor-db")
run_control = modal.Dict.from_name("tutor-ocr-control", create_if_missing=True)

base_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libgl1", "libglib2.0-0")
    .add_local_file(REPO / "backend" / "requirements.txt", "/tmp/req/requirements.txt", copy=True)
    .add_local_file(REPO / "backend" / "requirements-ingest.txt", "/tmp/req/requirements-ingest.txt", copy=True)
    .run_commands("pip install -r /tmp/req/requirements-ingest.txt")
    .env({"EMBED_MODEL_DIR": "/root/backend/models/multilingual-e5-small", "PYTHONPATH": "/root/backend"})
)
image = (
    base_image
    .add_local_file(REPO / "sources.yaml", "/root/sources.yaml")
    .add_local_dir(REPO / "backend" / "models" / "multilingual-e5-small", "/root/backend/models/multilingual-e5-small")
    .add_local_dir(REPO / "backend" / "app", "/root/backend/app", ignore=["**/__pycache__"])
)
ocr_image = base_image.env({
    "HF_HOME": f"{MODEL_VOLUME_PATH}/huggingface",
    "MODEL_CACHE_DIR": f"{MODEL_VOLUME_PATH}/surya",
    "RECOGNITION_BATCH_SIZE": "192",
    "DETECTOR_BATCH_SIZE": "16",
    "DETECTOR_POSTPROCESSING_CPU_WORKERS": "2",
    "DISABLE_TQDM": "true",
})


def connect():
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


def model_locations():
    from surya.settings import settings

    for checkpoint in (settings.FOUNDATION_MODEL_CHECKPOINT, settings.DETECTOR_MODEL_CHECKPOINT):
        name = checkpoint.removeprefix("s3://")
        yield name, str(Path(settings.MODEL_CACHE_DIR) / name)


@app.function(image=ocr_image, volumes={MODEL_VOLUME_PATH: models}, timeout=1800)
def cache_models():
    """Download Surya's pinned checkpoints once on CPU."""
    from surya.common.s3 import download_directory

    for name, path in model_locations():
        Path(path).mkdir(parents=True, exist_ok=True)
        download_directory(name, path)
    models.commit()
    print("Surya recognition and detection checkpoints cached.")


@app.cls(
    image=ocr_image,
    volumes={"/pdfs": pdfs, MODEL_VOLUME_PATH: models},
    gpu="L4",
    cpu=2,
    memory=8192,
    timeout=3600,
    max_containers=WORKERS,
    scaledown_window=60,
)
class SuryaOCR:
    @modal.enter()
    def load_models(self):
        from surya.common.s3 import check_manifest
        from surya.detection import DetectionPredictor
        from surya.foundation import FoundationPredictor
        from surya.recognition import RecognitionPredictor

        for name, path in model_locations():
            if not check_manifest(path):
                raise RuntimeError(f"Missing cached Surya model {name}. Run --setup-cache first.")
        start = time.perf_counter()
        self.recognizer = RecognitionPredictor(FoundationPredictor())
        self.detector = DetectionPredictor()
        self.worker = os.environ.get("MODAL_TASK_ID", "unknown")
        print(f"OCR worker {self.worker} loaded cached models in {time.perf_counter() - start:.2f} s")

    @modal.method()
    def recognize(self, file: str, pages: list[int], dpi: int) -> list[dict]:
        import pymupdf
        import torch
        from PIL import Image

        start = time.perf_counter()
        torch.cuda.reset_peak_memory_stats()
        with pymupdf.open("/pdfs/" + file) as doc:
            images = []
            for page in pages:
                pixmap = doc[page - 1].get_pixmap(dpi=dpi)
                images.append(Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples))
        predictions = self.recognizer(images, det_predictor=self.detector)
        result = [
            {"page_number": page, "text": "\n".join(line.text for line in prediction.text_lines).strip()}
            for page, prediction in zip(pages, predictions, strict=True)
        ]
        elapsed = time.perf_counter() - start
        peak = torch.cuda.max_memory_reserved() / 2**30
        print(f"OCR worker {self.worker} processed {len(pages)} pages in {elapsed:.2f} s at {dpi} dpi; "
              f"peak reserved GPU memory {peak:.2f} GiB")
        return result


def chunk_pages(book_id: str, pages: list[dict]) -> list[dict]:
    from app.ingest.chunker import process_chunks

    cleaned = [{**p, "text": re.sub(r"<[^>]+>", "", p["text"]).replace("\x00", "")} for p in pages]
    return [{"page": c["metadata"]["page_number"], "text": c["text"]}
            for c in process_chunks(cleaned, {"textbook_name": book_id})]


@app.function(image=image, secrets=[db], timeout=60)
def database_size() -> int:
    with connect() as conn:
        return conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]


@app.function(image=image, secrets=[db], cpu=2, timeout=1800)
def store(book_id: str, pages: list[dict], measure_only: bool) -> int:
    """Chunk and embed a batch, optionally persist it, and report the database size."""
    from app.ingest.run import EMBED_BATCH, write_chunks
    from app.retrieval.embeddings import embed

    chunks = chunk_pages(book_id, pages)
    if measure_only:
        start = time.perf_counter()
        for i in range(0, len(chunks), EMBED_BATCH):
            embed([chunk["text"] for chunk in chunks[i:i + EMBED_BATCH]], "passage: ")
        elapsed = time.perf_counter() - start
        print(f"Measured embeddings for {len(chunks)} chunks in {elapsed:.2f} s without writing to Neon.")
    with connect() as conn:
        if measure_only:
            return conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]
        with conn.transaction():
            conn.execute("SELECT id FROM documents WHERE id = %s FOR UPDATE", (book_id,))
            done = {row[0] for row in conn.execute(
                "SELECT DISTINCT page FROM chunks WHERE document_id = %s AND page = ANY(%s)",
                (book_id, [page["page_number"] for page in pages]),
            )}
            chunks = [chunk for chunk in chunks if chunk["page"] not in done]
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


@app.function(image=image, secrets=[db], timeout=180)
def compare_prior_chunks(book_id: str, pages: list[dict]):
    """Compare a formula-rich earlier chunk on each page without writing sampled text."""
    from difflib import SequenceMatcher
    from unicodedata import normalize

    current = chunk_pages(book_id, pages)
    with connect() as conn:
        for page in pages:
            number = page["page_number"]
            prior = conn.execute(
                """SELECT id, text FROM chunks WHERE document_id = %s AND page = %s
                   ORDER BY length(text) - length(replace(text, chr(92), '')) DESC, id LIMIT 1""",
                (book_id, number),
            ).fetchone()
            if prior is None:
                raise ValueError(f"No earlier chunk for {book_id} page {number}")
            chunk_id, old = prior
            old = " ".join(normalize("NFC", old).split())
            candidates = [" ".join(normalize("NFC", chunk["text"]).split())
                          for chunk in current if chunk["page"] == number]
            score, new = max(((SequenceMatcher(None, old, text, autojunk=False).ratio(), text)
                              for text in candidates), default=(0.0, ""))
            conjunct = chr(2765)
            escape = chr(92)
            print(f"Prior chunk {chunk_id}, page {number}: similarity {score:.3f}; "
                  f"Gujarati viramas {old.count(conjunct)} → {new.count(conjunct)}; "
                  f"LaTeX escapes {old.count(escape)} → {new.count(escape)}")


@app.function(image=image, timeout=24 * 3600)
def run(books: list[dict], max_pages: int, dpi: int, compare_pages: list[int], max_runtime_seconds: int,
        workers: int, stop_key: str):
    """Run OCR on Modal and check for stop requests between waves."""
    jobs = []
    remaining = max_pages
    for b, pending in zip(books, plan.map(books), strict=True):
        print(f"{b['id']}: {len(pending)} pages to OCR")
        if max_pages:
            pending = pending[:remaining]
            remaining -= len(pending)
        jobs += [(b, pending[i:i + BATCH]) for i in range(0, len(pending), BATCH)]
    print(f"{sum(len(p) for _, p in jobs)} pages in {len(jobs)} batches")

    t0 = time.monotonic()
    size = database_size.remote()
    parallel = 1 if max_pages else workers
    worker = SuryaOCR.with_options(max_containers=parallel)()
    failed = 0
    if size < DB_LIMIT and compare_pages:
        book = books[0]
        compare_prior_chunks.remote(book["id"], worker.recognize.remote(book["file"], compare_pages, dpi))
    for i in range(0, len(jobs), parallel):
        if size >= DB_LIMIT:
            print(f"Database size reached the 450 MiB limit ({size} bytes).")
            break
        if stop_key and run_control.get(stop_key, False):
            print("Received a stop request; all submitted batches have returned.")
            break
        if max_runtime_seconds and time.monotonic() - t0 >= max_runtime_seconds:
            print("Reached the runtime budget; all submitted batches have returned.")
            break
        wave = jobs[i:i + parallel]
        calls = [(book, pages, worker.recognize.spawn(book["file"], pages, dpi)) for book, pages in wave]
        for book, pages, call in calls:
            print(f"Submitted {book['id']} pages {pages[0]}–{pages[-1]}: {call.object_id}")
        for book, pages, call in calls:
            try:
                result = call.get()
                if size >= DB_LIMIT:
                    print(f"Database limit reached before storing {book['id']} pages {pages[0]}–{pages[-1]}.")
                    continue
                size = store.remote(book["id"], result, bool(compare_pages))
            except Exception as error:
                print(f"Failed {book['id']} pages {pages[0]}–{pages[-1]}: {type(error).__name__}: {error}")
                failed += 1
        if failed:
            raise RuntimeError(f"{failed} batch(es) failed; rerun to resume from pages without chunks.")
    print(f"Done in {time.monotonic() - t0:.1f} s; database {size} bytes.")


@app.local_entrypoint()
def main(stds: str = "9,10", book: str = "", max_pages: int = 0, dpi: int = DPI,
         setup_cache: bool = False, compare_pages: str = "", max_runtime_seconds: int = 0,
         workers: int = WORKERS, stop_key: str = "", background: bool = False):
    import yaml

    if setup_cache:
        cache_models.remote()
        return
    if dpi <= 0 or max_pages < 0 or max_runtime_seconds < 0:
        raise ValueError("DPI must be positive and the limits must be non-negative.")
    if not 1 <= workers <= WORKERS:
        raise ValueError(f"Choose between 1 and {WORKERS} workers.")
    if compare_pages and not book:
        raise ValueError("Choose one book when comparing pages.")
    if compare_pages and not max_pages:
        raise ValueError("Set a page cap when comparing pages. Comparison runs do not write to Neon.")
    comparisons = [int(page) for page in compare_pages.split(",")] if compare_pages else []
    if any(page < 1 for page in comparisons):
        raise ValueError("Use 1-based page numbers when comparing.")

    books = yaml.safe_load((REPO / "sources.yaml").read_text(encoding="utf-8"))["books"]
    wanted = {int(s) for s in stds.split(",")}
    books = sorted((b for b in books if (b["id"] == book if book else b["standard"] in wanted)),
                   key=lambda b: b["standard"])
    if not books:
        raise ValueError("No books match the requested book ID or standards.")
    args = (books, max_pages, dpi, comparisons, max_runtime_seconds, workers, stop_key)
    if background:
        call = run.spawn(*args)
        print(f"Submitted OCR coordinator {call.object_id}.")
        return
    run.remote(*args)
