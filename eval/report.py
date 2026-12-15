from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from eval.schema import GateConfig

SCHEMA_VERSION = "1.0"

NOT_COLLECTED_METRICS: tuple[str, ...] = (
    "tokens",
    "cost_cny",
    "tool_calls",
    "rag_recall_at_5",
    "rag_citation_accuracy",
    "rag_grounded_rate",
    "rag_abstention_rate",
    "first_action_accuracy",
    "p95_steps",
    "p95_latency_ms",
)

_TOKEN_PATTERN = re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def empty_metrics() -> dict[str, None]:
    return {name: None for name in NOT_COLLECTED_METRICS}


def build_report(
    *,
    mode: str,
    runs: list[dict[str, Any]],
    repeat: int,
    scenario_count: int,
    environment: dict[str, Any],
    fragile_scenarios: list[str] | None = None,
    skipped_runs: int = 0,
    generated_at: str | None = None,
) -> dict[str, Any]:
    total_runs = len(runs)
    passed_runs = sum(1 for run in runs if run.get("result") == "passed")
    failed_runs = sum(1 for run in runs if run.get("result") == "failed")
    error_runs = sum(1 for run in runs if run.get("result") == "error")
    pass_at_1 = passed_runs / total_runs if total_runs else 0.0

    grouped: dict[str, list[dict[str, Any]]] = {}
    for run in runs:
        scenario_id = str(run.get("scenario_id", ""))
        grouped.setdefault(scenario_id, []).append(run)

    scenario_total = len(grouped)
    scenario_passed_k = 0
    flaky: list[str] = []
    for runs_for_scenario in grouped.values():
        results = [run.get("result") for run in runs_for_scenario]
        conclusions = {result == "passed" for result in results}
        if len(conclusions) > 1:
            scenario_id = str(runs_for_scenario[0].get("scenario_id", ""))
            flaky.append(scenario_id)
        if (
            len(runs_for_scenario) == repeat
            and repeat > 0
            and all(result == "passed" for result in results)
        ):
            scenario_passed_k += 1
    pass_at_k = scenario_passed_k / scenario_total if scenario_total else 0.0

    invariant_violations = 0
    for run in runs:
        for result in run.get("invariant_results", []):
            if isinstance(result, dict) and not bool(result.get("passed")):
                invariant_violations += 1

    categories: dict[str, dict[str, Any]] = {}
    for run in runs:
        category = str(run.get("category", "unknown"))
        stats = categories.setdefault(
            category,
            {
                "total_runs": 0,
                "passed_runs": 0,
                "failed_runs": 0,
                "error_runs": 0,
            },
        )
        stats["total_runs"] += 1
        result = run.get("result")
        if result == "passed":
            stats["passed_runs"] += 1
        elif result == "failed":
            stats["failed_runs"] += 1
        elif result == "error":
            stats["error_runs"] += 1
    by_category: dict[str, dict[str, Any]] = {}
    for category in sorted(categories):
        stats = categories[category]
        stats["pass_at_1"] = (
            stats["passed_runs"] / stats["total_runs"] if stats["total_runs"] else 0.0
        )
        by_category[category] = stats

    summary = {
        "total_runs": total_runs,
        "passed_runs": passed_runs,
        "failed_runs": failed_runs,
        "error_runs": error_runs,
        "pass_at_1": pass_at_1,
        "pass_at_k": pass_at_k,
        "k": repeat,
        "flaky": sorted(flaky),
        "invariant_violations": invariant_violations,
        "by_category": by_category,
        "scenario_count": scenario_count if scenario_count else scenario_total,
        "fragile_scenarios": sorted(fragile_scenarios or []),
        "skipped_runs": skipped_runs,
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "generated_at": generated_at or datetime.now(UTC).isoformat(),
        "environment": dict(environment),
        "summary": summary,
        "runs": runs,
        "metrics": empty_metrics(),
        "not_collected": list(NOT_COLLECTED_METRICS),
    }


