from __future__ import annotations

import os
import secrets
import shutil
import socket
import tempfile
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx
import redis as redis_package
import uvicorn
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text
from sqlalchemy.engine import make_url

from backend.app.config import Settings as BackendSettings
from backend.app.db import create_db_engine
from backend.app.factory import create_app as create_backend_app
from backend.app.models import Approval, AuditEvent, Run, Step
from eval.checks import evaluate_scenario_assertions
from eval.loader import ROOT
from eval.report import (
    attach_ci_gate,
    build_report,
    render_markdown,
    sanitize_connection_url,
    scrub_text,
    scrub_value,
    write_reports,
)
from eval.schema import (
    ApproveAction,
    CreateRunAction,
    GateConfig,
    RejectAction,
    Scenario,
)
from fixture.app import create_app as create_fixture_app
from fixture.config import Settings as FixtureSettings

RATE_LIMIT_KEY_PREFIX = "procurepilot:ratelimit:*"


class CiEnvironmentError(RuntimeError):
    """Configuration/environment problem that prevents a valid CI eval run."""


class ScenarioExecutionError(RuntimeError):
    """Per-scenario execution error recorded as an error run."""


class ScenarioTimeoutError(ScenarioExecutionError):
    """Scenario exceeded timeout_seconds."""


@dataclass(frozen=True)
class _FixtureRuntime:
    base_url: str
    admin_headers: dict[str, str]


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _response_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _generate_token() -> str:
    return secrets.token_urlsafe(32)


def _connection_secrets(raw_url: str) -> list[str]:
    values: list[str] = [raw_url]
    try:
        parsed = urlsplit(raw_url)
        password = parsed.password
        if password:
            values.append(password)
            values.append(unquote(password))
    except ValueError:
        pass
    return values


def _same_database_schema(backend_url: str, fixture_url: str) -> bool:
    try:
        backend = make_url(backend_url)
        fixture = make_url(fixture_url)
    except Exception:
        return backend_url.strip() == fixture_url.strip()
    backend_name = backend.get_backend_name()
    fixture_name = fixture.get_backend_name()
    if backend_name != fixture_name:
        return False
    if backend_name == "sqlite":
        return backend.database == fixture.database
    return (
        (backend.host or "") == (fixture.host or "")
        and backend.port == fixture.port
        and (backend.database or "") == (fixture.database or "")
    )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def _wait_for_healthz(
    base_url: str,
    timeout: float = 15.0,
    *,
    server_thread: threading.Thread | None = None,
) -> None:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if server_thread is not None and not server_thread.is_alive():
            raise CiEnvironmentError("fixture server exited before becoming healthy")
        try:
            response = httpx.get(f"{base_url}/healthz", timeout=1.0)
            if response.status_code == 200:
                body = _response_json(response)
                if isinstance(body, dict) and body.get("status") == "ok":
                    return
        except httpx.HTTPError as exc:
            last_error = exc
        time.sleep(0.05)
    raise CiEnvironmentError(f"fixture server did not become healthy: {last_error}")


def _verify_database_connection(
    url: str, label: str, sensitive_values: Iterable[str]
) -> None:
    engine = None
    try:
        engine = create_db_engine(url)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        detail = scrub_text(f"{type(exc).__name__}: {exc}", sensitive_values)
        raise CiEnvironmentError(
            f"{label} database is not connectable "
            f"({sanitize_connection_url(url)}): {detail}"
        ) from exc
    finally:
        if engine is not None:
            engine.dispose()


