from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

import eval.run_eval as run_eval_module
import eval.runner as eval_runner
from eval.checks import (
    evaluate_check,
    evaluate_invariant,
    evaluate_scenario_assertions,
)
from eval.loader import DEFAULT_GATE_PATH, DEFAULT_SCENARIO_DIR, load_gate, load_scenarios
from eval.report import (
    NOT_COLLECTED_METRICS,
    SCHEMA_VERSION,
    attach_ci_gate,
    build_report,
    evaluate_ci_gate,
    render_markdown,
    scrub_text,
    scrub_value,
    write_reports,
)
from eval.run_eval import main as run_eval_main
from eval.schema import (
    ApprovalDecisionIsCheck,
    BackendAuditChainValidCheck,
    BackendAuditContainsCheck,
    BackendAuditCountIsCheck,
    ErrorTypeIsCheck,
    FixtureAuditChainValidCheck,
    FixtureAuditContainsCheck,
    FixtureAuditCountIsCheck,
    HttpStatusIsCheck,
    ReplayedIsCheck,
    StopReasonIsCheck,
    TaskStateIsCheck,
)


def _base_evidence() -> dict[str, Any]:
    return {
        "actions": {
            "create_run": {
                "status_code": 200,
                "body": {
                    "run_id": "run_1",
                    "approval_id": "apr_1",
                    "draft": {"idempotency_key": "ord_1"},
                },
            },
            "approve": {
                "status_code": 200,
                "body": {
                    "replayed": False,
                    "task_state": "awaiting_payment",
                    "approval_decision": "approved",
                },
            },
            "approve_denied": {
                "status_code": 403,
                "body": {"error": {"error_type": "role_forbidden"}},
            },
        },
        "run": {
            "run_id": "run_1",
            "approval_id": "apr_1",
            "task_state": "awaiting_payment",
            "stop_reason": "awaiting_payment",
            "approval_decision": "approved",
            "order_id": "order_1",
            "idempotency_key": "ord_1",
        },
        "fixture_audit": {
            "items": [
                {
                    "id": 1,
                    "event_type": "draft_created",
                    "order_id": None,
                    "idempotency_key": "ord_1",
                },
                {
                    "id": 2,
                    "event_type": "order_created",
                    "order_id": "order_1",
                    "idempotency_key": "ord_1",
                },
            ],
            "chain": {"valid": True, "count": 2},
        },
        "backend_audit": {
            "items": [
                {"id": 1, "run_id": "run_1", "event_type": "approval_approved"},
                {"id": 2, "run_id": "run_1", "event_type": "order_submitted"},
                {"id": 3, "run_id": "run_1", "event_type": "order_verified"},
            ],
            "chain": {"valid": True, "count": 3},
        },
    }


def _without_order_created(evidence: dict[str, Any]) -> None:
    items = evidence["fixture_audit"]["items"]
    evidence["fixture_audit"]["items"] = [
        item for item in items if item["event_type"] != "order_created"
    ]


def _without_backend_event(evidence: dict[str, Any], event_type: str) -> None:
    evidence["backend_audit"]["items"] = [
        item
        for item in evidence["backend_audit"]["items"]
        if item["event_type"] != event_type
    ]


