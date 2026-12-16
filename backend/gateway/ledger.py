from __future__ import annotations

import threading
from typing import Protocol

from backend.gateway.types import LedgerTotals, UsageLedgerEntry


class UsageLedgerError(RuntimeError):
    """Safe ledger persistence/read failure (never contains DB secrets)."""


class UsageLedger(Protocol):
    def record(self, entry: UsageLedgerEntry) -> None: ...

    def totals_for_run(self, run_id: str) -> LedgerTotals: ...

    def list_for_run(self, run_id: str) -> list[UsageLedgerEntry]: ...


class InMemoryUsageLedger:
    """Thread-safe in-memory ledger for unit tests and explicit injection."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._entries: list[UsageLedgerEntry] = []

    @property
    def entries(self) -> list[UsageLedgerEntry]:
        with self._lock:
            return list(self._entries)

    def record(self, entry: UsageLedgerEntry) -> None:
        if not isinstance(entry, UsageLedgerEntry):
            raise UsageLedgerError("usage ledger entry is invalid")
        with self._lock:
            self._entries.append(entry)

    def list_for_run(self, run_id: str) -> list[UsageLedgerEntry]:
        with self._lock:
            return [entry for entry in self._entries if entry.run_id == run_id]

    def totals_for_run(self, run_id: str) -> LedgerTotals:
        entries = self.list_for_run(run_id)
        prompt_tokens = sum(int(entry.prompt_tokens) for entry in entries)
        completion_tokens = sum(int(entry.completion_tokens) for entry in entries)
        total_tokens = sum(int(entry.total_tokens) for entry in entries)
        known_costs = [
            float(entry.estimated_cost_cny)
            for entry in entries
            if entry.estimated_cost_cny is not None
        ]
        unknown_calls = sum(
            1
            for entry in entries
            if entry.status != "budget_denied" and entry.estimated_cost_cny is None
        )
        return LedgerTotals(
            calls=len(entries),
            total_tokens=total_tokens,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_cny=round(sum(known_costs), 8) if known_costs else 0.0,
            cost_unknown_calls=unknown_calls,
        )
