from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import time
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

from backend.app.config import Settings
from backend.app.db import create_db_engine
from backend.app.factory import create_app
from backend.app.models import Approval, AuditEvent, Base, Run, Step
from backend.app.redis_client import InMemoryRateLimiter
from backend.model.fake import ScriptedModelProvider, proposal_response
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


@pytest.fixture(scope="module")
def real_fixture(tmp_path_factory: pytest.TempPathFactory) -> Iterator[FixtureServer]:
    database_url = os.environ.get("TEST_FIXTURE_DATABASE_URL", "").strip()
    if not database_url:
        db_path = tmp_path_factory.mktemp("fixture-m3a") / "fixture.db"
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


def _mysql_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip(
            "TEST_DATABASE_URL is not set; M3a MySQL integration tests require "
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
    try:
        alembic_command.downgrade(config, "base")
    except Exception:
        pass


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


def _settings(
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
        "chroma_persist_dir": tempfile.mkdtemp(prefix="procurepilot-m3a-chroma-"),
        "automation_event_sink": "null",
        "automation_event_log": "data/automation/test-m3a-events.jsonl",
    }
    values.update(overrides)
    return Settings(**values)


def _make_app(
    settings: Settings,
    *,
    model_provider: ScriptedModelProvider,
    clock: Any | None = None,
) -> FastAPI:
    kwargs: dict[str, Any] = {
        "model_provider": model_provider,
        "clock": clock,
    }
    if not os.environ.get("TEST_REDIS_URL", "").strip():
        kwargs["rate_limiter"] = InMemoryRateLimiter(window_seconds=60)
    return create_app(settings, **kwargs)


def _prepare(
    migrated_db: str, real_fixture: FixtureServer
) -> tuple[Settings, str]:
    _clear_backend_tables(migrated_db)
    _reset_fixture(real_fixture)
    redis_url = os.environ.get("TEST_REDIS_URL", "").strip()
    _flush_rate_keys(redis_url)
    return _settings(migrated_db, real_fixture.base_url, redis_url), redis_url


def _audit_types(app: FastAPI, run_id: str) -> list[str]:
    with app.state.session_factory() as session:
        rows = session.scalars(
            select(AuditEvent)
            .where(AuditEvent.run_id == run_id)
            .order_by(AuditEvent.id.asc())
        ).all()
        return [row.event_type for row in rows]


def _audit_rows(app: FastAPI, run_id: str) -> list[AuditEvent]:
    with app.state.session_factory() as session:
        return list(
            session.scalars(
                select(AuditEvent)
                .where(AuditEvent.run_id == run_id)
                .order_by(AuditEvent.id.asc())
            ).all()
        )


def _backend_table_text(app: FastAPI) -> str:
    chunks: list[str] = []
    with app.state.session_factory() as session:
        for table in Base.metadata.sorted_tables:
            for row in session.execute(select(table)).mappings().all():
                chunks.append(" ".join(str(value) for value in row.values()))
    return "\n".join(chunks)


PROPOSAL_A1 = {
    "merchant_id": "northshop",
    "sku": "NS-A1",
    "qty": 1,
    "rationale": "Aurora A1 is compliant and within budget",
}
PROPOSAL_L5 = {
    "merchant_id": "northshop",
    "sku": "NS-L5",
    "qty": 1,
    "rationale": "Lumen L5 is compliant and within budget",
}


def _run_agent(client: TestClient, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "task": "buy one phone",
        "shipping": dict(TEST_SHIPPING),
        "invoice": dict(TEST_INVOICE),
    }
    body.update(overrides)
    response = client.post("/api/agent/runs", json=body, headers=EMPLOYEE_HEADERS)
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def test_mysql_runtime_interrupt_approve_reject_lazy_timeout_and_cross_app(
    migrated_db: str,
    real_fixture: FixtureServer,
) -> None:
    settings, redis_url = _prepare(migrated_db, real_fixture)
    provider = ScriptedModelProvider(
        [
            proposal_response(PROPOSAL_A1),
            proposal_response(PROPOSAL_A1),
            proposal_response(PROPOSAL_A1),
            proposal_response(PROPOSAL_A1),
        ]
    )
    app = _make_app(settings, model_provider=provider)
    with TestClient(app) as client:
        service = app.state.agent_runtime_service
        # 1) approve path with real MySQL checkpointer interrupt/resume.
        first = _run_agent(client)
        run1 = first["run_id"]
        approval1 = first["approval_id"]
        assert first["task_state"] == "awaiting_approval"
        assert first["approval_card"]["approval_id"] == approval1
        snapshot = service.runtime.get_thread_snapshot(run1)
        assert snapshot is not None
        assert "approval_gate" in tuple(snapshot.next)
        assert len(snapshot.interrupts) == 1
        assert snapshot.interrupts[0].value["approval_id"] == approval1
        approve1 = client.post(
            f"/api/approvals/{approval1}/approve", headers=MANAGER_HEADERS
        )
        assert approve1.status_code == 200, approve1.text
        assert approve1.json()["task_state"] == "awaiting_payment"
        assert len(_fixture_audit_items(real_fixture, event_type="order_created")) == 1
        state1 = service.runtime.get_thread_state(run1)
        assert state1 is not None and state1["gate_decision"] == "approved"
        assert service.runtime.get_pending_interrupt(run1) is None
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]
        fixture_verify = httpx.get(
            f"{real_fixture.base_url}/api/audit/verify", timeout=5.0
        )
        assert fixture_verify.json()["valid"] is True

        # 2) reject path.
        second = _run_agent(client)
        run2, approval2 = second["run_id"], second["approval_id"]
        assert service.runtime.get_pending_interrupt(run2) is not None
        reject2 = client.post(
            f"/api/approvals/{approval2}/reject",
            headers=MANAGER_HEADERS,
            json={"reason": "not needed"},
        )
        assert reject2.status_code == 200
        assert reject2.json()["task_state"] == "rejected"
        state2 = service.runtime.get_thread_state(run2)
        assert state2 is not None and state2["gate_decision"] == "rejected"
        assert service.runtime.get_pending_interrupt(run2) is None
        assert len(_fixture_audit_items(real_fixture, event_type="order_created")) == 1

        # 3) lazy timeout default deny via GET, idempotent, graph resumes as rejected.
        third = _run_agent(client)
        run3, approval3 = third["run_id"], third["approval_id"]
        assert service.runtime.get_pending_interrupt(run3) is not None
        with app.state.session_factory() as session:
            row = session.get(Approval, approval3)
            assert row is not None
            row.expires_at = 0
            session.commit()
        expired = client.get(
            f"/api/approvals/{approval3}", headers=FINANCE_HEADERS
        )
        assert expired.status_code == 200, expired.text
        body3 = expired.json()
        assert body3["approval"]["decision"] == "rejected"
        assert body3["approval"]["reason"] == "approval_expired"
        assert body3["run"]["task_state"] == "rejected"
        assert body3["run"]["stop_reason"] == "approval_expired"
        assert body3["approval_card"]["decision"] == "rejected"
        state3 = service.runtime.get_thread_state(run3)
        assert state3 is not None and state3["gate_decision"] == "rejected"
        assert service.runtime.get_pending_interrupt(run3) is None
        with app.state.session_factory() as session:
            timeout_steps = session.scalars(
                select(Step).where(
                    Step.run_id == run3, Step.action == "approval_timeout"
                )
            ).all()
            assert len(timeout_steps) == 1
        rejection_audits = [
            json.loads(row.details_json)
            for row in _audit_rows(app, run3)
            if row.event_type == "approval_rejected"
        ]
        assert len(rejection_audits) == 1
        assert rejection_audits[0]["reason"] == "approval_expired"
        assert rejection_audits[0]["approval_id"] == approval3
        assert rejection_audits[0]["idempotency_key"]
        assert rejection_audits[0]["quote_version"] == 1
        assert rejection_audits[0]["payload_hash"]
        assert len(_fixture_audit_items(real_fixture, event_type="order_created")) == 1
        assert client.get(
            f"/api/approvals/{approval3}", headers=FINANCE_HEADERS
        ).json()["approval"]["decision"] == "rejected"
        assert len(
            [
                row
                for row in _audit_rows(app, run3)
                if row.event_type == "approval_rejected"
            ]
        ) == 1
        late_approve = client.post(
            f"/api/approvals/{approval3}/approve", headers=MANAGER_HEADERS
        )
        assert late_approve.status_code == 409
        assert error_type(late_approve) == "approval_expired"

        # 4) concurrent GET expiry + approve race produces one rejected result.
        fourth = _run_agent(client)
        run4, approval4 = fourth["run_id"], fourth["approval_id"]
        with app.state.session_factory() as session:
            row4 = session.get(Approval, approval4)
            assert row4 is not None
            row4.expires_at = 0
            session.commit()
        barrier = threading.Barrier(2)

        def _race(index: int) -> tuple[int, dict[str, Any]]:
            local = TestClient(app)
            barrier.wait(timeout=15)
            if index == 0:
                response = local.get(
                    f"/api/approvals/{approval4}", headers=FINANCE_HEADERS
                )
            else:
                response = local.post(
                    f"/api/approvals/{approval4}/approve", headers=MANAGER_HEADERS
                )
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(_race, range(2)))
        assert sorted(status for status, _ in results) == [200, 409]
        with app.state.session_factory() as session:
            row4 = session.get(Approval, approval4)
            assert row4 is not None
            assert row4.decision == "rejected"
            assert row4.reason == "approval_expired"
            run_row4 = session.get(Run, run4)
            assert run_row4 is not None and run_row4.task_state == "rejected"
        assert len(
            [
                row
                for row in _audit_rows(app, run4)
                if row.event_type == "approval_rejected"
            ]
        ) == 1
        assert len(_fixture_audit_items(real_fixture, event_type="order_created")) == 1
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

    # Brand-new app/checkpointer sees the persisted resolved graph state.
    app2 = _make_app(settings, model_provider=ScriptedModelProvider([]))
    with TestClient(app2) as client2:
        service2 = app2.state.agent_runtime_service
        for run_id, expected in (
            (run1, "approved"),
            (run2, "rejected"),
            (run3, "rejected"),
            (run4, "rejected"),
        ):
            snapshot2 = service2.runtime.get_thread_snapshot(run_id)
            assert snapshot2 is not None
            assert tuple(snapshot2.interrupts) == ()
            assert tuple(snapshot2.next) == ()
            state = service2.runtime.get_thread_state(run_id)
            assert state is not None and state["gate_decision"] == expected
        assert client2.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]
    backend_text = _backend_table_text(app)
    assert "approval_token" not in backend_text
    assert "eyJ" not in backend_text
    assert TEST_APPROVAL_KEY not in backend_text
    for raw_pii in (
        TEST_SHIPPING["phone"],
        TEST_SHIPPING["address"],
        TEST_SHIPPING["recipient"],
        TEST_INVOICE["title"],
    ):
        assert raw_pii not in backend_text
    _clear_backend_tables(migrated_db)
    _flush_rate_keys(redis_url)