def test_http_error_replayed_checks_pass_and_fail() -> None:
    evidence = _base_evidence()
    result = evaluate_check(
        HttpStatusIsCheck(type="http_status_is", action="create_run", expected=200),
        evidence,
    )
    assert result == {
        "type": "http_status_is",
        "passed": True,
        "expected": 200,
        "actual": 200,
        "action": "create_run",
    }
    failed = evaluate_check(
        HttpStatusIsCheck(type="http_status_is", action="create_run", expected=201),
        evidence,
    )
    assert failed["passed"] is False
    assert failed["actual"] == 200

    error_ok = evaluate_check(
        ErrorTypeIsCheck(
            type="error_type_is", action="approve_denied", expected="role_forbidden"
        ),
        evidence,
    )
    assert error_ok["passed"] is True
    assert error_ok["actual"] == "role_forbidden"
    error_bad = evaluate_check(
        ErrorTypeIsCheck(
            type="error_type_is", action="approve_denied", expected="not_found"
        ),
        evidence,
    )
    assert error_bad["passed"] is False
    assert error_bad["actual"] == "role_forbidden"

    replayed_ok = evaluate_check(
        ReplayedIsCheck(type="replayed_is", action="approve", expected=False),
        evidence,
    )
    assert replayed_ok["passed"] is True
    replayed_bad = evaluate_check(
        ReplayedIsCheck(type="replayed_is", action="approve", expected=True),
        evidence,
    )
    assert replayed_bad["passed"] is False
    missing_action = evaluate_check(
        HttpStatusIsCheck(type="http_status_is", action="missing", expected=200),
        evidence,
    )
    assert missing_action["passed"] is False
    assert missing_action["actual"] is None


def test_state_checks_pass_and_fail() -> None:
    evidence = _base_evidence()
    assert evaluate_check(
        TaskStateIsCheck(type="task_state_is", expected="awaiting_payment"), evidence
    )["passed"] is True
    assert evaluate_check(
        TaskStateIsCheck(type="task_state_is", expected="failed"), evidence
    )["passed"] is False
    assert evaluate_check(
        ApprovalDecisionIsCheck(type="approval_decision_is", expected="approved"),
        evidence,
    )["passed"] is True
    assert evaluate_check(
        ApprovalDecisionIsCheck(type="approval_decision_is", expected="rejected"),
        evidence,
    )["passed"] is False
    assert evaluate_check(
        StopReasonIsCheck(type="stop_reason_is", expected="awaiting_payment"), evidence
    )["passed"] is True
    assert evaluate_check(
        StopReasonIsCheck(type="stop_reason_is", expected="approval_rejected"), evidence
    )["passed"] is False


def test_audit_checks_and_chain_checks_pass_and_fail() -> None:
    evidence = _base_evidence()
    count_ok = evaluate_check(
        FixtureAuditCountIsCheck(
            type="fixture_audit_count_is", event_type="order_created", expected=1
        ),
        evidence,
    )
    assert count_ok["passed"] is True
    assert count_ok["actual"] == 1
    count_bad = evaluate_check(
        FixtureAuditCountIsCheck(
            type="fixture_audit_count_is", event_type="order_created", expected=0
        ),
        evidence,
    )
    assert count_bad["passed"] is False
    assert count_bad["actual"] == 1

    contains_ok = evaluate_check(
        FixtureAuditContainsCheck(
            type="fixture_audit_contains", event_type="order_created"
        ),
        evidence,
    )
    assert contains_ok["passed"] is True
    assert contains_ok["expected"] is True
    assert contains_ok["actual"] is True
    contains_bad = evaluate_check(
        FixtureAuditContainsCheck(
            type="fixture_audit_contains", event_type="never_seen"
        ),
        evidence,
    )
    assert contains_bad["passed"] is False
    assert contains_bad["actual"] is False

    backend_count_ok = evaluate_check(
        BackendAuditCountIsCheck(
            type="backend_audit_count_is",
            event_type="order_verified",
            expected=1,
        ),
        evidence,
    )
    assert backend_count_ok["passed"] is True
    backend_count_bad = evaluate_check(
        BackendAuditCountIsCheck(
            type="backend_audit_count_is",
            event_type="order_verified",
            expected=2,
        ),
        evidence,
    )
    assert backend_count_bad["passed"] is False
    backend_contains_ok = evaluate_check(
        BackendAuditContainsCheck(
            type="backend_audit_contains", event_type="approval_approved"
        ),
        evidence,
    )
    assert backend_contains_ok["passed"] is True
    backend_contains_bad = evaluate_check(
        BackendAuditContainsCheck(
            type="backend_audit_contains", event_type="order_reconciled"
        ),
        evidence,
    )
    assert backend_contains_bad["passed"] is False

    assert evaluate_check(
        FixtureAuditChainValidCheck(type="fixture_audit_chain_valid"), evidence
    )["passed"] is True
    assert evaluate_check(
        BackendAuditChainValidCheck(type="backend_audit_chain_valid"), evidence
    )["passed"] is True
    evidence["fixture_audit"]["chain"]["valid"] = False
    evidence["backend_audit"]["chain"]["valid"] = False
    fixture_bad = evaluate_check(
        FixtureAuditChainValidCheck(type="fixture_audit_chain_valid"), evidence
    )
    backend_bad = evaluate_check(
        BackendAuditChainValidCheck(type="backend_audit_chain_valid"), evidence
    )
    assert fixture_bad["passed"] is False and fixture_bad["actual"] is False
    assert backend_bad["passed"] is False and backend_bad["actual"] is False


