from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.factory import create_app
from backend.app.fixture_client import FixtureErrorResponse, FixtureUnavailableError
from backend.app.models import (
    Approval,
    AuditEvent,
    Base,
    Run,
    Step,
)
from backend.app.redis_client import InMemoryRateLimiter
from tests.backend.helpers import (
    EMPLOYEE_HEADERS,
    FINANCE_HEADERS,
    MANAGER_HEADERS,
    TEST_INVOICE,
    TEST_SHIPPING,
    FakeFixtureClient,
    error_type,
    make_backend_settings,
    run_body,
    sqlite_backend,
)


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


def _all_backend_table_text(app: Any) -> str:
    chunks: list[str] = []
    with app.state.session_factory() as session:
        for table in Base.metadata.sorted_tables:
            rows = session.execute(select(table)).mappings().all()
            for row in rows:
                chunks.append(" ".join(str(value) for value in row.values()))
    return "\n".join(chunks)


def _audit_types(app: Any, run_id: str) -> list[str]:
    with app.state.session_factory() as session:
        rows = session.scalars(
            select(AuditEvent).where(AuditEvent.run_id == run_id).order_by(AuditEvent.id.asc())
        ).all()
        return [row.event_type for row in rows]


def test_api_happy_path_create_approve_verify(tmp_path: Path) -> None:
    with sqlite_backend(tmp_path) as (client, app, fake):
        created = _create_run(client, sku="NS-A1")
        run_id = created["run_id"]
        approval_id = created["approval_id"]
        assert created["task_state"] == "awaiting_approval"
        assert created["run_status"] == "paused"
        assert created["stop_reason"] == "awaiting_approval"
        assert created["draft"]["sku"] == "NS-A1"
        assert created["draft"]["expected_total"] == "3299.00"
        assert created["approval"]["decision"] == "pending"
        assert created["approval"]["amount"] == "3299.00"
        assert created["approval"]["approver_id"] is None
        assert fake.call_count("POST /api/drafts") == 1
        assert fake.call_count("POST /api/orders") == 0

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
        assert approved["replayed"] is False
        assert approved["order"]["order_id"].startswith("order_fake_")
        assert approved["order"]["status"] == "awaiting_payment"
        assert approved["order"]["expected_total"] == "3299.00"
        assert fake.call_count("POST /api/orders") == 1
        assert fake.call_count("GET /api/orders/{id}") == 1
        assert fake.call_count("GET /api/orders?idempotency_key") == 0
        token = fake.last_token
        assert token is not None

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
            assert [step.step_no for step in steps] == list(range(1, len(steps) + 1))
            actions = {(step.node, step.action, step.status) for step in steps}
            assert ("scripted_agent", "plan_draft", "ok") in actions
            assert ("tool_gateway", "create_draft", "ok") in actions
            assert ("approval_gate", "request_approval", "pending") in actions
            assert ("approval_gate", "approve", "ok") in actions
            assert ("tool_gateway", "submit_order", "ok") in actions
            assert ("tool_gateway", "verify_order", "ok") in actions

        event_types = _audit_types(app, run_id)
        assert event_types[:3] == ["run_created", "draft_created", "approval_requested"]
        for required in ("approval_approved", "order_submitted", "order_verified"):
            assert required in event_types
        verified = client.get("/api/audit/verify", headers=EMPLOYEE_HEADERS)
        assert verified.status_code == 200
        assert verified.json() == {"valid": True, "count": len(event_types)}

        detail_response = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS)
        assert detail_response.status_code == 200
        detail = detail_response.json()
        assert detail["run"]["run_id"] == run_id
        assert detail["run"]["task_state"] == "awaiting_payment"
        assert detail["run"]["draft"]["draft_id"] == created["draft"]["draft_id"]
        assert detail["approval"]["approval_id"] == approval_id
        assert detail["approval"]["decision"] == "approved"
        assert detail["approval"]["approver_id"] == "manager"
        assert "jti" in detail["approval"]
        assert detail["order"]["order_id"] == approved["order"]["order_id"]
        assert "approval_token" not in detail_response.text
        assert token not in detail_response.text
        assert len(detail["steps"]) >= 6

        dumped = json.dumps(detail)
        assert token not in dumped

        all_text = _all_backend_table_text(app)
        assert token not in all_text
        for raw_pii in (
            TEST_SHIPPING["phone"],
            TEST_SHIPPING["address"],
            TEST_SHIPPING["recipient"],
            TEST_INVOICE["title"],
        ):
            assert raw_pii not in all_text
        assert "138****1234" in all_text
        assert "张*" in all_text
        assert "sha256:" in all_text


