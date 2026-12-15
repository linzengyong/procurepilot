from __future__ import annotations

import json
import threading

import pytest
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from backend.agent.canonical import canonical_json, sha256_hex
from backend.app.audit import (
    GENESIS_HASH,
    append_audit,
    compute_audit_hash,
    record_event,
    verify_audit_chain,
)
from backend.app.db import create_db_engine, create_session_factory
from backend.app.models import AuditEvent, Base


def _sqlite_engine() -> tuple[Engine, sessionmaker[Session]]:
    engine = create_db_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine, create_session_factory(engine)


def test_audit_chain_hash_formula_and_genesis() -> None:
    engine, session_factory = _sqlite_engine()
    with session_factory() as session:
        first = append_audit(
            session,
            run_id="run_1",
            event_type="run_created",
            actor="demo:employee",
            details={"merchant_id": "northshop"},
        )
        second = append_audit(
            session,
            run_id="run_1",
            event_type="approval_requested",
            actor="demo:employee",
            payload_hash="b" * 64,
            details={"amount": "3299.00"},
        )
        session.commit()

        assert first.prev_hash == GENESIS_HASH
        payload = {
            "created_at": first.created_at,
            "run_id": first.run_id,
            "event_type": first.event_type,
            "actor": first.actor,
            "payload_hash": first.payload_hash,
            "details": json.loads(first.details_json),
        }
        assert first.hash == sha256_hex(GENESIS_HASH + canonical_json(payload))
        assert first.hash == compute_audit_hash(GENESIS_HASH, payload)
        assert second.prev_hash == first.hash
        assert verify_audit_chain(session) == {"valid": True, "count": 2}


def test_audit_chain_detects_tampering_and_deletion() -> None:
    engine, session_factory = _sqlite_engine()
    with session_factory() as session:
        for index in range(3):
            append_audit(
                session,
                run_id="run_1",
                event_type=f"event_{index}",
                actor="scripted_agent",
                details={"index": index},
            )
        session.commit()
        rows = session.scalars(select(AuditEvent).order_by(AuditEvent.id.asc())).all()
        middle_id = rows[1].id

        session.execute(
            update(AuditEvent).where(AuditEvent.id == middle_id).values(actor="tampered")
        )
        session.commit()
        result = verify_audit_chain(session)
        assert result["valid"] is False
        assert result["broken_at"] == middle_id
        assert result["reason"] == "hash does not match recomputed chain hash"

        session.execute(
            update(AuditEvent).where(AuditEvent.id == middle_id).values(actor="scripted_agent")
        )
        session.commit()
        assert verify_audit_chain(session)["valid"] is True

        session.execute(delete(AuditEvent).where(AuditEvent.id == middle_id))
        session.commit()
        result = verify_audit_chain(session)
        assert result["valid"] is False
        assert result["reason"] == "prev_hash does not match previous row hash"


def test_audit_append_rejects_secret_material_keys() -> None:
    engine, session_factory = _sqlite_engine()
    with session_factory() as session:
        with pytest.raises(ValueError):
            append_audit(
                session,
                run_id="run_1",
                event_type="approval_approved",
                actor="demo:manager",
                details={"approval_token": "should-never-be-logged"},
            )
        with pytest.raises(ValueError):
            append_audit(
                session,
                run_id="run_1",
                event_type="approval_approved",
                actor="demo:manager",
                details={"nested": {"signing_secret": "nope"}},  # pragma: allowlist secret
            )
        row = append_audit(
            session,
            run_id="run_1",
            event_type="approval_approved",
            actor="demo:manager",
            details={"jti": "jti_123", "approval_id": "apr_123"},
        )
        session.commit()
        assert "jti_123" in row.details_json
        assert verify_audit_chain(session)["valid"] is True


def test_audit_record_event_serializes_concurrent_sqlite_writes() -> None:
    engine, session_factory = _sqlite_engine()
    errors: list[Exception] = []

    def _writer(index: int) -> None:
        try:
            record_event(
                engine,
                session_factory,
                run_id=f"run_{index}",
                event_type="run_created",
                actor="demo:employee",
                details={"index": index},
            )
        except Exception as exc:  # pragma: no cover - failure path assertion
            errors.append(exc)

    threads = [threading.Thread(target=_writer, args=(index,)) for index in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    with session_factory() as session:
        result = verify_audit_chain(session)
        assert result == {"valid": True, "count": 6}
