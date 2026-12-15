from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.fixture_client import FixtureErrorResponse, FixtureUnavailableError
from backend.app.models import Approval, AuditEvent, Base, Step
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
    run_body,
    sqlite_backend,
)
from tests.backend.runtime_fakes import (
    runtime_backend,
)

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


def _run_agent(
    client: TestClient, *, headers: dict[str, str] | None = None, **overrides: Any
) -> dict[str, Any]:
    body: dict[str, Any] = {"task": "给新同事采购一台 3000-4000 元的安卓手机"}
    body.update(overrides)
    response = client.post(
        "/api/agent/runs",
        json=body,
        headers=headers if headers is not None else EMPLOYEE_HEADERS,
    )
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def _create_scripted_run(client: TestClient, **overrides: Any) -> dict[str, Any]:
    response = client.post(
        "/api/runs",
        json=run_body(**overrides),
        headers=EMPLOYEE_HEADERS,
    )
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def _audits(app: Any, run_id: str) -> list[AuditEvent]:
    with app.state.session_factory() as session:
        return list(
            session.scalars(
                select(AuditEvent)
                .where(AuditEvent.run_id == run_id)
                .order_by(AuditEvent.id.asc())
            ).all()
        )


def _audit_details(app: Any, run_id: str, event_type: str) -> list[dict[str, Any]]:
    return [
        json.loads(row.details_json)
        for row in _audits(app, run_id)
        if row.event_type == event_type
    ]


def _all_table_text(app: Any) -> str:
    chunks: list[str] = []
    with app.state.session_factory() as session:
        for table in Base.metadata.sorted_tables:
            for row in session.execute(select(table)).mappings().all():
                chunks.append(" ".join(str(value) for value in row.values()))
    return "\n".join(chunks)


def _assert_assoc(details: dict[str, Any], *, jti_required: bool = False) -> None:
    assert details.get("approval_id")
    assert details.get("payload_hash")
    assert details.get("idempotency_key")
    assert details.get("quote_version") == 1
    if jti_required:
        assert details.get("jti")


