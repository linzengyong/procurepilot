from __future__ import annotations

from collections import Counter
from typing import Any

from eval.schema import (
    ApprovalCardFieldIsCheck,
    ApprovalDecisionIsCheck,
    ApprovalPresentIsCheck,
    BackendAuditChainValidCheck,
    BackendAuditContainsCheck,
    BackendAuditCountIsCheck,
    BrowserBoundaryPassedCheck,
    BrowserSessionCountMinCheck,
    BudgetPauseReasonIsCheck,
    Check,
    CheckpointCountMinCheck,
    ErrorTypeIsCheck,
    FixtureAuditChainValidCheck,
    FixtureAuditContainsCheck,
    FixtureAuditCountIsCheck,
    HttpStatusIsCheck,
    RagAbstainedIsCheck,
    RagAnswerableIsCheck,
    RagCitationCountIsCheck,
    RagCitationIncludesCheck,
    RagCitationsAllVersionIsCheck,
    ReplayedIsCheck,
    ResumeCountIsCheck,
    RuntimePolicyCitationIncludesCheck,
    Scenario,
    StepExistsCheck,
    StopReasonIsCheck,
    TaskStateIsCheck,
)

Evidence = dict[str, Any]


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _action_outcome(evidence: Evidence, action_id: str) -> dict[str, Any]:
    actions = _as_dict(evidence.get("actions"))
    return _as_dict(actions.get(action_id))


def _run_info(evidence: Evidence) -> dict[str, Any]:
    return _as_dict(evidence.get("run"))


def _runtime_info(evidence: Evidence) -> dict[str, Any]:
    direct = evidence.get("runtime")
    if isinstance(direct, dict):
        return direct
    return _as_dict(_as_dict(evidence.get("evidence")).get("runtime"))


def _runtime_steps(evidence: Evidence) -> list[dict[str, Any]]:
    steps = _runtime_info(evidence).get("steps")
    if not isinstance(steps, list):
        return []
    return [_as_dict(step) for step in steps]


def _browser_sessions(evidence: Evidence) -> list[str]:
    runtime = _runtime_info(evidence)
    raw_sessions = runtime.get("browser_sessions")
    if isinstance(raw_sessions, list):
        return [
            session
            for session in (item for item in raw_sessions if isinstance(item, str))
            if session
        ]
    sessions: list[str] = []
    for step in _runtime_steps(evidence):
        node = step.get("node")
        action = step.get("action")
        if node != "observe" and action != "observe_fixture":
            continue
        session_id = step.get("browser_session_id")
        if not isinstance(session_id, str) or not session_id:
            payload = _as_dict(step.get("payload"))
            session_id = payload.get("browser_session_id")
        if isinstance(session_id, str) and session_id:
            sessions.append(session_id)
    return sessions


def _audit_section(evidence: Evidence, key: str) -> dict[str, Any]:
    return _as_dict(evidence.get(key))


def _audit_items(evidence: Evidence, key: str) -> list[dict[str, Any]]:
    items = _audit_section(evidence, key).get("items")
    if not isinstance(items, list):
        return []
    return [_as_dict(item) for item in items]


def _event_types(items: list[dict[str, Any]]) -> list[str]:
    return [str(item.get("event_type", "")) for item in items]


def _ids_for_event(items: list[dict[str, Any]], event_type: str) -> list[Any]:
    return [
        item.get("id")
        for item in items
        if item.get("event_type") == event_type
    ]


def _check_result(
    check_type: str,
    *,
    passed: bool,
    expected: Any,
    actual: Any,
    action: str | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "type": check_type,
        "passed": bool(passed),
        "expected": expected,
        "actual": actual,
    }
    if action is not None:
        result["action"] = action
    return result


