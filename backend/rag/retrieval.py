from __future__ import annotations

import math
from collections.abc import Sequence

from backend.model.embedding import EmbeddingProvider
from backend.rag.citations import RetrievalHit
from backend.rag.errors import (
    CollectionModelMismatchError,
    CollectionNotFoundError,
    InvalidRetrievalQueryError,
)
from backend.rag.vector_store import VectorStore, validate_embedding_compatibility

MAX_TOP_K = 20


class RagRetriever:
    """Retrieves active policy/product chunks with complete citations."""

    def __init__(
        self,
        vector_store: VectorStore,
        embedding_provider: EmbeddingProvider,
        corpus_version: str | None = None,
    ) -> None:
        self._vector_store = vector_store
        self._embedding_provider = embedding_provider
        self._corpus_version = corpus_version

    def retrieve(
        self,
        collection: str,
        query: str,
        top_k: int = 5,
        include_superseded: bool = False,
    ) -> list[RetrievalHit]:
        if not isinstance(collection, str) or not collection.strip():
            raise InvalidRetrievalQueryError("collection must be a non-empty string")
        if not isinstance(query, str) or not query.strip():
            raise InvalidRetrievalQueryError("query must be a non-empty string")
        if (
            isinstance(top_k, bool)
            or not isinstance(top_k, int)
            or top_k < 1
            or top_k > MAX_TOP_K
        ):
            raise InvalidRetrievalQueryError(
                f"top_k must be an integer between 1 and {MAX_TOP_K}"
            )
        if not isinstance(include_superseded, bool):
            raise InvalidRetrievalQueryError("include_superseded must be a boolean")

        metadata = self._vector_store.get_collection_metadata(collection)
        if metadata is None:
            raise CollectionNotFoundError(collection)
        validated = validate_embedding_compatibility(
            collection,
            metadata,
            embedding_provider=self._embedding_provider.provider_name,
            embedding_model=self._embedding_provider.model,
            embedding_dimension=self._embedding_provider.dimension,
            corpus_version=self._corpus_version,
        )

        query_vector = self._embedding_provider.embed_one(query)
        if not isinstance(query_vector, Sequence) or isinstance(query_vector, (str, bytes)):
            raise InvalidRetrievalQueryError("embedding provider returned malformed query vector")
        if not query_vector:
            raise InvalidRetrievalQueryError("embedding provider returned an empty query vector")
        for value in query_vector:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise InvalidRetrievalQueryError(
                    "embedding provider returned a non-numeric query vector"
                )
            if not math.isfinite(float(value)):
                raise InvalidRetrievalQueryError(
                    "embedding provider returned a non-finite query vector"
                )
        actual_dimension = len(query_vector)
        stored_dimension = validated.get("embedding_dimension")
        if stored_dimension != actual_dimension:
            raise CollectionModelMismatchError(
                collection,
                {
                    "embedding_dimension": {
                        "actual": stored_dimension,
                        "expected": actual_dimension,
                    }
                },
            )

        where = None if include_superseded else {"is_active": True}
        hits = self._vector_store.query(
            collection,
            [float(value) for value in query_vector],
            top_k=top_k,
            where=where,
        )
        if not include_superseded:
            hits = [hit for hit in hits if hit.citation.status == "active"]
        hits.sort(key=lambda hit: (-hit.citation.score, hit.citation.chunk_id))
        return hits[:top_k]
