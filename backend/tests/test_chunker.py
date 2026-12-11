from pathlib import Path
import numpy as np
import pytest
from app.config import settings

pytestmark = pytest.mark.skipif(
    not Path(settings.EMBED_MODEL_DIR, "model_quantized.onnx").exists(), reason="embedding model not downloaded"
)


def test_chunks_fit_e5_in_both_scripts():
    from app.ingest.chunker import process_chunks
    from app.retrieval.embeddings import count_tokens

    pages = [
        {"page_number": 1, "text": "The angle of incidence equals the angle of reflection. " * 300},
        {"page_number": 2, "text": "પ્રકાશ લીસી સપાટી પરથી પરાવર્તિત થાય છે અને આપાતકોણ પરાવર્તનકોણ જેટલો હોય છે. " * 300},
    ]
    chunks = process_chunks(pages, {"textbook_name": "test"})
    assert {c["metadata"]["page_number"] for c in chunks} == {1, 2}
    # what the model actually reads: "passage: " prefix plus <s> and </s>
    assert max(count_tokens("passage: " + c["text"]) + 2 for c in chunks) <= 512


def test_embeddings_are_unit_vectors_and_rank_sensibly():
    from app.retrieval.embeddings import embed

    docs = embed(["Photosynthesis makes food in green leaves.", "The French Revolution began in 1789."], "passage: ")
    query = embed(["How do plants make food?"], "query: ")
    assert docs.shape == (2, 384) and query.shape == (1, 384)
    assert np.allclose(np.linalg.norm(docs, axis=1), 1.0, atol=1e-5)
    scores = docs @ query[0]
    assert scores[0] > scores[1]
