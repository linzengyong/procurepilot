from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from backend.agent.canonical import canonical_json, format_cents
from backend.app.approval_cards import approval_card_for
from backend.app.errors import AppError
from backend.app.models import Approval, Run, Step

STABLE_TASK_STATES = frozenset(
    {
        "awaiting_approval",
        "awaiting_user_confirmation",
        "awaiting_payment",
        "completed",
        "rejected",
        "failed",
        "cancelled",
        "paused_budget",
    }
)

_SAFE_TOKEN_KEYS = frozenset(
    {
        "tokens",
        "token_count",
        "max_tokens",
        "max_tokens_per_run",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "input_tokens",
        "output_tokens",
    }
)
_FORBIDDEN_EXACT_KEYS = frozenset(
    {
        "jti",
        "token",
        "approval_token",
        "access_token",
        "refresh_token",
        "id_token",
        "auth_token",
        "secret",
        "client_secret",
        "authorization",
        "api_key",
        "apikey",
        "password",
        "passwd",
        "private_key",
        "fixture_admin_token",
        "approval_signing_secret",
        "fixture_approval_secret",
        "deepseek_api_key",
        "siliconflow_api_key",
        "dashscope_api_key",
    }
)
_RECOMMENDATION_FIELDS = (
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
)
_CITATION_FIELDS = (
    "source_id",
    "title",
    "version",
    "chunk_id",
    "chunk_index",
    "score",
    "effective_date",
    "status",
    "effective_to",
    "excerpt",
)


def parse_last_event_id(value: str | None) -> int:
    if value is None:
        return 0
    cleaned = value.strip()
    if not cleaned or not cleaned.isascii() or not cleaned.isdigit():
        raise AppError(
            400,
            "invalid_last_event_id",
            "Last-Event-ID must be a non-negative integer step number",
            retryable=False,
            suggested_fix="send Last-Event-ID as a non-negative integer, or omit it",
        )
    return int(cleaned)


def _is_forbidden_key(key: str) -> bool:
    lowered = key.strip().lower()
    if lowered in _SAFE_TOKEN_KEYS:
        return False
    if lowered in _FORBIDDEN_EXACT_KEYS:
        return True
    if lowered == "jti" or lowered.endswith("_jti"):
        return True
    if lowered.endswith("_api_key") or lowered.endswith("api_key"):
        return True
    if any(marker in lowered for marker in ("secret", "password", "authorization")):
        return True
    if "token" in lowered:
        return True
    return False


def sanitize_payload(value: Any, *, depth: int = 0) -> Any:
    """Recursively strip secret-bearing keys from projected step payloads."""
    if depth > 8:
        return None
    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for raw_key, item in value.items():
            key = str(raw_key)
            if _is_forbidden_key(key):
                continue
            sanitized[key] = sanitize_payload(item, depth=depth + 1)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [sanitize_payload(item, depth=depth + 1) for item in value[:200]]
    if isinstance(value, str):
        return value[:4000]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:300]


def _load_json_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _result(run: Run) -> dict[str, Any]:
    return _load_json_dict(run.result_json)