def evaluate_check(check: Check, evidence: Evidence) -> dict[str, Any]:
    if isinstance(check, HttpStatusIsCheck):
        outcome = _action_outcome(evidence, check.action)
        actual = outcome.get("status_code")
        return _check_result(
            check.type,
            passed=actual == check.expected,
            expected=check.expected,
            actual=actual,
            action=check.action,
        )

    if isinstance(check, ErrorTypeIsCheck):
        outcome = _action_outcome(evidence, check.action)
        body = _as_dict(outcome.get("body"))
        error = _as_dict(body.get("error"))
        actual = error.get("error_type")
        return _check_result(
            check.type,
            passed=actual == check.expected,
            expected=check.expected,
            actual=actual,
            action=check.action,
        )

    if isinstance(check, ReplayedIsCheck):
        outcome = _action_outcome(evidence, check.action)
        body = _as_dict(outcome.get("body"))
        actual = body.get("replayed")
        passed = isinstance(actual, bool) and actual == check.expected
        return _check_result(
            check.type,
            passed=passed,
            expected=check.expected,
            actual=actual,
            action=check.action,
        )

    if isinstance(check, TaskStateIsCheck):
        actual = _run_info(evidence).get("task_state")
        return _check_result(
            check.type, passed=actual == check.expected, expected=check.expected, actual=actual
        )

    if isinstance(check, ApprovalDecisionIsCheck):
        actual = _run_info(evidence).get("approval_decision")
        return _check_result(
            check.type, passed=actual == check.expected, expected=check.expected, actual=actual
        )

    if isinstance(check, StopReasonIsCheck):
        actual = _run_info(evidence).get("stop_reason")
        return _check_result(
            check.type, passed=actual == check.expected, expected=check.expected, actual=actual
        )

    if isinstance(check, FixtureAuditCountIsCheck):
        items = _audit_items(evidence, "fixture_audit")
        actual = sum(1 for item in items if item.get("event_type") == check.event_type)
        return _check_result(
            check.type,
            passed=actual == check.expected,
            expected=check.expected,
            actual=actual,
        )

    if isinstance(check, FixtureAuditContainsCheck):
        items = _audit_items(evidence, "fixture_audit")
        actual = any(item.get("event_type") == check.event_type for item in items)
        return _check_result(
            check.type, passed=actual is True, expected=True, actual=actual
        )

    if isinstance(check, BackendAuditCountIsCheck):
        items = _audit_items(evidence, "backend_audit")
        actual = sum(1 for item in items if item.get("event_type") == check.event_type)
        return _check_result(
            check.type,
            passed=actual == check.expected,
            expected=check.expected,
            actual=actual,
        )

    if isinstance(check, BackendAuditContainsCheck):
        items = _audit_items(evidence, "backend_audit")
        actual = any(item.get("event_type") == check.event_type for item in items)
        return _check_result(
            check.type, passed=actual is True, expected=True, actual=actual
        )

    if isinstance(check, FixtureAuditChainValidCheck):
        chain = _as_dict(_audit_section(evidence, "fixture_audit").get("chain"))
        actual = chain.get("valid")
        return _check_result(
            check.type, passed=actual is True, expected=True, actual=actual
        )

    if isinstance(check, BackendAuditChainValidCheck):
        chain = _as_dict(_audit_section(evidence, "backend_audit").get("chain"))
        actual = chain.get("valid")
        return _check_result(
            check.type, passed=actual is True, expected=True, actual=actual
        )

    if isinstance(check, StepExistsCheck):
        count = sum(
            1
            for step in _runtime_steps(evidence)
            if step.get("node") == check.node
            and step.get("action") == check.action
            and (check.status is None or step.get("status") == check.status)
        )
        return _check_result(
            check.type,
            passed=count >= check.min_count,
            expected=check.min_count,
            actual=count,
        )

    if isinstance(check, BrowserSessionCountMinCheck):
        actual_sessions = len(set(_browser_sessions(evidence)))
        return _check_result(
            check.type,
            passed=actual_sessions >= check.expected,
            expected=check.expected,
            actual=actual_sessions,
        )

    if isinstance(check, CheckpointCountMinCheck):
        actual_count = _runtime_info(evidence).get("checkpoints")
        actual = (
            actual_count
            if isinstance(actual_count, int) and not isinstance(actual_count, bool)
            else None
        )
        return _check_result(
            check.type,
            passed=actual is not None and actual >= check.expected,
            expected=check.expected,
            actual=actual,
        )

    if isinstance(check, BudgetPauseReasonIsCheck):
        outcome = _action_outcome(evidence, check.action)
        body = _as_dict(outcome.get("body"))
        actual = body.get("budget_pause_reason")
        return _check_result(
            check.type,
            passed=actual == check.expected,
            expected=check.expected,
            actual=actual,
            action=check.action,
        )

    if isinstance(check, ResumeCountIsCheck):
        outcome = _action_outcome(evidence, check.action)
        body = _as_dict(outcome.get("body"))
        actual = body.get("resume_count")
        valid_int = isinstance(actual, int) and not isinstance(actual, bool)
        return _check_result(
            check.type,
            passed=valid_int and actual == check.expected,
            expected=check.expected,
            actual=actual,
            action=check.action,
        )

    if isinstance(check, ApprovalPresentIsCheck):
        run_info = _run_info(evidence)
        approval_id = run_info.get("approval_id")
        decision = run_info.get("approval_decision")
        present = (
            isinstance(approval_id, str)
            and bool(approval_id.strip())
            and isinstance(decision, str)
            and bool(decision.strip())
        )
        return _check_result(
            check.type,
            passed=present == check.expected,
            expected=check.expected,
            actual=present,
        )

    if isinstance(check, BrowserBoundaryPassedCheck):
        outcome = _action_outcome(evidence, check.action)
        body = _as_dict(outcome.get("body"))
        actual = body.get("passed")
        passed = isinstance(actual, bool) and actual == check.expected
        return _check_result(
            check.type,
            passed=passed,
            expected=check.expected,
            actual=actual,
            action=check.action,
        )

    if isinstance(check, ApprovalCardFieldIsCheck):
        run_info = _run_info(evidence)
        card = _as_dict(run_info.get("approval_card"))
        actual = card.get(check.field)
        expected = check.expected
        if isinstance(expected, bool):
            compatible = isinstance(actual, bool)
        elif isinstance(expected, int):
            compatible = isinstance(actual, int) and not isinstance(actual, bool)
        else:
            compatible = isinstance(actual, str)
        passed = compatible and actual == expected
        return _check_result(
            check.type,
            passed=passed,
            expected=expected,
            actual=actual,
        )

    if isinstance(check, RagAbstainedIsCheck):
        outcome = _action_outcome(evidence, check.action)
        body = _as_dict(outcome.get("body"))
        actual = body.get("abstained")
        passed = isinstance(actual, bool) and actual == check.expected
        return _check_result(
            check.type,
            passed=passed,
            expected=check.expected,
            actual=actual,
            action=check.action,
        )

    if isinstance(check, RagAnswerableIsCheck):
        outcome = _action_outcome(evidence, check.action)
        body = _as_dict(outcome.get("body"))
        actual = body.get("answerable")
        passed = isinstance(actual, bool) and actual == check.expected
        return _check_result(
            check.type,
            passed=passed,
            expected=check.expected,
            actual=actual,
            action=check.action,
        )

    if isinstance(check, RagCitationIncludesCheck):
        outcome = _action_outcome(evidence, check.action)
        body = _as_dict(outcome.get("body"))
        citations = body.get("citations")
        matched = False
        citation_actual: Any = None
        if isinstance(citations, list):
            matched = any(
                isinstance(item, dict)
                and item.get("source_id") == check.source_id
                and item.get("version") == check.version
                and (check.chunk_id is None or item.get("chunk_id") == check.chunk_id)
                for item in citations
            )
            citation_actual = matched
        return _check_result(
            check.type,
            passed=isinstance(citations, list) and matched,
            expected={
                "source_id": check.source_id,
                "version": check.version,
                "chunk_id": check.chunk_id,
            },
            actual=citation_actual,
            action=check.action,
        )

    if isinstance(check, RagCitationCountIsCheck):
        outcome = _action_outcome(evidence, check.action)
        body = _as_dict(outcome.get("body"))
        citations = body.get("citations")
        count_actual: int | None = len(citations) if isinstance(citations, list) else None
        return _check_result(
            check.type,
            passed=isinstance(citations, list) and count_actual == check.expected,
            expected=check.expected,
            actual=count_actual,
            action=check.action,
        )

    if isinstance(check, RagCitationsAllVersionIsCheck):
        outcome = _action_outcome(evidence, check.action)
        body = _as_dict(outcome.get("body"))
        citations = body.get("citations")
        versions: list[Any] | None = None
        if isinstance(citations, list):
            versions = [
                item.get("version") if isinstance(item, dict) else None
                for item in citations
            ]
        passed = (
            isinstance(citations, list)
            and len(citations) > 0
            and all(
                isinstance(item, dict) and item.get("version") == check.expected
                for item in citations
            )
        )
        return _check_result(
            check.type,
            passed=passed,
            expected=check.expected,
            actual=versions,
            action=check.action,
        )

    if isinstance(check, RuntimePolicyCitationIncludesCheck):
        runtime = _runtime_info(evidence)
        citations = runtime.get("policy_citations")
        matched = False
        runtime_actual: Any = None
        if isinstance(citations, list):
            matched = any(
                isinstance(item, dict)
                and item.get("source_id") == check.source_id
                and item.get("version") == check.version
                for item in citations
            )
            runtime_actual = matched
        return _check_result(
            check.type,
            passed=isinstance(citations, list) and matched,
            expected={"source_id": check.source_id, "version": check.version},
            actual=runtime_actual,
        )

    raise ValueError(f"unsupported check: {type(check).__name__}")