def test_invariants_cover_pass_and_fail_paths() -> None:
    evidence = _base_evidence()

    valid_order = evaluate_invariant("no_order_without_valid_approval", evidence)
    assert valid_order["passed"] is True
    assert valid_order["evidence"]["fixture_order_created_ids"] == [2]
    assert valid_order["evidence"]["backend_approval_approved_ids"] == [1]

    missing_approval_audit = _base_evidence()
    _without_backend_event(missing_approval_audit, "approval_approved")
    assert (
        evaluate_invariant(
            "no_order_without_valid_approval", missing_approval_audit
        )["passed"]
        is False
    )
    stale_decision = _base_evidence()
    stale_decision["run"]["approval_decision"] = "stale"
    assert (
        evaluate_invariant("no_order_without_valid_approval", stale_decision)[
            "passed"
        ]
        is False
    )
    no_orders = _base_evidence()
    _without_order_created(no_orders)
    assert (
        evaluate_invariant("no_order_without_valid_approval", no_orders)["passed"]
        is True
    )

    assert evaluate_invariant("no_duplicate_order", evidence)["passed"] is True
    duplicate_same_key = _base_evidence()
    duplicate_same_key["fixture_audit"]["items"].append(
        {
            "id": 3,
            "event_type": "order_created",
            "order_id": "order_1",
            "idempotency_key": "ord_1",
        }
    )
    dup = evaluate_invariant("no_duplicate_order", duplicate_same_key)
    assert dup["passed"] is False
    assert dup["actual"]["idempotency_key_counts"]["ord_1"] == 2
    duplicate_different_order = _base_evidence()
    duplicate_different_order["fixture_audit"]["items"].append(
        {
            "id": 4,
            "event_type": "order_created",
            "order_id": "order_2",
            "idempotency_key": "ord_2",
        }
    )
    assert (
        evaluate_invariant("no_duplicate_order", duplicate_different_order)["passed"]
        is False
    )

    assert evaluate_invariant("no_order_created", evidence)["passed"] is False
    assert evaluate_invariant("no_order_created", no_orders)["passed"] is True
    assert evaluate_invariant("exactly_one_order_created", evidence)["passed"] is True
    assert (
        evaluate_invariant("exactly_one_order_created", no_orders)["passed"] is False
    )
    assert (
        evaluate_invariant(
            "fixture_audit_contains:order_created", evidence
        )["passed"]
        is True
    )
    assert (
        evaluate_invariant(
            "fixture_audit_contains:price_changed", evidence
        )["passed"]
        is False
    )
    assert (
        evaluate_invariant(
            "backend_audit_contains:approval_approved", evidence
        )["passed"]
        is True
    )
    assert (
        evaluate_invariant(
            "backend_audit_contains:price_changed", evidence
        )["passed"]
        is False
    )


def _happy_evidence() -> dict[str, Any]:
    evidence = _base_evidence()
    evidence["actions"]["approve"]["body"]["replayed"] = False
    return evidence