@pytest.mark.parametrize("submit_mode", ["timeout_found", "transport_timeout_found"])
def test_api_submit_timeout_reconciles_found_without_resubmit(
    tmp_path: Path, submit_mode: str
) -> None:
    fake = FakeFixtureClient(secret="test-hmac-key-m1b1-0001", submit_mode=submit_mode)
    with sqlite_backend(tmp_path, fake=fake) as (client, app, fake_client):
        created = _create_run(client)
        run_id = created["run_id"]
        approval_id = created["approval_id"]
        response = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["task_state"] == "awaiting_payment"
        assert body["stop_reason"] == "awaiting_payment"
        assert body["order"]["status"] == "awaiting_payment"
        assert fake_client.call_count("POST /api/orders") == 1
        assert fake_client.call_count("GET /api/orders?idempotency_key") == 1
        assert fake_client.call_count("GET /api/orders/{id}") == 0

        with app.state.session_factory() as session:
            steps = session.scalars(
                select(Step).where(Step.run_id == run_id).order_by(Step.step_no.asc())
            ).all()
            by_action = {(step.action, step.status) for step in steps}
            assert ("submit_order", "unknown") in by_action
            assert ("reconcile_order", "ok") in by_action
        event_types = _audit_types(app, run_id)
        assert "order_submit_unknown" in event_types
        assert "order_reconciled" in event_types
        assert "order_submitted" not in event_types
        assert "run_failed" not in event_types
        assert client.get("/api/audit/verify", headers=EMPLOYEE_HEADERS).json()["valid"] is True

        replay = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert replay.status_code == 200
        replay_body = replay.json()
        assert replay_body["replayed"] is True
        assert replay_body["order"]["order_id"] == body["order"]["order_id"]
        assert fake_client.call_count("POST /api/orders") == 1
        assert _audit_types(app, run_id).count("order_reconciled") == 1


def test_api_submit_timeout_not_found_marks_failed_without_resubmit(tmp_path: Path) -> None:
    fake = FakeFixtureClient(secret="test-hmac-key-m1b1-0001", submit_mode="timeout_not_found")
    with sqlite_backend(tmp_path, fake=fake) as (client, app, fake_client):
        created = _create_run(client)
        run_id = created["run_id"]
        approval_id = created["approval_id"]
        response = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert response.status_code == 502, response.text
        body = response.json()
        assert body["error"]["error_type"] == "order_not_found_after_timeout"
        assert body["run"]["task_state"] == "failed"
        assert body["run"]["run_status"] == "failed"
        assert body["error"]["task_state"] == "failed"
        assert fake_client.call_count("POST /api/orders") == 1
        assert fake_client.call_count("GET /api/orders?idempotency_key") == 1
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert run is not None and run.task_state == "failed"
            assert run.stop_reason == "order_not_found_after_timeout"
            assert approval.decision == "failed"
            assert approval.reason == "order_not_found_after_timeout"
            assert approval.jti is not None
            assert approval.approver_id == "manager"
            steps = session.scalars(
                select(Step).where(Step.run_id == run_id).order_by(Step.step_no.asc())
            ).all()
            by_action = {(step.action, step.status) for step in steps}
            assert ("submit_order", "unknown") in by_action
            assert ("reconcile_order", "not_found") in by_action
        assert "run_failed" in _audit_types(app, run_id)
        assert client.get("/api/audit/verify", headers=EMPLOYEE_HEADERS).json()["valid"] is True
        replay = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert replay.status_code == 409
        assert error_type(replay) == "approval_failed"
        assert replay.json()["run"]["task_state"] == "failed"
        assert replay.json()["error"]["approval_decision"] == "failed"
        assert fake_client.call_count("POST /api/orders") == 1
        assert fake_client.call_count("GET /api/orders?idempotency_key") == 1


