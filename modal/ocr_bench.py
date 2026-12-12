"""OCR engine benchmark for Phase 1b: character error rate (CER) and seconds per page, per script.

    MODAL_PROFILE=ednilfire modal run modal/ocr_bench.py

Ground truth:
- English: pages of digital English books rendered at 200 dpi, compared with their text layer.
- Gujarati: no Gujarati page in the corpus has a Unicode text layer, so known Gujarati Unicode text
  (Wikipedia) is rendered with Noto Sans Gujarati. This measures clean renders, not scans.
- Hand check: 3 truly scanned Gujarati pages; each engine's output is saved for a human to judge.
Writes modal/ocr_bench_results.json locally.
"""

import json
import random
import re
import time
import unicodedata
from pathlib import Path
import modal

REPO = Path(__file__).resolve().parents[1]
app = modal.App("tutor-ocr-bench")
pdfs = modal.Volume.from_name("tutor-pdfs")

cpu_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("tesseract-ocr", "tesseract-ocr-eng", "tesseract-ocr-guj", "fonts-noto-core")
    .pip_install("PyMuPDF==2.2", "rapidfuzz==3.14.7")
)
gpu_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libgl1", "libglib2.0-0")
    .pip_install("PyMuPDF==2.2", "rapidfuzz==3.14.7", "surya-ocr==0.17.1", "easyocr==1.7.2", "requests==2.32.5", "transformers==4.56.2")
)

ENGLISH_BOOKS = ["std10-en-science", "std11-en-biology", "std12-en-chemistry-p1", "std12-en-physics-p1"]
SCANNED_GUJARATI = [("std10-gu-science", 50), ("std9-gu-maths", 40), ("std11-gu-physics-p1", 30)]
GUJARATI_FONT = "/usr/share/fonts/truetype/noto/NotoSansGujarati-Regular.ttf"


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"\s+", " ", text).strip()


def with_cer(results: list[dict], samples: list[dict]) -> list[dict]:
    """Add CER against the sample's ground truth (None for pages without one). Runs in the containers."""
    from rapidfuzz.distance import Levenshtein
    gt = {s["id"]: s["gt"] for s in samples}
    for r in results:
        ref = normalise(gt.get(r["id"], ""))
        r["cer"] = round(Levenshtein.distance(ref, normalise(r["text"])) / len(ref), 4) if ref else None
    return results


@app.function(image=cpu_image, volumes={"/pdfs": pdfs}, timeout=1200)
def make_samples(books: list[dict], gujarati_text: str) -> list[dict]:
    """Page images (PNG, 200 dpi) with ground truth. kind: en | gu_render | gu_scan."""
    import html
    import pymupdf
    from_id = {b["id"]: b for b in books}
    rng = random.Random(7)
    samples = []
    for bid in ENGLISH_BOOKS:
        with pymupdf.open("/pdfs/" + from_id[bid]["file"]) as doc:
            good = [i for i in range(len(doc)) if len(doc[i].get_text()) > 1200]
            for i in rng.sample(good, 3):
                samples.append({"kind": "en", "id": f"{bid}#{i + 1}", "gt": doc[i].get_text(),
                                "png": doc[i].get_pixmap(dpi=200).tobytes("png")})
    paras = [p.strip() for p in gujarati_text.split("\n") if len(p.strip()) > 200]
    css = ("@font-face {font-family: G; src: url(NotoSansGujarati-Regular.ttf);} "
           "* {font-family: G; font-size: 12px; line-height: 1.6;}")
    archive = pymupdf.Archive("/usr/share/fonts/truetype/noto")
    for n, para in enumerate(rng.sample(paras, 8)):
        text = para[:900]
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_htmlbox(pymupdf.Rect(60, 60, 535, 782), f"<p>{html.escape(text)}</p>", css=css, archive=archive)
        samples.append({"kind": "gu_render", "id": f"wiki#{n}", "gt": text,
                        "png": page.get_pixmap(dpi=200).tobytes("png")})
    for bid, pno in SCANNED_GUJARATI:
        with pymupdf.open("/pdfs/" + from_id[bid]["file"]) as doc:
            samples.append({"kind": "gu_scan", "id": f"{bid}#{pno}", "gt": "",
                            "png": doc[pno - 1].get_pixmap(dpi=200).tobytes("png")})
    return samples