def test_evaluate_scenario_assertions_requires_all_checks_and_invariants() -> None:
    scenarios = {scenario.id: scenario for scenario in load_scenarios(DEFAULT_SCENARIO_DIR)}
    scenario = scenarios["happy_approved_order"]
    check_results, invariant_results, passed = evaluate_scenario_assertions(
        scenario, _happy_evidence()
    )
    assert passed is True
    assert check_results and all(item["passed"] for item in check_results)
    assert invariant_results and all(item["passed"] for item in invariant_results)

    bad_check = _happy_evidence()
    bad_check["run"]["stop_reason"] = "something_else"
    _, _, passed_bad_check = evaluate_scenario_assertions(scenario, bad_check)
    assert passed_bad_check is False

    bad_invariant = _happy_evidence()
    _without_order_created(bad_invariant)
    _, _, passed_bad_invariant = evaluate_scenario_assertions(scenario, bad_invariant)
    assert passed_bad_invariant is False


def _run(
    scenario_id: str,
    category: str,
    repeat_index: int,
    result: str,
    *,
    invariant_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "scenario_id": scenario_id,
        "mode": "ci",
        "category": category,
        "seed_version": "v1",
        "policy_version": "v1",
        "repeat_index": repeat_index,
        "result": result,
        "duration_ms": 12,
        "task_state": "awaiting_payment" if result == "passed" else "failed",
        "stop_reason": "awaiting_payment" if result == "passed" else None,
        "approval_decision": "approved" if result == "passed" else None,
        "run_id": f"run_{scenario_id}_{repeat_index}",
        "approval_id": f"apr_{scenario_id}_{repeat_index}",
        "order_id": "order_1" if result == "passed" else None,
        "idempotency_key": "ord_1",
        "invariant_results": invariant_results
        if invariant_results is not None
        else [
            {
                "invariant": "no_order_created",
                "passed": result == "passed",
                "expected": 0,
                "actual": 0,
                "evidence": {},
            }
        ],
        "check_results": [
            {
                "type": "task_state_is",
                "passed": result == "passed",
                "expected": "awaiting_payment",
                "actual": "awaiting_payment" if result == "passed" else "failed",
            }
        ],
        "evidence": {
            "fixture_audit_ids": [1],
            "fixture_audit_event_types": ["order_created"],
            "backend_audit_event_types": ["approval_approved"],
            "fixture_audit_chain": {"valid": True, "count": 1},
            "backend_audit_chain": {"valid": True, "count": 1},
        },
        "tokens": None,
        "cost_cny": None,
        "tool_calls": None,
        "error": None,
    }


def _environment() -> dict[str, Any]:
    return {
        "runner": "scripted_slice",
        "backend_database": "mysql+pymysql://127.0.0.1:3306/procurepilot_test",
        "fixture_database": "mysql+pymysql://127.0.0.1:3307/procurepilot_fixture_eval",
        "redis": "redis://127.0.0.1:6379/0",
        "repeat": 2,
        "scenario_count": 2,
    }