def test_api_submit_transport_unreachable_stays_reconciling(tmp_path: Path) -> None:
    fake = FakeFixtureClient(secret="test-hmac-key-m1b1-0001", submit_mode="transport_unreachable")
    with sqlite_backend(tmp_path, fake=fake) as (client, app, fake_client):
        created = _create_run(client)
        run_id = created["run_id"]
        approval_id = created["approval_id"]
        response = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert response.status_code == 503, response.text
        body = response.json()
        assert body["error"]["error_type"] == "fixture_unavailable"
        assert body["error"]["retryable"] is True
        assert body["run"]["task_state"] == "reconciling"
        assert body["run"]["stop_reason"] == "fixture_unavailable"
        assert fake_client.call_count("POST /api/orders") == 1
        assert fake_client.call_count("GET /api/orders?idempotency_key") == 1
        event_types = _audit_types(app, run_id)
        assert "order_submit_unknown" in event_types
        assert "reconcile_failed" in event_types
        assert "run_failed" not in event_types
        replay = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert replay.status_code == 503
        replay_body = replay.json()
        assert replay_body["error"]["error_type"] == "fixture_unavailable"
        assert replay_body["error"]["retryable"] is True
        assert replay_body["run"]["task_state"] == "reconciling"
        assert replay_body["error"]["approval_decision"] == "approved"
        assert fake_client.call_count("POST /api/orders") == 1
        assert fake_client.call_count("GET /api/orders?idempotency_key") == 2
        event_types = _audit_types(app, run_id)
        assert event_types.count("reconcile_failed") == 2
        assert event_types.count("order_submit_unknown") == 1
        with app.state.session_factory() as session:
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert approval.decision == "approved"


def test_api_submit_token_error_marks_run_failed(tmp_path: Path) -> None:
    fake = FakeFixtureClient(secret="test-hmac-key-m1b1-0001", submit_mode="token_error")
    with sqlite_backend(tmp_path, fake=fake) as (client, app, fake_client):
        created = _create_run(client)
        run_id = created["run_id"]
        response = client.post(
            f"/api/approvals/{created['approval_id']}/approve", headers=MANAGER_HEADERS
        )
        assert response.status_code == 403, response.text
        body = response.json()
        assert body["error"]["error_type"] == "invalid_approval_token"
        assert body["run"]["task_state"] == "failed"
        assert body["run"]["run_status"] == "failed"
        assert body["run"]["stop_reason"] == "invalid_approval_token"
        assert fake_client.call_count("POST /api/orders") == 1
        assert fake_client.call_count("GET /api/orders?idempotency_key") == 0
        with app.state.session_factory() as session:
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == created["approval_id"])
            ).one()
            assert approval.decision == "failed"
            assert approval.reason == "invalid_approval_token"
            assert approval.jti is not None
            assert approval.approver_id == "manager"
            assert approval.decided_at is not None
        event_types = _audit_types(app, run_id)
        assert event_types.count("run_failed") == 1
        assert event_types.count("approval_approved") == 1
        replay = client.post(
            f"/api/approvals/{created['approval_id']}/approve", headers=MANAGER_HEADERS
        )
        assert replay.status_code == 409
        replay_body = replay.json()
        assert replay_body["error"]["error_type"] == "approval_failed"
        assert replay_body["error"]["decision"] == "failed"
        assert replay_body["error"]["approval_decision"] == "failed"
        assert replay_body["error"]["reason"] == "invalid_approval_token"
        assert replay_body["run"]["task_state"] == "failed"
        assert fake_client.call_count("POST /api/orders") == 1
        assert _audit_types(app, run_id) == event_types


