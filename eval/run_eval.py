from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from eval.loader import (
    DEFAULT_GATE_PATH,
    DEFAULT_SCENARIO_DIR,
    GateLoadError,
    ScenarioLoadError,
    filter_scenarios,
    load_gate,
    load_scenarios,
)
from eval.report import RagReportLinkError, load_rag_report_link
from eval.runner import (
    CiEnvironmentError,
    resolve_report_dir,
    run_ci_evaluation,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m eval.run_eval",
        description=(
            "ProcurePilot evaluation runner (M2b: ci scripted+Chromium runtime slice; "
            "real mode runs the selected DeepSeek acceptance subset)"
        ),
    )
    parser.add_argument("--mode", required=True, choices=["ci", "real"])
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--report-dir", type=Path, default=None)
    parser.add_argument("--scenario-dir", type=Path, default=None)
    parser.add_argument("--tag", default=None)
    parser.add_argument(
        "--rag-report",
        type=Path,
        default=None,
        help="optional rag-eval-1.0 report.json whose metrics are linked into metrics",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.repeat < 1:
        print("eval error: --repeat must be >= 1", file=sys.stderr)
        return 2

    try:
        scenario_dir = args.scenario_dir or DEFAULT_SCENARIO_DIR
        scenarios = load_scenarios(scenario_dir)
        selected = filter_scenarios(scenarios, mode=args.mode, tag=args.tag)
        gate = load_gate(DEFAULT_GATE_PATH)
        rag_metrics: dict[str, Any] | None = None
        if args.rag_report is not None:
            rag_metrics = load_rag_report_link(args.rag_report)
        report_dir = resolve_report_dir(args.report_dir)
        report, gate_passed, json_path, md_path = run_ci_evaluation(
            selected,
            repeat=args.repeat,
            report_dir=report_dir,
            gate=gate,
            mode=args.mode,
            rag_metrics=rag_metrics,
        )
    except (
        ScenarioLoadError,
        GateLoadError,
        CiEnvironmentError,
        RagReportLinkError,
    ) as exc:
        print(f"eval error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"eval error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    summary = report.get("summary", {})
    print(
        f"eval mode={args.mode} total_runs={summary.get('total_runs')} "
        f"passed_runs={summary.get('passed_runs')} failed_runs={summary.get('failed_runs')} "
        f"error_runs={summary.get('error_runs')} pass_at_1={summary.get('pass_at_1')} "
        f"pass_at_k={summary.get('pass_at_k')} k={summary.get('k')} "
        f"flaky={summary.get('flaky')} "
        f"invariant_violations={summary.get('invariant_violations')}"
    )
    runs = report.get("runs")
    if isinstance(runs, list):
        for run in runs:
            if isinstance(run, dict):
                print(
                    f"  {run.get('scenario_id')} repeat={run.get('repeat_index')} "
                    f"result={run.get('result')} duration_ms={run.get('duration_ms')}"
                )
    metrics_raw = report.get("metrics")
    metrics: dict[str, Any] = metrics_raw if isinstance(metrics_raw, dict) else {}
    print(
        "metrics "
        f"task_success_rate={metrics.get('task_success_rate')} "
        f"tokens={metrics.get('tokens')} cost_cny={metrics.get('cost_cny')} "
        f"tool_calls={metrics.get('tool_calls')} "
        f"toctou_blocked={metrics.get('toctou_blocked')} "
        f"rag_source_mode={metrics.get('rag_source_mode')} "
        f"rag_gate_passed={metrics.get('rag_gate_passed')} "
        f"not_collected={report.get('not_collected')}"
    )
    print(f"gate={'passed' if gate_passed else 'failed'}")
    if not gate_passed:
        gate_obj = report.get("gate")
        if isinstance(gate_obj, dict):
            violations = gate_obj.get("violations")
            if isinstance(violations, list):
                for violation in violations:
                    print(f"  gate violation: {violation}")
    print(f"report_json={json_path}")
    print(f"report_md={md_path}")
    return 0 if gate_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
