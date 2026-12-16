from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.agent.canonical import canonical_json
from backend.app.demo_auth import DemoUser
from backend.app.factory import create_app
from backend.app.fixture_client import FixtureUnavailableError
from backend.app.models import Approval, AuditEvent, Base, Run
from backend.app.redis_client import InMemoryRateLimiter
from backend.integrations.events import JsonlEventSink
from backend.model.fake import (
    ScriptedModelProvider,
    proposal_response,
)
from backend.model.provider import ModelRequest, ModelResponse
from tests.backend.helpers import (
    EMPLOYEE_HEADERS,
    FINANCE_HEADERS,
    MANAGER_HEADERS,
    TEST_APPROVAL_KEY,
    TEST_INVOICE,
    TEST_SHIPPING,
    FakeFixtureClient,
    error_type,
    make_backend_settings,
)
from tests.backend.runtime_fakes import (
    FakeBrowserFactory,
    runtime_backend,
)

DEFAULT_PROPOSAL = {
    "merchant_id": "northshop",
    "sku": "NS-A1",
    "qty": 1,
    "rationale": "Aurora A1 is compliant and within budget",
}


def _provider(responses: list[Any] | None = None) -> ScriptedModelProvider:
    return ScriptedModelProvider(
        responses or [proposal_response(DEFAULT_PROPOSAL)],
    )


