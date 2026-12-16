from __future__ import annotations

from typing import Any

REBUILD_RAG_COMMAND = "python scripts/rebuild_rag_collections.py --force"


class RagError(RuntimeError):
    """Structured, safe RAG error suitable for API/runtime error mapping."""

    def __init__(
        self,
        error_type: str,
        message: str,
        *,
        retryable: bool = False,
        status_code: int | None = None,
        attempts: int = 1,
        suggested_fix: str | None = None,
    ) -> None:
        self.error_type = error_type
        self.message = message
        self.retryable = retryable
        self.status_code = status_code
        self.attempts = attempts
        self.suggested_fix = suggested_fix
        super().__init__(message)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error_type": self.error_type,
            "message": self.message,
            "retryable": self.retryable,
            "status_code": self.status_code,
            "attempts": self.attempts,
        }
        if self.suggested_fix is not None:
            payload["suggested_fix"] = self.suggested_fix
        return payload


class RagValidationError(RagError, ValueError):
    """Invalid RAG input/configuration value (also a ValueError)."""

    def __init__(self, message: str, *, error_type: str = "rag_validation_error") -> None:
        super().__init__(error_type, message, retryable=False, attempts=0)


class InvalidRetrievalQueryError(RagValidationError):
    def __init__(self, message: str) -> None:
        super().__init__(message, error_type="invalid_retrieval_query")


class CollectionNotFoundError(RagError):
    def __init__(self, collection: str) -> None:
        super().__init__(
            "rag_collection_not_found",
            f"RAG collection {collection!r} does not exist; run the ingestion/rebuild script",
            retryable=False,
            attempts=0,
            suggested_fix="python scripts/rebuild_rag_collections.py",
        )
        self.collection = collection


class CollectionAlreadyExistsError(RagError):
    def __init__(self, collection: str) -> None:
        super().__init__(
            "rag_collection_exists",
            f"RAG collection {collection!r} already exists",
            retryable=False,
            attempts=0,
        )
        self.collection = collection


class CollectionMetadataError(RagError):
    def __init__(self, collection: str, message: str) -> None:
        super().__init__(
            "rag_collection_metadata_invalid",
            f"RAG collection {collection!r} has invalid metadata: {message}",
            retryable=False,
            attempts=0,
            suggested_fix=REBUILD_RAG_COMMAND,
        )
        self.collection = collection


class CollectionModelMismatchError(RagError):
    def __init__(self, collection: str, mismatches: dict[str, dict[str, Any]]) -> None:
        fields = sorted(mismatches)
        detail = "; ".join(
            f"{field}: collection={mismatches[field]['actual']!r} "
            f"expected={mismatches[field]['expected']!r}"
            for field in fields
        )
        super().__init__(
            "rag_collection_model_mismatch",
            (
                f"RAG collection {collection!r} embedding/corpus mismatch ({detail}); "
                f"rebuild the collection with {REBUILD_RAG_COMMAND}"
            ),
            retryable=False,
            attempts=0,
            suggested_fix=REBUILD_RAG_COMMAND,
        )
        self.collection = collection
        self.mismatches = mismatches

    def to_dict(self) -> dict[str, Any]:
        payload = super().to_dict()
        payload["mismatches"] = self.mismatches
        return payload


class VectorStoreError(RagError):
    def __init__(self, error_type: str, message: str) -> None:
        super().__init__(error_type, message, retryable=False, attempts=1)
