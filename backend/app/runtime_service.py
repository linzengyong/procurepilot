from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Executor, Future, wait
from contextlib import contextmanager
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.agent.approval import (
    SUBMIT_ORDER_ACTION,
    generate_approval_id,
)
from backend.agent.approval_card import build_approval_card
from backend.agent.browser import PlaywrightBrowserSessionFactory
from backend.agent.budget import (
    BudgetLimits,
    audit_usage,
    empty_usage,
    usage_from_dict,
)
from backend.agent.canonical import (
    canonical_json,
    decimal_to_cents,
    format_cents,
    format_money,
    now_iso,
)
from backend.agent.origins import origin_from_base_url
from backend.agent.policy import PolicyEngine
from backend.agent.redaction import redact_invoice, redact_shipping
from backend.agent.runtime import AgentRuntime, BrowserSessionFactory
from backend.agent.state_machine import TaskState, run_status_for, validate_transition
from backend.agent.tools import build_business_tool_source
from backend.app import audit
from backend.app.approval_cards import (
    approval_card_for,
    card_json_for,
    sync_card_decision,
)
from backend.app.config import Settings
from backend.app.db import write_guard
from backend.app.demo_auth import DemoUser
from backend.app.errors import AppError
from backend.app.fixture_client import FixtureGateway
from backend.app.models import Approval, Run, Step
from backend.app.schemas import (
    AgentBudgetOverride,
    AgentResumeRequest,
    AgentRunRequest,
)
from backend.gateway import ModelCallLayer
from backend.integrations.events import (
    AutomationEventSink,
    emit_event_sync,
    make_event,
)
from backend.integrations.tools import ToolSource
from backend.model.provider import ModelProvider
from backend.rag.qa import PolicyQAService


