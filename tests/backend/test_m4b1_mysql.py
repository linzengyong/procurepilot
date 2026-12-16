from __future__ import annotations

import os
import socket
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import redis as redis_package
import uvicorn
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, inspect, select, text

from backend.app.config import Settings
from backend.app.db import create_db_engine
from backend.app.factory import create_app
from backend.app.models import (
    AuditEvent,
    LlmUsageLedger,
    Run,
)
from backend.app.redis_client import InMemoryRateLimiter
from backend.app.usage_ledger import SqlAlchemyUsageLedger
from backend.gateway import UsageLedgerEntry, UsageLedgerError
from backend.model.fake import ScriptedModelProvider, proposal_response
from backend.rag.chunking import chunk_document
from backend.rag.corpus import POLICY_COLLECTION, load_policy_corpus
from backend.rag.metadata import RagMetadataStore
from fixture.app import create_app as create_fixture_app
from fixture.config import Settings as FixtureSettings
from tests.backend.helpers import (
    EMPLOYEE_HEADERS,
    FINANCE_HEADERS,
    MANAGER_HEADERS,
    TEST_ADMIN_TOKEN,
    TEST_APPROVAL_KEY,
    TEST_INVOICE,
    TEST_SHIPPING,
    error_type,
)

pytestmark = pytest.mark.mysql

ROOT = Path(__file__).resolve().parents[2]
NOW = "2026-12-16T00:00:00+00:00"
DEFAULT_PROPOSAL = {
    "merchant_id": "northshop",
    "sku": "NS-A1",
    "qty": 1,
    "rationale": "Aurora A1 is compliant and within budget",
}


