from __future__ import annotations

import argparse
import sys
from pathlib import Path

from eval.loader import DEFAULT_GATE_PATH, GateLoadError, load_gate
from eval.rag_eval import (
    DEFAULT_RAG_DATASET_PATH,
    RagDatasetError,
    RagEvalConfigError,
    RagReportSecurityError,
    resolve_rag_report_dir,
    run_rag_evaluation,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m eval.run_rag_eval",
        description=(
            "ProcurePilot RAG QA baseline evaluation (10 answerable QA + 3 unanswerable; "
            "ci uses deterministic offline answerer + hash embedding, real uses DeepSeek "
            "via gateway + real embedding)"
        ),
    )
    parser.add_argument("--mode", required=True, choices=["ci", "real"])
    parser.add_argument("--report-dir", type=Path, default=None)
    parser.add_argument("--dataset", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        gate = load_gate(DEFAULT_GATE_PATH)
        report, gate_passed, json_path, md_path = run_rag_evaluation(
            mode=args.mode,
            report_dir=resolve_rag_report_dir(args.report_dir),
            dataset_path=args.dataset or DEFAULT_RAG_DATASET_PATH,
            gate=gate,
        )
    except (RagDatasetError, RagEvalConfigError, GateLoadError) as exc:
        print(f"rag eval error: {exc}", file=sys.stderr)
        return 2
    except RagReportSecurityError as exc:
        print(f"rag eval error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"rag eval error: {type(exc).__name__}", file=sys.stderr)
        return 2

    metrics = report.get("metrics", {})
    gate = report.get("gate", {})
    print(
        f"rag eval mode={args.mode} n_answerable={metrics.get('n_answerable')} "
        f"n_unanswerable={metrics.get('n_unanswerable')} "
        f"recall_at_5={metrics.get('recall_at_5')} "
        f"citation_accuracy={metrics.get('citation_accuracy')} "
        f"grounded_rate={metrics.get('grounded_rate')} "
        f"abstention_rate={metrics.get('abstention_rate')} "
        f"false_answer_count={metrics.get('false_answer_count')} "
        f"thresholds_met={report.get('thresholds_met')} "
        f"gate={'passed' if gate_passed else 'failed'}"
    )
    violations = gate.get("violations") if isinstance(gate, dict) else None
    if not gate_passed and isinstance(violations, list):
        for violation in violations:
            print(f"  gate violation: {violation}")
    print(f"report_json={json_path}")
    print(f"report_md={md_path}")
    return 0 if gate_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