def _scalar_or_none(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return None


def sanitize_step_payload(payload: Any) -> dict[str, Any]:
    sanitized = sanitize_payload(payload if isinstance(payload, Mapping) else {})
    return sanitized if isinstance(sanitized, dict) else {}


def project_step(step: Step) -> dict[str, Any]:
    return {
        "step_id": step.step_id,
        "step_no": int(step.step_no),
        "node": step.node,
        "action": step.action,
        "status": step.status,
        "duration_ms": step.duration_ms,
        "created_at": step.created_at,
        "payload": sanitize_step_payload(_load_json_dict(step.payload_json)),
    }


def _project_recommendation(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    projected: dict[str, Any] = {}
    for field in _RECOMMENDATION_FIELDS:
        if field not in raw:
            continue
        value = raw.get(field)
        if field == "rationale" and isinstance(value, str):
            projected[field] = value[:500]
        elif field in {"name", "brand", "source_url"} and isinstance(value, str):
            projected[field] = value[:500]
        elif isinstance(value, str):
            projected[field] = value[:300]
        else:
            scalar = _scalar_or_none(value)
            if scalar is not None or value is None:
                projected[field] = scalar
    return projected or None


def _project_policy_citations(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    citations: list[dict[str, Any]] = []
    for item in raw[:20]:
        if not isinstance(item, Mapping):
            continue
        if item.get("version") != "v1" or item.get("status") != "active":
            continue
        source_id = item.get("source_id")
        chunk_id = item.get("chunk_id")
        if not isinstance(source_id, str) or not source_id:
            continue
        if not isinstance(chunk_id, str) or not chunk_id:
            continue
        projected: dict[str, Any] = {}
        for field in _CITATION_FIELDS:
            if field not in item:
                continue
            value = item.get(field)
            if field == "excerpt":
                if isinstance(value, str):
                    projected[field] = value[:300]
                continue
            if field in {"source_id", "title", "chunk_id"}:
                if isinstance(value, str):
                    projected[field] = value[:300]
            elif field in {"version", "status", "effective_date", "effective_to"}:
                if isinstance(value, str) or value is None:
                    projected[field] = value
            elif field == "chunk_index":
                if isinstance(value, int) and not isinstance(value, bool):
                    projected[field] = value
            elif field == "score":
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    projected[field] = value
        citations.append(projected)
    return citations


def _project_approval(approval: Approval | None) -> dict[str, Any] | None:
    if approval is None:
        return None
    return {
        "approval_id": approval.approval_id,
        "decision": approval.decision,
        "approver_id": approval.approver_id,
        "reason": str(approval.reason)[:500] if approval.reason is not None else None,
        "decided_at": approval.decided_at,
        "expires_at": int(approval.expires_at),
        "quote_version": int(approval.quote_version),
        "amount": format_cents(int(approval.amount_cents)),
    }


def _project_approval_card(approval: Approval | None, run: Run | None) -> dict[str, Any] | None:
    if approval is None:
        return None
    card = approval_card_for(approval, run)
    sanitized = sanitize_payload(card)
    return sanitized if isinstance(sanitized, dict) else None


def _project_draft(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping) or not raw.get("draft_id"):
        return None
    fields = (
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
    )
    projected: dict[str, Any] = {}
    for field in fields:
        if field in raw:
            projected[field] = _scalar_or_none(raw.get(field))
    return projected


def _project_order(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping) or not raw.get("order_id"):
        return None
    fields = (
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
    )
    projected: dict[str, Any] = {}
    for field in fields:
        if field in raw:
            projected[field] = _scalar_or_none(raw.get(field))
    return projected


def _project_error(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    error_type = raw.get("error_type")
    if not isinstance(error_type, str) or not error_type:
        error_type = "failed"
    message = raw.get("message")
    if not isinstance(message, str) or not message:
        message = "run failed"
    return {
        "error_type": error_type[:64],
        "message": message[:300],
        "retryable": bool(raw.get("retryable", False)),
    }


def _project_run(run: Run) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "task": run.task,
        "task_state": run.task_state,
        "run_status": run.run_status,
        "stop_reason": run.stop_reason,
        "policy_version": run.policy_version,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
    }


def _snapshot_result(result: dict[str, Any]) -> dict[str, Any]:
    recommendation = _project_recommendation(result.get("recommendation"))
    citations_raw = result.get("policy_citations")
    if not isinstance(citations_raw, list) and isinstance(recommendation, dict):
        citations_raw = None
    if not isinstance(citations_raw, list):
        raw_rec = result.get("recommendation")
        if isinstance(raw_rec, Mapping):
            citations_raw = raw_rec.get("policy_citations")
    return {
        "recommendation": recommendation,
        "policy_citations": _project_policy_citations(citations_raw),
        "draft": _project_draft(result.get("draft")),
        "order": _project_order(result.get("order")),
        "error": _project_error(result.get("error")),
    }


def build_snapshot(
    session: Session, run: Run, approval: Approval | None
) -> dict[str, Any]:
    result = _result(run)
    projected = _snapshot_result(result)
    snapshot: dict[str, Any] = {
        "run": _project_run(run),
        "approval_card": _project_approval_card(approval, run),
        "approval": _project_approval(approval),
        **projected,
    }
    return snapshot


@dataclass
class RunProjection:
    task_state: str
    run_status: str
    stop_reason: str | None
    latest_step_no: int
    steps: list[dict[str, Any]]
    snapshot: dict[str, Any]
    fingerprint: str


def _is_stable_projection(projection: RunProjection) -> bool:
    """Return True only for projections that should end the SSE stream.

    ``awaiting_user_confirmation`` has two meanings: a transient headless
    confirmation state during async run creation (before finish finalizes the
    run to ``awaiting_approval``) and the durable quote-revalidation pause that
    requires an employee reconfirm. Only the latter is stable; closing the
    stream during the transient phase would leave clients stuck on a missing
    final snapshot.
    """
    if projection.task_state not in STABLE_TASK_STATES:
        return False
    if projection.task_state == "awaiting_user_confirmation":
        approval = projection.snapshot.get("approval")
        decision = approval.get("decision") if isinstance(approval, Mapping) else None
        return projection.stop_reason in {
            "price_changed",
            "quote_version_mismatch",
        } or decision == "stale"
    return True


def load_projection(
    session_factory: sessionmaker[Session], run_id: str, after_step_no: int
) -> RunProjection | None:
    with session_factory() as session:
        run = session.get(Run, run_id)
        if run is None:
            return None
        steps = session.scalars(
            select(Step)
            .where(Step.run_id == run_id, Step.step_no > after_step_no)
            .order_by(Step.step_no.asc())
        ).all()
        max_no = session.scalar(
            select(func.max(Step.step_no)).where(Step.run_id == run_id)
        )
        approval = session.scalars(
            select(Approval)
            .where(Approval.run_id == run_id)
            .order_by(Approval.created_at.desc(), Approval.approval_id.desc())
            .limit(1)
        ).one_or_none()
        snapshot = build_snapshot(session, run, approval)
        latest_step_no = int(max_no or 0)
        projected_steps = [project_step(step) for step in steps]
        fingerprint = canonical_json(
            {
                "run": snapshot["run"],
                "approval_card": snapshot["approval_card"],
                "approval": snapshot["approval"],
                "recommendation": snapshot["recommendation"],
                "policy_citations": snapshot["policy_citations"],
                "draft": snapshot["draft"],
                "order": snapshot["order"],
                "error": snapshot["error"],
                "latest_step_no": latest_step_no,
            }
        )
        return RunProjection(
            task_state=run.task_state,
            run_status=run.run_status,
            stop_reason=run.stop_reason,
            latest_step_no=latest_step_no,
            steps=projected_steps,
            snapshot=snapshot,
            fingerprint=fingerprint,
        )


def run_exists(session_factory: sessionmaker[Session], run_id: str) -> bool:
    with session_factory() as session:
        return session.get(Run, run_id) is not None


def format_sse(event: str, event_id: int, data: dict[str, Any]) -> str:
    payload = canonical_json(data)
    # JSON escapes newlines inside strings; the data line itself never contains raw line breaks.
    return f"id: {int(event_id)}\nevent: {event}\ndata: {payload}\n\n"


def _step_event(run_id: str, step: dict[str, Any]) -> str:
    step_no = int(step["step_no"])
    return format_sse(
        "step",
        step_no,
        {"event_id": step_no, "type": "step", "run_id": run_id, "step": step},
    )


def _snapshot_event(run_id: str, projection: RunProjection) -> str:
    event_id = projection.latest_step_no
    return format_sse(
        "snapshot",
        event_id,
        {
            "event_id": event_id,
            "type": "snapshot",
            "run_id": run_id,
            **projection.snapshot,
        },
    )


def _done_event(run_id: str, projection: RunProjection) -> str:
    event_id = projection.latest_step_no
    return format_sse(
        "done",
        event_id,
        {
            "event_id": event_id,
            "type": "done",
            "run_id": run_id,
            "task_state": projection.task_state,
            "run_status": projection.run_status,
            "stop_reason": projection.stop_reason,
        },
    )


async def run_event_stream(
    *,
    session_factory: sessionmaker[Session],
    run_id: str,
    last_event_id: int,
    poll_interval: float,
    heartbeat_interval: float,
    max_stream_seconds: float,
    monotonic: Callable[[], float] = time.monotonic,
) -> AsyncGenerator[str, None]:
    started = monotonic()
    cursor = max(0, last_event_id)
    last_emit = started

    projection = load_projection(session_factory, run_id, cursor)
    if projection is None:
        return
    for step in projection.steps:
        step_no = int(step["step_no"])
        yield _step_event(run_id, step)
        cursor = max(cursor, step_no)
        last_emit = monotonic()
    yield _snapshot_event(run_id, projection)
    last_emit = monotonic()
    last_fingerprint = projection.fingerprint
    if _is_stable_projection(projection):
        yield _done_event(run_id, projection)
        return

    while True:
        elapsed = monotonic() - started
        remaining = max_stream_seconds - elapsed
        if remaining <= 0:
            return
        await asyncio.sleep(max(0.001, min(poll_interval, remaining)))
        if monotonic() - started >= max_stream_seconds:
            return
        projection = load_projection(session_factory, run_id, cursor)
        if projection is None:
            return
        for step in projection.steps:
            step_no = int(step["step_no"])
            yield _step_event(run_id, step)
            cursor = max(cursor, step_no)
            last_emit = monotonic()
        if projection.fingerprint != last_fingerprint:
            yield _snapshot_event(run_id, projection)
            last_fingerprint = projection.fingerprint
            last_emit = monotonic()
        if _is_stable_projection(projection):
            yield _done_event(run_id, projection)
            return
        if monotonic() - last_emit >= heartbeat_interval:
            yield ": keep-alive\n\n"
            last_emit = monotonic()
