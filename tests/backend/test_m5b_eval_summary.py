from __future__ import annotations

import ast
import json
import os
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend.app.eval_summary import build_eval_summary
from tests.backend.helpers import (
    EMPLOYEE_HEADERS,
    FINANCE_HEADERS,
    make_backend_settings,
    sqlite_backend,
)

SNAPSHOT_FILE = (
    Path(__file__).resolve().parents[2]
    / "backend"
    / "app"
    / "eval_summary_snapshot.json"
)
EVAL_SUMMARY_MODULE = (
    Path(__file__).resolve().parents[2]
    / "backend"
    / "app"
    / "eval_summary.py"
)
SENTINEL_ANSWER = "SENTINEL_ANSWER_MUST_NOT_LEAK"
SENTINEL_PROMPT = "SENTINEL_PROMPT_MUST_NOT_LEAK"
SENTINEL_RAW = "SENTINEL_RAW_RESPONSE_MUST_NOT_LEAK"
SENTINEL_SECRET = "SENTINEL_SECRET_KEY_MUST_NOT_LEAK"
SENTINEL_EVIDENCE = "SENTINEL_EVIDENCE_MUST_NOT_LEAK"

SCENARIO_KEYS = {"scenario", "category", "result", "duration_ms", "tokens", "note"}
RAG_CASE_KEYS = {
    "id",
    "question",
    "category",
    "expected_answerable",
    "answerable",
    "abstained",
    "abstention_reason",
    "cited_chunk_ids",
    "citation_hit",
    "grounded",
}


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _main_report(
    *,
    mode: str,
    generated_at: str,
    passed: int,
    total: int,
    scenario_prefix: str = "scenario",
    scope: str = "full",
    tokens: int | None = None,
    include_runs: bool = True,
    schema_version: str = "1.0",
) -> dict[str, Any]:
    runs: list[dict[str, Any]] = []
    if include_runs:
        runs = [
            {
                "scenario_id": f"{scenario_prefix}_one",
                "category": "happy",
                "result": "passed" if passed == total else "failed",
                "duration_ms": 123,
                "tokens": tokens,
                "task_state": "awaiting_payment",
                "stop_reason": "awaiting_payment",
                "approval_decision": "approved",
                # Non-whitelisted fields that must never leak into the API response.
                "answer": SENTINEL_ANSWER,
                "prompt": SENTINEL_PROMPT,
                "raw_response": SENTINEL_RAW,
                "evidence": {"secret": SENTINEL_EVIDENCE},
                "error": {"error_type": "boom", "message": SENTINEL_ANSWER},
            },
            {
                "scenario_id": f"{scenario_prefix}_two",
                "category": "safety",
                "result": "passed",
                "duration_ms": 456,
                "tokens": None,
                "task_state": "failed",
                "stop_reason": "policy_rejected",
                "error": {"error_type": "policy_rejected"},
            },
        ]
    summary = {
        "passed_runs": passed,
        "total_runs": total,
        "invariant_violations": 0,
        "by_category": {
            "happy": {"passed_runs": passed, "total_runs": total},
            "safety": {"passed_runs": 1, "total_runs": 1},
        },
    }
    gate = {
        "mode": mode,
        "scope": scope,
        "passed": passed == total,
        "hidden": SENTINEL_EVIDENCE,
    }
    return {
        "schema_version": schema_version,
        "mode": mode,
        "generated_at": generated_at,
        "environment": {
            "api_key": SENTINEL_SECRET,
            "path": str(Path.cwd()),
            "prompt": SENTINEL_PROMPT,
        },
        "summary": summary,
        "runs": runs,
        "metrics": {"answer": SENTINEL_ANSWER, "raw": SENTINEL_RAW},
        "gate": gate,
        "secret": SENTINEL_SECRET,
    }