class FixtureServer:
    def __init__(self, base_url: str, admin_headers: dict[str, str]) -> None:
        self.base_url = base_url
        self.admin_headers = admin_headers


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def _wait_for_healthz(base_url: str, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            response = httpx.get(f"{base_url}/healthz", timeout=1.0)
            if response.status_code == 200:
                return
        except httpx.HTTPError as exc:
            last_error = exc
        time.sleep(0.1)
    raise RuntimeError(f"fixture server did not become healthy: {last_error}")


def _mysql_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip(
            "TEST_DATABASE_URL is not set; M4b1 MySQL integration tests require "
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


@pytest.fixture(scope="module")
def real_fixture(tmp_path_factory: pytest.TempPathFactory) -> Iterator[FixtureServer]:
    database_url = os.environ.get("TEST_FIXTURE_DATABASE_URL", "").strip()
    if not database_url:
        db_path = tmp_path_factory.mktemp("fixture-m4b1") / "fixture.db"
        database_url = f"sqlite:///{db_path.as_posix()}"
    fixture_app = create_fixture_app(
        FixtureSettings(
            fixture_database_url=database_url,
            fixture_approval_secret=TEST_APPROVAL_KEY,
            fixture_dev_mode=False,
            fixture_admin_token=TEST_ADMIN_TOKEN,
        )
    )
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            fixture_app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    try:
        _wait_for_healthz(base_url)
        yield FixtureServer(base_url, {"X-Admin-Token": TEST_ADMIN_TOKEN})
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def _clear_backend_tables(url: str) -> None:
    engine = create_db_engine(url)
    try:
        with engine.begin() as connection:
            tables = set(inspect(connection).get_table_names())
            for table in ("audit_events", "approvals", "steps", "runs", "llm_usage_ledger"):
                if table in tables:
                    connection.execute(text(f"DELETE FROM {table}"))
            for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                if table in tables:
                    connection.execute(text(f"DELETE FROM {table}"))
    finally:
        engine.dispose()


def _reset_fixture(server: FixtureServer) -> None:
    response = httpx.post(
        f"{server.base_url}/_admin/reset",
        headers=server.admin_headers,
        timeout=10.0,
    )
    assert response.status_code == 200, response.text


def _flush_rate_keys(redis_url: str) -> None:
    if not redis_url:
        return
    client = redis_package.Redis.from_url(redis_url, decode_responses=True)
    try:
        keys = list(client.scan_iter(match="procurepilot:ratelimit:*"))
        if keys:
            client.delete(*keys)
    finally:
        client.close()


def _backend_settings(
    database_url: str,
    fixture_base_url: str,
    redis_url: str,
) -> Settings:
    return Settings(
        app_env="test",
        database_url=database_url,
        redis_url=redis_url or "redis://localhost:6379/15",
        fixture_base_url=fixture_base_url,
        fixture_admin_token=TEST_ADMIN_TOKEN,
        fixture_timeout_seconds=5.0,
        approval_signing_secret=TEST_APPROVAL_KEY,
        approval_timeout_seconds=600,
        rate_limit_window_seconds=60,
        rate_limit_create_run_max=10000,
        rate_limit_approval_max=10000,
        deepseek_api_key="",
        embedding_provider="fake",
        siliconflow_api_key="",
        dashscope_api_key="",
        chroma_mode="persistent",
        chroma_persist_dir=tempfile.mkdtemp(prefix="procurepilot-m4b1-chroma-"),
        automation_event_sink="null",
        automation_event_log="data/automation/test-m4b1-events.jsonl",
    )


def test_m4b1_migration_0003_to_0004_fresh_existing_and_downgrade() -> None:
    url = _mysql_url()
    config = _alembic_config(url)
    try:
        alembic_command.downgrade(config, "base")
    except Exception:
        pass

    # Fresh database base -> head includes ledger table.
    alembic_command.upgrade(config, "head")
    engine = create_db_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert {
            "runs",
            "steps",
            "approvals",
            "audit_events",
            "audit_lock",
            "documents",
            "chunks",
            "llm_usage_ledger",
        } <= tables
    finally:
        engine.dispose()

    # Existing 0003 database -> upgrade 0004 preserves run + RAG metadata.
    alembic_command.downgrade(config, "base")
    alembic_command.upgrade(config, "0003_rag_metadata")
    engine = create_db_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert {"documents", "chunks"} <= tables
        assert "llm_usage_ledger" not in tables
        with engine.begin() as connection:
            connection.execute(
                insert(Run).values(
                    run_id="run-m4b1-migration",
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
        metadata_store = RagMetadataStore(engine)
        corpus = load_policy_corpus()
        chunks = [chunk for doc in corpus.documents for chunk in chunk_document(doc)]
        metadata_store.replace_collection(
            POLICY_COLLECTION,
            corpus.documents,
            chunks,
            embedding_provider="fake",
            embedding_model="deterministic-hash-v1",
            embedding_dimension=384,
            corpus_version=corpus.corpus_version,
            now=NOW,
        )
    finally:
        engine.dispose()

    alembic_command.upgrade(config, "head")
    engine = create_db_engine(url)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert "llm_usage_ledger" in tables
        columns = {col["name"] for col in inspector.get_columns("llm_usage_ledger")}
        assert {
            "id",
            "call_id",
            "run_id",
            "request_id",
            "actor",
            "tier",
            "purpose",
            "provider",
            "requested_model",
            "requested_thinking",
            "response_model",
            "thinking",
            "status",
            "error_type",
            "retryable",
            "attempts",
            "retries",
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
            "estimated_cost_cny",
            "latency_ms",
            "created_at",
            "read_only",
        } <= columns
        unique_constraints = inspector.get_unique_constraints("llm_usage_ledger")
        assert any(
            set(item["column_names"]) == {"call_id"} for item in unique_constraints
        )
        indexes = inspector.get_indexes("llm_usage_ledger")
        index_columns = [set(item["column_names"]) for item in indexes]
        assert {"run_id"} in index_columns
        assert {"request_id"} in index_columns
        with engine.connect() as connection:
            assert connection.execute(
                select(func.count()).select_from(Run).where(
                    Run.run_id == "run-m4b1-migration"
                )
            ).scalar_one() == 1
        store = RagMetadataStore(engine)
        assert len(store.list_documents(POLICY_COLLECTION)) == len(corpus.documents)
        assert len(store.list_chunks(POLICY_COLLECTION)) == len(chunks)
    finally:
        engine.dispose()

    alembic_command.downgrade(config, "0003_rag_metadata")
    engine = create_db_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert "llm_usage_ledger" not in tables
        assert {"documents", "chunks"} <= tables
        with engine.connect() as connection:
            assert connection.execute(
                select(func.count()).select_from(Run).where(
                    Run.run_id == "run-m4b1-migration"
                )
            ).scalar_one() == 1
            assert connection.execute(
                text("SELECT COUNT(*) FROM documents")
            ).scalar_one() == len(corpus.documents)
    finally:
        engine.dispose()
    alembic_command.upgrade(config, "head")


def test_m4b1_mysql_usage_ledger_record_totals_indexes_uniqueness_and_rag_coexistence(
    migrated_db: str,
) -> None:
    engine = create_db_engine(migrated_db)
    try:
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM llm_usage_ledger"))
        ledger = SqlAlchemyUsageLedger(engine=engine)
        ok_entry = UsageLedgerEntry(
            call_id="llm_mysql_1",
            run_id="run-mysql-ledger",
            request_id=None,
            actor="demo:employee",
            tier="fast",
            purpose="procurement_plan",
            provider="scripted",
            requested_model="deepseek-flash",
            requested_thinking="disabled",
            response_model="deepseek-flash",
            thinking="disabled",
            status="ok",
            error_type=None,
            retryable=False,
            attempts=2,
            retries=1,
            prompt_tokens=120,
            completion_tokens=40,
            total_tokens=160,
            estimated_cost_cny=0.0234,
            latency_ms=17,
            created_at=NOW,
        )
        error_entry = UsageLedgerEntry(
            call_id="llm_mysql_2",
            run_id="run-mysql-ledger",
            request_id="rag_req_mysql",
            actor="demo:employee",
            tier="fast",
            purpose="policy_rag_answer",
            provider="deepseek",
            requested_model="deepseek-flash",
            requested_thinking="disabled",
            status="error",
            error_type="model_timeout",
            retryable=True,
            attempts=3,
            retries=2,
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            estimated_cost_cny=None,
            latency_ms=55,
            created_at=NOW,
            read_only=True,
        )
        ledger.record(ok_entry)
        ledger.record(error_entry)
        totals = ledger.totals_for_run("run-mysql-ledger")
        assert totals == {
            "calls": 2,
            "total_tokens": 160,
            "prompt_tokens": 120,
            "completion_tokens": 40,
            "cost_cny": 0.0234,
            "cost_unknown_calls": 1,
        }
        rows = ledger.list_for_run("run-mysql-ledger")
        assert [row.call_id for row in rows] == ["llm_mysql_1", "llm_mysql_2"]
        assert rows[0].attempts == 2 and rows[0].retries == 1
        assert rows[0].request_id is None
        assert rows[1].request_id == "rag_req_mysql"
        assert rows[1].error_type == "model_timeout"
        with pytest.raises(UsageLedgerError):
            ledger.record(ok_entry)
        with engine.connect() as connection:
            stored = connection.execute(
                select(func.count()).select_from(LlmUsageLedger)
            ).scalar_one()
            assert stored == 2

        # RAG documents/chunks metadata coexist with ledger rows and are untouched.
        store = RagMetadataStore(engine)
        corpus = load_policy_corpus()
        chunks = [chunk for doc in corpus.documents for chunk in chunk_document(doc)]
        store.replace_collection(
            POLICY_COLLECTION,
            corpus.documents,
            chunks,
            embedding_provider="fake",
            embedding_model="deterministic-hash-v1",
            embedding_dimension=384,
            corpus_version=corpus.corpus_version,
            now=NOW,
        )
        ledger.record(
            UsageLedgerEntry(
                call_id="llm_mysql_3",
                run_id="run-mysql-ledger",
                request_id="rag_req_mysql_3",
                actor="demo:finance",
                tier="strong",
                purpose="policy_rag_answer",
                provider="deepseek",
                requested_model="deepseek-flash",
                requested_thinking="enabled",
                status="ok",
                attempts=1,
                retries=0,
                prompt_tokens=10,
                completion_tokens=5,
                total_tokens=15,
                estimated_cost_cny=0.001,
                latency_ms=9,
                created_at=NOW,
                read_only=True,
            )
        )
        assert len(store.list_documents(POLICY_COLLECTION)) == len(corpus.documents)
        assert len(store.list_chunks(POLICY_COLLECTION)) == len(chunks)
        assert len(ledger.list_for_run("run-mysql-ledger")) == 3
        store.clear_collection(POLICY_COLLECTION)
        assert store.list_documents(POLICY_COLLECTION) == []
        assert len(ledger.list_for_run("run-mysql-ledger")) == 3
    finally:
        engine.dispose()


def test_m4b1_mysql_runtime_gateway_ledger_policy_citations_and_order_chain(
    migrated_db: str,
    real_fixture: FixtureServer,
) -> None:
    _clear_backend_tables(migrated_db)
    _reset_fixture(real_fixture)
    redis_url = os.environ.get("TEST_REDIS_URL", "").strip()
    _flush_rate_keys(redis_url)
    settings = _backend_settings(migrated_db, real_fixture.base_url, redis_url)
    provider = ScriptedModelProvider([proposal_response(DEFAULT_PROPOSAL)])
    kwargs: dict[str, Any] = {"model_provider": provider}
    if not redis_url:
        kwargs["rate_limiter"] = InMemoryRateLimiter(window_seconds=60)
    app = create_app(settings, **kwargs)
    with TestClient(app) as client:
        response = client.post(
            "/api/agent/runs",
            json={
                "task": "给新同事采购一台 3000-4000 元的安卓手机",
                "shipping": dict(TEST_SHIPPING),
                "invoice": dict(TEST_INVOICE),
            },
            headers=EMPLOYEE_HEADERS,
        )
        assert response.status_code == 200, response.text
        result = response.json()
        run_id = result["run_id"]
        approval_id = result["approval_id"]
        assert result["task_state"] == "awaiting_approval"
        assert result["policy_citations"]
        assert result["recommendation"]["policy_citations"] == result["policy_citations"]
        detail = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS)
        assert detail.status_code == 200
        assert detail.json()["policy_citations"] == result["policy_citations"]
        plan_step = next(
            step
            for step in result["steps"]
            if step["node"] == "plan" and step["action"] == "model_plan"
        )
        gateway = plan_step["payload"]["gateway"]
        assert gateway["tier"] == "fast"
        assert gateway["purpose"] == "procurement_plan"
        ledger_rows = app.state.usage_ledger.list_for_run(run_id)
        assert len(ledger_rows) == 1
        row = ledger_rows[0]
        assert row.call_id == gateway["ledger_call_id"]
        assert row.run_id == run_id
        assert row.actor == "demo:employee"
        assert row.purpose == "procurement_plan"
        assert row.tier == "fast"
        assert row.status == "ok"
        assert row.attempts == 1 and row.retries == 0
        assert row.prompt_tokens == 120 and row.completion_tokens == 40
        assert row.total_tokens == 160
        with app.state.session_factory() as session:
            db_rows = session.scalars(select(LlmUsageLedger)).all()
            assert len(db_rows) == 1
            assert db_rows[0].call_id == gateway["ledger_call_id"]
            audit_types = [
                audit_row.event_type
                for audit_row in session.scalars(
                    select(AuditEvent)
                    .where(AuditEvent.run_id == run_id)
                    .order_by(AuditEvent.id.asc())
                ).all()
            ]
            assert "policy_retrieved" in audit_types
            assert "approval_requested" in audit_types
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]
        with app.state.session_factory() as session:
            docs = session.execute(
                text("SELECT COUNT(*) FROM documents WHERE collection = :collection"),
                {"collection": POLICY_COLLECTION},
            ).scalar_one()
            chunks_count = session.execute(
                text("SELECT COUNT(*) FROM chunks WHERE collection = :collection"),
                {"collection": POLICY_COLLECTION},
            ).scalar_one()
            assert int(docs) == 12
            assert int(chunks_count) == 12

        approve = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert approve.status_code == 200, approve.text
        approved = approve.json()
        assert approved["task_state"] == "awaiting_payment"
        assert approved["order"]["expected_total"] == "3299.00"
        orders = httpx.get(
            f"{real_fixture.base_url}/api/audit",
            params={"event_type": "order_created"},
            timeout=5.0,
        )
        assert orders.status_code == 200
        assert len(orders.json()["items"]) == 1
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]
        fixture_verify = httpx.get(
            f"{real_fixture.base_url}/api/audit/verify", timeout=5.0
        )
        assert fixture_verify.json()["valid"] is True

        with app.state.session_factory() as session:
            docs = session.execute(
                text("SELECT COUNT(*) FROM documents WHERE collection = :collection"),
                {"collection": POLICY_COLLECTION},
            ).scalar_one()
            chunks_count = session.execute(
                text("SELECT COUNT(*) FROM chunks WHERE collection = :collection"),
                {"collection": POLICY_COLLECTION},
            ).scalar_one()
            assert int(docs) == 12 and int(chunks_count) == 12
            ledger_count = session.execute(
                select(func.count()).select_from(LlmUsageLedger)
            ).scalar_one()
            assert int(ledger_count) == 1
        # Entry mutation / ledger failure paths remain structured.
        invalid = client.post(
            "/api/rag/policy/query",
            json={"question": "   "},
            headers=EMPLOYEE_HEADERS,
        )
        assert invalid.status_code == 422
        assert error_type(invalid) == "validation_error"
    _clear_backend_tables(migrated_db)
    _flush_rate_keys(redis_url)
    # Keep documents/chunks intact after clearing core tables (coexistence invariant).
    engine = create_db_engine(migrated_db)
    try:
        with engine.connect() as connection:
            assert connection.execute(
                text("SELECT COUNT(*) FROM documents WHERE collection = :collection"),
                {"collection": POLICY_COLLECTION},
            ).scalar_one() == 12
    finally:
        engine.dispose()
