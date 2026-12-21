from __future__ import annotations

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select

from backend.agent.canonical import now_iso
from backend.app.models import AuditEvent, Run, Step
from backend.app.sse import run_event_stream, sanitize_payload
from backend.model.fake import ScriptedModelProvider, proposal_response
from tests.backend.helpers import (
    EMPLOYEE_HEADERS,
    FINANCE_HEADERS,
    MANAGER_HEADERS,
    TEST_APPROVAL_KEY,
    TEST_INVOICE,
    TEST_SHIPPING,
    FakeFixtureClient,
    error_type,
)
from tests.backend.runtime_fakes import runtime_backend

DEFAULT_PROPOSAL = {
    "merchant_id": "northshop",
    "sku": "NS-A1",
    "qty": 1,
    "rationale": "Aurora A1 is compliant and within budget",
}


def _provider(count: int = 1) -> ScriptedModelProvider:
    return ScriptedModelProvider(
        [proposal_response(DEFAULT_PROPOSAL) for _ in range(count)]
    )


@dataclass
class SseEvent:
    id: int | None
    event: str | None
    data: dict[str, Any]
    raw: str


def parse_sse(text: str) -> tuple[list[SseEvent], list[str]]:
    normalized = text.replace("\r\n", "\n")
    events: list[SseEvent] = []
    comments: list[str] = []
    for block in normalized.split("\n\n"):
        if not block.strip():
            continue
        lines = block.split("\n")
        if all(line.startswith(":") for line in lines if line):
            comments.append(block)
            continue
        event_name: str | None = None
        event_id: int | None = None
        data_lines: list[str] = []
        for line in lines:
            if not line:
                continue
            if line.startswith(":"):
                continue
            field, _, value = line.partition(":")
            if value.startswith(" "):
                value = value[1:]
            if field == "event":
                event_name = value
            elif field == "id":
                event_id = int(value)
            elif field == "data":
                data_lines.append(value)
        data: dict[str, Any] = (
            json.loads("\n".join(data_lines)) if data_lines else {}
        )
        events.append(SseEvent(id=event_id, event=event_name, data=data, raw=block))
    return events, comments


def _wait_run_state(
    client: Any,
    run_id: str,
    states: set[str],
    *,
    timeout: float = 8.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS)
        assert response.status_code == 200, response.text
        last = response.json()
        if last["run"]["task_state"] in states:
            return last
        time.sleep(0.03)
    raise AssertionError(
        f"run {run_id} did not reach {states}; last state={last.get('run', {}).get('task_state')}"
    )


def _create_sync_agent_run(
    client: Any,
    *,
    task: str = "给新同事采购一台 3000-4000 元的安卓手机",
    shipping: dict[str, str] | None = None,
    invoice: dict[str, str] | None = None,
    budget: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"task": task}
    if shipping is not None:
        body["shipping"] = shipping
    if invoice is not None:
        body["invoice"] = invoice
    if budget is not None:
        body["budget"] = budget
    response = client.post("/api/agent/runs", json=body, headers=EMPLOYEE_HEADERS)
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def _events_for(
    client: Any,
    run_id: str,
    *,
    headers: dict[str, str] | None = None,
    last_event_id: str | None = None,
) -> tuple[Any, list[SseEvent], list[str]]:
    request_headers = dict(headers or FINANCE_HEADERS)
    if last_event_id is not None:
        request_headers["Last-Event-ID"] = last_event_id
    response = client.get(f"/api/runs/{run_id}/events", headers=request_headers)
    assert response.status_code == 200, response.text
    events, comments = parse_sse(response.text)
    return response, events, comments


def _raw_sse_scan_text(events: list[SseEvent]) -> str:
    return "\n\n".join(event.raw for event in events)


def _assert_sse_headers(response: Any) -> None:
    content_type = response.headers.get("content-type", "")
    assert content_type.startswith("text/event-stream")
    assert "charset=utf-8" in content_type.lower()
    assert response.headers.get("cache-control") == "no-cache, no-transform"
    assert response.headers.get("x-accel-buffering") == "no"


