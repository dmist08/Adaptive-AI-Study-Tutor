"""Upload the core textbook PDFs (sources.yaml) to the Modal Volume `tutor-pdfs`, Std 9-10 first.

    MODAL_PROFILE=ednilfire python modal/upload_pdfs.py

Skips files already in the volume, so it can be re-run after an interruption.
"""

from pathlib import Path
import modal
import yaml

REPO = Path(__file__).resolve().parents[1]
PDF_DIR = REPO / "backend" / "seed_data" / "pdfs"

books = yaml.safe_load((REPO / "sources.yaml").read_text(encoding="utf-8"))["books"]
vol = modal.Volume.from_name("tutor-pdfs", create_if_missing=True)
existing = {e.path.lstrip("/") for e in vol.listdir("/", recursive=True)}

for group in ([b for b in books if b["standard"] <= 10], [b for b in books if b["standard"] > 10]):
    todo = [b for b in group if b["file"] not in existing]
    if not todo:
        continue
    with vol.batch_upload() as batch:
        for b in todo:
            batch.put_file(str(PDF_DIR / b["file"]), "/" + b["file"])
    print(f"uploaded {len(todo)} books: {', '.join(b['id'] for b in todo)}", flush=True)
print("done")
