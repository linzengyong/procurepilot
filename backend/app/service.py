from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.agent.approval import (
    SUBMIT_ORDER_ACTION,
    build_approval_claims,
    generate_approval_id,
    generate_jti,
    sign_approval_token,
)
from backend.agent.canonical import (
    canonical_json,
    decimal_to_cents,
    format_cents,
    format_money,
    now_iso,
)
from backend.agent.redaction import redact_invoice, redact_shipping
from backend.agent.scripted import ScriptedProcurementAgent, SubmitFailureAction
from backend.agent.state_machine import TaskState, run_status_for, validate_transition
from backend.app import audit
from backend.app.config import Settings
from backend.app.db import write_guard
from backend.app.demo_auth import DemoUser
from backend.app.errors import AppError
from backend.app.fixture_client import (
    FixtureErrorResponse,
    FixtureGateway,
    FixtureUnavailableError,
)
from backend.app.models import Approval, AuditEvent, Run, Step
from backend.app.redis_client import RateLimiter
from backend.app.schemas import CreateRunRequest

_SAFE_FIXTURE_EXTRA_KEYS = (
    "current_quote_version",
    "current_expected_total",
    "requested_expected_total",
    "existing_order_id",
    "max_quantity",
    "requested_quantity",
    "available_stock",
)


