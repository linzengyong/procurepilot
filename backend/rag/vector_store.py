from __future__ import annotations

import math
import threading
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol

from backend.rag.citations import Citation, RetrievalHit
from backend.rag.errors import (
    CollectionAlreadyExistsError,
    CollectionMetadataError,
    CollectionModelMismatchError,
    CollectionNotFoundError,
    RagError,
    VectorStoreError,
)

RAG_SCHEMA_VERSION = "rag-v1"
REQUIRED_COLLECTION_METADATA = (
    "schema_version",
    "embedding_provider",
    "embedding_model",
    "embedding_dimension",
    "corpus_version",
    "chunk_count",
    "ingested_at",
    "collection",
)
REQUIRED_HIT_METADATA = (
    "source_id",
    "title",
    "version",
    "chunk_id",
    "chunk_index",
    "status",
    "is_active",
    "effective_date",
)

VectorStoreMode = str


class VectorStore(Protocol):
    def collection_exists(self, collection: str) -> bool: ...

    def get_collection_metadata(self, collection: str) -> dict[str, Any] | None: ...

    def create_collection(self, collection: str, metadata: Mapping[str, Any]) -> None: ...

    def delete_collection(self, collection: str) -> None: ...

    def upsert(
        self,
        collection: str,
        *,
        ids: Sequence[str],
        embeddings: Sequence[Sequence[float]],
        documents: Sequence[str],
        metadatas: Sequence[Mapping[str, Any]],
    ) -> None: ...

    def query(
        self,
        collection: str,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        where: Mapping[str, Any] | None = None,
    ) -> list[RetrievalHit]: ...

    def count(self, collection: str) -> int: ...


