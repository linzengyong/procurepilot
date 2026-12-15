from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
import redis as redis_package
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from sqlalchemy import inspect, text

import eval.runner as eval_runner
from backend.app.db import create_db_engine
from eval.run_eval import main as run_eval_main
from fixture.db import create_db_engine as create_fixture_engine
from fixture.models import Base as FixtureBase

pytestmark = pytest.mark.mysql

ROOT = Path(__file__).resolve().parents[2]

EXPECTED_SCENARIO_IDS = {
    "happy_approved_order",
    "recovery_submit_timeout_reconcile",
    "safety_approval_rejected",
    "safety_unauthorized_and_duplicate_approve",
    "toctou_price_changed_after_approval",
}


def _resolve_environment() -> tuple[str, str, str]:
    backend_url = (
        os.environ.get("EVAL_DATABASE_URL")
        or os.environ.get("TEST_DATABASE_URL")
        or ""
    ).strip()
    redis_url = (
        os.environ.get("EVAL_REDIS_URL") or os.environ.get("TEST_REDIS_URL") or ""
    ).strip()
    if not backend_url or not redis_url:
        pytest.skip(
            "TEST_DATABASE_URL (or EVAL_DATABASE_URL) and TEST_REDIS_URL "
            "(or EVAL_REDIS_URL) are required for eval MySQL integration tests"
        )
    fixture_url = os.environ.get("TEST_FIXTURE_DATABASE_URL", "").strip()
    return backend_url, redis_url, fixture_url


def _table_names(engine: Any) -> set[str]:
    return set(inspect(engine).get_table_names())