@app.function(image=cpu_image, cpu=2, timeout=1800)
def run_tesseract(samples: list[dict]) -> list[dict]:
    import subprocess
    import tempfile
    import os
    out = []
    for s in samples:
        lang = "eng" if s["kind"] == "en" else "guj+eng"
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            f.write(s["png"])
        t = time.time()
        text = subprocess.run(["tesseract", f.name, "stdout", "-l", lang], capture_output=True, text=True).stdout
        out.append({"engine": f"tesseract-{lang}", "id": s["id"], "kind": s["kind"], "secs": time.time() - t, "text": text})
        os.unlink(f.name)
    return with_cer(out, samples)


@app.function(image=gpu_image, gpu="L4", timeout=1800)
def run_gpu_engines(samples: list[dict]) -> list[dict]:
    import io
    import numpy as np
    from PIL import Image
    out = []
    images = [Image.open(io.BytesIO(s["png"])).convert("RGB") for s in samples]

    # Surya (multilingual, no language argument)
    from surya.foundation import FoundationPredictor
    from surya.recognition import RecognitionPredictor
    from surya.detection import DetectionPredictor
    rec, det = RecognitionPredictor(FoundationPredictor()), DetectionPredictor()
    rec([images[0]], det_predictor=det)  # warm-up: exclude model load from timing
    for s, img in zip(samples, images):
        t = time.time()
        pred = rec([img], det_predictor=det)[0]
        out.append({"engine": "surya", "id": s["id"], "kind": s["kind"], "secs": time.time() - t,
                    "text": "\n".join(line.text for line in pred.text_lines)})

    # EasyOCR: Gujarati only if the library supports it
    import easyocr
    readers = {"en": easyocr.Reader(["en"], gpu=True, verbose=False)}
    try:
        readers["gu"] = easyocr.Reader(["gu", "en"], gpu=True, verbose=False)
    except Exception as e:
        out.append({"engine": "easyocr", "id": "-", "kind": "gu_render", "secs": 0, "text": f"UNSUPPORTED: {e}"})
    for s, img in zip(samples, images):
        reader = readers.get("en" if s["kind"] == "en" else "gu")
        if reader is None:
            continue
        t = time.time()
        text = "\n".join(reader.readtext(np.array(img), detail=0, paragraph=True))
        out.append({"engine": "easyocr", "id": s["id"], "kind": s["kind"], "secs": time.time() - t, "text": text})
    return with_cer(out, samples)


@app.local_entrypoint()
def main(gujarati_text_file: str = ""):
    import yaml
    books = yaml.safe_load((REPO / "sources.yaml").read_text(encoding="utf-8"))["books"]
    gu_text = Path(gujarati_text_file).read_text(encoding="utf-8")
    samples = make_samples.remote(books, gu_text)
    print(f"{len(samples)} samples")
    tess = run_tesseract.spawn(samples)
    gpu = run_gpu_engines.spawn(samples)
    results = tess.get() + gpu.get()
    summary = {}
    for r in results:
        if r["cer"] is None and r["kind"] != "gu_scan":
            continue
        key = f"{r['engine']} | {r['kind']}"
        e = summary.setdefault(key, {"cer": [], "secs": []})
        if r["cer"] is not None:
            e["cer"].append(r["cer"])
        e["secs"].append(r["secs"])
    table = {k: {"mean_cer": round(sum(v["cer"]) / len(v["cer"]), 4) if v["cer"] else None,
                 "secs_per_page": round(sum(v["secs"]) / len(v["secs"]), 2), "pages": len(v["secs"])}
             for k, v in sorted(summary.items())}
    for k, v in table.items():
        print(f"{k:32} CER={v['mean_cer']}  s/page={v['secs_per_page']}  n={v['pages']}")
    scans = [{"engine": r["engine"], "id": r["id"], "text": r["text"][:1500]} for r in results if r["kind"] == "gu_scan"]
    (REPO / "modal" / "ocr_bench_results.json").write_text(
        json.dumps({"table": table, "scanned_gujarati": scans,
                    "per_page": [{k: r[k] for k in ("engine", "id", "kind", "secs", "cer")} for r in results]},
                   ensure_ascii=False, indent=1), encoding="utf-8")
