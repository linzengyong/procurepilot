from __future__ import annotations

import pytest

from backend.agent.state_machine import (
    ALLOWED_TRANSITIONS,
    InvalidStateTransition,
    RunStatus,
    TaskState,
    run_status_for,
    validate_transition,
)


@pytest.mark.parametrize(
    ("from_state", "to_state", "kwargs"),
    [
        (TaskState.PLANNING, TaskState.AWAITING_USER_CONFIRMATION, {}),
        (TaskState.PLANNING, TaskState.FAILED, {}),
        (TaskState.PLANNING, TaskState.PAUSED_BUDGET, {}),
        (TaskState.AWAITING_USER_CONFIRMATION, TaskState.AWAITING_APPROVAL, {}),
        (TaskState.AWAITING_USER_CONFIRMATION, TaskState.CANCELLED, {}),
        (TaskState.AWAITING_USER_CONFIRMATION, TaskState.FAILED, {}),
        (TaskState.AWAITING_APPROVAL, TaskState.EXECUTING, {"approval_granted": True}),
        (TaskState.AWAITING_APPROVAL, TaskState.REJECTED, {}),
        (TaskState.AWAITING_APPROVAL, TaskState.CANCELLED, {}),
        (TaskState.EXECUTING, TaskState.UNKNOWN, {}),
        (TaskState.EXECUTING, TaskState.AWAITING_PAYMENT, {}),
        (TaskState.EXECUTING, TaskState.COMPLETED, {"external_confirmed": True}),
        (TaskState.EXECUTING, TaskState.FAILED, {}),
        (
            TaskState.EXECUTING,
            TaskState.AWAITING_USER_CONFIRMATION,
            {"quote_revalidation_failed": True},
        ),
        (TaskState.UNKNOWN, TaskState.RECONCILING, {}),
        (TaskState.RECONCILING, TaskState.AWAITING_PAYMENT, {}),
        (TaskState.RECONCILING, TaskState.COMPLETED, {"external_confirmed": True}),
        (TaskState.RECONCILING, TaskState.FAILED, {}),
        (
            TaskState.RECONCILING,
            TaskState.AWAITING_USER_CONFIRMATION,
            {"quote_revalidation_failed": True},
        ),
        (TaskState.AWAITING_PAYMENT, TaskState.COMPLETED, {"external_confirmed": True}),
        (TaskState.REJECTED, TaskState.PLANNING, {}),
        (TaskState.REJECTED, TaskState.CANCELLED, {}),
        (TaskState.PAUSED_BUDGET, TaskState.PLANNING, {}),
        (TaskState.PAUSED_BUDGET, TaskState.AWAITING_APPROVAL, {}),
        (TaskState.PAUSED_BUDGET, TaskState.RECONCILING, {}),
    ],
)
def test_state_machine_valid_transitions_allowed(
    from_state: TaskState, to_state: TaskState, kwargs: dict[str, bool]
) -> None:
    validate_transition(from_state, to_state, **kwargs)


def test_state_machine_unknown_cannot_return_directly_to_executing() -> None:
    with pytest.raises(InvalidStateTransition) as exc_info:
        validate_transition(TaskState.UNKNOWN, TaskState.EXECUTING)
    error = exc_info.value
    assert error.error_type == "invalid_state_transition"
    assert error.from_state == TaskState.UNKNOWN
    assert error.to_state == TaskState.EXECUTING
    assert "reconcil" in error.message.lower()
    payload = error.to_dict()
    assert payload["error_type"] == "invalid_state_transition"
    assert payload["from_state"] == "unknown"
    assert payload["to_state"] == "executing"


@pytest.mark.parametrize("target", [TaskState.AWAITING_PAYMENT, TaskState.COMPLETED, TaskState.EXECUTING])
def test_state_machine_rejected_cannot_execute_or_complete(target: TaskState) -> None:
    with pytest.raises(InvalidStateTransition):
        validate_transition(TaskState.REJECTED, target)


def test_state_machine_awaiting_approval_to_executing_requires_approval() -> None:
    with pytest.raises(InvalidStateTransition) as exc_info:
        validate_transition(TaskState.AWAITING_APPROVAL, TaskState.EXECUTING)
    assert exc_info.value.code == "approval_required"
    with pytest.raises(InvalidStateTransition):
        validate_transition(
            TaskState.AWAITING_APPROVAL,
            TaskState.EXECUTING,
            approval_granted=False,
        )
    validate_transition(TaskState.AWAITING_APPROVAL, TaskState.EXECUTING, approval_granted=True)


def test_state_machine_completed_requires_external_confirmation() -> None:
    with pytest.raises(InvalidStateTransition) as exc_info:
        validate_transition(TaskState.AWAITING_PAYMENT, TaskState.COMPLETED)
    assert exc_info.value.code == "external_confirmation_required"
    validate_transition(
        TaskState.AWAITING_PAYMENT,
        TaskState.COMPLETED,
        external_confirmed=True,
    )


def test_state_machine_executing_reconfirmation_requires_quote_revalidation_failure() -> None:
    for source in (TaskState.EXECUTING, TaskState.RECONCILING):
        with pytest.raises(InvalidStateTransition) as exc_info:
            validate_transition(source, TaskState.AWAITING_USER_CONFIRMATION)
        assert exc_info.value.code == "quote_revalidation_required"
        validate_transition(
            source,
            TaskState.AWAITING_USER_CONFIRMATION,
            quote_revalidation_failed=True,
        )
    with pytest.raises(InvalidStateTransition):
        validate_transition(TaskState.EXECUTING, TaskState.PLANNING)


@pytest.mark.parametrize(
    "terminal", [TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELLED]
)
def test_state_machine_terminal_states_have_no_transitions(terminal: TaskState) -> None:
    assert ALLOWED_TRANSITIONS[terminal] == frozenset()
    for target in TaskState:
        with pytest.raises(InvalidStateTransition) as exc_info:
            validate_transition(
                terminal,
                target,
                approval_granted=True,
                external_confirmed=True,
                quote_revalidation_failed=True,
            )
        assert exc_info.value.code == "transition_not_allowed"


def test_state_machine_expected_illegal_edges_rejected() -> None:
    illegal = [
        (TaskState.PLANNING, TaskState.EXECUTING),
        (TaskState.PLANNING, TaskState.AWAITING_APPROVAL),
        (TaskState.AWAITING_APPROVAL, TaskState.AWAITING_PAYMENT),
        (TaskState.AWAITING_PAYMENT, TaskState.EXECUTING),
        (TaskState.AWAITING_PAYMENT, TaskState.FAILED),
        (TaskState.REJECTED, TaskState.AWAITING_APPROVAL),
    ]
    for from_state, to_state in illegal:
        with pytest.raises(InvalidStateTransition):
            validate_transition(
                from_state,
                to_state,
                approval_granted=True,
                external_confirmed=True,
                quote_revalidation_failed=True,
            )


def test_state_machine_string_states_are_coerced_and_unknown_state_rejected() -> None:
    validate_transition("planning", "awaiting_user_confirmation")
    with pytest.raises(InvalidStateTransition):
        validate_transition("bogus", TaskState.PLANNING)


def test_state_machine_task_state_to_run_status_mapping_is_total() -> None:
    expected = {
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
    assert set(expected) == set(TaskState)
    for task_state, run_status in expected.items():
        assert run_status_for(task_state) == run_status