# ------------------------------------------------------------------ async start
def test_async_run_returns_202_then_completes_in_background_same_semantics(
    tmp_path: Path,
) -> None:
    provider = _provider(2)
    with runtime_backend(tmp_path / "async", model_provider=provider) as (
        client,
        app,
        fixture,
        _,
        _,
    ):
        body = {
            "task": "给新同事采购一台 3000-4000 元的安卓手机",
            "shipping": dict(TEST_SHIPPING),
            "invoice": dict(TEST_INVOICE),
        }
        response = client.post(
            "/api/agent/runs/async", json=body, headers=EMPLOYEE_HEADERS
        )
        assert response.status_code == 202, response.text
        created = response.json()
        run_id = created["run_id"]
        assert run_id.startswith("run_")
        assert created["task_state"] == "planning"
        assert created["run_status"] == "running"
        assert created["stop_reason"] is None
        assert created["events_url"] == f"/api/runs/{run_id}/events"
        assert created["created_at"]
        assert "approval_card" not in created
        assert "recommendation" not in created
        raw = response.text
        for raw_pii in (
            TEST_SHIPPING["phone"],
            TEST_SHIPPING["address"],
            TEST_SHIPPING["recipient"],
            TEST_INVOICE["title"],
        ):
            assert raw_pii not in raw
        assert "approval_token" not in raw

        detail = _wait_run_state(client, run_id, {"awaiting_approval"})
        assert detail["run"]["task_state"] == "awaiting_approval"
        assert detail["run"]["run_status"] == "paused"
        assert detail["run"]["stop_reason"] == "awaiting_approval"
        card = detail["approval_card"]
        assert card is not None
        assert card["status"] == "pending"
        assert card["sku"] == "NS-A1"
        assert card["expected_total"] == "3299.00"
        assert card["shipping"]["phone"] == "138****1234"
        assert detail["order"] is None
        assert detail["approval"]["decision"] == "pending"
        actions = {(step["node"], step["action"], step["status"]) for step in detail["steps"]}
        assert ("observe", "observe_fixture", "ok") in actions
        assert ("plan", "model_plan", "ok") in actions
        assert ("validate", "validate_policy", "ok") in actions
        assert ("act", "create_draft", "ok") in actions
        assert ("approval_gate", "request_approval", "pending") in actions
        assert ("finish", "finish_run", "ok") in actions
        assert fixture.call_count("POST /api/drafts") == 1
        assert fixture.call_count("POST /api/orders") == 0
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True

        # Synchronous endpoint behavior is unchanged and shares the same runtime path.
        sync_response = client.post(
            "/api/agent/runs",
            json={"task": "再采购一台手机"},
            headers=EMPLOYEE_HEADERS,
        )
        assert sync_response.status_code == 200, sync_response.text
        sync_body = sync_response.json()
        assert sync_body["run_id"] != run_id
        assert sync_body["task_state"] == "awaiting_approval"
        assert sync_body["approval_card"]["approval_id"] == sync_body["approval_id"]
        assert sync_body["recommendation"]["sku"] == "NS-A1"
        assert fixture.call_count("POST /api/drafts") == 2
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True


def test_async_run_roles_validation_and_rate_limit(tmp_path: Path) -> None:
    with runtime_backend(
        tmp_path / "roles",
        model_provider=_provider(1),
        settings_overrides={"rate_limit_create_run_max": 1},
    ) as (client, _app, _fixture, _, _):
        body = {"task": "采购一台手机"}
        missing = client.post("/api/agent/runs/async", json=body)
        assert missing.status_code == 401
        assert error_type(missing) == "demo_user_required"
        for headers in (MANAGER_HEADERS, FINANCE_HEADERS):
            forbidden = client.post(
                "/api/agent/runs/async", json=body, headers=headers
            )
            assert forbidden.status_code == 403
            assert error_type(forbidden) == "role_forbidden"
        unknown = client.post(
            "/api/agent/runs/async", json=body, headers={"X-Demo-User": "intruder"}
        )
        assert unknown.status_code == 401
        assert error_type(unknown) == "unknown_demo_user"
        invalid = client.post(
            "/api/agent/runs/async",
            json={"task": "   "},
            headers=EMPLOYEE_HEADERS,
        )
        assert invalid.status_code == 422
        assert error_type(invalid) == "validation_error"

        first = client.post("/api/agent/runs/async", json=body, headers=EMPLOYEE_HEADERS)
        assert first.status_code == 202, first.text
        _wait_run_state(client, first.json()["run_id"], {"awaiting_approval"})
        limited = client.post("/api/agent/runs/async", json=body, headers=EMPLOYEE_HEADERS)
        assert limited.status_code == 429
        assert error_type(limited) == "rate_limited"


def test_async_background_exception_marks_run_failed_safely(tmp_path: Path) -> None:
    secret = "sk-test-background-secret approval_token=must-not-leak"

    def exploding_runner(run_id: str, actor: str, initial_state: dict[str, Any]) -> None:
        raise RuntimeError(secret)

    with runtime_backend(
        tmp_path / "runner-error", background_runner=exploding_runner
    ) as (client, app, _fixture, _, _):
        response = client.post(
            "/api/agent/runs/async",
            json={"task": "采购一台手机"},
            headers=EMPLOYEE_HEADERS,
        )
        assert response.status_code == 202, response.text
        run_id = response.json()["run_id"]
        detail = _wait_run_state(client, run_id, {"failed"})
        assert detail["run"]["task_state"] == "failed"
        assert detail["run"]["stop_reason"] == "background_worker_error"
        assert detail["order"] is None
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            assert run.task_state == "failed"
            result = json.loads(run.result_json)
            assert result["error"]["error_type"] == "background_worker_error"
            assert "RuntimeError" in result["error"]["message"]
            assert secret not in run.result_json
            assert secret not in (run.budget_json or "")
            events = session.scalars(
                select(AuditEvent).where(AuditEvent.run_id == run_id)
            ).all()
            assert "run_failed" in [event.event_type for event in events]
            steps = session.scalars(
                select(Step).where(Step.run_id == run_id).order_by(Step.step_no.asc())
            ).all()
            assert steps and steps[-1].action == "finish_run"
            assert steps[-1].status == "failed"
            assert all(secret not in step.payload_json for step in steps)
            assert all(secret not in event.details_json for event in events)
        raw_detail = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS).text
        assert secret not in raw_detail
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True


