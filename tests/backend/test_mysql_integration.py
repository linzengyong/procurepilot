from __future__ import annotations

import os
import socket
import tempfile
import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest
import redis as redis_package
import uvicorn
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from sqlalchemy.engine import Engine

from backend.app.audit import verify_audit_chain
from backend.app.config import Settings
from backend.app.db import create_db_engine
from backend.app.factory import create_app
from backend.app.fixture_client import FixtureClient
from backend.app.models import Approval, AuditEvent, Run, Step
from backend.app.redis_client import InMemoryRateLimiter, RedisRateLimiter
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
    run_body,
)

pytestmark = pytest.mark.mysql

ROOT = Path(__file__).resolve().parents[2]


class FixtureServer:
    def __init__(self, base_url: str, admin_headers: dict[str, str]) -> None:
        self.base_url = base_url
        self.admin_headers = admin_headers


class CrashOnceFixtureClient:
    """Delegates to the real FixtureClient, but crashes once before create_order."""

    def __init__(self, inner: FixtureClient) -> None:
        self.inner = inner
        self.fail_next_create_order = True

    def healthz(self) -> bool:
        return self.inner.healthz()

    def create_draft(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.inner.create_draft(payload)

    def get_draft(self, draft_id: str) -> dict[str, Any]:
        return self.inner.get_draft(draft_id)

    def reconfirm_draft(self, draft_id: str) -> dict[str, Any]:
        return self.inner.reconfirm_draft(draft_id)

    def create_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.fail_next_create_order:
            self.fail_next_create_order = False
            raise RuntimeError("simulated crash before fixture submit")
        return self.inner.create_order(payload)

    def get_order(self, order_id: str) -> dict[str, Any]:
        return self.inner.get_order(order_id)

    def get_order_by_idempotency_key(
        self, idempotency_key: str, merchant_id: str | None = None
    ) -> dict[str, Any]:
        return self.inner.get_order_by_idempotency_key(idempotency_key, merchant_id)

    def close(self) -> None:
        self.inner.close()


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


@pytest.fixture(scope="module")
def real_fixture(tmp_path_factory: pytest.TempPathFactory) -> Iterator[FixtureServer]:
    database_url = os.environ.get("TEST_FIXTURE_DATABASE_URL", "").strip()
    if not database_url:
        db_path = tmp_path_factory.mktemp("fixture") / "fixture.db"
        database_url = f"sqlite:///{db_path.as_posix()}"
    fixture_settings = FixtureSettings(
        fixture_database_url=database_url,
        fixture_approval_secret=TEST_APPROVAL_KEY,
        fixture_dev_mode=False,
        fixture_admin_token=TEST_ADMIN_TOKEN,
    )
    fixture_app = create_fixture_app(fixture_settings)
    port = _free_port()
    config = uvicorn.Config(
        fixture_app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    try:
        _wait_for_healthz(base_url)
        yield FixtureServer(base_url, {"X-Admin-Token": TEST_ADMIN_TOKEN})
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def _mysql_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip(
            "TEST_DATABASE_URL is not set; backend MySQL integration tests require "
            "a disposable MySQL 8.4 database"
        )
    return url


@pytest.fixture(scope="module")
def migrated_db() -> Iterator[str]:
    url = _mysql_url()
    config = AlembicConfig(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    alembic_command.upgrade(config, "head")
    yield url
    alembic_command.downgrade(config, "base")


def _clear_backend_tables(url: str) -> None:
    engine = create_db_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM audit_events"))
            connection.execute(text("DELETE FROM approvals"))
            connection.execute(text("DELETE FROM steps"))
            connection.execute(text("DELETE FROM runs"))
            tables = set(inspect(connection).get_table_names())
            if "llm_usage_ledger" in tables:
                connection.execute(text("DELETE FROM llm_usage_ledger"))
    finally:
        engine.dispose()


def _reset_fixture(server: FixtureServer) -> None:
    response = httpx.post(
        f"{server.base_url}/_admin/reset",
        headers=server.admin_headers,
        timeout=10.0,
    )
    assert response.status_code == 200, response.text


def _set_chaos(server: FixtureServer, scenarios: list[str]) -> None:
    response = httpx.post(
        f"{server.base_url}/_chaos",
        json={"scenarios": scenarios},
        headers=server.admin_headers,
        timeout=5.0,
    )
    assert response.status_code == 200, response.text


def _fixture_audit_items(server: FixtureServer, **params: Any) -> list[dict[str, Any]]:
    response = httpx.get(
        f"{server.base_url}/api/audit",
        params=params,
        timeout=5.0,
    )
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]
    return items


def _flush_rate_keys(redis_url: str, prefix: str = "procurepilot:ratelimit:") -> None:
    client = redis_package.Redis.from_url(redis_url, decode_responses=True)
    try:
        for key in client.scan_iter(f"{prefix}*"):
            client.delete(key)
    finally:
        client.close()


def _backend_settings(
    database_url: str,
    fixture_base_url: str,
    redis_url: str,
    **overrides: Any,
) -> Settings:
    values: dict[str, Any] = {
        "app_env": "test",
        "database_url": database_url,
        "redis_url": redis_url or "redis://localhost:6379/15",
        "fixture_base_url": fixture_base_url,
        "fixture_admin_token": TEST_ADMIN_TOKEN,
        "fixture_timeout_seconds": 5.0,
        "approval_signing_secret": TEST_APPROVAL_KEY,
        "approval_timeout_seconds": 600,
        "rate_limit_window_seconds": 60,
        "rate_limit_create_run_max": 10000,
        "rate_limit_approval_max": 10000,
        "deepseek_api_key": "",
        "embedding_provider": "fake",
        "siliconflow_api_key": "",
        "dashscope_api_key": "",
        "chroma_mode": "persistent",
        "chroma_persist_dir": tempfile.mkdtemp(prefix="procurepilot-mysql-chroma-"),
        "automation_event_sink": "null",
        "automation_event_log": "data/automation/test-events.jsonl",
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def backend_client(
    migrated_db: str,
    real_fixture: FixtureServer,
) -> Iterator[tuple[TestClient, FastAPI, FixtureServer]]:
    _clear_backend_tables(migrated_db)
    _reset_fixture(real_fixture)
    redis_url = os.environ.get("TEST_REDIS_URL", "").strip()
    settings = _backend_settings(
        migrated_db,
        real_fixture.base_url,
        redis_url,
    )
    if redis_url:
        _flush_rate_keys(redis_url)
        app = create_app(settings)
    else:
        app = create_app(settings, rate_limiter=InMemoryRateLimiter(window_seconds=60))
    try:
        with TestClient(app) as client:
            yield client, app, real_fixture
    finally:
        _clear_backend_tables(migrated_db)


def _create_run(
    client: TestClient,
    *,
    headers: dict[str, str] | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    response = client.post(
        "/api/runs",
        json=run_body(**overrides),
        headers=headers if headers is not None else EMPLOYEE_HEADERS,
    )
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def _backend_audit_types(app: FastAPI, run_id: str) -> list[str]:
    with app.state.session_factory() as session:
        rows = session.scalars(
            select(AuditEvent).where(AuditEvent.run_id == run_id).order_by(AuditEvent.id.asc())
        ).all()
        return [row.event_type for row in rows]


def _all_backend_table_text(app: FastAPI) -> str:
    from backend.app.models import Base

    chunks: list[str] = []
    with app.state.session_factory() as session:
        for table in Base.metadata.sorted_tables:
            rows = session.execute(select(table)).mappings().all()
            for row in rows:
                chunks.append(" ".join(str(value) for value in row.values()))
    return "\n".join(chunks)


def test_mysql_alembic_upgrade_head_creates_expected_tables(migrated_db: str) -> None:
    config = AlembicConfig(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", migrated_db)
    alembic_command.downgrade(config, "base")
    try:
        alembic_command.upgrade(config, "head")
        engine: Engine = create_db_engine(migrated_db)
        try:
            inspector = inspect(engine)
            tables = set(inspector.get_table_names())
            assert {
                "runs",
                "steps",
                "approvals",
                "audit_events",
                "audit_lock",
                "alembic_version",
            } <= tables
            expected_columns = {
                "runs": {
                    "run_id",
                    "task",
                    "task_state",
                    "run_status",
                    "stop_reason",
                    "policy_version",
                    "seed_version",
                    "budget_json",
                    "result_json",
                    "created_at",
                    "updated_at",
                },
                "steps": {
                    "step_id",
                    "run_id",
                    "step_no",
                    "node",
                    "action",
                    "status",
                    "payload_json",
                    "duration_ms",
                    "created_at",
                },
                "approvals": {
                    "approval_id",
                    "run_id",
                    "action",
                    "payload_hash",
                    "quote_version",
                    "amount_cents",
                    "approver_id",
                    "decision",
                    "jti",
                    "reason",
                    "expires_at",
                    "decided_at",
                    "created_at",
                },
                "audit_events": {
                    "id",
                    "run_id",
                    "event_type",
                    "actor",
                    "payload_hash",
                    "details_json",
                    "prev_hash",
                    "hash",
                    "created_at",
                },
                "audit_lock": {"id", "updated_at"},
            }
            for table_name, columns in expected_columns.items():
                actual = {column["name"] for column in inspector.get_columns(table_name)}
                assert columns <= actual, f"{table_name}: {columns - actual}"
            step_uniques = inspector.get_unique_constraints("steps")
            assert any(
                set(constraint["column_names"]) == {"run_id", "step_no"}
                for constraint in step_uniques
            )
            with engine.connect() as connection:
                lock_id = connection.execute(
                    text("SELECT id FROM audit_lock WHERE id = 1")
                ).scalar_one()
                assert lock_id == 1
        finally:
            engine.dispose()
    finally:
        alembic_command.upgrade(config, "head")


def test_mysql_happy_path_e2e(
    backend_client: tuple[TestClient, FastAPI, FixtureServer],
) -> None:
    client, app, server = backend_client
    created = _create_run(client, sku="NS-A1")
    run_id = created["run_id"]
    approval_id = created["approval_id"]
    assert created["task_state"] == "awaiting_approval"
    assert created["run_status"] == "paused"
    assert created["draft"]["merchant_id"] == "northshop"
    assert created["draft"]["sku"] == "NS-A1"
    assert created["draft"]["expected_total"] == "3299.00"
    assert created["approval"]["amount"] == "3299.00"
    assert created["approval"]["decision"] == "pending"

    approve_response = client.post(
        f"/api/approvals/{approval_id}/approve",
        headers=MANAGER_HEADERS,
        json={"approver_id": "employee"},
    )
    assert approve_response.status_code == 200, approve_response.text
    approved = approve_response.json()
    assert approved["run_id"] == run_id
    assert approved["task_state"] == "awaiting_payment"
    assert approved["run_status"] == "paused"
    assert approved["stop_reason"] == "awaiting_payment"
    assert approved["approval_decision"] == "approved"
    assert approved["approver_id"] == "manager"
    assert approved["order"]["order_id"].startswith("order_")
    assert approved["order"]["status"] == "awaiting_payment"
    assert approved["order"]["expected_total"] == "3299.00"
    assert approved["order"]["idempotency_key"] == created["draft"]["idempotency_key"]
    assert "approval_token" not in approve_response.text

    fixture_verify = httpx.get(f"{server.base_url}/api/audit/verify", timeout=5.0)
    assert fixture_verify.status_code == 200
    assert fixture_verify.json()["valid"] is True
    order_created = _fixture_audit_items(server, event_type="order_created")
    assert len(order_created) == 1
    assert order_created[0]["order_id"] == approved["order"]["order_id"]
    assert order_created[0]["idempotency_key"] == created["draft"]["idempotency_key"]
    assert len(_fixture_audit_items(server, event_type="draft_created")) == 1
    assert len(_fixture_audit_items(server, event_type="reconcile_query")) >= 1

    with app.state.session_factory() as session:
        run = session.get(Run, run_id)
        approval = session.scalars(
            select(Approval).where(Approval.approval_id == approval_id)
        ).one()
        assert run is not None and approval is not None
        assert run.task_state == "awaiting_payment"
        assert run.run_status == "paused"
        assert run.stop_reason == "awaiting_payment"
        assert approval.decision == "approved"
        assert approval.approver_id == "manager"
        assert approval.jti is not None and approval.jti.startswith("jti_")
        assert approval.decided_at is not None
        assert not any("token" in column.name for column in Approval.__table__.columns)
        steps = session.scalars(
            select(Step).where(Step.run_id == run_id).order_by(Step.step_no.asc())
        ).all()
        actions = {(step.action, step.status) for step in steps}
        assert ("plan_draft", "ok") in actions
        assert ("create_draft", "ok") in actions
        assert ("request_approval", "pending") in actions
        assert ("approve", "ok") in actions
        assert ("submit_order", "ok") in actions
        assert ("verify_order", "ok") in actions
        assert verify_audit_chain(session)["valid"] is True

    event_types = _backend_audit_types(app, run_id)
    for required in (
        "run_created",
        "draft_created",
        "approval_requested",
        "approval_approved",
        "order_submitted",
        "order_verified",
    ):
        assert required in event_types

    detail_response = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS)
    assert detail_response.status_code == 200
    detail = detail_response.json()
    assert detail["run"]["task_state"] == "awaiting_payment"
    assert detail["approval"]["approval_id"] == approval_id
    assert detail["approval"]["decision"] == "approved"
    assert detail["order"]["order_id"] == approved["order"]["order_id"]
    assert "approval_token" not in detail_response.text
    assert "approval_token" not in detail_response.text

    all_text = _all_backend_table_text(app)
    assert TEST_APPROVAL_KEY not in all_text
    assert "eyJ" not in all_text  # no base64url token payload persisted
    for raw_pii in (
        TEST_SHIPPING["phone"],
        TEST_SHIPPING["address"],
        TEST_SHIPPING["recipient"],
        TEST_INVOICE["title"],
    ):
        assert raw_pii not in all_text
    assert "138****1234" in all_text
    assert "张*" in all_text


def test_mysql_crash_before_submit_replay_recovers_with_real_fixture(
    migrated_db: str,
    real_fixture: FixtureServer,
) -> None:
    _clear_backend_tables(migrated_db)
    _reset_fixture(real_fixture)
    redis_url = os.environ.get("TEST_REDIS_URL", "").strip()
    settings = _backend_settings(migrated_db, real_fixture.base_url, redis_url)
    inner = FixtureClient(
        real_fixture.base_url,
        admin_token=TEST_ADMIN_TOKEN,
        timeout=5.0,
    )
    wrapper = CrashOnceFixtureClient(inner)
    app = create_app(
        settings,
        fixture_client=wrapper,
        rate_limiter=InMemoryRateLimiter(window_seconds=60),
    )
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            created = _create_run(client)
            run_id = created["run_id"]
            approval_id = created["approval_id"]
            crashed = client.post(
                f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
            )
            assert crashed.status_code == 500
            assert error_type(crashed) == "internal_error"
            assert _fixture_audit_items(real_fixture, event_type="order_created") == []
            with app.state.session_factory() as session:
                run = session.get(Run, run_id)
                approval = session.scalars(
                    select(Approval).where(Approval.approval_id == approval_id)
                ).one()
                assert run is not None and run.task_state == "executing"
                assert approval.decision == "approved"
                jti = approval.jti
                assert jti is not None

            recovered = client.post(
                f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
            )
            assert recovered.status_code == 200, recovered.text
            body = recovered.json()
            assert body["task_state"] == "awaiting_payment"
            assert body["stop_reason"] == "awaiting_payment"
            assert body["order"]["status"] == "awaiting_payment"
            order_id = body["order"]["order_id"]
            assert order_id.startswith("order_")
            order_created = _fixture_audit_items(real_fixture, event_type="order_created")
            assert len(order_created) == 1
            assert order_created[0]["order_id"] == order_id
            fixture_verify = httpx.get(f"{real_fixture.base_url}/api/audit/verify", timeout=5.0)
            assert fixture_verify.json()["valid"] is True
            with app.state.session_factory() as session:
                run = session.get(Run, run_id)
                approval = session.scalars(
                    select(Approval).where(Approval.approval_id == approval_id)
                ).one()
                assert run is not None and run.task_state == "awaiting_payment"
                assert run.stop_reason == "awaiting_payment"
                assert approval.decision == "approved"
                assert approval.jti == jti
                assert verify_audit_chain(session)["valid"] is True
            event_types = _backend_audit_types(app, run_id)
            assert event_types.count("approval_approved") == 1
            assert event_types.count("order_submitted") == 1
            assert event_types.count("order_verified") == 1
            assert event_types.count("order_reconciled") == 0
            assert event_types.count("run_failed") == 0
    finally:
        _clear_backend_tables(migrated_db)


def test_mysql_reject_e2e(backend_client: tuple[TestClient, FastAPI, FixtureServer]) -> None:
    client, app, server = backend_client
    created = _create_run(client)
    approval_id = created["approval_id"]
    reject = client.post(
        f"/api/approvals/{approval_id}/reject",
        headers=MANAGER_HEADERS,
        json={"reason": "超出预算", "approver_id": "employee"},
    )
    assert reject.status_code == 200, reject.text
    body = reject.json()
    assert body["task_state"] == "rejected"
    assert body["run_status"] == "failed"
    assert body["stop_reason"] == "approval_rejected"
    assert body["approver_id"] == "manager"
    assert body["approval_decision"] == "rejected"
    assert body["reason"] == "超出预算"
    with app.state.session_factory() as session:
        approval = session.scalars(
            select(Approval).where(Approval.approval_id == approval_id)
        ).one()
        assert approval.decision == "rejected"
        assert approval.approver_id == "manager"
        assert approval.jti is None
    assert _fixture_audit_items(server, event_type="order_created") == []
    assert "approval_rejected" in _backend_audit_types(app, created["run_id"])
    replay = client.post(
        f"/api/approvals/{approval_id}/reject", headers=MANAGER_HEADERS
    )
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert _fixture_audit_items(server, event_type="order_created") == []


def test_mysql_price_changed_chaos_e2e(
    backend_client: tuple[TestClient, FastAPI, FixtureServer],
) -> None:
    client, app, server = backend_client
    _set_chaos(server, ["price_changed_after_approval"])
    created = _create_run(client, sku="NS-L5")
    approval_id = created["approval_id"]
    response = client.post(
        f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
    )
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["error"]["error_type"] == "price_changed"
    assert body["error"]["current_quote_version"] == 2
    assert body["error"]["current_expected_total"] == "4499.00"
    assert body["error"]["approval_decision"] == "stale"
    assert body["run"]["task_state"] == "awaiting_user_confirmation"
    assert body["run"]["run_status"] == "paused"
    assert body["run"]["stop_reason"] == "price_changed"
    assert _fixture_audit_items(server, event_type="order_created") == []
    assert len(_fixture_audit_items(server, event_type="price_changed")) == 1
    verify = httpx.get(f"{server.base_url}/api/audit/verify", timeout=5.0)
    assert verify.json()["valid"] is True
    with app.state.session_factory() as session:
        approval = session.scalars(
            select(Approval).where(Approval.approval_id == approval_id)
        ).one()
        assert approval.decision == "stale"
        assert approval.reason == "price_changed"
        assert approval.jti is not None
    assert "price_changed" in _backend_audit_types(app, created["run_id"])
    again = client.post(f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS)
    assert again.status_code == 409
    assert error_type(again) == "approval_stale"
    assert _fixture_audit_items(server, event_type="order_created") == []


def test_mysql_submit_timeout_after_commit_reconciles_e2e(
    backend_client: tuple[TestClient, FastAPI, FixtureServer],
) -> None:
    client, app, server = backend_client
    _set_chaos(server, ["submit_timeout_after_commit"])
    created = _create_run(client)
    approval_id = created["approval_id"]
    response = client.post(
        f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["task_state"] == "awaiting_payment"
    assert body["stop_reason"] == "awaiting_payment"
    order_id = body["order"]["order_id"]
    assert order_id.startswith("order_")
    assert body["order"]["status"] == "awaiting_payment"
    order_created = _fixture_audit_items(server, event_type="order_created")
    assert len(order_created) == 1
    assert order_created[0]["order_id"] == order_id
    assert len(_fixture_audit_items(server, event_type="submit_timeout_after_commit")) == 1
    reconcile_events = _fixture_audit_items(server, event_type="reconcile_query")
    assert any(item["details"].get("found") is True for item in reconcile_events)
    with app.state.session_factory() as session:
        steps = session.scalars(
            select(Step).where(Step.run_id == created["run_id"]).order_by(Step.step_no.asc())
        ).all()
        actions = {(step.action, step.status) for step in steps}
        assert ("submit_order", "unknown") in actions
        assert ("reconcile_order", "ok") in actions
        assert verify_audit_chain(session)["valid"] is True
    event_types = _backend_audit_types(app, created["run_id"])
    assert event_types.count("order_reconciled") == 1
    assert "order_submitted" not in event_types
    replay = client.post(f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS)
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert replay.json()["order"]["order_id"] == order_id
    assert len(_fixture_audit_items(server, event_type="order_created")) == 1
    assert _backend_audit_types(app, created["run_id"]).count("order_reconciled") == 1


def test_mysql_duplicate_approve_does_not_duplicate_order_e2e(
    backend_client: tuple[TestClient, FastAPI, FixtureServer],
) -> None:
    client, app, server = backend_client
    created = _create_run(client)
    approval_id = created["approval_id"]
    first = client.post(f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS)
    assert first.status_code == 200
    second = client.post(f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS)
    assert second.status_code == 200
    assert second.json()["replayed"] is True
    assert second.json()["order"]["order_id"] == first.json()["order"]["order_id"]
    assert len(_fixture_audit_items(server, event_type="order_created")) == 1
    assert _backend_audit_types(app, created["run_id"]).count("approval_approved") == 1
    with app.state.session_factory() as session:
        approval = session.scalars(
            select(Approval).where(Approval.approval_id == approval_id)
        ).one()
        assert approval.decision == "approved"
        assert approval.jti is not None


def test_mysql_concurrent_approve_creates_single_order_e2e(
    backend_client: tuple[TestClient, FastAPI, FixtureServer],
) -> None:
    client, app, server = backend_client
    created = _create_run(client)
    approval_id = created["approval_id"]
    barrier = threading.Barrier(2)

    def _approve(_index: int) -> tuple[int, dict[str, Any]]:
        local_client = TestClient(app)
        barrier.wait(timeout=15)
        response = local_client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_approve, range(2)))
    assert [status for status, _ in results] == [200, 200]
    order_ids: set[str] = set()
    for _status, body in results:
        assert body["task_state"] == "awaiting_payment"
        assert body["stop_reason"] == "awaiting_payment"
        assert body["order"] is not None
        assert body["order"]["status"] == "awaiting_payment"
        assert body["order"]["order_id"].startswith("order_")
        order_ids.add(str(body["order"]["order_id"]))
    assert len(order_ids) == 1
    assert len(_fixture_audit_items(server, event_type="order_created")) == 1
    event_types = _backend_audit_types(app, created["run_id"])
    assert event_types.count("approval_approved") == 1
    assert event_types.count("order_submitted") <= 1
    assert event_types.count("order_verified") + event_types.count("order_reconciled") == 1
    detail = client.get(f"/api/runs/{created['run_id']}", headers=FINANCE_HEADERS).json()
    assert detail["run"]["task_state"] == "awaiting_payment"
    assert detail["order"]["order_id"] in order_ids
    with app.state.session_factory() as session:
        assert verify_audit_chain(session)["valid"] is True


def test_mysql_role_and_demo_user_errors_e2e(
    backend_client: tuple[TestClient, FastAPI, FixtureServer],
) -> None:
    client, app, server = backend_client
    missing = client.post("/api/runs", json=run_body())
    assert missing.status_code == 401
    assert error_type(missing) == "demo_user_required"
    unknown = client.post(
        "/api/runs", json=run_body(), headers={"X-Demo-User": "intruder"}
    )
    assert unknown.status_code == 401
    assert error_type(unknown) == "unknown_demo_user"
    for headers in (MANAGER_HEADERS, FINANCE_HEADERS):
        forbidden = client.post("/api/runs", json=run_body(), headers=headers)
        assert forbidden.status_code == 403
        assert error_type(forbidden) == "role_forbidden"
    created = _create_run(client)
    approval_id = created["approval_id"]
    for headers in (EMPLOYEE_HEADERS, FINANCE_HEADERS):
        approve_forbidden = client.post(
            f"/api/approvals/{approval_id}/approve", headers=headers
        )
        assert approve_forbidden.status_code == 403
        assert error_type(approve_forbidden) == "role_forbidden"
        reject_forbidden = client.post(
            f"/api/approvals/{approval_id}/reject", headers=headers
        )
        assert reject_forbidden.status_code == 403
        assert error_type(reject_forbidden) == "role_forbidden"
    assert _fixture_audit_items(server, event_type="order_created") == []
    missing_approval = client.post(
        "/api/approvals/apr_missing/approve", headers=MANAGER_HEADERS
    )
    assert missing_approval.status_code == 404
    assert error_type(missing_approval) == "approval_not_found"


def test_mysql_expired_approval_rejected_e2e(
    backend_client: tuple[TestClient, FastAPI, FixtureServer],
) -> None:
    client, app, server = backend_client
    created = _create_run(client)
    approval_id = created["approval_id"]
    with app.state.session_factory() as session:
        approval = session.scalars(
            select(Approval).where(Approval.approval_id == approval_id)
        ).one()
        approval.expires_at = int(time.time()) - 5
        session.commit()
    response = client.post(
        f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
    )
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["error"]["error_type"] == "approval_expired"
    assert body["run"]["task_state"] == "rejected"
    assert _fixture_audit_items(server, event_type="order_created") == []
    with app.state.session_factory() as session:
        approval = session.scalars(
            select(Approval).where(Approval.approval_id == approval_id)
        ).one()
        assert approval.decision == "rejected"
        assert approval.reason == "approval_expired"
        assert approval.jti is None
        assert verify_audit_chain(session)["valid"] is True


def test_mysql_real_redis_rate_limit_and_healthz(
    backend_client: tuple[TestClient, FastAPI, FixtureServer],
    migrated_db: str,
    real_fixture: FixtureServer,
) -> None:
    redis_url = os.environ.get("TEST_REDIS_URL", "").strip()
    if not redis_url:
        pytest.skip("TEST_REDIS_URL is not set; skipping real Redis integration check")
    client, app, server = backend_client
    health = client.get("/healthz")
    assert health.status_code == 200, health.text
    assert health.json() == {
        "status": "ok",
        "database": "ok",
        "redis": "ok",
        "fixture": "ok",
    }

    prefix = f"procurepilot:test:{uuid.uuid4().hex}"
    limiter = RedisRateLimiter(redis_url, window_seconds=30, key_prefix=prefix)
    redis_check = redis_package.Redis.from_url(redis_url, decode_responses=True)
    try:
        first = limiter.hit("create_run", "employee", limit=1)
        second = limiter.hit("create_run", "employee", limit=1)
        assert first.allowed is True
        assert second.allowed is False
        assert second.retry_after_seconds >= 1
        key = f"{prefix}:create_run:employee"
        ttl = redis_check.ttl(key)
        assert 0 < ttl <= 30
        # A pre-existing key without TTL is repaired atomically by the Lua script.
        orphan_key = f"{prefix}:create_run:orphan"
        redis_check.set(orphan_key, 4)
        orphan = limiter.hit("create_run", "orphan", limit=5)
        assert orphan.allowed is True
        orphan_ttl = redis_check.ttl(orphan_key)
        assert 0 < orphan_ttl <= 30
        assert limiter.ping() is True
    finally:
        redis_check.close()
        limiter.close()
        _flush_rate_keys(redis_url, prefix=prefix)

    _clear_backend_tables(migrated_db)
    _reset_fixture(server)
    _flush_rate_keys(redis_url)
    limited_settings = _backend_settings(
        migrated_db,
        real_fixture.base_url,
        redis_url,
        rate_limit_create_run_max=1,
    )
    limited_app = create_app(limited_settings)
    try:
        with TestClient(limited_app) as limited_client:
            first_run = limited_client.post(
                "/api/runs", json=run_body(), headers=EMPLOYEE_HEADERS
            )
            assert first_run.status_code == 200, first_run.text
            second_run = limited_client.post(
                "/api/runs", json=run_body(), headers=EMPLOYEE_HEADERS
            )
            assert second_run.status_code == 429, second_run.text
            assert error_type(second_run) == "rate_limited"
            assert second_run.json()["error"]["retryable"] is True
            redis_client = redis_package.Redis.from_url(redis_url, decode_responses=True)
            try:
                key = "procurepilot:ratelimit:create_run:employee"
                assert redis_client.exists(key) == 1
                ttl = redis_client.ttl(key)
                assert 0 < ttl <= 60
            finally:
                redis_client.close()
    finally:
        _flush_rate_keys(redis_url)
