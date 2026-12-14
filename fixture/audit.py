from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from fixture.canonical import canonical_json, now_iso, sha256_hex
from fixture.db import write_guard
from fixture.models import AuditEvent, AuditLock

GENESIS_HASH = "0" * 64


def _audit_payload(
    *,
    ts: str,
    event_type: str,
    order_id: str | None,
    idempotency_key: str | None,
    payload_hash: str | None,
    quote_version: int | None,
    actor: str,
    details: dict[str, Any],
) -> dict[str, Any]:
    return {
        "ts": ts,
        "event_type": event_type,
        "order_id": order_id,
        "idempotency_key": idempotency_key,
        "payload_hash": payload_hash,
        "quote_version": quote_version,
        "actor": actor,
        "details": details,
    }


def compute_audit_hash(prev_hash: str, payload: dict[str, Any]) -> str:
    return sha256_hex(prev_hash + canonical_json(payload))


def append_audit(
    session: Session,
    *,
    event_type: str,
    actor: str = "fixture",
    order_id: str | None = None,
    idempotency_key: str | None = None,
    payload_hash: str | None = None,
    quote_version: int | None = None,
    details: dict[str, Any] | None = None,
    ts: str | None = None,
) -> AuditEvent:
    bind = session.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"
    if not is_sqlite:
        lock_stmt = select(AuditLock).where(AuditLock.id == 1).with_for_update()
        lock_row = session.execute(lock_stmt).scalar_one_or_none()
        if lock_row is None:
            lock_row = AuditLock(id=1, updated_at=now_iso())
            session.add(lock_row)
            session.flush()

    last_stmt = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(1)
    if not is_sqlite:
        # Locking read (current read) so a transaction that waited on audit_lock sees
        # the previous writer's committed audit row under REPEATABLE READ.
        last_stmt = last_stmt.with_for_update()
    last = session.execute(last_stmt).scalar_one_or_none()
    prev_hash = last.hash if last is not None else GENESIS_HASH

    ts_value = ts or now_iso()
    details_obj = details or {}
    details_json = canonical_json(details_obj)
    normalized_details = json.loads(details_json)
    payload = _audit_payload(
        ts=ts_value,
        event_type=event_type,
        order_id=order_id,
        idempotency_key=idempotency_key,
        payload_hash=payload_hash,
        quote_version=quote_version,
        actor=actor,
        details=normalized_details,
    )
    hash_value = compute_audit_hash(prev_hash, payload)
    row = AuditEvent(
        ts=ts_value,
        event_type=event_type,
        order_id=order_id,
        idempotency_key=idempotency_key,
        payload_hash=payload_hash,
        quote_version=quote_version,
        actor=actor,
        details_json=details_json,
        prev_hash=prev_hash,
        hash=hash_value,
    )
    session.add(row)
    session.flush()
    return row


def record_event(
    engine: Engine,
    session_factory: sessionmaker[Session],
    *,
    event_type: str,
    actor: str = "fixture",
    order_id: str | None = None,
    idempotency_key: str | None = None,
    payload_hash: str | None = None,
    quote_version: int | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    with write_guard(engine), session_factory() as session:
        append_audit(
            session,
            event_type=event_type,
            actor=actor,
            order_id=order_id,
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            quote_version=quote_version,
            details=details,
        )
        session.commit()


def serialize_audit_event(row: AuditEvent) -> dict[str, Any]:
    try:
        details = json.loads(row.details_json)
    except json.JSONDecodeError:
        details = {"_raw": row.details_json}
    return {
        "id": row.id,
        "ts": row.ts,
        "event_type": row.event_type,
        "order_id": row.order_id,
        "idempotency_key": row.idempotency_key,
        "payload_hash": row.payload_hash,
        "quote_version": row.quote_version,
        "actor": row.actor,
        "details": details,
        "prev_hash": row.prev_hash,
        "hash": row.hash,
    }


def list_audit_events(
    session: Session,
    *,
    order_id: str | None = None,
    idempotency_key: str | None = None,
    event_type: str | None = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    stmt = select(AuditEvent).order_by(AuditEvent.id.asc())
    if order_id is not None:
        stmt = stmt.where(AuditEvent.order_id == order_id)
    if idempotency_key is not None:
        stmt = stmt.where(AuditEvent.idempotency_key == idempotency_key)
    if event_type is not None:
        stmt = stmt.where(AuditEvent.event_type == event_type)
    stmt = stmt.limit(max(1, min(limit, 5000)))
    rows = session.scalars(stmt).all()
    return [serialize_audit_event(row) for row in rows]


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
            ts=row.ts,
            event_type=row.event_type,
            order_id=row.order_id,
            idempotency_key=row.idempotency_key,
            payload_hash=row.payload_hash,
            quote_version=row.quote_version,
            actor=row.actor,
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