def test_approval_card_scripted_and_runtime_complete_redacted_and_queryable(
    tmp_path: Path,
) -> None:
    with sqlite_backend(tmp_path / "scripted") as (client, app, fake):
        created = _create_scripted_run(client)
        card = created["approval_card"]
        assert card["approval_id"] == created["approval_id"]
        assert card["run_id"] == created["run_id"]
        assert card["action"] == "submit_order"
        assert card["merchant_id"] == "northshop"
        assert card["merchant_name"] == "NorthShop"
        assert card["sku"] == "NS-A1"
        assert card["origin"] == "http://fixture.test:80"
        assert card["source_url"].startswith("http://fixture.test/")
        assert card["qty"] == 1
        assert card["unit_price"] == "3299.00"
        assert card["shipping_fee"] == "0.00"
        assert card["expected_total"] == card["amount"] == "3299.00"
        assert card["currency"] == "CNY"
        assert card["quote_version"] == 1
        assert card["payload_hash"] == created["draft"]["payload_hash"]
        assert card["idempotency_key"] == created["draft"]["idempotency_key"]
        assert card["shipping"] == {
            "recipient": "张*",
            "phone": "138****1234",
            "address_hash": card["shipping"]["address_hash"],
            "method": "standard",
        }
        assert card["shipping"]["address_hash"].startswith("sha256:")
        assert card["invoice"] == {
            "type": "personal",
            "title": "张*",
            "tax_id": "",
        }
        assert card["reversibility"] == "irreversible_write"
        assert card["idempotent"] is True
        assert card["requires_approval"] is True
        assert card["side_effect"]["reversibility"] == "irreversible_write"
        assert card["side_effect"]["idempotent"] is True
        assert card["side_effect"]["requires_approval"] is True
        assert "no blind" in card["side_effect"]["retry_policy"].lower() or (
            "never blind-retry" in card["side_effect"]["retry_policy"].lower()
        )
        page = card["page_summary"]
        assert page["source_urls"] and page["source_urls"][0].startswith("http://fixture.test/")
        assert page["untrusted"] is True
        assert page["summary"]
        assert "observation_hash" in page and "snapshot_versions" in page
        assert card["expected_result"]["task_state"] == "awaiting_payment"
        assert card["expected_result"]["auto_payment"] is False
        assert card["expires_at"] > 0
        assert card["created_at"]
        assert card["requested_by"] == "employee"
        assert card["status"] == card["decision"] == "pending"
        assert "approval_token" not in json.dumps(card, ensure_ascii=False)
        assert "jti" not in card
        card_text = json.dumps(card, ensure_ascii=False)
        for raw_pii in (
            TEST_SHIPPING["phone"],
            TEST_SHIPPING["address"],
            TEST_SHIPPING["recipient"],
            TEST_INVOICE["title"],
        ):
            assert raw_pii not in card_text
        assert "eyJ" not in card_text
        assert TEST_APPROVAL_KEY not in card_text

        run_detail = client.get(
            f"/api/runs/{created['run_id']}", headers=FINANCE_HEADERS
        )
        assert run_detail.status_code == 200
        assert run_detail.json()["approval_card"]["approval_id"] == created["approval_id"]
        approval_detail = client.get(
            f"/api/approvals/{created['approval_id']}", headers=FINANCE_HEADERS
        )
        assert approval_detail.status_code == 200
        approval_card = approval_detail.json()["approval_card"]
        assert approval_card["payload_hash"] == card["payload_hash"]
        assert approval_card["shipping"] == card["shipping"]

        approve = client.post(
            f"/api/approvals/{created['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert approve.status_code == 200, approve.text
        assert approve.json()["approval_card"]["decision"] == "approved"
        assert approve.json()["approval_card"]["approver_id"] == "manager"
        assert (
            client.get(
                f"/api/approvals/{created['approval_id']}", headers=FINANCE_HEADERS
            ).json()["approval_card"]["decision"]
            == "approved"
        )
        with app.state.session_factory() as session:
            approval_row = session.get(Approval, created["approval_id"])
            assert approval_row is not None and approval_row.card_json
            stored_card = json.loads(approval_row.card_json)
            assert stored_card["decision"] == "approved"
            assert stored_card["approver_id"] == "manager"
            assert TEST_APPROVAL_KEY not in approval_row.card_json
            assert "eyJ" not in approval_row.card_json

        rejected_run = _create_scripted_run(client)
        reject = client.post(
            f"/api/approvals/{rejected_run['approval_id']}/reject",
            headers=MANAGER_HEADERS,
            json={"reason": "not needed"},
        )
        assert reject.status_code == 200
        rejected_card = client.get(
            f"/api/runs/{rejected_run['run_id']}", headers=FINANCE_HEADERS
        ).json()["approval_card"]
        assert rejected_card["decision"] == "rejected"
        assert rejected_card["reason"] == "not needed"

        # Legacy approval row without card_json still returns a synthesized safe card.
        legacy_run = _create_scripted_run(client)
        with app.state.session_factory() as session:
            approval = session.get(Approval, legacy_run["approval_id"])
            assert approval is not None
            approval.card_json = None
            session.commit()
        legacy = client.get(
            f"/api/approvals/{legacy_run['approval_id']}", headers=FINANCE_HEADERS
        )
        assert legacy.status_code == 200
        legacy_card = legacy.json()["approval_card"]
        assert legacy_card["approval_id"] == legacy_run["approval_id"]
        assert legacy_card["quote_version"] == 1
        assert legacy_card["status"] == "pending"
        assert legacy_card["untrusted"] is True

        fake.create_draft_error = FixtureErrorResponse(
            409,
            "out_of_stock",
            "sku NS-F8 has insufficient stock (0)",
            extra={"available_stock": 0, "requested_quantity": 1},
        )
        failed_response = client.post(
            "/api/runs",
            json=run_body(sku="NS-F8"),
            headers=EMPLOYEE_HEADERS,
        )
        assert failed_response.status_code == 409
        failed_run_id = failed_response.json()["error"]["run_id"]
        failed_detail = client.get(
            f"/api/runs/{failed_run_id}", headers=FINANCE_HEADERS
        ).json()
        assert failed_detail["approval"] is None
        assert failed_detail["approval_card"] is None
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

    with runtime_backend(tmp_path / "runtime", model_provider=_provider()) as (
        client,
        app,
        _,
        _,
        _,
    ):
        result = _run_agent(
            client,
            shipping=dict(TEST_SHIPPING),
            invoice=dict(TEST_INVOICE),
        )
        card = result["approval_card"]
        assert card["approval_id"] == result["approval_id"]
        assert card["product_name"] == "Aurora A1 5G 智能手机"
        assert card["source_url"].endswith("/northshop/product/NS-A1")
        assert card["origin"] == "http://fixture.test:80"
        assert card["page_summary"]["observation_hash"] == result["recommendation"][
            "observation_hash"
        ]
        assert set(card["page_summary"]["snapshot_versions"]) == {
            "northshop",
            "starmall",
        }
        assert card["page_summary"]["source_urls"]
        assert card["shipping"]["phone"] == "138****1234"
        assert card["invoice"]["title"] == "张*"
        card_json = json.dumps(card, ensure_ascii=False)
        for raw_pii in (
            TEST_SHIPPING["phone"],
            TEST_SHIPPING["address"],
            TEST_INVOICE["title"],
        ):
            assert raw_pii not in card_json
        assert "approval_token" not in card_json
        assert "eyJ" not in card_json
        detail = client.get(f"/api/runs/{result['run_id']}", headers=FINANCE_HEADERS)
        assert detail.status_code == 200
        assert detail.json()["approval_card"]["approval_id"] == result["approval_id"]
        approval_detail = client.get(
            f"/api/approvals/{result['approval_id']}", headers=FINANCE_HEADERS
        )
        assert approval_detail.status_code == 200
        assert approval_detail.json()["approval_card"]["product_name"] == (
            "Aurora A1 5G 智能手机"
        )
        all_text = _all_table_text(app)
        assert TEST_APPROVAL_KEY not in all_text
        assert "eyJ" not in all_text
        assert "approval_token" not in all_text
        for raw_pii in (
            TEST_SHIPPING["phone"],
            TEST_SHIPPING["address"],
            TEST_INVOICE["title"],
        ):
            assert raw_pii not in all_text


def test_interrupt_gate_suspends_resumes_idempotently_and_failure_safe(
    tmp_path: Path,
) -> None:
    with runtime_backend(tmp_path / "approve", model_provider=_provider(2)) as (
        client,
        app,
        fixture,
        _,
        _,
    ):
        service = app.state.agent_runtime_service
        result = _run_agent(client)
        run_id = result["run_id"]
        approval_id = result["approval_id"]
        assert result["approval_card"]["approval_id"] == approval_id
        snapshot = service.runtime.get_thread_snapshot(run_id)
        assert snapshot is not None
        assert "approval_gate" in tuple(snapshot.next)
        assert len(snapshot.interrupts) == 1
        interrupt_value = snapshot.interrupts[0].value
        assert interrupt_value["type"] == "approval_required"
        assert interrupt_value["approval_id"] == approval_id
        assert interrupt_value["approval_card"]["approval_id"] == approval_id
        state = service.runtime.get_thread_state(run_id)
        assert state is not None and state["status"] == "awaiting_approval"
        assert state["approval_card"]["approval_id"] == approval_id

        # Approval-gated runs cannot use budget resume.
        resume_conflict = client.post(
            f"/api/agent/runs/{run_id}/resume",
            headers=EMPLOYEE_HEADERS,
            json={},
        )
        assert resume_conflict.status_code == 409
        assert error_type(resume_conflict) == "run_state_conflict"
        assert service.runtime.get_pending_interrupt(run_id) is not None

        approve = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert approve.status_code == 200, approve.text
        assert approve.json()["task_state"] == "awaiting_payment"
        assert fixture.call_count("POST /api/orders") == 1
        snapshot_after = service.runtime.get_thread_snapshot(run_id)
        assert snapshot_after is not None
        assert tuple(snapshot_after.interrupts) == ()
        assert tuple(snapshot_after.next) == ()
        state_after = service.runtime.get_thread_state(run_id)
        assert state_after is not None and state_after["gate_decision"] == "approved"
        assert service.runtime.get_pending_interrupt(run_id) is None
        # Replays/resumes after completion are safe no-ops.
        assert (
            service.runtime.resume_approval_gate(run_id, {"decision": "approved"})
            is None
        )
        assert (
            service.resume_approval_gate_after_decision(
                run_id=run_id, approval_id=approval_id, decision="approved"
            )
            is False
        )
        replay = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert replay.status_code == 200 and replay.json()["replayed"] is True
        assert fixture.call_count("POST /api/orders") == 1
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

        # Reject path.
        reject_run = _run_agent(client)
        reject_snapshot = service.runtime.get_thread_snapshot(reject_run["run_id"])
        assert reject_snapshot is not None and reject_snapshot.interrupts
        reject = client.post(
            f"/api/approvals/{reject_run['approval_id']}/reject",
            headers=MANAGER_HEADERS,
            json={"reason": "not needed"},
        )
        assert reject.status_code == 200
        reject_state = service.runtime.get_thread_state(reject_run["run_id"])
        assert reject_state is not None and reject_state["gate_decision"] == "rejected"
        assert service.runtime.get_pending_interrupt(reject_run["run_id"]) is None
        reject_replay = client.post(
            f"/api/approvals/{reject_run['approval_id']}/reject",
            headers=MANAGER_HEADERS,
        )
        assert reject_replay.status_code == 200
        assert reject_replay.json()["replayed"] is True
        assert fixture.call_count("POST /api/orders") == 1
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

    # Restore failure must not break the committed business result.
    with runtime_backend(tmp_path / "restore-fail", model_provider=_provider()) as (
        client,
        app,
        fixture,
        _,
        _,
    ):
        service = app.state.agent_runtime_service
        result = _run_agent(client)
        run_id = result["run_id"]
        approval_id = result["approval_id"]
        original_resume = service.runtime.resume_approval_gate

        def failing_resume(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("checkpoint restore failed")

        service.runtime.resume_approval_gate = failing_resume
        approve = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert approve.status_code == 200, approve.text
        assert approve.json()["task_state"] == "awaiting_payment"
        assert fixture.call_count("POST /api/orders") == 1
        assert service.runtime.get_pending_interrupt(run_id) is not None
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]
        replay = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert replay.status_code == 200 and replay.json()["replayed"] is True
        assert fixture.call_count("POST /api/orders") == 1
        service.runtime.resume_approval_gate = original_resume
        assert (
            service.resume_approval_gate_after_decision(
                run_id=run_id, approval_id=approval_id, decision="approved"
            )
            is True
        )
        assert service.runtime.get_pending_interrupt(run_id) is None
        state_recovered = service.runtime.get_thread_state(run_id)
        assert state_recovered is not None
        assert state_recovered["gate_decision"] == "approved"

    # M1 scripted runs have no checkpoint and resume is a safe no-op.
    with sqlite_backend(tmp_path / "scripted-no-checkpoint") as (
        client,
        app,
        fixture,
    ):
        created = _create_scripted_run(client)
        runtime_service = app.state.agent_runtime_service
        assert runtime_service.runtime.get_thread_snapshot(created["run_id"]) is None
        assert (
            runtime_service.runtime.resume_approval_gate(
                created["run_id"], {"decision": "approved"}
            )
            is None
        )
        approve = client.post(
            f"/api/approvals/{created['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert approve.status_code == 200, approve.text
        assert fixture.call_count("POST /api/orders") == 1
        assert not runtime_service.resume_approval_gate_after_decision(
            run_id=created["run_id"],
            approval_id=created["approval_id"],
            decision="approved",
        )


def test_lazy_timeout_default_deny_via_get_approval_and_get_run_idempotent(
    tmp_path: Path,
) -> None:
    clock = [1000.0]
    with runtime_backend(
        tmp_path,
        model_provider=_provider(3),
        settings_overrides={"approval_timeout_seconds": 600},
        clock=lambda: clock[0],
    ) as (client, app, fixture, _, _):
        service = app.state.agent_runtime_service
        first = _run_agent(client)
        run_id = first["run_id"]
        approval_id = first["approval_id"]
        assert first["task_state"] == "awaiting_approval"
        assert service.runtime.get_pending_interrupt(run_id) is not None
        clock[0] = 1599.0
        pending = client.get(
            f"/api/approvals/{approval_id}", headers=FINANCE_HEADERS
        )
        assert pending.status_code == 200
        assert pending.json()["approval"]["decision"] == "pending"
        assert pending.json()["run"]["task_state"] == "awaiting_approval"

        clock[0] = 1601.0
        expired = client.get(
            f"/api/approvals/{approval_id}", headers=FINANCE_HEADERS
        )
        assert expired.status_code == 200, expired.text
        body = expired.json()
        assert body["approval"]["decision"] == "rejected"
        assert body["approval"]["reason"] == "approval_expired"
        assert body["approval"]["approver_id"] is None
        assert body["run"]["task_state"] == "rejected"
        assert body["run"]["run_status"] == "failed"
        assert body["run"]["stop_reason"] == "approval_expired"
        assert body["approval_card"]["decision"] == "rejected"
        assert body["approval_card"]["reason"] == "approval_expired"
        assert service.runtime.get_pending_interrupt(run_id) is None
        state = service.runtime.get_thread_state(run_id)
        assert state is not None and state["gate_decision"] == "rejected"
        assert fixture.call_count("POST /api/orders") == 0
        with app.state.session_factory() as session:
            steps = session.scalars(
                select(Step).where(Step.run_id == run_id).order_by(Step.step_no.asc())
            ).all()
            timeout_steps = [
                step for step in steps if step.action == "approval_timeout"
            ]
            assert len(timeout_steps) == 1
            assert timeout_steps[0].status == "expired"
            assert json.loads(timeout_steps[0].payload_json)["reason"] == "approval_expired"
        rejections = _audit_details(app, run_id, "approval_rejected")
        assert len(rejections) == 1
        assert rejections[0]["reason"] == "approval_expired"
        _assert_assoc(rejections[0])
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

        audit_count = len(_audits(app, run_id))
        steps_count = len(
            client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS).json()["steps"]
        )
        again = client.get(
            f"/api/approvals/{approval_id}", headers=FINANCE_HEADERS
        ).json()
        assert again["approval"]["decision"] == "rejected"
        run_again = client.get(
            f"/api/runs/{run_id}", headers=FINANCE_HEADERS
        ).json()
        assert run_again["run"]["task_state"] == "rejected"
        assert len(_audits(app, run_id)) == audit_count
        assert len(run_again["steps"]) == steps_count
        approve_late = client.post(
            f"/api/approvals/{approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert approve_late.status_code == 409
        assert error_type(approve_late) == "approval_expired"
        assert approve_late.json()["error"]["decision"] == "rejected"
        assert approve_late.json()["error"]["approval_decision"] == "rejected"
        assert fixture.call_count("POST /api/orders") == 0

        # GET /api/runs/{id} also settles expiry without a prior GET approval.
        second = client.post(
            "/api/agent/runs",
            json={"task": "buy one phone"},
            headers=EMPLOYEE_HEADERS,
        )
        assert second.status_code == 200, second.text
        second_body = second.json()
        second_run_id = second_body["run_id"]
        assert second_body["task_state"] == "awaiting_approval"
        clock[0] = 2300.0
        settled = client.get(f"/api/runs/{second_run_id}", headers=FINANCE_HEADERS)
        assert settled.status_code == 200
        settled_body = settled.json()
        assert settled_body["run"]["task_state"] == "rejected"
        assert settled_body["run"]["stop_reason"] == "approval_expired"
        assert settled_body["approval"]["decision"] == "rejected"
        assert settled_body["approval"]["reason"] == "approval_expired"
        assert settled_body["approval_card"]["decision"] == "rejected"
        assert service.runtime.get_pending_interrupt(second_run_id) is None
        settled_state = service.runtime.get_thread_state(second_run_id)
        assert settled_state is not None and settled_state["gate_decision"] == "rejected"
        assert fixture.call_count("POST /api/orders") == 0
        second_rejections = _audit_details(app, second_run_id, "approval_rejected")
        assert len(second_rejections) == 1
        assert second_rejections[0]["reason"] == "approval_expired"
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

        # Approve on an expired pending approval still returns 409 and resumes as rejected.
        third = client.post(
            "/api/agent/runs",
            json={"task": "buy one phone"},
            headers=EMPLOYEE_HEADERS,
        )
        assert third.status_code == 200
        third_body = third.json()
        clock[0] = 3000.0
        expired_approve = client.post(
            f"/api/approvals/{third_body['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert expired_approve.status_code == 409
        assert error_type(expired_approve) == "approval_expired"
        assert expired_approve.json()["run"]["task_state"] == "rejected"
        assert service.runtime.get_pending_interrupt(third_body["run_id"]) is None
        assert fixture.call_count("POST /api/orders") == 0
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]


def test_gateway_pre_submit_revalidation_mismatch_and_unavailable_recovery(
    tmp_path: Path,
) -> None:
    with sqlite_backend(
        tmp_path / "quote-version", fake=FakeFixtureClient(secret=TEST_APPROVAL_KEY)
    ) as (client, app, fake):
        created = _create_scripted_run(client)
        draft_id = created["draft"]["draft_id"]
        fake.drafts[draft_id]["quote_version"] = 2
        response = client.post(
            f"/api/approvals/{created['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert response.status_code == 409, response.text
        body = response.json()
        assert body["error"]["error_type"] == "quote_version_mismatch"
        assert body["error"]["current_quote_version"] == 2
        assert body["error"]["current_expected_total"] == "3299.00"
        assert body["error"]["approval_decision"] == "stale"
        assert body["run"]["task_state"] == "awaiting_user_confirmation"
        assert body["run"]["stop_reason"] == "quote_version_mismatch"
        assert fake.call_count("POST /api/orders") == 0
        assert fake.used_jtis == set()
        assert fake.orders == {}
        details = _audit_details(app, created["run_id"], "quote_version_mismatch")
        assert len(details) == 1
        assert details[0]["stage"] == "pre_submit_revalidation"
        _assert_assoc(details[0], jti_required=True)
        with app.state.session_factory() as session:
            steps = session.scalars(
                select(Step).where(Step.run_id == created["run_id"])
            ).all()
            assert any(step.action == "submit_order" and step.status == "error" for step in steps)
            assert any(step.action == "await_user_reconfirmation" for step in steps)
            approval = session.get(Approval, created["approval_id"])
            assert approval is not None and approval.jti is not None
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

    with sqlite_backend(
        tmp_path / "price-change", fake=FakeFixtureClient(secret=TEST_APPROVAL_KEY)
    ) as (client, app, fake):
        created = _create_scripted_run(client)
        draft_id = created["draft"]["draft_id"]
        fake.drafts[draft_id]["expected_total"] = "4499.00"
        fake.drafts[draft_id]["unit_price"] = "4499.00"
        response = client.post(
            f"/api/approvals/{created['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert response.status_code == 409
        assert error_type(response) == "price_changed"
        assert response.json()["error"]["approval_decision"] == "stale"
        assert response.json()["run"]["task_state"] == "awaiting_user_confirmation"
        assert fake.call_count("POST /api/orders") == 0
        details = _audit_details(app, created["run_id"], "price_changed")
        assert details and details[0]["stage"] == "pre_submit_revalidation"
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

    with sqlite_backend(
        tmp_path / "revalidate-down", fake=FakeFixtureClient(secret=TEST_APPROVAL_KEY)
    ) as (client, app, fake):
        created = _create_scripted_run(client)
        fake.get_draft_error_queue.append(
            FixtureUnavailableError("fixture down", timeout=True)
        )
        response = client.post(
            f"/api/approvals/{created['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert response.status_code == 503
        assert error_type(response) == "fixture_unavailable"
        assert response.json()["error"]["retryable"] is True
        assert response.json()["run"]["task_state"] == "executing"
        assert fake.call_count("POST /api/orders") == 0
        assert fake.orders == {}
        with app.state.session_factory() as session:
            approval = session.get(Approval, created["approval_id"])
            assert approval is not None and approval.decision == "approved"
            steps = session.scalars(
                select(Step).where(Step.run_id == created["run_id"])
            ).all()
            assert any(
                step.action == "revalidate_draft" and step.status == "error"
                for step in steps
            )
        assert "reconcile_failed" in [
            row.event_type for row in _audits(app, created["run_id"])
        ]
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

        recovered = client.post(
            f"/api/approvals/{created['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert recovered.status_code == 200, recovered.text
        assert recovered.json()["task_state"] == "awaiting_payment"
        assert fake.call_count("POST /api/orders") == 1
        assert len(fake.orders) == 1
        with app.state.session_factory() as session:
            approval = session.get(Approval, created["approval_id"])
            assert approval is not None and approval.jti_consumed_at is not None
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]


def test_reconfirm_runtime_flow_reinterrupt_and_new_approval(
    tmp_path: Path,
) -> None:
    fake = FakeFixtureClient(secret=TEST_APPROVAL_KEY, submit_mode="price_changed")
    with runtime_backend(
        tmp_path,
        model_provider=_provider(),
        fixture_client=fake,
    ) as (client, app, fixture, _, _):
        service = app.state.agent_runtime_service
        created = _run_agent(
            client,
            shipping=dict(TEST_SHIPPING),
            invoice=dict(TEST_INVOICE),
        )
        run_id = created["run_id"]
        old_approval_id = created["approval_id"]
        old_draft = created["draft"]

        pending_conflict = client.post(
            f"/api/runs/{run_id}/reconfirm", headers=EMPLOYEE_HEADERS
        )
        assert pending_conflict.status_code == 409
        assert error_type(pending_conflict) == "run_state_conflict"
        assert pending_conflict.json()["run"]["task_state"] == "awaiting_approval"
        assert fake.call_count("POST /api/drafts/{id}/reconfirm") == 0

        stale = client.post(
            f"/api/approvals/{old_approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert stale.status_code == 409
        assert error_type(stale) == "price_changed"
        assert stale.json()["run"]["task_state"] == "awaiting_user_confirmation"
        stale_order_calls = fake.call_count("POST /api/orders")
        assert stale_order_calls == 1
        old_snapshot = service.runtime.get_thread_snapshot(run_id)
        assert old_snapshot is not None and old_snapshot.interrupts
        assert old_snapshot.interrupts[0].value["approval_id"] == old_approval_id

        for headers, status, expected in (
            (MANAGER_HEADERS, 403, "role_forbidden"),
            (FINANCE_HEADERS, 403, "role_forbidden"),
            ({"X-Demo-User": "intruder"}, 401, "unknown_demo_user"),
            ({}, 401, "demo_user_required"),
        ):
            response = client.post(
                f"/api/runs/{run_id}/reconfirm",
                headers=headers if headers else None,
            )
            assert response.status_code == status, expected
            assert error_type(response) == expected
        missing = client.post(
            "/api/runs/run_missing/reconfirm", headers=EMPLOYEE_HEADERS
        )
        assert missing.status_code == 404
        assert error_type(missing) == "run_not_found"
        assert fake.call_count("POST /api/drafts/{id}/reconfirm") == 0

        fake.submit_mode = "normal"
        fake.product_prices["NS-A1"] = "3599.00"
        reconfirmed = client.post(
            f"/api/runs/{run_id}/reconfirm", headers=EMPLOYEE_HEADERS
        )
        assert reconfirmed.status_code == 200, reconfirmed.text
        body = reconfirmed.json()
        new_approval_id = body["approval_id"]
        new_draft = body["draft"]
        new_card = body["approval_card"]
        assert body["run_id"] == run_id
        assert body["task_state"] == "awaiting_approval"
        assert body["run_status"] == "paused"
        assert body["stop_reason"] == "awaiting_approval"
        assert new_approval_id != old_approval_id
        assert new_draft["draft_id"] != old_draft["draft_id"]
        assert new_draft["idempotency_key"] != old_draft["idempotency_key"]
        assert new_draft["payload_hash"] != old_draft["payload_hash"]
        assert new_draft["quote_version"] == 1
        assert new_draft["expected_total"] == "3599.00"
        assert new_card["approval_id"] == new_approval_id
        assert new_card["expected_total"] == "3599.00"
        assert new_card["amount"] == "3599.00"
        assert new_card["idempotency_key"] == new_draft["idempotency_key"]
        assert new_card["quote_version"] == 1
        assert new_card["status"] == "pending"
        assert new_card["shipping"]["phone"] == "138****1234"
        assert fake.call_count("POST /api/drafts/{id}/reconfirm") == 1
        assert fake.call_count("POST /api/orders") == stale_order_calls

        old_get = client.get(
            f"/api/approvals/{old_approval_id}", headers=FINANCE_HEADERS
        ).json()
        assert old_get["approval"]["decision"] == "stale"
        assert old_get["approval"]["reason"] == "price_changed"
        assert old_get["approval_card"]["approval_id"] == old_approval_id
        assert old_get["approval_card"]["decision"] == "stale"
        new_get = client.get(
            f"/api/approvals/{new_approval_id}", headers=FINANCE_HEADERS
        ).json()
        assert new_get["approval"]["decision"] == "pending"
        assert new_get["approval_card"]["idempotency_key"] == new_draft[
            "idempotency_key"
        ]
        run_get = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS).json()
        assert run_get["approval"]["approval_id"] == new_approval_id
        assert run_get["approval_card"]["approval_id"] == new_approval_id
        assert run_get["run"]["draft"]["draft_id"] == new_draft["draft_id"]

        snapshot_new = service.runtime.get_thread_snapshot(run_id)
        assert snapshot_new is not None
        assert "approval_gate" in tuple(snapshot_new.next)
        assert len(snapshot_new.interrupts) == 1
        interrupt_value = snapshot_new.interrupts[0].value
        assert interrupt_value["approval_id"] == new_approval_id
        assert interrupt_value["approval_card"]["approval_id"] == new_approval_id
        state_new = service.runtime.get_thread_state(run_id)
        assert state_new is not None
        assert state_new["approval_id"] == new_approval_id
        assert state_new["draft"]["draft_id"] == new_draft["draft_id"]
        assert state_new["gate_reconfirm_count"] == 1

        with app.state.session_factory() as session:
            approvals = session.scalars(
                select(Approval).where(Approval.run_id == run_id)
            ).all()
            assert len(approvals) == 2
            assert sorted(a.decision for a in approvals) == ["pending", "stale"]
            drafts_confirmed = session.scalars(
                select(Step).where(
                    Step.run_id == run_id, Step.action == "draft_reconfirmed"
                )
            ).all()
            assert len(drafts_confirmed) == 1
            audit_types = [row.event_type for row in _audits(app, run_id)]
            assert audit_types.count("draft_reconfirmed") == 1
            assert audit_types.count("approval_requested") == 2
            assert audit_types.count("approval_approved") == 1
            assert audit_types.count("price_changed") == 1
            reconfirm_audits = _audit_details(app, run_id, "draft_reconfirmed")
            _assert_assoc(reconfirm_audits[0])
            assert reconfirm_audits[0]["previous_approval_id"] == old_approval_id
            assert reconfirm_audits[0]["draft_id"] == new_draft["draft_id"]
            assert reconfirm_audits[0]["previous_draft_id"] == old_draft["draft_id"]
            audit_text = json.dumps(
                [json.loads(row.details_json) for row in _audits(app, run_id)],
                ensure_ascii=False,
            )
            for raw_pii in (
                TEST_SHIPPING["phone"],
                TEST_SHIPPING["address"],
                TEST_INVOICE["title"],
            ):
                assert raw_pii not in audit_text
            assert "approval_token" not in audit_text
            assert "eyJ" not in audit_text

        again = client.post(
            f"/api/runs/{run_id}/reconfirm", headers=EMPLOYEE_HEADERS
        )
        assert again.status_code == 409
        assert error_type(again) == "run_state_conflict"
        assert fake.call_count("POST /api/drafts/{id}/reconfirm") == 1
        old_approve = client.post(
            f"/api/approvals/{old_approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert old_approve.status_code == 409
        assert error_type(old_approve) == "approval_stale"

        approve_new = client.post(
            f"/api/approvals/{new_approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert approve_new.status_code == 200, approve_new.text
        approved = approve_new.json()
        assert approved["task_state"] == "awaiting_payment"
        assert approved["order"]["expected_total"] == "3599.00"
        assert approved["order"]["idempotency_key"] == new_draft["idempotency_key"]
        assert fake.call_count("POST /api/orders") == stale_order_calls + 1
        assert len(fake.orders) == 1
        final_snapshot = service.runtime.get_thread_snapshot(run_id)
        assert final_snapshot is not None
        assert tuple(final_snapshot.interrupts) == ()
        assert tuple(final_snapshot.next) == ()
        final_state = service.runtime.get_thread_state(run_id)
        assert final_state is not None and final_state["gate_decision"] == "approved"
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]


def test_reconfirm_fixture_error_paths_and_scripted_run(tmp_path: Path) -> None:
    fake = FakeFixtureClient(secret=TEST_APPROVAL_KEY, submit_mode="quote_version_mismatch")
    with runtime_backend(
        tmp_path / "errors", model_provider=_provider(), fixture_client=fake
    ) as (client, app, fixture, _, _):
        service = app.state.agent_runtime_service
        created = _run_agent(client)
        run_id = created["run_id"]
        old_approval_id = created["approval_id"]
        stale = client.post(
            f"/api/approvals/{old_approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert stale.status_code == 409
        assert error_type(stale) == "quote_version_mismatch"
        old_interrupt = service.runtime.get_pending_interrupt(run_id)
        assert old_interrupt is not None

        fake.reconfirm_draft_error = FixtureUnavailableError("fixture down", timeout=True)
        unavailable = client.post(
            f"/api/runs/{run_id}/reconfirm", headers=EMPLOYEE_HEADERS
        )
        assert unavailable.status_code == 503
        assert error_type(unavailable) == "fixture_unavailable"
        assert unavailable.json()["error"]["retryable"] is True

        fake.reconfirm_draft_error = FixtureErrorResponse(
            409,
            "out_of_stock",
            "sku NS-A1 has insufficient stock (0)",
            extra={"available_stock": 0, "requested_quantity": 1},
        )
        rejected = client.post(
            f"/api/runs/{run_id}/reconfirm", headers=EMPLOYEE_HEADERS
        )
        assert rejected.status_code == 409
        assert error_type(rejected) == "out_of_stock"
        assert rejected.json()["error"]["available_stock"] == 0

        fake.reconfirm_draft_error = FixtureErrorResponse(
            500, "fixture_error", "fixture failed"
        )
        bad_gateway = client.post(
            f"/api/runs/{run_id}/reconfirm", headers=EMPLOYEE_HEADERS
        )
        assert bad_gateway.status_code == 502
        assert error_type(bad_gateway) == "reconfirm_failed"

        detail = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS).json()
        assert detail["run"]["task_state"] == "awaiting_user_confirmation"
        assert detail["approval"]["approval_id"] == old_approval_id
        assert detail["approval"]["decision"] == "stale"
        with app.state.session_factory() as session:
            approvals = session.scalars(
                select(Approval).where(Approval.run_id == run_id)
            ).all()
            assert len(approvals) == 1
        assert "draft_reconfirmed" not in [
            row.event_type for row in _audits(app, run_id)
        ]
        still_interrupt = service.runtime.get_pending_interrupt(run_id)
        assert still_interrupt is not None
        assert still_interrupt.value["approval_id"] == old_approval_id
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

    with sqlite_backend(
        tmp_path / "scripted",
        fake=FakeFixtureClient(secret=TEST_APPROVAL_KEY, submit_mode="price_changed"),
    ) as (client, app, fake):
        created = _create_scripted_run(client)
        run_id = created["run_id"]
        old_approval_id = created["approval_id"]
        stale = client.post(
            f"/api/approvals/{old_approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert stale.status_code == 409
        assert stale.json()["run"]["task_state"] == "awaiting_user_confirmation"
        stale_orders = fake.call_count("POST /api/orders")
        assert stale_orders == 1
        fake.submit_mode = "normal"
        fake.product_prices["NS-A1"] = "3599.00"
        reconfirmed = client.post(
            f"/api/runs/{run_id}/reconfirm", headers=EMPLOYEE_HEADERS
        )
        assert reconfirmed.status_code == 200, reconfirmed.text
        body = reconfirmed.json()
        assert body["task_state"] == "awaiting_approval"
        assert body["draft"]["expected_total"] == "3599.00"
        assert body["approval_card"]["expected_total"] == "3599.00"
        assert body["approval_id"] != old_approval_id
        assert fake.call_count("POST /api/orders") == stale_orders
        approve_new = client.post(
            f"/api/approvals/{body['approval_id']}/approve", headers=MANAGER_HEADERS
        )
        assert approve_new.status_code == 200, approve_new.text
        assert approve_new.json()["task_state"] == "awaiting_payment"
        assert fake.call_count("POST /api/orders") == stale_orders + 1
        assert len(fake.orders) == 1
        old_get = client.get(
            f"/api/approvals/{old_approval_id}", headers=FINANCE_HEADERS
        ).json()
        assert old_get["approval"]["decision"] == "stale"
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]


def test_reconfirm_graph_restore_failure_keeps_db_state_and_approval_usable(
    tmp_path: Path,
) -> None:
    fake = FakeFixtureClient(secret=TEST_APPROVAL_KEY, submit_mode="price_changed")
    with runtime_backend(
        tmp_path, model_provider=_provider(), fixture_client=fake
    ) as (client, app, fixture, _, _):
        service = app.state.agent_runtime_service
        created = _run_agent(client)
        run_id = created["run_id"]
        old_approval_id = created["approval_id"]
        stale = client.post(
            f"/api/approvals/{old_approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert stale.status_code == 409
        fake.submit_mode = "normal"
        original_resume = service.runtime.resume_approval_gate

        def failing_resume(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("graph restore failed")

        service.runtime.resume_approval_gate = failing_resume
        reconfirmed = client.post(
            f"/api/runs/{run_id}/reconfirm", headers=EMPLOYEE_HEADERS
        )
        assert reconfirmed.status_code == 200, reconfirmed.text
        body = reconfirmed.json()
        new_approval_id = body["approval_id"]
        assert body["task_state"] == "awaiting_approval"
        detail = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS).json()
        assert detail["run"]["task_state"] == "awaiting_approval"
        assert detail["approval"]["approval_id"] == new_approval_id
        assert detail["approval"]["decision"] == "pending"
        assert detail["approval_card"]["approval_id"] == new_approval_id
        with app.state.session_factory() as session:
            approvals = session.scalars(
                select(Approval).where(Approval.run_id == run_id)
            ).all()
            assert sorted(approval.decision for approval in approvals) == [
                "pending",
                "stale",
            ]
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

        # New approval is still processable through the approval API.
        approved = client.post(
            f"/api/approvals/{new_approval_id}/approve", headers=MANAGER_HEADERS
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["task_state"] == "awaiting_payment"
        assert fixture.call_count("POST /api/orders") == 2
        assert len(fake.orders) == 1
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]
        service.runtime.resume_approval_gate = original_resume


def test_audit_association_keys_cover_success_reject_reconcile_and_reconfirm(
    tmp_path: Path,
) -> None:
    with sqlite_backend(tmp_path / "happy") as (client, app, fake):
        created = _create_scripted_run(client)
        run_id = created["run_id"]
        approve = client.post(
            f"/api/approvals/{created['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert approve.status_code == 200
        events = _audits(app, run_id)
        by_type = {row.event_type: json.loads(row.details_json) for row in events}
        for event_type in ("draft_created", "approval_requested", "approval_approved"):
            _assert_assoc(by_type[event_type])
        for event_type in ("order_submitted", "order_verified"):
            _assert_assoc(by_type[event_type], jti_required=True)
        assert by_type["order_submitted"]["jti"] == by_type["order_verified"]["jti"]
        with app.state.session_factory() as session:
            approval = session.get(Approval, created["approval_id"])
            assert approval is not None
            assert by_type["order_verified"]["jti"] == approval.jti
            assert approval.jti_consumed_at is not None
        record = next(row for row in events if row.event_type == "order_verified")
        assert record.payload_hash == created["draft"]["payload_hash"]
        all_text = _all_table_text(app)
        assert fake.last_token is not None
        assert fake.last_token not in all_text
        assert "eyJ" not in all_text
        assert TEST_APPROVAL_KEY not in all_text
        for raw_pii in (
            TEST_SHIPPING["phone"],
            TEST_SHIPPING["address"],
            TEST_INVOICE["title"],
        ):
            assert raw_pii not in all_text
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

    with sqlite_backend(tmp_path / "reject-expire") as (client, app, fake):
        rejected = _create_scripted_run(client)
        client.post(
            f"/api/approvals/{rejected['approval_id']}/reject",
            headers=MANAGER_HEADERS,
            json={"reason": "no budget"},
        )
        reject_details = _audit_details(app, rejected["run_id"], "approval_rejected")
        assert len(reject_details) == 1
        _assert_assoc(reject_details[0])
        assert reject_details[0]["reason"] == "no budget"

        expired = _create_scripted_run(client)
        with app.state.session_factory() as session:
            approval = session.get(Approval, expired["approval_id"])
            assert approval is not None
            approval.expires_at = 0
            session.commit()
        expired_response = client.post(
            f"/api/approvals/{expired['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert expired_response.status_code == 409
        expire_details = _audit_details(app, expired["run_id"], "approval_rejected")
        assert len(expire_details) == 1
        _assert_assoc(expire_details[0])
        assert expire_details[0]["reason"] == "approval_expired"
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

    fake = FakeFixtureClient(secret=TEST_APPROVAL_KEY, submit_mode="timeout_found")
    with sqlite_backend(tmp_path / "reconcile", fake=fake) as (client, app, _):
        created = _create_scripted_run(client)
        response = client.post(
            f"/api/approvals/{created['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert response.status_code == 200, response.text
        unknown = _audit_details(app, created["run_id"], "order_submit_unknown")
        reconciled = _audit_details(app, created["run_id"], "order_reconciled")
        assert len(unknown) == 1 and len(reconciled) == 1
        _assert_assoc(unknown[0], jti_required=True)
        _assert_assoc(reconciled[0], jti_required=True)
        assert unknown[0]["jti"] == reconciled[0]["jti"]
        assert unknown[0]["idempotency_key"] == created["draft"]["idempotency_key"]
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]


def test_concurrent_lazy_expiry_and_approve_single_result(
    tmp_path: Path,
) -> None:
    clock = [1000.0]
    with runtime_backend(
        tmp_path,
        model_provider=_provider(2),
        settings_overrides={"approval_timeout_seconds": 600},
        clock=lambda: clock[0],
    ) as (client, app, fixture, _, _):
        first = _run_agent(client)
        run_id = first["run_id"]
        approval_id = first["approval_id"]
        clock[0] = 1700.0
        barrier = threading.Barrier(2)

        def _get(_index: int) -> tuple[int, dict[str, Any]]:
            local = TestClient(app)
            barrier.wait(timeout=10)
            response = local.get(
                f"/api/approvals/{approval_id}", headers=FINANCE_HEADERS
            )
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(_get, range(2)))
        assert [status for status, _ in results] == [200, 200]
        for _, body in results:
            assert body["approval"]["decision"] == "rejected"
            assert body["approval"]["reason"] == "approval_expired"
            assert body["run"]["task_state"] == "rejected"
        rejections = _audit_details(app, run_id, "approval_rejected")
        assert len(rejections) == 1
        with app.state.session_factory() as session:
            timeout_steps = session.scalars(
                select(Step).where(
                    Step.run_id == run_id, Step.action == "approval_timeout"
                )
            ).all()
            assert len(timeout_steps) == 1
        assert fixture.call_count("POST /api/orders") == 0
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]

        second = _run_agent(client)
        second_id = second["approval_id"]
        second_run = second["run_id"]
        clock[0] = 2400.0
        barrier2 = threading.Barrier(2)

        def _race(index: int) -> tuple[int, dict[str, Any]]:
            local = TestClient(app)
            barrier2.wait(timeout=10)
            if index == 0:
                response = local.get(
                    f"/api/approvals/{second_id}", headers=FINANCE_HEADERS
                )
            else:
                response = local.post(
                    f"/api/approvals/{second_id}/approve", headers=MANAGER_HEADERS
                )
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            race_results = list(pool.map(_race, range(2)))
        assert sorted(status for status, _ in race_results) == [200, 409]
        timeout_body = next(body for status, body in race_results if status == 200)
        approve_body = next(body for status, body in race_results if status == 409)
        assert timeout_body["approval"] is None or timeout_body["run"]["task_state"] == "rejected"
        assert approve_body["error"]["error_type"] in {
            "approval_expired",
            "approval_already_decided",
        }
        with app.state.session_factory() as session:
            approval = session.get(Approval, second_id)
            assert approval is not None
            assert approval.decision == "rejected"
            assert approval.reason == "approval_expired"
        assert len(_audit_details(app, second_run, "approval_rejected")) == 1
        assert fixture.call_count("POST /api/orders") == 0
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]