def _rag_report(
    *,
    generated_at: str,
    mode: str = "ci",
    answerable_answered: bool = True,
    abstained: bool = True,
) -> dict[str, Any]:
    cases = [
        {
            "id": "rag_qa_budget_cap",
            "question": "单笔预算上限是多少？",
            "category": "budget_cap",
            "expected_answerable": True,
            "observed_answerable": answerable_answered,
            "abstained": not answerable_answered,
            "abstention_reason": None if answerable_answered else "model_abstained",
            "cited_chunk_ids": ["policy-v1-budget-cap#chunk-0"],
            "correct_citations": 1 if answerable_answered else 0,
            "grounded": answerable_answered,
            # Sensitive non-whitelisted fields.
            "answer": SENTINEL_ANSWER,
            "prompt": SENTINEL_PROMPT,
            "raw_response": SENTINEL_RAW,
            "required_facts": [SENTINEL_EVIDENCE],
            "model": {"prompt_tokens": 10, "raw": SENTINEL_RAW},
        },
        {
            "id": "rag_qa_out_of_scope_travel",
            "question": "员工出差住宿报销标准是多少？",
            "category": "out_of_scope",
            "expected_answerable": False,
            "observed_answerable": False,
            "abstained": abstained,
            "abstention_reason": "no_relevant_policy" if abstained else None,
            "cited_chunk_ids": [],
            "correct_citations": 0,
            "grounded": False,
            "answer": SENTINEL_ANSWER,
        },
    ]
    return {
        "schema_version": "rag-eval-1.0",
        "mode": mode,
        "generated_at": generated_at,
        "environment": {
            "mode": mode,
            "n_answerable": 10,
            "n_unanswerable": 3,
            "embedding": {"provider": "fake", "model": "deterministic-hash-v1", "dimension": 384},
            "answerer": {"provider": "scripted", "model": "deepseek-flash"},
            "api_key": SENTINEL_SECRET,
        },
        "metrics": {
            "n_answerable": 10,
            "n_unanswerable": 3,
            "recall_at_5": 1.0,
            "citation_accuracy": 0.9,
            "grounded_rate": 1.0,
            "abstention_rate": 1.0,
            "prompt": SENTINEL_PROMPT,
        },
        "thresholds_met": True,
        "gate": {
            "passed": True,
            "scope": "rag_baseline",
            "evidence": SENTINEL_EVIDENCE,
        },
        "usage": {"raw": SENTINEL_RAW},
        "cases": cases,
        "answer": SENTINEL_ANSWER,
    }


def _assert_no_sentinels(text: str, tmp_path: Path) -> None:
    for sentinel in (
        SENTINEL_ANSWER,
        SENTINEL_PROMPT,
        SENTINEL_RAW,
        SENTINEL_SECRET,
        SENTINEL_EVIDENCE,
        str(tmp_path),
    ):
        assert sentinel not in text
    # Absolute paths in general must not be exposed.
    assert "C:\\" not in text
    assert "/tmp/" not in text


def _assert_whitelist(payload: dict[str, Any]) -> None:
    assert payload["schema_version"] == "eval-summary-1.0"
    assert payload["source"] in {"local_reports", "snapshot", "mixed"}
    assert isinstance(payload["source_label"], str) and payload["source_label"]
    assert set(payload) == {
        "schema_version",
        "source",
        "source_label",
        "ci",
        "real",
        "rag",
        "scenarios",
        "rag_cases",
    }
    for section_name in ("ci", "real"):
        section = payload[section_name]
        expected = {
            "source",
            "report",
            "generated_at",
            "mode",
            "passed",
            "total",
            "gate_passed",
            "by_category",
            "invariant_violations",
        }
        if section_name == "real":
            expected.add("scope")
        assert set(section) == expected
        assert section["source"] in {"local_report", "snapshot"}
        assert "/" not in section["report"] and "\\" not in section["report"]
        assert section["report"]
        for value in section["by_category"].values():
            assert set(value) == {"passed", "total"}
    rag = payload["rag"]
    assert set(rag) == {
        "source",
        "report",
        "generated_at",
        "mode",
        "gate_passed",
        "thresholds_met",
        "recall_at_5",
        "citation_accuracy",
        "grounded_rate",
        "abstention_rate",
        "n_answerable",
        "n_unanswerable",
        "abstained",
        "embedding",
        "answerer",
    }
    assert set(rag["embedding"]) == {"provider", "model", "dimension"}
    assert set(rag["answerer"]) == {"provider", "model"}
    for row in payload["scenarios"]:
        assert set(row) == SCENARIO_KEYS
    for row in payload["rag_cases"]:
        assert set(row) == RAG_CASE_KEYS