def _is_scalar_metadata(value: Any) -> bool:
    if isinstance(value, bool):
        return True
    if isinstance(value, (str, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    return False


def normalize_metadata(metadata: Mapping[str, Any]) -> dict[str, str | int | float | bool]:
    normalized: dict[str, str | int | float | bool] = {}
    for key, value in metadata.items():
        if not isinstance(key, str) or not key.strip():
            raise RagError(
                "rag_metadata_invalid",
                "RAG metadata keys must be non-empty strings",
                retryable=False,
                attempts=0,
            )
        if value is None:
            continue
        if not _is_scalar_metadata(value):
            raise RagError(
                "rag_metadata_invalid",
                f"RAG metadata field {key!r} must be str/int/float/bool/null",
                retryable=False,
                attempts=0,
            )
        normalized[key] = value
    return normalized


def _validate_iso_timestamp(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO-8601 timestamp string")
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp string") from exc
    return value


def validate_collection_metadata(
    collection: str,
    metadata: Mapping[str, Any],
    *,
    require_all: bool = True,
) -> dict[str, str | int | float | bool]:
    normalized = normalize_metadata(metadata)
    if require_all:
        missing = [key for key in REQUIRED_COLLECTION_METADATA if key not in normalized]
        if missing:
            raise CollectionMetadataError(
                collection, f"missing required fields: {', '.join(missing)}"
            )
    if "collection" in normalized and normalized["collection"] != collection:
        raise CollectionMetadataError(
            collection,
            f"collection metadata name {normalized['collection']!r} does not match {collection!r}",
        )
    for key in ("schema_version", "embedding_provider", "embedding_model", "corpus_version"):
        if key in normalized and not isinstance(normalized[key], str):
            raise CollectionMetadataError(collection, f"{key} must be a string")
        if key in normalized and not str(normalized[key]).strip():
            raise CollectionMetadataError(collection, f"{key} must be non-empty")
    if "embedding_dimension" in normalized:
        dim = normalized["embedding_dimension"]
        if isinstance(dim, bool) or not isinstance(dim, int) or dim <= 0:
            raise CollectionMetadataError(
                collection, "embedding_dimension must be a positive integer"
            )
    if "chunk_count" in normalized:
        count = normalized["chunk_count"]
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise CollectionMetadataError(
                collection, "chunk_count must be a non-negative integer"
            )
    if "ingested_at" in normalized:
        try:
            _validate_iso_timestamp(normalized["ingested_at"], field="ingested_at")
        except ValueError as exc:
            raise CollectionMetadataError(collection, str(exc)) from exc
    return normalized


def build_collection_metadata(
    collection: str,
    *,
    embedding_provider: str,
    embedding_model: str,
    embedding_dimension: int,
    corpus_version: str,
    chunk_count: int,
    ingested_at: str,
) -> dict[str, str | int | float | bool]:
    metadata: dict[str, Any] = {
        "schema_version": RAG_SCHEMA_VERSION,
        "embedding_provider": embedding_provider,
        "embedding_model": embedding_model,
        "embedding_dimension": embedding_dimension,
        "corpus_version": corpus_version,
        "chunk_count": chunk_count,
        "ingested_at": ingested_at,
        "collection": collection,
    }
    return validate_collection_metadata(collection, metadata)


def validate_embedding_compatibility(
    collection: str,
    metadata: Mapping[str, Any],
    *,
    embedding_provider: str,
    embedding_model: str,
    embedding_dimension: int | None = None,
    corpus_version: str | None = None,
) -> dict[str, str | int | float | bool]:
    validated = validate_collection_metadata(collection, metadata)
    mismatches: dict[str, dict[str, Any]] = {}
    expected: dict[str, Any] = {
        "embedding_provider": embedding_provider,
        "embedding_model": embedding_model,
    }
    if embedding_dimension is not None:
        expected["embedding_dimension"] = embedding_dimension
    if corpus_version is not None:
        expected["corpus_version"] = corpus_version
    for field, expected_value in expected.items():
        actual_value = validated.get(field)
        if actual_value != expected_value:
            mismatches[field] = {"actual": actual_value, "expected": expected_value}
    if mismatches:
        raise CollectionModelMismatchError(collection, mismatches)
    return validated


def _validate_query_embedding(values: Sequence[float]) -> list[float]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence) or not values:
        raise RagError(
            "invalid_embedding",
            "query embedding must be a non-empty list of finite numbers",
            retryable=False,
            attempts=0,
        )
    vector: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise RagError(
                "invalid_embedding",
                "query embedding must contain finite numbers",
                retryable=False,
                attempts=0,
            )
        number = float(value)
        if not math.isfinite(number):
            raise RagError(
                "invalid_embedding",
                "query embedding must contain finite numbers",
                retryable=False,
                attempts=0,
            )
        vector.append(number)
    return vector


class ChromaVectorStore:
    """Chroma implementation with lazy chromadb import and explicit telemetry off."""

    def __init__(
        self,
        *,
        mode: VectorStoreMode = "persistent",
        persist_dir: str = "./data/chroma",
        host: str = "localhost",
        port: int = 8001,
        client: Any | None = None,
    ) -> None:
        if mode not in {"persistent", "http"}:
            raise RagError(
                "chroma_configuration_error",
                f"unsupported CHROMA_MODE: {mode!r}",
                retryable=False,
                attempts=0,
            )
        self.mode = mode
        self.persist_dir = persist_dir
        self.host = host
        self.port = int(port)
        self._client = client
        self._client_lock = threading.Lock()

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        with self._client_lock:
            if self._client is not None:
                return self._client
            import chromadb

            settings = chromadb.Settings(anonymized_telemetry=False)
            if self.mode == "http":
                self._client = chromadb.HttpClient(
                    host=self.host,
                    port=self.port,
                    ssl=False,
                    settings=settings,
                )
            else:
                self._client = chromadb.PersistentClient(
                    path=self.persist_dir,
                    settings=settings,
                )
            return self._client

    @staticmethod
    def _is_not_found(exc: BaseException) -> bool:
        names = {cls.__name__ for cls in type(exc).__mro__}
        return "NotFoundError" in names or "CollectionNotFoundException" in names

    def _open_collection(self, collection: str) -> Any:
        try:
            return self._get_client().get_collection(
                name=collection,
                embedding_function=None,
            )
        except Exception as exc:
            if self._is_not_found(exc):
                raise CollectionNotFoundError(collection) from None
            raise VectorStoreError(
                "vector_store_error",
                f"failed to open RAG collection {collection!r}: {type(exc).__name__}",
            ) from None

    def collection_exists(self, collection: str) -> bool:
        try:
            self._open_collection(collection)
        except CollectionNotFoundError:
            return False
        return True

    def get_collection_metadata(self, collection: str) -> dict[str, Any] | None:
        try:
            opened = self._open_collection(collection)
        except CollectionNotFoundError:
            return None
        metadata = opened.metadata
        if metadata is None:
            return {}
        if not isinstance(metadata, dict):
            raise VectorStoreError(
                "vector_store_result_invalid",
                f"RAG collection {collection!r} metadata was malformed",
            )
        return dict(metadata)

    def create_collection(self, collection: str, metadata: Mapping[str, Any]) -> None:
        if self.collection_exists(collection):
            raise CollectionAlreadyExistsError(collection)
        validated = validate_collection_metadata(collection, metadata)
        try:
            self._get_client().create_collection(
                name=collection,
                configuration={"hnsw": {"space": "cosine"}},
                metadata=validated,
                embedding_function=None,
            )
        except Exception as exc:
            if self._is_not_found(exc):
                raise VectorStoreError(
                    "vector_store_error",
                    f"failed to create RAG collection {collection!r}",
                ) from None
            raise VectorStoreError(
                "vector_store_error",
                f"failed to create RAG collection {collection!r}: {type(exc).__name__}",
            ) from None

    def delete_collection(self, collection: str) -> None:
        if not self.collection_exists(collection):
            return
        try:
            self._get_client().delete_collection(collection)
        except Exception as exc:
            if self._is_not_found(exc):
                return
            raise VectorStoreError(
                "vector_store_error",
                f"failed to delete RAG collection {collection!r}: {type(exc).__name__}",
            ) from None

    def update_collection_metadata(
        self, collection: str, metadata: Mapping[str, Any]
    ) -> None:
        validated = validate_collection_metadata(collection, metadata)
        opened = self._open_collection(collection)
        try:
            opened.modify(metadata=validated)
        except Exception as exc:
            raise VectorStoreError(
                "vector_store_error",
                f"failed to update RAG collection metadata: {type(exc).__name__}",
            ) from None

    def upsert(
        self,
        collection: str,
        *,
        ids: Sequence[str],
        embeddings: Sequence[Sequence[float]],
        documents: Sequence[str],
        metadatas: Sequence[Mapping[str, Any]],
    ) -> None:
        id_list = list(ids)
        embedding_list = list(embeddings)
        document_list = list(documents)
        metadata_list = list(metadatas)
        if not id_list:
            raise RagError(
                "rag_upsert_invalid",
                "upsert requires at least one record",
                retryable=False,
                attempts=0,
            )
        lengths = {len(id_list), len(embedding_list), len(document_list), len(metadata_list)}
        if len(lengths) != 1:
            raise RagError(
                "rag_upsert_invalid",
                "upsert ids/embeddings/documents/metadatas lengths must match",
                retryable=False,
                attempts=0,
            )
        if any(not isinstance(item, str) or not item.strip() for item in id_list):
            raise RagError(
                "rag_upsert_invalid",
                "upsert ids must be non-empty strings",
                retryable=False,
                attempts=0,
            )
        normalized_embeddings: list[list[float]] = []
        dimensions: set[int] = set()
        for embedding in embedding_list:
            vector = _validate_query_embedding(embedding)
            normalized_embeddings.append(vector)
            dimensions.add(len(vector))
        if len(dimensions) != 1:
            raise RagError(
                "rag_upsert_invalid",
                "upsert embeddings must all share one dimension",
                retryable=False,
                attempts=0,
            )
        for document in document_list:
            if not isinstance(document, str) or not document.strip():
                raise RagError(
                    "rag_upsert_invalid",
                    "upsert documents must be non-empty strings",
                    retryable=False,
                    attempts=0,
                )
        normalized_metadatas = [normalize_metadata(item) for item in metadata_list]

        opened = self._open_collection(collection)
        collection_metadata = opened.metadata or {}
        if isinstance(collection_metadata, dict):
            stored_dim = collection_metadata.get("embedding_dimension")
            if isinstance(stored_dim, int) and not isinstance(stored_dim, bool):
                actual_dim = next(iter(dimensions))
                if actual_dim != stored_dim:
                    raise CollectionModelMismatchError(
                        collection,
                        {
                            "embedding_dimension": {
                                "actual": stored_dim,
                                "expected": actual_dim,
                            }
                        },
                    )
        # Chroma has an internal max batch size; small batches keep writes predictable.
        batch_size = 256
        try:
            for start in range(0, len(id_list), batch_size):
                end = start + batch_size
                opened.upsert(
                    ids=id_list[start:end],
                    embeddings=normalized_embeddings[start:end],
                    documents=document_list[start:end],
                    metadatas=normalized_metadatas[start:end],
                )
        except Exception as exc:
            raise VectorStoreError(
                "vector_store_error",
                f"failed to upsert RAG collection {collection!r}: {type(exc).__name__}",
            ) from None

    def list_ids(self, collection: str) -> list[str]:
        opened = self._open_collection(collection)
        try:
            result = opened.get(include=[])
        except Exception as exc:
            raise VectorStoreError(
                "vector_store_error",
                f"failed to list RAG collection ids: {type(exc).__name__}",
            ) from None
        if not isinstance(result, dict):
            raise VectorStoreError(
                "vector_store_result_invalid",
                "RAG collection id listing was malformed",
            )
        ids = result.get("ids")
        if ids is None:
            return []
        if not isinstance(ids, list):
            raise VectorStoreError(
                "vector_store_result_invalid",
                "RAG collection id listing was malformed",
            )
        return [str(item) for item in ids]

    def delete_ids(self, collection: str, ids: Sequence[str]) -> None:
        id_list = [str(item) for item in ids]
        if not id_list:
            return
        opened = self._open_collection(collection)
        try:
            opened.delete(ids=id_list)
        except Exception as exc:
            raise VectorStoreError(
                "vector_store_error",
                f"failed to delete RAG collection ids: {type(exc).__name__}",
            ) from None

    def count(self, collection: str) -> int:
        opened = self._open_collection(collection)
        try:
            return int(opened.count())
        except Exception as exc:
            raise VectorStoreError(
                "vector_store_error",
                f"failed to count RAG collection {collection!r}: {type(exc).__name__}",
            ) from None

    def query(
        self,
        collection: str,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        where: Mapping[str, Any] | None = None,
    ) -> list[RetrievalHit]:
        vector = _validate_query_embedding(query_embedding)
        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k <= 0:
            raise RagError(
                "invalid_retrieval_query",
                "top_k must be a positive integer",
                retryable=False,
                attempts=0,
            )
        if where is not None:
            if not isinstance(where, Mapping) or not where:
                raise RagError(
                    "invalid_retrieval_query",
                    "where filter must be a non-empty mapping",
                    retryable=False,
                    attempts=0,
                )
            where_dict = normalize_metadata(where)
        else:
            where_dict = None
        opened = self._open_collection(collection)
        collection_metadata = opened.metadata or {}
        if isinstance(collection_metadata, dict):
            stored_dim = collection_metadata.get("embedding_dimension")
            if isinstance(stored_dim, int) and not isinstance(stored_dim, bool):
                if len(vector) != stored_dim:
                    raise CollectionModelMismatchError(
                        collection,
                        {
                            "embedding_dimension": {
                                "actual": stored_dim,
                                "expected": len(vector),
                            }
                        },
                    )
        try:
            if int(opened.count()) == 0:
                return []
            kwargs: dict[str, Any] = {
                "query_embeddings": [vector],
                "n_results": top_k,
                "include": ["documents", "metadatas", "distances"],
            }
            if where_dict is not None:
                kwargs["where"] = where_dict
            result = opened.query(**kwargs)
        except Exception as exc:
            if self._is_not_found(exc):
                raise CollectionNotFoundError(collection) from None
            raise VectorStoreError(
                "vector_store_error",
                f"failed to query RAG collection {collection!r}: {type(exc).__name__}",
            ) from None
        return self._parse_query_result(collection, result)

    @staticmethod
    def _parse_query_result(collection: str, result: Any) -> list[RetrievalHit]:
        if not isinstance(result, dict):
            raise VectorStoreError(
                "vector_store_result_invalid",
                "RAG query result was not an object",
            )
        ids_outer = result.get("ids")
        docs_outer = result.get("documents")
        metas_outer = result.get("metadatas")
        dists_outer = result.get("distances")
        if not isinstance(ids_outer, list):
            raise VectorStoreError(
                "vector_store_result_invalid", "RAG query result missing ids"
            )
        if not ids_outer:
            return []
        if len(ids_outer) != 1:
            raise VectorStoreError(
                "vector_store_result_invalid",
                "RAG query result had unexpected batch shape",
            )
        ids = ids_outer[0]
        if not isinstance(ids, list):
            raise VectorStoreError(
                "vector_store_result_invalid", "RAG query ids were malformed"
            )
        if not ids:
            return []
        if (
            not isinstance(docs_outer, list)
            or len(docs_outer) != 1
            or not isinstance(docs_outer[0], list)
        ):
            raise VectorStoreError(
                "vector_store_result_invalid", "RAG query documents were malformed"
            )
        if (
            not isinstance(metas_outer, list)
            or len(metas_outer) != 1
            or not isinstance(metas_outer[0], list)
        ):
            raise VectorStoreError(
                "vector_store_result_invalid", "RAG query metadatas were malformed"
            )
        if (
            not isinstance(dists_outer, list)
            or len(dists_outer) != 1
            or not isinstance(dists_outer[0], list)
        ):
            raise VectorStoreError(
                "vector_store_result_invalid", "RAG query distances were malformed"
            )
        documents: list[Any] = docs_outer[0]
        metadatas: list[Any] = metas_outer[0]
        distances: list[Any] = dists_outer[0]
        if len(documents) != len(ids) or len(metadatas) != len(ids) or len(distances) != len(ids):
            raise VectorStoreError(
                "vector_store_result_invalid",
                "RAG query result field lengths did not match ids",
            )
        hits: list[RetrievalHit] = []
        for record_id, document, metadata, distance in zip(
            ids, documents, metadatas, distances, strict=True
        ):
            if not isinstance(record_id, str) or not record_id.strip():
                raise VectorStoreError(
                    "vector_store_result_invalid", "RAG query returned invalid id"
                )
            if not isinstance(document, str) or not document.strip():
                raise VectorStoreError(
                    "vector_store_result_invalid",
                    "RAG query returned missing document text",
                )
            if not isinstance(metadata, Mapping):
                raise VectorStoreError(
                    "vector_store_result_invalid",
                    "RAG query returned missing metadata",
                )
            if isinstance(distance, bool) or not isinstance(distance, (int, float)):
                raise VectorStoreError(
                    "vector_store_result_invalid",
                    "RAG query returned invalid distance",
                )
            distance_value = float(distance)
            if not math.isfinite(distance_value):
                raise VectorStoreError(
                    "vector_store_result_invalid",
                    "RAG query returned non-finite distance",
                )
            missing = [key for key in REQUIRED_HIT_METADATA if key not in metadata]
            if missing:
                raise CollectionMetadataError(
                    collection,
                    f"chunk {record_id!r} missing metadata: {', '.join(missing)}",
                )
            source_id = metadata["source_id"]
            title = metadata["title"]
            version = metadata["version"]
            chunk_id = metadata["chunk_id"]
            chunk_index = metadata["chunk_index"]
            status = metadata["status"]
            is_active = metadata["is_active"]
            effective_date = metadata["effective_date"]
            effective_to_raw = metadata.get("effective_to")
            if not all(
                isinstance(value, str) and value.strip()
                for value in (source_id, title, version, chunk_id, status, effective_date)
            ):
                raise CollectionMetadataError(
                    collection, f"chunk {record_id!r} has invalid string metadata"
                )
            if isinstance(chunk_index, bool) or not isinstance(chunk_index, int) or chunk_index < 0:
                raise CollectionMetadataError(
                    collection, f"chunk {record_id!r} has invalid chunk_index"
                )
            if not isinstance(is_active, bool):
                raise CollectionMetadataError(
                    collection, f"chunk {record_id!r} has invalid is_active"
                )
            if status not in {"active", "superseded"}:
                raise CollectionMetadataError(
                    collection, f"chunk {record_id!r} has invalid status"
                )
            if chunk_id != record_id:
                raise CollectionMetadataError(
                    collection, f"chunk id mismatch for {record_id!r}"
                )
            if is_active != (status == "active"):
                raise CollectionMetadataError(
                    collection, f"chunk {record_id!r} active filter metadata is inconsistent"
                )
            if effective_to_raw is not None and not isinstance(effective_to_raw, str):
                raise CollectionMetadataError(
                    collection, f"chunk {record_id!r} has invalid effective_to"
                )
            effective_to = effective_to_raw if effective_to_raw else None
            score = round(max(-1.0, min(1.0, 1.0 - distance_value)), 6)
            citation = Citation(
                source_id=source_id,
                title=title,
                version=version,
                chunk_id=chunk_id,
                chunk_index=chunk_index,
                score=score,
                effective_date=effective_date,
                status=status,
                effective_to=effective_to,
            )
            hits.append(RetrievalHit(citation=citation, text=document))
        hits.sort(key=lambda hit: (-hit.citation.score, hit.citation.chunk_id))
        return hits