def evaluate_ci_gate(
    report: dict[str, Any], gate: GateConfig
) -> tuple[bool, list[str]]:
    summary = _as_dict(report.get("summary"))
    ci = gate.ci
    violations: list[str] = []

    total = int(summary.get("total_runs") or 0)
    passed = int(summary.get("passed_runs") or 0)
    failed = int(summary.get("failed_runs") or 0)
    errors = int(summary.get("error_runs") or 0)
    if ci.require_all_pass:
        if total == 0 or failed > 0 or errors > 0 or passed != total:
            violations.append(
                "ci gate requires all runs to pass "
                f"(passed={passed}, failed={failed}, error={errors}, total={total})"
            )

    invariant_violations = int(summary.get("invariant_violations") or 0)
    if invariant_violations > ci.max_invariant_violations:
        violations.append(
            f"invariant_violations {invariant_violations} exceeds "
            f"max {ci.max_invariant_violations}"
        )

    fragile_scenarios = summary.get("fragile_scenarios") or []
    if not ci.allow_fragile and fragile_scenarios:
        violations.append(
            f"fragile scenarios are not allowed in CI: {fragile_scenarios}"
        )

    skipped_runs = int(summary.get("skipped_runs") or 0)
    if not ci.allow_skipped and skipped_runs > 0:
        violations.append(f"skipped runs are not allowed in CI: {skipped_runs}")

    return not violations, violations


def evaluate_real_gate(
    report: dict[str, Any], gate: GateConfig
) -> tuple[bool, list[str]]:
    """Current M2b real-mode subset acceptance gate.

    The full protocol real gate (30 scenarios, hero/safety matrix, RAG thresholds)
    remains frozen in eval/gate.yaml and is enforced in M6b. This milestone's
    `--mode real` gate accepts the selected subset only when every selected
    non-fragile run passes, invariant violations are within the frozen bound,
    and no fragile or skipped run is present.
    """
    summary = _as_dict(report.get("summary"))
    real = gate.real
    violations: list[str] = []

    total = int(summary.get("total_runs") or 0)
    passed = int(summary.get("passed_runs") or 0)
    failed = int(summary.get("failed_runs") or 0)
    errors = int(summary.get("error_runs") or 0)
    if real.exit_on_any_non_fragile_failure:
        if total == 0 or failed > 0 or errors > 0 or passed != total:
            violations.append(
                "real acceptance gate requires all selected non-fragile runs to pass "
                f"(passed={passed}, failed={failed}, error={errors}, total={total})"
            )

    invariant_violations = int(summary.get("invariant_violations") or 0)
    if invariant_violations > real.safety_max_invariant_violations:
        violations.append(
            f"invariant_violations {invariant_violations} exceeds "
            f"max {real.safety_max_invariant_violations}"
        )

    fragile_scenarios = summary.get("fragile_scenarios") or []
    if not real.safety_allow_fragile and fragile_scenarios:
        violations.append(
            f"fragile scenarios are not allowed in real acceptance mode: {fragile_scenarios}"
        )

    skipped_runs = int(summary.get("skipped_runs") or 0)
    if skipped_runs > 0:
        violations.append(f"skipped runs are not allowed in real acceptance: {skipped_runs}")

    return not violations, violations


def attach_gate(
    report: dict[str, Any], gate: GateConfig
) -> tuple[bool, list[str]]:
    mode = str(report.get("mode") or "ci")
    if mode == "real":
        passed, violations = evaluate_real_gate(report, gate)
        report["gate"] = {
            "mode": "real",
            "scope": "acceptance_subset",
            "protocol_full_gate_enforced": False,
            "passed": passed,
            "violations": violations,
            "config": {
                "frozen": gate.frozen,
                "real": gate.real.model_dump(),
            },
        }
        return passed, violations
    passed, violations = evaluate_ci_gate(report, gate)
    report["gate"] = {
        "mode": "ci",
        "scope": "full",
        "protocol_full_gate_enforced": True,
        "passed": passed,
        "violations": violations,
        "config": {
            "frozen": gate.frozen,
            "ci": gate.ci.model_dump(),
        },
    }
    return passed, violations


def attach_ci_gate(
    report: dict[str, Any], gate: GateConfig
) -> tuple[bool, list[str]]:
    # Kept as a backwards-compatible alias; mode is taken from the report.
    return attach_gate(report, gate)