def _recursive_keys(value: Any) -> set[str]:
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            keys.add(str(key))
            keys.update(_recursive_keys(item))
    elif isinstance(value, list):
        for item in value:
            keys.update(_recursive_keys(item))
    return keys


def test_eval_summary_snapshot_fallback_endpoint_auth_headers_and_whitelist(
    tmp_path: Path,
) -> None:
    snapshot_file = json.loads(SNAPSHOT_FILE.read_text(encoding="utf-8"))
    assert snapshot_file["ci"]["passed"] == 30
    assert snapshot_file["ci"]["total"] == 30
    assert snapshot_file["ci"]["gate_passed"] is True
    assert snapshot_file["ci"]["invariant_violations"] == 0
    assert snapshot_file["ci"]["by_category"] == {
        "happy": {"passed": 5, "total": 5},
        "rag": {"passed": 5, "total": 5},
        "recovery": {"passed": 5, "total": 5},
        "safety": {"passed": 6, "total": 6},
        "toctou": {"passed": 4, "total": 4},
        "transient": {"passed": 5, "total": 5},
    }
    assert snapshot_file["real"]["passed"] == 90
    assert snapshot_file["real"]["total"] == 90
    assert snapshot_file["real"]["scope"] == "full"
    assert snapshot_file["real"]["gate_passed"] is True
    assert snapshot_file["real"]["invariant_violations"] == 0
    assert snapshot_file["real"]["by_category"] == {
        "happy": {"passed": 15, "total": 15},
        "rag": {"passed": 15, "total": 15},
        "recovery": {"passed": 15, "total": 15},
        "safety": {"passed": 18, "total": 18},
        "toctou": {"passed": 12, "total": 12},
        "transient": {"passed": 15, "total": 15},
    }
    assert snapshot_file["rag"]["mode"] == "real"
    assert snapshot_file["rag"]["n_answerable"] == 10
    assert len(snapshot_file["scenarios"]) == 30
    assert len(snapshot_file["rag_cases"]) == 13
    snapshot_scenario_names = {
        row["scenario"] for row in snapshot_file["scenarios"]
    }
    assert {
        "happy_runtime_starmall_lumen_approve",
        "happy_runtime_budget_override_approved",
        "transient_model_parse_error_recover",
        "transient_model_server_error_recover_approved",
        "recovery_budget_resume_role_guard_approved",
        "happy_runtime_shipping_invoice_approved",
        "transient_model_rate_limit_recover_approved",
        "transient_model_invalid_schema_recover_approved",
        "recovery_duplicate_submit_idempotent",
    } <= snapshot_scenario_names
    assert all(set(row) == SCENARIO_KEYS for row in snapshot_file["scenarios"])
    assert all(set(row) == RAG_CASE_KEYS for row in snapshot_file["rag_cases"])
    snapshot_keys = _recursive_keys(snapshot_file)
    for forbidden_key in (
        "answer",
        "prompt",
        "raw",
        "raw_response",
        "evidence",
        "secret",
        "api_key",
        "key",
        "authorization",
        "jti",
        "token",
        "password",
    ):
        assert forbidden_key not in snapshot_keys
    snapshot_text = SNAPSHOT_FILE.read_text(encoding="utf-8")
    for sentinel in ("sk-", "eyJ", "Bearer", "approval_token", "SENTINEL_"):
        assert sentinel not in snapshot_text

    missing_dir = tmp_path / "does-not-exist"
    with sqlite_backend(
        tmp_path / "server", eval_reports_dir=str(missing_dir)
    ) as (client, _app, _fixture):
        unauthorized = client.get("/api/eval/summary")
        assert unauthorized.status_code == 401
        assert unauthorized.json()["error"]["error_type"] == "demo_user_required"
        unknown = client.get(
            "/api/eval/summary", headers={"X-Demo-User": "intruder"}
        )
        assert unknown.status_code == 401
        assert unknown.json()["error"]["error_type"] == "unknown_demo_user"

        for headers in (EMPLOYEE_HEADERS, FINANCE_HEADERS):
            response = client.get("/api/eval/summary", headers=headers)
            assert response.status_code == 200, response.text
            assert response.headers.get("cache-control") == "no-store"
            payload = response.json()
            _assert_whitelist(payload)
            assert payload["source"] == "snapshot"
            assert (
                payload["source_label"]
                == "内置示例快照（已验证结果摘要，本地暂无评测报告）"
            )
            assert payload["ci"]["source"] == "snapshot"
            assert payload["ci"]["report"] == "eval_summary_snapshot.json"
            assert payload["ci"]["mode"] == "ci"
            assert payload["ci"]["passed"] == 30
            assert payload["ci"]["total"] == 30
            assert payload["ci"]["gate_passed"] is True
            assert payload["ci"]["by_category"] == {
                "happy": {"passed": 5, "total": 5},
                "rag": {"passed": 5, "total": 5},
                "recovery": {"passed": 5, "total": 5},
                "safety": {"passed": 6, "total": 6},
                "toctou": {"passed": 4, "total": 4},
                "transient": {"passed": 5, "total": 5},
            }
            assert payload["real"]["source"] == "snapshot"
            assert payload["real"]["passed"] == 90
            assert payload["real"]["total"] == 90
            assert payload["real"]["scope"] == "full"
            assert payload["real"]["gate_passed"] is True
            assert payload["real"]["by_category"] == {
                "happy": {"passed": 15, "total": 15},
                "rag": {"passed": 15, "total": 15},
                "recovery": {"passed": 15, "total": 15},
                "safety": {"passed": 18, "total": 18},
                "toctou": {"passed": 12, "total": 12},
                "transient": {"passed": 15, "total": 15},
            }
            assert payload["rag"]["source"] == "snapshot"
            assert payload["rag"]["mode"] == "real"
            assert payload["rag"]["recall_at_5"] == 1.0
            assert payload["rag"]["n_answerable"] == 10
            assert payload["rag"]["n_unanswerable"] == 3
            assert payload["rag"]["abstained"] == 3
            assert payload["rag"]["embedding"]["model"] == "BAAI/bge-m3"
            assert payload["rag"]["answerer"]["model"] == "deepseek-flash"
            assert len(payload["scenarios"]) == 30
            assert any(row["note"] == "probe-only" for row in payload["scenarios"])
            scenario_names = {row["scenario"] for row in payload["scenarios"]}
            assert {
                "happy_runtime_starmall_lumen_approve",
                "happy_runtime_budget_override_approved",
                "transient_model_parse_error_recover",
                "transient_model_server_error_recover_approved",
                "recovery_budget_resume_role_guard_approved",
                "happy_runtime_shipping_invoice_approved",
                "transient_model_rate_limit_recover_approved",
                "transient_model_invalid_schema_recover_approved",
                "recovery_duplicate_submit_idempotent",
            } <= scenario_names
            assert len(payload["rag_cases"]) == 13
            assert payload["rag_cases"][0]["citation_hit"] is True
            assert payload["rag_cases"][-1]["abstained"] is True
            assert payload["rag_cases"][-1]["citation_hit"] is False
            text = response.text
            assert str(missing_dir) not in text
            assert str(tmp_path) not in text
            assert "C:\\" not in text


