from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import Settings  # noqa: E402
from backend.app.db import create_db_engine  # noqa: E402
from backend.model.embedding import (  # noqa: E402
    EmbeddingError,
    EmbeddingProvider,
    build_embedding_provider,
)
from backend.rag.corpus import POLICY_COLLECTION, PRODUCT_COLLECTION  # noqa: E402
from backend.rag.errors import RagError, RagValidationError  # noqa: E402
from backend.rag.ingestion import IngestionReport, ingest_collection  # noqa: E402
from backend.rag.metadata import RagMetadataStore  # noqa: E402
from backend.rag.vector_store import ChromaVectorStore, VectorStore  # noqa: E402

KNOWN_COLLECTIONS = (POLICY_COLLECTION, PRODUCT_COLLECTION)


def load_settings() -> Settings:
    """Load settings from environment variables first, falling back to repo `.env`."""
    return Settings(_env_file=ROOT / ".env")  # type: ignore[call-arg]


def _secret_values(settings: Settings) -> list[str]:
    values: list[str] = []
    for candidate in (
        settings.siliconflow_api_key,
        settings.dashscope_api_key,
        settings.deepseek_api_key,
        settings.mysql_password,
    ):
        if candidate and candidate.strip():
            values.append(candidate.strip())
    database_url = settings.resolved_database_url()
    try:
        parsed = urlsplit(database_url)
        if parsed.password:
            values.append(parsed.password)
            values.append(unquote(parsed.password))
    except ValueError:
        pass
    return sorted({value for value in values if value}, key=len, reverse=True)


def scrub_text(value: str, settings: Settings) -> str:
    text = value
    for secret in _secret_values(settings):
        text = text.replace(secret, "***")
    text = re.sub(r"(?i)authorization\s*[:=].*", "[redacted]", text)
    text = re.sub(r"(?i)bearer\s+\S+", "[redacted]", text)
    text = re.sub(r"(?i)(password\s*=\s*)[^&\s]+", r"\1***", text)
    text = re.sub(r"sk-[A-Za-z0-9_\-]{4,}", "***", text)
    text = " ".join(text.split())
    return text[:500]


def _parse_collections(spec: str | Sequence[str]) -> list[str]:
    if isinstance(spec, str):
        tokens = [token.strip() for token in spec.split(",")]
    elif isinstance(spec, Sequence) and not isinstance(spec, (bytes, bytearray)):
        tokens = []
        for item in spec:
            if not isinstance(item, str):
                raise RagValidationError("collections entries must be strings")
            tokens.extend(token.strip() for token in item.split(","))
    else:
        raise RagValidationError("collections must be a string or sequence of strings")
    names: list[str] = []
    for token in tokens:
        if not token:
            continue
        if token == "all":
            for name in KNOWN_COLLECTIONS:
                if name not in names:
                    names.append(name)
            continue
        if token not in KNOWN_COLLECTIONS:
            raise RagValidationError(
                f"unknown collection {token!r}; expected all, {POLICY_COLLECTION}, or {PRODUCT_COLLECTION}"
            )
        if token not in names:
            names.append(token)
    if not names:
        raise RagValidationError("no collections selected")
    return names


def run_rebuild(
    settings: Settings,
    *,
    collections: str | Sequence[str] = "all",
    force: bool = False,
    skip_metadata: bool = False,
    embedding_provider: EmbeddingProvider | None = None,
    vector_store: VectorStore | None = None,
    metadata_store: RagMetadataStore | None = None,
    transport: Any | None = None,
    now: str | None = None,
) -> list[IngestionReport]:
    names = _parse_collections(collections)
    owns_provider = embedding_provider is None
    provider = embedding_provider or build_embedding_provider(
        settings, transport=transport
    )
    store = vector_store or ChromaVectorStore(
        mode=settings.chroma_mode,
        persist_dir=settings.chroma_persist_dir,
        host=settings.chroma_host,
        port=settings.chroma_port,
    )
    owned_engine = None
    resolved_metadata = metadata_store
    if skip_metadata:
        resolved_metadata = None
    elif resolved_metadata is None:
        owned_engine = create_db_engine(settings.resolved_database_url())
        resolved_metadata = RagMetadataStore(owned_engine)
    try:
        reports: list[IngestionReport] = []
        for name in names:
            reports.append(
                ingest_collection(
                    name,
                    embedding_provider=provider,
                    vector_store=store,
                    metadata_store=resolved_metadata,
                    rebuild=force,
                    now=now,
                )
            )
        return reports
    finally:
        if owns_provider:
            provider.close()
        if owned_engine is not None:
            owned_engine.dispose()


def _error_payload(exc: Exception, settings: Settings | None) -> dict[str, Any]:
    if isinstance(exc, (EmbeddingError, RagError)):
        message = exc.message
        error_type = exc.error_type
        suggested_fix = exc.suggested_fix
    else:
        message = str(exc) or type(exc).__name__
        error_type = "rebuild_failed"
        suggested_fix = None
    if settings is not None:
        message = scrub_text(message, settings)
        if suggested_fix is not None:
            suggested_fix = scrub_text(suggested_fix, settings)
    payload: dict[str, Any] = {
        "ok": False,
        "error": {"error_type": error_type, "message": message},
    }
    if suggested_fix is not None:
        payload["error"]["suggested_fix"] = suggested_fix
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Rebuild ProcurePilot RAG collections (procurement_policy, product_catalog) "
            "in Chroma and MySQL metadata. Use --force after changing embedding model/dimension/corpus."
        )
    )
    parser.add_argument(
        "--collections",
        default="all",
        help="all | procurement_policy | product_catalog (comma-separated allowed)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="delete/recreate collections when embedding model/dimension/corpus version changes",
    )
    parser.add_argument(
        "--skip-metadata",
        action="store_true",
        help="debug/test only: skip writing MySQL documents/chunks metadata",
    )
    args = parser.parse_args(argv)

    settings: Settings | None = None
    try:
        settings = load_settings()
        reports = run_rebuild(
            settings,
            collections=args.collections,
            force=args.force,
            skip_metadata=args.skip_metadata,
        )
        print(
            json.dumps(
                {
                    "ok": True,
                    "collections": [report.model_dump() for report in reports],
                },
                ensure_ascii=False,
                sort_keys=True,
            )
        )
        return 0
    except Exception as exc:
        print(
            json.dumps(
                _error_payload(exc, settings), ensure_ascii=False, sort_keys=True
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