def test_async_runtime_unexpected_exception_marks_failed_safely(tmp_path: Path) -> None:
    secret = "Bearer sk-test-unexpected-exception-secret"

    with runtime_backend(tmp_path / "runtime-error", model_provider=_provider(1)) as (
        client,
        app,
        _fixture,
        _,
        _,
    ):
        runtime = app.state.agent_runtime_service.runtime

        def exploding_invoke(_state: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError(secret)

        runtime.invoke_initial = exploding_invoke
        response = client.post(
            "/api/agent/runs/async",
            json={"task": "采购一台手机"},
            headers=EMPLOYEE_HEADERS,
        )
        assert response.status_code == 202
        run_id = response.json()["run_id"]
        detail = _wait_run_state(client, run_id, {"failed"})
        assert detail["run"]["task_state"] == "failed"
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            result = json.loads(run.result_json)
            assert result["error"]["error_type"] == "runtime_internal_error"
            assert "RuntimeError" in result["error"]["message"]
            assert secret not in run.result_json
        detail_text = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS).text
        assert secret not in detail_text
        assert "eyJ" not in detail_text
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True


def test_async_dispatch_failure_marks_failed_and_returns_structured_503(
    tmp_path: Path,
) -> None:
    closed_executor = ThreadPoolExecutor(max_workers=1)
    closed_executor.shutdown(wait=True)
    with runtime_backend(
        tmp_path / "dispatch-fail",
        model_provider=_provider(1),
        run_executor=closed_executor,
    ) as (client, app, fixture, _, _):
        response = client.post(
            "/api/agent/runs/async",
            json={"task": "采购一台手机"},
            headers=EMPLOYEE_HEADERS,
        )
        assert response.status_code == 503, response.text
        body = response.json()
        assert body["error"]["error_type"] == "run_dispatch_failed"
        assert body["error"]["retryable"] is True
        run_id = body["error"]["run_id"]
        assert body["run"]["task_state"] == "failed"
        detail = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS)
        assert detail.status_code == 200
        payload = detail.json()
        assert payload["run"]["task_state"] == "failed"
        assert payload["run"]["stop_reason"] == "run_dispatch_failed"
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            assert run.task_state == "failed"
            result = json.loads(run.result_json)
            assert result["error"]["error_type"] == "run_dispatch_failed"
        assert fixture.call_count("POST /api/drafts") == 0
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True


