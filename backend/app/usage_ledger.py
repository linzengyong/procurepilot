from __future__ import annotations

from sqlalchemy import case, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.models import LlmUsageLedger
from backend.gateway.ledger import UsageLedgerError
from backend.gateway.types import LedgerTotals, UsageLedgerEntry


class SqlAlchemyUsageLedger:
    """SQLAlchemy-backed safe usage ledger for SQLite tests and MySQL production."""

    def __init__(
        self,
        engine: Engine | None = None,
        *,
        session_factory: sessionmaker[Session] | None = None,
    ) -> None:
        if engine is None and session_factory is None:
            raise ValueError("SqlAlchemyUsageLedger requires engine or session_factory")
        self._engine = engine
        self._session_factory: sessionmaker[Session] = (
            session_factory if session_factory is not None else sessionmaker(bind=engine)
        )

    def record(self, entry: UsageLedgerEntry) -> None:
        if not isinstance(entry, UsageLedgerEntry):
            raise UsageLedgerError("usage ledger entry is invalid")
        try:
            with self._session_factory() as session:
                session.add(LlmUsageLedger(**entry.to_dict()))
                session.commit()
        except Exception:
            raise UsageLedgerError("failed to record model usage ledger") from None

    def totals_for_run(self, run_id: str) -> LedgerTotals:
        try:
            with self._session_factory() as session:
                row = session.execute(
                    select(
                        func.count(LlmUsageLedger.id),
                        func.coalesce(func.sum(LlmUsageLedger.total_tokens), 0),
                        func.coalesce(func.sum(LlmUsageLedger.prompt_tokens), 0),
                        func.coalesce(func.sum(LlmUsageLedger.completion_tokens), 0),
                        func.coalesce(func.sum(LlmUsageLedger.estimated_cost_cny), 0.0),
                        func.coalesce(
                            func.sum(
                                case(
                                    (
                                        (LlmUsageLedger.estimated_cost_cny.is_(None))
                                        & (LlmUsageLedger.status != "budget_denied"),
                                        1,
                                    ),
                                    else_=0,
                                )
                            ),
                            0,
                        ),
                    ).where(LlmUsageLedger.run_id == run_id)
                ).one()
        except Exception:
            raise UsageLedgerError("failed to read model usage ledger") from None
        return LedgerTotals(
            calls=int(row[0] or 0),
            total_tokens=int(row[1] or 0),
            prompt_tokens=int(row[2] or 0),
            completion_tokens=int(row[3] or 0),
            cost_cny=float(row[4] or 0.0),
            cost_unknown_calls=int(row[5] or 0),
        )

    def list_for_run(self, run_id: str) -> list[UsageLedgerEntry]:
        try:
            with self._session_factory() as session:
                rows = session.scalars(
                    select(LlmUsageLedger)
                    .where(LlmUsageLedger.run_id == run_id)
                    .order_by(LlmUsageLedger.id.asc())
                ).all()
        except Exception:
            raise UsageLedgerError("failed to read model usage ledger") from None
        return [
            UsageLedgerEntry(
                call_id=row.call_id,
                run_id=row.run_id,
                request_id=row.request_id,
                actor=row.actor,
                tier=row.tier,
                purpose=row.purpose,
                provider=row.provider,
                requested_model=row.requested_model,
                requested_thinking=row.requested_thinking,
                response_model=row.response_model,
                thinking=row.thinking,
                status=row.status,
                error_type=row.error_type,
                retryable=bool(row.retryable),
                attempts=int(row.attempts),
                retries=int(row.retries),
                prompt_tokens=int(row.prompt_tokens),
                completion_tokens=int(row.completion_tokens),
                total_tokens=int(row.total_tokens),
                estimated_cost_cny=(
                    float(row.estimated_cost_cny)
                    if row.estimated_cost_cny is not None
                    else None
                ),
                latency_ms=int(row.latency_ms),
                created_at=row.created_at,
                read_only=bool(row.read_only),
            )
            for row in rows
        ]
