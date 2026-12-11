import re
import pymupdf  # Modern PyMuPDF API

# Common English words: a real text layer has plenty of them; legacy-font mojibake has almost none.
_EN_STOPWORDS = set(
    "the of and is to in that for it as with are on by this be we an or from at "
    "which can its if these has have was not their when also".split()
)
_EN_WORD = re.compile(r"(?<!\w)[A-Za-z]{2,}(?!\w)")  # standalone words only (\w is Unicode-aware)


def page_text_ok(text: str, medium: str) -> bool:
    """True if the page's text layer is real Unicode in the book's script; otherwise it needs OCR."""
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 50:
        return False
    if medium == "gu":
        return sum("\u0a80" <= c <= "\u0aff" for c in letters) / len(letters) >= 0.5
    words = [w.lower() for w in _EN_WORD.findall(text)]
    hits = sum(w in _EN_STOPWORDS for w in words)
    return hits >= 5 and hits / len(words) >= 0.08


def extract_text_from_pdf(file_path: str):
    """Extract each page's text layer with PyMuPDF (OCR runs separately, on Modal).

    Tables are not re-extracted as Markdown: their text is already in the page text, and
    find_tables costs ~8 s per page.
    """
    with pymupdf.open(file_path) as doc:
        return [{"page_number": i + 1, "text": page.get_text("text").strip()} for i, page in enumerate(doc)]
