from __future__ import annotations

import json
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
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text

from backend.agent.canonical import canonical_json
from backend.app.config import Settings
from backend.app.db import create_db_engine
from backend.app.demo_auth import DemoUser
from backend.app.factory import create_app
from backend.app.models import Approval, AuditEvent, Base, Run, Step
from backend.app.redis_client import InMemoryRateLimiter
from backend.integrations.events import JsonlEventSink
from backend.model.fake import ScriptedModelProvider, proposal_response
from backend.model.provider import ModelProvider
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


@pytest.fixture(scope="module")
def real_fixture(tmp_path_factory: pytest.TempPathFactory) -> Iterator[FixtureServer]:
    database_url = os.environ.get("TEST_FIXTURE_DATABASE_URL", "").strip()
    if not database_url:
        db_path = tmp_path_factory.mktemp("fixture-story") / "fixture.db"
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
            "TEST_DATABASE_URL is not set; runtime MySQL integration tests require "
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


def _make_app(
    settings: Settings,
    *,
    model_provider: ModelProvider,
    event_sink: Any | None = None,
) -> FastAPI:
    kwargs: dict[str, Any] = {
        "fixture_client": None,
        "model_provider": model_provider,
        "event_sink": event_sink,
    }
    if not os.environ.get("TEST_REDIS_URL", "").strip():
        kwargs["rate_limiter"] = InMemoryRateLimiter(window_seconds=60)
    else:
        kwargs.pop("fixture_client", None)
    app = create_app(settings, **kwargs)
    return app


def _backend_table_text(app: FastAPI) -> str:
    chunks: list[str] = []
    with app.state.session_factory() as session:
        for table in Base.metadata.sorted_tables:
            for row in session.execute(select(table)).mappings().all():
                chunks.append(" ".join(str(value) for value in row.values()))
    return "\n".join(chunks)


def _audit_types(app: FastAPI, run_id: str) -> list[str]:
    with app.state.session_factory() as session:
        rows = session.scalars(
            select(AuditEvent).where(AuditEvent.run_id == run_id).order_by(AuditEvent.id.asc())
        ).all()
        return [row.event_type for row in rows]


def _fixture_audit_items(server: FixtureServer, **params: Any) -> list[dict[str, Any]]:
    response = httpx.get(
        f"{server.base_url}/api/audit",
        params=params,
        timeout=5.0,
    )
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]
    return items


def _checkpoint_count(app: FastAPI, run_id: str) -> int:
    with app.state.engine.connect() as connection:
        return int(
            connection.execute(
                text("SELECT COUNT(*) FROM checkpoints WHERE thread_id = :run_id"),
                {"run_id": run_id},
            ).scalar_one()
        )