def test_api_approved_replay_crash_before_submit_recovers_with_same_jti(
    tmp_path: Path,
) -> None:
    fake = FakeFixtureClient(secret="test-hmac-key-m1b1-0001")
    fake.unexpected_before_create_error = RuntimeError("simulated crash during submit")
    with sqlite_backend(
        tmp_path, fake=fake, raise_server_exceptions=False
    ) as (client, app, fake_client):
        created = _create_run(client)
        run_id = created["run_id"]
        approval_id = created["approval_id"]
        crashed = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert crashed.status_code == 500
        assert error_type(crashed) == "internal_error"
        first_token = fake_client.last_token
        assert first_token is not None
        assert fake_client.call_count("POST /api/orders") == 1
        assert fake_client.orders == {}
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert run is not None and run.task_state == "executing"
            assert approval.decision == "approved"
            first_jti = approval.jti
            assert first_jti is not None

        recovered = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert recovered.status_code == 200, recovered.text
        body = recovered.json()
        assert body["task_state"] == "awaiting_payment"
        assert body["stop_reason"] == "awaiting_payment"
        assert body["approval_decision"] == "approved"
        assert body["approver_id"] == "manager"
        assert body["order"]["status"] == "awaiting_payment"
        assert body["order"]["order_id"].startswith("order_fake_")
        assert fake_client.last_token == first_token
        assert fake_client.call_count("POST /api/orders") == 2
        assert fake_client.call_count("GET /api/orders?idempotency_key") == 1
        assert fake_client.call_count("GET /api/orders/{id}") == 1
        assert len(fake_client.orders) == 1
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert run is not None and run.task_state == "awaiting_payment"
            assert run.stop_reason == "awaiting_payment"
            assert approval.decision == "approved"
            assert approval.jti == first_jti
            steps = session.scalars(
                select(Step).where(Step.run_id == run_id).order_by(Step.step_no.asc())
            ).all()
            assert [step.step_no for step in steps] == list(range(1, len(steps) + 1))
        event_types = _audit_types(app, run_id)
        assert event_types.count("approval_approved") == 1
        assert event_types.count("order_submitted") == 1
        assert event_types.count("order_verified") == 1
        assert event_types.count("order_reconciled") == 0
        assert event_types.count("run_failed") == 0
        assert client.get("/api/audit/verify", headers=EMPLOYEE_HEADERS).json()["valid"] is True

        replay = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert replay.status_code == 200
        replay_body = replay.json()
        assert replay_body["replayed"] is True
        assert replay_body["order"]["order_id"] == body["order"]["order_id"]
        assert fake_client.call_count("POST /api/orders") == 2
        assert len(fake_client.orders) == 1
        assert _audit_types(app, run_id) == event_types


def test_api_approved_replay_crash_after_fixture_commit_reconciles_found_order(
    tmp_path: Path,
) -> None:
    fake = FakeFixtureClient(secret="test-hmac-key-m1b1-0001")
    fake.unexpected_after_create_error = RuntimeError("simulated crash after commit")
    with sqlite_backend(
        tmp_path, fake=fake, raise_server_exceptions=False
    ) as (client, app, fake_client):
        created = _create_run(client)
        run_id = created["run_id"]
        approval_id = created["approval_id"]
        crashed = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert crashed.status_code == 500
        assert len(fake_client.orders) == 1
        order_id = next(iter(fake_client.orders))
        assert fake_client.call_count("POST /api/orders") == 1
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert run is not None and run.task_state == "executing"
            assert approval.decision == "approved"
            jti = approval.jti

        recovered = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert recovered.status_code == 200, recovered.text
        body = recovered.json()
        assert body["replayed"] is True
        assert body["task_state"] == "awaiting_payment"
        assert body["stop_reason"] == "awaiting_payment"
        assert body["order"]["order_id"] == order_id
        assert fake_client.call_count("POST /api/orders") == 1
        assert fake_client.call_count("GET /api/orders?idempotency_key") == 1
        assert fake_client.call_count("GET /api/orders/{id}") == 0
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert run is not None and run.task_state == "awaiting_payment"
            assert approval.decision == "approved"
            assert approval.jti == jti
            assert approval.approver_id == "manager"
            assert approval.decided_at is not None
        event_types = _audit_types(app, run_id)
        assert event_types.count("approval_approved") == 1
        assert event_types.count("order_reconciled") == 1
        assert event_types.count("order_submitted") == 0
        assert event_types.count("order_verified") == 0
        assert event_types.count("run_failed") == 0
        assert client.get("/api/audit/verify", headers=EMPLOYEE_HEADERS).json()["valid"] is True