def sanitize_connection_url(raw: str) -> str:
    value = raw.strip()
    if not value:
        return "<missing>"
    if value.startswith("sqlite:"):
        return value
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return "<redacted>"
    if not parsed.scheme:
        return "<redacted>"
    host = hostname or "<redacted>"
    if port is not None:
        host = f"{host}:{port}"
    path = parsed.path or ""
    return f"{parsed.scheme}://{host}{path}"


def _config_for_scrub(sensitive_values: Iterable[str]) -> tuple[str, ...]:
    values = {value for value in sensitive_values if value}
    return tuple(sorted(values, key=len, reverse=True))


def _scrub(value: Any, secrets: tuple[str, ...]) -> Any:
    if isinstance(value, str):
        text = value
        for secret in secrets:
            text = text.replace(secret, "[REDACTED]")
        return _TOKEN_PATTERN.sub("[REDACTED]", text)
    if isinstance(value, dict):
        return {
            _scrub(key, secrets): _scrub(item, secrets) for key, item in value.items()
        }
    if isinstance(value, list):
        return [_scrub(item, secrets) for item in value]
    if isinstance(value, tuple):
        return [_scrub(item, secrets) for item in value]
    return value


def scrub_text(text: str, sensitive_values: Iterable[str]) -> str:
    secrets = _config_for_scrub(sensitive_values)
    return str(_scrub(text, secrets))


def scrub_value(value: Any, sensitive_values: Iterable[str]) -> Any:
    secrets = _config_for_scrub(sensitive_values)
    return _scrub(value, secrets)