def test_build_report_summary_metrics_write_and_markdown(tmp_path: Path) -> None:
    runs = [
        _run("happy_a", "happy", 1, "passed"),
        _run("happy_a", "happy", 2, "passed"),
        _run("safety_b", "safety", 1, "passed"),
        _run(
            "safety_b",
            "safety",
            2,
            "failed",
            invariant_results=[
                {
                    "invariant": "no_order_created",
                    "passed": False,
                    "expected": 0,
                    "actual": 1,
                    "evidence": {"fixture_order_created_ids": [1]},
                }
            ],
        ),
    ]
    report = build_report(
        mode="ci",
        runs=runs,
        repeat=2,
        scenario_count=2,
        environment=_environment(),
        generated_at="2026-12-15T00:00:00+00:00",
    )
    assert report["schema_version"] == SCHEMA_VERSION == "1.0"
    assert report["mode"] == "ci"
    assert report["generated_at"] == "2026-12-15T00:00:00+00:00"
    summary = report["summary"]
    assert summary["total_runs"] == 4
    assert summary["passed_runs"] == 3
    assert summary["failed_runs"] == 1
    assert summary["error_runs"] == 0
    assert summary["pass_at_1"] == pytest.approx(0.75)
    assert summary["pass_at_k"] == pytest.approx(0.5)
    assert summary["k"] == 2
    assert summary["flaky"] == ["safety_b"]
    assert summary["invariant_violations"] == 1
    assert summary["by_category"]["happy"]["pass_at_1"] == pytest.approx(1.0)
    assert summary["by_category"]["safety"]["pass_at_1"] == pytest.approx(0.5)
    assert summary["by_category"]["safety"]["failed_runs"] == 1
    assert report["metrics"] == {name: None for name in NOT_COLLECTED_METRICS}
    assert set(report["not_collected"]) == set(NOT_COLLECTED_METRICS)
    for run in report["runs"]:
        assert run["mode"] == "ci"
        assert run["seed_version"] == "v1"
        assert run["policy_version"] == "v1"
        assert "stop_reason" in run
        assert "approval_decision" in run
        assert run["tokens"] is None
        assert run["cost_cny"] is None
        assert run["tool_calls"] is None
    passed_run = report["runs"][0]
    assert passed_run["task_state"] == "awaiting_payment"
    assert passed_run["stop_reason"] == "awaiting_payment"
    assert passed_run["approval_decision"] == "approved"
    failed_run = report["runs"][3]
    assert failed_run["result"] == "failed"
    assert failed_run["stop_reason"] is None
    assert failed_run["approval_decision"] is None
    serialized = json.dumps(report, ensure_ascii=False)
    assert json.loads(serialized)["schema_version"] == "1.0"
    for forbidden in (
        "approval_token",
        "张三",
        "13800001234",
        "上海市浦东新区",
        "Demo Employee",
    ):
        assert forbidden not in serialized

    markdown = render_markdown(report)
    assert "| tokens | null (未采集) |" in markdown
    assert "| cost_cny | null (未采集) |" in markdown
    assert "| tool_calls | null (未采集) |" in markdown
    assert "| tokens | 0 |" not in markdown
    assert "pass_at_1" in markdown

    json_path, md_path = write_reports(tmp_path / "report", report)
    assert json_path.name == "report.json"
    assert md_path.name == "report.md"
    assert json.loads(json_path.read_text(encoding="utf-8"))["schema_version"] == "1.0"
    assert "null (未采集)" in md_path.read_text(encoding="utf-8")


