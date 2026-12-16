from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeGuard

from backend.app.config import Settings

SCHEMA_VERSION = "eval-summary-1.0"
SNAPSHOT_FILENAME = "eval_summary_snapshot.json"
SNAPSHOT_REPORT_NAME = "eval_summary_snapshot.json"
MAX_REPORT_BYTES = 5 * 1024 * 1024
MAX_SCAN_DEPTH = 3
MAX_SCAN_DIRS = 500
MAX_ROWS = 200

SNAPSHOT_SOURCE_LABEL = "内置示例快照（已验证结果摘要，本地暂无评测报告）"
LOCAL_SOURCE_LABEL = "本地最新评测报告"
MIXED_SOURCE_LABEL = "混合来源（部分本地评测报告，部分内置示例快照）"


@dataclass
class _LoadedReport:
    path: Path
    data: dict[str, Any]
    generated_at: str
    sort_timestamp: float


def _snapshot_path() -> Path:
    return Path(__file__).resolve().with_name(SNAPSHOT_FILENAME)


def _parse_generated_at(value: Any, path: Path) -> tuple[str, float]:
    fallback_ts = path.stat().st_mtime
    fallback_iso = datetime.fromtimestamp(fallback_ts, UTC).isoformat()
    if isinstance(value, str) and value.strip():
        cleaned = value.strip()
        try:
            parsed = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return cleaned[:64], parsed.timestamp()
        except ValueError:
            return fallback_iso, fallback_ts
    return fallback_iso, fallback_ts


def _safe_load_json(path: Path) -> dict[str, Any] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    if not path.is_file() or stat.st_size > MAX_REPORT_BYTES:
        return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            parsed = json.load(handle)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _iter_report_files(root: Path) -> list[Path]:
    try:
        if not root.is_dir():
            return []
    except OSError:
        return []
    found: list[Path] = []
    dirs_visited = 0
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack and dirs_visited < MAX_SCAN_DIRS:
        current, depth = stack.pop()
        dirs_visited += 1
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = entry.is_file(follow_symlinks=False)
            except OSError:
                continue
            if is_file and entry.name == "report.json":
                found.append(Path(entry.path))
            elif is_dir and depth + 1 <= MAX_SCAN_DEPTH:
                stack.append((Path(entry.path), depth + 1))
    return found


