from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

LEDGER_STATUSES = frozenset({"ok", "error", "budget_denied"})


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class CallBudget:
    """Explicit per-run call budget checked against the usage ledger."""

    max_calls: int | None = None
    max_tokens: int | None = None
    max_cost_cny: float | None = None

    def __post_init__(self) -> None:
        for field_name in ("max_calls", "max_tokens"):
            value = getattr(self, field_name)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value < 0
            ):
                raise ValueError(f"{field_name} must be a non-negative integer or None")
        cost = self.max_cost_cny
        if cost is not None:
            if (
                isinstance(cost, bool)
                or not isinstance(cost, (int, float))
                or not math.isfinite(float(cost))
                or float(cost) < 0
            ):
                raise ValueError("max_cost_cny must be a non-negative finite number or None")
            object.__setattr__(self, "max_cost_cny", float(cost))


@dataclass(frozen=True)
class CallContext:
    """Per-call metadata + optional explicit budget and attempt override."""

    run_id: str | None = None
    request_id: str | None = None
    actor: str = "unknown"
    purpose: str = ""
    read_only: bool = True
    max_attempts: int | None = None
    budget: CallBudget | None = None

    def __post_init__(self) -> None:
        if self.run_id is not None and not isinstance(self.run_id, str):
            raise ValueError("run_id must be a string or None")
        if self.request_id is not None and not isinstance(self.request_id, str):
            raise ValueError("request_id must be a string or None")
        if not isinstance(self.actor, str) or not isinstance(self.purpose, str):
            raise ValueError("actor and purpose must be strings")
        if not isinstance(self.read_only, bool):
            raise ValueError("read_only must be a boolean")
        if self.max_attempts is not None:
            if (
                isinstance(self.max_attempts, bool)
                or not isinstance(self.max_attempts, int)
                or not 1 <= self.max_attempts <= 6
            ):
                raise ValueError("max_attempts must be an integer between 1 and 6")
        if self.budget is not None and not isinstance(self.budget, CallBudget):
            raise ValueError("budget must be a CallBudget instance or None")


@dataclass(frozen=True)
class UsageLedgerEntry:
    """Safe usage metadata row; never stores prompt/response text, raw errors or keys."""

    call_id: str
    run_id: str | None = None
    request_id: str | None = None
    actor: str = "unknown"
    tier: str = "fast"
    purpose: str = ""
    provider: str = "unknown"
    requested_model: str = "deepseek-flash"
    requested_thinking: str = "disabled"
    response_model: str | None = None
    thinking: str | None = None
    status: str = "ok"
    error_type: str | None = None
    retryable: bool = False
    attempts: int = 1
    retries: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_cny: float | None = None
    latency_ms: int = 0
    created_at: str = field(default_factory=_utc_now_iso)
    read_only: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.call_id, str) or not self.call_id.strip():
            raise ValueError("call_id must be a non-empty string")
        if self.status not in LEDGER_STATUSES:
            raise ValueError(f"invalid usage ledger status: {self.status!r}")
        if self.tier not in {"fast", "strong"}:
            raise ValueError(f"invalid usage ledger tier: {self.tier!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "call_id": self.call_id,
            "run_id": self.run_id,
            "request_id": self.request_id,
            "actor": self.actor,
            "tier": self.tier,
            "purpose": self.purpose,
            "provider": self.provider,
            "requested_model": self.requested_model,
            "requested_thinking": self.requested_thinking,
            "response_model": self.response_model,
            "thinking": self.thinking,
            "status": self.status,
            "error_type": self.error_type,
            "retryable": self.retryable,
            "attempts": self.attempts,
            "retries": self.retries,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "estimated_cost_cny": self.estimated_cost_cny,
            "latency_ms": self.latency_ms,
            "created_at": self.created_at,
            "read_only": self.read_only,
        }


class LedgerTotals(dict[str, Any]):
    """Safe run aggregate; supports both mapping and attribute access."""

    def __init__(
        self,
        *,
        calls: int = 0,
        total_tokens: int = 0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cost_cny: float = 0.0,
        cost_unknown_calls: int = 0,
    ) -> None:
        super().__init__(
            calls=int(calls),
            total_tokens=int(total_tokens),
            prompt_tokens=int(prompt_tokens),
            completion_tokens=int(completion_tokens),
            cost_cny=float(cost_cny),
            cost_unknown_calls=int(cost_unknown_calls),
        )

    @property
    def calls(self) -> int:
        return int(self["calls"])

    @property
    def total_tokens(self) -> int:
        return int(self["total_tokens"])

    @property
    def prompt_tokens(self) -> int:
        return int(self["prompt_tokens"])

    @property
    def completion_tokens(self) -> int:
        return int(self["completion_tokens"])

    @property
    def cost_cny(self) -> float:
        return float(self["cost_cny"])

    @property
    def cost_unknown_calls(self) -> int:
        return int(self["cost_unknown_calls"])