class AgentRuntimeService:
    """App-layer orchestration + persistence for the M2a LangGraph runtime."""

    def __init__(
        self,
        *,
        settings: Settings,
        engine: Engine,
        session_factory: sessionmaker[Session],
        fixture_client: FixtureGateway,
        model_provider: ModelProvider,
        event_sink: AutomationEventSink,
        checkpointer: Any,
        clock: Callable[[], float] | None = None,
        runtime_clock: Callable[[], float] | None = None,
        browser_session_factory: BrowserSessionFactory | None = None,
        model_call_layer: ModelCallLayer | None = None,
        policy_qa_service: PolicyQAService | None = None,
        background_runner: Callable[[str, str, dict[str, Any]], Any] | None = None,
    ) -> None:
        self.settings = settings
        self.engine = engine
        self.session_factory = session_factory
        self.fixture_client = fixture_client
        self.model_provider = model_provider
        self.model_call_layer = model_call_layer
        self.policy_qa_service = policy_qa_service
        self.background_runner = background_runner
        self._background_lock = threading.Lock()
        self._background_futures: set[Future[Any]] = set()
        self.event_sink = event_sink
        self.checkpointer = checkpointer
        self.clock = clock or time.time
        self.runtime_clock = runtime_clock or clock or time.monotonic
        self.policy = PolicyEngine(
            allowed_origins=[origin_from_base_url(settings.fixture_base_url)]
        )
        self.business_tools: ToolSource = build_business_tool_source(fixture_client)
        self.browser_session_factory: BrowserSessionFactory = (
            browser_session_factory
            or PlaywrightBrowserSessionFactory(settings.fixture_base_url)
        )
        self.runtime = AgentRuntime(
            model_provider=model_provider,
            policy=self.policy,
            store=self,
            business_tools=self.business_tools,
            browser_session_factory=self.browser_session_factory,
            event_sink=event_sink,
            fixture_base_url=settings.fixture_base_url,
            checkpointer=checkpointer,
            clock=self.runtime_clock,
            model_call_layer=model_call_layer,
            policy_qa_service=policy_qa_service,
        )

    # ------------------------------------------------------------------ helpers
    @contextmanager
    def _write_session(self) -> Iterator[Session]:
        with write_guard(self.engine), self.session_factory() as session:
            yield session

    def _append_step(
        self,
        session: Session,
        run_id: str,
        *,
        node: str,
        action: str,
        status: str,
        payload: dict[str, Any] | None = None,
        duration_ms: int | None = None,
    ) -> Step:
        max_no = session.scalar(select(func.max(Step.step_no)).where(Step.run_id == run_id))
        step = Step(
            step_id=f"step_{uuid4().hex}",
            run_id=run_id,
            step_no=int(max_no or 0) + 1,
            node=node,
            action=action,
            status=status,
            payload_json=canonical_json(payload or {}),
            duration_ms=duration_ms,
            created_at=now_iso(),
        )
        session.add(step)
        session.flush()
        return step

    def _transition_run(
        self,
        session: Session,
        run: Run,
        to_state: TaskState,
        *,
        stop_reason: str | None = None,
        clear_stop_reason: bool = False,
    ) -> None:
        validate_transition(TaskState(run.task_state), to_state)
        run.task_state = to_state.value
        run.run_status = run_status_for(to_state).value
        if clear_stop_reason:
            run.stop_reason = None
        elif stop_reason is not None:
            run.stop_reason = stop_reason
        run.updated_at = now_iso()

    def _result(self, run: Run) -> dict[str, Any]:
        if not run.result_json:
            return {}
        try:
            parsed = json.loads(run.result_json)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def _set_result(self, run: Run, result: dict[str, Any]) -> None:
        run.result_json = canonical_json(result)

    @staticmethod
    def _recommendation_citations(
        recommendation: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        if isinstance(recommendation, dict):
            value = recommendation.get("policy_citations")
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return []

    def _budget_json(self, run: Run) -> dict[str, Any]:
        if not run.budget_json:
            return {}
        try:
            parsed = json.loads(run.budget_json)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def _draft_summary(self, draft: dict[str, Any]) -> dict[str, Any]:
        return {
            "draft_id": str(draft["draft_id"]),
            "merchant_id": str(draft["merchant_id"]),
            "sku": str(draft["sku"]),
            "qty": int(draft["qty"]),
            "unit_price": format_money(draft["unit_price"]),
            "shipping_fee": format_money(draft.get("shipping_fee", "0.00")),
            "expected_total": format_money(draft["expected_total"]),
            "currency": str(draft.get("currency") or "CNY"),
            "quote_version": int(draft["quote_version"]),
            "payload_hash": str(draft["payload_hash"]),
            "idempotency_key": str(draft["idempotency_key"]),
            "status": str(draft.get("status") or "open"),
            "created_at": draft.get("created_at"),
        }

    def _approval_summary(self, approval: Approval) -> dict[str, Any]:
        return {
            "approval_id": approval.approval_id,
            "run_id": approval.run_id,
            "action": approval.action,
            "payload_hash": approval.payload_hash,
            "quote_version": approval.quote_version,
            "amount": format_cents(approval.amount_cents),
            "approver_id": approval.approver_id,
            "decision": approval.decision,
            "jti": approval.jti,
            "reason": approval.reason,
            "jti_consumed_at": approval.jti_consumed_at,
            "expires_at": approval.expires_at,
            "decided_at": approval.decided_at,
            "created_at": approval.created_at,
        }

    def _approval_card(self, approval: Approval, run: Run | None = None) -> dict[str, Any]:
        return approval_card_for(approval, run)

    def _run_summary(self, run: Run) -> dict[str, Any]:
        result = self._result(run)
        return {
            "run_id": run.run_id,
            "task": run.task,
            "task_state": run.task_state,
            "run_status": run.run_status,
            "stop_reason": run.stop_reason,
            "policy_version": run.policy_version,
            "seed_version": run.seed_version,
            "budget": self._budget_json(run),
            "draft": result.get("draft"),
            "order": result.get("order"),
            "created_at": run.created_at,
            "updated_at": run.updated_at,
        }

    def _step_dict(self, step: Step) -> dict[str, Any]:
        try:
            payload = json.loads(step.payload_json)
        except json.JSONDecodeError:
            payload = {}
        return {
            "step_id": step.step_id,
            "step_no": step.step_no,
            "node": step.node,
            "action": step.action,
            "status": step.status,
            "payload": payload,
            "duration_ms": step.duration_ms,
            "created_at": step.created_at,
        }

    def _effective_limits(self, override: AgentBudgetOverride | None) -> BudgetLimits:
        server = BudgetLimits(
            max_steps=self.settings.max_steps,
            max_tokens=self.settings.max_tokens_per_run,
            max_tool_calls=self.settings.max_tool_calls_per_run,
            max_seconds=float(self.settings.max_seconds_per_run),
            max_cost_cny=float(self.settings.max_cost_cny_per_run),
        )
        if override is None:
            return server
        requested: dict[str, Any] = {
            "max_steps": override.max_steps,
            "max_tokens": override.max_tokens,
            "max_tool_calls": override.max_tool_calls,
            "max_seconds": override.max_seconds,
            "max_cost_cny": override.max_cost_cny,
        }
        values = server.model_dump()
        for field, value in requested.items():
            if value is None:
                continue
            cap = float(values[field])
            if field == "max_cost_cny":
                if cap > 0 and float(value) > cap:
                    raise self._budget_override_error(field, value, cap)
                if cap == 0:
                    # Server cost cap disabled: an explicit positive request adds a tighter cap.
                    values[field] = float(value)
                    continue
            elif float(value) > cap:
                raise self._budget_override_error(field, value, cap)
            values[field] = value
        return BudgetLimits.model_validate(values)

    def _budget_override_error(
        self, field: str, requested: Any, server_limit: float
    ) -> AppError:
        return AppError(
            422,
            "budget_exceeds_limit",
            f"requested budget {field} exceeds the server limit",
            retryable=False,
            suggested_fix="lower the requested budget; request budgets may only be tightened",
            extra={
                "field": field,
                "requested": requested,
                "server_limit": server_limit,
            },
        )

    def _budget_metadata(
        self,
        limits: BudgetLimits,
        *,
        usage: dict[str, Any],
        window_usage: dict[str, Any],
        resume_count: int,
    ) -> dict[str, Any]:
        return {
            "limits": limits.model_dump(),
            "usage": usage,
            "window_usage": window_usage,
            "resume_count": resume_count,
            "max_steps": limits.max_steps,
            "max_tokens_per_run": limits.max_tokens,
            "max_seconds_per_run": limits.max_seconds,
            "max_tool_calls_per_run": limits.max_tool_calls,
        }

    # ------------------------------------------------------- RuntimeStore methods
    def record_step(
        self,
        run_id: str,
        *,
        node: str,
        action: str,
        status: str,
        payload: dict[str, Any],
        duration_ms: int | None = None,
    ) -> None:
        with self._write_session() as session:
            run = session.get(Run, run_id)
            if run is None:
                raise AppError(404, "run_not_found", f"run {run_id} was not found")
            self._append_step(
                session,
                run_id,
                node=node,
                action=action,
                status=status,
                payload=payload,
                duration_ms=duration_ms,
            )
            session.commit()

    def append_audit(
        self,
        run_id: str,
        *,
        event_type: str,
        actor: str,
        payload_hash: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        with self._write_session() as session:
            audit.append_audit(
                session,
                run_id=run_id,
                event_type=event_type,
                actor=actor,
                payload_hash=payload_hash,
                details=details or {},
            )
            session.commit()

    def get_approval_card(
        self, run_id: str, approval_id: str
    ) -> dict[str, Any] | None:
        with self.session_factory() as session:
            approval = session.get(Approval, approval_id)
            if approval is None or approval.run_id != run_id:
                return None
            run = session.get(Run, run_id)
            return self._approval_card(approval, run)

    def resume_approval_gate_after_decision(
        self,
        *,
        run_id: str,
        approval_id: str,
        decision: str,
        reason: str | None = None,
    ) -> bool:
        """Resume the suspended approval gate after a terminal approval decision.

        Safe no-op for M1 scripted runs, finished graphs, missing checkpoints and
        replays. Never raises into the business approval path.
        """
        try:
            pending = self.runtime.get_pending_interrupt(run_id)
            if pending is None:
                return False
            value = getattr(pending, "value", None)
            if isinstance(value, dict):
                pending_approval = value.get("approval_id")
                if pending_approval is not None and pending_approval != approval_id:
                    return False
            self.runtime.resume_approval_gate(
                run_id,
                {
                    "decision": decision,
                    "approval_id": approval_id,
                    "reason": reason,
                },
            )
            return True
        except Exception:
            return False

    def resume_approval_gate_for_reconfirm(
        self,
        *,
        run_id: str,
        old_approval_id: str,
        new_approval_id: str,
        draft: dict[str, Any],
        approval_card: dict[str, Any],
    ) -> bool:
        try:
            pending = self.runtime.get_pending_interrupt(run_id)
            if pending is None:
                return False
            value = getattr(pending, "value", None)
            if isinstance(value, dict):
                pending_approval = value.get("approval_id")
                if pending_approval is not None and pending_approval != old_approval_id:
                    return False
            self.runtime.resume_approval_gate(
                run_id,
                {
                    "decision": "reconfirm",
                    "approval_id": new_approval_id,
                    "previous_approval_id": old_approval_id,
                    "draft": draft,
                    "approval_card": approval_card,
                },
            )
            return True
        except Exception:
            return False

    def get_existing_draft_approval(self, run_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            run = session.get(Run, run_id)
            if run is None:
                return None
            approval = session.scalars(
                select(Approval)
                .where(Approval.run_id == run_id)
                .order_by(Approval.created_at.desc(), Approval.approval_id.desc())
                .limit(1)
            ).one_or_none()
            result = self._result(run)
            draft = result.get("draft")
            if approval is None:
                return None
            return {
                "draft": draft if isinstance(draft, dict) else None,
                "approval_id": approval.approval_id,
                "approval": self._approval_summary(approval),
                "created": False,
            }

    def persist_draft_and_approval(
        self,
        run_id: str,
        *,
        draft: dict[str, Any],
        shipping: dict[str, Any],
        invoice: dict[str, Any],
        actor: str,
        recommendation: dict[str, Any] | None,
    ) -> dict[str, Any]:
        with self._write_session() as session:
            run = session.execute(
                select(Run).where(Run.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            if run is None:
                raise AppError(404, "run_not_found", f"run {run_id} was not found")
            existing = session.scalars(
                select(Approval)
                .where(Approval.run_id == run_id)
                .order_by(Approval.created_at.desc(), Approval.approval_id.desc())
                .limit(1)
            ).one_or_none()
            result = self._result(run)
            if existing is not None:
                existing_draft = result.get("draft")
                return {
                    "draft": existing_draft if isinstance(existing_draft, dict) else None,
                    "approval_id": existing.approval_id,
                    "approval": self._approval_summary(existing),
                    "created": False,
                }
            draft_summary = self._draft_summary(draft)
            if TaskState(run.task_state) is TaskState.PLANNING:
                self._transition_run(session, run, TaskState.AWAITING_USER_CONFIRMATION)
            elif TaskState(run.task_state) is not TaskState.AWAITING_USER_CONFIRMATION:
                raise AppError(
                    409,
                    "run_state_conflict",
                    f"cannot persist draft from state {run.task_state}",
                    extra={"run_id": run_id, "task_state": run.task_state},
                )
            result["draft"] = draft_summary
            result.setdefault("order", None)
            result.setdefault("policy_citations", [])
            if recommendation is not None:
                result["recommendation"] = recommendation
                result["policy_citations"] = self._recommendation_citations(recommendation)
            self._set_result(run, result)
            approval_id = generate_approval_id()
            payload_hash = str(draft["payload_hash"])
            quote_version = int(draft["quote_version"])
            amount_cents = decimal_to_cents(draft["expected_total"])
            expires_at = int(self.clock()) + self.settings.approval_timeout_seconds
            approval = Approval(
                approval_id=approval_id,
                run_id=run_id,
                action=SUBMIT_ORDER_ACTION,
                payload_hash=payload_hash,
                quote_version=quote_version,
                amount_cents=amount_cents,
                approver_id=None,
                decision="pending",
                jti=None,
                reason=None,
                expires_at=expires_at,
                decided_at=None,
                created_at=now_iso(),
            )
            session.add(approval)
            session.flush()
            self._append_step(
                session,
                run_id,
                node="approval_gate",
                action="request_approval",
                status="pending",
                payload={
                    "approval_id": approval_id,
                    "action": SUBMIT_ORDER_ACTION,
                    "payload_hash": payload_hash,
                    "quote_version": quote_version,
                    "amount": format_cents(amount_cents),
                    "expires_at": expires_at,
                },
            )
            normalized_shipping = {
                "recipient": str(shipping.get("recipient", "")),
                "phone": str(shipping.get("phone", "")),
                "address": str(shipping.get("address", "")),
                "method": str(shipping.get("method") or "standard"),
            }
            normalized_invoice = {
                "type": str(invoice.get("type") or "personal"),
                "title": str(invoice.get("title", "")),
                "tax_id": str(invoice.get("tax_id") or ""),
            }
            redacted_shipping = redact_shipping(normalized_shipping)
            redacted_invoice = redact_invoice(normalized_invoice)
            requester = actor.split(":")[-1]
            recommendation_map = (
                recommendation if isinstance(recommendation, dict) else {}
            )
            source_urls_raw = recommendation_map.get("source_urls")
            source_urls = (
                [str(item) for item in source_urls_raw if isinstance(item, str)]
                if isinstance(source_urls_raw, list)
                else None
            )
            snapshot_versions_raw = recommendation_map.get("snapshot_versions")
            snapshot_versions = (
                snapshot_versions_raw
                if isinstance(snapshot_versions_raw, dict)
                else None
            )
            card = build_approval_card(
                approval_id=approval_id,
                run_id=run_id,
                action=SUBMIT_ORDER_ACTION,
                draft=draft_summary,
                expires_at=expires_at,
                created_at=approval.created_at,
                requested_by=requester,
                product_name=str(recommendation_map.get("name"))
                if recommendation_map.get("name") is not None
                else None,
                shipping_redacted=redacted_shipping,
                invoice_redacted=redacted_invoice,
                source_urls=source_urls,
                observed_at=(
                    str(recommendation_map.get("observed_at"))
                    if recommendation_map.get("observed_at") is not None
                    else None
                ),
                observation_hash=(
                    str(recommendation_map.get("observation_hash"))
                    if recommendation_map.get("observation_hash") is not None
                    else None
                ),
                snapshot_versions=snapshot_versions,
                source_url=(
                    str(recommendation_map.get("source_url"))
                    if recommendation_map.get("source_url") is not None
                    else None
                ),
            )
            approval.card_json = card_json_for(card)
            audit.append_audit(
                session,
                run_id=run_id,
                event_type="draft_created",
                actor=actor,
                payload_hash=payload_hash,
                details={
                    "approval_id": approval_id,
                    "draft_id": draft_summary["draft_id"],
                    "merchant_id": draft_summary["merchant_id"],
                    "sku": draft_summary["sku"],
                    "qty": draft_summary["qty"],
                    "unit_price": draft_summary["unit_price"],
                    "shipping_fee": draft_summary["shipping_fee"],
                    "expected_total": draft_summary["expected_total"],
                    "currency": draft_summary["currency"],
                    "quote_version": quote_version,
                    "payload_hash": payload_hash,
                    "idempotency_key": draft_summary["idempotency_key"],
                    "shipping": redacted_shipping,
                    "invoice": redacted_invoice,
                },
            )
            audit.append_audit(
                session,
                run_id=run_id,
                event_type="approval_requested",
                actor=actor,
                payload_hash=payload_hash,
                details={
                    "approval_id": approval_id,
                    "action": SUBMIT_ORDER_ACTION,
                    "draft_id": draft_summary["draft_id"],
                    "merchant_id": draft_summary["merchant_id"],
                    "sku": draft_summary["sku"],
                    "qty": draft_summary["qty"],
                    "payload_hash": payload_hash,
                    "quote_version": quote_version,
                    "idempotency_key": draft_summary["idempotency_key"],
                    "amount": format_cents(amount_cents),
                    "expires_at": expires_at,
                    "requester": requester,
                },
            )
            session.commit()
            return {
                "draft": draft_summary,
                "approval_id": approval_id,
                "approval": self._approval_summary(approval),
                "approval_card": card,
                "created": True,
            }

    def mark_paused_budget(
        self,
        run_id: str,
        *,
        trigger_node: str,
        reason: str,
        usage: dict[str, Any],
        window_usage: dict[str, Any],
        limits: dict[str, Any],
        resume_count: int,
        recommendation: dict[str, Any] | None,
    ) -> None:
        with self._write_session() as session:
            run = session.execute(
                select(Run).where(Run.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            if run is None:
                raise AppError(404, "run_not_found", f"run {run_id} was not found")
            if TaskState(run.task_state) is TaskState.PAUSED_BUDGET:
                return
            self._transition_run(
                session,
                run,
                TaskState.PAUSED_BUDGET,
                stop_reason="budget_exhausted",
            )
            limits_model = BudgetLimits.model_validate(limits)
            run.budget_json = canonical_json(
                self._budget_metadata(
                    limits_model,
                    usage=usage,
                    window_usage=window_usage,
                    resume_count=resume_count,
                )
            )
            result = self._result(run)
            result["usage"] = usage
            result["window_usage"] = window_usage
            result["budget_limits"] = limits
            result["resume_count"] = resume_count
            result["budget_pause_reason"] = reason
            result.pop("resume_pending", None)
            if recommendation is not None:
                result["recommendation"] = recommendation
                result["policy_citations"] = self._recommendation_citations(recommendation)
            self._set_result(run, result)
            self._append_step(
                session,
                run_id,
                node=trigger_node,
                action="budget_pause",
                status="paused_budget",
                payload={
                    "reason": reason,
                    "trigger_node": trigger_node,
                    "usage": usage,
                    "window_usage": window_usage,
                    "limits": limits,
                    "pause_safe_point": True,
                },
            )
            audit.append_audit(
                session,
                run_id=run_id,
                event_type="run_paused_budget",
                actor="runtime",
                details={
                    "reason": reason,
                    "trigger_node": trigger_node,
                    "usage": audit_usage(usage),
                    "limits": limits,
                    "resume_count": resume_count,
                },
            )
            session.commit()

    def finalize_awaiting_approval(
        self,
        run_id: str,
        *,
        usage: dict[str, Any],
        window_usage: dict[str, Any],
        limits: dict[str, Any],
        resume_count: int,
        recommendation: dict[str, Any],
        draft: dict[str, Any],
        approval_id: str,
        actor: str,
    ) -> None:
        event_payload: dict[str, Any] | None = None
        with self._write_session() as session:
            run = session.execute(
                select(Run).where(Run.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            if run is None:
                raise AppError(404, "run_not_found", f"run {run_id} was not found")
            if (
                run.task_state == TaskState.AWAITING_APPROVAL.value
                and run.stop_reason == "awaiting_approval"
            ):
                return
            if TaskState(run.task_state) is TaskState.AWAITING_USER_CONFIRMATION:
                self._transition_run(
                    session,
                    run,
                    TaskState.AWAITING_APPROVAL,
                    stop_reason="awaiting_approval",
                )
            else:
                raise AppError(
                    409,
                    "run_state_conflict",
                    f"cannot finalize awaiting_approval from state {run.task_state}",
                    extra={"run_id": run_id, "task_state": run.task_state},
                )
            limits_model = BudgetLimits.model_validate(limits)
            run.budget_json = canonical_json(
                self._budget_metadata(
                    limits_model,
                    usage=usage,
                    window_usage=window_usage,
                    resume_count=resume_count,
                )
            )
            result = self._result(run)
            result.update(
                {
                    "draft": draft,
                    "recommendation": recommendation,
                    "usage": usage,
                    "window_usage": window_usage,
                    "budget_limits": limits,
                    "approval_id": approval_id,
                    "resume_count": resume_count,
                    "policy_decision": result.get("policy_decision"),
                    "policy_citations": self._recommendation_citations(recommendation),
                }
            )
            result.pop("error", None)
            result.pop("resume_pending", None)
            self._set_result(run, result)
            self._append_step(
                session,
                run_id,
                node="finish",
                action="finish_run",
                status="ok",
                payload={
                    "approval_id": approval_id,
                    "draft_id": draft.get("draft_id"),
                    "policy_version": self.policy.version,
                    "stop_reason": "awaiting_approval",
                    "usage": usage,
                    "window_usage": window_usage,
                    "resume_count": resume_count,
                },
            )
            approval = session.get(Approval, approval_id)
            awaiting_details: dict[str, Any] = {
                "approval_id": approval_id,
                "draft_id": draft.get("draft_id"),
                "policy_version": self.policy.version,
                "stop_reason": "awaiting_approval",
                "idempotency_key": draft.get("idempotency_key"),
                "quote_version": draft.get("quote_version"),
                "payload_hash": draft.get("payload_hash"),
                "usage": audit_usage(usage),
                "resume_count": resume_count,
            }
            if approval is not None:
                awaiting_details.setdefault("approval_id", approval.approval_id)
                awaiting_details.setdefault("payload_hash", approval.payload_hash)
                awaiting_details.setdefault("quote_version", approval.quote_version)
            audit.append_audit(
                session,
                run_id=run_id,
                event_type="run_awaiting_approval",
                actor=actor,
                payload_hash=draft.get("payload_hash"),
                details=awaiting_details,
            )
            amount = format_cents(approval.amount_cents) if approval is not None else draft.get("expected_total")
            quote_version = approval.quote_version if approval is not None else draft.get("quote_version")
            event_payload = {
                "approval_id": approval_id,
                "action": SUBMIT_ORDER_ACTION,
                "draft_id": draft.get("draft_id"),
                "merchant_id": draft.get("merchant_id"),
                "sku": draft.get("sku"),
                "qty": draft.get("qty"),
                "amount": amount,
                "quote_version": quote_version,
                "payload_hash": draft.get("payload_hash"),
                "stop_reason": "awaiting_approval",
            }
            session.commit()
        if event_payload is not None:
            try:
                emit_event_sync(
                    self.event_sink,
                    make_event("approval.required", run_id=run_id, payload=event_payload),
                )
            except Exception:
                pass

    def finalize_failed(
        self,
        run_id: str,
        *,
        error: dict[str, Any],
        usage: dict[str, Any],
        window_usage: dict[str, Any],
        limits: dict[str, Any],
        resume_count: int,
        recommendation: dict[str, Any] | None,
        draft: dict[str, Any] | None,
        approval_id: str | None,
        actor: str,
    ) -> None:
        error_type = str(error.get("error_type") or "failed")
        safe_error = {
            "error_type": error_type,
            "message": str(error.get("message") or "run failed")[:300],
            "retryable": bool(error.get("retryable", False)),
        }
        if error.get("reasons") is not None:
            safe_error["reasons"] = error.get("reasons")
        if error.get("mismatched_fields") is not None:
            safe_error["mismatched_fields"] = error.get("mismatched_fields")
        event_payload: dict[str, Any] | None = None
        with self._write_session() as session:
            run = session.execute(
                select(Run).where(Run.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            if run is None:
                raise AppError(404, "run_not_found", f"run {run_id} was not found")
            if run.task_state == TaskState.FAILED.value:
                return
            current_state = TaskState(run.task_state)
            if current_state not in {
                TaskState.PLANNING,
                TaskState.AWAITING_USER_CONFIRMATION,
            }:
                raise AppError(
                    409,
                    "run_state_conflict",
                    f"cannot finalize failure from state {run.task_state}",
                    extra={"run_id": run_id, "task_state": run.task_state},
                )
            self._transition_run(
                session,
                run,
                TaskState.FAILED,
                stop_reason=error_type,
            )
            approval = session.scalars(
                select(Approval)
                .where(Approval.run_id == run_id)
                .order_by(Approval.created_at.desc(), Approval.approval_id.desc())
                .limit(1)
            ).one_or_none()
            if approval is not None and approval.decision == "pending":
                approval.decision = "failed"
                approval.reason = error_type
                approval.decided_at = now_iso()
                sync_card_decision(approval)
            limits_model = BudgetLimits.model_validate(limits)
            run.budget_json = canonical_json(
                self._budget_metadata(
                    limits_model,
                    usage=usage,
                    window_usage=window_usage,
                    resume_count=resume_count,
                )
            )
            result = self._result(run)
            result["usage"] = usage
            result["window_usage"] = window_usage
            result["budget_limits"] = limits
            result["resume_count"] = resume_count
            result["error"] = safe_error
            if recommendation is not None:
                result["recommendation"] = recommendation
                result["policy_citations"] = self._recommendation_citations(recommendation)
            if draft is not None:
                result["draft"] = draft
            result.pop("resume_pending", None)
            self._set_result(run, result)
            self._append_step(
                session,
                run_id,
                node="finish",
                action="finish_run",
                status="failed",
                payload={
                    "error_type": error_type,
                    "stop_reason": error_type,
                    "message": safe_error["message"],
                    "reasons": safe_error.get("reasons"),
                    "mismatched_fields": safe_error.get("mismatched_fields"),
                    "usage": usage,
                    "window_usage": window_usage,
                    "resume_count": resume_count,
                },
            )
            failed_details: dict[str, Any] = {
                "error_type": error_type,
                "stage": "runtime",
                "message": safe_error["message"],
                "reasons": safe_error.get("reasons"),
                "mismatched_fields": safe_error.get("mismatched_fields"),
                "approval_id": approval.approval_id if approval is not None else approval_id,
                "draft_id": draft.get("draft_id") if isinstance(draft, dict) else None,
                "idempotency_key": draft.get("idempotency_key")
                if isinstance(draft, dict)
                else None,
                "quote_version": draft.get("quote_version")
                if isinstance(draft, dict)
                else None,
                "payload_hash": draft.get("payload_hash")
                if isinstance(draft, dict)
                else None,
                "usage": audit_usage(usage),
                "resume_count": resume_count,
            }
            if approval is not None:
                failed_details.setdefault("payload_hash", approval.payload_hash)
                failed_details.setdefault("quote_version", approval.quote_version)
                if approval.jti is not None:
                    failed_details.setdefault("jti", approval.jti)
            audit.append_audit(
                session,
                run_id=run_id,
                event_type="run_failed",
                actor=actor,
                payload_hash=draft.get("payload_hash") if isinstance(draft, dict) else None,
                details=failed_details,
            )
            event_payload = {
                "error_type": error_type,
                "stop_reason": error_type,
                "stage": "runtime",
                "usage": audit_usage(usage),
            }
            if safe_error.get("reasons") is not None:
                event_payload["reasons"] = safe_error["reasons"]
            session.commit()
        if event_payload is not None:
            try:
                emit_event_sync(
                    self.event_sink,
                    make_event("run.failed", run_id=run_id, payload=event_payload),
                )
            except Exception:
                pass

    # ---------------------------------------------------------------- API methods
    def _prepare_agent_run(
        self, *, user: DemoUser, payload: AgentRunRequest
    ) -> dict[str, Any]:
        limits = self._effective_limits(payload.budget)
        actor = f"demo:{user.username}"
        run_id = f"run_{uuid4().hex}"
        now = now_iso()
        empty = empty_usage().model_dump()
        budget_json = canonical_json(
            self._budget_metadata(
                limits,
                usage=empty,
                window_usage=empty,
                resume_count=0,
            )
        )
        with self._write_session() as session:
            session.add(
                Run(
                    run_id=run_id,
                    task=payload.task,
                    task_state=TaskState.PLANNING.value,
                    run_status=run_status_for(TaskState.PLANNING).value,
                    stop_reason=None,
                    policy_version=self.policy.version,
                    seed_version="v1",
                    budget_json=budget_json,
                    result_json=canonical_json(
                        {
                            "draft": None,
                            "order": None,
                            "usage": empty,
                            "window_usage": empty,
                        }
                    ),
                    created_at=now,
                    updated_at=now,
                )
            )
            audit.append_audit(
                session,
                run_id=run_id,
                event_type="run_created",
                actor=actor,
                details={
                    "mode": "agent_runtime",
                    "policy_version": self.policy.version,
                    "seed_version": "v1",
                    "requester": user.username,
                    "budget": limits.model_dump(),
                },
            )
            session.commit()
        try:
            emit_event_sync(
                self.event_sink,
                make_event(
                    "run.started",
                    run_id=run_id,
                    payload={
                        "mode": "agent_runtime",
                        "policy_version": self.policy.version,
                        "seed_version": "v1",
                        "requester": user.username,
                        "budget": limits.model_dump(),
                    },
                ),
            )
        except Exception:
            pass
        initial_state: dict[str, Any] = {
            "run_id": run_id,
            "task": payload.task,
            "shipping": payload.shipping.model_dump(),
            "invoice": payload.invoice.model_dump(),
            "actor": actor,
            "policy_version": self.policy.version,
            "seed_version": "v1",
            "budget_limits": limits.model_dump(),
            "usage": empty_usage().model_dump(),
            "window_usage": empty_usage().model_dump(),
            "window_started_at": self.runtime_clock(),
            "status": "running",
            "stop_reason": None,
            "node_history": [],
            "observation": None,
            "proposal": None,
            "policy_decision": None,
            "rejection_feedback": None,
            "recovery_count": 0,
            "last_error": None,
            "recover_target": None,
            "draft": None,
            "approval_id": None,
            "draft_created": False,
            "approval_created": False,
            "verified": False,
            "recommendation": None,
            "approval_card": None,
            "gate_decision": None,
            "gate_reconfirm_count": 0,
            "resume_count": 0,
            "budget_pause_reason": None,
            "paused_at": None,
            "policy_citations": [],
        }
        return {
            "run_id": run_id,
            "actor": actor,
            "initial_state": initial_state,
            "created_at": now,
        }

    def _execute_initial_state(
        self,
        run_id: str,
        actor: str,
        initial_state: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            return dict(self.runtime.invoke_initial(initial_state))
        except Exception as exc:
            self._handle_runtime_exception(run_id, actor, exc)
            try:
                return self.runtime.get_thread_state(run_id) or {}
            except Exception:
                return {}

    def create_agent_run(
        self, *, user: DemoUser, payload: AgentRunRequest
    ) -> dict[str, Any]:
        prepared = self._prepare_agent_run(user=user, payload=payload)
        final_state = self._execute_initial_state(
            prepared["run_id"], prepared["actor"], prepared["initial_state"]
        )
        return self._build_response(prepared["run_id"], final_state)

    def execute_created_run(
        self,
        run_id: str,
        actor: str,
        initial_state: dict[str, Any],
    ) -> None:
        try:
            self._execute_initial_state(run_id, actor, initial_state)
            self._finalize_unfinished_background_run(run_id, actor)
        except Exception as exc:
            self._safe_mark_run_failed(
                run_id,
                actor,
                error_type="background_worker_error",
                message=f"background run failed unexpectedly ({type(exc).__name__})",
            )

    def _run_background_job(
        self,
        run_id: str,
        actor: str,
        initial_state: dict[str, Any],
        runner: Callable[[str, str, dict[str, Any]], Any],
    ) -> None:
        try:
            runner(run_id, actor, initial_state)
        except Exception as exc:
            self._safe_mark_run_failed(
                run_id,
                actor,
                error_type="background_worker_error",
                message=f"background run failed unexpectedly ({type(exc).__name__})",
            )

    def _discard_background_future(self, future: Future[Any]) -> None:
        with self._background_lock:
            self._background_futures.discard(future)

    def start_agent_run_async(
        self,
        *,
        user: DemoUser,
        payload: AgentRunRequest,
        executor: Executor,
    ) -> dict[str, Any]:
        prepared = self._prepare_agent_run(user=user, payload=payload)
        run_id = str(prepared["run_id"])
        actor = str(prepared["actor"])
        initial_state: dict[str, Any] = prepared["initial_state"]
        runner: Callable[[str, str, dict[str, Any]], Any] = (
            self.background_runner or self.execute_created_run
        )

        def _job() -> None:
            self._run_background_job(run_id, actor, initial_state, runner)

        try:
            future = executor.submit(_job)
        except Exception:
            self._safe_mark_run_failed(
                run_id,
                actor,
                error_type="run_dispatch_failed",
                message="background run dispatch failed; the run was marked failed",
            )
            run_summary = self._safe_run_summary(run_id)
            body_extra: dict[str, Any] = (
                {"run": run_summary} if run_summary is not None else {}
            )
            raise AppError(
                503,
                "run_dispatch_failed",
                "async run dispatch failed; the run was marked failed",
                retryable=True,
                suggested_fix="retry creating the run",
                extra={
                    "run_id": run_id,
                    "task_state": TaskState.FAILED.value,
                    "run_status": "failed",
                },
                body_extra=body_extra,
            ) from None
        with self._background_lock:
            self._background_futures.add(future)
        future.add_done_callback(self._discard_background_future)
        return {
            "run_id": run_id,
            "task_state": TaskState.PLANNING.value,
            "run_status": "running",
            "stop_reason": None,
            "events_url": f"/api/runs/{run_id}/events",
            "created_at": prepared["created_at"],
        }

    def _finalize_unfinished_background_run(self, run_id: str, actor: str) -> None:
        try:
            with self.session_factory() as session:
                run = session.get(Run, run_id)
                if run is None:
                    return
                state = run.task_state
        except Exception:
            return
        if state not in {
            TaskState.PLANNING.value,
            TaskState.AWAITING_USER_CONFIRMATION.value,
        }:
            return
        self._safe_mark_run_failed(
            run_id,
            actor,
            error_type="runtime_internal_error",
            message="background run finished without a terminal state",
        )

    def _safe_mark_run_failed(
        self,
        run_id: str,
        actor: str,
        *,
        error_type: str,
        message: str,
    ) -> None:
        safe_message = message[:300]
        try:
            state = self.runtime.get_thread_state(run_id) or {}
        except Exception:
            state = {}
        try:
            usage_raw = state.get("usage")
            usage: dict[str, Any] = usage_raw if isinstance(usage_raw, dict) else {}
            window_raw = state.get("window_usage")
            window_usage: dict[str, Any] = (
                window_raw if isinstance(window_raw, dict) else usage
            )
            limits_raw = state.get("budget_limits")
            limits: dict[str, Any] = (
                limits_raw
                if isinstance(limits_raw, dict)
                else self._effective_limits(None).model_dump()
            )
            recommendation_raw = state.get("recommendation")
            recommendation: dict[str, Any] | None = (
                recommendation_raw if isinstance(recommendation_raw, dict) else None
            )
            draft_raw = state.get("draft")
            draft: dict[str, Any] | None = (
                draft_raw if isinstance(draft_raw, dict) else None
            )
            approval_id_raw = state.get("approval_id")
            approval_id: str | None = (
                approval_id_raw if isinstance(approval_id_raw, str) else None
            )
            self.finalize_failed(
                run_id,
                error={
                    "error_type": error_type,
                    "message": safe_message,
                    "retryable": False,
                },
                usage=usage,
                window_usage=window_usage,
                limits=limits,
                resume_count=int(state.get("resume_count") or 0),
                recommendation=recommendation,
                draft=draft,
                approval_id=approval_id,
                actor=actor,
            )
            return
        except Exception:
            pass
        # Fallback: never leave a background run permanently stuck in planning.
        try:
            with self._write_session() as session:
                run = session.get(Run, run_id)
                if run is None:
                    return
                if run.task_state not in {
                    TaskState.PLANNING.value,
                    TaskState.AWAITING_USER_CONFIRMATION.value,
                }:
                    return
                self._transition_run(
                    session, run, TaskState.FAILED, stop_reason=error_type
                )
                result = self._result(run)
                result["error"] = {
                    "error_type": error_type,
                    "message": safe_message,
                    "retryable": False,
                }
                result.pop("resume_pending", None)
                self._set_result(run, result)
                self._append_step(
                    session,
                    run_id,
                    node="finish",
                    action="finish_run",
                    status="failed",
                    payload={
                        "error_type": error_type,
                        "stop_reason": error_type,
                        "message": safe_message,
                    },
                )
                audit.append_audit(
                    session,
                    run_id=run_id,
                    event_type="run_failed",
                    actor=actor,
                    details={
                        "error_type": error_type,
                        "stage": "background_worker",
                        "message": safe_message,
                    },
                )
                session.commit()
        except Exception:
            pass

    def _safe_run_summary(self, run_id: str) -> dict[str, Any] | None:
        try:
            with self.session_factory() as session:
                run = session.get(Run, run_id)
                return self._run_summary(run) if run is not None else None
        except Exception:
            return None

    def shutdown_background_jobs(self, timeout: float = 2.0) -> None:
        try:
            with self._background_lock:
                futures = list(self._background_futures)
            if futures:
                wait(futures, timeout=timeout)
            with self._background_lock:
                self._background_futures = {
                    future for future in self._background_futures if not future.done()
                }
        except Exception:
            pass

    def _has_resume_side_effects(
        self,
        session: Session,
        run_id: str,
        result: dict[str, Any],
        state: dict[str, Any],
    ) -> bool:
        if result.get("draft"):
            return True
        if state.get("draft_created") is True or state.get("approval_created") is True:
            return True
        if state.get("draft") or state.get("approval_id"):
            return True
        approval_exists = session.scalar(
            select(Approval.approval_id).where(Approval.run_id == run_id).limit(1)
        )
        return approval_exists is not None

    def _clear_resume_pending(self, run_id: str) -> None:
        with self._write_session() as session:
            run = session.execute(
                select(Run).where(Run.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            if run is None:
                return
            result = self._result(run)
            if result.pop("resume_pending", None) is not None:
                self._set_result(run, result)
                session.commit()

    def resume_agent_run(
        self,
        *,
        user: DemoUser,
        run_id: str,
        payload: AgentResumeRequest | None,
    ) -> dict[str, Any]:
        actor = f"demo:{user.username}"
        with self.session_factory() as session:
            run = session.get(Run, run_id)
            if run is None:
                raise AppError(
                    404,
                    "run_not_found",
                    f"run {run_id} was not found",
                    suggested_fix="check run_id",
                )
            summary = self._run_summary(run)
            task_state = run.task_state
            resume_pending = self._result(run).get("resume_pending") is True
        is_paused_resume = task_state == TaskState.PAUSED_BUDGET.value
        is_pending_retry = (
            task_state == TaskState.PLANNING.value and resume_pending
        )
        if not (is_paused_resume or is_pending_retry):
            raise AppError(
                409,
                "run_state_conflict",
                f"run cannot be resumed from state {task_state}; only paused_budget "
                "or crash-pending planning is resumable",
                retryable=False,
                suggested_fix=(
                    "create a new run or resume only a paused_budget or "
                    "resume_pending planning run"
                ),
                extra={
                    "run_id": run_id,
                    "task_state": task_state,
                    "required_state": TaskState.PAUSED_BUDGET.value,
                    "resume_pending": resume_pending,
                },
                body_extra={"run": summary},
            )
        existing_state = self.runtime.get_thread_state(run_id)
        if existing_state is None:
            raise AppError(
                409,
                "checkpoint_not_found",
                "run has no persisted LangGraph checkpoint to resume",
                retryable=False,
                suggested_fix="inspect checkpoint storage or create a new run",
                extra={"run_id": run_id, "task_state": task_state},
            )
        if is_pending_retry:
            with self.session_factory() as session:
                run = session.get(Run, run_id)
                if run is None:
                    raise AppError(404, "run_not_found", f"run {run_id} was not found")
                result_now = self._result(run)
                if self._has_resume_side_effects(
                    session, run_id, result_now, existing_state
                ):
                    raise AppError(
                        409,
                        "run_state_conflict",
                        "pending resume cannot be retried because a draft or approval "
                        "already exists",
                        retryable=False,
                        suggested_fix=(
                            "inspect the existing draft/approval; create a new run if "
                            "another attempt is needed"
                        ),
                        extra={
                            "run_id": run_id,
                            "task_state": run.task_state,
                            "resume_pending": True,
                            "reason": "resume_pending_side_effects",
                        },
                        body_extra={"run": self._run_summary(run)},
                    )
        override = payload.budget if payload is not None else None
        limits = self._effective_limits(override)
        resume_count = int(existing_state.get("resume_count") or 0) + 1
        with self._write_session() as session:
            run = session.execute(
                select(Run).where(Run.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            if run is None:
                raise AppError(404, "run_not_found", f"run {run_id} was not found")
            result = self._result(run)
            if is_paused_resume:
                if run.task_state != TaskState.PAUSED_BUDGET.value:
                    raise AppError(
                        409,
                        "run_state_conflict",
                        f"run cannot be resumed from state {run.task_state}",
                        retryable=False,
                        extra={
                            "run_id": run_id,
                            "task_state": run.task_state,
                            "required_state": TaskState.PAUSED_BUDGET.value,
                        },
                        body_extra={"run": self._run_summary(run)},
                    )
                self._transition_run(
                    session,
                    run,
                    TaskState.PLANNING,
                    clear_stop_reason=True,
                )
                resume_retry = False
                from_state = TaskState.PAUSED_BUDGET.value
            else:
                if (
                    run.task_state != TaskState.PLANNING.value
                    or result.get("resume_pending") is not True
                ):
                    raise AppError(
                        409,
                        "run_state_conflict",
                        f"run cannot retry a pending resume from state {run.task_state}",
                        retryable=False,
                        extra={
                            "run_id": run_id,
                            "task_state": run.task_state,
                            "resume_pending": result.get("resume_pending") is True,
                        },
                        body_extra={"run": self._run_summary(run)},
                    )
                if self._has_resume_side_effects(session, run_id, result, existing_state):
                    raise AppError(
                        409,
                        "run_state_conflict",
                        "pending resume cannot be retried because a draft or approval "
                        "already exists",
                        retryable=False,
                        suggested_fix=(
                            "inspect the existing draft/approval; create a new run if "
                            "another attempt is needed"
                        ),
                        extra={
                            "run_id": run_id,
                            "task_state": run.task_state,
                            "resume_pending": True,
                            "reason": "resume_pending_side_effects",
                        },
                        body_extra={"run": self._run_summary(run)},
                    )
                resume_retry = True
                from_state = TaskState.PLANNING.value
            usage = result.get("usage") or existing_state.get("usage") or {}
            window_usage = empty_usage().model_dump()
            run.budget_json = canonical_json(
                self._budget_metadata(
                    limits,
                    usage=usage,
                    window_usage=window_usage,
                    resume_count=resume_count,
                )
            )
            result["resume_count"] = resume_count
            result["budget_limits"] = limits.model_dump()
            result["resume_pending"] = True
            result.pop("budget_pause_reason", None)
            self._set_result(run, result)
            step_payload: dict[str, Any] = {
                "from_state": from_state,
                "to_state": TaskState.PLANNING.value,
                "new_limits": limits.model_dump(),
                "new_budget_window": True,
                "resume_count": resume_count,
                "reobserve_required": True,
                "resume_retry": resume_retry,
            }
            audit_details: dict[str, Any] = {
                "from_state": from_state,
                "to_state": TaskState.PLANNING.value,
                "new_limits": limits.model_dump(),
                "new_budget_window": True,
                "resume_count": resume_count,
                "usage": audit_usage(usage_from_dict(usage)),
                "resume_retry": resume_retry,
            }
            if resume_retry:
                step_payload["state_transition_skipped"] = True
                step_payload["resume_pending"] = True
                audit_details["state_transition_skipped"] = True
                audit_details["resume_pending"] = True
            self._append_step(
                session,
                run_id,
                node="resume",
                action="resume_run",
                status="ok",
                payload=step_payload,
            )
            audit.append_audit(
                session,
                run_id=run_id,
                event_type="run_resumed",
                actor=actor,
                details=audit_details,
            )
            session.commit()
        final_state: dict[str, Any]
        try:
            final_state = dict(
                self.runtime.invoke_resume(
                    run_id,
                    {
                        "budget_limits": limits.model_dump(),
                        "window_usage": empty_usage().model_dump(),
                    },
                )
            )
        except Exception as exc:
            self._handle_runtime_exception(run_id, actor, exc)
            final_state = self.runtime.get_thread_state(run_id) or {}
        else:
            self._clear_resume_pending(run_id)
        return self._build_response(run_id, final_state)

    def _handle_runtime_exception(self, run_id: str, actor: str, exc: Exception) -> None:
        state = self.runtime.get_thread_state(run_id) or {}
        try:
            with self.session_factory() as session:
                run = session.get(Run, run_id)
                if run is None:
                    return
                current = run.task_state
            if current not in {
                TaskState.PLANNING.value,
                TaskState.AWAITING_USER_CONFIRMATION.value,
            }:
                return
            usage_raw = state.get("usage")
            usage: dict[str, Any] = usage_raw if isinstance(usage_raw, dict) else {}
            window_raw = state.get("window_usage")
            window_usage: dict[str, Any] = (
                window_raw if isinstance(window_raw, dict) else usage
            )
            limits_raw = state.get("budget_limits")
            limits: dict[str, Any] = (
                limits_raw
                if isinstance(limits_raw, dict)
                else self._effective_limits(None).model_dump()
            )
            recommendation_raw = state.get("recommendation")
            recommendation: dict[str, Any] | None = (
                recommendation_raw if isinstance(recommendation_raw, dict) else None
            )
            draft_raw = state.get("draft")
            draft: dict[str, Any] | None = (
                draft_raw if isinstance(draft_raw, dict) else None
            )
            approval_id_raw = state.get("approval_id")
            approval_id: str | None = (
                approval_id_raw if isinstance(approval_id_raw, str) else None
            )
            self.finalize_failed(
                run_id,
                error={
                    "error_type": "runtime_internal_error",
                    "message": f"runtime failed unexpectedly ({type(exc).__name__})",
                    "retryable": False,
                },
                usage=usage,
                window_usage=window_usage,
                limits=limits,
                resume_count=int(state.get("resume_count") or 0),
                recommendation=recommendation,
                draft=draft,
                approval_id=approval_id,
                actor=actor,
            )
        except Exception:
            pass

    def _build_response(self, run_id: str, final_state: dict[str, Any]) -> dict[str, Any]:
        with self.session_factory() as session:
            run = session.get(Run, run_id)
            if run is None:
                raise AppError(404, "run_not_found", f"run {run_id} was not found")
            steps = session.scalars(
                select(Step).where(Step.run_id == run_id).order_by(Step.step_no.asc())
            ).all()
            approval = session.scalars(
                select(Approval)
                .where(Approval.run_id == run_id)
                .order_by(Approval.created_at.desc(), Approval.approval_id.desc())
                .limit(1)
            ).one_or_none()
            result = self._result(run)
            budget = self._budget_json(run)
            recommendation = result.get("recommendation") or final_state.get(
                "recommendation"
            )
            policy_citations: Any = result.get("policy_citations")
            if not isinstance(policy_citations, list):
                if isinstance(recommendation, dict) and isinstance(
                    recommendation.get("policy_citations"), list
                ):
                    policy_citations = recommendation["policy_citations"]
                elif isinstance(final_state.get("policy_citations"), list):
                    policy_citations = final_state["policy_citations"]
                else:
                    policy_citations = []
            if policy_citations and not isinstance(result.get("policy_citations"), list):
                result["policy_citations"] = policy_citations
                self._set_result(run, result)
                session.commit()
            response: dict[str, Any] = {
                "run_id": run_id,
                "task_state": run.task_state,
                "run_status": run.run_status,
                "stop_reason": run.stop_reason,
                "policy_version": run.policy_version,
                "approval_id": approval.approval_id if approval is not None else None,
                "approval_card": self._approval_card(approval, run)
                if approval is not None
                else None,
                "recommendation": recommendation,
                "draft": result.get("draft") or final_state.get("draft"),
                "usage": result.get("usage") or final_state.get("usage") or {},
                "window_usage": result.get("window_usage")
                or final_state.get("window_usage")
                or {},
                "budget": budget,
                "steps": [self._step_dict(step) for step in steps],
                "error": result.get("error"),
                "policy_decision": result.get("policy_decision")
                or final_state.get("policy_decision"),
                "resume_count": result.get("resume_count", final_state.get("resume_count", 0)),
                "policy_citations": policy_citations,
            }
            if run.task_state == TaskState.PAUSED_BUDGET.value:
                response["budget_pause_reason"] = result.get("budget_pause_reason")
            return response