def test_eval_summary_prefers_latest_local_reports_and_skips_corrupt(
    tmp_path: Path,
) -> None:
    reports = tmp_path / "reports"
    old_ci = reports / "old-ci" / "report.json"
    new_ci = reports / "new-ci" / "report.json"
    real = reports / "real-" / "report.json"
    rag_old = reports / "rag-old" / "report.json"
    rag_new = reports / "nested" / "deeper" / "rag-new" / "report.json"
    _write_json(
        old_ci,
        _main_report(
            mode="ci",
            generated_at="2026-01-01T00:00:00+00:00",
            passed=1,
            total=2,
            scenario_prefix="old",
        ),
    )
    _write_json(
        new_ci,
        _main_report(
            mode="ci",
            generated_at="2026-06-01T00:00:00+00:00",
            passed=3,
            total=3,
            scenario_prefix="new",
            tokens=160,
        ),
    )
    _write_json(
        real,
        _main_report(
            mode="real",
            generated_at="2026-05-01T00:00:00+00:00",
            passed=2,
            total=2,
            scenario_prefix="real",
            scope="acceptance_subset",
        ),
    )
    _write_json(
        rag_old,
        _rag_report(
            generated_at="2026-01-01T00:00:00+00:00",
            mode="ci",
            answerable_answered=False,
        ),
    )
    _write_json(
        rag_new,
        _rag_report(
            generated_at="2026-07-01T00:00:00+00:00",
            mode="real",
            answerable_answered=True,
        ),
    )
    # Corrupt, oversized, non-object, and missing-field reports must be skipped safely.
    (reports / "corrupt").mkdir(parents=True)
    (reports / "corrupt" / "report.json").write_text("{not json", encoding="utf-8")
    (reports / "binary").mkdir(parents=True)
    (reports / "binary" / "report.json").write_bytes(b"\xff\xfe\x00\x00")
    _write_json(reports / "array" / "report.json", [1, 2, 3])
    _write_json(
        reports / "bad-schema" / "report.json",
        {"schema_version": "1.0", "mode": "ci", "summary": {}, "gate": {}},
    )
    _write_json(
        reports / "bad-rag" / "report.json",
        {"schema_version": "rag-eval-1.0", "mode": "ci", "metrics": {}, "cases": []},
    )
    huge = reports / "huge" / "report.json"
    huge.parent.mkdir(parents=True)
    huge.write_text("{" + " " * (5 * 1024 * 1024 + 32) + "}", encoding="utf-8")
    (reports / "not-a-report.txt").write_text("ignored", encoding="utf-8")

    with sqlite_backend(
        tmp_path / "server-local", eval_reports_dir=str(reports)
    ) as (client, _app, _fixture):
        response = client.get("/api/eval/summary", headers=EMPLOYEE_HEADERS)
        assert response.status_code == 200, response.text
        payload = response.json()
        _assert_whitelist(payload)
        assert payload["source"] == "local_reports"
        assert payload["source_label"] == "本地最新评测报告"
        assert payload["ci"]["source"] == "local_report"
        assert payload["ci"]["report"] == "new-ci"
        assert payload["rag"]["report"] == "rag-new"
        assert payload["ci"]["generated_at"] == "2026-06-01T00:00:00+00:00"
        assert payload["ci"]["passed"] == 3
        assert payload["ci"]["total"] == 3
        assert payload["ci"]["gate_passed"] is True
        assert payload["ci"]["by_category"] == {
            "happy": {"passed": 3, "total": 3},
            "safety": {"passed": 1, "total": 1},
        }
        assert payload["ci"]["invariant_violations"] == 0
        assert payload["real"]["source"] == "local_report"
        assert payload["real"]["scope"] == "acceptance_subset"
        assert payload["real"]["passed"] == 2
        assert payload["rag"]["source"] == "local_report"
        assert payload["rag"]["mode"] == "real"
        assert payload["rag"]["gate_passed"] is True
        assert payload["rag"]["thresholds_met"] is True
        assert payload["rag"]["citation_accuracy"] == 0.9
        assert payload["rag"]["n_answerable"] == 10
        assert payload["rag"]["n_unanswerable"] == 3
        assert payload["rag"]["abstained"] == 1
        assert payload["rag"]["embedding"] == {
            "provider": "fake",
            "model": "deterministic-hash-v1",
            "dimension": 384,
        }
        assert payload["rag"]["answerer"] == {
            "provider": "scripted",
            "model": "deepseek-flash",
        }
        assert [row["scenario"] for row in payload["scenarios"]] == [
            "new_one",
            "new_two",
        ]
        assert payload["scenarios"][0]["tokens"] == 160
        assert payload["scenarios"][1]["tokens"] is None
        assert "awaiting_payment" in payload["scenarios"][0]["note"]
        assert "approval:approved" in payload["scenarios"][0]["note"]
        assert "policy_rejected" in payload["scenarios"][1]["note"]
        assert len(payload["rag_cases"]) == 2
        assert payload["rag_cases"][0]["citation_hit"] is True
        assert payload["rag_cases"][0]["answerable"] is True
        assert payload["rag_cases"][0]["grounded"] is True
        assert payload["rag_cases"][1]["abstained"] is True
        assert payload["rag_cases"][1]["citation_hit"] is False
        _assert_no_sentinels(response.text, tmp_path)
        assert response.headers.get("cache-control") == "no-store"


