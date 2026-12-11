"""multilingual-e5-small (int8 ONNX) embeddings, shared by ingestion and query. No torch.

e5 expects "query: " / "passage: " prefixes, mean pooling over the attention mask and L2 normalisation.
Tokenised with sentencepiece: the `tokenizers` library holds ~250 MB for this 250k-piece vocabulary,
sentencepiece ~35 MB (Render's free tier has 512 MB in total).
"""

from threading import Lock

import numpy as np
import onnxruntime as ort
import sentencepiece as spm

from ..config import settings

MAX_TOKENS = 512  # e5's position limit
BOS, PAD, EOS, UNK = 0, 1, 2, 3  # XLM-R special ids

_session = None
_sp = None
_model_lock = Lock()


def _get_sp() -> spm.SentencePieceProcessor:
    global _sp
    with _model_lock:
        if _sp is None:
            _sp = spm.SentencePieceProcessor(model_file=f"{settings.EMBED_MODEL_DIR}/sentencepiece.bpe.model")
        return _sp


def _get_session() -> ort.InferenceSession:
    global _session
    with _model_lock:
        if _session is None:
            # Match the production worker's CPU budget.
            options = ort.SessionOptions()
            options.intra_op_num_threads = 1
            _session = ort.InferenceSession(
                f"{settings.EMBED_MODEL_DIR}/model_quantized.onnx",
                sess_options=options,
                providers=["CPUExecutionProvider"],
            )
        return _session


def _piece_ids(text: str) -> list[int]:
    # XLM-R maps sentencepiece ids with a fairseq offset of 1; sentencepiece's unknown (0) becomes <unk>
    return [i + 1 if i else UNK for i in _get_sp().encode(text)]


def embed(texts: list[str], prefix: str) -> np.ndarray:
    """Embed texts with an e5 prefix ("query: " or "passage: "). Returns unit vectors, shape (n, 384)."""
    rows = [[BOS] + _piece_ids(prefix + t)[: MAX_TOKENS - 2] + [EOS] for t in texts]
    width = max(len(r) for r in rows)
    ids = np.full((len(rows), width), PAD, dtype=np.int64)
    mask = np.zeros_like(ids)
    for i, r in enumerate(rows):
        ids[i, : len(r)] = r
        mask[i, : len(r)] = 1
    hidden = _get_session().run(
        None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
    )[0]
    m = mask[..., None].astype(np.float32)
    pooled = (hidden * m).sum(axis=1) / m.sum(axis=1)
    return pooled / np.linalg.norm(pooled, axis=1, keepdims=True)


def count_tokens(text: str) -> int:
    """e5 tokens in text, without prefix or special tokens (the chunker's length function)."""
    return len(_get_sp().encode(text))