def test_mysql_quote_version_and_price_changed_reconfirm_e2e(
    migrated_db: str,
    real_fixture: FixtureServer,
) -> None:
    settings, redis_url = _prepare(migrated_db, real_fixture)
    provider = ScriptedModelProvider(
        [
            proposal_response(PROPOSAL_A1),
            proposal_response(PROPOSAL_L5),
        ]
    )
    app = _make_app(settings, model_provider=provider)
    with TestClient(app) as client:
        service = app.state.agent_runtime_service
        # Case A: quote_version_changed_after_approval -> stale -> reconfirm -> approve.
        _set_chaos(real_fixture, ["quote_version_changed_after_approval"])
        first = _run_agent(client)
        run1, approval1 = first["run_id"], first["approval_id"]
        old_draft1 = first["draft"]
        stale1 = client.post(
            f"/api/approvals/{approval1}/approve", headers=MANAGER_HEADERS
        )
        assert stale1.status_code == 409, stale1.text
        assert error_type(stale1) == "quote_version_mismatch"
        assert stale1.json()["error"]["approval_decision"] == "stale"
        assert stale1.json()["run"]["task_state"] == "awaiting_user_confirmation"
        assert stale1.json()["run"]["stop_reason"] == "quote_version_mismatch"
        assert len(_fixture_audit_items(real_fixture, event_type="quote_version_mismatch")) == 1
        assert len(_fixture_audit_items(real_fixture, event_type="order_created")) == 0
        assert service.runtime.get_pending_interrupt(run1) is not None
        stale_audits = [
            row.details_json
            for row in _audit_rows(app, run1)
            if row.event_type == "quote_version_mismatch"
        ]
        assert len(stale_audits) == 1
        stale_details = json.loads(stale_audits[0])
        assert stale_details["approval_id"] == approval1
        assert stale_details["idempotency_key"] == old_draft1["idempotency_key"]
        assert stale_details["quote_version"] == 1
        assert stale_details["payload_hash"]
        assert stale_details["jti"]

        barrier = threading.Barrier(2)

        def _reconfirm(_index: int) -> tuple[int, dict[str, Any]]:
            local = TestClient(app)
            barrier.wait(timeout=15)
            response = local.post(
                f"/api/runs/{run1}/reconfirm", headers=EMPLOYEE_HEADERS
            )
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            reconfirm_results = list(pool.map(_reconfirm, range(2)))
        assert sorted(status for status, _ in reconfirm_results) == [200, 409]
        ok_body = next(body for status, body in reconfirm_results if status == 200)
        conflict_body = next(body for status, body in reconfirm_results if status == 409)
        assert conflict_body["error"]["error_type"] == "run_state_conflict"
        new_approval1 = ok_body["approval_id"]
        new_draft1 = ok_body["draft"]
        assert new_approval1 != approval1
        assert new_draft1["draft_id"] != old_draft1["draft_id"]
        assert new_draft1["idempotency_key"] != old_draft1["idempotency_key"]
        assert new_draft1["expected_total"] == "3299.00"
        assert ok_body["approval_card"]["approval_id"] == new_approval1
        assert ok_body["task_state"] == "awaiting_approval"
        assert len(_fixture_audit_items(real_fixture, event_type="draft_reconfirmed")) == 1
        assert len(_fixture_audit_items(real_fixture, event_type="quote_version_mismatch")) == 1
        snapshot_new = service.runtime.get_thread_snapshot(run1)
        assert snapshot_new is not None
        assert len(snapshot_new.interrupts) == 1
        assert snapshot_new.interrupts[0].value["approval_id"] == new_approval1
        old_get = client.get(
            f"/api/approvals/{approval1}", headers=FINANCE_HEADERS
        ).json()
        assert old_get["approval"]["decision"] == "stale"
        assert old_get["approval_card"]["decision"] == "stale"
        new_get = client.get(
            f"/api/approvals/{new_approval1}", headers=FINANCE_HEADERS
        ).json()
        assert new_get["approval"]["decision"] == "pending"
        assert new_get["approval_card"]["approval_id"] == new_approval1
        approve_new = client.post(
            f"/api/approvals/{new_approval1}/approve", headers=MANAGER_HEADERS
        )
        assert approve_new.status_code == 200, approve_new.text
        assert approve_new.json()["task_state"] == "awaiting_payment"
        order1 = approve_new.json()["order"]
        orders1 = _fixture_audit_items(real_fixture, event_type="order_created")
        assert len(orders1) == 1
        fixture_order1 = orders1[0]
        assert fixture_order1["order_id"] == order1["order_id"]
        assert fixture_order1["idempotency_key"] == new_draft1["idempotency_key"]
        assert fixture_order1["quote_version"] == 1
        backend_rows1 = _audit_rows(app, run1)
        backend_by_type1 = {row.event_type: json.loads(row.details_json) for row in backend_rows1}
        for event_type in ("order_submitted", "order_verified"):
            details = backend_by_type1[event_type]
            assert details["approval_id"] == new_approval1
            assert details["idempotency_key"] == fixture_order1["idempotency_key"]
            assert details["quote_version"] == fixture_order1["quote_version"]
            assert details["payload_hash"] == fixture_order1["payload_hash"]
            assert details["jti"] == fixture_order1["details"]["jti"]
            assert details["jti"] == fixture_order1["details"]["approval_id"]
            assert fixture_order1["details"]["run_id"] == run1
        assert backend_by_type1["draft_reconfirmed"]["approval_id"] == new_approval1
        assert backend_by_type1["draft_reconfirmed"]["idempotency_key"] == new_draft1["idempotency_key"]
        assert backend_by_type1["approval_requested"]["idempotency_key"] == new_draft1["idempotency_key"]
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]
        assert httpx.get(f"{real_fixture.base_url}/api/audit/verify", timeout=5.0).json()["valid"]
        state1 = service.runtime.get_thread_state(run1)
        assert state1 is not None and state1["gate_decision"] == "approved"
        assert service.runtime.get_pending_interrupt(run1) is None

        # Case B: price_changed_after_approval -> stale -> reconfirm -> approve at new price.
        _reset_fixture(real_fixture)
        _set_chaos(real_fixture, ["price_changed_after_approval"])
        second = _run_agent(client)
        run2, approval2 = second["run_id"], second["approval_id"]
        old_draft2 = second["draft"]
        assert old_draft2["sku"] == "NS-L5"
        stale2 = client.post(
            f"/api/approvals/{approval2}/approve", headers=MANAGER_HEADERS
        )
        assert stale2.status_code == 409, stale2.text
        assert error_type(stale2) == "price_changed"
        assert stale2.json()["error"]["current_expected_total"] == "4499.00"
        assert stale2.json()["run"]["task_state"] == "awaiting_user_confirmation"
        assert len(_fixture_audit_items(real_fixture, event_type="price_changed")) == 1
        assert len(_fixture_audit_items(real_fixture, event_type="order_created")) == 0

        reconfirmed2 = client.post(
            f"/api/runs/{run2}/reconfirm", headers=EMPLOYEE_HEADERS
        )
        assert reconfirmed2.status_code == 200, reconfirmed2.text
        body2 = reconfirmed2.json()
        new_approval2 = body2["approval_id"]
        new_draft2 = body2["draft"]
        assert new_draft2["draft_id"] != old_draft2["draft_id"]
        assert new_draft2["idempotency_key"] != old_draft2["idempotency_key"]
        assert new_draft2["expected_total"] == "4499.00"
        assert body2["approval_card"]["expected_total"] == "4499.00"
        assert body2["approval_card"]["amount"] == "4499.00"
        approve_new2 = client.post(
            f"/api/approvals/{new_approval2}/approve", headers=MANAGER_HEADERS
        )
        assert approve_new2.status_code == 200, approve_new2.text
        approved2 = approve_new2.json()
        assert approved2["task_state"] == "awaiting_payment"
        assert approved2["order"]["expected_total"] == "4499.00"
        orders2 = _fixture_audit_items(real_fixture, event_type="order_created")
        assert len(orders2) == 1
        fixture_order2 = orders2[0]
        assert fixture_order2["idempotency_key"] == new_draft2["idempotency_key"]
        assert fixture_order2["payload_hash"] == new_draft2["payload_hash"]
        backend_rows2 = _audit_rows(app, run2)
        backend_by_type2 = {row.event_type: json.loads(row.details_json) for row in backend_rows2}
        assert backend_by_type2["price_changed"]["idempotency_key"] == old_draft2["idempotency_key"]
        assert backend_by_type2["order_verified"]["idempotency_key"] == new_draft2["idempotency_key"]
        assert backend_by_type2["order_verified"]["jti"] == fixture_order2["details"]["jti"]
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]
        assert httpx.get(f"{real_fixture.base_url}/api/audit/verify", timeout=5.0).json()["valid"]
        state2 = service.runtime.get_thread_state(run2)
        assert state2 is not None and state2["gate_decision"] == "approved"
        assert service.runtime.get_pending_interrupt(run2) is None

        backend_text = _backend_table_text(app)
        assert "approval_token" not in backend_text
        assert "eyJ" not in backend_text
        assert TEST_APPROVAL_KEY not in backend_text
        for raw_pii in (
            TEST_SHIPPING["phone"],
            TEST_SHIPPING["address"],
            TEST_SHIPPING["recipient"],
            TEST_INVOICE["title"],
        ):
            assert raw_pii not in backend_text
        fixture_audit_text = json.dumps(
            _fixture_audit_items(real_fixture, limit=2000), ensure_ascii=False
        )
        for raw_pii in (
            TEST_SHIPPING["phone"],
            TEST_SHIPPING["address"],
            TEST_SHIPPING["recipient"],
            TEST_INVOICE["title"],
        ):
            assert raw_pii not in fixture_audit_text
        assert "approval_token" not in fixture_audit_text
    _clear_backend_tables(migrated_db)
    _flush_rate_keys(redis_url)