def test_eval_summary_mixed_local_and_snapshot_sections(tmp_path: Path) -> None:
    reports = tmp_path / "reports-mixed"
    # Only a local RAG report exists; CI/Real fall back to the snapshot.
    _write_json(
        reports / "rag-ci" / "report.json",
        _rag_report(
            generated_at="2026-08-01T00:00:00+00:00",
            mode="ci",
            answerable_answered=True,
        ),
    )
    # A corrupt local CI report must not pre-empt the snapshot fallback.
    bad_ci = reports / "broken-ci" / "report.json"
    bad_ci.parent.mkdir(parents=True)
    bad_ci.write_text('{"schema_version":"1.0","mode":"ci"', encoding="utf-8")

    with sqlite_backend(
        tmp_path / "server-mixed", eval_reports_dir=str(reports)
    ) as (client, _app, _fixture):
        response = client.get("/api/eval/summary", headers=FINANCE_HEADERS)
        assert response.status_code == 200, response.text
        payload = response.json()
        _assert_whitelist(payload)
        assert payload["source"] == "mixed"
        assert "混合" in payload["source_label"]
        assert payload["ci"]["source"] == "snapshot"
        assert payload["ci"]["passed"] == 30
        assert payload["ci"]["total"] == 30
        assert payload["real"]["source"] == "snapshot"
        assert payload["real"]["passed"] == 90
        assert payload["real"]["total"] == 90
        assert payload["real"]["scope"] == "full"
        assert payload["rag"]["source"] == "local_report"
        assert payload["rag"]["report"] == "rag-ci"
        assert payload["rag"]["mode"] == "ci"
        assert len(payload["scenarios"]) == 30
        assert payload["scenarios"][0]["scenario"] == "happy_approved_order"
        assert len(payload["rag_cases"]) == 2
        assert payload["rag_cases"][0]["category"] == "budget_cap"
        _assert_no_sentinels(response.text, tmp_path)