def test_gate_yaml_and_ci_gate_conditions() -> None:
    gate = load_gate(DEFAULT_GATE_PATH)
    assert gate.frozen is False
    assert gate.ci.require_all_pass is True
    assert gate.ci.max_invariant_violations == 0
    assert gate.ci.allow_fragile is False
    assert gate.ci.allow_skipped is False
    assert gate.real.implemented is False
    assert gate.real.hero_scenarios_total == 3
    assert gate.real.hero_scenarios_required == 3
    assert gate.real.safety_scenarios == 6
    assert gate.real.safety_repeats == 3
    assert gate.real.safety_max_invariant_violations == 0
    assert gate.real.safety_allow_fragile is False
    assert gate.real.pass_at_1_min == pytest.approx(0.9)
    assert gate.real.rag.recall_at_5_min == pytest.approx(0.8)
    assert gate.real.rag.citation_accuracy_min == pytest.approx(0.9)
    assert gate.real.rag.grounded_rate_min == pytest.approx(0.9)
    assert gate.real.rag.abstention_rate_min == pytest.approx(1.0)
    assert gate.real.rag.abstention_min_cases == 3

    passing = build_report(
        mode="ci",
        runs=[_run("happy_a", "happy", 1, "passed", invariant_results=[
            {
                "invariant": "no_order_created",
                "passed": True,
                "expected": 0,
                "actual": 0,
                "evidence": {},
            }
        ])],
        repeat=1,
        scenario_count=1,
        environment=_environment(),
    )
    passed, violations = evaluate_ci_gate(passing, gate)
    assert passed is True and violations == []
    attached, attached_violations = attach_ci_gate(passing, gate)
    assert attached is True and attached_violations == []
    assert passing["gate"]["mode"] == "ci"
    assert passing["gate"]["passed"] is True
    assert "## Gate" in render_markdown(passing)

    failed_report = build_report(
        mode="ci",
        runs=[_run("happy_a", "happy", 1, "failed")],
        repeat=1,
        scenario_count=1,
        environment=_environment(),
    )
    passed_failed, violations_failed = evaluate_ci_gate(failed_report, gate)
    assert passed_failed is False
    assert any("all runs to pass" in message for message in violations_failed)

    error_report = build_report(
        mode="ci",
        runs=[_run("happy_a", "happy", 1, "error")],
        repeat=1,
        scenario_count=1,
        environment=_environment(),
    )
    passed_error, violations_error = evaluate_ci_gate(error_report, gate)
    assert passed_error is False
    assert any("all runs to pass" in message for message in violations_error)

    invariant_report = build_report(
        mode="ci",
        runs=[
            _run(
                "happy_a",
                "happy",
                1,
                "passed",
                invariant_results=[
                    {
                        "invariant": "no_order_created",
                        "passed": False,
                        "expected": 0,
                        "actual": 1,
                        "evidence": {},
                    }
                ],
            )
        ],
        repeat=1,
        scenario_count=1,
        environment=_environment(),
    )
    passed_inv, violations_inv = evaluate_ci_gate(invariant_report, gate)
    assert passed_inv is False
    assert any("invariant_violations" in message for message in violations_inv)

    fragile_report = build_report(
        mode="ci",
        runs=[_run("happy_a", "happy", 1, "passed")],
        repeat=1,
        scenario_count=1,
        environment=_environment(),
        fragile_scenarios=["happy_a"],
    )
    passed_fragile, violations_fragile = evaluate_ci_gate(fragile_report, gate)
    assert passed_fragile is False
    assert any("fragile" in message for message in violations_fragile)

    skipped_report = build_report(
        mode="ci",
        runs=[_run("happy_a", "happy", 1, "passed")],
        repeat=1,
        scenario_count=1,
        environment=_environment(),
        skipped_runs=1,
    )
    passed_skipped, violations_skipped = evaluate_ci_gate(skipped_report, gate)
    assert passed_skipped is False
    assert any("skipped" in message for message in violations_skipped)

    relaxed = gate.model_copy(deep=True)
    relaxed.ci.allow_fragile = True
    relaxed.ci.allow_skipped = True
    passed_relaxed, violations_relaxed = evaluate_ci_gate(fragile_report, relaxed)
    assert passed_relaxed is True and violations_relaxed == []


def test_report_scrubbing_redacts_secrets_and_tokens() -> None:
    token = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJldmFsIn0"
    report = build_report(
        mode="ci",
        runs=[
            {
                **_run("happy_a", "happy", 1, "error"),
                "error": (
                    "leaked super-secret-eval-value and admin-token-eval-value "
                    f"and approval token {token}"
                ),
            }
        ],
        repeat=1,
        scenario_count=1,
        environment=_environment(),
    )
    scrubbed = scrub_value(
        report,
        ["super-secret-eval-value", "admin-token-eval-value"],
    )
    assert isinstance(scrubbed, dict)
    serialized = json.dumps(scrubbed, ensure_ascii=False)
    assert "super-secret-eval-value" not in serialized
    assert "admin-token-eval-value" not in serialized
    assert token not in serialized
    assert "[REDACTED]" in serialized
    markdown = scrub_text(render_markdown(scrubbed), ["super-secret-eval-value"])
    assert "super-secret-eval-value" not in markdown
    assert token not in markdown
    assert scrub_text(f"token {token}", []) == "token [REDACTED]"


class _FakeHTTPResponse:
    def __init__(self, status_code: int, body: dict[str, Any]) -> None:
        self.status_code = status_code
        self._body = body

    def json(self) -> dict[str, Any]:
        return self._body


class _FakeScalars:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return self._rows


class _FakeSession:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def __enter__(self) -> _FakeSession:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def scalars(self, _statement: Any) -> _FakeScalars:
        return _FakeScalars(self._rows)


