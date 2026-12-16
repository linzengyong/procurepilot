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
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text

from backend.app.config import Settings
from backend.app.db import create_db_engine
from backend.app.factory import create_app
from backend.app.models import Run, Step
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


def _mysql_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip(
            "TEST_DATABASE_URL is not set; M5b MySQL integration test requires "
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
        db_path = tmp_path_factory.mktemp("fixture-m5b") / "fixture.db"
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
        chroma_persist_dir=tempfile.mkdtemp(prefix="procurepilot-m5b-chroma-"),
        automation_event_sink="null",
        automation_event_log="data/automation/test-m5b-events.jsonl",
        sse_poll_interval_seconds=0.05,
        sse_heartbeat_interval_seconds=5.0,
        sse_max_stream_seconds=2.0,
    )


def _parse_sse(text_body: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in text_body.replace("\r\n", "\n").split("\n\n"):
        if not block.strip() or block.lstrip().startswith(":"):
            continue
        event_name = None
        event_id = None
        data_lines: list[str] = []
        for line in block.split("\n"):
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("id:"):
                event_id = int(line.split(":", 1)[1].strip())
            elif line.startswith("data:"):
                data_lines.append(line.split(":", 1)[1].lstrip())
        data = json.loads("\n".join(data_lines))
        events.append({"id": event_id, "event": event_name, "data": data})
    return events


def _wait_for_state(
    client: TestClient, run_id: str, states: set[str], timeout: float = 20.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS)
        assert response.status_code == 200, response.text
        last = response.json()
        if last["run"]["task_state"] in states:
            return last
        time.sleep(0.05)
    raise AssertionError(
        f"run {run_id} did not reach {states}; last state={last.get('run', {}).get('task_state')}"
    )


def test_m5b_mysql_async_sse_reconnect_and_approval_flow(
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
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/agent/runs/async",
                json={
                    "task": "给新同事采购一台 3000-4000 元的安卓手机",
                    "shipping": dict(TEST_SHIPPING),
                    "invoice": dict(TEST_INVOICE),
                },
                headers=EMPLOYEE_HEADERS,
            )
            assert created.status_code == 202, created.text
            created_body = created.json()
            run_id = created_body["run_id"]
            assert created_body["task_state"] == "planning"
            assert created_body["run_status"] == "running"
            assert created_body["stop_reason"] is None
            assert created_body["events_url"] == f"/api/runs/{run_id}/events"
            assert "approval_card" not in created_body
            assert "recommendation" not in created_body

            detail = _wait_for_state(client, run_id, {"awaiting_approval"})
            assert detail["run"]["task_state"] == "awaiting_approval"
            approval_id = detail["approval"]["approval_id"]
            approval_card = detail["approval_card"]
            assert approval_card["approval_id"] == approval_id
            assert approval_card["status"] == "pending"
            assert approval_card["shipping"]["phone"] == "138****1234"
            assert detail["policy_citations"]

            # SSE initial replay + snapshot + done on the stable awaiting_approval run.
            events_response = client.get(
                f"/api/runs/{run_id}/events", headers=FINANCE_HEADERS
            )
            assert events_response.status_code == 200, events_response.text
            content_type = events_response.headers.get("content-type", "")
            assert content_type.startswith("text/event-stream")
            assert "charset=utf-8" in content_type.lower()
            assert events_response.headers.get("cache-control") == "no-cache, no-transform"
            assert events_response.headers.get("x-accel-buffering") == "no"
            events = _parse_sse(events_response.text)
            step_events = [event for event in events if event["event"] == "step"]
            snapshots = [event for event in events if event["event"] == "snapshot"]
            dones = [event for event in events if event["event"] == "done"]
            assert len(step_events) == len(detail["steps"])
            assert [event["id"] for event in step_events] == list(
                range(1, len(step_events) + 1)
            )
            assert len(snapshots) == 1 and len(dones) == 1
            assert events[-1]["event"] == "done"
            assert snapshots[0]["id"] == step_events[-1]["id"]
            snapshot_data = snapshots[0]["data"]
            assert snapshot_data["run"]["task_state"] == "awaiting_approval"
            assert snapshot_data["approval"]["approval_id"] == approval_id
            assert snapshot_data["approval_card"]["approval_id"] == approval_id
            assert snapshot_data["recommendation"]["sku"] == "NS-A1"
            assert "jti" not in snapshot_data["approval"]
            assert snapshot_data["order"] is None
            assert snapshot_data["policy_citations"]
            assert all(
                citation["version"] == "v1" and citation["status"] == "active"
                for citation in snapshot_data["policy_citations"]
            )

            # Last-Event-ID skips seen steps but still sends snapshot + done.
            mid = client.get(
                f"/api/runs/{run_id}/events",
                headers={**FINANCE_HEADERS, "Last-Event-ID": "2"},
            )
            assert mid.status_code == 200
            mid_events = _parse_sse(mid.text)
            mid_step_ids = [
                event["data"]["step"]["step_no"]
                for event in mid_events
                if event["event"] == "step"
            ]
            assert mid_step_ids == list(range(3, len(step_events) + 1))
            assert [e["event"] for e in mid_events[-2:]] == ["snapshot", "done"]
            future = client.get(
                f"/api/runs/{run_id}/events",
                headers={**FINANCE_HEADERS, "Last-Event-ID": "9999"},
            )
            assert future.status_code == 200
            future_events = _parse_sse(future.text)
            assert [e for e in future_events if e["event"] == "step"] == []
            assert [e["event"] for e in future_events[-2:]] == ["snapshot", "done"]
            invalid_id = client.get(
                f"/api/runs/{run_id}/events",
                headers={**FINANCE_HEADERS, "Last-Event-ID": "not-a-number"},
            )
            assert invalid_id.status_code == 400
            assert invalid_id.json()["error"]["error_type"] == "invalid_last_event_id"

            # Manager approves through the same API; SSE reconnect projects new steps + order.
            approve = client.post(
                f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
            )
            assert approve.status_code == 200, approve.text
            approved = approve.json()
            assert approved["task_state"] == "awaiting_payment"
            order_id = approved["order"]["order_id"]
            assert approved["order"]["expected_total"] == "3299.00"

            last_step_no = max(step["step_no"] for step in detail["steps"])
            with app.state.session_factory() as session:
                run = session.get(Run, run_id)
                assert run is not None and run.task_state == "awaiting_payment"
                rows = session.scalars(
                    select(Step)
                    .where(Step.run_id == run_id)
                    .order_by(Step.step_no.asc())
                ).all()
                db_payloads = [json.loads(row.payload_json) for row in rows]
                jti_value = next(
                    str(payload["jti"])
                    for payload in db_payloads
                    if isinstance(payload, dict) and payload.get("jti")
                )
                assert jti_value
                assert len(rows) > len(detail["steps"])
                latest_step_no = rows[-1].step_no

            after = client.get(
                f"/api/runs/{run_id}/events",
                headers={**FINANCE_HEADERS, "Last-Event-ID": str(last_step_no)},
            )
            assert after.status_code == 200
            after_events = _parse_sse(after.text)
            after_step_events = [e for e in after_events if e["event"] == "step"]
            assert [e["data"]["step"]["step_no"] for e in after_step_events] == list(
                range(last_step_no + 1, latest_step_no + 1)
            )
            approve_steps = [
                e
                for e in after_step_events
                if e["data"]["step"]["action"] == "approve"
            ]
            assert len(approve_steps) == 1
            assert "jti" not in approve_steps[0]["data"]["step"]["payload"]
            after_snapshot = next(e["data"] for e in after_events if e["event"] == "snapshot")
            after_done = next(e["data"] for e in after_events if e["event"] == "done")
            assert after_snapshot["run"]["task_state"] == "awaiting_payment"
            assert after_snapshot["approval"]["decision"] == "approved"
            assert after_snapshot["order"]["order_id"] == order_id
            assert after_snapshot["order"]["status"] == "awaiting_payment"
            assert after_snapshot["order"]["expected_total"] == "3299.00"
            assert after_done["task_state"] == "awaiting_payment"

            raw_sse = after.text
            for forbidden in (
                TEST_APPROVAL_KEY,
                "eyJ",
                "Bearer",
                "Authorization",
                "approval_token",
                '"jti"',
                jti_value,
                TEST_SHIPPING["phone"],
                TEST_SHIPPING["address"],
                TEST_SHIPPING["recipient"],
                TEST_INVOICE["title"],
            ):
                assert forbidden not in raw_sse, f"SSE leaked {forbidden}"

            assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]
            fixture_verify = httpx.get(
                f"{real_fixture.base_url}/api/audit/verify", timeout=5.0
            )
            assert fixture_verify.json()["valid"] is True
            fixture_orders = httpx.get(
                f"{real_fixture.base_url}/api/audit",
                params={"event_type": "order_created"},
                timeout=5.0,
            )
            assert fixture_orders.status_code == 200
            assert len(fixture_orders.json()["items"]) == 1
    finally:
        _clear_backend_tables(migrated_db)
        _flush_rate_keys(redis_url)