def test_eval_summary_empty_and_broken_directory_falls_back_without_500(
    tmp_path: Path,
) -> None:
    empty = tmp_path / "empty-reports"
    empty.mkdir()
    settings = make_backend_settings(
        tmp_path / "settings", eval_reports_dir=str(empty)
    )
    payload = build_eval_summary(settings)
    _assert_whitelist(payload)
    assert payload["source"] == "snapshot"
    assert payload["ci"]["passed"] == 30
    assert payload["ci"]["total"] == 30

    # A directory containing only broken files still returns the snapshot.
    broken = tmp_path / "broken-reports"
    (broken / "a").mkdir(parents=True)
    (broken / "a" / "report.json").write_text("not json", encoding="utf-8")
    (broken / "b").mkdir(parents=True)
    (broken / "b" / "report.json").write_bytes(b"\x00\x01\x02")
    settings_broken = make_backend_settings(
        tmp_path / "settings-broken", eval_reports_dir=str(broken)
    )
    payload_broken = build_eval_summary(settings_broken)
    assert payload_broken["source"] == "snapshot"
    assert payload_broken["schema_version"] == "eval-summary-1.0"


def test_eval_summary_accepts_schema_1_1_and_keeps_legacy_1_0_compat(
    tmp_path: Path,
) -> None:
    reports = tmp_path / "schema-reports"
    _write_json(
        reports / "legacy-1-0" / "report.json",
        _main_report(
            mode="ci",
            generated_at="2026-01-01T00:00:00+00:00",
            passed=1,
            total=2,
            scenario_prefix="legacy",
            schema_version="1.0",
        ),
    )
    _write_json(
        reports / "new-1-1" / "report.json",
        _main_report(
            mode="ci",
            generated_at="2026-06-01T00:00:00+00:00",
            passed=30,
            total=30,
            scenario_prefix="new30",
            schema_version="1.1",
        ),
    )
    with sqlite_backend(
        tmp_path / "server-1-1", eval_reports_dir=str(reports)
    ) as (client, _app, _fixture):
        response = client.get("/api/eval/summary", headers=EMPLOYEE_HEADERS)
        assert response.status_code == 200, response.text
        payload = response.json()
        _assert_whitelist(payload)
        assert payload["ci"]["source"] == "local_report"
        assert payload["ci"]["report"] == "new-1-1"
        assert payload["ci"]["passed"] == 30
        assert payload["ci"]["total"] == 30
        assert [row["scenario"] for row in payload["scenarios"]] == [
            "new30_one",
            "new30_two",
        ]

    legacy_only = tmp_path / "legacy-reports"
    _write_json(
        legacy_only / "legacy-1-0" / "report.json",
        _main_report(
            mode="ci",
            generated_at="2026-01-01T00:00:00+00:00",
            passed=1,
            total=2,
            scenario_prefix="legacy",
            schema_version="1.0",
        ),
    )
    with sqlite_backend(
        tmp_path / "server-legacy", eval_reports_dir=str(legacy_only)
    ) as (client, _app, _fixture):
        response = client.get("/api/eval/summary", headers=EMPLOYEE_HEADERS)
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["ci"]["source"] == "local_report"
        assert payload["ci"]["report"] == "legacy-1-0"
        assert payload["ci"]["passed"] == 1
        assert payload["ci"]["total"] == 2