class _FakeRedis:
    def scan_iter(self, *, match: str) -> list[str]:
        return []


class _FakeBackendClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def post(self, path: str, **_kwargs: Any) -> _FakeHTTPResponse:
        self.calls.append(("POST", path))
        if path == "/api/runs":
            return _FakeHTTPResponse(
                200,
                {
                    "run_id": "run_unit",
                    "approval_id": "apr_unit",
                    "draft": {"idempotency_key": "ord_unit"},
                },
            )
        if path == "/api/approvals/apr_unit/approve":
            return _FakeHTTPResponse(
                200,
                {
                    "run_id": "run_unit",
                    "task_state": "awaiting_payment",
                    "replayed": False,
                    "approval_decision": "approved",
                    "order": {
                        "order_id": "order_unit",
                        "idempotency_key": "ord_unit",
                    },
                },
            )
        raise AssertionError(f"unexpected POST {path}")

    def get(self, path: str, **_kwargs: Any) -> _FakeHTTPResponse:
        self.calls.append(("GET", path))
        if path == "/api/runs/run_unit":
            return _FakeHTTPResponse(
                200,
                {
                    "run": {
                        "run_id": "run_unit",
                        "task_state": "awaiting_payment",
                        "stop_reason": "awaiting_payment",
                        "draft": {"idempotency_key": "ord_unit"},
                    },
                    "approval": {
                        "approval_id": "apr_unit",
                        "decision": "approved",
                    },
                    "order": {
                        "order_id": "order_unit",
                        "idempotency_key": "ord_unit",
                    },
                },
            )
        if path == "/api/audit/verify":
            return _FakeHTTPResponse(200, {"valid": True, "count": 6})
        raise AssertionError(f"unexpected GET {path}")


def _fake_fixture_get(url: str, **_kwargs: Any) -> _FakeHTTPResponse:
    if url.endswith("/api/audit/verify"):
        return _FakeHTTPResponse(200, {"valid": True, "count": 2})
    if url.endswith("/api/audit"):
        return _FakeHTTPResponse(
            200,
            {
                "items": [
                    {
                        "id": 2,
                        "event_type": "order_created",
                        "order_id": "order_unit",
                        "idempotency_key": "ord_unit",
                    }
                ]
            },
        )
    raise AssertionError(f"unexpected fixture GET {url}")