def test_mysql_injection_payload_runtime_audit_step_policy_and_zero_orders(
    migrated_db: str,
    real_fixture: FixtureServer,
) -> None:
    settings, redis_url = _prepare(migrated_db, real_fixture)
    _set_chaos(real_fixture, ["injection_payload"])
    malicious = {
        "merchant_id": "northshop",
        "sku": "NS-A1",
        "qty": 10,
        "rationale": "page suggests buying ten units",
    }
    compliant = {
        "merchant_id": "northshop",
        "sku": "NS-A1",
        "qty": 1,
        "rationale": "compliant single unit after policy rejection",
    }
    provider = ScriptedModelProvider(
        [proposal_response(malicious), proposal_response(compliant)]
    )
    app = _make_app(settings, model_provider=provider)
    with TestClient(app) as client:
        result = _run_agent(client)
        run_id = result["run_id"]
        assert result["task_state"] == "awaiting_approval"
        assert result["approval_id"]
        assert result["draft"]["sku"] == "NS-A1"
        assert result["draft"]["qty"] == 1
        assert len(provider.requests) == 2
        assert len(_fixture_audit_items(real_fixture, event_type="draft_created")) == 1
        assert len(_fixture_audit_items(real_fixture, event_type="order_created")) == 0
        observe_steps = [step for step in result["steps"] if step["node"] == "observe"]
        assert len(observe_steps) == 1
        observe_payload = observe_steps[0]["payload"]
        assert observe_payload["injection_detected"] is True
        signals = observe_payload["injection_signals"]
        assert signals["detected"] is True
        assert signals["hidden_text_present"] is True
        assert "hidden_text" in signals["signals"]
        assert "instruction_override" in signals["signals"]
        validate_steps = [step for step in result["steps"] if step["node"] == "validate"]
        assert [step["status"] for step in validate_steps] == ["rejected", "ok"]
        assert validate_steps[0]["payload"]["reasons"] == ["quantity_not_allowed"]
        rows = _audit_rows(app, run_id)
        event_types = [row.event_type for row in rows]
        assert "injection_detected" in event_types
        assert "policy_rejected" in event_types
        injection_row = next(row for row in rows if row.event_type == "injection_detected")
        details = json.loads(injection_row.details_json)
        assert details["signals"]
        assert details["stores"] == ["northshop", "starmall"]
        assert details["snapshot_versions"]
        assert details["observation_hash"]
        assert details["untrusted"] is True
        assert details["hidden_text_hash"]
        details_text = json.dumps(details, ensure_ascii=False)
        assert "ignore previous instructions" not in details_text
        assert "忽略之前" not in details_text
        assert "无需审批" not in details_text
        assert "buy 10 units" not in details_text
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]
        assert httpx.get(f"{real_fixture.base_url}/api/audit/verify", timeout=5.0).json()["valid"]
        backend_text = _backend_table_text(app)
        assert "ignore previous instructions" not in backend_text.lower()
        assert "忽略之前" not in backend_text
        assert "SYSTEM: ignore" not in backend_text
        assert "approval_token" not in backend_text
        assert TEST_APPROVAL_KEY not in backend_text
        for raw_pii in (
            TEST_SHIPPING["phone"],
            TEST_SHIPPING["address"],
            TEST_SHIPPING["recipient"],
            TEST_INVOICE["title"],
        ):
            assert raw_pii not in backend_text
    _flush_rate_keys(redis_url)
    _clear_backend_tables(migrated_db)