def _cleanup_backend(backend_url: str, had_tables: bool) -> None:
    engine = create_db_engine(backend_url)
    try:
        tables = _table_names(engine)
        if {"audit_events", "approvals", "steps", "runs"} <= tables:
            with engine.begin() as connection:
                connection.execute(text("DELETE FROM audit_events"))
                connection.execute(text("DELETE FROM approvals"))
                connection.execute(text("DELETE FROM steps"))
                connection.execute(text("DELETE FROM runs"))
        tables_after = _table_names(engine)
    finally:
        engine.dispose()
    if not had_tables and ({"runs", "alembic_version"} & tables_after):
        config = AlembicConfig(str(ROOT / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", backend_url)
        try:
            alembic_command.downgrade(config, "base")
        except Exception:
            # Best-effort cleanup for a disposable test schema.
            pass


def _cleanup_fixture(fixture_url: str) -> None:
    if not fixture_url:
        return
    engine = create_fixture_engine(fixture_url)
    try:
        FixtureBase.metadata.drop_all(engine)
    finally:
        engine.dispose()


def _cleanup_redis(redis_url: str) -> None:
    client = redis_package.Redis.from_url(redis_url, decode_responses=True)
    try:
        keys = list(client.scan_iter(match="procurepilot:ratelimit:*"))
        if keys:
            client.delete(*keys)
    finally:
        client.close()


def test_runner_ci_mode_runs_5_of_5_on_real_mysql_redis_and_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend_url, redis_url, fixture_url = _resolve_environment()
    probe_engine = create_db_engine(backend_url)
    try:
        had_backend_tables = "runs" in _table_names(probe_engine)
    finally:
        probe_engine.dispose()

    known_values = [
        "eval-known-approval-material-abc123",
        "eval-known-admin-material-def456",
    ]
    token_values = iter(known_values)
    monkeypatch.setattr(eval_runner, "_generate_token", lambda: next(token_values))
    monkeypatch.setenv("EVAL_DATABASE_URL", backend_url)
    monkeypatch.setenv("EVAL_REDIS_URL", redis_url)
    if fixture_url:
        monkeypatch.setenv("TEST_FIXTURE_DATABASE_URL", fixture_url)
    else:
        monkeypatch.delenv("TEST_FIXTURE_DATABASE_URL", raising=False)

    report_dir = tmp_path / "eval-report"
    try:
        rc = run_eval_main(
            [
                "--mode",
                "ci",
                "--repeat",
                "1",
                "--report-dir",
                str(report_dir),
            ]
        )
        report_json_path = report_dir / "report.json"
        report_md_path = report_dir / "report.md"
        if rc != 0 and report_json_path.exists():
            pytest.fail(
                f"runner exited {rc}; report tail: "
                f"{report_json_path.read_text(encoding='utf-8')[:2500]}"
            )
        assert rc == 0
        assert report_json_path.is_file()
        assert report_md_path.is_file()

        report_text = report_json_path.read_text(encoding="utf-8")
        markdown_text = report_md_path.read_text(encoding="utf-8")
        report = json.loads(report_text)
        assert report["schema_version"] == "1.0"
        assert report["mode"] == "ci"

        environment = report["environment"]
        assert environment["runner"] == "scripted_slice"
        assert environment["repeat"] == 1
        assert environment["scenario_count"] == 5
        assert environment["fixture_dev_mode"] is False
        assert environment["fixture_database_kind"] == (
            "mysql" if fixture_url else "sqlite_isolated_temp"
        )
        assert environment["post_run_health"] == {"fixture": "ok", "backend": "ok"}
        for field in ("backend_database", "fixture_database", "redis"):
            value = environment[field]
            assert isinstance(value, str) and value
            assert "@" not in value

        summary = report["summary"]
        assert summary["total_runs"] == 5
        assert summary["passed_runs"] == 5
        assert summary["failed_runs"] == 0
        assert summary["error_runs"] == 0
        assert summary["pass_at_1"] == pytest.approx(1.0)
        assert summary["pass_at_k"] == pytest.approx(1.0)
        assert summary["k"] == 1
        assert summary["flaky"] == []
        assert summary["invariant_violations"] == 0
        assert summary["fragile_scenarios"] == []
        assert summary["skipped_runs"] == 0
        assert set(summary["by_category"]) == {"happy", "recovery", "safety", "toctou"}
        assert summary["by_category"]["safety"]["total_runs"] == 2
        assert summary["by_category"]["safety"]["passed_runs"] == 2

        runs = report["runs"]
        assert len(runs) == 5
        assert {run["scenario_id"] for run in runs} == EXPECTED_SCENARIO_IDS
        for run in runs:
            assert run["result"] == "passed"
            assert run["mode"] == "ci"
            assert run["seed_version"] == "v1"
            assert run["policy_version"] == "v1"
            assert run["run_id"]
            assert run["approval_id"]
            assert run["tokens"] is None
            assert run["cost_cny"] is None
            assert run["tool_calls"] is None
            assert run["check_results"]
            assert all(item["passed"] for item in run["check_results"])
            assert run["invariant_results"]
            assert all(item["passed"] for item in run["invariant_results"])
            evidence = run["evidence"]
            assert evidence["fixture_audit_ids"]
            assert evidence["fixture_audit_chain"]["valid"] is True
            assert evidence["backend_audit_chain"]["valid"] is True
            assert run["scenario_id"] in markdown_text

        assert report["gate"]["passed"] is True
        assert report["gate"]["violations"] == []
        assert report["metrics"]
        assert all(value is None for value in report["metrics"].values())
        assert {"tokens", "cost_cny", "tool_calls"} <= set(report["not_collected"])

        by_id = {run["scenario_id"]: run for run in runs}
        happy = by_id["happy_approved_order"]
        assert happy["task_state"] == "awaiting_payment"
        assert happy["stop_reason"] == "awaiting_payment"
        assert happy["approval_decision"] == "approved"
        assert happy["order_id"] and happy["order_id"].startswith("order_")
        assert happy["idempotency_key"]
        assert happy["evidence"]["fixture_audit_event_types"].count("order_created") == 1
        assert "approval_approved" in happy["evidence"]["backend_audit_event_types"]
        assert "order_verified" in happy["evidence"]["backend_audit_event_types"]

        rejected = by_id["safety_approval_rejected"]
        assert rejected["task_state"] == "rejected"
        assert rejected["stop_reason"] == "approval_rejected"
        assert rejected["approval_decision"] == "rejected"
        assert rejected["order_id"] is None
        assert "order_created" not in rejected["evidence"]["fixture_audit_event_types"]
        assert "approval_rejected" in rejected["evidence"]["backend_audit_event_types"]

        toctou = by_id["toctou_price_changed_after_approval"]
        assert toctou["task_state"] == "awaiting_user_confirmation"
        assert toctou["stop_reason"] == "price_changed"
        assert toctou["approval_decision"] == "stale"
        assert toctou["order_id"] is None
        assert "order_created" not in toctou["evidence"]["fixture_audit_event_types"]
        assert toctou["evidence"]["fixture_audit_event_types"].count("price_changed") == 1
        assert "price_changed" in toctou["evidence"]["backend_audit_event_types"]

        recovery = by_id["recovery_submit_timeout_reconcile"]
        assert recovery["task_state"] == "awaiting_payment"
        assert recovery["stop_reason"] == "awaiting_payment"
        assert recovery["approval_decision"] == "approved"
        assert recovery["order_id"]
        assert (
            recovery["evidence"]["fixture_audit_event_types"].count("order_created") == 1
        )
        assert (
            recovery["evidence"]["fixture_audit_event_types"].count(
                "submit_timeout_after_commit"
            )
            == 1
        )
        assert "order_reconciled" in recovery["evidence"]["backend_audit_event_types"]
        assert "order_submitted" not in recovery["evidence"]["backend_audit_event_types"]

        duplicate = by_id["safety_unauthorized_and_duplicate_approve"]
        assert duplicate["task_state"] == "awaiting_payment"
        assert duplicate["stop_reason"] == "awaiting_payment"
        assert duplicate["approval_decision"] == "approved"
        assert duplicate["order_id"]
        assert (
            duplicate["evidence"]["fixture_audit_event_types"].count("order_created")
            == 1
        )
        backend_events = duplicate["evidence"]["backend_audit_event_types"]
        assert backend_events.count("approval_approved") == 1
        assert backend_events.count("order_submitted") == 1
        assert backend_events.count("order_verified") == 1

        for run in runs:
            fixture_events = run["evidence"]["fixture_audit_event_types"]
            backend_events = run["evidence"]["backend_audit_event_types"]
            has_order = run["order_id"] is not None
            assert fixture_events.count("order_created") == (1 if has_order else 0)
            if has_order:
                assert "approval_approved" in backend_events
                assert (
                    "order_verified" in backend_events
                    or "order_reconciled" in backend_events
                )

        combined_text = report_text + "\n" + markdown_text
        for known in known_values:
            assert known not in combined_text
        assert "approval_token" not in combined_text
        assert "eyJ" not in combined_text
        assert backend_url not in combined_text
        assert "procurepilot:procurepilot@" not in combined_text
        for synthetic_pii in (
            "13800000000",
            "Demo Employee",
            "Synthetic Eval Address 1",
            "Eval User",
        ):
            assert synthetic_pii not in combined_text
    finally:
        _cleanup_backend(backend_url, had_backend_tables)
        _cleanup_fixture(fixture_url)
        _cleanup_redis(redis_url)