def _is_int(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> TypeGuard[int | float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_by_category(raw: Any) -> dict[str, dict[str, int]] | None:
    if not isinstance(raw, dict):
        return None
    result: dict[str, dict[str, int]] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        passed = value.get("passed_runs")
        total = value.get("total_runs")
        if not _is_int(passed) or not _is_int(total):
            continue
        result[key[:64]] = {"passed": int(passed), "total": int(total)}
    return result


def _main_section(
    report: _LoadedReport, *, mode: str
) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    data = report.data
    summary = data.get("summary")
    gate = data.get("gate")
    runs = data.get("runs")
    if not isinstance(summary, dict) or not isinstance(gate, dict):
        return None
    if not isinstance(runs, list):
        runs = []
    passed = summary.get("passed_runs")
    total = summary.get("total_runs")
    violations = summary.get("invariant_violations")
    gate_passed = gate.get("passed")
    if not _is_int(passed) or not _is_int(total):
        return None
    if not isinstance(gate_passed, bool):
        return None
    if not _is_int(violations):
        violations = 0
    by_category = _parse_by_category(summary.get("by_category"))
    if by_category is None:
        return None
    section: dict[str, Any] = {
        "mode": mode,
        "passed": int(passed),
        "total": int(total),
        "gate_passed": gate_passed,
        "by_category": by_category,
        "invariant_violations": int(violations),
    }
    if mode == "real":
        scope = gate.get("scope")
        section["scope"] = scope[:64] if isinstance(scope, str) and scope else "acceptance_subset"
    scenarios = _scenarios_from_runs(runs)
    return section, scenarios


def _safe_note(run: dict[str, Any]) -> str:
    parts: list[str] = []
    task_state = run.get("task_state")
    if isinstance(task_state, str) and task_state:
        parts.append(task_state[:64])
    stop_reason = run.get("stop_reason")
    if isinstance(stop_reason, str) and stop_reason and stop_reason != task_state:
        parts.append(stop_reason[:64])
    approval_decision = run.get("approval_decision")
    if isinstance(approval_decision, str) and approval_decision:
        parts.append(f"approval:{approval_decision[:32]}")
    error = run.get("error")
    if isinstance(error, dict):
        error_type = error.get("error_type")
        if isinstance(error_type, str) and error_type:
            parts.append(f"error:{error_type[:64]}")
    return "；".join(parts) if parts else "probe-only"


def _scenarios_from_runs(runs: list[Any]) -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = []
    for item in runs[:MAX_ROWS]:
        if not isinstance(item, dict):
            continue
        scenario_id = item.get("scenario_id")
        if not isinstance(scenario_id, str) or not scenario_id:
            scenario_id = item.get("scenario")
        if not isinstance(scenario_id, str) or not scenario_id:
            continue
        category = item.get("category")
        if not isinstance(category, str) or not category:
            category = "unknown"
        result = item.get("result")
        if result not in {"passed", "failed"}:
            result = "failed"
        duration = item.get("duration_ms")
        duration_ms = int(duration) if _is_number(duration) else 0
        tokens_raw = item.get("tokens")
        tokens = int(tokens_raw) if _is_int(tokens_raw) else None
        scenarios.append(
            {
                "scenario": scenario_id[:128],
                "category": category[:64],
                "result": result,
                "duration_ms": duration_ms,
                "tokens": tokens,
                "note": _safe_note(item)[:300],
            }
        )
    return scenarios


def _rag_section(report: _LoadedReport) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    data = report.data
    metrics = data.get("metrics")
    environment = data.get("environment")
    gate = data.get("gate")
    cases = data.get("cases")
    if not isinstance(metrics, dict) or not isinstance(cases, list):
        return None
    if not isinstance(environment, dict):
        environment = {}
    if not isinstance(gate, dict):
        gate = {}
    mode = data.get("mode")
    if mode not in {"ci", "real"}:
        env_mode = environment.get("mode")
        if env_mode not in {"ci", "real"}:
            return None
        mode = env_mode
    metric_fields = ("recall_at_5", "citation_accuracy", "grounded_rate", "abstention_rate")
    for field in metric_fields:
        if not _is_number(metrics.get(field)):
            return None
    thresholds_met = data.get("thresholds_met")
    if not isinstance(thresholds_met, bool):
        return None
    gate_passed = gate.get("passed")
    if not isinstance(gate_passed, bool):
        gate_passed = thresholds_met
    n_answerable = metrics.get("n_answerable")
    if not _is_int(n_answerable):
        n_answerable = environment.get("n_answerable")
    n_unanswerable = metrics.get("n_unanswerable")
    if not _is_int(n_unanswerable):
        n_unanswerable = environment.get("n_unanswerable")
    n_answerable = int(n_answerable) if _is_int(n_answerable) else 0
    n_unanswerable = int(n_unanswerable) if _is_int(n_unanswerable) else 0
    rag_cases = _rag_cases_from_cases(cases)
    abstained = sum(1 for row in rag_cases if row["abstained"])
    embedding_raw = environment.get("embedding")
    embedding_in: dict[str, Any] = embedding_raw if isinstance(embedding_raw, dict) else {}
    answerer_raw = environment.get("answerer")
    answerer_in: dict[str, Any] = answerer_raw if isinstance(answerer_raw, dict) else {}
    dimension_raw = embedding_in.get("dimension")
    embedding = {
        "provider": str(embedding_in.get("provider") or "unknown")[:64],
        "model": str(embedding_in.get("model") or "unknown")[:128],
        "dimension": int(dimension_raw) if _is_int(dimension_raw) else 0,
    }
    answerer = {
        "provider": str(answerer_in.get("provider") or "unknown")[:64],
        "model": str(answerer_in.get("model") or "unknown")[:128],
    }
    section = {
        "mode": mode,
        "gate_passed": gate_passed,
        "thresholds_met": thresholds_met,
        "recall_at_5": float(metrics["recall_at_5"]),
        "citation_accuracy": float(metrics["citation_accuracy"]),
        "grounded_rate": float(metrics["grounded_rate"]),
        "abstention_rate": float(metrics["abstention_rate"]),
        "n_answerable": n_answerable,
        "n_unanswerable": n_unanswerable,
        "abstained": abstained,
        "embedding": embedding,
        "answerer": answerer,
    }
    return section, rag_cases


def _rag_cases_from_cases(cases: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in cases[:MAX_ROWS]:
        if not isinstance(item, dict):
            continue
        case_id = item.get("id")
        question = item.get("question")
        if not isinstance(case_id, str) or not case_id:
            continue
        if not isinstance(question, str) or not question:
            continue
        expected = item.get("expected_answerable")
        answerable = item.get("observed_answerable")
        abstained = item.get("abstained")
        cited_raw = item.get("cited_chunk_ids")
        cited = (
            [str(chunk)[:160] for chunk in cited_raw if isinstance(chunk, str)][:20]
            if isinstance(cited_raw, list)
            else []
        )
        correct = item.get("correct_citations")
        citation_hit = bool(_is_int(correct) and int(correct) > 0)
        grounded_raw = item.get("grounded")
        grounded = grounded_raw if isinstance(grounded_raw, bool) else None
        abstention_reason = item.get("abstention_reason")
        rows.append(
            {
                "id": case_id[:128],
                "question": question[:1000],
                "category": str(item.get("category") or "unknown")[:64],
                "expected_answerable": bool(expected),
                "answerable": bool(answerable),
                "abstained": bool(abstained),
                "abstention_reason": (
                    str(abstention_reason)[:64]
                    if isinstance(abstention_reason, str) and abstention_reason
                    else None
                ),
                "cited_chunk_ids": cited,
                "citation_hit": citation_hit,
                "grounded": grounded,
            }
        )
    return rows


def _load_snapshot() -> dict[str, Any]:
    path = _snapshot_path()
    data = _safe_load_json(path)
    if data is None:
        data = {}
    generated_at, _ = _parse_generated_at(data.get("generated_at"), path) if path.exists() else (
        "1970-01-01T00:00:00+00:00",
        0.0,
    )
    raw_ci = data.get("ci")
    ci_raw: dict[str, Any] = raw_ci if isinstance(raw_ci, dict) else {}
    raw_real = data.get("real")
    real_raw: dict[str, Any] = raw_real if isinstance(raw_real, dict) else {}
    raw_rag = data.get("rag")
    rag_raw: dict[str, Any] = raw_rag if isinstance(raw_rag, dict) else {}
    raw_scenarios = data.get("scenarios")
    scenarios_raw: list[Any] = raw_scenarios if isinstance(raw_scenarios, list) else []
    raw_rag_cases = data.get("rag_cases")
    rag_cases_raw: list[Any] = raw_rag_cases if isinstance(raw_rag_cases, list) else []

    ci = {
        "source": "snapshot",
        "report": SNAPSHOT_REPORT_NAME,
        "generated_at": generated_at,
        "mode": "ci",
        "passed": int(ci_raw.get("passed", 0))
        if _is_int(ci_raw.get("passed"))
        else 0,
        "total": int(ci_raw.get("total", 0)) if _is_int(ci_raw.get("total")) else 0,
        "gate_passed": bool(ci_raw.get("gate_passed", False)),
        "by_category": _parse_by_category(
            {
                key: {"passed_runs": value.get("passed"), "total_runs": value.get("total")}
                for key, value in (ci_raw.get("by_category") or {}).items()
                if isinstance(value, dict)
            }
            if isinstance(ci_raw.get("by_category"), dict)
            else {}
        )
        or {},
        "invariant_violations": int(ci_raw.get("invariant_violations", 0))
        if _is_int(ci_raw.get("invariant_violations"))
        else 0,
    }
    real = {
        "source": "snapshot",
        "report": SNAPSHOT_REPORT_NAME,
        "generated_at": generated_at,
        "mode": "real",
        "scope": str(real_raw.get("scope") or "acceptance_subset")[:64],
        "passed": int(real_raw.get("passed", 0))
        if _is_int(real_raw.get("passed"))
        else 0,
        "total": int(real_raw.get("total", 0)) if _is_int(real_raw.get("total")) else 0,
        "gate_passed": bool(real_raw.get("gate_passed", False)),
        "by_category": _parse_by_category(
            {
                key: {"passed_runs": value.get("passed"), "total_runs": value.get("total")}
                for key, value in (real_raw.get("by_category") or {}).items()
                if isinstance(value, dict)
            }
            if isinstance(real_raw.get("by_category"), dict)
            else {}
        )
        or {},
        "invariant_violations": int(real_raw.get("invariant_violations", 0))
        if _is_int(real_raw.get("invariant_violations"))
        else 0,
    }
    raw_embedding = rag_raw.get("embedding")
    embedding_raw: dict[str, Any] = raw_embedding if isinstance(raw_embedding, dict) else {}
    raw_answerer = rag_raw.get("answerer")
    answerer_raw: dict[str, Any] = raw_answerer if isinstance(raw_answerer, dict) else {}
    rag = {
        "source": "snapshot",
        "report": SNAPSHOT_REPORT_NAME,
        "generated_at": generated_at,
        "mode": rag_raw.get("mode") if rag_raw.get("mode") in {"ci", "real"} else "ci",
        "gate_passed": bool(rag_raw.get("gate_passed", False)),
        "thresholds_met": bool(rag_raw.get("thresholds_met", False)),
        "recall_at_5": float(rag_raw.get("recall_at_5", 0.0))
        if _is_number(rag_raw.get("recall_at_5"))
        else 0.0,
        "citation_accuracy": float(rag_raw.get("citation_accuracy", 0.0))
        if _is_number(rag_raw.get("citation_accuracy"))
        else 0.0,
        "grounded_rate": float(rag_raw.get("grounded_rate", 0.0))
        if _is_number(rag_raw.get("grounded_rate"))
        else 0.0,
        "abstention_rate": float(rag_raw.get("abstention_rate", 0.0))
        if _is_number(rag_raw.get("abstention_rate"))
        else 0.0,
        "n_answerable": int(rag_raw.get("n_answerable", 0))
        if _is_int(rag_raw.get("n_answerable"))
        else 0,
        "n_unanswerable": int(rag_raw.get("n_unanswerable", 0))
        if _is_int(rag_raw.get("n_unanswerable"))
        else 0,
        "abstained": int(rag_raw.get("abstained", 0))
        if _is_int(rag_raw.get("abstained"))
        else 0,
        "embedding": {
            "provider": str(embedding_raw.get("provider") or "unknown")[:64],
            "model": str(embedding_raw.get("model") or "unknown")[:128],
            "dimension": int(embedding_raw.get("dimension", 0))
            if _is_int(embedding_raw.get("dimension"))
            else 0,
        },
        "answerer": {
            "provider": str(answerer_raw.get("provider") or "unknown")[:64],
            "model": str(answerer_raw.get("model") or "unknown")[:128],
        },
    }
    scenarios = _sanitize_snapshot_scenarios(scenarios_raw)
    rag_cases = _sanitize_snapshot_rag_cases(rag_cases_raw)
    return {
        "ci": ci,
        "real": real,
        "rag": rag,
        "scenarios": scenarios,
        "rag_cases": rag_cases,
    }


def _sanitize_snapshot_scenarios(raw: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in raw[:MAX_ROWS]:
        if not isinstance(item, dict):
            continue
        scenario = item.get("scenario")
        if not isinstance(scenario, str) or not scenario:
            continue
        category = item.get("category")
        result = item.get("result")
        duration = item.get("duration_ms")
        tokens = item.get("tokens")
        note = item.get("note")
        rows.append(
            {
                "scenario": scenario[:128],
                "category": str(category or "unknown")[:64],
                "result": result if result in {"passed", "failed"} else "failed",
                "duration_ms": int(duration) if _is_number(duration) else 0,
                "tokens": int(tokens) if _is_int(tokens) else None,
                "note": str(note or "")[:300],
            }
        )
    return rows


def _sanitize_snapshot_rag_cases(raw: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in raw[:MAX_ROWS]:
        if not isinstance(item, dict):
            continue
        case_id = item.get("id")
        question = item.get("question")
        if not isinstance(case_id, str) or not case_id:
            continue
        if not isinstance(question, str) or not question:
            continue
        cited_raw = item.get("cited_chunk_ids")
        cited = (
            [str(chunk)[:160] for chunk in cited_raw if isinstance(chunk, str)][:20]
            if isinstance(cited_raw, list)
            else []
        )
        grounded_raw = item.get("grounded")
        rows.append(
            {
                "id": case_id[:128],
                "question": question[:1000],
                "category": str(item.get("category") or "unknown")[:64],
                "expected_answerable": bool(item.get("expected_answerable")),
                "answerable": bool(item.get("answerable")),
                "abstained": bool(item.get("abstained")),
                "abstention_reason": (
                    str(item.get("abstention_reason"))[:64]
                    if isinstance(item.get("abstention_reason"), str)
                    and item.get("abstention_reason")
                    else None
                ),
                "cited_chunk_ids": cited,
                "citation_hit": bool(item.get("citation_hit")),
                "grounded": grounded_raw if isinstance(grounded_raw, bool) else None,
            }
        )
    return rows


def build_eval_summary(settings: Settings) -> dict[str, Any]:
    root = Path(settings.eval_reports_dir)
    snapshot = _load_snapshot()
    latest_ci = latest_real = latest_rag = None
    ci_local: dict[str, Any] | None = None
    real_local: dict[str, Any] | None = None
    rag_local: dict[str, Any] | None = None
    scenarios_local: list[dict[str, Any]] | None = None
    rag_cases_local: list[dict[str, Any]] | None = None

    try:
        for path in _iter_report_files(root):
            data = _safe_load_json(path)
            if data is None:
                continue
            schema = data.get("schema_version")
            generated_at, sort_ts = _parse_generated_at(data.get("generated_at"), path)
            loaded = _LoadedReport(
                path=path, data=data, generated_at=generated_at, sort_timestamp=sort_ts
            )
            try:
                if schema in {"1.0", "1.1"}:
                    mode = data.get("mode")
                    if mode == "ci":
                        parsed = _main_section(loaded, mode="ci")
                        if parsed is None:
                            continue
                        if latest_ci is None or sort_ts > latest_ci.sort_timestamp:
                            latest_ci = loaded
                            ci_local = {
                                "source": "local_report",
                                "report": path.parent.name[:128] or "report",
                                "generated_at": generated_at,
                                **parsed[0],
                            }
                            scenarios_local = parsed[1]
                    elif mode == "real":
                        parsed = _main_section(loaded, mode="real")
                        if parsed is None:
                            continue
                        if latest_real is None or sort_ts > latest_real.sort_timestamp:
                            latest_real = loaded
                            real_local = {
                                "source": "local_report",
                                "report": path.parent.name[:128] or "report",
                                "generated_at": generated_at,
                                **parsed[0],
                            }
                elif schema == "rag-eval-1.0":
                    parsed = _rag_section(loaded)
                    if parsed is None:
                        continue
                    if latest_rag is None or sort_ts > latest_rag.sort_timestamp:
                        latest_rag = loaded
                        rag_local = {
                            "source": "local_report",
                            "report": path.parent.name[:128] or "report",
                            "generated_at": generated_at,
                            **parsed[0],
                        }
                        rag_cases_local = parsed[1]
            except Exception:
                continue
    except Exception:
        pass

    ci = ci_local or snapshot["ci"]
    real = real_local or snapshot["real"]
    rag = rag_local or snapshot["rag"]
    scenarios = scenarios_local if ci_local is not None else snapshot["scenarios"]
    rag_cases = rag_cases_local if rag_local is not None else snapshot["rag_cases"]

    local_flags = [
        ci["source"] == "local_report",
        real["source"] == "local_report",
        rag["source"] == "local_report",
    ]
    if all(local_flags):
        source = "local_reports"
        source_label = LOCAL_SOURCE_LABEL
    elif not any(local_flags):
        source = "snapshot"
        source_label = SNAPSHOT_SOURCE_LABEL
    else:
        source = "mixed"
        source_label = MIXED_SOURCE_LABEL

    return {
        "schema_version": SCHEMA_VERSION,
        "source": source,
        "source_label": source_label,
        "ci": ci,
        "real": real,
        "rag": rag,
        "scenarios": scenarios,
        "rag_cases": rag_cases,
    }