class _LockedFixtureClient(FakeFixtureClient):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._lock = threading.Lock()

    def create_draft(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            return super().create_draft(payload)

    def reconfirm_draft(self, draft_id: str) -> dict[str, Any]:
        with self._lock:
            return super().reconfirm_draft(draft_id)


def test_async_concurrent_requests_do_not_cross_contaminate(tmp_path: Path) -> None:
    locked_fixture = _LockedFixtureClient(secret=TEST_APPROVAL_KEY)
    with runtime_backend(
        tmp_path / "concurrent",
        model_provider=_provider(3),
        fixture_client=locked_fixture,
    ) as (client, app, fixture, _, _):
        def create(index: int) -> str:
            response = client.post(
                "/api/agent/runs/async",
                json={"task": f"并发采购手机 {index}"},
                headers=EMPLOYEE_HEADERS,
            )
            assert response.status_code == 202, response.text
            return str(response.json()["run_id"])

        with ThreadPoolExecutor(max_workers=3) as pool:
            run_ids = list(pool.map(create, [1, 2, 3]))
        assert len(set(run_ids)) == 3
        details = [
            _wait_run_state(client, run_id, {"awaiting_approval"}) for run_id in run_ids
        ]
        approval_ids = [detail["approval"]["approval_id"] for detail in details]
        assert len(set(approval_ids)) == 3
        draft_ids = [detail["run"]["draft"]["draft_id"] for detail in details]
        assert len(set(draft_ids)) == 3
        assert all(
            detail["run"]["task_state"] == "awaiting_approval" for detail in details
        )
        assert fixture.call_count("POST /api/drafts") == 3
        with app.state.session_factory() as session:
            for detail in details:
                run_id = detail["run"]["run_id"]
                db_steps = session.scalars(
                    select(Step).where(Step.run_id == run_id).order_by(Step.step_no.asc())
                ).all()
                assert [step.step_no for step in db_steps] == list(
                    range(1, len(db_steps) + 1)
                )
                assert len(db_steps) == len(detail["steps"])
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True


# ------------------------------------------------------------------------- SSE
def test_sse_payload_sanitizer_removes_nested_secrets_and_keeps_token_counts() -> None:
    payload = {
        "approval_id": "apr_1",
        "jti": "jti_secret",
        "approval_token": "token_secret",
        "token": "token_secret_2",
        "secret": "secret_value",
        "authorization": "Bearer secret",
        "api_key": "key",
        "password": "pass",
        "total_tokens": 160,
        "prompt_tokens": 120,
        "max_tokens_per_run": 80000,
        "nested": {
            "jti": "nested-jti",
            "deep": [{"approval_token": "x", "ok": "yes", "jti": "y"}],
        },
    }
    sanitized = sanitize_payload(payload)
    assert sanitized["approval_id"] == "apr_1"
    assert sanitized["total_tokens"] == 160
    assert sanitized["prompt_tokens"] == 120
    assert sanitized["max_tokens_per_run"] == 80000
    for key in (
        "jti",
        "approval_token",
        "token",
        "secret",
        "authorization",
        "api_key",
        "password",
    ):
        assert key not in sanitized
    assert "jti" not in sanitized["nested"]
    assert sanitized["nested"]["deep"][0] == {"ok": "yes"}


def test_sse_stable_run_replay_snapshot_done_last_event_id_and_headers(
    tmp_path: Path,
) -> None:
    with runtime_backend(tmp_path / "sse-stable", model_provider=_provider(1)) as (
        client,
        app,
        fixture,
        _,
        _,
    ):
        result = _create_sync_agent_run(
            client,
            shipping=dict(TEST_SHIPPING),
            invoice=dict(TEST_INVOICE),
        )
        run_id = result["run_id"]
        approval_id = result["approval_id"]
        db_step_count = len(result["steps"])
        assert db_step_count >= 7

        response, events, _comments = _events_for(client, run_id)
        _assert_sse_headers(response)
        step_events = [event for event in events if event.event == "step"]
        snapshot_events = [event for event in events if event.event == "snapshot"]
        done_events = [event for event in events if event.event == "done"]
        assert [event.id for event in step_events] == list(range(1, db_step_count + 1))
        assert [event.data["step"]["step_no"] for event in step_events] == list(
            range(1, db_step_count + 1)
        )
        assert all(event.id == event.data["event_id"] for event in step_events)
        assert len(snapshot_events) == 1
        snapshot = snapshot_events[0].data
        assert snapshot is not None
        assert snapshot["type"] == "snapshot"
        assert snapshot["event_id"] == db_step_count
        assert snapshot_events[0].id == db_step_count
        assert snapshot["run"]["run_id"] == run_id
        assert snapshot["run"]["task_state"] == "awaiting_approval"
        assert snapshot["run"]["task"] == "给新同事采购一台 3000-4000 元的安卓手机"
        assert snapshot["approval_card"]["approval_id"] == approval_id
        assert snapshot["approval"]["approval_id"] == approval_id
        assert snapshot["approval"]["decision"] == "pending"
        assert "jti" not in snapshot["approval"]
        assert snapshot["recommendation"]["sku"] == "NS-A1"
        assert set(snapshot["recommendation"]) <= {
            "merchant_id",
            "sku",
            "qty",
            "rationale",
            "name",
            "brand",
            "price",
            "stock",
            "warranty_months",
            "lead_time_days",
            "rating",
            "source_url",
            "observed_at",
            "policy_version",
        }
        assert snapshot["policy_citations"]
        for citation in snapshot["policy_citations"]:
            assert citation["version"] == "v1"
            assert citation["status"] == "active"
            assert len(citation["excerpt"]) <= 300
        assert set(snapshot["draft"]) == {
            "draft_id",
            "merchant_id",
            "sku",
            "qty",
            "unit_price",
            "shipping_fee",
            "expected_total",
            "currency",
            "quote_version",
            "status",
            "created_at",
        }
        assert snapshot["order"] is None
        assert snapshot["error"] is None
        assert len(done_events) == 1
        done = done_events[0].data
        assert done == {
            "event_id": db_step_count,
            "type": "done",
            "run_id": run_id,
            "task_state": "awaiting_approval",
            "run_status": "paused",
            "stop_reason": "awaiting_approval",
        }
        assert done_events[0].id == db_step_count
        assert events[-1].event == "done"
        # SSE flow is read-only.
        assert client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS).json()[
            "run"
        ]["task_state"] == "awaiting_approval"
        assert fixture.call_count("POST /api/orders") == 0

        # Last-Event-ID mid-stream skips seen steps but always sends snapshot + done.
        _resp, mid_events, _ = _events_for(client, run_id, last_event_id="2")
        mid_steps = [e.data["step"]["step_no"] for e in mid_events if e.event == "step"]
        assert mid_steps == list(range(3, db_step_count + 1))
        assert [e.event for e in mid_events[-2:]] == ["snapshot", "done"]
        assert mid_events[-2].id == db_step_count
        assert mid_events[-1].id == db_step_count

        # Last-Event-ID equal to latest and future values both replay no steps.
        for header in (str(db_step_count), str(db_step_count + 100)):
            _r, seen_events, _ = _events_for(client, run_id, last_event_id=header)
            assert [e.event for e in seen_events if e.event == "step"] == []
            snap = next(e for e in seen_events if e.event == "snapshot")
            done_seen = next(e for e in seen_events if e.event == "done")
            assert snap.id == db_step_count
            assert done_seen.id == db_step_count
            assert done_seen.data["task_state"] == "awaiting_approval"

        # Invalid Last-Event-ID -> structured 400 before any stream.
        for bad in ("-1", "abc", "1.5", "  "):
            bad_response = client.get(
                f"/api/runs/{run_id}/events",
                headers={**FINANCE_HEADERS, "Last-Event-ID": bad},
            )
            assert bad_response.status_code == 400, bad
            assert error_type(bad_response) == "invalid_last_event_id"
            assert bad_response.headers.get("content-type", "").startswith(
                "application/json"
            )

        # Auth and missing run errors are structured before stream creation.
        missing_user = client.get(f"/api/runs/{run_id}/events")
        assert missing_user.status_code == 401
        assert error_type(missing_user) == "demo_user_required"
        unknown_user = client.get(
            f"/api/runs/{run_id}/events", headers={"X-Demo-User": "intruder"}
        )
        assert unknown_user.status_code == 401
        assert error_type(unknown_user) == "unknown_demo_user"
        missing_run = client.get(
            "/api/runs/run_missing/events", headers=EMPLOYEE_HEADERS
        )
        assert missing_run.status_code == 404
        assert error_type(missing_run) == "run_not_found"
        assert missing_run.headers.get("content-type", "").startswith(
            "application/json"
        )

        # Approve: steps with jti are sanitized; snapshot carries order/result metadata.
        approve = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert approve.status_code == 200, approve.text
        order = approve.json()["order"]
        with app.state.session_factory() as session:
            rows = session.scalars(
                select(Step)
                .where(Step.run_id == run_id)
                .order_by(Step.step_no.asc())
            ).all()
            raw_payloads = [json.loads(row.payload_json) for row in rows]
            jti_value = next(
                str(payload["jti"])
                for payload in raw_payloads
                if isinstance(payload, dict) and payload.get("jti")
            )
            assert jti_value
            max_step_no = rows[-1].step_no
            assert len(rows) > db_step_count
        _resp2, after_events, _ = _events_for(
            client, run_id, last_event_id=str(db_step_count)
        )
        after_step_events = [e for e in after_events if e.event == "step"]
        assert [e.data["step"]["step_no"] for e in after_step_events] == list(
            range(db_step_count + 1, max_step_no + 1)
        )
        approve_steps = [
            e for e in after_step_events if e.data["step"]["action"] == "approve"
        ]
        assert len(approve_steps) == 1
        assert "jti" not in approve_steps[0].data["step"]["payload"]
        assert approve_steps[0].data["step"]["payload"]["approval_id"] == approval_id
        after_snapshot = next(e.data for e in after_events if e.event == "snapshot")
        assert after_snapshot["run"]["task_state"] == "awaiting_payment"
        assert after_snapshot["approval"]["decision"] == "approved"
        assert after_snapshot["approval_card"]["decision"] == "approved"
        assert after_snapshot["order"]["order_id"] == order["order_id"]
        assert set(after_snapshot["order"]) == {
            "order_id",
            "status",
            "merchant_id",
            "sku",
            "qty",
            "unit_price",
            "expected_total",
            "currency",
            "quote_version",
            "created_at",
        }
        after_done = next(e.data for e in after_events if e.event == "done")
        assert after_done["task_state"] == "awaiting_payment"

        raw_text = _raw_sse_scan_text(after_events)
        forbidden = [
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
            "You are ProcurePilot's bounded procurement planner",
            "untrusted_offers",
        ]
        for item in forbidden:
            assert item not in raw_text, f"SSE leaked forbidden content: {item}"
        # Draft/order snapshots never dump shipping/invoice or payload internals.
        for key in ("shipping", "invoice", "payload_hash", "idempotency_key"):
            assert key not in after_snapshot["draft"]
            assert key not in after_snapshot["order"]


