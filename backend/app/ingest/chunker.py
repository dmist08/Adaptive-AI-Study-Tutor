from langchain_text_splitters import RecursiveCharacterTextSplitter
from ..config import settings
from ..retrieval.embeddings import count_tokens


# Sentence-aware recursive splitting, measured in e5 tokens (Gujarati needs far more tokens per character)
text_splitter = RecursiveCharacterTextSplitter(
    chunk_size=settings.CHUNK_SIZE,
    chunk_overlap=settings.CHUNK_OVERLAP,
    separators=["\n\n", "\n", ". ", "; ", ", ", " ", ""],
    length_function=count_tokens,
)


def process_chunks(pages_data):
    """Split pages ({page_number, text}) into chunks ({page, text}); the page becomes the citation."""
    return [
        {"page": page["page_number"], "text": chunk.replace("\x00", "")}  # Postgres text cannot hold NUL
        for page in pages_data if page["text"]
        for chunk in text_splitter.split_text(page["text"])
    ]