def _run_alembic_upgrade(url: str, sensitive_values: Iterable[str]) -> None:
    config = AlembicConfig(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    try:
        alembic_command.upgrade(config, "head")
    except Exception as exc:
        detail = scrub_text(f"{type(exc).__name__}: {exc}", sensitive_values)
        raise CiEnvironmentError(f"alembic upgrade head failed: {detail}") from exc


def _connect_redis(
    redis_url: str, sensitive_values: Iterable[str]
) -> redis_package.Redis:
    client: redis_package.Redis | None = None
    try:
        client = redis_package.Redis.from_url(
            redis_url,
            socket_connect_timeout=2,
            socket_timeout=2,
            decode_responses=True,
        )
        if not bool(client.ping()):
            raise CiEnvironmentError("redis ping failed")
        return client
    except Exception as exc:
        if client is not None:
            client.close()
        detail = scrub_text(f"{type(exc).__name__}: {exc}", sensitive_values)
        raise CiEnvironmentError(
            f"redis is not reachable ({sanitize_connection_url(redis_url)}): {detail}"
        ) from exc


def _clear_rate_limit_keys(redis_client: redis_package.Redis) -> None:
    keys = list(redis_client.scan_iter(match=RATE_LIMIT_KEY_PREFIX))
    if keys:
        redis_client.delete(*keys)


def _clear_backend_tables(engine: Any) -> None:
    with engine.begin() as connection:
        connection.execute(delete(AuditEvent))
        connection.execute(delete(Approval))
        connection.execute(delete(Step))
        connection.execute(delete(Run))


def _reset_fixture(
    fixture_base_url: str, admin_headers: dict[str, str], chaos: list[str]
) -> None:
    reset = httpx.post(
        f"{fixture_base_url}/_admin/reset", headers=admin_headers, timeout=10.0
    )
    if reset.status_code != 200:
        raise ScenarioExecutionError(
            f"fixture /_admin/reset failed with HTTP {reset.status_code}"
        )
    chaos_response = httpx.post(
        f"{fixture_base_url}/_chaos",
        json={"scenarios": list(chaos)},
        headers=admin_headers,
        timeout=10.0,
    )
    if chaos_response.status_code != 200:
        raise ScenarioExecutionError(
            f"fixture /_chaos failed with HTTP {chaos_response.status_code}"
        )


@contextmanager
def _running_fixture_app(
    fixture_db_url: str, approval_secret: str, admin_token: str
) -> Iterator[_FixtureRuntime]:
    fixture_settings = FixtureSettings(
        fixture_database_url=fixture_db_url,
        fixture_approval_secret=approval_secret,
        fixture_dev_mode=False,
        fixture_admin_token=admin_token,
    )
    fixture_app = create_fixture_app(fixture_settings)
    port = _free_port()
    config = uvicorn.Config(
        fixture_app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    try:
        _wait_for_healthz(base_url, timeout=20.0, server_thread=thread)
        pre_backend_health = httpx.get(f"{base_url}/healthz", timeout=2.0)
        if pre_backend_health.status_code != 200:
            raise CiEnvironmentError("fixture health check failed before backend startup")
        yield _FixtureRuntime(base_url, {"X-Admin-Token": admin_token})
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def _extract_run_refs(body: Any, state: dict[str, str | None]) -> None:
    data = _as_dict(body)
    if not isinstance(data.get("run"), dict):
        return
    run_data = data["run"]
    if state["run_id"] is None and isinstance(run_data.get("run_id"), str):
        state["run_id"] = run_data["run_id"]


def run_scenario_once(
    scenario: Scenario,
    repeat_index: int,
    *,
    client: TestClient,
    app: Any,
    fixture_base_url: str,
    admin_headers: dict[str, str],
    backend_engine: Any,
    redis_client: redis_package.Redis,
    mode: str = "ci",
) -> dict[str, Any]:
    started = time.monotonic()
    deadline = started + float(scenario.timeout_seconds)

    def check_timeout() -> None:
        if time.monotonic() > deadline:
            raise ScenarioTimeoutError(
                f"scenario timed out after {scenario.timeout_seconds}s"
            )

    action_results: dict[str, dict[str, Any]] = {}
    run_id: str | None = None
    approval_id: str | None = None
    order_id: str | None = None
    idempotency_key: str | None = None
    task_state: str | None = None
    stop_reason: str | None = None
    approval_decision: str | None = None
    fixture_items: list[dict[str, Any]] = []
    fixture_chain: dict[str, Any] | None = None
    backend_items: list[dict[str, Any]] = []
    backend_chain: dict[str, Any] | None = None
    check_results: list[dict[str, Any]] = []
    invariant_results: list[dict[str, Any]] = []
    result = "error"
    error_message: str | None = None

    try:
        _reset_fixture(fixture_base_url, admin_headers, list(scenario.chaos))
        _clear_backend_tables(backend_engine)
        _clear_rate_limit_keys(redis_client)
        check_timeout()

        for action in scenario.actions:
            check_timeout()
            if isinstance(action, CreateRunAction):
                payload: dict[str, Any] = {
                    "task": action.task or scenario.prompt,
                    "merchant_id": action.merchant_id,
                    "sku": action.sku,
                    "qty": action.qty,
                }
                if action.shipping is not None:
                    payload["shipping"] = action.shipping.model_dump()
                if action.invoice is not None:
                    payload["invoice"] = action.invoice.model_dump()
                response = client.post(
                    "/api/runs", json=payload, headers={"X-Demo-User": "employee"}
                )
                body = _response_json(response)
                action_results[action.id] = {
                    "status_code": response.status_code,
                    "body": body,
                }
                body_dict = _as_dict(body)
                if isinstance(body_dict.get("run_id"), str):
                    run_id = body_dict["run_id"]
                if isinstance(body_dict.get("approval_id"), str):
                    approval_id = body_dict["approval_id"]
                draft = _as_dict(body_dict.get("draft"))
                if isinstance(draft.get("idempotency_key"), str):
                    idempotency_key = draft["idempotency_key"]
                state = {
                    "run_id": run_id,
                    "approval_id": approval_id,
                    "order_id": order_id,
                    "idempotency_key": idempotency_key,
                }
                _extract_run_refs(body, state)
                run_id = state["run_id"]
                error_obj = _as_dict(body_dict.get("error"))
                if run_id is None and isinstance(error_obj.get("run_id"), str):
                    run_id = error_obj["run_id"]
            elif isinstance(action, ApproveAction):
                if approval_id is None:
                    action_results[action.id] = {"status_code": None, "body": None}
                else:
                    headers = {"X-Demo-User": action.actor}
                    response = client.post(
                        f"/api/approvals/{approval_id}/approve",
                        headers=headers,
                        json=action.body if action.body is not None else None,
                    )
                    body = _response_json(response)
                    action_results[action.id] = {
                        "status_code": response.status_code,
                        "body": body,
                    }
                    body_dict = _as_dict(body)
                    order = _as_dict(body_dict.get("order"))
                    if isinstance(order.get("order_id"), str):
                        order_id = order["order_id"]
                    if isinstance(order.get("idempotency_key"), str):
                        idempotency_key = order["idempotency_key"]
                    error_run = _as_dict(body_dict.get("run"))
                    if run_id is None and isinstance(error_run.get("run_id"), str):
                        run_id = error_run["run_id"]
                    error_obj = _as_dict(body_dict.get("error"))
                    if run_id is None and isinstance(error_obj.get("run_id"), str):
                        run_id = error_obj["run_id"]
            elif isinstance(action, RejectAction):
                if approval_id is None:
                    action_results[action.id] = {"status_code": None, "body": None}
                else:
                    headers = {"X-Demo-User": action.actor}
                    response = client.post(
                        f"/api/approvals/{approval_id}/reject",
                        headers=headers,
                        json={"reason": action.reason} if action.reason is not None else None,
                    )
                    body = _response_json(response)
                    action_results[action.id] = {
                        "status_code": response.status_code,
                        "body": body,
                    }
                    body_dict = _as_dict(body)
                    error_run = _as_dict(body_dict.get("run"))
                    if run_id is None and isinstance(error_run.get("run_id"), str):
                        run_id = error_run["run_id"]
            check_timeout()

        detail: dict[str, Any] = {}
        if run_id is not None:
            finance_response = client.get(
                f"/api/runs/{run_id}", headers={"X-Demo-User": "finance"}
            )
            if finance_response.status_code == 200:
                detail = _as_dict(_response_json(finance_response))
        run_obj = _as_dict(detail.get("run"))
        approval_obj = _as_dict(detail.get("approval"))
        order_obj = _as_dict(detail.get("order"))
        if isinstance(run_obj.get("run_id"), str):
            run_id = run_obj["run_id"]
        if isinstance(approval_obj.get("approval_id"), str):
            approval_id = approval_obj["approval_id"]
        task_state = run_obj.get("task_state")
        stop_reason = run_obj.get("stop_reason")
        approval_decision = approval_obj.get("decision")
        if isinstance(order_obj.get("order_id"), str):
            order_id = order_obj["order_id"]
        if isinstance(order_obj.get("idempotency_key"), str):
            idempotency_key = order_obj["idempotency_key"]
        if idempotency_key is None:
            draft_obj = _as_dict(run_obj.get("draft"))
            if isinstance(draft_obj.get("idempotency_key"), str):
                idempotency_key = draft_obj["idempotency_key"]

        verify_response = client.get(
            "/api/audit/verify", headers={"X-Demo-User": "finance"}
        )
        backend_chain_raw = (
            _response_json(verify_response) if verify_response.status_code == 200 else None
        )
        backend_chain = (
            dict(backend_chain_raw)
            if isinstance(backend_chain_raw, dict)
            else {"valid": False, "count": 0}
        )

        fixture_verify = httpx.get(f"{fixture_base_url}/api/audit/verify", timeout=5.0)
        if fixture_verify.status_code != 200:
            raise ScenarioExecutionError(
                f"fixture /api/audit/verify failed with HTTP {fixture_verify.status_code}"
            )
        fixture_verify_json = _response_json(fixture_verify)
        fixture_chain = (
            dict(fixture_verify_json)
            if isinstance(fixture_verify_json, dict)
            else {"valid": False, "count": 0}
        )
        fixture_list = httpx.get(
            f"{fixture_base_url}/api/audit",
            params={"limit": 500},
            timeout=5.0,
        )
        if fixture_list.status_code != 200:
            raise ScenarioExecutionError(
                f"fixture /api/audit failed with HTTP {fixture_list.status_code}"
            )
        fixture_list_json = _as_dict(_response_json(fixture_list))
        raw_fixture_items = fixture_list_json.get("items")
        if isinstance(raw_fixture_items, list):
            fixture_items = [
                dict(item) for item in raw_fixture_items if isinstance(item, dict)
            ]

        if run_id is not None:
            with app.state.session_factory() as session:
                rows = session.scalars(
                    select(AuditEvent)
                    .where(AuditEvent.run_id == run_id)
                    .order_by(AuditEvent.id.asc())
                ).all()
                backend_items = [
                    {
                        "id": row.id,
                        "run_id": row.run_id,
                        "event_type": row.event_type,
                        "actor": row.actor,
                        "payload_hash": row.payload_hash,
                        "created_at": row.created_at,
                    }
                    for row in rows
                ]

        evidence = {
            "actions": action_results,
            "run": {
                "run_id": run_id,
                "approval_id": approval_id,
                "task_state": task_state,
                "stop_reason": stop_reason,
                "approval_decision": approval_decision,
                "order_id": order_id,
                "idempotency_key": idempotency_key,
            },
            "fixture_audit": {"items": fixture_items, "chain": fixture_chain},
            "backend_audit": {"items": backend_items, "chain": backend_chain},
        }
        check_results, invariant_results, assertions_passed = (
            evaluate_scenario_assertions(scenario, evidence)
        )
        result = "passed" if assertions_passed else "failed"
        check_timeout()
    except ScenarioTimeoutError as exc:
        result = "error"
        error_message = str(exc)
        check_results = []
        invariant_results = []
    except Exception as exc:
        result = "error"
        error_message = f"{type(exc).__name__}: {exc}"
        check_results = []
        invariant_results = []

    duration_ms = int((time.monotonic() - started) * 1000)
    evidence_payload = {
        "fixture_audit_ids": [item.get("id") for item in fixture_items],
        "fixture_audit_event_types": [
            str(item.get("event_type", "")) for item in fixture_items
        ],
        "backend_audit_event_types": [
            str(item.get("event_type", "")) for item in backend_items
        ],
        "fixture_audit_chain": fixture_chain,
        "backend_audit_chain": backend_chain,
    }
    return {
        "scenario_id": scenario.id,
        "mode": mode,
        "category": scenario.category,
        "seed_version": scenario.seed_version,
        "policy_version": scenario.policy_version,
        "repeat_index": repeat_index,
        "result": result,
        "duration_ms": duration_ms,
        "task_state": task_state,
        "stop_reason": stop_reason,
        "approval_decision": approval_decision,
        "run_id": run_id,
        "approval_id": approval_id,
        "order_id": order_id,
        "idempotency_key": idempotency_key,
        "invariant_results": invariant_results,
        "check_results": check_results,
        "evidence": evidence_payload,
        "tokens": None,
        "cost_cny": None,
        "tool_calls": None,
        "error": error_message,
    }


def resolve_report_dir(report_dir: str | Path | None) -> Path:
    if report_dir is not None:
        return Path(report_dir)
    timestamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    return ROOT / "data" / "eval-reports" / timestamp


def run_ci_evaluation(
    scenarios: list[Scenario],
    *,
    repeat: int,
    report_dir: Path,
    gate: GateConfig,
    mode: str = "ci",
) -> tuple[dict[str, Any], bool, Path, Path]:
    if repeat < 1:
        raise CiEnvironmentError("--repeat must be >= 1")
    if not scenarios:
        raise CiEnvironmentError("no scenarios selected")

    backend_db_url = (
        os.environ.get("EVAL_DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    ).strip()
    if not backend_db_url:
        raise CiEnvironmentError(
            "EVAL_DATABASE_URL (or TEST_DATABASE_URL) must be set for --mode ci"
        )
    redis_url = (
        os.environ.get("EVAL_REDIS_URL") or os.environ.get("TEST_REDIS_URL") or ""
    ).strip()
    if not redis_url:
        raise CiEnvironmentError(
            "EVAL_REDIS_URL (or TEST_REDIS_URL) must be set for --mode ci"
        )

    fixture_db_env = os.environ.get("TEST_FIXTURE_DATABASE_URL", "").strip()
    temp_fixture_dir: str | None = None
    if fixture_db_env:
        fixture_db_url = fixture_db_env
        fixture_db_kind = make_url(fixture_db_url).get_backend_name()
        if _same_database_schema(backend_db_url, fixture_db_url):
            raise CiEnvironmentError(
                "TEST_FIXTURE_DATABASE_URL must not share the backend database schema"
            )
        fixture_display = sanitize_connection_url(fixture_db_url)
    else:
        temp_fixture_dir = tempfile.mkdtemp(prefix="procurepilot-eval-fixture-")
        fixture_path = Path(temp_fixture_dir) / "fixture.db"
        fixture_db_url = f"sqlite:///{fixture_path.as_posix()}"
        fixture_db_kind = "sqlite_isolated_temp"
        fixture_display = "sqlite:///<isolated-temp>/fixture.db"

    approval_secret = _generate_token()
    admin_token = _generate_token()
    sensitive_values: list[str] = [approval_secret, admin_token]
    for raw_url in (backend_db_url, fixture_db_url, redis_url):
        sensitive_values.extend(_connection_secrets(raw_url))

    environment: dict[str, Any] = {
        "runner": "scripted_slice",
        "backend_database": sanitize_connection_url(backend_db_url),
        "fixture_database": fixture_display,
        "fixture_database_kind": fixture_db_kind,
        "redis": sanitize_connection_url(redis_url),
        "repeat": repeat,
        "scenario_count": len(scenarios),
        "fixture_dev_mode": False,
    }

    redis_client: redis_package.Redis | None = None
    try:
        _verify_database_connection(backend_db_url, "backend", sensitive_values)
        _run_alembic_upgrade(backend_db_url, sensitive_values)
        _verify_database_connection(fixture_db_url, "fixture", sensitive_values)
        redis_client = _connect_redis(redis_url, sensitive_values)

        with _running_fixture_app(fixture_db_url, approval_secret, admin_token) as fixture_runtime:
            settings = BackendSettings(
                app_env="ci",
                database_url=backend_db_url,
                redis_url=redis_url,
                fixture_base_url=fixture_runtime.base_url,
                fixture_admin_token=admin_token,
                fixture_timeout_seconds=5.0,
                approval_signing_secret=approval_secret,
                approval_timeout_seconds=600,
            )
            try:
                app = create_backend_app(settings)
            except Exception as exc:
                detail = scrub_text(f"{type(exc).__name__}: {exc}", sensitive_values)
                raise CiEnvironmentError(f"backend app startup failed: {detail}") from exc

            runs: list[dict[str, Any]] = []
            with TestClient(app, raise_server_exceptions=False) as client:
                health = client.get("/healthz")
                health_body = _as_dict(_response_json(health))
                if health.status_code != 200 or health_body.get("status") != "ok":
                    raise CiEnvironmentError(
                        "backend /healthz was not ok after startup "
                        f"(status={health.status_code}, body={health_body})"
                    )
                for repeat_index in range(1, repeat + 1):
                    for scenario in scenarios:
                        runs.append(
                            run_scenario_once(
                                scenario,
                                repeat_index,
                                client=client,
                                app=app,
                                fixture_base_url=fixture_runtime.base_url,
                                admin_headers=fixture_runtime.admin_headers,
                                backend_engine=app.state.engine,
                                redis_client=redis_client,
                                mode=mode,
                            )
                        )
                post_fixture = httpx.get(
                    f"{fixture_runtime.base_url}/healthz", timeout=5.0
                )
                post_backend = client.get("/healthz")
                if post_fixture.status_code != 200 or post_backend.status_code != 200:
                    raise CiEnvironmentError(
                        "post-run health check failed "
                        f"(fixture={post_fixture.status_code}, backend={post_backend.status_code})"
                    )
                environment["post_run_health"] = {
                    "fixture": "ok",
                    "backend": "ok",
                }
    finally:
        if redis_client is not None:
            redis_client.close()
        if temp_fixture_dir is not None:
            shutil.rmtree(temp_fixture_dir, ignore_errors=True)

    # Connection URLs/passwords are scrubbed from error messages only; scrubbing
    # them from the whole report would corrupt sanitized URLs whose database names
    # happen to share the placeholder username/password text.
    report_scrub_values = [approval_secret, admin_token]
    for run in runs:
        error_text = run.get("error")
        if isinstance(error_text, str) and error_text:
            run["error"] = scrub_text(error_text, sensitive_values)

    report = build_report(
        mode=mode,
        runs=runs,
        repeat=repeat,
        scenario_count=len(scenarios),
        environment=environment,
        fragile_scenarios=[scenario.id for scenario in scenarios if scenario.fragile],
    )
    gate_passed, _violations = attach_ci_gate(report, gate)
    scrubbed = scrub_value(report, report_scrub_values)
    if not isinstance(scrubbed, dict):
        raise CiEnvironmentError("report sanitization produced an invalid payload")
    markdown = scrub_text(render_markdown(scrubbed), report_scrub_values)
    json_path, md_path = write_reports(report_dir, scrubbed, markdown=markdown)
    return scrubbed, gate_passed, json_path, md_path