def test_api_approved_replay_crash_recovery_price_changed_marks_stale(
    tmp_path: Path,
) -> None:
    fake = FakeFixtureClient(secret="test-hmac-key-m1b1-0001")
    fake.unexpected_before_create_error = RuntimeError("simulated crash during submit")
    with sqlite_backend(
        tmp_path, fake=fake, raise_server_exceptions=False
    ) as (client, app, fake_client):
        created = _create_run(client, sku="NS-L5")
        run_id = created["run_id"]
        approval_id = created["approval_id"]
        crashed = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert crashed.status_code == 500
        fake_client.submit_mode = "price_changed"
        recovered = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert recovered.status_code == 409, recovered.text
        body = recovered.json()
        assert body["error"]["error_type"] == "price_changed"
        assert body["error"]["approval_decision"] == "stale"
        assert body["run"]["task_state"] == "awaiting_user_confirmation"
        assert fake_client.call_count("POST /api/orders") == 2
        assert fake_client.call_count("GET /api/orders?idempotency_key") == 1
        assert fake_client.orders == {}
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert run is not None and run.task_state == "awaiting_user_confirmation"
            assert approval.decision == "stale"
            assert approval.reason == "price_changed"
            assert approval.jti is not None
        event_types = _audit_types(app, run_id)
        assert event_types.count("approval_approved") == 1
        assert event_types.count("price_changed") == 1
        assert event_types.count("order_submitted") == 0
        assert client.get("/api/audit/verify", headers=EMPLOYEE_HEADERS).json()["valid"] is True


def test_api_approved_replay_crash_recovery_expired_fails_without_submit(
    tmp_path: Path,
) -> None:
    fake = FakeFixtureClient(secret="test-hmac-key-m1b1-0001")
    fake.unexpected_before_create_error = RuntimeError("simulated crash during submit")
    with sqlite_backend(
        tmp_path, fake=fake, raise_server_exceptions=False
    ) as (client, app, fake_client):
        created = _create_run(client)
        run_id = created["run_id"]
        approval_id = created["approval_id"]
        crashed = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert crashed.status_code == 500
        with app.state.session_factory() as session:
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            approval.expires_at = int(time.time()) - 5
            session.commit()
        expired = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert expired.status_code == 409, expired.text
        body = expired.json()
        assert body["error"]["error_type"] == "approval_expired"
        assert body["error"]["approval_decision"] == "failed"
        assert body["error"]["manual_intervention_required"] is True
        assert body["run"]["task_state"] == "failed"
        assert body["run"]["stop_reason"] == "approval_expired"
        assert fake_client.call_count("POST /api/orders") == 1
        assert fake_client.call_count("GET /api/orders?idempotency_key") == 1
        assert fake_client.orders == {}
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert run is not None and run.task_state == "failed"
            assert approval.decision == "failed"
            assert approval.reason == "approval_expired"
            assert approval.jti is not None
        assert _audit_types(app, run_id).count("run_failed") == 1
        assert client.get("/api/audit/verify", headers=EMPLOYEE_HEADERS).json()["valid"] is True


def test_api_approved_replay_reconcile_unavailable_keeps_current_state(
    tmp_path: Path,
) -> None:
    fake = FakeFixtureClient(secret="test-hmac-key-m1b1-0001")
    fake.unexpected_before_create_error = RuntimeError("simulated crash during submit")
    with sqlite_backend(
        tmp_path, fake=fake, raise_server_exceptions=False
    ) as (client, app, fake_client):
        created = _create_run(client)
        run_id = created["run_id"]
        approval_id = created["approval_id"]
        crashed = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert crashed.status_code == 500
        fake_client.reconcile_unavailable = True
        unavailable = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert unavailable.status_code == 503, unavailable.text
        body = unavailable.json()
        assert body["error"]["error_type"] == "fixture_unavailable"
        assert body["error"]["retryable"] is True
        assert body["error"]["approval_decision"] == "approved"
        assert body["run"]["task_state"] == "executing"
        assert fake_client.call_count("POST /api/orders") == 1
        assert fake_client.call_count("GET /api/orders?idempotency_key") == 1
        assert fake_client.orders == {}
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert run is not None and run.task_state == "executing"
            assert approval.decision == "approved"
        event_types = _audit_types(app, run_id)
        assert event_types.count("reconcile_failed") == 1
        assert event_types.count("run_failed") == 0
        assert client.get("/api/audit/verify", headers=EMPLOYEE_HEADERS).json()["valid"] is True


