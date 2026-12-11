"""Custom async LangChain retriever wrapping the hybrid (vector + full-text + RRF) search pipeline."""

import logging
from typing import List, Optional
from pydantic import ConfigDict
from langchain_core.retrievers import BaseRetriever
from langchain_core.documents import Document
from langchain_core.callbacks import (
    AsyncCallbackManagerForRetrieverRun,
    CallbackManagerForRetrieverRun,
)
from ..retrieval.hybrid import hybrid_search_with_meta

logger = logging.getLogger(__name__)


class HybridRetriever(BaseRetriever):
    """LangChain-compatible async retriever using hybrid vector + full-text search with RRF fusion."""

    filters: dict = {}
    top_k: int = 5
    hard_standard: Optional[int] = None
    used_standard_fallback: bool = False

    model_config = ConfigDict(arbitrary_types_allowed=True)

    @staticmethod
    def _to_documents(candidates: list[dict], top_k: int) -> List[Document]:
        documents: List[Document] = []
        for chunk in candidates[:top_k]:
            documents.append(
                Document(
                    page_content=chunk["text"],
                    metadata={
                        **chunk["metadata"],
                        "chunk_id": chunk["chunk_id"],
                        "rrf_score": chunk.get("rrf_score", 0.0),
                    },
                )
            )
        return documents

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> List[Document]:
        raise NotImplementedError("Use async retrieval (ainvoke).")

    async def _aget_relevant_documents(
        self, query: str, *, run_manager: AsyncCallbackManagerForRetrieverRun
    ) -> List[Document]:
        candidates, fallback = await hybrid_search_with_meta(
            query, self.filters, hard_standard=self.hard_standard
        )
        self.used_standard_fallback = fallback
        logger.info(f"Hybrid search returned {len(candidates)} candidates for query: '{query[:80]}...'")
        return self._to_documents(candidates, self.top_k)