def test_sse_running_stream_increment_heartbeat_and_bounded_close(
    tmp_path: Path,
) -> None:
    with runtime_backend(
        tmp_path / "sse-running",
        settings_overrides={
            "sse_poll_interval_seconds": 0.02,
            "sse_heartbeat_interval_seconds": 0.03,
            "sse_max_stream_seconds": 0.14,
        },
        background_runner=lambda run_id, actor, initial_state: None,
    ) as (client, app, _fixture, _, _):
        created = client.post(
            "/api/agent/runs/async",
            json={"task": "运行中流式采购"},
            headers=EMPLOYEE_HEADERS,
        )
        assert created.status_code == 202
        run_id = created.json()["run_id"]
        service = app.state.agent_runtime_service

        def append_step() -> None:
            service.record_step(
                run_id,
                node="observe",
                action="observe_fixture",
                status="ok",
                duration_ms=12,
                payload={
                    "offer_count": 2,
                    "untrusted": True,
                    "jti": "hidden-jti",
                    "nested": {"approval_token": "hidden-token", "total_tokens": 12},
                },
            )

        timer = threading.Timer(0.04, append_step)
        timer.start()
        started = time.monotonic()
        response = client.get(
            f"/api/runs/{run_id}/events", headers=FINANCE_HEADERS
        )
        elapsed = time.monotonic() - started
        timer.join(timeout=2.0)
        assert response.status_code == 200
        _assert_sse_headers(response)
        assert elapsed < 2.0
        events, comments = parse_sse(response.text)
        assert comments and any(": keep-alive" in c for c in comments)
        assert all("id:" not in comment for comment in comments)
        step_events = [e for e in events if e.event == "step"]
        assert len(step_events) == 1
        assert step_events[0].id == 1
        step_payload = step_events[0].data["step"]["payload"]
        assert step_payload["offer_count"] == 2
        assert step_payload["nested"] == {"total_tokens": 12}
        assert "jti" not in step_payload
        assert "approval_token" not in step_payload["nested"]
        snapshots = [e for e in events if e.event == "snapshot"]
        assert len(snapshots) >= 2
        assert snapshots[0].id == 0
        assert snapshots[-1].id == 1
        assert [e for e in events if e.event == "done"] == []
        raw = response.text
        for forbidden in ("hidden-jti", "hidden-token", "approval_token", '"jti"'):
            assert forbidden not in raw
        # Stream is bounded by max duration; SSE is read-only.
        assert client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS).json()[
            "run"
        ]["task_state"] == "planning"