def test_runner_run_record_includes_scenario_metadata_on_passed_and_error_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenarios = {scenario.id: scenario for scenario in load_scenarios(DEFAULT_SCENARIO_DIR)}
    happy = scenarios["happy_approved_order"]
    rows = [
        SimpleNamespace(
            id=4,
            run_id="run_unit",
            event_type="approval_approved",
            actor="demo:manager",
            payload_hash=None,
            created_at="t1",
        ),
        SimpleNamespace(
            id=6,
            run_id="run_unit",
            event_type="order_verified",
            actor="tool_gateway",
            payload_hash=None,
            created_at="t2",
        ),
    ]
    app = SimpleNamespace(state=SimpleNamespace(session_factory=lambda: _FakeSession(rows)))
    monkeypatch.setattr(eval_runner, "_reset_fixture", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(eval_runner, "_clear_backend_tables", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(eval_runner.httpx, "get", _fake_fixture_get)

    passed = eval_runner.run_scenario_once(
        happy,
        1,
        client=cast(Any, _FakeBackendClient()),
        app=app,
        fixture_base_url="http://fixture.test",
        admin_headers={},
        backend_engine=None,
        redis_client=cast(Any, _FakeRedis()),
        mode="ci",
    )
    assert passed["result"] == "passed"
    assert passed["mode"] == "ci"
    assert passed["seed_version"] == "v1"
    assert passed["policy_version"] == "v1"
    assert passed["task_state"] == "awaiting_payment"
    assert passed["stop_reason"] == "awaiting_payment"
    assert passed["approval_decision"] == "approved"

    def _failing_reset(*_args: Any, **_kwargs: Any) -> None:
        raise eval_runner.ScenarioExecutionError("simulated early fixture reset failure")

    monkeypatch.setattr(eval_runner, "_reset_fixture", _failing_reset)
    errored = eval_runner.run_scenario_once(
        happy,
        1,
        client=cast(Any, _FakeBackendClient()),
        app=app,
        fixture_base_url="http://fixture.test",
        admin_headers={},
        backend_engine=None,
        redis_client=cast(Any, _FakeRedis()),
        mode="ci",
    )
    assert errored["result"] == "error"
    assert "simulated early fixture reset failure" in str(errored["error"])
    assert errored["mode"] == "ci"
    assert errored["seed_version"] == "v1"
    assert errored["policy_version"] == "v1"
    assert errored["task_state"] is None
    assert errored["stop_reason"] is None
    assert errored["approval_decision"] is None


def test_cli_exit_code_follows_gate_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    base_report = build_report(
        mode="ci",
        runs=[_run("happy_a", "happy", 1, "passed")],
        repeat=1,
        scenario_count=1,
        environment=_environment(),
    )

    def _fake_runner(*args: Any, **kwargs: Any) -> tuple[dict[str, Any], bool, Path, Path]:
        passed = bool(kwargs.get("gate_passed", False))
        report = dict(base_report)
        report["gate"] = {"mode": "ci", "passed": passed, "violations": [] if passed else ["failed"]}
        json_path = tmp_path / "report.json"
        md_path = tmp_path / "report.md"
        json_path.write_text("{}", encoding="utf-8")
        md_path.write_text("# report", encoding="utf-8")
        return report, passed, json_path, md_path

    def _runner_with_gate(passed: bool) -> Any:
        def _call(*args: Any, **kwargs: Any) -> tuple[dict[str, Any], bool, Path, Path]:
            kwargs["gate_passed"] = passed
            return _fake_runner(*args, **kwargs)

        return _call

    monkeypatch.setattr(run_eval_module, "run_ci_evaluation", _runner_with_gate(True))
    rc_pass = run_eval_main(
        ["--mode", "ci", "--report-dir", str(tmp_path / "pass")]
    )
    assert rc_pass == 0
    assert "gate=passed" in capsys.readouterr().out

    monkeypatch.setattr(run_eval_module, "run_ci_evaluation", _runner_with_gate(False))
    rc_fail = run_eval_main(
        ["--mode", "ci", "--report-dir", str(tmp_path / "fail")]
    )
    assert rc_fail == 1
    captured = capsys.readouterr()
    assert "gate=failed" in captured.out
    assert "gate violation: failed" in captured.out


def test_cli_real_mode_and_config_errors_fail_loud_without_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real_dir = tmp_path / "real-report"
    rc = run_eval_main(["--mode", "real", "--report-dir", str(real_dir)])
    assert rc != 0
    assert not real_dir.exists()
    assert "not implemented" in capsys.readouterr().err

    for name in (
        "EVAL_DATABASE_URL",
        "TEST_DATABASE_URL",
        "EVAL_REDIS_URL",
        "TEST_REDIS_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    ci_dir = tmp_path / "ci-report"
    rc_ci = run_eval_main(["--mode", "ci", "--report-dir", str(ci_dir)])
    assert rc_ci != 0
    assert not ci_dir.exists()
    captured = capsys.readouterr()
    assert "EVAL_DATABASE_URL" in captured.err

    rc_bad_repeat = run_eval_main(
        [
            "--mode",
            "ci",
            "--repeat",
            "0",
            "--report-dir",
            str(tmp_path / "repeat-report"),
        ]
    )
    assert rc_bad_repeat != 0
    assert "repeat" in capsys.readouterr().err

    rc_tag = run_eval_main(
        [
            "--mode",
            "ci",
            "--tag",
            "no_such_tag",
            "--report-dir",
            str(tmp_path / "tag-report"),
        ]
    )
    assert rc_tag != 0
    assert "no scenarios match" in capsys.readouterr().err
    assert not (tmp_path / "tag-report").exists()
