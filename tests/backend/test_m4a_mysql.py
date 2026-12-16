from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from sqlalchemy import func, insert, inspect, select
from sqlalchemy.engine import Engine

from backend.agent.checkpoint import create_checkpointer
from backend.app.db import create_db_engine
from backend.app.models import Approval, AuditEvent, AuditLock, Run, Step
from backend.model.embedding import HashingEmbeddingProvider
from backend.rag.chunking import chunk_document
from backend.rag.corpus import POLICY_COLLECTION, PRODUCT_COLLECTION, load_policy_corpus
from backend.rag.ingestion import ingest_collections
from backend.rag.metadata import RagMetadataStore
from backend.rag.retrieval import RagRetriever
from backend.rag.vector_store import ChromaVectorStore

pytestmark = pytest.mark.mysql
ROOT = Path(__file__).resolve().parents[2]
NOW = "2026-12-16T00:00:00+00:00"


def _mysql_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip(
            "TEST_DATABASE_URL is not set; M4a MySQL integration tests require "
            "a disposable MySQL 8.4 database"
        )
    return url


def _alembic_config(url: str) -> AlembicConfig:
    config = AlembicConfig(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    return config


@pytest.fixture(scope="module")
def migrated_db() -> Iterator[str]:
    url = _mysql_url()
    config = _alembic_config(url)
    try:
        alembic_command.downgrade(config, "base")
    except Exception:
        pass
    alembic_command.upgrade(config, "head")
    yield url
    try:
        alembic_command.downgrade(config, "base")
    except Exception:
        pass


def test_m4a_alembic_fresh_and_0002_upgrade_downgrade() -> None:
    url = _mysql_url()
    config = _alembic_config(url)
    try:
        alembic_command.downgrade(config, "base")
    except Exception:
        pass

    # Fresh database: base -> head.
    alembic_command.upgrade(config, "head")
    engine = create_db_engine(url)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert {"runs", "steps", "approvals", "audit_events", "audit_lock"} <= tables
        assert {"documents", "chunks"} <= tables
        assert {
            "id",
            "collection",
            "source_id",
            "title",
            "version",
            "status",
            "effective_date",
            "effective_to",
            "corpus_version",
            "content_sha256",
            "embedding_provider",
            "embedding_model",
            "embedding_dimension",
            "created_at",
            "updated_at",
        } <= {col["name"] for col in inspector.get_columns("documents")}
        assert {
            "id",
            "collection",
            "chunk_id",
            "source_id",
            "version",
            "chunk_index",
            "text_sha256",
            "char_count",
            "created_at",
        } <= {col["name"] for col in inspector.get_columns("chunks")}
        document_uniques = inspector.get_unique_constraints("documents")
        assert any(
            set(item["column_names"]) == {"collection", "source_id"}
            for item in document_uniques
        )
        chunk_uniques = inspector.get_unique_constraints("chunks")
        assert any(
            set(item["column_names"]) == {"collection", "chunk_id"}
            for item in chunk_uniques
        )
        chunk_indexes = inspector.get_indexes("chunks")
        assert any(
            set(item["column_names"]) == {"collection", "source_id"}
            for item in chunk_indexes
        )
    finally:
        engine.dispose()

    # Existing 0002 schema -> upgrade to 0003 preserves data.
    alembic_command.downgrade(config, "base")
    alembic_command.upgrade(config, "0002_approval_card")
    engine = create_db_engine(url)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert "documents" not in tables and "chunks" not in tables
        approval_columns = {
            col["name"] for col in inspector.get_columns("approvals")
        }
        assert {"card_json", "jti_consumed_at"} <= approval_columns
        with engine.begin() as connection:
            connection.execute(
                insert(Run).values(
                    run_id="run-m4a-migration",
                    task="migration check",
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
                insert(Approval).values(
                    approval_id="approval-m4a-migration",
                    run_id="run-m4a-migration",
                    action="submit_order",
                    payload_hash="a" * 64,
                    quote_version=1,
                    amount_cents=100,
                    approver_id=None,
                    decision="pending",
                    jti=None,
                    reason=None,
                    card_json=None,
                    jti_consumed_at=None,
                    expires_at=1,
                    decided_at=None,
                    created_at=NOW,
                )
            )
    finally:
        engine.dispose()

    alembic_command.upgrade(config, "head")
    engine = create_db_engine(url)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert {"documents", "chunks"} <= tables
        with engine.connect() as connection:
            assert connection.execute(
                select(func.count()).select_from(Run).where(
                    Run.run_id == "run-m4a-migration"
                )
            ).scalar_one() == 1
            assert connection.execute(
                select(func.count()).select_from(Approval).where(
                    Approval.approval_id == "approval-m4a-migration"
                )
            ).scalar_one() == 1
    finally:
        engine.dispose()

    alembic_command.downgrade(config, "0002_approval_card")
    engine = create_db_engine(url)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert "documents" not in tables and "chunks" not in tables
        with engine.connect() as connection:
            assert connection.execute(
                select(func.count()).select_from(Run).where(
                    Run.run_id == "run-m4a-migration"
                )
            ).scalar_one() == 1
    finally:
        engine.dispose()
    alembic_command.upgrade(config, "head")


def _seed_runtime_rows(engine: Engine, suffix: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            insert(Run).values(
                run_id=f"run-m4a-{suffix}",
                task="rag metadata compatibility",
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
                step_id=f"step-m4a-{suffix}",
                run_id=f"run-m4a-{suffix}",
                step_no=1,
                node="observe",
                action="observe",
                status="ok",
                payload_json="{}",
                duration_ms=1,
                created_at=NOW,
            )
        )
        connection.execute(
            insert(AuditEvent).values(
                run_id=f"run-m4a-{suffix}",
                event_type="run_created",
                actor="employee",
                payload_hash=None,
                details_json="{}",
                prev_hash="0" * 64,
                hash="b" * 64,
                created_at=NOW,
            )
        )


def test_m4a_mysql_metadata_ingestion_and_checkpointer_audit_coexistence(
    migrated_db: str, tmp_path: Path
) -> None:
    engine = create_db_engine(migrated_db)
    try:
        store = RagMetadataStore(engine)
        store.clear_collection(POLICY_COLLECTION)
        store.clear_collection(PRODUCT_COLLECTION)
        _seed_runtime_rows(engine, "compat")

        handle = create_checkpointer(migrated_db)
        try:
            tables = set(inspect(engine).get_table_names())
            assert {
                "checkpoints",
                "checkpoint_blobs",
                "checkpoint_writes",
                "checkpoint_migrations",
                "documents",
                "chunks",
            } <= tables
        finally:
            handle.close()

        with engine.connect() as connection:
            audit_lock_before = connection.execute(
                select(AuditLock).where(AuditLock.id == 1)
            ).one()
            run_count_before = connection.execute(
                select(func.count()).select_from(Run)
            ).scalar_one()
            audit_count_before = connection.execute(
                select(func.count()).select_from(AuditEvent)
            ).scalar_one()
            step_count_before = connection.execute(
                select(func.count()).select_from(Step)
            ).scalar_one()

        corpus = load_policy_corpus()
        chunks = [chunk for doc in corpus.documents for chunk in chunk_document(doc)]
        summary = store.replace_collection(
            POLICY_COLLECTION,
            corpus.documents,
            chunks,
            embedding_provider="fake",
            embedding_model="hash-mysql",
            embedding_dimension=384,
            corpus_version=corpus.corpus_version,
            now=NOW,
        )
        assert summary.document_count == len(corpus.documents)
        assert len(store.list_documents(POLICY_COLLECTION)) == len(corpus.documents)
        assert len(store.list_chunks(POLICY_COLLECTION)) == len(corpus.documents)
        first = store.list_documents(POLICY_COLLECTION)[0]
        assert first["embedding_provider"] == "fake"
        assert first["embedding_model"] == "hash-mysql"
        assert first["embedding_dimension"] == 384
        assert first["corpus_version"] == "policy-v1"

        # Idempotent replace and clear only touch RAG tables.
        store.replace_collection(
            POLICY_COLLECTION,
            corpus.documents,
            chunks,
            embedding_provider="fake",
            embedding_model="hash-mysql",
            embedding_dimension=384,
            corpus_version=corpus.corpus_version,
            now="2026-12-16T04:00:00+00:00",
        )
        assert len(store.list_documents(POLICY_COLLECTION)) == len(corpus.documents)

        chroma_store = ChromaVectorStore(
            mode="persistent", persist_dir=str(tmp_path / "mysql-chroma")
        )
        provider = HashingEmbeddingProvider()
        reports = ingest_collections(
            embedding_provider=provider,
            vector_store=chroma_store,
            metadata_store=store,
            now=NOW,
        )
        assert {report.collection for report in reports} == {
            POLICY_COLLECTION,
            PRODUCT_COLLECTION,
        }
        for report in reports:
            assert chroma_store.count(report.collection) == report.chunk_count
            assert len(store.list_chunks(report.collection)) == report.chunk_count
            assert len(store.list_documents(report.collection)) == report.chunk_count
            assert all(
                row["embedding_model"] == "deterministic-hash-v1"
                and row["embedding_dimension"] == 384
                for row in store.list_documents(report.collection)
            )

        other = HashingEmbeddingProvider(dimension=128, model="deterministic-hash-v2")
        rebuilt = ingest_collections(
            embedding_provider=other,
            vector_store=chroma_store,
            metadata_store=store,
            rebuild=True,
            now="2026-12-16T05:00:00+00:00",
        )
        assert all(report.rebuilt for report in rebuilt)
        assert all(report.dimension == 128 for report in rebuilt)
        assert all(
            row["embedding_model"] == "deterministic-hash-v2"
            and row["embedding_dimension"] == 128
            for collection in (POLICY_COLLECTION, PRODUCT_COLLECTION)
            for row in store.list_documents(collection)
        )
        assert all(
            row["text_sha256"] and row["char_count"] > 0
            for collection in (POLICY_COLLECTION, PRODUCT_COLLECTION)
            for row in store.list_chunks(collection)
        )
        hits = RagRetriever(chroma_store, other).retrieve(
            POLICY_COLLECTION, "单笔预算上限超过 4000 怎么处理", top_k=1
        )
        assert hits[0].citation.source_id == "policy-v1-budget-cap"
        assert hits[0].citation.chunk_id == "policy-v1-budget-cap#chunk-0"

        store.clear_collection(POLICY_COLLECTION)
        assert store.list_documents(POLICY_COLLECTION) == []
        assert store.list_chunks(POLICY_COLLECTION) == []
        assert len(store.list_documents(PRODUCT_COLLECTION)) > 0

        with engine.connect() as connection:
            audit_lock_after = connection.execute(
                select(AuditLock).where(AuditLock.id == 1)
            ).one()
            assert audit_lock_after.updated_at == audit_lock_before.updated_at
            assert connection.execute(
                select(func.count()).select_from(Run)
            ).scalar_one() == run_count_before
            assert connection.execute(
                select(func.count()).select_from(Step)
            ).scalar_one() == step_count_before
            assert connection.execute(
                select(func.count()).select_from(AuditEvent)
            ).scalar_one() == audit_count_before
    finally:
        engine.dispose()