def test_mysql_langgraph_setup_runtime_happy_approve_and_audit(
    migrated_db: str,
    real_fixture: FixtureServer,
    tmp_path: Path,
) -> None:
    _clear_backend_tables(migrated_db)
    _reset_fixture(real_fixture)
    redis_url = os.environ.get("TEST_REDIS_URL", "").strip()
    if redis_url:
        _flush_rate_keys(redis_url)
    settings = _backend_settings(migrated_db, real_fixture.base_url, redis_url)
    event_log = tmp_path / "automation" / "events.jsonl"
    provider = ScriptedModelProvider([proposal_response(DEFAULT_PROPOSAL)])
    app = _make_app(settings, model_provider=provider, event_sink=JsonlEventSink(event_log))
    tables = set(inspect(app.state.engine).get_table_names())
    assert {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"} <= tables
    # Official saver .setup() is idempotent in MySQL 8.4.
    app.state.checkpointer_handle.saver.setup()
    app.state.checkpointer_handle.saver.setup()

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
        assert result["run_status"] == "paused"
        assert result["stop_reason"] == "awaiting_approval"
        assert result["draft"]["sku"] == "NS-A1"
        assert result["draft"]["expected_total"] == "3299.00"
        assert result["usage"]["steps"] == 6
        assert result["usage"]["tool_calls"] == 6
        assert result["usage"]["total_tokens"] == 160
        assert result["recommendation"]["source_url"].startswith(
            real_fixture.base_url
        )
        assert ("observe", "observe_fixture", "ok") in {
            (step["node"], step["action"], step["status"]) for step in result["steps"]
        }
        assert _checkpoint_count(app, run_id) >= 6
        with app.state.engine.connect() as connection:
            blob_rows = int(
                connection.execute(
                    text("SELECT COUNT(*) FROM checkpoint_blobs WHERE thread_id = :run_id"),
                    {"run_id": run_id},
                ).scalar_one()
            )
            write_rows = int(
                connection.execute(
                    text("SELECT COUNT(*) FROM checkpoint_writes WHERE thread_id = :run_id"),
                    {"run_id": run_id},
                ).scalar_one()
            )
        assert blob_rows > 0 and write_rows > 0
        assert len(provider.requests) == 1
        assert _fixture_audit_items(real_fixture, event_type="draft_created")
        assert not _fixture_audit_items(real_fixture, event_type="order_created")
        audits = _audit_types(app, run_id)
        for event_type in (
            "run_created",
            "observation_completed",
            "policy_evaluated",
            "draft_created",
            "approval_requested",
            "draft_verified",
            "run_awaiting_approval",
        ):
            assert event_type in audits
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True

        approve = client.post(
            f"/api/approvals/{approval_id}/approve",
            headers=MANAGER_HEADERS,
            json={"approver_id": "employee"},
        )
        assert approve.status_code == 200, approve.text
        approved = approve.json()
        assert approved["task_state"] == "awaiting_payment"
        assert approved["approval_decision"] == "approved"
        assert approved["approver_id"] == "manager"
        assert approved["order"]["status"] == "awaiting_payment"
        assert approved["order"]["expected_total"] == "3299.00"
        assert "approval_token" not in approve.text
        orders = _fixture_audit_items(real_fixture, event_type="order_created")
        assert len(orders) == 1
        assert orders[0]["order_id"] == approved["order"]["order_id"]
        fixture_verify = httpx.get(f"{real_fixture.base_url}/api/audit/verify", timeout=5.0)
        assert fixture_verify.status_code == 200
        assert fixture_verify.json()["valid"] is True
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True

        backend_text = _backend_table_text(app)
        for raw_pii in (
            TEST_SHIPPING["phone"],
            TEST_SHIPPING["address"],
            TEST_SHIPPING["recipient"],
            TEST_INVOICE["title"],
        ):
            assert raw_pii not in backend_text
        assert TEST_APPROVAL_KEY not in backend_text
        assert "approval_token" not in backend_text
        assert "eyJ" not in backend_text

        state = app.state.agent_runtime_service.runtime.get_thread_state(run_id)
        assert state is not None
        state_text = json.dumps(state, ensure_ascii=False)
        assert "approval_token" not in state_text
        assert TEST_APPROVAL_KEY not in state_text
        # Checkpoint state holds synthetic runtime input (documented limitation).
        assert state["shipping"]["phone"] == TEST_SHIPPING["phone"]

        event_text = event_log.read_text(encoding="utf-8")
        events = [json.loads(line) for line in event_text.splitlines()]
        assert [event["type"] for event in events] == [
            "run.started",
            "approval.required",
            "approval.resolved",
            "run.completed",
        ]
        assert events[-1]["run_id"] == run_id
        assert events[-1]["payload"] == {
            "approval_id": approval_id,
            "task_state": "awaiting_payment",
            "stop_reason": "awaiting_payment",
            "order_id": approved["order"]["order_id"],
            "replayed": False,
        }
        assert "approval_token" not in event_text
        for raw_pii in (TEST_SHIPPING["phone"], TEST_SHIPPING["address"], TEST_INVOICE["title"]):
            assert raw_pii not in event_text
    _clear_backend_tables(migrated_db)


def test_mysql_runtime_reject_path_zero_orders(
    migrated_db: str,
    real_fixture: FixtureServer,
    tmp_path: Path,
) -> None:
    _clear_backend_tables(migrated_db)
    _reset_fixture(real_fixture)
    redis_url = os.environ.get("TEST_REDIS_URL", "").strip()
    if redis_url:
        _flush_rate_keys(redis_url)
    settings = _backend_settings(migrated_db, real_fixture.base_url, redis_url)
    provider = ScriptedModelProvider([proposal_response(DEFAULT_PROPOSAL)])
    event_log = tmp_path / "reject-events.jsonl"
    app = _make_app(
        settings,
        model_provider=provider,
        event_sink=JsonlEventSink(event_log),
    )
    with TestClient(app) as client:
        created = client.post(
            "/api/agent/runs",
            json={"task": "buy one phone", "shipping": dict(TEST_SHIPPING)},
            headers=EMPLOYEE_HEADERS,
        )
        assert created.status_code == 200, created.text
        body = created.json()
        assert body["task_state"] == "awaiting_approval"
        reject = client.post(
            f"/api/approvals/{body['approval_id']}/reject",
            headers=MANAGER_HEADERS,
            json={"reason": "not needed"},
        )
        assert reject.status_code == 200, reject.text
        rejected = reject.json()
        assert rejected["task_state"] == "rejected"
        assert rejected["approval_decision"] == "rejected"
        assert not _fixture_audit_items(real_fixture, event_type="order_created")
        assert "approval_rejected" in _audit_types(app, body["run_id"])
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True
        assert "run_failed" not in _audit_types(app, body["run_id"])
        events = [
            json.loads(line)
            for line in event_log.read_text(encoding="utf-8").splitlines()
        ]
        assert [event["type"] for event in events] == [
            "run.started",
            "approval.required",
            "approval.resolved",
        ]
        assert "run.completed" not in [event["type"] for event in events]
    _clear_backend_tables(migrated_db)


def test_mysql_budget_pause_checkpoint_cross_app_resume_reobserves_without_duplicate(
    migrated_db: str,
    real_fixture: FixtureServer,
) -> None:
    _clear_backend_tables(migrated_db)
    _reset_fixture(real_fixture)
    redis_url = os.environ.get("TEST_REDIS_URL", "").strip()
    if redis_url:
        _flush_rate_keys(redis_url)
    settings = _backend_settings(migrated_db, real_fixture.base_url, redis_url)

    app1 = _make_app(
        settings,
        model_provider=ScriptedModelProvider([proposal_response(DEFAULT_PROPOSAL)]),
    )
    with TestClient(app1) as client1:
        first_response = client1.post(
            "/api/agent/runs",
            json={
                "task": "buy one phone",
                "shipping": dict(TEST_SHIPPING),
                "budget": {"max_steps": 2},
            },
            headers=EMPLOYEE_HEADERS,
        )
        assert first_response.status_code == 200, first_response.text
        first = first_response.json()
        run_id = first["run_id"]
        assert first["task_state"] == "paused_budget"
        assert first["run_status"] == "paused"
        assert first["stop_reason"] == "budget_exhausted"
        assert first["budget_pause_reason"] == "max_steps"
        assert first["approval_id"] is None
        assert first["draft"] is None
        assert first["usage"]["steps"] == 2
        assert _checkpoint_count(app1, run_id) >= 2
        with app1.state.session_factory() as session:
            assert session.scalars(select(Approval).where(Approval.run_id == run_id)).all() == []
        assert not _fixture_audit_items(real_fixture, event_type="draft_created")
        assert not _fixture_audit_items(real_fixture, event_type="order_created")
        assert "run_paused_budget" in _audit_types(app1, run_id)
        state1 = app1.state.agent_runtime_service.runtime.get_thread_state(run_id)
        assert state1 is not None and state1["status"] == "paused_budget"

    # App instance 1 is closed; build a brand-new app/checkpointer/browser.
    app2 = _make_app(
        settings,
        model_provider=ScriptedModelProvider([proposal_response(DEFAULT_PROPOSAL)]),
    )
    assert app2 is not app1
    with TestClient(app2) as client2:
        resume = client2.post(
            f"/api/agent/runs/{run_id}/resume",
            headers=EMPLOYEE_HEADERS,
            json={
                "budget": {
                    "max_steps": 10,
                    "max_tool_calls": 20,
                    "max_tokens": 2000,
                    "max_seconds": 120,
                }
            },
        )
        assert resume.status_code == 200, resume.text
        resumed = resume.json()
        assert resumed["task_state"] == "awaiting_approval"
        assert resumed["stop_reason"] == "awaiting_approval"
        assert resumed["approval_id"]
        assert resumed["resume_count"] == 1
        assert resumed["usage"]["steps"] == 8
        assert resumed["window_usage"]["steps"] == 6
        assert resumed["usage"]["total_tokens"] == 320
        observe_steps = [step for step in resumed["steps"] if step["node"] == "observe"]
        assert len(observe_steps) == 2
        session_ids = {
            step["payload"].get("browser_session_id") for step in observe_steps
        }
        assert len(session_ids) == 2
        assert None not in session_ids
        assert all(step["payload"].get("observation_hash") for step in observe_steps)
        with app2.state.session_factory() as session:
            approvals = session.scalars(
                select(Approval).where(Approval.run_id == run_id)
            ).all()
            assert len(approvals) == 1
            running_steps = session.scalars(
                select(Step).where(Step.run_id == run_id)
            ).all()
            assert len(running_steps) >= 7
        assert len(_fixture_audit_items(real_fixture, event_type="draft_created")) == 1
        assert not _fixture_audit_items(real_fixture, event_type="order_created")
        audit_types = _audit_types(app2, run_id)
        assert audit_types.count("run_resumed") == 1
        assert audit_types.count("draft_created") == 1
        assert audit_types.count("approval_requested") == 1
        assert client2.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True
        state2 = app2.state.agent_runtime_service.runtime.get_thread_state(run_id)
        assert state2 is not None
        assert state2["resume_count"] == 1
        assert state2["draft_created"] is True
        assert state2["approval_created"] is True
        assert state2["usage"]["steps"] == 8
        assert state2["window_usage"]["steps"] == 6

        approve = client2.post(
            f"/api/approvals/{resumed['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert approve.status_code == 200, approve.text
        assert approve.json()["task_state"] == "awaiting_payment"
        orders = _fixture_audit_items(real_fixture, event_type="order_created")
        assert len(orders) == 1
        assert orders[0]["idempotency_key"] == resumed["draft"]["idempotency_key"]
        fixture_verify = httpx.get(f"{real_fixture.base_url}/api/audit/verify", timeout=5.0)
        assert fixture_verify.json()["valid"] is True
        assert client2.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True
    _clear_backend_tables(migrated_db)


def test_mysql_resume_crash_after_db_switch_retry_reobserves_without_duplicates(
    migrated_db: str,
    real_fixture: FixtureServer,
) -> None:
    _clear_backend_tables(migrated_db)
    _reset_fixture(real_fixture)
    redis_url = os.environ.get("TEST_REDIS_URL", "").strip()
    if redis_url:
        _flush_rate_keys(redis_url)
    settings = _backend_settings(migrated_db, real_fixture.base_url, redis_url)

    app1 = _make_app(
        settings,
        model_provider=ScriptedModelProvider([proposal_response(DEFAULT_PROPOSAL)]),
    )
    with TestClient(app1) as client1:
        first_response = client1.post(
            "/api/agent/runs",
            json={
                "task": "buy one phone",
                "shipping": dict(TEST_SHIPPING),
                "budget": {"max_steps": 2},
            },
            headers=EMPLOYEE_HEADERS,
        )
        assert first_response.status_code == 200, first_response.text
        first = first_response.json()
        run_id = first["run_id"]
        assert first["task_state"] == "paused_budget"
        service = app1.state.agent_runtime_service
        original_invoke_resume = service.runtime.invoke_resume
        crash_calls: list[str] = []

        def crash_invoke_resume(run_id_arg: str, updates: dict[str, Any]) -> Any:
            crash_calls.append(run_id_arg)
            raise SystemExit("simulated crash after DB state switch before graph")

        service.runtime.invoke_resume = crash_invoke_resume
        with pytest.raises(SystemExit):
            service.resume_agent_run(
                user=DemoUser(username="employee", role="employee"),
                run_id=run_id,
                payload=None,
            )
        assert crash_calls == [run_id]
        with app1.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            assert run.task_state == "planning"
            result_after_crash = json.loads(run.result_json)
            assert result_after_crash["resume_pending"] is True
            assert result_after_crash.get("draft") is None
            assert (
                session.scalars(select(Approval).where(Approval.run_id == run_id)).all()
                == []
            )
        state_after_crash = service.runtime.get_thread_state(run_id)
        assert state_after_crash is not None
        assert state_after_crash["status"] == "paused_budget"
        assert state_after_crash["draft_created"] is False
        assert not _fixture_audit_items(real_fixture, event_type="draft_created")
        assert not _fixture_audit_items(real_fixture, event_type="order_created")

        # planning without resume_pending must still be rejected.
        with app1.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            result_no_pending = json.loads(run.result_json)
            result_no_pending.pop("resume_pending", None)
            run.result_json = canonical_json(result_no_pending)
            session.commit()
        no_pending = client1.post(
            f"/api/agent/runs/{run_id}/resume",
            headers=EMPLOYEE_HEADERS,
            json={},
        )
        assert no_pending.status_code == 409
        assert error_type(no_pending) == "run_state_conflict"

        with app1.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            result_restored = json.loads(run.result_json)
            result_restored["resume_pending"] = True
            run.result_json = canonical_json(result_restored)
            session.commit()
        service.runtime.invoke_resume = original_invoke_resume

    # Brand-new app/checkpointer/browser instance retries the pending resume.
    app2 = _make_app(
        settings,
        model_provider=ScriptedModelProvider([proposal_response(DEFAULT_PROPOSAL)]),
    )
    assert app2 is not app1
    with TestClient(app2) as client2:
        resume = client2.post(
            f"/api/agent/runs/{run_id}/resume",
            headers=EMPLOYEE_HEADERS,
            json={
                "budget": {
                    "max_steps": 10,
                    "max_tool_calls": 20,
                    "max_tokens": 2000,
                    "max_seconds": 120,
                }
            },
        )
        assert resume.status_code == 200, resume.text
        resumed = resume.json()
        assert resumed["task_state"] == "awaiting_approval"
        assert resumed["stop_reason"] == "awaiting_approval"
        assert resumed["approval_id"]
        assert resumed["resume_count"] == 1
        assert resumed["usage"]["steps"] == 8
        assert resumed["window_usage"]["steps"] == 6
        assert resumed["usage"]["total_tokens"] == 320
        observe_steps = [step for step in resumed["steps"] if step["node"] == "observe"]
        assert len(observe_steps) == 2
        session_ids = {
            step["payload"].get("browser_session_id") for step in observe_steps
        }
        assert len(session_ids) == 2
        assert None not in session_ids
        with app2.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            assert "resume_pending" not in json.loads(run.result_json)
            approvals = session.scalars(
                select(Approval).where(Approval.run_id == run_id)
            ).all()
            assert len(approvals) == 1
        assert len(_fixture_audit_items(real_fixture, event_type="draft_created")) == 1
        assert not _fixture_audit_items(real_fixture, event_type="order_created")
        audit_types = _audit_types(app2, run_id)
        assert audit_types.count("run_resumed") == 2
        assert audit_types.count("draft_created") == 1
        assert audit_types.count("approval_requested") == 1
        assert client2.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True
        state2 = app2.state.agent_runtime_service.runtime.get_thread_state(run_id)
        assert state2 is not None
        assert state2["resume_count"] == 1
        assert state2["draft_created"] is True
        assert state2["approval_created"] is True

        # pending marker + existing draft/approval must be refused without duplicates.
        with app2.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            result_side_effect = json.loads(run.result_json)
            result_side_effect["resume_pending"] = True
            run.result_json = canonical_json(result_side_effect)
            run.task_state = "planning"
            run.run_status = "running"
            session.commit()
        side_effect_conflict = client2.post(
            f"/api/agent/runs/{run_id}/resume",
            headers=EMPLOYEE_HEADERS,
            json={},
        )
        assert side_effect_conflict.status_code == 409
        assert error_type(side_effect_conflict) == "run_state_conflict"
        assert (
            side_effect_conflict.json()["error"]["reason"]
            == "resume_pending_side_effects"
        )
        assert len(_fixture_audit_items(real_fixture, event_type="draft_created")) == 1
        with app2.state.session_factory() as session:
            approvals = session.scalars(
                select(Approval).where(Approval.run_id == run_id)
            ).all()
            assert len(approvals) == 1
        assert client2.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True
    _clear_backend_tables(migrated_db)
    if redis_url:
        _flush_rate_keys(redis_url)


def test_mysql_runtime_roles_budget_limits_conflicts_and_fixture_failure(
    migrated_db: str,
    real_fixture: FixtureServer,
    tmp_path: Path,
) -> None:
    _clear_backend_tables(migrated_db)
    _reset_fixture(real_fixture)
    redis_url = os.environ.get("TEST_REDIS_URL", "").strip()
    if redis_url:
        _flush_rate_keys(redis_url)
    settings = _backend_settings(migrated_db, real_fixture.base_url, redis_url)
    provider = ScriptedModelProvider(
        [proposal_response(DEFAULT_PROPOSAL), proposal_response(DEFAULT_PROPOSAL)]
    )
    app = _make_app(settings, model_provider=provider)
    with TestClient(app) as client:
        for headers in (MANAGER_HEADERS, FINANCE_HEADERS):
            response = client.post(
                "/api/agent/runs",
                json={"task": "buy"},
                headers=headers,
            )
            assert response.status_code == 403
            assert error_type(response) == "role_forbidden"
        unknown = client.post(
            "/api/agent/runs",
            json={"task": "buy"},
            headers={"X-Demo-User": "nobody"},
        )
        assert unknown.status_code == 401
        assert error_type(unknown) == "unknown_demo_user"
        over = client.post(
            "/api/agent/runs",
            json={"task": "buy", "budget": {"max_steps": 31}},
            headers=EMPLOYEE_HEADERS,
        )
        assert over.status_code == 422
        assert error_type(over) == "budget_exceeds_limit"
        with app.state.session_factory() as session:
            assert session.scalars(select(Run)).all() == []

        created = client.post(
            "/api/agent/runs",
            json={"task": "buy one phone", "shipping": dict(TEST_SHIPPING)},
            headers=EMPLOYEE_HEADERS,
        )
        assert created.status_code == 200, created.text
        body = created.json()
        assert body["task_state"] == "awaiting_approval"
        conflict = client.post(
            f"/api/agent/runs/{body['run_id']}/resume",
            headers=EMPLOYEE_HEADERS,
            json={},
        )
        assert conflict.status_code == 409
        assert error_type(conflict) == "run_state_conflict"
        for headers in (MANAGER_HEADERS, FINANCE_HEADERS):
            resume_forbidden = client.post(
                f"/api/agent/runs/{body['run_id']}/resume",
                headers=headers,
                json={},
            )
            assert resume_forbidden.status_code == 403
            assert error_type(resume_forbidden) == "role_forbidden"
        assert len(_fixture_audit_items(real_fixture, event_type="draft_created")) == 1
    _clear_backend_tables(migrated_db)

    # Structured failure when the configured fixture cannot be reached by the browser.
    dead_port = _free_port()
    dead_url = f"http://127.0.0.1:{dead_port}"
    dead_settings = _backend_settings(migrated_db, dead_url, redis_url)
    dead_provider = ScriptedModelProvider([proposal_response(DEFAULT_PROPOSAL)])
    dead_app = _make_app(dead_settings, model_provider=dead_provider)
    with TestClient(dead_app) as dead_client:
        response = dead_client.post(
            "/api/agent/runs",
            json={"task": "buy one phone", "shipping": dict(TEST_SHIPPING)},
            headers=EMPLOYEE_HEADERS,
        )
        assert response.status_code == 200, response.text
        failed = response.json()
        assert failed["task_state"] == "failed"
        assert failed["run_status"] == "failed"
        assert failed["error"]["error_type"]
        assert failed["approval_id"] is None
        assert failed["draft"] is None
        assert len(dead_provider.requests) == 0
        assert not _fixture_audit_items(real_fixture, event_type="order_created")
        assert "run_failed" in _audit_types(dead_app, failed["run_id"])
        assert dead_client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True
        backend_text = _backend_table_text(dead_app)
        for raw_pii in (TEST_SHIPPING["phone"], TEST_SHIPPING["address"]):
            assert raw_pii not in backend_text
    _clear_backend_tables(migrated_db)
    if redis_url:
        _flush_rate_keys(redis_url)
