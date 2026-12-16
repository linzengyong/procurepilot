from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

POLICY_COLLECTION = "procurement_policy"
PRODUCT_COLLECTION = "product_catalog"

RAG_CORPUS_DIR = Path(__file__).resolve().parent / "corpus"
POLICY_CORPUS_PATH = RAG_CORPUS_DIR / "policy_v1.json"
PRODUCT_CORPUS_PATH = RAG_CORPUS_DIR / "product_catalog_v1.json"

PRODUCT_SPEC_KEYS = ("屏幕", "处理器", "内存", "电池", "相机", "系统")
FORBIDDEN_PRODUCT_KEYS = frozenset(
    {
        "price",
        "stock",
        "chaos_price",
        "inventory",
        "roles",
        "currency",
        "lead_time_days",
    }
)


class CorpusValidationError(ValueError):
    """Raised when a static RAG corpus file is missing or invalid."""


def _parse_iso_date(value: str, *, field: str, source_id: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{source_id}: {field} must be an ISO date") from exc


class DocumentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    title: str
    version: Literal["v0", "v1"]
    effective_date: str
    effective_to: str | None = None
    status: Literal["active", "superseded"]
    text: str

    @field_validator("source_id")
    @classmethod
    def _validate_source_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("source_id must be non-empty")
        return cleaned

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("title must be non-empty")
        return cleaned

    @field_validator("text")
    @classmethod
    def _validate_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text must be non-empty")
        return value

    @field_validator("effective_date")
    @classmethod
    def _validate_effective_date(cls, value: str) -> str:
        date.fromisoformat(value)
        return value

    @field_validator("effective_to")
    @classmethod
    def _validate_effective_to(cls, value: str | None) -> str | None:
        if value is not None:
            date.fromisoformat(value)
        return value

    @property
    def is_active(self) -> bool:
        return self.status == "active"


class ProductDocumentSpec(DocumentSpec):
    sku: str
    merchant_id: str
    merchant_name: str
    brand: str
    model: str
    specs: dict[str, str]
    warranty_months: int = Field(ge=0)
    rating: float = Field(ge=0.0, le=5.0)
    review_summary: str

    @field_validator("sku")
    @classmethod
    def _validate_sku(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("sku must be non-empty")
        return cleaned

    @field_validator("merchant_id")
    @classmethod
    def _validate_merchant_id(cls, value: str) -> str:
        if value not in {"northshop", "starmall"}:
            raise ValueError("merchant_id must be northshop or starmall")
        return value

    @field_validator("brand")
    @classmethod
    def _validate_brand(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("brand must be non-empty")
        return value.strip()

    @field_validator("model")
    @classmethod
    def _validate_model(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("model must be non-empty")
        return value.strip()

    @field_validator("specs")
    @classmethod
    def _validate_specs(cls, value: dict[str, str]) -> dict[str, str]:
        missing = [key for key in PRODUCT_SPEC_KEYS if key not in value]
        if missing:
            raise ValueError(f"specs missing required keys: {', '.join(missing)}")
        forbidden = [key for key in value if key.lower() in FORBIDDEN_PRODUCT_KEYS]
        if forbidden:
            raise ValueError(f"specs contains forbidden fields: {', '.join(forbidden)}")
        for key, spec in value.items():
            if not key.strip() or not str(spec).strip():
                raise ValueError("specs keys and values must be non-empty")
        return value

    @field_validator("review_summary")
    @classmethod
    def _validate_review_summary(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("review_summary must be non-empty")
        return value


class Corpus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    corpus_version: str
    collection: str
    documents: list[DocumentSpec]

    @field_validator("corpus_version")
    @classmethod
    def _validate_corpus_version(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("corpus_version must be non-empty")
        return cleaned

    @field_validator("collection")
    @classmethod
    def _validate_collection(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("collection must be non-empty")
        return cleaned

    @field_validator("documents")
    @classmethod
    def _validate_documents(cls, value: list[DocumentSpec]) -> list[DocumentSpec]:
        if not value:
            raise ValueError("documents must be non-empty")
        seen: set[str] = set()
        for document in value:
            if document.source_id in seen:
                raise ValueError(f"duplicate source_id: {document.source_id}")
            seen.add(document.source_id)
        return value


def _contains_forbidden_product_key(value: Any, path: str = "document") -> str | None:
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).lower() in FORBIDDEN_PRODUCT_KEYS:
                return f"{path}.{key}"
            found = _contains_forbidden_product_key(child, f"{path}.{key}")
            if found:
                return found
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found = _contains_forbidden_product_key(child, f"{path}[{index}]")
            if found:
                return found
    return None


def _validate_semantics(corpus: Corpus, raw_documents: list[Any]) -> None:
    for document, raw in zip(corpus.documents, raw_documents, strict=True):
        sid = document.source_id
        effective = _parse_iso_date(
            document.effective_date, field="effective_date", source_id=sid
        )
        if document.status == "superseded":
            if document.effective_to is None:
                raise CorpusValidationError(
                    f"{sid}: superseded document requires effective_to"
                )
            effective_to = _parse_iso_date(
                document.effective_to, field="effective_to", source_id=sid
            )
            if effective_to < effective:
                raise CorpusValidationError(
                    f"{sid}: effective_to must not be before effective_date"
                )
        if corpus.collection == POLICY_COLLECTION:
            if document.status == "active" and document.version != "v1":
                raise CorpusValidationError(
                    f"{sid}: active policy document must be version v1"
                )
            if document.status == "superseded" and document.version != "v0":
                raise CorpusValidationError(
                    f"{sid}: superseded policy document must be version v0"
                )
        elif corpus.collection == PRODUCT_COLLECTION:
            if document.status != "active" or document.version != "v1":
                raise CorpusValidationError(
                    f"{sid}: product catalog documents must be active v1"
                )
            forbidden = _contains_forbidden_product_key(raw)
            if forbidden:
                raise CorpusValidationError(
                    f"{sid}: product catalog contains forbidden field {forbidden}"
                )
            if isinstance(document, ProductDocumentSpec) and document.sku != document.source_id:
                raise CorpusValidationError(
                    f"{sid}: product source_id must equal sku"
                )
    if corpus.collection == PRODUCT_COLLECTION:
        for document in corpus.documents:
            if not isinstance(document, ProductDocumentSpec):
                raise CorpusValidationError(
                    f"{document.source_id}: product document is missing product fields"
                )


def load_corpus(
    path: Path | str,
    *,
    expected_collection: str | None = None,
) -> Corpus:
    corpus_path = Path(path)
    try:
        raw_text = corpus_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CorpusValidationError(f"{corpus_path}: unable to read corpus: {exc}") from exc
    try:
        raw: Any = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise CorpusValidationError(f"{corpus_path}: invalid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise CorpusValidationError(f"{corpus_path}: corpus must be a JSON object")
    unexpected_top = set(raw) - {"corpus_version", "collection", "documents"}
    if unexpected_top:
        raise CorpusValidationError(
            f"{corpus_path}: unexpected top-level fields: {sorted(unexpected_top)}"
        )
    collection = raw.get("collection")
    if not isinstance(collection, str) or not collection.strip():
        raise CorpusValidationError(f"{corpus_path}: collection must be a non-empty string")
    if expected_collection is not None and collection != expected_collection:
        raise CorpusValidationError(
            f"{corpus_path}: expected collection {expected_collection!r}, got {collection!r}"
        )
    raw_documents = raw.get("documents")
    if not isinstance(raw_documents, list) or not raw_documents:
        raise CorpusValidationError(f"{corpus_path}: documents must be a non-empty list")
    document_model: type[DocumentSpec] = (
        ProductDocumentSpec if collection == PRODUCT_COLLECTION else DocumentSpec
    )
    documents: list[DocumentSpec] = []
    for index, item in enumerate(raw_documents):
        if not isinstance(item, dict):
            raise CorpusValidationError(
                f"{corpus_path}: document at index {index} must be an object"
            )
        try:
            parsed = document_model.model_validate(item)
        except ValidationError as exc:
            source_hint = item.get("source_id") or f"index {index}"
            raise CorpusValidationError(
                f"{corpus_path}: invalid document {source_hint}: {exc.errors()[0].get('msg', 'validation failed')}"
            ) from exc
        documents.append(parsed)
    try:
        corpus = Corpus.model_validate(
            {
                "corpus_version": raw.get("corpus_version"),
                "collection": collection,
                "documents": documents,
            }
        )
    except ValidationError as exc:
        raise CorpusValidationError(
            f"{corpus_path}: invalid corpus metadata: {exc.errors()[0].get('msg', 'validation failed')}"
        ) from exc
    _validate_semantics(corpus, raw_documents)
    return corpus


def load_policy_corpus(path: Path | str | None = None) -> Corpus:
    return load_corpus(
        path or POLICY_CORPUS_PATH,
        expected_collection=POLICY_COLLECTION,
    )


def load_product_corpus(path: Path | str | None = None) -> Corpus:
    return load_corpus(
        path or PRODUCT_CORPUS_PATH,
        expected_collection=PRODUCT_COLLECTION,
    )