def test_sse_state_change_without_new_step_sends_snapshot_then_done(
    tmp_path: Path,
) -> None:
    with runtime_backend(
        tmp_path / "sse-state-only",
        settings_overrides={
            "sse_poll_interval_seconds": 0.02,
            "sse_heartbeat_interval_seconds": 5.0,
            "sse_max_stream_seconds": 2.0,
        },
        background_runner=lambda run_id, actor, initial_state: None,
    ) as (client, app, _fixture, _, _):
        created = client.post(
            "/api/agent/runs/async",
            json={"task": "无新步骤状态变化"},
            headers=EMPLOYEE_HEADERS,
        )
        run_id = created.json()["run_id"]

        def settle_state() -> None:
            with app.state.session_factory() as session:
                run = session.get(Run, run_id)
                assert run is not None
                run.task_state = "awaiting_user_confirmation"
                run.run_status = "paused"
                run.stop_reason = "price_changed"
                run.updated_at = now_iso()
                result = json.loads(run.result_json or "{}")
                result["approval_card"] = None
                run.result_json = json.dumps(result)
                session.commit()

        timer = threading.Timer(0.05, settle_state)
        timer.start()
        started = time.monotonic()
        response = client.get(
            f"/api/runs/{run_id}/events", headers=FINANCE_HEADERS
        )
        elapsed = time.monotonic() - started
        timer.join(timeout=2.0)
        assert response.status_code == 200
        assert elapsed < 1.5
        events, _comments = parse_sse(response.text)
        assert [e.event for e in events] == ["snapshot", "snapshot", "done"]
        assert all(e.id == 0 for e in events)
        assert events[0].data["run"]["task_state"] == "planning"
        assert events[1].data["run"]["task_state"] == "awaiting_user_confirmation"
        assert events[1].data["run"]["stop_reason"] == "price_changed"
        assert events[2].data["task_state"] == "awaiting_user_confirmation"
        assert events[2].data["stop_reason"] == "price_changed"