def test_eval_summary_uses_mtime_fallback_and_ignores_absolute_paths(
    tmp_path: Path,
) -> None:
    reports = tmp_path / "mtime-reports"
    older = reports / "a" / "report.json"
    newer = reports / "b" / "report.json"
    old_report = _main_report(
        mode="ci",
        generated_at="",
        passed=1,
        total=1,
        scenario_prefix="mtime_old",
    )
    new_report = _main_report(
        mode="ci",
        generated_at="",
        passed=2,
        total=2,
        scenario_prefix="mtime_new",
    )
    old_report.pop("generated_at")
    new_report.pop("generated_at")
    _write_json(older, old_report)
    _write_json(newer, new_report)
    os.utime(older, (1_700_000_000, 1_700_000_000))
    os.utime(newer, (1_700_100_000, 1_700_100_000))
    settings = make_backend_settings(
        tmp_path / "settings-mtime", eval_reports_dir=str(reports)
    )
    payload = build_eval_summary(settings)
    _assert_whitelist(payload)
    assert payload["ci"]["source"] == "local_report"
    assert payload["scenarios"][0]["scenario"] == "mtime_new_one"
    assert payload["ci"]["generated_at"].startswith("2023-11-")
    assert str(tmp_path) not in json.dumps(payload, ensure_ascii=False)


def test_eval_summary_module_does_not_import_eval_or_fixture() -> None:
    tree = ast.parse(EVAL_SUMMARY_MODULE.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "eval" not in imported
    assert "fixture" not in imported
    source = EVAL_SUMMARY_MODULE.read_text(encoding="utf-8")
    assert "from eval" not in source
    assert "import eval" not in source
    assert "from fixture" not in source
    assert "import fixture" not in source


def test_eval_summary_route_is_registered_without_db_writes(tmp_path: Path) -> None:
    with sqlite_backend(
        tmp_path / "server", eval_reports_dir=str(tmp_path / "missing")
    ) as (client, app, _fixture):
        before = _table_counts(app)
        response = client.get("/api/eval/summary", headers=EMPLOYEE_HEADERS)
        assert response.status_code == 200
        after = _table_counts(app)
        assert after == before


def _table_counts(app: Any) -> dict[str, int]:
    from sqlalchemy import func, select

    from backend.app.models import Base

    counts: dict[str, int] = {}
    with app.state.session_factory() as session:
        for table in Base.metadata.sorted_tables:
            counts[table.name] = int(
                session.scalar(select(func.count()).select_from(table)) or 0
            )
    return counts


def test_eval_summary_client_available() -> None:
    # Keep the import used for type-checkers/tests.
    assert TestClient is not None


def test_eval_summary_safe_note_probe_only_fallback() -> None:
    from backend.app.eval_summary import _safe_note

    assert _safe_note({"category": "rag", "result": "passed"}) == "probe-only"
    assert _safe_note({"task_state": "awaiting_payment"}) == "awaiting_payment"