def _safe_fixture_extra(extra: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key in _SAFE_FIXTURE_EXTRA_KEYS:
        if key in extra:
            value = extra[key]
            if value is None or isinstance(value, (str, int, float, bool)):
                result[key] = value
    return result


class ProcurementService:
    """Orchestrates the M1b1 scripted procurement slice over MySQL + fixture."""

    def __init__(
        self,
        *,
        settings: Settings,
        engine: Engine,
        session_factory: sessionmaker[Session],
        fixture_client: FixtureGateway,
        rate_limiter: RateLimiter,
        clock: Callable[[], float] | None = None,
        agent: ScriptedProcurementAgent | None = None,
    ) -> None:
        self.settings = settings
        self.engine = engine
        self.session_factory = session_factory
        self.fixture_client = fixture_client
        self.rate_limiter = rate_limiter
        self.clock = clock or time.time
        self.agent = agent or ScriptedProcurementAgent()

    @contextmanager
    def _write_session(self) -> Iterator[Session]:
        with write_guard(self.engine), self.session_factory() as session:
            yield session

    # ------------------------------------------------------------------ helpers
    def _transition_run(
        self,
        session: Session,
        run: Run,
        to_state: TaskState,
        *,
        approval_granted: bool = False,
        external_confirmed: bool = False,
        quote_revalidation_failed: bool = False,
        stop_reason: str | None = None,
        clear_stop_reason: bool = False,
    ) -> None:
        current = TaskState(run.task_state)
        validate_transition(
            current,
            to_state,
            approval_granted=approval_granted,
            external_confirmed=external_confirmed,
            quote_revalidation_failed=quote_revalidation_failed,
        )
        run.task_state = to_state.value
        run.run_status = run_status_for(to_state).value
        if clear_stop_reason:
            run.stop_reason = None
        elif stop_reason is not None:
            run.stop_reason = stop_reason
        run.updated_at = now_iso()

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

    def _draft_summary(self, draft: dict[str, Any]) -> dict[str, Any]:
        summary: dict[str, Any] = {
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
        return summary

    def _order_summary(self, order: dict[str, Any]) -> dict[str, Any]:
        return {
            "order_id": str(order["order_id"]),
            "merchant_id": str(order["merchant_id"]),
            "sku": str(order["sku"]),
            "qty": int(order["qty"]),
            "status": str(order["status"]),
            "quote_version": int(order["quote_version"]),
            "unit_price": format_money(order["unit_price"]),
            "expected_total": format_money(order["expected_total"]),
            "currency": str(order.get("currency") or "CNY"),
            "payload_hash": str(order["payload_hash"]),
            "idempotency_key": str(order["idempotency_key"]),
            "draft_id": str(order["draft_id"]),
            "created_at": order.get("created_at"),
            "replayed": bool(order.get("replayed", False)),
            "duplicate_submit_simulated": bool(order.get("duplicate_submit_simulated", False)),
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
            "expires_at": approval.expires_at,
            "decided_at": approval.decided_at,
            "created_at": approval.created_at,
        }

    def _run_summary(self, run: Run) -> dict[str, Any]:
        result = self._result(run)
        try:
            budget = json.loads(run.budget_json) if run.budget_json else {}
        except json.JSONDecodeError:
            budget = {}
        return {
            "run_id": run.run_id,
            "task": run.task,
            "task_state": run.task_state,
            "run_status": run.run_status,
            "stop_reason": run.stop_reason,
            "policy_version": run.policy_version,
            "seed_version": run.seed_version,
            "budget": budget,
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

    def _approve_payload(
        self,
        approval: Approval,
        run: Run,
        *,
        replayed: bool,
    ) -> dict[str, Any]:
        result = self._result(run)
        return {
            "run_id": run.run_id,
            "task_state": run.task_state,
            "run_status": run.run_status,
            "stop_reason": run.stop_reason,
            "approval_id": approval.approval_id,
            "approval_decision": approval.decision,
            "approver_id": approval.approver_id,
            "order": result.get("order"),
            "replayed": replayed,
        }

    def _reject_payload(
        self,
        approval: Approval,
        run: Run,
        *,
        replayed: bool,
    ) -> dict[str, Any]:
        return {
            "run_id": run.run_id,
            "task_state": run.task_state,
            "run_status": run.run_status,
            "stop_reason": run.stop_reason,
            "approval_id": approval.approval_id,
            "approval_decision": approval.decision,
            "approver_id": approval.approver_id,
            "reason": approval.reason,
            "replayed": replayed,
        }

    def _fail_run(
        self,
        *,
        run_id: str,
        actor: str,
        error_type: str,
        stage: str,
        step_node: str,
        step_action: str,
        step_status: str,
        details: dict[str, Any],
        step_payload: dict[str, Any] | None = None,
        payload_hash: str | None = None,
        duration_ms: int | None = None,
    ) -> dict[str, Any]:
        with self._write_session() as session:
            run = session.get(Run, run_id)
            if run is None:
                raise AppError(404, "run_not_found", f"run {run_id} was not found")
            self._transition_run(session, run, TaskState.FAILED, stop_reason=error_type)
            self._append_step(
                session,
                run_id,
                node=step_node,
                action=step_action,
                status=step_status,
                payload=step_payload or {"error_type": error_type, "stage": stage},
                duration_ms=duration_ms,
            )
            audit.append_audit(
                session,
                run_id=run_id,
                event_type="run_failed",
                actor=actor,
                payload_hash=payload_hash,
                details=details,
            )
            session.commit()
            return self._run_summary(run)

    def _mark_approval_failed(
        self, session: Session, approval: Approval, reason: str
    ) -> None:
        # Preserve jti/approver_id/decided_at; only flip an approved execution to failed.
        if approval.decision == "approved":
            approval.decision = "failed"
            approval.reason = reason

    def _approval_failed_error(
        self,
        approval: Approval,
        run: Run,
        *,
        status_code: int = 409,
        message: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> AppError:
        error_extra: dict[str, Any] = {
            "approval_id": approval.approval_id,
            "decision": "failed",
            "approval_decision": "failed",
            "reason": approval.reason,
            "run_id": run.run_id,
            "task_state": run.task_state,
            "run_status": run.run_status,
        }
        if approval.reason:
            error_extra["approval_failure_reason"] = approval.reason
        if extra:
            error_extra.update(extra)
        return AppError(
            status_code,
            "approval_failed",
            message or "approval execution failed; create a new run to obtain a fresh approval",
            retryable=False,
            suggested_fix="inspect run/audit and create a new run for another attempt",
            extra=error_extra,
            body_extra={"run": self._run_summary(run)},
        )

    def _current_approve_payload(
        self, *, run_id: str, approval_id: str, replayed: bool
    ) -> dict[str, Any]:
        with self.session_factory() as session:
            run = session.get(Run, run_id)
            approval = session.get(Approval, approval_id)
            if run is None or approval is None:
                raise AppError(500, "approval_state_corrupt", "run/approval missing")
            return self._approve_payload(approval, run, replayed=replayed)

    def _fail_execution_run(
        self,
        *,
        run_id: str,
        approval_id: str,
        actor: str,
        error_type: str,
        stage: str,
        step_node: str,
        step_action: str,
        step_status: str,
        details: dict[str, Any],
        step_payload: dict[str, Any] | None = None,
        payload_hash: str | None = None,
        duration_ms: int | None = None,
        approval_reason: str | None = None,
    ) -> tuple[bool, dict[str, Any]]:
        """Fail execution and mark approval failed; returns (already_succeeded, run_summary)."""
        with self._write_session() as session:
            run = session.execute(
                select(Run).where(Run.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            approval = session.execute(
                select(Approval).where(Approval.approval_id == approval_id).with_for_update()
            ).scalar_one_or_none()
            if run is None or approval is None:
                raise AppError(500, "approval_state_corrupt", "run/approval missing")
            if run.task_state in {
                TaskState.AWAITING_PAYMENT.value,
                TaskState.COMPLETED.value,
            }:
                return True, self._run_summary(run)
            reason = approval_reason or error_type
            if run.task_state == TaskState.FAILED.value:
                self._mark_approval_failed(session, approval, reason)
                session.commit()
                return False, self._run_summary(run)
            if run.task_state == TaskState.UNKNOWN.value:
                self._transition_run(
                    session, run, TaskState.RECONCILING, stop_reason="reconciling"
                )
            if TaskState(run.task_state) not in {
                TaskState.EXECUTING,
                TaskState.RECONCILING,
                TaskState.AWAITING_USER_CONFIRMATION,
            }:
                raise AppError(
                    409,
                    "run_state_conflict",
                    f"cannot fail run from state {run.task_state}",
                    extra={
                        "run_id": run_id,
                        "task_state": run.task_state,
                        "approval_id": approval_id,
                    },
                    body_extra={"run": self._run_summary(run)},
                )
            self._transition_run(session, run, TaskState.FAILED, stop_reason=error_type)
            self._mark_approval_failed(session, approval, reason)
            self._append_step(
                session,
                run_id,
                node=step_node,
                action=step_action,
                status=step_status,
                payload=step_payload or {"error_type": error_type, "stage": stage},
                duration_ms=duration_ms,
            )
            audit.append_audit(
                session,
                run_id=run_id,
                event_type="run_failed",
                actor=actor,
                payload_hash=payload_hash or approval.payload_hash,
                details=details,
            )
            session.commit()
            return False, self._run_summary(run)

    def _finalize_awaiting_payment(
        self,
        *,
        run_id: str,
        approval_id: str,
        order_summary: dict[str, Any],
        event_type: str,
        step_node: str,
        step_action: str,
        step_payload: dict[str, Any],
        audit_details: dict[str, Any],
        actor: str = "tool_gateway",
        duration_ms: int | None = None,
        replayed: bool = False,
        reconciled_from: str | None = None,
    ) -> dict[str, Any]:
        """Idempotently move executing/unknown/reconciling to awaiting_payment."""
        with self._write_session() as session:
            run = session.execute(
                select(Run).where(Run.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            approval = session.execute(
                select(Approval).where(Approval.approval_id == approval_id).with_for_update()
            ).scalar_one_or_none()
            if run is None or approval is None:
                raise AppError(500, "approval_state_corrupt", "run/approval missing")
            result = self._result(run)
            if run.task_state in {
                TaskState.AWAITING_PAYMENT.value,
                TaskState.COMPLETED.value,
            }:
                if result.get("order") is None:
                    result["order"] = order_summary
                    self._set_result(run, result)
                    session.commit()
                return self._approve_payload(approval, run, replayed=True)
            original_state = TaskState(run.task_state)
            if original_state is TaskState.UNKNOWN:
                self._transition_run(
                    session, run, TaskState.RECONCILING, stop_reason="reconciling"
                )
                start_payload: dict[str, Any] = {
                    "from_state": TaskState.UNKNOWN.value,
                    "to_state": TaskState.RECONCILING.value,
                    "read_only": True,
                }
                idempotency_key = audit_details.get("idempotency_key")
                if idempotency_key is not None:
                    start_payload["idempotency_key"] = idempotency_key
                self._append_step(
                    session,
                    run_id,
                    node="scripted_agent",
                    action="start_reconcile",
                    status="ok",
                    payload=start_payload,
                )
                original_state = TaskState.RECONCILING
            if original_state not in {TaskState.EXECUTING, TaskState.RECONCILING}:
                raise AppError(
                    409,
                    "run_state_conflict",
                    f"cannot move run from {original_state.value} to awaiting_payment",
                    extra={
                        "run_id": run_id,
                        "task_state": original_state.value,
                        "approval_id": approval_id,
                    },
                    body_extra={"run": self._run_summary(run)},
                )
            self._transition_run(
                session, run, TaskState.AWAITING_PAYMENT, stop_reason="awaiting_payment"
            )
            result["order"] = order_summary
            self._set_result(run, result)
            self._append_step(
                session,
                run_id,
                node=step_node,
                action=step_action,
                status="ok",
                payload=step_payload,
                duration_ms=duration_ms,
            )
            final_details = dict(audit_details)
            if event_type == "order_reconciled" and "reconciled_from" not in final_details:
                final_details["reconciled_from"] = reconciled_from or original_state.value
            audit.append_audit(
                session,
                run_id=run_id,
                event_type=event_type,
                actor=actor,
                payload_hash=approval.payload_hash,
                details=final_details,
            )
            session.commit()
            return self._approve_payload(approval, run, replayed=replayed)

    def _record_reconcile_failure_and_raise(
        self,
        *,
        run_id: str,
        approval_id: str,
        idempotency_key: str,
        error_type: str,
        fixture_error_type: str | None,
        status_code: int | None,
        timeout: bool,
    ) -> dict[str, Any]:
        with self._write_session() as session:
            run = session.execute(
                select(Run).where(Run.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            approval = session.execute(
                select(Approval).where(Approval.approval_id == approval_id).with_for_update()
            ).scalar_one_or_none()
            if run is None or approval is None:
                raise AppError(500, "approval_state_corrupt", "run/approval missing")
            if run.task_state in {
                TaskState.AWAITING_PAYMENT.value,
                TaskState.COMPLETED.value,
            }:
                return self._approve_payload(approval, run, replayed=True)
            if run.task_state == TaskState.RECONCILING.value:
                run.stop_reason = "fixture_unavailable"
                run.updated_at = now_iso()
            step_payload: dict[str, Any] = {
                "idempotency_key": idempotency_key,
                "error_type": "fixture_unavailable",
                "read_only": True,
            }
            detail: dict[str, Any] = {
                "approval_id": approval_id,
                "jti": approval.jti,
                "idempotency_key": idempotency_key,
                "error_type": "fixture_unavailable",
                "timeout": timeout,
            }
            if fixture_error_type:
                step_payload["fixture_error_type"] = fixture_error_type
                detail["fixture_error_type"] = fixture_error_type
            if status_code is not None:
                step_payload["status_code"] = status_code
                detail["status_code"] = status_code
            self._append_step(
                session,
                run_id,
                node="tool_gateway",
                action="reconcile_order",
                status="error",
                payload=step_payload,
            )
            audit.append_audit(
                session,
                run_id=run_id,
                event_type="reconcile_failed",
                actor="tool_gateway",
                payload_hash=approval.payload_hash,
                details=detail,
            )
            session.commit()
            run_summary = self._run_summary(run)
            task_state = run.task_state
            run_status = run.run_status
            approval_decision = approval.decision
        extra: dict[str, Any] = {
            "run_id": run_id,
            "task_state": task_state,
            "run_status": run_status,
            "approval_id": approval_id,
            "approval_decision": approval_decision,
            "idempotency_key": idempotency_key,
        }
        if fixture_error_type:
            extra["fixture_error_type"] = fixture_error_type
        raise AppError(
            503,
            "fixture_unavailable",
            "reconciliation could not complete because fixture is unavailable; "
            "run state is unchanged and was not resubmitted",
            retryable=True,
            suggested_fix=(
                "retry approve to perform read-only reconciliation using the same "
                "idempotency_key; never submit a new order directly"
            ),
            extra=extra,
            body_extra={"run": run_summary},
        )

    # ------------------------------------------------------------- rate limiting
    def enforce_rate_limit(self, scope: str, identity: str, limit: int) -> None:
        result = self.rate_limiter.hit(scope, identity, limit=limit)
        if not result.allowed:
            raise AppError(
                429,
                "rate_limited",
                "too many requests; slow down",
                retryable=True,
                suggested_fix="retry after the rate-limit window",
                extra={
                    "scope": scope,
                    "limit": result.limit,
                    "remaining": result.remaining,
                    "retry_after_seconds": result.retry_after_seconds,
                },
            )

    # ---------------------------------------------------------------- create run
    def create_run(self, *, user: DemoUser, payload: CreateRunRequest) -> dict[str, Any]:
        actor = f"demo:{user.username}"
        started = time.monotonic()
        now = now_iso()
        run_id = f"run_{uuid4().hex}"
        budget = {
            "max_steps": self.settings.max_steps,
            "max_tokens_per_run": self.settings.max_tokens_per_run,
            "max_seconds_per_run": self.settings.max_seconds_per_run,
        }
        plan = self.agent.plan_draft(
            merchant_id=payload.merchant_id,
            sku=payload.sku,
            qty=payload.qty,
            shipping=payload.shipping.model_dump(),
            invoice=payload.invoice.model_dump(),
        )
        with self._write_session() as session:
            new_run = Run(
                run_id=run_id,
                task=payload.task,
                task_state=TaskState.PLANNING.value,
                run_status=run_status_for(TaskState.PLANNING).value,
                stop_reason=None,
                policy_version="v1",
                seed_version="v1",
                budget_json=canonical_json(budget),
                result_json=canonical_json({"draft": None, "order": None}),
                created_at=now,
                updated_at=now,
            )
            session.add(new_run)
            audit.append_audit(
                session,
                run_id=run_id,
                event_type="run_created",
                actor=actor,
                details={
                    "merchant_id": payload.merchant_id,
                    "sku": payload.sku,
                    "qty": payload.qty,
                    "requester": user.username,
                    "budget": budget,
                },
            )
            self._append_step(
                session,
                run_id,
                node="scripted_agent",
                action="plan_draft",
                status="ok",
                payload={
                    "merchant_id": payload.merchant_id,
                    "sku": payload.sku,
                    "qty": payload.qty,
                },
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            session.commit()

        draft_started = time.monotonic()
        try:
            draft = self.fixture_client.create_draft(plan)
        except FixtureErrorResponse as exc:
            safe_extra = _safe_fixture_extra(exc.extra)
            run_summary = self._fail_run(
                run_id=run_id,
                actor=actor,
                error_type=exc.error_type,
                stage="create_draft",
                step_node="tool_gateway",
                step_action="create_draft",
                step_status="error",
                details={
                    "stage": "create_draft",
                    "error_type": exc.error_type,
                    "status_code": exc.status_code,
                    "merchant_id": payload.merchant_id,
                    "sku": payload.sku,
                    **safe_extra,
                },
                step_payload={
                    "error_type": exc.error_type,
                    "status_code": exc.status_code,
                    "merchant_id": payload.merchant_id,
                    "sku": payload.sku,
                },
                duration_ms=int((time.monotonic() - draft_started) * 1000),
            )
            status_code = exc.status_code if 400 <= exc.status_code < 500 else 502
            raise AppError(
                status_code,
                exc.error_type,
                exc.message,
                retryable=exc.retryable,
                suggested_fix=exc.suggested_fix,
                extra={
                    **safe_extra,
                    "run_id": run_id,
                    "task_state": "failed",
                    "run_status": "failed",
                },
                body_extra={"run": run_summary},
            ) from exc
        except FixtureUnavailableError as exc:
            run_summary = self._fail_run(
                run_id=run_id,
                actor=actor,
                error_type="fixture_unavailable",
                stage="create_draft",
                step_node="tool_gateway",
                step_action="create_draft",
                step_status="error",
                details={
                    "stage": "create_draft",
                    "error_type": "fixture_unavailable",
                    "timeout": exc.timeout,
                },
                duration_ms=int((time.monotonic() - draft_started) * 1000),
            )
            raise AppError(
                503,
                "fixture_unavailable",
                "fixture service is unavailable while creating draft",
                retryable=True,
                suggested_fix="check fixture service health and create a new run later",
                extra={
                    "run_id": run_id,
                    "task_state": "failed",
                    "run_status": "failed",
                },
                body_extra={"run": run_summary},
            ) from exc

        draft_summary = self._draft_summary(draft)
        approval_id = generate_approval_id()
        payload_hash = str(draft["payload_hash"])
        quote_version = int(draft["quote_version"])
        amount_cents = decimal_to_cents(draft["expected_total"])
        expires_at = int(self.clock()) + self.settings.approval_timeout_seconds
        draft_ms = int((time.monotonic() - draft_started) * 1000)
        with self._write_session() as session:
            run = session.get(Run, run_id)
            if run is None:
                raise AppError(404, "run_not_found", f"run {run_id} was not found")
            self._transition_run(session, run, TaskState.AWAITING_USER_CONFIRMATION)
            self._transition_run(
                session,
                run,
                TaskState.AWAITING_APPROVAL,
                stop_reason="awaiting_approval",
            )
            self._set_result(run, {"draft": draft_summary, "order": None})
            self._append_step(
                session,
                run_id,
                node="tool_gateway",
                action="create_draft",
                status="ok",
                payload={
                    "draft_id": draft_summary["draft_id"],
                    "merchant_id": draft_summary["merchant_id"],
                    "sku": draft_summary["sku"],
                    "qty": draft_summary["qty"],
                    "unit_price": draft_summary["unit_price"],
                    "shipping_fee": draft_summary["shipping_fee"],
                    "expected_total": draft_summary["expected_total"],
                    "quote_version": quote_version,
                    "payload_hash": payload_hash,
                    "idempotency_key": draft_summary["idempotency_key"],
                },
                duration_ms=draft_ms,
            )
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
            audit.append_audit(
                session,
                run_id=run_id,
                event_type="draft_created",
                actor=actor,
                payload_hash=payload_hash,
                details={
                    "draft_id": draft_summary["draft_id"],
                    "merchant_id": draft_summary["merchant_id"],
                    "sku": draft_summary["sku"],
                    "qty": draft_summary["qty"],
                    "unit_price": draft_summary["unit_price"],
                    "shipping_fee": draft_summary["shipping_fee"],
                    "expected_total": draft_summary["expected_total"],
                    "currency": draft_summary["currency"],
                    "quote_version": quote_version,
                    "idempotency_key": draft_summary["idempotency_key"],
                    "shipping": redact_shipping(plan["shipping"]),
                    "invoice": redact_invoice(plan["invoice"]),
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
                    "payload_hash": payload_hash,
                    "quote_version": quote_version,
                    "amount": format_cents(amount_cents),
                    "expires_at": expires_at,
                    "requester": user.username,
                },
            )
            session.commit()
            return {
                "run_id": run_id,
                "task_state": run.task_state,
                "run_status": run.run_status,
                "stop_reason": run.stop_reason,
                "approval_id": approval_id,
                "draft": draft_summary,
                "approval": self._approval_summary(approval),
                "created_at": run.created_at,
                "updated_at": run.updated_at,
            }

    # -------------------------------------------------------------------- approve
    def approve(self, *, user: DemoUser, approval_id: str) -> dict[str, Any]:
        actor = f"demo:{user.username}"
        now = float(self.clock())
        recovery: dict[str, Any] | None = None
        submit_params: dict[str, Any] | None = None
        with self._write_session() as session:
            approval = session.execute(
                select(Approval).where(Approval.approval_id == approval_id).with_for_update()
            ).scalar_one_or_none()
            if approval is None:
                raise AppError(
                    404,
                    "approval_not_found",
                    f"approval {approval_id} was not found",
                    suggested_fix="check approval_id",
                )
            run = session.execute(
                select(Run).where(Run.run_id == approval.run_id).with_for_update()
            ).scalar_one_or_none()
            if run is None:
                raise AppError(404, "run_not_found", f"run {approval.run_id} was not found")
            if approval.decision == "failed":
                raise self._approval_failed_error(approval, run)
            if approval.decision == "rejected":
                run_summary = self._run_summary(run)
                raise AppError(
                    409,
                    "approval_already_decided",
                    "approval was already rejected",
                    suggested_fix="create a new run for another attempt",
                    extra={
                        "approval_id": approval_id,
                        "decision": approval.decision,
                        "run_id": run.run_id,
                        "task_state": run.task_state,
                        "run_status": run.run_status,
                    },
                    body_extra={"run": run_summary},
                )
            if approval.decision == "stale":
                run_summary = self._run_summary(run)
                raise AppError(
                    409,
                    "approval_stale",
                    "approval is stale because the quote changed; obtain a new approval",
                    retryable=False,
                    suggested_fix="re-confirm the quote and create a new approval",
                    extra={
                        "approval_id": approval_id,
                        "decision": approval.decision,
                        "run_id": run.run_id,
                        "task_state": run.task_state,
                        "run_status": run.run_status,
                    },
                    body_extra={"run": run_summary},
                )
            if approval.decision == "approved":
                if run.task_state in {
                    TaskState.AWAITING_PAYMENT.value,
                    TaskState.COMPLETED.value,
                }:
                    return self._approve_payload(approval, run, replayed=True)
                if run.task_state in {
                    TaskState.EXECUTING.value,
                    TaskState.UNKNOWN.value,
                    TaskState.RECONCILING.value,
                }:
                    result = self._result(run)
                    draft = result.get("draft")
                    if (
                        not isinstance(draft, dict)
                        or not draft.get("draft_id")
                        or not draft.get("idempotency_key")
                    ):
                        raise AppError(
                            500,
                            "approval_state_corrupt",
                            "run has no draft snapshot for approval recovery",
                            suggested_fix="inspect backend database state",
                        )
                    recovery = {
                        "run_id": run.run_id,
                        "approval_id": approval_id,
                        "draft_id": str(draft["draft_id"]),
                        "idempotency_key": str(draft["idempotency_key"]),
                        "merchant_id": str(draft.get("merchant_id") or ""),
                        "jti": approval.jti,
                        "approver_id": approval.approver_id,
                        "action": approval.action,
                        "payload_hash": approval.payload_hash,
                        "quote_version": int(approval.quote_version),
                        "amount_cents": int(approval.amount_cents),
                        "expires_at": int(approval.expires_at),
                        "initial_state": TaskState(run.task_state),
                    }
                elif run.task_state == TaskState.FAILED.value:
                    self._mark_approval_failed(
                        session, approval, approval.reason or "run_failed"
                    )
                    session.commit()
                    raise self._approval_failed_error(approval, run)
                else:
                    run_summary = self._run_summary(run)
                    raise AppError(
                        409,
                        "approval_state_inconsistent",
                        f"approval is approved but run is in state {run.task_state}",
                        extra={
                            "approval_id": approval_id,
                            "decision": "approved",
                            "run_id": run.run_id,
                            "task_state": run.task_state,
                            "run_status": run.run_status,
                        },
                        body_extra={"run": run_summary},
                    )
            elif approval.decision == "pending":
                submit_params = self._approve_pending_locked(
                    session,
                    approval=approval,
                    run=run,
                    approval_id=approval_id,
                    actor=actor,
                    user=user,
                    now=now,
                )
            else:
                raise AppError(
                    409,
                    "approval_already_decided",
                    f"approval has unexpected decision: {approval.decision}",
                )
        if recovery is not None:
            return self._recover_approved_approval(**recovery)
        if submit_params is not None:
            return self._submit_and_verify(**submit_params)
        raise AppError(500, "approval_state_corrupt", "approval did not produce an action")

    def _approve_pending_locked(
        self,
        session: Session,
        *,
        approval: Approval,
        run: Run,
        approval_id: str,
        actor: str,
        user: DemoUser,
        now: float,
    ) -> dict[str, Any]:
        if now >= float(approval.expires_at):
            approval.decision = "rejected"
            approval.reason = "approval_expired"
            approval.approver_id = user.username
            approval.decided_at = now_iso()
            self._transition_run(session, run, TaskState.REJECTED, stop_reason="approval_expired")
            self._append_step(
                session,
                run.run_id,
                node="approval_gate",
                action="approve",
                status="expired",
                payload={
                    "approval_id": approval_id,
                    "expires_at": approval.expires_at,
                },
            )
            audit.append_audit(
                session,
                run_id=run.run_id,
                event_type="approval_rejected",
                actor=actor,
                payload_hash=approval.payload_hash,
                details={
                    "approval_id": approval_id,
                    "action": approval.action,
                    "approver_id": user.username,
                    "decision": "rejected",
                    "reason": "approval_expired",
                    "expires_at": approval.expires_at,
                },
            )
            session.commit()
            run_summary = self._run_summary(run)
            raise AppError(
                409,
                "approval_expired",
                "approval window has expired; approval is rejected by default",
                retryable=False,
                suggested_fix="create a new run to obtain a fresh approval",
                extra={
                    "approval_id": approval_id,
                    "expires_at": approval.expires_at,
                    "run_id": run.run_id,
                    "task_state": run.task_state,
                    "run_status": run.run_status,
                    "approval_decision": "rejected",
                },
                body_extra={"run": run_summary},
            )
        result = self._result(run)
        draft = result.get("draft")
        if (
            not isinstance(draft, dict)
            or not draft.get("draft_id")
            or not draft.get("idempotency_key")
        ):
            raise AppError(
                500,
                "approval_state_corrupt",
                "run has no draft snapshot for approval",
                suggested_fix="inspect backend database state",
            )
        jti = generate_jti()
        expiry = int(approval.expires_at)
        claims = build_approval_claims(
            jti=jti,
            run_id=run.run_id,
            action=approval.action,
            payload_hash=approval.payload_hash,
            quote_version=approval.quote_version,
            amount=format_cents(approval.amount_cents),
            approver_id=user.username,
            exp=expiry,
        )
        token = sign_approval_token(claims, self.settings.approval_signing_secret)
        approval.decision = "approved"
        approval.approver_id = user.username
        approval.jti = jti
        approval.decided_at = now_iso()
        approval.reason = None
        self._transition_run(
            session,
            run,
            TaskState.EXECUTING,
            approval_granted=True,
            clear_stop_reason=True,
        )
        self._append_step(
            session,
            run.run_id,
            node="approval_gate",
            action="approve",
            status="ok",
            payload={
                "approval_id": approval_id,
                "jti": jti,
                "action": approval.action,
                "approver_id": user.username,
                "payload_hash": approval.payload_hash,
                "quote_version": approval.quote_version,
                "amount": format_cents(approval.amount_cents),
                "expires_at": expiry,
            },
        )
        audit.append_audit(
            session,
            run_id=run.run_id,
            event_type="approval_approved",
            actor=actor,
            payload_hash=approval.payload_hash,
            details={
                "approval_id": approval_id,
                "jti": jti,
                "action": approval.action,
                "payload_hash": approval.payload_hash,
                "quote_version": approval.quote_version,
                "amount": format_cents(approval.amount_cents),
                "approver_id": user.username,
                "expires_at": expiry,
            },
        )
        session.commit()
        return {
            "run_id": run.run_id,
            "approval_id": approval_id,
            "draft_id": str(draft["draft_id"]),
            "idempotency_key": str(draft["idempotency_key"]),
            "merchant_id": str(draft.get("merchant_id") or ""),
            "quote_version": int(approval.quote_version),
            "expected_total": format_cents(approval.amount_cents),
            "token": token,
        }

    def _recover_approved_approval(
        self,
        *,
        run_id: str,
        approval_id: str,
        draft_id: str,
        idempotency_key: str,
        merchant_id: str,
        jti: str | None,
        approver_id: str | None,
        action: str,
        payload_hash: str,
        quote_version: int,
        amount_cents: int,
        expires_at: int,
        initial_state: TaskState,
    ) -> dict[str, Any]:
        """Safe replay for an approved approval whose execution outcome is unresolved."""
        now = float(self.clock())
        try:
            order = self.fixture_client.get_order_by_idempotency_key(
                idempotency_key, merchant_id or None
            )
        except FixtureErrorResponse as exc:
            if exc.status_code == 404 or exc.error_type == "order_not_found":
                if now >= float(expires_at):
                    already, run_summary = self._fail_execution_run(
                        run_id=run_id,
                        approval_id=approval_id,
                        actor="tool_gateway",
                        error_type="approval_expired",
                        approval_reason="approval_expired",
                        stage="replay_recovery",
                        step_node="tool_gateway",
                        step_action="reconcile_order",
                        step_status="expired",
                        details={
                            "stage": "replay_recovery",
                            "error_type": "approval_expired",
                            "approval_id": approval_id,
                            "jti": jti,
                            "idempotency_key": idempotency_key,
                            "expires_at": expires_at,
                            "manual_intervention_required": True,
                        },
                        step_payload={
                            "idempotency_key": idempotency_key,
                            "found": False,
                            "error_type": "approval_expired",
                            "read_only": True,
                            "replay_recovery": True,
                        },
                    )
                    if already:
                        return self._current_approve_payload(
                            run_id=run_id, approval_id=approval_id, replayed=True
                        )
                    raise AppError(
                        409,
                        "approval_expired",
                        "approval has expired and read-only reconciliation found no order; "
                        "run failed and requires manual intervention",
                        retryable=False,
                        suggested_fix="inspect fixture audit; create a new run if another attempt is needed",
                        extra={
                            "run_id": run_id,
                            "task_state": "failed",
                            "run_status": "failed",
                            "approval_id": approval_id,
                            "approval_decision": "failed",
                            "idempotency_key": idempotency_key,
                            "manual_intervention_required": True,
                        },
                        body_extra={"run": run_summary},
                    ) from exc
                with self._write_session() as session:
                    run = session.execute(
                        select(Run).where(Run.run_id == run_id).with_for_update()
                    ).scalar_one_or_none()
                    approval = session.execute(
                        select(Approval)
                        .where(Approval.approval_id == approval_id)
                        .with_for_update()
                    ).scalar_one_or_none()
                    if run is None or approval is None:
                        raise AppError(
                            500, "approval_state_corrupt", "run/approval missing"
                        ) from exc
                    if run.task_state in {
                        TaskState.AWAITING_PAYMENT.value,
                        TaskState.COMPLETED.value,
                    }:
                        return self._approve_payload(approval, run, replayed=True)
                    if approval.decision == "failed" or run.task_state == TaskState.FAILED.value:
                        self._mark_approval_failed(
                            session, approval, approval.reason or "run_failed"
                        )
                        session.commit()
                        raise self._approval_failed_error(approval, run) from exc
                    if approval.decision == "stale":
                        run_summary = self._run_summary(run)
                        raise AppError(
                            409,
                            "approval_stale",
                            "approval is stale because the quote changed; obtain a new approval",
                            extra={
                                "approval_id": approval_id,
                                "decision": "stale",
                                "run_id": run.run_id,
                                "task_state": run.task_state,
                                "run_status": run.run_status,
                            },
                            body_extra={"run": run_summary},
                        ) from exc
                    if run.task_state == TaskState.UNKNOWN.value:
                        self._transition_run(
                            session, run, TaskState.RECONCILING, stop_reason="reconciling"
                        )
                        self._append_step(
                            session,
                            run_id,
                            node="scripted_agent",
                            action="start_reconcile",
                            status="ok",
                            payload={
                                "from_state": TaskState.UNKNOWN.value,
                                "to_state": TaskState.RECONCILING.value,
                                "idempotency_key": idempotency_key,
                                "read_only": True,
                                "replay_recovery": True,
                            },
                        )
                        session.commit()
                    elif run.task_state in {
                        TaskState.EXECUTING.value,
                        TaskState.RECONCILING.value,
                    }:
                        self._append_step(
                            session,
                            run_id,
                            node="tool_gateway",
                            action="reconcile_order",
                            status="not_found",
                            payload={
                                "idempotency_key": idempotency_key,
                                "found": False,
                                "read_only": True,
                                "replay_recovery": True,
                            },
                        )
                        session.commit()
                    else:
                        raise AppError(
                            409,
                            "run_state_conflict",
                            f"cannot resume approved run from state {run.task_state}",
                            extra={
                                "run_id": run_id,
                                "task_state": run.task_state,
                                "approval_id": approval_id,
                            },
                            body_extra={"run": self._run_summary(run)},
                        ) from exc
                if not jti or not approver_id:
                    already, run_summary = self._fail_execution_run(
                        run_id=run_id,
                        approval_id=approval_id,
                        actor="tool_gateway",
                        error_type="approval_state_corrupt",
                        approval_reason="approval_state_corrupt",
                        stage="replay_recovery",
                        step_node="tool_gateway",
                        step_action="reconcile_order",
                        step_status="error",
                        details={
                            "stage": "replay_recovery",
                            "error_type": "approval_state_corrupt",
                            "approval_id": approval_id,
                            "idempotency_key": idempotency_key,
                            "reason": "missing_jti_or_approver",
                        },
                    )
                    if already:
                        return self._current_approve_payload(
                            run_id=run_id, approval_id=approval_id, replayed=True
                        )
                    raise AppError(
                        409,
                        "approval_failed",
                        "approval is missing jti/approver and cannot be re-signed safely",
                        retryable=False,
                        suggested_fix="inspect backend audit and create a new run",
                        extra={
                            "run_id": run_id,
                            "task_state": "failed",
                            "run_status": "failed",
                            "approval_id": approval_id,
                            "approval_decision": "failed",
                            "decision": "failed",
                            "reason": "approval_state_corrupt",
                        },
                        body_extra={"run": run_summary},
                    ) from exc
                claims = build_approval_claims(
                    jti=jti,
                    run_id=run_id,
                    action=action,
                    payload_hash=payload_hash,
                    quote_version=quote_version,
                    amount=format_cents(amount_cents),
                    approver_id=approver_id,
                    exp=int(expires_at),
                )
                token = sign_approval_token(claims, self.settings.approval_signing_secret)
                return self._submit_and_verify(
                    run_id=run_id,
                    approval_id=approval_id,
                    draft_id=draft_id,
                    idempotency_key=idempotency_key,
                    merchant_id=merchant_id,
                    quote_version=quote_version,
                    expected_total=format_cents(amount_cents),
                    token=token,
                )
            return self._record_reconcile_failure_and_raise(
                run_id=run_id,
                approval_id=approval_id,
                idempotency_key=idempotency_key,
                error_type="fixture_unavailable",
                fixture_error_type=exc.error_type,
                status_code=exc.status_code,
                timeout=False,
            )
        except FixtureUnavailableError as exc:
            return self._record_reconcile_failure_and_raise(
                run_id=run_id,
                approval_id=approval_id,
                idempotency_key=idempotency_key,
                error_type="fixture_unavailable",
                fixture_error_type=None,
                status_code=None,
                timeout=exc.timeout,
            )
        if (
            order.get("idempotency_key") != idempotency_key
            or order.get("payload_hash") != payload_hash
            or order.get("status") != "awaiting_payment"
        ):
            already, run_summary = self._fail_execution_run(
                run_id=run_id,
                approval_id=approval_id,
                actor="tool_gateway",
                error_type="order_reconciliation_mismatch",
                approval_reason="order_reconciliation_mismatch",
                stage="replay_recovery",
                step_node="tool_gateway",
                step_action="reconcile_order",
                step_status="mismatch",
                details={
                    "stage": "replay_recovery",
                    "error_type": "order_reconciliation_mismatch",
                    "order_id": order.get("order_id"),
                    "idempotency_key": idempotency_key,
                    "approval_id": approval_id,
                    "verified_status": order.get("status"),
                    "replay_recovery": True,
                },
                step_payload={
                    "idempotency_key": idempotency_key,
                    "found": True,
                    "status": order.get("status"),
                    "reason": "reconciliation_mismatch",
                    "replay_recovery": True,
                },
            )
            if already:
                return self._current_approve_payload(
                    run_id=run_id, approval_id=approval_id, replayed=True
                )
            raise AppError(
                502,
                "order_reconciliation_mismatch",
                "reconciled order does not match the approved quote binding",
                retryable=False,
                suggested_fix="inspect fixture audit/order state; do not resubmit",
                extra={
                    "run_id": run_id,
                    "task_state": "failed",
                    "run_status": "failed",
                    "approval_id": approval_id,
                    "approval_decision": "failed",
                    "idempotency_key": idempotency_key,
                },
                body_extra={"run": run_summary},
            )
        order_summary = self._order_summary(order)
        return self._finalize_awaiting_payment(
            run_id=run_id,
            approval_id=approval_id,
            order_summary=order_summary,
            event_type="order_reconciled",
            step_node="tool_gateway",
            step_action="reconcile_order",
            step_payload={
                "idempotency_key": idempotency_key,
                "found": True,
                "order_id": order_summary["order_id"],
                "status": order_summary["status"],
                "quote_version": order_summary["quote_version"],
                "read_only": True,
                "replay_recovery": True,
            },
            audit_details={
                "order_id": order_summary["order_id"],
                "idempotency_key": idempotency_key,
                "status": order_summary["status"],
                "quote_version": order_summary["quote_version"],
                "payload_hash": order_summary["payload_hash"],
                "approval_id": approval_id,
                "jti": jti,
                "replay_recovery": True,
                "reconciled_from": initial_state.value,
            },
            replayed=True,
        )

    def _submit_and_verify(
        self,
        *,
        run_id: str,
        approval_id: str,
        draft_id: str,
        idempotency_key: str,
        merchant_id: str,
        quote_version: int,
        expected_total: str,
        token: str,
    ) -> dict[str, Any]:
        submit_started = time.monotonic()
        try:
            order = self.fixture_client.create_order(
                {
                    "draft_id": draft_id,
                    "quote_version": quote_version,
                    "expected_total": expected_total,
                    "idempotency_key": idempotency_key,
                    "approval_token": token,
                }
            )
        except FixtureErrorResponse as exc:
            action = self.agent.classify_submit_failure(exc.status_code, exc.error_type)
            if action is SubmitFailureAction.MARK_STALE:
                return self._handle_stale_quote(
                    run_id=run_id,
                    approval_id=approval_id,
                    draft_id=draft_id,
                    idempotency_key=idempotency_key,
                    error=exc,
                )
            if action is SubmitFailureAction.RECONCILE:
                return self._handle_unknown_and_reconcile(
                    run_id=run_id,
                    approval_id=approval_id,
                    draft_id=draft_id,
                    idempotency_key=idempotency_key,
                    merchant_id=merchant_id,
                    cause=exc.error_type,
                    submit_detail_status=exc.status_code,
                    submit_timeout=False,
                )
            return self._handle_submit_failure(
                run_id=run_id,
                approval_id=approval_id,
                draft_id=draft_id,
                idempotency_key=idempotency_key,
                error=exc,
                duration_ms=int((time.monotonic() - submit_started) * 1000),
            )
        except FixtureUnavailableError as exc:
            # Transport timeout/disconnect after sending is ambiguous: reconcile
            # read-only by idempotency_key; never automatically resubmit.
            return self._handle_unknown_and_reconcile(
                run_id=run_id,
                approval_id=approval_id,
                draft_id=draft_id,
                idempotency_key=idempotency_key,
                merchant_id=merchant_id,
                cause="fixture_unavailable",
                submit_detail_status=None,
                submit_timeout=exc.timeout,
            )
        return self._handle_submit_success(
            run_id=run_id,
            approval_id=approval_id,
            draft_id=draft_id,
            idempotency_key=idempotency_key,
            order=order,
            submit_duration_ms=int((time.monotonic() - submit_started) * 1000),
        )

    def _handle_stale_quote(
        self,
        *,
        run_id: str,
        approval_id: str,
        draft_id: str,
        idempotency_key: str,
        error: FixtureErrorResponse,
    ) -> dict[str, Any]:
        safe_extra = _safe_fixture_extra(error.extra)
        with self._write_session() as session:
            run = session.execute(
                select(Run).where(Run.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            approval = session.execute(
                select(Approval).where(Approval.approval_id == approval_id).with_for_update()
            ).scalar_one_or_none()
            if run is None or approval is None:
                raise AppError(500, "approval_state_corrupt", "run/approval missing")
            if run.task_state in {
                TaskState.AWAITING_PAYMENT.value,
                TaskState.COMPLETED.value,
            }:
                return self._approve_payload(approval, run, replayed=True)
            if approval.decision == "failed":
                raise self._approval_failed_error(approval, run)
            if run.task_state in {
                TaskState.FAILED.value,
                TaskState.REJECTED.value,
                TaskState.CANCELLED.value,
            }:
                raise AppError(
                    409,
                    "run_state_conflict",
                    f"cannot mark quote stale from state {run.task_state}",
                    extra={
                        "run_id": run_id,
                        "task_state": run.task_state,
                        "approval_id": approval_id,
                    },
                    body_extra={"run": self._run_summary(run)},
                )
            already_stale = (
                approval.decision == "stale"
                and run.task_state == TaskState.AWAITING_USER_CONFIRMATION.value
            )
            if not already_stale:
                if run.task_state == TaskState.UNKNOWN.value:
                    self._transition_run(
                        session, run, TaskState.RECONCILING, stop_reason="reconciling"
                    )
                approval.decision = "stale"
                approval.reason = error.error_type
                approval.decided_at = now_iso()
                self._transition_run(
                    session,
                    run,
                    TaskState.AWAITING_USER_CONFIRMATION,
                    quote_revalidation_failed=True,
                    stop_reason=error.error_type,
                )
                self._append_step(
                    session,
                    run_id,
                    node="tool_gateway",
                    action="submit_order",
                    status="error",
                    payload={
                        "error_type": error.error_type,
                        "status_code": error.status_code,
                        "draft_id": draft_id,
                        "idempotency_key": idempotency_key,
                        **safe_extra,
                    },
                )
                self._append_step(
                    session,
                    run_id,
                    node="scripted_agent",
                    action="await_user_reconfirmation",
                    status="ok",
                    payload={"reason": error.error_type, "approval_id": approval_id},
                )
                event_type = (
                    "price_changed"
                    if error.error_type == "price_changed"
                    else "quote_version_mismatch"
                )
                audit.append_audit(
                    session,
                    run_id=run_id,
                    event_type=event_type,
                    actor="tool_gateway",
                    payload_hash=approval.payload_hash,
                    details={
                        "approval_id": approval_id,
                        "jti": approval.jti,
                        "error_type": error.error_type,
                        "quote_version": approval.quote_version,
                        "amount": format_cents(approval.amount_cents),
                        "decision": "stale",
                        **safe_extra,
                    },
                )
                session.commit()
            run_summary = self._run_summary(run)
        raise AppError(
            409,
            error.error_type,
            error.message,
            retryable=False,
            suggested_fix=error.suggested_fix,
            extra={
                **safe_extra,
                "run_id": run_id,
                "task_state": "awaiting_user_confirmation",
                "run_status": "paused",
                "approval_id": approval_id,
                "approval_decision": "stale",
            },
            body_extra={"run": run_summary},
        )

    def _handle_submit_failure(
        self,
        *,
        run_id: str,
        approval_id: str,
        draft_id: str,
        idempotency_key: str,
        error: FixtureErrorResponse,
        duration_ms: int,
    ) -> dict[str, Any]:
        safe_extra = _safe_fixture_extra(error.extra)
        already_succeeded, run_summary = self._fail_execution_run(
            run_id=run_id,
            approval_id=approval_id,
            actor="tool_gateway",
            error_type=error.error_type,
            approval_reason=error.error_type,
            stage="submit_order",
            step_node="tool_gateway",
            step_action="submit_order",
            step_status="error",
            details={
                "stage": "submit_order",
                "error_type": error.error_type,
                "status_code": error.status_code,
                "approval_id": approval_id,
                "draft_id": draft_id,
                "idempotency_key": idempotency_key,
            },
            step_payload={
                "error_type": error.error_type,
                "status_code": error.status_code,
                "draft_id": draft_id,
                "idempotency_key": idempotency_key,
                **safe_extra,
            },
            duration_ms=duration_ms,
        )
        if already_succeeded:
            return self._current_approve_payload(
                run_id=run_id, approval_id=approval_id, replayed=True
            )
        status_code = error.status_code if 400 <= error.status_code < 500 else 502
        raise AppError(
            status_code,
            error.error_type,
            error.message,
            retryable=error.retryable,
            suggested_fix=error.suggested_fix,
            extra={
                **safe_extra,
                "run_id": run_id,
                "task_state": "failed",
                "run_status": "failed",
                "approval_id": approval_id,
                "approval_decision": "failed",
            },
            body_extra={"run": run_summary},
        )

    def _handle_submit_success(
        self,
        *,
        run_id: str,
        approval_id: str,
        draft_id: str,
        idempotency_key: str,
        order: dict[str, Any],
        submit_duration_ms: int,
    ) -> dict[str, Any]:
        order_id = str(order["order_id"])
        submitted_summary = self._order_summary(order)
        with self._write_session() as session:
            run = session.execute(
                select(Run).where(Run.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            approval = session.execute(
                select(Approval).where(Approval.approval_id == approval_id).with_for_update()
            ).scalar_one_or_none()
            if run is None or approval is None:
                raise AppError(500, "approval_state_corrupt", "run/approval missing")
            if run.task_state in {
                TaskState.AWAITING_PAYMENT.value,
                TaskState.COMPLETED.value,
            }:
                return self._approve_payload(approval, run, replayed=True)
            has_submitted = session.scalar(
                select(AuditEvent.id)
                .where(
                    AuditEvent.run_id == run_id,
                    AuditEvent.event_type == "order_submitted",
                )
                .limit(1)
            )
            if has_submitted is None:
                self._append_step(
                    session,
                    run_id,
                    node="tool_gateway",
                    action="submit_order",
                    status="ok",
                    payload={
                        "order_id": order_id,
                        "status": submitted_summary["status"],
                        "idempotency_key": idempotency_key,
                        "quote_version": submitted_summary["quote_version"],
                        "payload_hash": submitted_summary["payload_hash"],
                        "replayed": submitted_summary["replayed"],
                        "duplicate_submit_simulated": submitted_summary[
                            "duplicate_submit_simulated"
                        ],
                    },
                    duration_ms=submit_duration_ms,
                )
                audit.append_audit(
                    session,
                    run_id=run_id,
                    event_type="order_submitted",
                    actor="tool_gateway",
                    payload_hash=approval.payload_hash,
                    details={
                        "order_id": order_id,
                        "idempotency_key": idempotency_key,
                        "status": submitted_summary["status"],
                        "quote_version": submitted_summary["quote_version"],
                        "payload_hash": submitted_summary["payload_hash"],
                        "draft_id": draft_id,
                        "approval_id": approval_id,
                        "jti": approval.jti,
                        "replayed": submitted_summary["replayed"],
                        "duplicate_submit_simulated": submitted_summary[
                            "duplicate_submit_simulated"
                        ],
                    },
                )
                session.commit()

        verify_started = time.monotonic()
        try:
            verified = self.fixture_client.get_order(order_id)
        except FixtureErrorResponse as exc:
            already_succeeded, run_summary = self._fail_execution_run(
                run_id=run_id,
                approval_id=approval_id,
                actor="tool_gateway",
                error_type="order_verification_failed",
                approval_reason="order_verification_failed",
                stage="verify_order",
                step_node="tool_gateway",
                step_action="verify_order",
                step_status="error",
                details={
                    "stage": "verify_order",
                    "error_type": "order_verification_failed",
                    "fixture_error_type": exc.error_type,
                    "status_code": exc.status_code,
                    "order_id": order_id,
                    "idempotency_key": idempotency_key,
                    "approval_id": approval_id,
                },
                step_payload={
                    "order_id": order_id,
                    "error_type": exc.error_type,
                    "status_code": exc.status_code,
                },
                duration_ms=int((time.monotonic() - verify_started) * 1000),
            )
            if already_succeeded:
                return self._current_approve_payload(
                    run_id=run_id, approval_id=approval_id, replayed=True
                )
            raise AppError(
                502,
                "order_verification_failed",
                "order verification failed after submission",
                retryable=False,
                suggested_fix="inspect fixture order state before any retry; do not resubmit",
                extra={
                    "run_id": run_id,
                    "task_state": "failed",
                    "run_status": "failed",
                    "approval_id": approval_id,
                    "approval_decision": "failed",
                    "order_id": order_id,
                    "idempotency_key": idempotency_key,
                },
                body_extra={"run": run_summary},
            ) from exc
        except FixtureUnavailableError as exc:
            with self._write_session() as session:
                run = session.execute(
                    select(Run).where(Run.run_id == run_id).with_for_update()
                ).scalar_one_or_none()
                approval = session.execute(
                    select(Approval).where(Approval.approval_id == approval_id).with_for_update()
                ).scalar_one_or_none()
                if run is None or approval is None:
                    raise AppError(
                        500, "approval_state_corrupt", "run/approval missing"
                    ) from exc
                if run.task_state in {
                    TaskState.AWAITING_PAYMENT.value,
                    TaskState.COMPLETED.value,
                }:
                    return self._approve_payload(approval, run, replayed=True)
                state = TaskState(run.task_state)
                if state is TaskState.EXECUTING:
                    self._transition_run(
                        session,
                        run,
                        TaskState.UNKNOWN,
                        stop_reason="verification_pending",
                    )
                elif state in {TaskState.UNKNOWN, TaskState.RECONCILING}:
                    run.stop_reason = "verification_pending"
                    run.updated_at = now_iso()
                else:
                    raise AppError(
                        409,
                        "run_state_conflict",
                        f"cannot defer verification from state {state.value}",
                        extra={
                            "run_id": run_id,
                            "task_state": state.value,
                            "approval_id": approval_id,
                        },
                        body_extra={"run": self._run_summary(run)},
                    ) from exc
                has_deferred = session.scalar(
                    select(AuditEvent.id)
                    .where(
                        AuditEvent.run_id == run_id,
                        AuditEvent.event_type == "order_verify_deferred",
                    )
                    .limit(1)
                )
                if has_deferred is None:
                    self._append_step(
                        session,
                        run_id,
                        node="tool_gateway",
                        action="verify_order",
                        status="unknown",
                        payload={
                            "order_id": order_id,
                            "error_type": "fixture_unavailable",
                            "timeout": exc.timeout,
                        },
                        duration_ms=int((time.monotonic() - verify_started) * 1000),
                    )
                    audit.append_audit(
                        session,
                        run_id=run_id,
                        event_type="order_verify_deferred",
                        actor="tool_gateway",
                        details={
                            "order_id": order_id,
                            "idempotency_key": idempotency_key,
                            "approval_id": approval_id,
                            "error_type": "fixture_unavailable",
                        },
                    )
                    session.commit()
                else:
                    session.commit()
                run_summary = self._run_summary(run)
                task_state = run.task_state
                run_status = run.run_status
            raise AppError(
                503,
                "fixture_unavailable",
                "order was submitted but verification is pending because fixture is unavailable; "
                "reconcile before any retry",
                retryable=True,
                suggested_fix="do not resubmit; retry approve to reconcile the order by idempotency_key",
                extra={
                    "run_id": run_id,
                    "task_state": task_state,
                    "run_status": run_status,
                    "approval_id": approval_id,
                    "order_id": order_id,
                    "idempotency_key": idempotency_key,
                },
                body_extra={"run": run_summary},
            ) from exc

        if (
            verified.get("order_id") != order_id
            or verified.get("idempotency_key") != idempotency_key
            or verified.get("payload_hash") != order.get("payload_hash")
            or verified.get("status") != "awaiting_payment"
        ):
            already_succeeded, run_summary = self._fail_execution_run(
                run_id=run_id,
                approval_id=approval_id,
                actor="tool_gateway",
                error_type="order_verification_failed",
                approval_reason="order_verification_failed",
                stage="verify_order",
                step_node="tool_gateway",
                step_action="verify_order",
                step_status="error",
                details={
                    "stage": "verify_order",
                    "error_type": "order_verification_failed",
                    "reason": "verification_mismatch",
                    "order_id": order_id,
                    "idempotency_key": idempotency_key,
                    "approval_id": approval_id,
                    "verified_status": verified.get("status"),
                },
                step_payload={
                    "order_id": order_id,
                    "reason": "verification_mismatch",
                    "verified_status": verified.get("status"),
                },
                duration_ms=int((time.monotonic() - verify_started) * 1000),
            )
            if already_succeeded:
                return self._current_approve_payload(
                    run_id=run_id, approval_id=approval_id, replayed=True
                )
            raise AppError(
                502,
                "order_verification_failed",
                "verified order does not match the submitted order/quote",
                retryable=False,
                suggested_fix="inspect fixture order state; do not resubmit",
                extra={
                    "run_id": run_id,
                    "task_state": "failed",
                    "run_status": "failed",
                    "approval_id": approval_id,
                    "approval_decision": "failed",
                    "order_id": order_id,
                    "idempotency_key": idempotency_key,
                },
                body_extra={"run": run_summary},
            )
        verified_summary = self._order_summary(verified)
        verified_summary["replayed"] = bool(
            submitted_summary["replayed"] or verified_summary["replayed"]
        )
        verified_summary["duplicate_submit_simulated"] = bool(
            submitted_summary["duplicate_submit_simulated"]
            or verified_summary["duplicate_submit_simulated"]
        )
        return self._finalize_awaiting_payment(
            run_id=run_id,
            approval_id=approval_id,
            order_summary=verified_summary,
            event_type="order_verified",
            step_node="tool_gateway",
            step_action="verify_order",
            step_payload={
                "order_id": order_id,
                "status": verified_summary["status"],
                "idempotency_key": idempotency_key,
                "quote_version": verified_summary["quote_version"],
                "payload_hash": verified_summary["payload_hash"],
            },
            audit_details={
                "order_id": order_id,
                "idempotency_key": idempotency_key,
                "status": verified_summary["status"],
                "quote_version": verified_summary["quote_version"],
                "payload_hash": verified_summary["payload_hash"],
                "approval_id": approval_id,
                "verification": "order_lookup",
            },
            duration_ms=int((time.monotonic() - verify_started) * 1000),
            replayed=False,
        )

    def _handle_unknown_and_reconcile(
        self,
        *,
        run_id: str,
        approval_id: str,
        draft_id: str,
        idempotency_key: str,
        merchant_id: str,
        cause: str,
        submit_detail_status: int | None,
        submit_timeout: bool,
    ) -> dict[str, Any]:
        with self._write_session() as session:
            run = session.execute(
                select(Run).where(Run.run_id == run_id).with_for_update()
            ).scalar_one_or_none()
            approval = session.execute(
                select(Approval).where(Approval.approval_id == approval_id).with_for_update()
            ).scalar_one_or_none()
            if run is None or approval is None:
                raise AppError(500, "approval_state_corrupt", "run/approval missing")
            state = TaskState(run.task_state)
            if state in {TaskState.AWAITING_PAYMENT, TaskState.COMPLETED}:
                return self._approve_payload(approval, run, replayed=True)
            if approval.decision == "failed" and state is TaskState.FAILED:
                raise self._approval_failed_error(
                    approval, run, message="approval execution already failed"
                )
            if state not in {
                TaskState.EXECUTING,
                TaskState.UNKNOWN,
                TaskState.RECONCILING,
            }:
                raise AppError(
                    409,
                    "run_state_conflict",
                    f"cannot reconcile submit result from state {state.value}",
                    extra={
                        "run_id": run_id,
                        "task_state": state.value,
                        "approval_id": approval_id,
                    },
                    body_extra={"run": self._run_summary(run)},
                )
            submit_unknown_step = {
                "error_type": cause,
                "status_code": submit_detail_status,
                "draft_id": draft_id,
                "idempotency_key": idempotency_key,
                "timeout": submit_timeout,
                "auto_resubmit": False,
            }
            submit_unknown_details = {
                "approval_id": approval_id,
                "jti": approval.jti,
                "error_type": cause,
                "status_code": submit_detail_status,
                "draft_id": draft_id,
                "idempotency_key": idempotency_key,
                "timeout": submit_timeout,
                "auto_resubmit": False,
            }
            if state is TaskState.EXECUTING:
                self._transition_run(
                    session,
                    run,
                    TaskState.UNKNOWN,
                    stop_reason="submit_result_unknown",
                )
                self._append_step(
                    session,
                    run_id,
                    node="tool_gateway",
                    action="submit_order",
                    status="unknown",
                    payload=submit_unknown_step,
                )
                audit.append_audit(
                    session,
                    run_id=run_id,
                    event_type="order_submit_unknown",
                    actor="tool_gateway",
                    payload_hash=approval.payload_hash,
                    details=submit_unknown_details,
                )
                self._transition_run(
                    session, run, TaskState.RECONCILING, stop_reason="reconciling"
                )
                self._append_step(
                    session,
                    run_id,
                    node="scripted_agent",
                    action="start_reconcile",
                    status="ok",
                    payload={
                        "from_state": TaskState.UNKNOWN.value,
                        "to_state": TaskState.RECONCILING.value,
                        "idempotency_key": idempotency_key,
                        "read_only": True,
                    },
                )
                session.commit()
            elif state is TaskState.UNKNOWN:
                self._transition_run(
                    session, run, TaskState.RECONCILING, stop_reason="reconciling"
                )
                self._append_step(
                    session,
                    run_id,
                    node="scripted_agent",
                    action="start_reconcile",
                    status="ok",
                    payload={
                        "from_state": TaskState.UNKNOWN.value,
                        "to_state": TaskState.RECONCILING.value,
                        "idempotency_key": idempotency_key,
                        "read_only": True,
                    },
                )
                session.commit()
            else:
                self._append_step(
                    session,
                    run_id,
                    node="tool_gateway",
                    action="submit_order",
                    status="unknown",
                    payload={
                        **submit_unknown_step,
                        "already_reconciling": True,
                    },
                )
                audit.append_audit(
                    session,
                    run_id=run_id,
                    event_type="order_submit_unknown",
                    actor="tool_gateway",
                    payload_hash=approval.payload_hash,
                    details={**submit_unknown_details, "already_reconciling": True},
                )
                run.stop_reason = "reconciling"
                run.updated_at = now_iso()
                session.commit()

        try:
            order = self.fixture_client.get_order_by_idempotency_key(
                idempotency_key,
                merchant_id or None,
            )
        except FixtureErrorResponse as exc:
            if exc.status_code == 404 or exc.error_type == "order_not_found":
                already_succeeded, run_summary = self._fail_execution_run(
                    run_id=run_id,
                    approval_id=approval_id,
                    actor="tool_gateway",
                    error_type="order_not_found_after_timeout",
                    approval_reason="order_not_found_after_timeout",
                    stage="reconcile",
                    step_node="tool_gateway",
                    step_action="reconcile_order",
                    step_status="not_found",
                    details={
                        "stage": "reconcile",
                        "error_type": "order_not_found_after_timeout",
                        "approval_id": approval_id,
                        "idempotency_key": idempotency_key,
                        "auto_resubmit": False,
                    },
                    step_payload={
                        "idempotency_key": idempotency_key,
                        "found": False,
                        "read_only": True,
                    },
                )
                if already_succeeded:
                    return self._current_approve_payload(
                        run_id=run_id, approval_id=approval_id, replayed=True
                    )
                raise AppError(
                    502,
                    "order_not_found_after_timeout",
                    "submit timed out and read-only reconciliation found no order; "
                    "run failed and requires manual intervention",
                    retryable=False,
                    suggested_fix="inspect fixture audit; do not automatically resubmit",
                    extra={
                        "run_id": run_id,
                        "task_state": "failed",
                        "run_status": "failed",
                        "approval_id": approval_id,
                        "approval_decision": "failed",
                        "idempotency_key": idempotency_key,
                        "manual_intervention_required": True,
                    },
                    body_extra={"run": run_summary},
                ) from exc
            return self._record_reconcile_failure_and_raise(
                run_id=run_id,
                approval_id=approval_id,
                idempotency_key=idempotency_key,
                error_type="fixture_unavailable",
                fixture_error_type=exc.error_type,
                status_code=exc.status_code,
                timeout=False,
            )
        except FixtureUnavailableError as exc:
            return self._record_reconcile_failure_and_raise(
                run_id=run_id,
                approval_id=approval_id,
                idempotency_key=idempotency_key,
                error_type="fixture_unavailable",
                fixture_error_type=None,
                status_code=None,
                timeout=exc.timeout,
            )

        if (
            order.get("idempotency_key") != idempotency_key
            or order.get("payload_hash") != self._approval_payload_hash(approval_id)
            or order.get("status") != "awaiting_payment"
        ):
            already_succeeded, run_summary = self._fail_execution_run(
                run_id=run_id,
                approval_id=approval_id,
                actor="tool_gateway",
                error_type="order_reconciliation_mismatch",
                approval_reason="order_reconciliation_mismatch",
                stage="reconcile",
                step_node="tool_gateway",
                step_action="reconcile_order",
                step_status="mismatch",
                details={
                    "stage": "reconcile",
                    "error_type": "order_reconciliation_mismatch",
                    "order_id": order.get("order_id"),
                    "idempotency_key": idempotency_key,
                    "approval_id": approval_id,
                    "verified_status": order.get("status"),
                },
                step_payload={
                    "idempotency_key": idempotency_key,
                    "found": True,
                    "status": order.get("status"),
                    "reason": "reconciliation_mismatch",
                },
            )
            if already_succeeded:
                return self._current_approve_payload(
                    run_id=run_id, approval_id=approval_id, replayed=True
                )
            raise AppError(
                502,
                "order_reconciliation_mismatch",
                "reconciled order does not match the approved quote binding",
                retryable=False,
                suggested_fix="inspect fixture audit/order state; do not resubmit",
                extra={
                    "run_id": run_id,
                    "task_state": "failed",
                    "run_status": "failed",
                    "approval_id": approval_id,
                    "approval_decision": "failed",
                    "idempotency_key": idempotency_key,
                },
                body_extra={"run": run_summary},
            )
        reconciled_summary = self._order_summary(order)
        return self._finalize_awaiting_payment(
            run_id=run_id,
            approval_id=approval_id,
            order_summary=reconciled_summary,
            event_type="order_reconciled",
            step_node="tool_gateway",
            step_action="reconcile_order",
            step_payload={
                "idempotency_key": idempotency_key,
                "found": True,
                "order_id": reconciled_summary["order_id"],
                "status": reconciled_summary["status"],
                "quote_version": reconciled_summary["quote_version"],
                "read_only": True,
            },
            audit_details={
                "order_id": reconciled_summary["order_id"],
                "idempotency_key": idempotency_key,
                "status": reconciled_summary["status"],
                "quote_version": reconciled_summary["quote_version"],
                "payload_hash": reconciled_summary["payload_hash"],
                "approval_id": approval_id,
                "jti": approval.jti,
                "reconciled_from": "unknown",
            },
            replayed=False,
            reconciled_from="unknown",
        )

    def _approval_payload_hash(self, approval_id: str) -> str | None:
        with self.session_factory() as session:
            approval = session.get(Approval, approval_id)
            return approval.payload_hash if approval is not None else None

    # --------------------------------------------------------------------- reject
    def reject(
        self,
        *,
        user: DemoUser,
        approval_id: str,
        reason: str | None,
    ) -> dict[str, Any]:
        actor = f"demo:{user.username}"
        with self._write_session() as session:
            approval = session.execute(
                select(Approval).where(Approval.approval_id == approval_id).with_for_update()
            ).scalar_one_or_none()
            if approval is None:
                raise AppError(
                    404,
                    "approval_not_found",
                    f"approval {approval_id} was not found",
                    suggested_fix="check approval_id",
                )
            run = session.execute(
                select(Run).where(Run.run_id == approval.run_id).with_for_update()
            ).scalar_one_or_none()
            if run is None:
                raise AppError(404, "run_not_found", f"run {approval.run_id} was not found")
            if approval.decision == "rejected":
                return self._reject_payload(approval, run, replayed=True)
            if approval.decision == "approved":
                run_summary = self._run_summary(run)
                raise AppError(
                    409,
                    "approval_already_decided",
                    "approval was already approved; cannot reject",
                    suggested_fix="create a new run if another attempt is needed",
                    extra={
                        "approval_id": approval_id,
                        "decision": approval.decision,
                        "run_id": run.run_id,
                        "task_state": run.task_state,
                        "run_status": run.run_status,
                    },
                    body_extra={"run": run_summary},
                )
            if approval.decision == "stale":
                run_summary = self._run_summary(run)
                raise AppError(
                    409,
                    "approval_stale",
                    "approval is stale and can no longer be rejected or approved",
                    suggested_fix="create a new run",
                    extra={
                        "approval_id": approval_id,
                        "decision": approval.decision,
                        "run_id": run.run_id,
                        "task_state": run.task_state,
                        "run_status": run.run_status,
                    },
                    body_extra={"run": run_summary},
                )
            if approval.decision == "failed":
                raise self._approval_failed_error(
                    approval, run, message="approval execution failed; cannot reject"
                )
            if approval.decision != "pending":
                raise AppError(
                    409,
                    "approval_already_decided",
                    f"approval has unexpected decision: {approval.decision}",
                )
            clean_reason = reason.strip() if isinstance(reason, str) else None
            if clean_reason == "":
                clean_reason = None
            approval.decision = "rejected"
            approval.approver_id = user.username
            approval.decided_at = now_iso()
            approval.reason = clean_reason
            self._transition_run(session, run, TaskState.REJECTED, stop_reason="approval_rejected")
            self._append_step(
                session,
                run.run_id,
                node="approval_gate",
                action="reject",
                status="ok",
                payload={
                    "approval_id": approval_id,
                    "approver_id": user.username,
                    "reason": clean_reason,
                },
            )
            audit.append_audit(
                session,
                run_id=run.run_id,
                event_type="approval_rejected",
                actor=actor,
                payload_hash=approval.payload_hash,
                details={
                    "approval_id": approval_id,
                    "action": approval.action,
                    "approver_id": user.username,
                    "decision": "rejected",
                    "reason": clean_reason,
                },
            )
            session.commit()
            return self._reject_payload(approval, run, replayed=False)

    # -------------------------------------------------------------------- queries
    def get_run(self, run_id: str) -> dict[str, Any]:
        with self.session_factory() as session:
            run = session.get(Run, run_id)
            if run is None:
                raise AppError(
                    404,
                    "run_not_found",
                    f"run {run_id} was not found",
                    suggested_fix="check run_id",
                )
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
            return {
                "run": self._run_summary(run),
                "steps": [self._step_dict(step) for step in steps],
                "approval": self._approval_summary(approval) if approval is not None else None,
                "order": result.get("order"),
            }

    def list_runs(self, limit: int = 50) -> dict[str, Any]:
        with self.session_factory() as session:
            runs = session.scalars(
                select(Run)
                .order_by(Run.created_at.desc(), Run.run_id.desc())
                .limit(limit)
            ).all()
            items: list[dict[str, Any]] = []
            for run in runs:
                result = self._result(run)
                items.append(
                    {
                        "run_id": run.run_id,
                        "task": run.task,
                        "task_state": run.task_state,
                        "run_status": run.run_status,
                        "stop_reason": run.stop_reason,
                        "draft": result.get("draft"),
                        "order": result.get("order"),
                        "created_at": run.created_at,
                        "updated_at": run.updated_at,
                    }
                )
            return {"items": items, "count": len(items)}

    def get_approval(self, approval_id: str) -> dict[str, Any]:
        with self.session_factory() as session:
            approval = session.get(Approval, approval_id)
            if approval is None:
                raise AppError(
                    404,
                    "approval_not_found",
                    f"approval {approval_id} was not found",
                    suggested_fix="check approval_id",
                )
            run = session.get(Run, approval.run_id)
            if run is None:
                raise AppError(404, "run_not_found", f"run {approval.run_id} was not found")
            return {
                "approval": self._approval_summary(approval),
                "run": self._run_summary(run),
            }

    # --------------------------------------------------------------------- health
    def health(self) -> tuple[int, dict[str, str]]:
        database = "ok"
        try:
            with self.session_factory() as session:
                session.execute(text("SELECT 1"))
        except Exception:
            database = "error"
        redis_status = "ok" if self.rate_limiter.ping() else "error"
        fixture_status = "ok" if self.fixture_client.healthz() else "error"
        if database == redis_status == fixture_status == "ok":
            return 200, {
                "status": "ok",
                "database": "ok",
                "redis": "ok",
                "fixture": "ok",
            }
        return 503, {
            "status": "degraded",
            "database": database,
            "redis": redis_status,
            "fixture": fixture_status,
        }

    def verify_audit(self) -> dict[str, Any]:
        with self.session_factory() as session:
            return audit.verify_audit_chain(session)
