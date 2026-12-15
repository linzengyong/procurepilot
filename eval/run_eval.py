from __future__ import annotations

import argparse
import sys
from pathlib import Path

from eval.loader import (
    DEFAULT_GATE_PATH,
    DEFAULT_SCENARIO_DIR,
    GateLoadError,
    ScenarioLoadError,
    filter_scenarios,
    load_gate,
    load_scenarios,
)
from eval.runner import (
    CiEnvironmentError,
    resolve_report_dir,
    run_ci_evaluation,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m eval.run_eval",
        description=(
            "ProcurePilot evaluation runner (M1b2: ci scripted vertical slice only; "
            "real mode is not implemented)"
        ),
    )
    parser.add_argument("--mode", required=True, choices=["ci", "real"])
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--report-dir", type=Path, default=None)
    parser.add_argument("--scenario-dir", type=Path, default=None)
    parser.add_argument("--tag", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.repeat < 1:
        print("eval error: --repeat must be >= 1", file=sys.stderr)
        return 2
    if args.mode == "real":
        print(
            "eval error: --mode real is not implemented in M1b2 "
            "(no real LLM/Playwright/RAG acceptance in this milestone)",
            file=sys.stderr,
        )
        return 2

    try:
        scenario_dir = args.scenario_dir or DEFAULT_SCENARIO_DIR
        scenarios = load_scenarios(scenario_dir)
        selected = filter_scenarios(scenarios, mode=args.mode, tag=args.tag)
        gate = load_gate(DEFAULT_GATE_PATH)
        report_dir = resolve_report_dir(args.report_dir)
        report, gate_passed, json_path, md_path = run_ci_evaluation(
            selected,
            repeat=args.repeat,
            report_dir=report_dir,
            gate=gate,
            mode=args.mode,
        )
    except (ScenarioLoadError, GateLoadError, CiEnvironmentError) as exc:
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