def test_sse_reject_reconfirm_and_approve_flows_reflect_new_steps(
    tmp_path: Path,
) -> None:
    fake = FakeFixtureClient(secret=TEST_APPROVAL_KEY, submit_mode="price_changed")
    with runtime_backend(
        tmp_path / "sse-reconfirm",
        model_provider=_provider(2),
        fixture_client=fake,
    ) as (client, app, fixture, _, _):
        result = _create_sync_agent_run(client)
        run_id = result["run_id"]
        old_approval_id = result["approval_id"]
        initial_events, _ = parse_sse(
            client.get(f"/api/runs/{run_id}/events", headers=FINANCE_HEADERS).text
        )
        initial_done = next(e for e in initial_events if e.event == "done")
        initial_last_id = str(initial_done.id)

        stale = client.post(
            f"/api/approvals/{old_approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert stale.status_code == 409
        assert error_type(stale) == "price_changed"
        _resp, stale_events, _ = _events_for(
            client, run_id, last_event_id=initial_last_id
        )
        stale_steps = [e.data["step"] for e in stale_events if e.event == "step"]
        assert any(
            step["action"] == "submit_order" and step["status"] == "error"
            for step in stale_steps
        )
        assert any(step["action"] == "await_user_reconfirmation" for step in stale_steps)
        stale_snapshot = next(e.data for e in stale_events if e.event == "snapshot")
        assert stale_snapshot["run"]["task_state"] == "awaiting_user_confirmation"
        assert stale_snapshot["run"]["stop_reason"] == "price_changed"
        assert stale_snapshot["approval"]["decision"] == "stale"
        assert stale_snapshot["approval_card"]["decision"] == "stale"
        stale_done = next(e.data for e in stale_events if e.event == "done")
        assert stale_done["task_state"] == "awaiting_user_confirmation"
        stale_last_id = str(stale_done["event_id"])

        fake.submit_mode = "normal"
        fake.product_prices["NS-A1"] = "3599.00"
        reconfirmed = client.post(
            f"/api/runs/{run_id}/reconfirm", headers=EMPLOYEE_HEADERS
        )
        assert reconfirmed.status_code == 200, reconfirmed.text
        new_approval_id = reconfirmed.json()["approval_id"]
        assert new_approval_id != old_approval_id
        _resp, new_events, _ = _events_for(
            client, run_id, last_event_id=stale_last_id
        )
        new_steps = [e.data["step"] for e in new_events if e.event == "step"]
        assert any(step["action"] == "draft_reconfirmed" for step in new_steps)
        assert any(
            step["action"] == "request_approval" and step["status"] == "pending"
            for step in new_steps
        )
        new_snapshot = next(e.data for e in new_events if e.event == "snapshot")
        assert new_snapshot["run"]["task_state"] == "awaiting_approval"
        assert new_snapshot["approval"]["approval_id"] == new_approval_id
        assert new_snapshot["approval"]["decision"] == "pending"
        assert new_snapshot["approval_card"]["approval_id"] == new_approval_id
        assert new_snapshot["draft"]["expected_total"] == "3599.00"
        new_done = next(e.data for e in new_events if e.event == "done")
        new_last_id = str(new_done["event_id"])

        approved = client.post(
            f"/api/approvals/{new_approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert approved.status_code == 200, approved.text
        _resp, approved_events, _ = _events_for(
            client, run_id, last_event_id=new_last_id
        )
        final_snapshot = next(e.data for e in approved_events if e.event == "snapshot")
        assert final_snapshot["run"]["task_state"] == "awaiting_payment"
        assert final_snapshot["approval"]["decision"] == "approved"
        assert final_snapshot["order"]["order_id"] == approved.json()["order"]["order_id"]
        assert final_snapshot["order"]["expected_total"] == "3599.00"
        assert next(e.data for e in approved_events if e.event == "done")[
            "task_state"
        ] == "awaiting_payment"
        assert fixture.call_count("POST /api/orders") == 2
        assert len(fixture.orders) == 1

        # Separate run rejection flow -> rejected snapshot, no order.
        fake.submit_mode = "normal"
        reject_result = _create_sync_agent_run(client)
        reject_run_id = reject_result["run_id"]
        reject_approval_id = reject_result["approval_id"]
        rejected = client.post(
            f"/api/approvals/{reject_approval_id}/reject",
            headers=MANAGER_HEADERS,
            json={"reason": "not needed"},
        )
        assert rejected.status_code == 200, rejected.text
        reject_events, _ = parse_sse(
            client.get(
                f"/api/runs/{reject_run_id}/events", headers=FINANCE_HEADERS
            ).text
        )
        reject_snapshot = next(e.data for e in reject_events if e.event == "snapshot")
        assert reject_snapshot["run"]["task_state"] == "rejected"
        assert reject_snapshot["approval"]["decision"] == "rejected"
        assert reject_snapshot["approval"]["reason"] == "not needed"
        assert reject_snapshot["approval_card"]["decision"] == "rejected"
        assert reject_snapshot["order"] is None
        reject_done = next(e.data for e in reject_events if e.event == "done")
        assert reject_done["task_state"] == "rejected"
        assert reject_events[-1].event == "done"
        assert "jti" not in json.dumps(reject_snapshot["approval"])
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True


def test_sse_expired_settle_and_paused_budget_resume_reconnect(tmp_path: Path) -> None:
    clock = [1000.0]
    with runtime_backend(
        tmp_path / "sse-expired",
        model_provider=_provider(1),
        settings_overrides={"approval_timeout_seconds": 600},
        clock=lambda: clock[0],
    ) as (client, _app, _fixture, _, _):
        created = _create_sync_agent_run(client)
        run_id = created["run_id"]
        initial_events, _ = parse_sse(
            client.get(f"/api/runs/{run_id}/events", headers=FINANCE_HEADERS).text
        )
        initial_done = next(e for e in initial_events if e.event == "done")
        last_id = str(initial_done.id)
        clock[0] = 1601.0
        settled = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS)
        assert settled.status_code == 200
        assert settled.json()["run"]["task_state"] == "rejected"
        _resp, expired_events, _ = _events_for(client, run_id, last_event_id=last_id)
        expired_steps = [e.data["step"] for e in expired_events if e.event == "step"]
        assert any(
            step["action"] == "approval_timeout" and step["status"] == "expired"
            for step in expired_steps
        )
        expired_snapshot = next(e.data for e in expired_events if e.event == "snapshot")
        assert expired_snapshot["run"]["task_state"] == "rejected"
        assert expired_snapshot["run"]["stop_reason"] == "approval_expired"
        assert expired_snapshot["approval"]["decision"] == "rejected"
        assert expired_snapshot["approval"]["reason"] == "approval_expired"
        assert expired_snapshot["approval_card"]["reason"] == "approval_expired"
        assert expired_snapshot["order"] is None
        assert next(e.data for e in expired_events if e.event == "done")[
            "task_state"
        ] == "rejected"

    with runtime_backend(
        tmp_path / "sse-budget",
        model_provider=_provider(2),
    ) as (client, _app, fixture, _, _):
        paused = _create_sync_agent_run(client, budget={"max_steps": 2})
        run_id = paused["run_id"]
        assert paused["task_state"] == "paused_budget"
        initial_events, _ = parse_sse(
            client.get(f"/api/runs/{run_id}/events", headers=FINANCE_HEADERS).text
        )
        paused_snapshot = next(e.data for e in initial_events if e.event == "snapshot")
        assert paused_snapshot["run"]["task_state"] == "paused_budget"
        assert paused_snapshot["run"]["stop_reason"] == "budget_exhausted"
        paused_done = next(e.data for e in initial_events if e.event == "done")
        assert paused_done["task_state"] == "paused_budget"
        last_id = str(paused_done["event_id"])

        resumed = client.post(
            f"/api/agent/runs/{run_id}/resume", headers=EMPLOYEE_HEADERS, json={}
        )
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["task_state"] == "awaiting_approval"
        _resp, resumed_events, _ = _events_for(
            client, run_id, last_event_id=last_id
        )
        resumed_steps = [e.data["step"] for e in resumed_events if e.event == "step"]
        assert any(step["action"] == "resume_run" for step in resumed_steps)
        assert any(step["action"] == "observe_fixture" for step in resumed_steps)
        resumed_snapshot = next(e.data for e in resumed_events if e.event == "snapshot")
        assert resumed_snapshot["run"]["task_state"] == "awaiting_approval"
        assert resumed_snapshot["approval"]["decision"] == "pending"
        assert resumed_snapshot["approval_card"]["approval_id"] == resumed.json()["approval_id"]
        assert resumed_snapshot["order"] is None
        assert next(e.data for e in resumed_events if e.event == "done")[
            "task_state"
        ] == "awaiting_approval"
        assert fixture.call_count("POST /api/drafts") == 1
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True


def test_sse_stream_cancellation_cleans_up_without_hanging(tmp_path: Path) -> None:
    with runtime_backend(
        tmp_path / "sse-cancel",
        settings_overrides={
            "sse_poll_interval_seconds": 0.03,
            "sse_heartbeat_interval_seconds": 0.05,
            "sse_max_stream_seconds": 30.0,
        },
        background_runner=lambda run_id, actor, initial_state: None,
    ) as (client, app, _fixture, _, _):
        created = client.post(
            "/api/agent/runs/async",
            json={"task": "取消流测试"},
            headers=EMPLOYEE_HEADERS,
        )
        assert created.status_code == 202
        run_id = created.json()["run_id"]

        async def cancel_after_first_event() -> None:
            stream = run_event_stream(
                session_factory=app.state.session_factory,
                run_id=run_id,
                last_event_id=0,
                poll_interval=0.03,
                heartbeat_interval=0.05,
                max_stream_seconds=30.0,
            )
            first = await stream.__anext__()
            assert "event: snapshot" in first
            await asyncio.wait_for(stream.aclose(), timeout=1.0)

        started = time.monotonic()
        asyncio.run(cancel_after_first_event())
        assert time.monotonic() - started < 1.5


def test_sse_transient_awaiting_user_confirmation_keeps_stream_until_finalize(
    tmp_path: Path,
) -> None:
    with runtime_backend(
        tmp_path / "sse-transient-confirmation",
        settings_overrides={
            "sse_poll_interval_seconds": 0.02,
            "sse_heartbeat_interval_seconds": 5.0,
            "sse_max_stream_seconds": 2.0,
        },
        background_runner=lambda run_id, actor, initial_state: None,
    ) as (client, app, _fixture, _, _):
        created = client.post(
            "/api/agent/runs/async",
            json={"task": "瞬态待确认不提前结束 SSE"},
            headers=EMPLOYEE_HEADERS,
        )
        assert created.status_code == 202
        run_id = created.json()["run_id"]

        def set_state(task_state: str, stop_reason: str | None) -> None:
            with app.state.session_factory() as session:
                run = session.get(Run, run_id)
                assert run is not None
                run.task_state = task_state
                run.run_status = "paused"
                run.stop_reason = stop_reason
                run.updated_at = now_iso()
                session.commit()

        def transition() -> None:
            time.sleep(0.04)
            # Normal async creation briefly passes through headless confirmation
            # with a pending approval before finish finalizes awaiting_approval.
            set_state("awaiting_user_confirmation", None)
            time.sleep(0.16)
            set_state("awaiting_approval", "awaiting_approval")

        worker = threading.Thread(target=transition, daemon=True)
        worker.start()
        started = time.monotonic()
        response = client.get(f"/api/runs/{run_id}/events", headers=FINANCE_HEADERS)
        elapsed = time.monotonic() - started
        worker.join(timeout=2.0)
        assert response.status_code == 200
        assert elapsed < 1.5
        events, _comments = parse_sse(response.text)
        assert [e.event for e in events] == [
            "snapshot",
            "snapshot",
            "snapshot",
            "done",
        ]
        assert [e.data["run"]["task_state"] for e in events[:3]] == [
            "planning",
            "awaiting_user_confirmation",
            "awaiting_approval",
        ]
        assert events[1].data["run"]["stop_reason"] is None
        assert events[1].data["run"]["run_status"] == "paused"
        done = events[-1].data
        assert done["task_state"] == "awaiting_approval"
        assert done["stop_reason"] == "awaiting_approval"
