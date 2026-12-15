from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class BudgetLimits(BaseModel):
    """Per-window effective limits (server caps, optionally lowered by the request)."""

    model_config = ConfigDict(extra="forbid")

    max_steps: int = Field(ge=1)
    max_tokens: int = Field(ge=1)
    max_tool_calls: int = Field(ge=1)
    max_seconds: float = Field(gt=0)
    max_cost_cny: float = Field(default=0.0, ge=0)


class BudgetUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    steps: int = 0
    tool_calls: int = 0
    model_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_cny: float | None = None
    elapsed_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()


class BudgetCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: bool
    reason: str | None = None
    limit: int | float | None = None
    observed: int | float | None = None


class BudgetExceeded(Exception):
    def __init__(self, reason: str, *, limit: int | float | None = None, observed: int | float | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.limit = limit
        self.observed = observed


def empty_usage() -> BudgetUsage:
    return BudgetUsage()


def usage_from_dict(value: dict[str, Any] | None) -> BudgetUsage:
    if not isinstance(value, dict):
        return BudgetUsage()
    try:
        return BudgetUsage.model_validate(value)
    except Exception:
        return BudgetUsage()


def limits_from_dict(value: dict[str, Any] | None) -> BudgetLimits | None:
    if not isinstance(value, dict):
        return None
    try:
        return BudgetLimits.model_validate(value)
    except Exception:
        return None


def check_budget(
    window: BudgetUsage,
    limits: BudgetLimits,
    *,
    needed_steps: int = 1,
    needed_tool_calls: int = 0,
    elapsed_now: float | None = None,
) -> BudgetCheck:
    elapsed = max(window.elapsed_seconds, float(elapsed_now or 0.0))
    if window.steps + needed_steps > limits.max_steps:
        return BudgetCheck(
            allowed=False,
            reason="max_steps",
            limit=limits.max_steps,
            observed=window.steps + needed_steps,
        )
    if window.tool_calls + needed_tool_calls > limits.max_tool_calls:
        return BudgetCheck(
            allowed=False,
            reason="max_tool_calls",
            limit=limits.max_tool_calls,
            observed=window.tool_calls + needed_tool_calls,
        )
    if window.total_tokens >= limits.max_tokens:
        return BudgetCheck(
            allowed=False,
            reason="max_tokens",
            limit=limits.max_tokens,
            observed=window.total_tokens,
        )
    if elapsed >= limits.max_seconds:
        return BudgetCheck(
            allowed=False,
            reason="max_seconds",
            limit=limits.max_seconds,
            observed=round(elapsed, 6),
        )
    if (
        limits.max_cost_cny > 0
        and window.estimated_cost_cny is not None
        and window.estimated_cost_cny >= limits.max_cost_cny
    ):
        return BudgetCheck(
            allowed=False,
            reason="max_cost_cny",
            limit=limits.max_cost_cny,
            observed=window.estimated_cost_cny,
        )
    return BudgetCheck(allowed=True)


def increment_step(usage: BudgetUsage) -> BudgetUsage:
    return usage.model_copy(update={"steps": usage.steps + 1})


def increment_tool_calls(usage: BudgetUsage, count: int = 1) -> BudgetUsage:
    return usage.model_copy(update={"tool_calls": usage.tool_calls + count})


def add_elapsed(usage: BudgetUsage, delta_seconds: float) -> BudgetUsage:
    delta = max(0.0, float(delta_seconds))
    return usage.model_copy(update={"elapsed_seconds": round(usage.elapsed_seconds + delta, 6)})


def add_model_usage(
    usage: BudgetUsage,
    *,
    prompt_tokens: int,
    completion_tokens: int,
    total_tokens: int,
    estimated_cost_cny: float | None = None,
) -> BudgetUsage:
    prompt = max(0, int(prompt_tokens))
    completion = max(0, int(completion_tokens))
    total = max(0, int(total_tokens)) if total_tokens else prompt + completion
    current_cost = usage.estimated_cost_cny
    if estimated_cost_cny is None:
        merged_cost = current_cost
    else:
        merged_cost = round((current_cost or 0.0) + float(estimated_cost_cny), 8)
    return usage.model_copy(
        update={
            "model_calls": usage.model_calls + 1,
            "prompt_tokens": usage.prompt_tokens + prompt,
            "completion_tokens": usage.completion_tokens + completion,
            "total_tokens": usage.total_tokens + total,
            "estimated_cost_cny": merged_cost,
        }
    )


def audit_usage(usage: BudgetUsage | dict[str, Any]) -> dict[str, Any]:
    """Usage keys safe for audit details (audit rejects unknown *token* keys)."""
    parsed = usage if isinstance(usage, BudgetUsage) else usage_from_dict(usage)
    return {
        "steps": parsed.steps,
        "tool_calls": parsed.tool_calls,
        "model_calls": parsed.model_calls,
        "total_tokens": parsed.total_tokens,
        "estimated_cost_cny": parsed.estimated_cost_cny,
        "elapsed_seconds": parsed.elapsed_seconds,
    }
