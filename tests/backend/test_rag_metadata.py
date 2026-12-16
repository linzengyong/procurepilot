from __future__ import annotations

import hashlib
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.engine import Engine

from backend.app.db import create_db_engine
from backend.app.models import AuditEvent, AuditLock, Base, Run, Step
from backend.rag.chunking import chunk_document
from backend.rag.corpus import POLICY_COLLECTION, PRODUCT_COLLECTION, load_policy_corpus
from backend.rag.errors import RagError, RagValidationError
from backend.rag.metadata import RagMetadataStore

NOW = "2026-12-16T00:00:00+00:00"


def _engine(tmp_path: Path) -> Engine:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'metadata.db').as_posix()}")
    Base.metadata.create_all(engine)
    return engine


def _seed_audit_and_runs(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            insert(AuditEvent).values(
                run_id="run-audit-1",
                event_type="run_created",
                actor="employee",
                payload_hash=None,
                details_json="{}",
                prev_hash="0" * 64,
                hash="a" * 64,
                created_at=NOW,
            )
        )
        connection.execute(
            insert(AuditLock).values(id=1, updated_at=NOW)
        )
        connection.execute(
            insert(Run).values(
                run_id="run-1",
                task="task",
                task_state="planning",
                run_status="running",
                stop_reason=None,
                policy_version="v1",
                seed_version="v1",
                budget_json="{}",
                result_json=None,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        connection.execute(
            insert(Step).values(
                step_id="step-1",
                run_id="run-1",
                step_no=1,
                node="observe",
                action="observe",
                status="ok",
                payload_json="{}",
                duration_ms=1,
                created_at=NOW,
            )
        )


def test_metadata_store_replace_list_clear_is_idempotent_and_isolated(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    _seed_audit_and_runs(engine)
    store = RagMetadataStore(engine)
    corpus = load_policy_corpus()
    chunks = [chunk for doc in corpus.documents for chunk in chunk_document(doc)]
    summary = store.replace_collection(
        POLICY_COLLECTION,
        corpus.documents,
        chunks,
        embedding_provider="fake",
        embedding_model="hash-test",
        embedding_dimension=384,
        corpus_version=corpus.corpus_version,
        now=NOW,
    )
    assert summary.document_count == len(corpus.documents)
    assert summary.chunk_count == len(chunks)
    assert summary.embedding_provider == "fake"
    assert summary.embedding_dimension == 384

    documents = store.list_documents(POLICY_COLLECTION)
    stored_chunks = store.list_chunks(POLICY_COLLECTION)
    assert len(documents) == len(corpus.documents)
    assert len(stored_chunks) == len(chunks)
    by_source = {row["source_id"]: row for row in documents}
    assert by_source["policy-v1-budget-cap"]["corpus_version"] == "policy-v1"
    assert by_source["policy-v1-budget-cap"]["embedding_provider"] == "fake"
    assert by_source["policy-v1-budget-cap"]["embedding_model"] == "hash-test"
    assert by_source["policy-v1-budget-cap"]["embedding_dimension"] == 384
    assert by_source["policy-v1-budget-cap"]["status"] == "active"
    assert by_source["policy-v1-budget-cap"]["effective_to"] is None
    expected_hash = hashlib.sha256(
        next(
            doc.text
            for doc in corpus.documents
            if doc.source_id == "policy-v1-budget-cap"
        ).encode("utf-8")
    ).hexdigest()
    assert by_source["policy-v1-budget-cap"]["content_sha256"] == expected_hash
    first_chunk = stored_chunks[0]
    source_chunk = next(
        chunk for chunk in chunks if chunk.chunk_id == first_chunk["chunk_id"]
    )
    assert first_chunk["text_sha256"] == hashlib.sha256(
        source_chunk.text.encode("utf-8")
    ).hexdigest()
    assert first_chunk["char_count"] == len(source_chunk.text)
    assert first_chunk["created_at"] == NOW

    # Idempotent replace: same counts, no duplicate constraint failure.
    store.replace_collection(
        POLICY_COLLECTION,
        corpus.documents,
        chunks,
        embedding_provider="fake",
        embedding_model="hash-test",
        embedding_dimension=384,
        corpus_version=corpus.corpus_version,
        now="2026-12-16T01:00:00+00:00",
    )
    assert len(store.list_documents(POLICY_COLLECTION)) == len(corpus.documents)
    assert len(store.list_chunks(POLICY_COLLECTION)) == len(chunks)
    assert store.list_documents(POLICY_COLLECTION)[0]["updated_at"] == "2026-12-16T01:00:00+00:00"

    # Another collection is untouched by clear_collection.
    store.replace_collection(
        PRODUCT_COLLECTION,
        corpus.documents[:1],
        chunk_document(corpus.documents[0]),
        embedding_provider="fake",
        embedding_model="hash-test",
        embedding_dimension=384,
        corpus_version="catalog-test",
        now=NOW,
    )
    store.clear_collection(POLICY_COLLECTION)
    assert store.list_documents(POLICY_COLLECTION) == []
    assert store.list_chunks(POLICY_COLLECTION) == []
    assert len(store.list_documents(PRODUCT_COLLECTION)) == 1

    with engine.connect() as connection:
        assert connection.execute(select(func.count()).select_from(AuditEvent)).scalar_one() == 1
        assert connection.execute(select(func.count()).select_from(Run)).scalar_one() == 1
        assert connection.execute(select(func.count()).select_from(Step)).scalar_one() == 1
        lock = connection.execute(select(AuditLock)).one()
        assert lock.updated_at == NOW


def test_metadata_store_validation_failures_leave_existing_data_intact(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    store = RagMetadataStore(engine)
    corpus = load_policy_corpus()
    doc = corpus.documents[0]
    chunk = chunk_document(doc)[0]
    store.replace_collection(
        POLICY_COLLECTION,
        [doc],
        [chunk],
        embedding_provider="fake",
        embedding_model="hash-test",
        embedding_dimension=384,
        corpus_version="policy-v1",
        now=NOW,
    )

    duplicate_documents: list[dict[str, Any]] = [
        doc.model_dump(),
        doc.model_dump(),
    ]
    with pytest.raises(RagValidationError, match="duplicate document"):
        store.replace_collection(
            POLICY_COLLECTION,
            duplicate_documents,
            [chunk],
            embedding_provider="fake",
            embedding_model="hash-test",
            embedding_dimension=384,
            corpus_version="policy-v1",
        )
    unknown_chunk = {
        "chunk_id": "unknown#chunk-0",
        "source_id": "missing-source",
        "version": "v1",
        "chunk_index": 0,
        "text": "text",
    }
    with pytest.raises(RagValidationError, match="unknown document"):
        store.replace_collection(
            POLICY_COLLECTION,
            [doc],
            [unknown_chunk],
            embedding_provider="fake",
            embedding_model="hash-test",
            embedding_dimension=384,
            corpus_version="policy-v1",
        )
    with pytest.raises(RagValidationError):
        store.replace_collection(
            POLICY_COLLECTION,
            [doc],
            [chunk],
            embedding_provider="fake",
            embedding_model="hash-test",
            embedding_dimension=0,
            corpus_version="policy-v1",
        )
    base_chunk = asdict(chunk)
    with pytest.raises(RagValidationError, match="duplicate chunk_id"):
        store.replace_collection(
            POLICY_COLLECTION,
            [doc],
            [
                {**base_chunk, "chunk_id": "dup", "chunk_index": 0},
                {**base_chunk, "chunk_id": "dup", "chunk_index": 1},
            ],
            embedding_provider="fake",
            embedding_model="hash-test",
            embedding_dimension=384,
            corpus_version="policy-v1",
        )
    assert len(store.list_documents(POLICY_COLLECTION)) == 1
    assert len(store.list_chunks(POLICY_COLLECTION)) == 1
    with pytest.raises(RagValidationError):
        store.list_documents("")
    with pytest.raises(RagValidationError):
        store.clear_collection("  ")


def test_metadata_store_wraps_db_errors_safely(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'empty.db').as_posix()}")
    # Tables intentionally not created.
    store = RagMetadataStore(engine)
    with pytest.raises(RagError) as exc_info:
        store.list_documents(POLICY_COLLECTION)
    assert exc_info.value.error_type == "rag_metadata_store_error"
    with pytest.raises(RagError) as exc_info:
        store.clear_collection(POLICY_COLLECTION)
    assert exc_info.value.error_type == "rag_metadata_store_error"
    assert "failed to clear RAG metadata" in exc_info.value.message