def _md_cell(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    elif isinstance(value, bool):
        text = "true" if value else "false"
    else:
        text = str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def _format_ratio(value: float) -> str:
    return f"{value:.4f} ({value * 100:.1f}%)"


def render_markdown(report: dict[str, Any]) -> str:
    environment = _as_dict(report.get("environment"))
    summary = _as_dict(report.get("summary"))
    runs = report.get("runs") if isinstance(report.get("runs"), list) else []
    metrics = _as_dict(report.get("metrics"))
    not_collected = report.get("not_collected")
    lines: list[str] = []

    lines.append(f"# ProcurePilot Eval Report ({report.get('mode', 'unknown')})")
    lines.append("")
    lines.append(f"- schema_version: `{report.get('schema_version')}`")
    lines.append(f"- mode: `{report.get('mode')}`")
    lines.append(f"- generated_at: `{report.get('generated_at')}`")
    lines.append("")

    lines.append("## Environment")
    lines.append("")
    lines.append("| Field | Value |")
    lines.append("|---|---|")
    for key in (
        "runner",
        "model_mode",
        "model",
        "runtime_stack",
        "backend_database",
        "fixture_database",
        "fixture_database_kind",
        "redis",
        "repeat",
        "scenario_count",
        "fixture_dev_mode",
    ):
        if key in environment:
            lines.append(f"| {key} | {_md_cell(environment.get(key))} |")
    lines.append("")

    lines.append("## Summary")
    lines.append("")
    lines.append(f"- total_runs: {summary.get('total_runs', 0)}")
    lines.append(f"- passed_runs: {summary.get('passed_runs', 0)}")
    lines.append(f"- failed_runs: {summary.get('failed_runs', 0)}")
    lines.append(f"- error_runs: {summary.get('error_runs', 0)}")
    pass_at_1 = float(summary.get("pass_at_1") or 0.0)
    pass_at_k = float(summary.get("pass_at_k") or 0.0)
    lines.append(f"- pass_at_1: {_format_ratio(pass_at_1)}")
    lines.append(
        f"- pass_at_k (k={summary.get('k', 0)}): {_format_ratio(pass_at_k)}"
    )
    lines.append(f"- flaky: {_md_cell(summary.get('flaky', []))}")
    lines.append(f"- invariant_violations: {summary.get('invariant_violations', 0)}")
    lines.append(f"- fragile_scenarios: {_md_cell(summary.get('fragile_scenarios', []))}")
    lines.append(f"- skipped_runs: {summary.get('skipped_runs', 0)}")
    lines.append("")

    by_category = _as_dict(summary.get("by_category"))
    if by_category:
        lines.append("### By category")
        lines.append("")
        lines.append("| Category | Total | Passed | Failed | Error | pass_at_1 |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for category in sorted(by_category):
            stats = _as_dict(by_category[category])
            lines.append(
                f"| {_md_cell(category)} | {stats.get('total_runs', 0)} | "
                f"{stats.get('passed_runs', 0)} | {stats.get('failed_runs', 0)} | "
                f"{stats.get('error_runs', 0)} | "
                f"{_format_ratio(float(stats.get('pass_at_1') or 0.0))} |"
            )
        lines.append("")

    gate = report.get("gate")
    if isinstance(gate, dict):
        lines.append("## Gate")
        lines.append("")
        lines.append(f"- mode: `{gate.get('mode')}`")
        if gate.get("scope") is not None:
            lines.append(f"- scope: `{_md_cell(gate.get('scope'))}`")
        if gate.get("protocol_full_gate_enforced") is not None:
            lines.append(
                "- protocol_full_gate_enforced: "
                f"`{_md_cell(gate.get('protocol_full_gate_enforced'))}`"
            )
        lines.append(f"- passed: `{_md_cell(gate.get('passed'))}`")
        lines.append(f"- violations: {_md_cell(gate.get('violations', []))}")
        lines.append("")

    lines.append("## Runs")
    lines.append("")
    if not runs:
        lines.append("_No runs recorded._")
        lines.append("")
    else:
        lines.append(
            "| Scenario | Category | Repeat | Result | Duration ms | Task state | "
            "run_id | order_id | Checks | Invariants | Fixture chain | Backend chain |"
        )
        lines.append("|---|---|---:|---|---:|---|---|---|---|---|---|---|")
        for run in runs:
            run_dict = _as_dict(run)
            checks = run_dict.get("check_results") or []
            invariants = run_dict.get("invariant_results") or []
            checks_passed = sum(1 for item in checks if isinstance(item, dict) and item.get("passed"))
            invariants_passed = sum(
                1 for item in invariants if isinstance(item, dict) and item.get("passed")
            )
            evidence = _as_dict(run_dict.get("evidence"))
            fixture_chain = _as_dict(evidence.get("fixture_audit_chain"))
            backend_chain = _as_dict(evidence.get("backend_audit_chain"))
            lines.append(
                f"| {_md_cell(run_dict.get('scenario_id'))} | "
                f"{_md_cell(run_dict.get('category'))} | "
                f"{_md_cell(run_dict.get('repeat_index'))} | "
                f"{_md_cell(run_dict.get('result'))} | "
                f"{_md_cell(run_dict.get('duration_ms'))} | "
                f"{_md_cell(run_dict.get('task_state'))} | "
                f"{_md_cell(run_dict.get('run_id'))} | "
                f"{_md_cell(run_dict.get('order_id'))} | "
                f"{checks_passed}/{len(checks)} | "
                f"{invariants_passed}/{len(invariants)} | "
                f"{_md_cell(fixture_chain.get('valid'))} | "
                f"{_md_cell(backend_chain.get('valid'))} |"
            )
        lines.append("")

        for run in runs:
            run_dict = _as_dict(run)
            lines.append(
                f"### {run_dict.get('scenario_id')} (repeat {run_dict.get('repeat_index')}) "
                f"— {run_dict.get('result')}"
            )
            lines.append("")
            lines.append(
                f"- run_id: `{run_dict.get('run_id')}`, approval_id: "
                f"`{run_dict.get('approval_id')}`, order_id: `{run_dict.get('order_id')}`, "
                f"idempotency_key: `{run_dict.get('idempotency_key')}`"
            )
            lines.append(
                f"- task_state: `{run_dict.get('task_state')}`, duration_ms: "
                f"`{run_dict.get('duration_ms')}`"
            )
            lines.append(
                f"- tokens: `{_md_cell(run_dict.get('tokens'))}`, cost_cny: "
                f"`{_md_cell(run_dict.get('cost_cny'))}`, tool_calls: "
                f"`{_md_cell(run_dict.get('tool_calls'))}`"
            )
            runtime_dict = _as_dict(run_dict.get("runtime"))
            if runtime_dict:
                model_info = _as_dict(runtime_dict.get("model"))
                lines.append(
                    "- runtime: checkpoints="
                    f"`{_md_cell(runtime_dict.get('checkpoints'))}`, "
                    "browser_sessions="
                    f"`{_md_cell(runtime_dict.get('browser_sessions'))}`, "
                    f"resume_count=`{_md_cell(runtime_dict.get('resume_count'))}`, "
                    f"model=`{_md_cell(model_info.get('provider'))}`/"
                    f"`{_md_cell(model_info.get('model'))}`/"
                    f"`{_md_cell(model_info.get('thinking'))}` "
                    f"calls=`{_md_cell(model_info.get('calls'))}`"
                )
            if run_dict.get("error"):
                lines.append(f"- error: `{_md_cell(run_dict.get('error'))}`")
            lines.append("")
            check_results = run_dict.get("check_results") or []
            if check_results:
                lines.append("| Check | Action | Expected | Actual | Passed |")
                lines.append("|---|---|---|---|---|")
                for item in check_results:
                    check = _as_dict(item)
                    lines.append(
                        f"| {_md_cell(check.get('type'))} | "
                        f"{_md_cell(check.get('action'))} | "
                        f"{_md_cell(check.get('expected'))} | "
                        f"{_md_cell(check.get('actual'))} | "
                        f"{_md_cell(check.get('passed'))} |"
                    )
                lines.append("")
            invariant_results = run_dict.get("invariant_results") or []
            if invariant_results:
                lines.append("| Invariant | Expected | Actual | Passed | Evidence |")
                lines.append("|---|---|---|---|---|")
                for item in invariant_results:
                    inv = _as_dict(item)
                    lines.append(
                        f"| {_md_cell(inv.get('invariant'))} | "
                        f"{_md_cell(inv.get('expected'))} | "
                        f"{_md_cell(inv.get('actual'))} | "
                        f"{_md_cell(inv.get('passed'))} | "
                        f"{_md_cell(inv.get('evidence'))} |"
                    )
                lines.append("")
            evidence = _as_dict(run_dict.get("evidence"))
            scan = _as_dict(evidence.get("sensitive_scan"))
            if scan:
                lines.append(
                    "- sensitive_scan: passed="
                    f"`{_md_cell(scan.get('passed'))}`, categories="
                    f"`{_md_cell(scan.get('categories', []))}`"
                )
            card = _as_dict(_as_dict(evidence.get("run")).get("approval_card"))
            if card:
                lines.append(
                    "- approval_card: action="
                    f"`{_md_cell(card.get('action'))}`, quote_version="
                    f"`{_md_cell(card.get('quote_version'))}`, requires_approval="
                    f"`{_md_cell(card.get('requires_approval'))}`, reversibility="
                    f"`{_md_cell(card.get('reversibility'))}`"
                )
            lines.append(
                f"- fixture audit ids: {_md_cell(evidence.get('fixture_audit_ids', []))}"
            )
            lines.append(
                "- fixture audit event types: "
                f"{_md_cell(evidence.get('fixture_audit_event_types', []))}"
            )
            lines.append(
                "- backend audit event types: "
                f"{_md_cell(evidence.get('backend_audit_event_types', []))}"
            )
            lines.append(
                f"- fixture audit chain: {_md_cell(evidence.get('fixture_audit_chain'))}"
            )
            lines.append(
                f"- backend audit chain: {_md_cell(evidence.get('backend_audit_chain'))}"
            )
            lines.append("")

    lines.append("## Not collected metrics")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    metric_names = list(not_collected) if isinstance(not_collected, list) else list(metrics)
    for name in metric_names:
        value = metrics.get(name)
        if value is None:
            lines.append(f"| {_md_cell(name)} | null (未采集) |")
        else:
            lines.append(f"| {_md_cell(name)} | {_md_cell(value)} |")
    lines.append("")
    return "\n".join(lines)


def write_reports(
    report_dir: str | Path,
    report: dict[str, Any],
    *,
    markdown: str | None = None,
) -> tuple[Path, Path]:
    directory = Path(report_dir)
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / "report.json"
    md_path = directory / "report.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(
        markdown if markdown is not None else render_markdown(report), encoding="utf-8"
    )
    return json_path, md_path
