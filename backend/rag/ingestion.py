from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict

from backend.model.embedding import EmbeddingError, EmbeddingProvider
from backend.rag.chunking import Chunk, chunk_documents
from backend.rag.corpus import (
    POLICY_COLLECTION,
    PRODUCT_COLLECTION,
    Corpus,
    DocumentSpec,
    load_policy_corpus,
    load_product_corpus,
)
from backend.rag.errors import RagError, RagValidationError
from backend.rag.vector_store import (
    VectorStore,
    build_collection_metadata,
    validate_embedding_compatibility,
)


class MetadataStoreLike(Protocol):
    def replace_collection(
        self,
        collection: str,
        documents: Sequence[DocumentSpec | Mapping[str, Any]],
        chunks: Sequence[Chunk | Mapping[str, Any]],
        *,
        embedding_provider: str,
        embedding_model: str,
        embedding_dimension: int,
        corpus_version: str,
        now: str | None = None,
    ) -> Any: ...


class IngestionReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    collection: str
    provider: str
    model: str
    dimension: int
    corpus_version: str
    chunk_count: int
    rebuilt: bool


def _resolve_documents(
    collection: str,
    *,
    corpus: Corpus | None,
    corpus_path: Path | str | None,
    documents: Sequence[DocumentSpec] | None,
    corpus_version: str | None,
) -> tuple[list[DocumentSpec], str]:
    if corpus is not None:
        if corpus.collection != collection:
            raise RagValidationError(
                f"corpus collection {corpus.collection!r} does not match requested collection {collection!r}"
            )
        version = corpus_version or corpus.corpus_version
        docs = list(corpus.documents)
    elif documents is not None:
        if isinstance(documents, (str, bytes)) or not isinstance(documents, Sequence):
            raise RagValidationError("documents must be a sequence of DocumentSpec")
        if corpus_version is None or not corpus_version.strip():
            raise RagValidationError(
                "corpus_version is required when ingesting explicit documents"
            )
        version = corpus_version.strip()
        docs = list(documents)
    elif collection == POLICY_COLLECTION:
        loaded = load_policy_corpus(corpus_path)
        version = corpus_version or loaded.corpus_version
        docs = list(loaded.documents)
    elif collection == PRODUCT_COLLECTION:
        loaded = load_product_corpus(corpus_path)
        version = corpus_version or loaded.corpus_version
        docs = list(loaded.documents)
    else:
        raise RagValidationError(
            f"unknown RAG collection {collection!r}; expected {POLICY_COLLECTION!r} or {PRODUCT_COLLECTION!r}"
        )
    if not docs:
        raise RagValidationError(f"collection {collection!r} has no documents")
    if not version.strip():
        raise RagValidationError("corpus_version must be non-empty")
    return docs, version


def _validate_vectors(
    vectors: Any,
    *,
    expected_count: int,
    declared_dimension: int | None,
) -> list[list[float]]:
    if not isinstance(vectors, list) or len(vectors) != expected_count:
        raise EmbeddingError(
            "embedding_response_invalid",
            "embedding provider returned an unexpected number of vectors",
            retryable=False,
        )
    validated: list[list[float]] = []
    dimensions: set[int] = set()
    for vector in vectors:
        if not isinstance(vector, (list, tuple)) or not vector:
            raise EmbeddingError(
                "embedding_response_invalid",
                "embedding provider returned a malformed vector",
                retryable=False,
            )
        converted: list[float] = []
        for value in vector:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise EmbeddingError(
                    "embedding_response_invalid",
                    "embedding provider returned a non-numeric vector value",
                    retryable=False,
                )
            number = float(value)
            if not math.isfinite(number):
                raise EmbeddingError(
                    "embedding_response_invalid",
                    "embedding provider returned a non-finite vector value",
                    retryable=False,
                )
            converted.append(number)
        dimensions.add(len(converted))
        validated.append(converted)
    if len(dimensions) != 1:
        raise EmbeddingError(
            "embedding_response_invalid",
            "embedding provider returned inconsistent vector dimensions",
            retryable=False,
        )
    dimension = next(iter(dimensions))
    if declared_dimension is not None and dimension != declared_dimension:
        raise EmbeddingError(
            "embedding_dimension_mismatch",
            f"embedding dimension mismatch: expected {declared_dimension}, got {dimension}",
            retryable=False,
        )
    return validated


def _chunk_metadata(chunk: Chunk) -> dict[str, str | int | bool]:
    return {
        "source_id": chunk.source_id,
        "title": chunk.title,
        "version": chunk.version,
        "chunk_id": chunk.chunk_id,
        "chunk_index": chunk.chunk_index,
        "status": chunk.status,
        "is_active": chunk.status == "active",
        "effective_date": chunk.effective_date,
        "effective_to": chunk.effective_to or "",
    }


