from __future__ import annotations

from enum import StrEnum
from typing import Any

__all__ = [
    "ALLOWED_TRANSITIONS",
    "InvalidStateTransition",
    "RunStatus",
    "TaskState",
    "run_status_for",
    "validate_transition",
]


class TaskState(StrEnum):
    PLANNING = "planning"
    AWAITING_USER_CONFIRMATION = "awaiting_user_confirmation"
    AWAITING_APPROVAL = "awaiting_approval"
    EXECUTING = "executing"
    UNKNOWN = "unknown"
    RECONCILING = "reconciling"
    AWAITING_PAYMENT = "awaiting_payment"
    COMPLETED = "completed"
    REJECTED = "rejected"
    FAILED = "failed"
    PAUSED_BUDGET = "paused_budget"
    CANCELLED = "cancelled"


class RunStatus(StrEnum):
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


# Mirrors ADR 0003 with one documented security-contract exception:
# `executing/reconciling -> awaiting_user_confirmation` (guarded by
# quote_revalidation_failed) is required by security-contract §3/§8 when
# post-approval price/quote changes, including same-key retry after reconcile.
ALLOWED_TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    TaskState.PLANNING: frozenset(
        {
            TaskState.AWAITING_USER_CONFIRMATION,
            TaskState.FAILED,
            TaskState.PAUSED_BUDGET,
        }
    ),
    TaskState.AWAITING_USER_CONFIRMATION: frozenset(
        {
            TaskState.AWAITING_APPROVAL,
            TaskState.CANCELLED,
            TaskState.FAILED,
        }
    ),
    TaskState.AWAITING_APPROVAL: frozenset(
        {
            TaskState.EXECUTING,
            TaskState.REJECTED,
            TaskState.CANCELLED,
        }
    ),
    TaskState.EXECUTING: frozenset(
        {
            TaskState.UNKNOWN,
            TaskState.AWAITING_PAYMENT,
            TaskState.COMPLETED,
            TaskState.FAILED,
            TaskState.AWAITING_USER_CONFIRMATION,
        }
    ),
    TaskState.UNKNOWN: frozenset({TaskState.RECONCILING}),
    TaskState.RECONCILING: frozenset(
        {
            TaskState.AWAITING_PAYMENT,
            TaskState.COMPLETED,
            TaskState.FAILED,
            TaskState.AWAITING_USER_CONFIRMATION,
        }
    ),
    TaskState.AWAITING_PAYMENT: frozenset({TaskState.COMPLETED}),
    TaskState.COMPLETED: frozenset(),
    TaskState.REJECTED: frozenset({TaskState.PLANNING, TaskState.CANCELLED}),
    TaskState.FAILED: frozenset(),
    TaskState.PAUSED_BUDGET: frozenset(
        {
            TaskState.PLANNING,
            TaskState.AWAITING_APPROVAL,
            TaskState.RECONCILING,
        }
    ),
    TaskState.CANCELLED: frozenset(),
}


class InvalidStateTransition(Exception):
    def __init__(
        self,
        *,
        from_state: TaskState,
        to_state: TaskState,
        message: str,
        code: str = "transition_not_allowed",
        error_type: str = "invalid_state_transition",
    ) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.code = code
        self.from_state = from_state
        self.to_state = to_state
        self.message = message

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_type": self.error_type,
            "code": self.code,
            "message": self.message,
            "from_state": self.from_state.value,
            "to_state": self.to_state.value,
            "retryable": False,
        }


_RUN_STATUS_BY_TASK_STATE: dict[TaskState, RunStatus] = {
    TaskState.PLANNING: RunStatus.RUNNING,
    TaskState.AWAITING_USER_CONFIRMATION: RunStatus.PAUSED,
    TaskState.AWAITING_APPROVAL: RunStatus.PAUSED,
    TaskState.EXECUTING: RunStatus.RUNNING,
    TaskState.UNKNOWN: RunStatus.PAUSED,
    TaskState.RECONCILING: RunStatus.RUNNING,
    TaskState.AWAITING_PAYMENT: RunStatus.PAUSED,
    TaskState.COMPLETED: RunStatus.COMPLETED,
    TaskState.REJECTED: RunStatus.FAILED,
    TaskState.FAILED: RunStatus.FAILED,
    TaskState.PAUSED_BUDGET: RunStatus.PAUSED,
    TaskState.CANCELLED: RunStatus.CANCELLED,
}


def run_status_for(task_state: TaskState | str) -> RunStatus:
    """Map business TaskState to API/SSE RunStatus (see module docstring/handoff)."""
    try:
        state = task_state if isinstance(task_state, TaskState) else TaskState(task_state)
    except ValueError as exc:
        raise InvalidStateTransition(
            from_state=TaskState.PLANNING,
            to_state=TaskState.PLANNING,
            message=f"unknown task_state: {task_state}",
            code="unknown_task_state",
        ) from exc
    return _RUN_STATUS_BY_TASK_STATE[state]


def _coerce_state(value: TaskState | str, *, field: str) -> TaskState:
    if isinstance(value, TaskState):
        return value
    try:
        return TaskState(value)
    except ValueError as exc:
        raise InvalidStateTransition(
            from_state=TaskState.PLANNING,
            to_state=TaskState.PLANNING,
            message=f"{field} has unknown value: {value}",
            code="unknown_task_state",
        ) from exc


def validate_transition(
    from_state: TaskState | str,
    to_state: TaskState | str,
    *,
    approval_granted: bool = False,
    external_confirmed: bool = False,
    quote_revalidation_failed: bool = False,
) -> None:
    source = _coerce_state(from_state, field="from_state")
    target = _coerce_state(to_state, field="to_state")
    if target not in ALLOWED_TRANSITIONS[source]:
        if source is TaskState.UNKNOWN and target is TaskState.EXECUTING:
            message = "unknown cannot return directly to executing; reconcile before any retry"
        else:
            message = f"transition {source.value} -> {target.value} is not allowed"
        raise InvalidStateTransition(
            from_state=source,
            to_state=target,
            message=message,
            code="transition_not_allowed",
        )
    if source is TaskState.AWAITING_APPROVAL and target is TaskState.EXECUTING:
        if not approval_granted:
            raise InvalidStateTransition(
                from_state=source,
                to_state=target,
                message="awaiting_approval -> executing requires an approved approval token",
                code="approval_required",
            )
    if target is TaskState.COMPLETED and not external_confirmed:
        raise InvalidStateTransition(
            from_state=source,
            to_state=target,
            message="completed requires a verified order or explicit external confirmation",
            code="external_confirmation_required",
        )
    if (
        source in {TaskState.EXECUTING, TaskState.RECONCILING}
        and target is TaskState.AWAITING_USER_CONFIRMATION
        and not quote_revalidation_failed
    ):
        raise InvalidStateTransition(
            from_state=source,
            to_state=target,
            message=(
                f"{source.value} -> awaiting_user_confirmation is only allowed after "
                "post-approval quote revalidation fails"
            ),
            code="quote_revalidation_required",
        )