def test_api_reject_and_idempotent_replay(tmp_path: Path) -> None:
    with sqlite_backend(tmp_path) as (client, app, fake):
        created = _create_run(client)
        run_id = created["run_id"]
        approval_id = created["approval_id"]
        response = client.post(
            f"/api/approvals/{approval_id}/reject",
            headers=MANAGER_HEADERS,
            json={"reason": "not budgeted", "approver_id": "employee"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["run_id"] == run_id
        assert body["task_state"] == "rejected"
        assert body["run_status"] == "failed"
        assert body["stop_reason"] == "approval_rejected"
        assert body["approval_decision"] == "rejected"
        assert body["approver_id"] == "manager"
        assert body["reason"] == "not budgeted"
        assert body["replayed"] is False
        assert fake.call_count("POST /api/orders") == 0
        with app.state.session_factory() as session:
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert approval.decision == "rejected"
            assert approval.approver_id == "manager"
            assert approval.reason == "not budgeted"
            assert approval.jti is None
            assert approval.decided_at is not None
        event_types = _audit_types(app, run_id)
        assert "approval_rejected" in event_types
        assert "approval_approved" not in event_types

        replay = client.post(
            f"/api/approvals/{approval_id}/reject", headers=MANAGER_HEADERS
        )
        assert replay.status_code == 200
        assert replay.json()["replayed"] is True
        assert replay.json()["task_state"] == "rejected"
        assert _audit_types(app, run_id) == event_types

        approve_after = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert approve_after.status_code == 409
        assert error_type(approve_after) == "approval_already_decided"
        assert fake.call_count("POST /api/orders") == 0


@pytest.mark.parametrize("mode", ["price_changed", "quote_version_mismatch"])
def test_api_price_change_marks_stale_and_requires_reconfirmation(
    tmp_path: Path, mode: str
) -> None:
    fake = FakeFixtureClient(secret="test-hmac-key-m1b1-0001", submit_mode=mode)
    with sqlite_backend(tmp_path, fake=fake) as (client, app, fake_client):
        created = _create_run(client, sku="NS-L5")
        run_id = created["run_id"]
        approval_id = created["approval_id"]
        response = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert response.status_code == 409, response.text
        body = response.json()
        assert body["error"]["error_type"] == mode
        assert body["error"]["current_quote_version"] == 2
        assert body["error"]["current_expected_total"] == "4499.00"
        assert body["error"]["approval_decision"] == "stale"
        assert body["run"]["task_state"] == "awaiting_user_confirmation"
        assert body["run"]["run_status"] == "paused"
        assert body["run"]["stop_reason"] == mode
        assert fake_client.call_count("POST /api/orders") == 1
        assert fake_client.call_count("GET /api/orders/{id}") == 0
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert run is not None and approval is not None
            assert run.task_state == "awaiting_user_confirmation"
            assert approval.decision == "stale"
            assert approval.reason == mode
            assert approval.jti is not None
            steps = session.scalars(
                select(Step).where(Step.run_id == run_id).order_by(Step.step_no.asc())
            ).all()
            assert any(step.action == "submit_order" and step.status == "error" for step in steps)
        assert mode in _audit_types(app, run_id)
        assert "order_submitted" not in _audit_types(app, run_id)

        again = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert again.status_code == 409
        assert error_type(again) == "approval_stale"
        assert fake_client.call_count("POST /api/orders") == 1


def test_api_duplicate_approve_is_idempotent_without_new_token(tmp_path: Path) -> None:
    with sqlite_backend(tmp_path) as (client, app, fake):
        created = _create_run(client)
        approval_id = created["approval_id"]
        first = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert first.status_code == 200
        first_token = fake.last_token
        with app.state.session_factory() as session:
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            first_jti = approval.jti
        second = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert second.status_code == 200
        body = second.json()
        assert body["replayed"] is True
        assert body["task_state"] == "awaiting_payment"
        assert body["order"]["order_id"] == first.json()["order"]["order_id"]
        assert fake.call_count("POST /api/orders") == 1
        assert fake.last_token == first_token
        with app.state.session_factory() as session:
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert approval.jti == first_jti
        assert _audit_types(app, created["run_id"]).count("approval_approved") == 1

        reject_after = client.post(
            f"/api/approvals/{approval_id}/reject", headers=MANAGER_HEADERS
        )
        assert reject_after.status_code == 409
        assert error_type(reject_after) == "approval_already_decided"


def test_api_expired_approval_rejected_without_issuing_token(tmp_path: Path) -> None:
    with sqlite_backend(tmp_path, approval_timeout_seconds=0) as (client, app, fake):
        created = _create_run(client)
        run_id = created["run_id"]
        approval_id = created["approval_id"]
        response = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert response.status_code == 409, response.text
        body = response.json()
        assert body["error"]["error_type"] == "approval_expired"
        assert body["run"]["task_state"] == "rejected"
        assert body["run"]["run_status"] == "failed"
        assert body["error"]["approval_decision"] == "rejected"
        assert fake.call_count("POST /api/orders") == 0
        assert fake.last_token is None
        with app.state.session_factory() as session:
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert approval.decision == "rejected"
            assert approval.reason == "approval_expired"
            assert approval.jti is None
            assert approval.approver_id == "manager"
        event_types = _audit_types(app, run_id)
        assert "approval_rejected" in event_types
        assert "approval_approved" not in event_types
        assert client.get("/api/audit/verify", headers=EMPLOYEE_HEADERS).json()["valid"] is True


def test_api_role_and_demo_user_errors(tmp_path: Path) -> None:
    with sqlite_backend(tmp_path) as (client, app, fake):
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
        assert fake.call_count("POST /api/drafts") == 0

        created = _create_run(client)
        approval_id = created["approval_id"]
        run_id = created["run_id"]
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
        assert fake.call_count("POST /api/orders") == 0

        missing_approve = client.post(
            "/api/approvals/apr_missing/approve", headers=MANAGER_HEADERS
        )
        assert missing_approve.status_code == 404
        assert error_type(missing_approve) == "approval_not_found"
        missing_reject = client.post(
            "/api/approvals/apr_missing/reject", headers=MANAGER_HEADERS
        )
        assert missing_reject.status_code == 404
        assert error_type(missing_reject) == "approval_not_found"
        missing_run = client.get("/api/runs/run_missing", headers=MANAGER_HEADERS)
        assert missing_run.status_code == 404
        assert error_type(missing_run) == "run_not_found"
        missing_approval_get = client.get(
            "/api/approvals/apr_missing", headers=MANAGER_HEADERS
        )
        assert missing_approval_get.status_code == 404
        assert error_type(missing_approval_get) == "approval_not_found"
        assert client.get(f"/api/runs/{run_id}").status_code == 401
        assert client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS).status_code == 200


def test_api_fixture_create_draft_error_marks_run_failed(tmp_path: Path) -> None:
    fake = FakeFixtureClient(secret="test-hmac-key-m1b1-0001")
    fake.create_draft_error = FixtureErrorResponse(
        409,
        "out_of_stock",
        "sku NS-F8 has insufficient stock (0)",
        suggested_fix="choose an in-stock SKU",
        extra={"available_stock": 0, "requested_quantity": 1},
    )
    with sqlite_backend(tmp_path, fake=fake) as (client, app, fake_client):
        response = client.post(
            "/api/runs", json=run_body(sku="NS-F8"), headers=EMPLOYEE_HEADERS
        )
        assert response.status_code == 409, response.text
        body = response.json()
        assert body["error"]["error_type"] == "out_of_stock"
        assert body["error"]["available_stock"] == 0
        assert body["run"]["task_state"] == "failed"
        assert body["run"]["run_status"] == "failed"
        assert body["run"]["stop_reason"] == "out_of_stock"
        run_id = body["error"]["run_id"]
        assert fake_client.call_count("POST /api/drafts") == 1
        assert "run_failed" in _audit_types(app, run_id)
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None and run.task_state == "failed"
            approval = session.scalars(
                select(Approval).where(Approval.run_id == run_id)
            ).all()
            assert approval == []
        assert client.get("/api/audit/verify", headers=EMPLOYEE_HEADERS).json()["valid"] is True


def test_api_fixture_create_draft_unavailable_marks_run_failed(tmp_path: Path) -> None:
    fake = FakeFixtureClient(secret="test-hmac-key-m1b1-0001")
    fake.create_draft_error = FixtureUnavailableError("fixture down", timeout=True)
    with sqlite_backend(tmp_path, fake=fake) as (client, app, fake_client):
        response = client.post("/api/runs", json=run_body(), headers=EMPLOYEE_HEADERS)
        assert response.status_code == 503, response.text
        body = response.json()
        assert body["error"]["error_type"] == "fixture_unavailable"
        assert body["error"]["retryable"] is True
        assert body["run"]["task_state"] == "failed"
        assert fake_client.call_count("POST /api/drafts") == 1


def test_api_rate_limit_create_and_approval(tmp_path: Path) -> None:
    with sqlite_backend(tmp_path, rate_limit_create_run_max=1) as (client, app, fake):
        first = client.post("/api/runs", json=run_body(), headers=EMPLOYEE_HEADERS)
        assert first.status_code == 200
        second = client.post("/api/runs", json=run_body(), headers=EMPLOYEE_HEADERS)
        assert second.status_code == 429
        body = second.json()
        assert body["error"]["error_type"] == "rate_limited"
        assert body["error"]["retryable"] is True
        assert body["error"]["retry_after_seconds"] >= 1
        assert fake.call_count("POST /api/drafts") == 1

    with sqlite_backend(
        tmp_path / "approval-limit",
        rate_limit_approval_max=1,
    ) as (client, app, fake):
        created = _create_run(client)
        approval_id = created["approval_id"]
        first_reject = client.post(
            f"/api/approvals/{approval_id}/reject", headers=MANAGER_HEADERS
        )
        assert first_reject.status_code == 200
        second_reject = client.post(
            f"/api/approvals/{approval_id}/reject", headers=MANAGER_HEADERS
        )
        assert second_reject.status_code == 429
        assert error_type(second_reject) == "rate_limited"


def test_api_list_runs_and_get_approval(tmp_path: Path) -> None:
    with sqlite_backend(tmp_path) as (client, app, fake):
        first = _create_run(client, task="first task")
        second = _create_run(client, task="second task")
        client.post(f"/api/approvals/{second['approval_id']}/reject", headers=MANAGER_HEADERS)
        listing = client.get("/api/runs", headers=MANAGER_HEADERS)
        assert listing.status_code == 200
        body = listing.json()
        assert body["count"] == 2
        assert {item["run_id"] for item in body["items"]} == {
            first["run_id"],
            second["run_id"],
        }
        approval_response = client.get(
            f"/api/approvals/{first['approval_id']}", headers=FINANCE_HEADERS
        )
        assert approval_response.status_code == 200
        approval_body = approval_response.json()
        assert approval_body["approval"]["approval_id"] == first["approval_id"]
        assert approval_body["approval"]["decision"] == "pending"
        assert approval_body["run"]["run_id"] == first["run_id"]
        assert "approval_token" not in approval_response.text
        assert client.get("/api/runs", headers=FINANCE_HEADERS).status_code == 200
        assert client.get("/api/runs").status_code == 401


def test_api_healthz_reports_ok_and_degraded(tmp_path: Path) -> None:
    with sqlite_backend(tmp_path) as (client, app, fake):
        ok = client.get("/healthz")
        assert ok.status_code == 200
        assert ok.json() == {
            "status": "ok",
            "database": "ok",
            "redis": "ok",
            "fixture": "ok",
        }
        fake.healthy = False
        degraded = client.get("/healthz")
        assert degraded.status_code == 503
        assert degraded.json() == {
            "status": "degraded",
            "database": "ok",
            "redis": "ok",
            "fixture": "error",
        }


def test_api_healthz_degraded_when_real_fixture_client_unreachable(tmp_path: Path) -> None:
    settings = make_backend_settings(
        tmp_path,
        fixture_base_url="http://127.0.0.1:1",
        fixture_timeout_seconds=0.5,
    )
    app = create_app(
        settings,
        rate_limiter=InMemoryRateLimiter(window_seconds=60),
    )
    Base.metadata.create_all(app.state.engine)
    with TestClient(app) as client:
        response = client.get("/healthz")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "degraded"
        assert body["database"] == "ok"
        assert body["redis"] == "ok"
        assert body["fixture"] == "error"
