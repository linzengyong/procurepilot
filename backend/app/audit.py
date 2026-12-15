from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.agent.canonical import canonical_json, now_iso, sha256_hex
from backend.app.db import write_guard
from backend.app.models import AuditEvent, AuditLock

GENESIS_HASH = "0" * 64
_SECRET_KEY_MARKERS = ("secret", "password", "authorization")
_BUDGET_TOKEN_KEYS = frozenset(
    {"max_tokens", "max_tokens_per_run", "tokens", "token_count", "input_tokens", "output_tokens", "total_tokens"}
)


def _assert_no_secret_material(value: Any, path: str = "details") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            lowered = key_text.lower()
            forbidden = any(marker in lowered for marker in _SECRET_KEY_MARKERS)
            if "token" in lowered and lowered not in _BUDGET_TOKEN_KEYS:
                forbidden = True
            if forbidden:
                raise ValueError(
                    f"audit {path} must not contain secret material key: {key_text}"
                )
            _assert_no_secret_material(item, f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_no_secret_material(item, f"{path}[{index}]")


def _audit_payload(
    *,
    created_at: str,
    run_id: str,
    event_type: str,
    actor: str,
    payload_hash: str | None,
    details: dict[str, Any],
) -> dict[str, Any]:
    return {
        "created_at": created_at,
        "run_id": run_id,
        "event_type": event_type,
        "actor": actor,
        "payload_hash": payload_hash,
        "details": details,
    }


def compute_audit_hash(prev_hash: str, payload: dict[str, Any]) -> str:
    return sha256_hex(prev_hash + canonical_json(payload))


def append_audit(
    session: Session,
    *,
    run_id: str,
    event_type: str,
    actor: str,
    payload_hash: str | None = None,
    details: dict[str, Any] | None = None,
    created_at: str | None = None,
) -> AuditEvent:
    details_obj = details or {}
    _assert_no_secret_material(details_obj)
    bind = session.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"
    if not is_sqlite:
        lock_row = session.execute(
            select(AuditLock).where(AuditLock.id == 1).with_for_update()
        ).scalar_one_or_none()
        if lock_row is None:
            lock_row = AuditLock(id=1, updated_at=now_iso())
            session.add(lock_row)
            session.flush()

    last_stmt = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(1)
    if not is_sqlite:
        # Locking read (current read) so a transaction that waited on audit_lock sees
        # the previous writer's committed row under REPEATABLE READ.
        last_stmt = last_stmt.with_for_update()
    last = session.execute(last_stmt).scalar_one_or_none()
    prev_hash = last.hash if last is not None else GENESIS_HASH

    created_value = created_at or now_iso()
    details_json = canonical_json(details_obj)
    normalized_details = json.loads(details_json)
    payload = _audit_payload(
        created_at=created_value,
        run_id=run_id,
        event_type=event_type,
        actor=actor,
        payload_hash=payload_hash,
        details=normalized_details,
    )
    hash_value = compute_audit_hash(prev_hash, payload)
    row = AuditEvent(
        run_id=run_id,
        event_type=event_type,
        actor=actor,
        payload_hash=payload_hash,
        details_json=details_json,
        prev_hash=prev_hash,
        hash=hash_value,
        created_at=created_value,
    )
    session.add(row)
    session.flush()
    return row


def record_event(
    engine: Engine,
    session_factory: sessionmaker[Session],
    *,
    run_id: str,
    event_type: str,
    actor: str,
    payload_hash: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    with write_guard(engine), session_factory() as session:
        append_audit(
            session,
            run_id=run_id,
            event_type=event_type,
            actor=actor,
            payload_hash=payload_hash,
            details=details,
        )
        session.commit()


def verify_audit_chain(session: Session) -> dict[str, Any]:
    rows = session.scalars(select(AuditEvent).order_by(AuditEvent.id.asc())).all()
    count = len(rows)
    prev_hash = GENESIS_HASH
    for row in rows:
        try:
            details = json.loads(row.details_json)
        except json.JSONDecodeError:
            return {
                "valid": False,
                "count": count,
                "broken_at": row.id,
                "reason": "details_json is not valid JSON",
            }
        payload = _audit_payload(
            created_at=row.created_at,
            run_id=row.run_id,
            event_type=row.event_type,
            actor=row.actor,
            payload_hash=row.payload_hash,
            details=details,
        )
        if row.prev_hash != prev_hash:
            return {
                "valid": False,
                "count": count,
                "broken_at": row.id,
                "reason": "prev_hash does not match previous row hash",
            }
        expected_hash = compute_audit_hash(prev_hash, payload)
        if row.hash != expected_hash:
            return {
                "valid": False,
                "count": count,
                "broken_at": row.id,
                "reason": "hash does not match recomputed chain hash",
            }
        prev_hash = row.hash
    return {"valid": True, "count": count}