def ingest_collection(
    collection: str,
    *,
    embedding_provider: EmbeddingProvider,
    vector_store: VectorStore,
    metadata_store: MetadataStoreLike | None = None,
    rebuild: bool = False,
    corpus: Corpus | None = None,
    corpus_path: Path | str | None = None,
    documents: Sequence[DocumentSpec] | None = None,
    corpus_version: str | None = None,
    max_chars: int = 480,
    overlap_chars: int = 60,
    now: str | None = None,
) -> IngestionReport:
    if not isinstance(collection, str) or not collection.strip():
        raise RagValidationError("collection must be a non-empty string")
    docs, resolved_corpus_version = _resolve_documents(
        collection,
        corpus=corpus,
        corpus_path=corpus_path,
        documents=documents,
        corpus_version=corpus_version,
    )
    chunks = chunk_documents(
        docs, max_chars=max_chars, overlap_chars=overlap_chars
    )
    if not chunks:
        raise RagValidationError(f"collection {collection!r} produced no chunks")

    provider_name = embedding_provider.provider_name
    model = embedding_provider.model
    declared_dimension = embedding_provider.dimension
    existed_before = vector_store.collection_exists(collection)
    existing_metadata = (
        vector_store.get_collection_metadata(collection) if existed_before else None
    )
    if existed_before and not rebuild:
        if existing_metadata is None:
            existing_metadata = {}
        validate_embedding_compatibility(
            collection,
            existing_metadata,
            embedding_provider=provider_name,
            embedding_model=model,
            embedding_dimension=declared_dimension,
            corpus_version=resolved_corpus_version,
        )

    texts = [chunk.text for chunk in chunks]
    raw_vectors = embedding_provider.embed(texts)
    vectors = _validate_vectors(
        raw_vectors,
        expected_count=len(chunks),
        declared_dimension=declared_dimension,
    )
    dimension = len(vectors[0])

    if existed_before and not rebuild:
        assert existing_metadata is not None
        validate_embedding_compatibility(
            collection,
            existing_metadata,
            embedding_provider=provider_name,
            embedding_model=model,
            embedding_dimension=dimension,
            corpus_version=resolved_corpus_version,
        )

    ingested_at = now or datetime.now(UTC).isoformat()
    collection_metadata = build_collection_metadata(
        collection,
        embedding_provider=provider_name,
        embedding_model=model,
        embedding_dimension=dimension,
        corpus_version=resolved_corpus_version,
        chunk_count=len(chunks),
        ingested_at=ingested_at,
    )

    rebuilt = False
    created_new = False
    if existed_before and rebuild:
        vector_store.delete_collection(collection)
        rebuilt = True
        existed_before = False
    if not existed_before:
        vector_store.create_collection(collection, collection_metadata)
        created_new = True

    ids = [chunk.chunk_id for chunk in chunks]
    metadatas = [_chunk_metadata(chunk) for chunk in chunks]
    try:
        vector_store.upsert(
            collection,
            ids=ids,
            embeddings=vectors,
            documents=texts,
            metadatas=metadatas,
        )
        if not created_new:
            list_ids = getattr(vector_store, "list_ids", None)
            delete_ids = getattr(vector_store, "delete_ids", None)
            if callable(list_ids) and callable(delete_ids):
                current_ids = set(list_ids(collection))
                stale_ids = sorted(current_ids - set(ids))
                if stale_ids:
                    delete_ids(collection, stale_ids)
            update_metadata = getattr(vector_store, "update_collection_metadata", None)
            if callable(update_metadata):
                update_metadata(collection, collection_metadata)
    except Exception as exc:
        if created_new:
            try:
                vector_store.delete_collection(collection)
            except Exception:
                pass
        if isinstance(exc, RagError):
            raise
        raise RagError(
            "rag_ingestion_failed",
            f"failed to write RAG collection {collection!r}: {type(exc).__name__}",
            retryable=False,
            attempts=1,
        ) from None

    if metadata_store is not None:
        try:
            metadata_store.replace_collection(
                collection,
                docs,
                chunks,
                embedding_provider=provider_name,
                embedding_model=model,
                embedding_dimension=dimension,
                corpus_version=resolved_corpus_version,
                now=ingested_at,
            )
        except Exception as exc:
            # New/rebuild collections would otherwise leave Chroma claiming a
            # new model while MySQL still describes the old one. Roll back the
            # new Chroma collection best-effort before surfacing a safe error.
            if created_new or rebuilt:
                try:
                    vector_store.delete_collection(collection)
                except Exception:
                    pass
            raise RagError(
                "rag_metadata_sync_failed",
                (
                    f"failed to sync RAG metadata for {collection!r} after Chroma write: "
                    f"{type(exc).__name__}"
                ),
                retryable=False,
                attempts=1,
            ) from None

    return IngestionReport(
        collection=collection,
        provider=provider_name,
        model=model,
        dimension=dimension,
        corpus_version=resolved_corpus_version,
        chunk_count=len(chunks),
        rebuilt=rebuilt,
    )


def ingest_collections(
    *,
    embedding_provider: EmbeddingProvider,
    vector_store: VectorStore,
    metadata_store: MetadataStoreLike | None = None,
    rebuild: bool = False,
    collections: Sequence[str] = (POLICY_COLLECTION, PRODUCT_COLLECTION),
    now: str | None = None,
) -> list[IngestionReport]:
    if isinstance(collections, (str, bytes)) or not isinstance(collections, Sequence):
        raise RagValidationError("collections must be a sequence of collection names")
    reports: list[IngestionReport] = []
    for collection in collections:
        reports.append(
            ingest_collection(
                collection,
                embedding_provider=embedding_provider,
                vector_store=vector_store,
                metadata_store=metadata_store,
                rebuild=rebuild,
                now=now,
            )
        )
    return reports