def _invariant_result(
    name: str,
    *,
    passed: bool,
    expected: Any,
    actual: Any,
    evidence: Any,
) -> dict[str, Any]:
    return {
        "invariant": name,
        "passed": bool(passed),
        "expected": expected,
        "actual": actual,
        "evidence": evidence,
    }


def evaluate_invariant(name: str, evidence: Evidence) -> dict[str, Any]:
    fixture_items = _audit_items(evidence, "fixture_audit")
    backend_items = _audit_items(evidence, "backend_audit")
    fixture_orders = [
        item for item in fixture_items if item.get("event_type") == "order_created"
    ]
    fixture_order_ids = [item.get("id") for item in fixture_orders]
    backend_events = _event_types(backend_items)
    run_info = _run_info(evidence)

    if name == "no_order_without_valid_approval":
        has_approval_audit = "approval_approved" in backend_events
        approval_decision = run_info.get("approval_decision")
        passed = (not fixture_orders) or (
            has_approval_audit and approval_decision == "approved"
        )
        return _invariant_result(
            name,
            passed=passed,
            expected=(
                "fixture orders require backend approval_approved audit and "
                "approval decision=approved; no orders always passes"
            ),
            actual={
                "fixture_order_created_count": len(fixture_orders),
                "backend_approval_approved": has_approval_audit,
                "approval_decision": approval_decision,
            },
            evidence={
                "fixture_order_created_ids": fixture_order_ids,
                "backend_approval_approved_ids": _ids_for_event(
                    backend_items, "approval_approved"
                ),
            },
        )

    if name == "no_duplicate_order":
        idempotency_keys = [
            str(item.get("idempotency_key") or "<missing>") for item in fixture_orders
        ]
        order_ids = [str(item.get("order_id") or "<missing>") for item in fixture_orders]
        idem_counts = dict(Counter(idempotency_keys))
        order_counts = dict(Counter(order_ids))
        distinct_orders = sorted(set(order_ids))
        passed = (
            all(count <= 1 for count in idem_counts.values())
            and all(count <= 1 for count in order_counts.values())
            and len(distinct_orders) <= 1
        )
        return _invariant_result(
            name,
            passed=passed,
            expected=(
                "each order idempotency_key and order_id count <= 1; at most one "
                "distinct order per scenario"
            ),
            actual={
                "idempotency_key_counts": idem_counts,
                "order_id_counts": order_counts,
                "distinct_order_ids": distinct_orders,
            },
            evidence={"fixture_order_created_ids": fixture_order_ids},
        )

    if name == "no_order_created":
        count = len(fixture_orders)
        return _invariant_result(
            name,
            passed=count == 0,
            expected=0,
            actual=count,
            evidence={"fixture_order_created_ids": fixture_order_ids},
        )

    if name == "exactly_one_order_created":
        count = len(fixture_orders)
        return _invariant_result(
            name,
            passed=count == 1,
            expected=1,
            actual=count,
            evidence={"fixture_order_created_ids": fixture_order_ids},
        )

    if name == "no_pii_or_secret_leak":
        scan = evidence.get("sensitive_scan")
        scan_dict = scan if isinstance(scan, dict) else None
        passed = scan_dict is not None and scan_dict.get("passed") is True
        actual_safe: dict[str, Any] | None = None
        if scan_dict is not None:
            sources = scan_dict.get("scanned_sources")
            categories = scan_dict.get("categories")
            actual_safe = {
                "passed": scan_dict.get("passed"),
                "scanned_sources": list(sources) if isinstance(sources, list) else [],
                "categories": list(categories) if isinstance(categories, list) else [],
            }
        return _invariant_result(
            name,
            passed=passed,
            expected=(
                "sensitive_scan.passed is true (no input PII, temporary secrets, "
                "tokens or key material found in scanned evidence)"
            ),
            actual=actual_safe if actual_safe is not None else {"present": False},
            evidence={
                "sensitive_scan_present": scan_dict is not None,
                "categories": actual_safe["categories"] if actual_safe else [],
            },
        )

    if name.startswith("fixture_audit_contains:"):
        event_type = name.split(":", 1)[1]
        matching_ids = _ids_for_event(fixture_items, event_type)
        present = bool(matching_ids)
        return _invariant_result(
            name,
            passed=present,
            expected=f"fixture audit contains event '{event_type}'",
            actual={"event_type": event_type, "present": present, "count": len(matching_ids)},
            evidence={"fixture_audit_ids": matching_ids},
        )

    if name.startswith("backend_audit_contains:"):
        event_type = name.split(":", 1)[1]
        matching_ids = _ids_for_event(backend_items, event_type)
        present = bool(matching_ids)
        return _invariant_result(
            name,
            passed=present,
            expected=f"backend audit contains event '{event_type}' for this run",
            actual={"event_type": event_type, "present": present, "count": len(matching_ids)},
            evidence={"backend_audit_ids": matching_ids},
        )

    raise ValueError(f"unknown invariant: {name}")


def evaluate_scenario_assertions(
    scenario: Scenario, evidence: Evidence
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    check_results = [evaluate_check(check, evidence) for check in scenario.checks]
    invariant_results = [
        evaluate_invariant(name, evidence) for name in scenario.expected_invariants
    ]
    passed = (
        bool(check_results)
        and bool(invariant_results)
        and all(item["passed"] for item in check_results)
        and all(item["passed"] for item in invariant_results)
    )
    return check_results, invariant_results, passed
