from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, insert, select
from sqlalchemy.engine import Engine

from backend.app.models import Chunk as ChunkModel
from backend.app.models import Document as DocumentModel
from backend.rag.chunking import Chunk
from backend.rag.corpus import DocumentSpec
from backend.rag.errors import RagError, RagValidationError


class RagMetadataSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    collection: str
    document_count: int
    chunk_count: int
    corpus_version: str
    embedding_provider: str
    embedding_model: str
    embedding_dimension: int


def _field(source: Any, name: str) -> Any:
    if isinstance(source, Mapping):
        return source.get(name)
    return getattr(source, name, None)


def _require_text(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RagValidationError(f"{field} must be a non-empty string")
    return value


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class RagMetadataStore:
    """Transactional MySQL/SQLite metadata store for RAG documents and chunks."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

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
    ) -> RagMetadataSummary:
        collection_name = _require_text(collection, field="collection")
        provider = _require_text(embedding_provider, field="embedding_provider")
        model = _require_text(embedding_model, field="embedding_model")
        corpus = _require_text(corpus_version, field="corpus_version")
        if (
            isinstance(embedding_dimension, bool)
            or not isinstance(embedding_dimension, int)
            or embedding_dimension <= 0
        ):
            raise RagValidationError("embedding_dimension must be a positive integer")
        if isinstance(documents, (str, bytes)) or not isinstance(documents, Sequence):
            raise RagValidationError("documents must be a sequence")
        if isinstance(chunks, (str, bytes)) or not isinstance(chunks, Sequence):
            raise RagValidationError("chunks must be a sequence")

        timestamp = now or datetime.now(UTC).isoformat()
        try:
            datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError as exc:
            raise RagValidationError("now must be an ISO-8601 timestamp") from exc

        document_rows: list[dict[str, Any]] = []
        documents_by_source: dict[str, dict[str, Any]] = {}
        document_sources: set[str] = set()
        for raw_document in documents:
            source_id = _require_text(
                _field(raw_document, "source_id"), field="document.source_id"
            )
            if source_id in document_sources:
                raise RagValidationError(
                    f"duplicate document source_id in metadata: {source_id}"
                )
            document_sources.add(source_id)
            title = _require_text(_field(raw_document, "title"), field="document.title")
            version = _require_text(
                _field(raw_document, "version"), field="document.version"
            )
            if version not in {"v0", "v1"}:
                raise RagValidationError(f"invalid document version: {version!r}")
            status = _require_text(_field(raw_document, "status"), field="document.status")
            if status not in {"active", "superseded"}:
                raise RagValidationError(f"invalid document status: {status!r}")
            effective_date = _require_text(
                _field(raw_document, "effective_date"), field="document.effective_date"
            )
            effective_to = _field(raw_document, "effective_to")
            if effective_to is not None and not isinstance(effective_to, str):
                raise RagValidationError("document.effective_to must be a string or null")
            content = _require_text(_field(raw_document, "text"), field="document.text")
            row = {
                "collection": collection_name,
                "source_id": source_id,
                "title": title,
                "version": version,
                "status": status,
                "effective_date": effective_date,
                "effective_to": effective_to,
                "corpus_version": corpus,
                "content_sha256": _sha256_text(content),
                "embedding_provider": provider,
                "embedding_model": model,
                "embedding_dimension": embedding_dimension,
                "created_at": timestamp,
                "updated_at": timestamp,
            }
            document_rows.append(row)
            documents_by_source[source_id] = row

        chunk_rows: list[dict[str, Any]] = []
        seen_chunk_ids: set[str] = set()
        for raw_chunk in chunks:
            chunk_id = _require_text(_field(raw_chunk, "chunk_id"), field="chunk.chunk_id")
            if chunk_id in seen_chunk_ids:
                raise RagValidationError(f"duplicate chunk_id in metadata: {chunk_id}")
            seen_chunk_ids.add(chunk_id)
            source_id = _require_text(
                _field(raw_chunk, "source_id"), field="chunk.source_id"
            )
            if source_id not in documents_by_source:
                raise RagValidationError(
                    f"chunk {chunk_id!r} references unknown document {source_id!r}"
                )
            version = _require_text(_field(raw_chunk, "version"), field="chunk.version")
            doc_version = documents_by_source[source_id]["version"]
            if version != doc_version:
                raise RagValidationError(
                    f"chunk {chunk_id!r} version {version!r} does not match document version {doc_version!r}"
                )
            chunk_index = _field(raw_chunk, "chunk_index")
            if (
                isinstance(chunk_index, bool)
                or not isinstance(chunk_index, int)
                or chunk_index < 0
            ):
                raise RagValidationError(
                    f"chunk {chunk_id!r} chunk_index must be a non-negative integer"
                )
            text = _require_text(_field(raw_chunk, "text"), field="chunk.text")
            chunk_rows.append(
                {
                    "collection": collection_name,
                    "chunk_id": chunk_id,
                    "source_id": source_id,
                    "version": version,
                    "chunk_index": chunk_index,
                    "text_sha256": _sha256_text(text),
                    "char_count": len(text),
                    "created_at": timestamp,
                }
            )

        try:
            with self._engine.begin() as connection:
                connection.execute(
                    delete(ChunkModel).where(ChunkModel.collection == collection_name)
                )
                connection.execute(
                    delete(DocumentModel).where(
                        DocumentModel.collection == collection_name
                    )
                )
                if document_rows:
                    connection.execute(insert(DocumentModel), document_rows)
                if chunk_rows:
                    connection.execute(insert(ChunkModel), chunk_rows)
        except Exception as exc:
            raise RagError(
                "rag_metadata_store_error",
                f"failed to replace RAG metadata for {collection_name!r}: {type(exc).__name__}",
                retryable=False,
                attempts=1,
            ) from None

        return RagMetadataSummary(
            collection=collection_name,
            document_count=len(document_rows),
            chunk_count=len(chunk_rows),
            corpus_version=corpus,
            embedding_provider=provider,
            embedding_model=model,
            embedding_dimension=embedding_dimension,
        )

    def list_documents(self, collection: str) -> list[dict[str, Any]]:
        collection_name = _require_text(collection, field="collection")
        document_columns = [
            DocumentModel.collection,
            DocumentModel.source_id,
            DocumentModel.title,
            DocumentModel.version,
            DocumentModel.status,
            DocumentModel.effective_date,
            DocumentModel.effective_to,
            DocumentModel.corpus_version,
            DocumentModel.content_sha256,
            DocumentModel.embedding_provider,
            DocumentModel.embedding_model,
            DocumentModel.embedding_dimension,
            DocumentModel.created_at,
            DocumentModel.updated_at,
        ]
        try:
            with self._engine.connect() as connection:
                rows = connection.execute(
                    select(*document_columns)
                    .where(DocumentModel.collection == collection_name)
                    .order_by(DocumentModel.source_id)
                ).all()
        except Exception as exc:
            raise RagError(
                "rag_metadata_store_error",
                f"failed to list RAG documents for {collection_name!r}: {type(exc).__name__}",
                retryable=False,
                attempts=1,
            ) from None
        return [dict(row._mapping) for row in rows]

    def list_chunks(self, collection: str) -> list[dict[str, Any]]:
        collection_name = _require_text(collection, field="collection")
        chunk_columns = [
            ChunkModel.collection,
            ChunkModel.chunk_id,
            ChunkModel.source_id,
            ChunkModel.version,
            ChunkModel.chunk_index,
            ChunkModel.text_sha256,
            ChunkModel.char_count,
            ChunkModel.created_at,
        ]
        try:
            with self._engine.connect() as connection:
                rows = connection.execute(
                    select(*chunk_columns)
                    .where(ChunkModel.collection == collection_name)
                    .order_by(
                        ChunkModel.source_id,
                        ChunkModel.chunk_index,
                        ChunkModel.chunk_id,
                    )
                ).all()
        except Exception as exc:
            raise RagError(
                "rag_metadata_store_error",
                f"failed to list RAG chunks for {collection_name!r}: {type(exc).__name__}",
                retryable=False,
                attempts=1,
            ) from None
        return [dict(row._mapping) for row in rows]

    def clear_collection(self, collection: str) -> None:
        collection_name = _require_text(collection, field="collection")
        try:
            with self._engine.begin() as connection:
                connection.execute(
                    delete(ChunkModel).where(ChunkModel.collection == collection_name)
                )
                connection.execute(
                    delete(DocumentModel).where(
                        DocumentModel.collection == collection_name
                    )
                )
        except Exception as exc:
            raise RagError(
                "rag_metadata_store_error",
                f"failed to clear RAG metadata for {collection_name!r}: {type(exc).__name__}",
                retryable=False,
                attempts=1,
            ) from None