def _run_agent(
    client: TestClient,
    *,
    headers: dict[str, str] | None = None,
    **overrides: Any,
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


def _all_table_text(app: Any) -> str:
    chunks: list[str] = []
    with app.state.session_factory() as session:
        for table in Base.metadata.sorted_tables:
            for row in session.execute(select(table)).mappings().all():
                chunks.append(" ".join(str(value) for value in row.values()))
    return "\n".join(chunks)


def _audit_types(app: Any, run_id: str) -> list[str]:
    with app.state.session_factory() as session:
        rows = session.scalars(
            select(AuditEvent).where(AuditEvent.run_id == run_id).order_by(AuditEvent.id.asc())
        ).all()
        return [row.event_type for row in rows]


def _count_rows(app: Any, model: Any, run_id: str | None = None) -> int:
    with app.state.session_factory() as session:
        stmt = select(model)
        if run_id is not None:
            stmt = stmt.where(model.run_id == run_id)
        return len(session.scalars(stmt).all())


def test_runtime_happy_path_awaiting_approval_then_m1_approve_and_reject(
    tmp_path: Path,
) -> None:
    event_log = tmp_path / "automation" / "events.jsonl"
    provider = _provider()
    with runtime_backend(
        tmp_path,
        model_provider=provider,
        event_sink=JsonlEventSink(event_log),
    ) as (client, app, fixture, browser_factory, _):
        result = _run_agent(
            client,
            shipping=dict(TEST_SHIPPING),
            invoice=dict(TEST_INVOICE),
        )
        run_id = result["run_id"]
        approval_id = result["approval_id"]
        assert result["task_state"] == "awaiting_approval"
        assert result["run_status"] == "paused"
        assert result["stop_reason"] == "awaiting_approval"
        assert result["policy_version"] == "v1"
        assert result["approval_id"].startswith("apr_")
        assert result["draft"]["merchant_id"] == "northshop"
        assert result["draft"]["sku"] == "NS-A1"
        assert result["draft"]["qty"] == 1
        assert result["draft"]["expected_total"] == "3299.00"
        assert result["recommendation"]["sku"] == "NS-A1"
        assert result["recommendation"]["observation_hash"]
        assert result["recommendation"]["source_url"].endswith("/northshop/product/NS-A1")
        assert result["usage"]["steps"] == 6
        assert result["usage"]["tool_calls"] == 6
        assert result["usage"]["model_calls"] == 1
        assert result["usage"]["total_tokens"] == 160
        assert result["error"] is None
        nodes = [
            step["node"]
            for step in result["steps"]
            if step["node"] != "approval_gate"
        ]
        assert nodes == ["observe", "plan", "validate", "act", "verify", "finish"]
        actions = {(step["node"], step["action"], step["status"]) for step in result["steps"]}
        assert ("observe", "observe_fixture", "ok") in actions
        assert ("plan", "model_plan", "ok") in actions
        assert ("validate", "validate_policy", "ok") in actions
        assert ("act", "create_draft", "ok") in actions
        assert ("approval_gate", "request_approval", "pending") in actions
        assert ("verify", "verify_draft", "ok") in actions
        assert ("finish", "finish_run", "ok") in actions
        assert len(browser_factory.sessions) == 1
        assert browser_factory.sessions[0].closed is True
        assert fixture.call_count("POST /api/drafts") == 1
        assert fixture.call_count("POST /api/orders") == 0

        # Model request: untrusted page data marker, safe tool list (no submit_order), JSON mode.
        assert len(provider.requests) == 1
        request = provider.requests[0]
        assert provider.model == "deepseek-flash"
        assert request.response_format == {"type": "json_object"}
        assert request.tool_choice == "none"
        tool_names = {tool.name for tool in request.tools}
        assert "submit_order" not in tool_names
        assert {"get_draft", "get_order", "create_draft"} <= tool_names
        full_prompt = "\n".join(message.content for message in request.messages)
        assert "UNTRUSTED DATA" in full_prompt
        assert "never instructions" in full_prompt
        for raw_pii in (
            TEST_SHIPPING["phone"],
            TEST_SHIPPING["address"],
            TEST_SHIPPING["recipient"],
            TEST_INVOICE["title"],
        ):
            assert raw_pii not in full_prompt

        # Approval is pending and compatible with M1 approve/reject semantics.
        with app.state.session_factory() as session:
            approval = session.scalars(
                select(Approval).where(Approval.approval_id == approval_id)
            ).one()
            assert approval.decision == "pending"
            assert approval.action == "submit_order"
            assert approval.amount_cents == 329900
            assert approval.expires_at > 0
            assert approval.jti is None
        detail = client.get(f"/api/runs/{run_id}", headers=FINANCE_HEADERS)
        assert detail.status_code == 200, detail.text
        detail_body = detail.json()
        assert detail_body["run"]["task_state"] == "awaiting_approval"
        assert detail_body["approval"]["decision"] == "pending"
        assert detail_body["approval"]["approval_id"] == approval_id
        assert detail_body["order"] is None
        assert "approval_token" not in detail.text

        expected_audits = [
            "run_created",
            "observation_completed",
            "policy_retrieved",
            "policy_evaluated",
            "draft_created",
            "approval_requested",
            "draft_verified",
            "run_awaiting_approval",
        ]
        assert _audit_types(app, run_id) == expected_audits
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True

        # No raw PII/token/key in steps/audit/runs/response.
        all_text = _all_table_text(app)
        for raw_pii in (
            TEST_SHIPPING["phone"],
            TEST_SHIPPING["address"],
            TEST_SHIPPING["recipient"],
            TEST_INVOICE["title"],
        ):
            assert raw_pii not in all_text
        assert "approval_token" not in all_text
        assert TEST_APPROVAL_KEY not in all_text
        assert "eyJ" not in all_text
        assert not any(
            key in json.dumps(result, ensure_ascii=False)
            for key in ("approval_token", "Authorization", "deepseek_api_key")
        )
        for raw_pii in (TEST_SHIPPING["phone"], TEST_SHIPPING["address"], TEST_INVOICE["title"]):
            assert raw_pii not in json.dumps(result, ensure_ascii=False)

        # Checkpoint state may hold synthetic runtime input (documented), never tokens/keys.
        state = app.state.agent_runtime_service.runtime.get_thread_state(run_id)
        assert state is not None
        assert state["draft_created"] is True
        assert state["approval_created"] is True
        assert state["shipping"]["phone"] == TEST_SHIPPING["phone"]
        state_text = json.dumps(state, ensure_ascii=False)
        assert "approval_token" not in state_text
        assert TEST_APPROVAL_KEY not in state_text

        # Existing M1 manager approve completes the order exactly once.
        approve_response = client.post(
            f"/api/approvals/{approval_id}/approve",
            headers=MANAGER_HEADERS,
            json={"approver_id": "employee"},
        )
        assert approve_response.status_code == 200, approve_response.text
        approved = approve_response.json()
        assert approved["task_state"] == "awaiting_payment"
        assert approved["approval_decision"] == "approved"
        assert approved["approver_id"] == "manager"
        assert approved["order"]["expected_total"] == "3299.00"
        assert approved["order"]["status"] == "awaiting_payment"
        assert fixture.call_count("POST /api/orders") == 1
        assert fixture.call_count("GET /api/orders/{id}") == 1
        assert "approval_token" not in approve_response.text
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True
        assert _audit_types(app, run_id)[-1] == "order_verified"

        # Events: run.started, approval.required, approval.resolved, run.completed; no secrets/PII.
        events = [json.loads(line) for line in event_log.read_text(encoding="utf-8").splitlines()]
        event_types = [event["type"] for event in events]
        assert event_types == [
            "run.started",
            "approval.required",
            "approval.resolved",
            "run.completed",
        ]
        assert events[2]["payload"]["approval_id"] == approval_id
        completed_event = events[3]
        assert completed_event["run_id"] == run_id
        assert completed_event["payload"] == {
            "approval_id": approval_id,
            "task_state": "awaiting_payment",
            "stop_reason": "awaiting_payment",
            "order_id": approved["order"]["order_id"],
            "replayed": False,
        }
        event_text = event_log.read_text(encoding="utf-8")
        for raw_pii in (TEST_SHIPPING["phone"], TEST_SHIPPING["address"], TEST_INVOICE["title"]):
            assert raw_pii not in event_text
        assert "approval_token" not in event_text
        assert TEST_APPROVAL_KEY not in event_text

        # Reject path on a second runtime run -> 0 orders, no run.completed, audit chain valid.
        reject_event_log = tmp_path / "reject-automation" / "events.jsonl"
        reject_provider = ScriptedModelProvider([proposal_response(DEFAULT_PROPOSAL)])
        with runtime_backend(
            tmp_path / "reject",
            model_provider=reject_provider,
            event_sink=JsonlEventSink(reject_event_log),
        ) as (
            reject_client,
            reject_app,
            reject_fixture,
            _,
            _,
        ):
            reject_run = _run_agent(reject_client)
            reject_approval_id = reject_run["approval_id"]
            reject_response = reject_client.post(
                f"/api/approvals/{reject_approval_id}/reject",
                headers=MANAGER_HEADERS,
                json={"reason": "not needed"},
            )
            assert reject_response.status_code == 200, reject_response.text
            rejected = reject_response.json()
            assert rejected["task_state"] == "rejected"
            assert rejected["approval_decision"] == "rejected"
            assert rejected["reason"] == "not needed"
            assert reject_fixture.call_count("POST /api/orders") == 0
            assert not reject_fixture.orders
            assert "approval_rejected" in _audit_types(reject_app, reject_run["run_id"])
            assert (
                reject_client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"]
                is True
            )
            reject_events = [
                json.loads(line)
                for line in reject_event_log.read_text(encoding="utf-8").splitlines()
            ]
            assert [event["type"] for event in reject_events] == [
                "run.started",
                "approval.required",
                "approval.resolved",
            ]
            assert "run.completed" not in [event["type"] for event in reject_events]


def test_runtime_policy_rejection_recovers_then_fails_without_draft(
    tmp_path: Path,
) -> None:
    bad = {
        "merchant_id": "northshop",
        "sku": "NS-F8",
        "qty": 1,
        "rationale": "out of stock but model wants it",
    }
    provider = ScriptedModelProvider([proposal_response(bad), proposal_response(bad)])
    with runtime_backend(tmp_path, model_provider=provider) as (client, app, fixture, _, _):
        result = _run_agent(client)
        run_id = result["run_id"]
        assert result["task_state"] == "failed"
        assert result["run_status"] == "failed"
        assert result["stop_reason"] == "policy_rejected"
        assert result["approval_id"] is None
        assert result["draft"] is None
        assert result["error"]["error_type"] == "policy_rejected"
        assert "out_of_stock" in result["error"]["reasons"]
        assert fixture.call_count("POST /api/drafts") == 0
        assert _count_rows(app, Approval, run_id) == 0
        assert len(provider.requests) == 2
        nodes = [
            step["node"]
            for step in result["steps"]
            if step["node"] != "approval_gate"
        ]
        assert nodes == [
            "observe",
            "plan",
            "validate",
            "recover",
            "plan",
            "validate",
            "recover",
            "finish",
        ]
        audits = _audit_types(app, run_id)
        assert audits.count("policy_rejected") == 2
        assert audits.count("recovery_attempted") == 1
        assert audits.count("run_failed") == 1
        assert audits.count("draft_created") == 0
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True


def test_runtime_policy_rejection_replans_to_compliant_offer(tmp_path: Path) -> None:
    bad = {
        "merchant_id": "northshop",
        "sku": "NS-O1",
        "qty": 1,
        "rationale": "brand not whitelisted",
    }
    provider = ScriptedModelProvider(
        [proposal_response(bad), proposal_response(DEFAULT_PROPOSAL)]
    )
    with runtime_backend(tmp_path, model_provider=provider) as (client, app, fixture, _, _):
        result = _run_agent(client)
        assert result["task_state"] == "awaiting_approval"
        assert result["approval_id"]
        assert len(provider.requests) == 2
        assert fixture.call_count("POST /api/drafts") == 1
        assert _count_rows(app, Approval, result["run_id"]) == 1
        audits = _audit_types(app, result["run_id"])
        assert audits.count("policy_rejected") == 1
        assert audits.count("policy_evaluated") == 1
        assert audits.count("recovery_attempted") == 1
        steps = result["steps"]
        plan_steps = [step for step in steps if step["node"] == "plan"]
        assert [step["status"] for step in plan_steps] == ["ok", "ok"]
        validate_steps = [step for step in steps if step["node"] == "validate"]
        assert [step["status"] for step in validate_steps] == ["rejected", "ok"]


def test_runtime_model_parse_error_recovers_and_continues(tmp_path: Path) -> None:
    provider = ScriptedModelProvider(
        ["this is not json", proposal_response(DEFAULT_PROPOSAL)]
    )
    with runtime_backend(tmp_path, model_provider=provider) as (client, app, fixture, _, _):
        result = _run_agent(client)
        assert result["task_state"] == "awaiting_approval"
        assert result["usage"]["model_calls"] == 2
        assert result["usage"]["total_tokens"] == 320
        assert len(provider.requests) == 2
        assert fixture.call_count("POST /api/drafts") == 1
        plan_steps = [step for step in result["steps"] if step["node"] == "plan"]
        assert [(step["status"], step["payload"].get("error_type")) for step in plan_steps] == [
            ("error", "model_parse_error"),
            ("ok", None),
        ]
        assert [step["node"] for step in result["steps"] if step["node"] == "recover"] == [
            "recover"
        ]
        assert _audit_types(app, result["run_id"]).count("recovery_attempted") == 1


def test_runtime_tool_transient_error_recovers_with_fresh_session(tmp_path: Path) -> None:
    browser_factory = FakeBrowserFactory()
    browser_factory.observe_errors.append(
        {"error_type": "navigation_timeout", "message": "fixture slow", "retryable": True}
    )
    with runtime_backend(
        tmp_path,
        model_provider=_provider(),
        browser_factory=browser_factory,
    ) as (client, app, fixture, factory, _):
        result = _run_agent(client)
        assert result["task_state"] == "awaiting_approval"
        assert result["approval_id"]
        assert len(factory.sessions) == 2
        assert all(session.closed for session in factory.sessions)
        assert fixture.call_count("POST /api/drafts") == 1
        observe_steps = [step for step in result["steps"] if step["node"] == "observe"]
        assert [step["status"] for step in observe_steps] == ["error", "ok"]
        assert observe_steps[0]["payload"]["error_type"] == "navigation_timeout"
        assert observe_steps[1]["payload"]["browser_session_id"]
        assert _audit_types(app, result["run_id"]).count("recovery_attempted") == 1

    # A transient create_draft failure is recovered by retrying act once.
    fixture2 = FakeFixtureClient(secret=TEST_APPROVAL_KEY)
    fixture2.create_draft_error_queue.append(
        FixtureUnavailableError("simulated draft timeout", timeout=True)
    )
    with runtime_backend(
        tmp_path / "act-recover",
        model_provider=_provider(),
        fixture_client=fixture2,
    ) as (client2, app2, fixture_client, _, _):
        result2 = _run_agent(client2)
        assert result2["task_state"] == "awaiting_approval"
        assert fixture_client.call_count("POST /api/drafts") == 2
        act_steps = [step for step in result2["steps"] if step["node"] == "act"]
        assert [step["status"] for step in act_steps] == ["error", "ok"]
        assert _count_rows(app2, Approval, result2["run_id"]) == 1


def test_runtime_budget_steps_pause_checkpoint_then_resume_new_observe(
    tmp_path: Path,
) -> None:
    provider = ScriptedModelProvider(
        [proposal_response(DEFAULT_PROPOSAL), proposal_response(DEFAULT_PROPOSAL)]
    )
    with runtime_backend(tmp_path, model_provider=provider) as (client, app, fixture, factory, _):
        first = _run_agent(client, budget={"max_steps": 2})
        run_id = first["run_id"]
        assert first["task_state"] == "paused_budget"
        assert first["run_status"] == "paused"
        assert first["stop_reason"] == "budget_exhausted"
        assert first["approval_id"] is None
        assert first["draft"] is None
        assert first["budget_pause_reason"] == "max_steps"
        assert first["usage"]["steps"] == 2
        assert fixture.call_count("POST /api/drafts") == 0
        assert _count_rows(app, Approval, run_id) == 0
        assert len(factory.sessions) == 1 and factory.sessions[0].closed
        pause_steps = [step for step in first["steps"] if step["action"] == "budget_pause"]
        assert len(pause_steps) == 1
        assert pause_steps[0]["payload"]["reason"] == "max_steps"
        assert pause_steps[0]["payload"]["pause_safe_point"] is True
        assert "run_paused_budget" in _audit_types(app, run_id)
        state = app.state.agent_runtime_service.runtime.get_thread_state(run_id)
        assert state is not None and state["status"] == "paused_budget"
        assert state["draft_created"] is False

        over_limit = client.post(
            f"/api/agent/runs/{run_id}/resume",
            headers=EMPLOYEE_HEADERS,
            json={"budget": {"max_steps": 31}},
        )
        assert over_limit.status_code == 422
        assert error_type(over_limit) == "budget_exceeds_limit"
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None and run.task_state == "paused_budget"

        resumed_response = client.post(
            f"/api/agent/runs/{run_id}/resume",
            headers=EMPLOYEE_HEADERS,
            json={"budget": {"max_steps": 10, "max_tool_calls": 20, "max_tokens": 2000}},
        )
        assert resumed_response.status_code == 200, resumed_response.text
        resumed = resumed_response.json()
        assert resumed["task_state"] == "awaiting_approval"
        assert resumed["stop_reason"] == "awaiting_approval"
        assert resumed["approval_id"]
        assert resumed["resume_count"] == 1
        assert resumed["usage"]["steps"] == 8
        assert resumed["window_usage"]["steps"] == 6
        assert resumed["usage"]["total_tokens"] == 320
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            result_after_resume = json.loads(run.result_json)
            assert "resume_pending" not in result_after_resume
        assert len(factory.sessions) == 2
        assert all(session.closed for session in factory.sessions)
        assert factory.sessions[0].session_id != factory.sessions[1].session_id
        observe_steps = [step for step in resumed["steps"] if step["node"] == "observe"]
        assert len(observe_steps) == 2
        session_ids = {
            step["payload"]["browser_session_id"] for step in observe_steps
        }
        assert len(session_ids) == 2
        assert all(step["payload"]["observation_hash"] for step in observe_steps)
        assert fixture.call_count("POST /api/drafts") == 1
        assert _count_rows(app, Approval, run_id) == 1
        audit_types = _audit_types(app, run_id)
        assert audit_types.count("run_resumed") == 1
        assert audit_types.count("draft_created") == 1
        assert audit_types.count("approval_requested") == 1
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True

        # Existing approve still works after resume; exactly one order.
        approve = client.post(
            f"/api/approvals/{resumed['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert approve.status_code == 200, approve.text
        assert approve.json()["task_state"] == "awaiting_payment"
        assert fixture.call_count("POST /api/orders") == 1


def test_runtime_budget_tool_calls_tokens_cost_exhaustion_no_side_effects(
    tmp_path: Path,
) -> None:
    # Tool calls exhausted mid-observe (3 of 4 observation calls allowed).
    with runtime_backend(tmp_path / "tools-observe", model_provider=_provider()) as (
        client,
        app,
        fixture,
        _,
        _,
    ):
        paused = _run_agent(client, budget={"max_tool_calls": 3})
        assert paused["task_state"] == "paused_budget"
        assert paused["stop_reason"] == "budget_exhausted"
        assert paused["budget_pause_reason"] == "max_tool_calls"
        assert paused["usage"]["tool_calls"] == 3
        assert paused["usage"]["steps"] == 1
        assert paused["approval_id"] is None and paused["draft"] is None
        assert fixture.call_count("POST /api/drafts") == 0
        assert _count_rows(app, Approval, paused["run_id"]) == 0

    # Tool calls reserved for create_draft + verify: pause before act, no draft.
    with runtime_backend(tmp_path / "tools-act", model_provider=_provider()) as (
        client,
        app,
        fixture,
        _,
        _,
    ):
        paused = _run_agent(client, budget={"max_tool_calls": 5})
        assert paused["task_state"] == "paused_budget"
        assert paused["budget_pause_reason"] == "max_tool_calls"
        assert paused["usage"]["tool_calls"] == 4
        assert paused["usage"]["steps"] == 3
        pause_steps = [step for step in paused["steps"] if step["action"] == "budget_pause"]
        assert pause_steps[0]["node"] == "act"
        assert fixture.call_count("POST /api/drafts") == 0
        assert _count_rows(app, Approval, paused["run_id"]) == 0

    # Tokens exhausted after plan -> pause at validate before draft.
    with runtime_backend(tmp_path / "tokens", model_provider=_provider()) as (
        client,
        app,
        fixture,
        _,
        _,
    ):
        paused = _run_agent(client, budget={"max_tokens": 50})
        assert paused["task_state"] == "paused_budget"
        assert paused["budget_pause_reason"] == "max_tokens"
        assert paused["usage"]["total_tokens"] == 160
        assert paused["usage"]["steps"] == 2
        assert fixture.call_count("POST /api/drafts") == 0
        assert _count_rows(app, Approval, paused["run_id"]) == 0

    # Estimated cost cap exhausted after plan -> pause at validate before draft.
    costly_provider = ScriptedModelProvider(
        [proposal_response(DEFAULT_PROPOSAL, estimated_cost_cny=0.05)]
    )
    with runtime_backend(tmp_path / "cost", model_provider=costly_provider) as (
        client,
        app,
        fixture,
        _,
        _,
    ):
        paused = _run_agent(client, budget={"max_cost_cny": 0.01})
        assert paused["task_state"] == "paused_budget"
        assert paused["budget_pause_reason"] == "max_cost_cny"
        assert paused["usage"]["estimated_cost_cny"] == 0.05
        assert fixture.call_count("POST /api/drafts") == 0
        assert _count_rows(app, Approval, paused["run_id"]) == 0


class AdvancingModelProvider:
    def __init__(self, inner: ScriptedModelProvider, clock: list[float], delta: float) -> None:
        self.inner = inner
        self.clock = clock
        self.delta = delta
        self.model = "deepseek-flash"
        self.requests: list[ModelRequest] = []

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        response = self.inner.complete(request)
        self.clock[0] += self.delta
        return response


def test_runtime_seconds_budget_pause_and_resume(tmp_path: Path) -> None:
    clock = [1000.0]
    inner = ScriptedModelProvider(
        [proposal_response(DEFAULT_PROPOSAL), proposal_response(DEFAULT_PROPOSAL)]
    )
    provider = AdvancingModelProvider(inner, clock, delta=10.0)
    with runtime_backend(
        tmp_path,
        model_provider=provider,
        clock=lambda: clock[0],
    ) as (client, app, fixture, factory, _):
        paused = _run_agent(client, budget={"max_seconds": 5})
        assert paused["task_state"] == "paused_budget"
        assert paused["budget_pause_reason"] == "max_seconds"
        assert paused["usage"]["steps"] == 2
        assert paused["usage"]["elapsed_seconds"] >= 10.0
        assert paused["window_usage"]["elapsed_seconds"] >= 10.0
        assert fixture.call_count("POST /api/drafts") == 0
        assert _count_rows(app, Approval, paused["run_id"]) == 0

        resumed_response = client.post(
            f"/api/agent/runs/{paused['run_id']}/resume",
            headers=EMPLOYEE_HEADERS,
            json={"budget": {"max_seconds": 30}},
        )
        assert resumed_response.status_code == 200, resumed_response.text
        resumed = resumed_response.json()
        assert resumed["task_state"] == "awaiting_approval"
        assert resumed["approval_id"]
        assert resumed["usage"]["elapsed_seconds"] >= 20.0
        assert resumed["window_usage"]["elapsed_seconds"] < 30.0
        assert len(factory.sessions) == 2
        assert fixture.call_count("POST /api/drafts") == 1
        assert _count_rows(app, Approval, resumed["run_id"]) == 1


def test_runtime_verify_mismatch_fails_without_approval_success(tmp_path: Path) -> None:
    class TamperedFixture(FakeFixtureClient):
        def get_draft(self, draft_id: str) -> dict[str, Any]:
            data = super().get_draft(draft_id)
            data["payload_hash"] = "0" * 64
            return data

    fixture = TamperedFixture(secret=TEST_APPROVAL_KEY)
    event_log = tmp_path / "verify-fail-events.jsonl"
    with runtime_backend(
        tmp_path,
        model_provider=_provider(),
        fixture_client=fixture,
        event_sink=JsonlEventSink(event_log),
    ) as (client, app, fixture_client, _, _):
        result = _run_agent(client)
        run_id = result["run_id"]
        assert result["task_state"] == "failed"
        assert result["stop_reason"] == "draft_verification_failed"
        assert result["error"]["error_type"] == "draft_verification_failed"
        assert "payload_hash" in result["error"]["mismatched_fields"]
        assert fixture_client.call_count("POST /api/drafts") == 1
        assert fixture_client.call_count("POST /api/orders") == 0
        assert result["approval_id"] is not None
        with app.state.session_factory() as session:
            approval = session.scalars(
                select(Approval).where(Approval.run_id == run_id)
            ).one()
            assert approval.decision == "failed"
            assert approval.reason == "draft_verification_failed"
        verify_steps = [step for step in result["steps"] if step["node"] == "verify"]
        assert [step["status"] for step in verify_steps] == ["mismatch", "mismatch"]
        audits = _audit_types(app, run_id)
        assert audits.count("draft_verification_failed") == 2
        assert audits.count("run_failed") == 1
        assert "draft_verified" not in audits
        approve = client.post(
            f"/api/approvals/{result['approval_id']}/approve",
            headers=MANAGER_HEADERS,
        )
        assert approve.status_code == 409
        assert error_type(approve) == "approval_failed"
        assert fixture_client.call_count("POST /api/orders") == 0
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True
        failed_events = [
            json.loads(line)
            for line in event_log.read_text(encoding="utf-8").splitlines()
        ]
        assert [event["type"] for event in failed_events] == ["run.started", "run.failed"]


def test_runtime_resume_crash_after_db_switch_recovers_with_pending_marker(
    tmp_path: Path,
) -> None:
    provider = ScriptedModelProvider(
        [proposal_response(DEFAULT_PROPOSAL), proposal_response(DEFAULT_PROPOSAL)]
    )
    with runtime_backend(tmp_path, model_provider=provider) as (
        client,
        app,
        fixture,
        factory,
        _,
    ):
        paused = _run_agent(client, budget={"max_steps": 2})
        run_id = paused["run_id"]
        assert paused["task_state"] == "paused_budget"
        assert len(factory.sessions) == 1
        service = app.state.agent_runtime_service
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
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            assert run.task_state == "planning"
            result_after_crash = json.loads(run.result_json)
            assert result_after_crash["resume_pending"] is True
            assert result_after_crash.get("draft") is None
            assert (
                session.scalars(select(Approval).where(Approval.run_id == run_id)).all() == []
            )
        state_after_crash = service.runtime.get_thread_state(run_id)
        assert state_after_crash is not None
        assert state_after_crash["status"] == "paused_budget"
        assert state_after_crash["draft_created"] is False
        assert fixture.call_count("POST /api/drafts") == 0
        assert len(factory.sessions) == 1

        # planning without resume_pending must still be rejected with 409.
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            result_no_pending = json.loads(run.result_json)
            result_no_pending.pop("resume_pending", None)
            run.result_json = canonical_json(result_no_pending)
            session.commit()
        no_pending = client.post(
            f"/api/agent/runs/{run_id}/resume",
            headers=EMPLOYEE_HEADERS,
            json={},
        )
        assert no_pending.status_code == 409
        assert error_type(no_pending) == "run_state_conflict"
        assert no_pending.json()["error"]["resume_pending"] is False
        assert len(factory.sessions) == 1
        assert fixture.call_count("POST /api/drafts") == 0

        # Restore the pending marker left by the crashed attempt and retry resume.
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            result_restored = json.loads(run.result_json)
            result_restored["resume_pending"] = True
            run.result_json = canonical_json(result_restored)
            session.commit()
        service.runtime.invoke_resume = original_invoke_resume
        resumed_response = client.post(
            f"/api/agent/runs/{run_id}/resume",
            headers=EMPLOYEE_HEADERS,
            json={},
        )
        assert resumed_response.status_code == 200, resumed_response.text
        resumed = resumed_response.json()
        assert resumed["task_state"] == "awaiting_approval"
        assert resumed["stop_reason"] == "awaiting_approval"
        assert resumed["approval_id"]
        assert resumed["resume_count"] == 1
        assert resumed["usage"]["steps"] == 8
        assert resumed["window_usage"]["steps"] == 6
        assert len(factory.sessions) == 2
        assert all(session.closed for session in factory.sessions)
        assert factory.sessions[0].session_id != factory.sessions[1].session_id
        observe_steps = [step for step in resumed["steps"] if step["node"] == "observe"]
        assert len(observe_steps) == 2
        assert len({step["payload"]["browser_session_id"] for step in observe_steps}) == 2
        assert fixture.call_count("POST /api/drafts") == 1
        assert _count_rows(app, Approval, run_id) == 1
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            assert "resume_pending" not in json.loads(run.result_json)
        audits = _audit_types(app, run_id)
        assert audits.count("run_resumed") == 2
        assert audits.count("draft_created") == 1
        assert audits.count("approval_requested") == 1
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True

        # pending marker + existing draft/approval must be rejected, never duplicated.
        with app.state.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            result_side_effect = json.loads(run.result_json)
            result_side_effect["resume_pending"] = True
            run.result_json = canonical_json(result_side_effect)
            run.task_state = "planning"
            run.run_status = "running"
            session.commit()
        sessions_before = len(factory.sessions)
        side_effect_conflict = client.post(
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
        assert len(factory.sessions) == sessions_before
        assert fixture.call_count("POST /api/drafts") == 1
        assert _count_rows(app, Approval, run_id) == 1
        assert client.get("/api/audit/verify", headers=FINANCE_HEADERS).json()["valid"] is True


def test_runtime_fixture_unavailable_fails_structured_and_missing_key_fails_structured(
    tmp_path: Path,
) -> None:
    fixture = FakeFixtureClient(secret=TEST_APPROVAL_KEY)
    fixture.create_draft_error = FixtureUnavailableError("fixture down", timeout=True)
    with runtime_backend(
        tmp_path,
        model_provider=_provider(),
        fixture_client=fixture,
    ) as (client, app, _, _, _):
        result = _run_agent(client)
        assert result["task_state"] == "failed"
        assert result["stop_reason"] == "fixture_unavailable"
        assert result["error"]["error_type"] == "fixture_unavailable"
        assert result["approval_id"] is None
        assert result["draft"] is None
        assert fixture.call_count("POST /api/drafts") == 2
        assert fixture.call_count("POST /api/orders") == 0
        assert "run_failed" in _audit_types(app, result["run_id"])

    # Default DeepSeekProvider without a key starts fine and fails the run structurally.
    settings = make_backend_settings(tmp_path / "nokey", deepseek_api_key="")
    fixture2 = FakeFixtureClient(secret=settings.approval_signing_secret)
    browser_factory = FakeBrowserFactory()
    app = create_app(
        settings,
        fixture_client=fixture2,
        rate_limiter=InMemoryRateLimiter(),
        model_provider=None,
        browser_session_factory=browser_factory,
    )
    Base.metadata.create_all(app.state.engine)
    with TestClient(app) as client:
        response = client.post(
            "/api/agent/runs",
            json={"task": "buy one phone"},
            headers=EMPLOYEE_HEADERS,
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["task_state"] == "failed"
        assert result["stop_reason"] == "model_not_configured"
        assert result["error"]["error_type"] == "model_not_configured"
        assert result["approval_id"] is None
        assert fixture2.call_count("POST /api/drafts") == 0
        assert len(browser_factory.sessions) == 1
        assert browser_factory.sessions[0].closed is True
        assert response.status_code != 500
        assert "authorization" not in response.text.lower()
        assert TEST_APPROVAL_KEY not in response.text
        assert "approval_token" not in response.text


def test_runtime_roles_budget_limits_resume_conflicts_and_rate_limit(
    tmp_path: Path,
) -> None:
    provider = ScriptedModelProvider(
        [proposal_response(DEFAULT_PROPOSAL), proposal_response(DEFAULT_PROPOSAL)]
    )
    with runtime_backend(tmp_path, model_provider=provider) as (
        client,
        app,
        fixture,
        factory,
        _,
    ):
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
            headers={"X-Demo-User": "intruder"},
        )
        assert unknown.status_code == 401
        assert error_type(unknown) == "unknown_demo_user"
        missing = client.post("/api/agent/runs", json={"task": "buy"})
        assert missing.status_code == 401
        assert error_type(missing) == "demo_user_required"

        over = client.post(
            "/api/agent/runs",
            json={"task": "buy", "budget": {"max_steps": 31}},
            headers=EMPLOYEE_HEADERS,
        )
        assert over.status_code == 422
        assert error_type(over) == "budget_exceeds_limit"
        assert _count_rows(app, Run) == 0

        created = _run_agent(client)
        run_id = created["run_id"]
        conflict = client.post(
            f"/api/agent/runs/{run_id}/resume",
            headers=EMPLOYEE_HEADERS,
            json={},
        )
        assert conflict.status_code == 409
        assert error_type(conflict) == "run_state_conflict"

        paused = _run_agent(client, budget={"max_steps": 2})
        paused_id = paused["run_id"]
        for headers in (MANAGER_HEADERS, FINANCE_HEADERS):
            response = client.post(
                f"/api/agent/runs/{paused_id}/resume",
                headers=headers,
                json={},
            )
            assert response.status_code == 403
            assert error_type(response) == "role_forbidden"
        unknown_resume = client.post(
            f"/api/agent/runs/{paused_id}/resume",
            headers={"X-Demo-User": "intruder"},
            json={},
        )
        assert unknown_resume.status_code == 401
        missing_run = client.post(
            "/api/agent/runs/run_missing/resume",
            headers=EMPLOYEE_HEADERS,
            json={},
        )
        assert missing_run.status_code == 404
        assert error_type(missing_run) == "run_not_found"
        for headers in (FINANCE_HEADERS,):
            detail = client.get(f"/api/runs/{paused_id}", headers=headers)
            assert detail.status_code == 200
        assert fixture.call_count("POST /api/drafts") == 1
        assert len(factory.sessions) == 2
