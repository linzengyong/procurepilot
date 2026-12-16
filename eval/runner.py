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
from sqlalchemy import delete, inspect, select, text
from sqlalchemy.engine import make_url

from backend.app.config import Settings as BackendSettings
from backend.app.db import create_db_engine
from backend.app.factory import create_app as create_backend_app
from backend.app.models import Approval, AuditEvent, LlmUsageLedger, Run, Step
from backend.model.fake import (
    ScriptedModelProvider,
    proposal_response,
    scripted_error_response,
)
from backend.model.provider import (
    DEEPSEEK_MODEL_ID,
    DeepSeekProvider,
    ModelProvider,
    ModelRequest,
    ModelResponse,
)
from eval.browser_probes import (
    BrowserProbeUnavailableError,
    run_browser_boundary_probe,
)
from eval.checks import evaluate_scenario_assertions
from eval.loader import ROOT
from eval.report import (
    attach_gate,
    build_report,
    render_markdown,
    sanitize_connection_url,
    scrub_text,
    scrub_value,
    write_reports,
)
from eval.schema import (
    AgentResumeAction,
    AgentRunAction,
    ApproveAction,
    BrowserBoundaryAction,
    CiErrorEntry,
    CiProposalEntry,
    CiRawEntry,
    CreateRunAction,
    GateConfig,
    ReconfirmAction,
    RejectAction,
    Scenario,
)
from eval.sensitive_scan import collect_input_pii_values, scan_sensitive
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


def _response_json(response: Any) -> Any:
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


def _clear_backend_tables(engine: Any) -> None:
    if engine is None:
        return
    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        connection.execute(delete(AuditEvent))
        connection.execute(delete(Approval))
        connection.execute(delete(Step))
        connection.execute(delete(Run))
        if "llm_usage_ledger" in tables:
            connection.execute(delete(LlmUsageLedger))
        # RAG metadata (documents/chunks) is intentionally preserved.
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            if table in tables:
                connection.execute(text(f"DELETE FROM {table}"))


def load_real_settings() -> BackendSettings:
    """Load real-mode settings from environment and the repo `.env` file.

    Explicit environment variables take precedence over `.env`, which lets a
    caller (or test) disable a local key with `DEEPSEEK_API_KEY=""`.
    """
    return BackendSettings(_env_file=ROOT / ".env")  # type: ignore[call-arg]


def build_real_model_provider(
    settings: BackendSettings, *, transport: httpx.BaseTransport | None = None
) -> DeepSeekProvider:
    return DeepSeekProvider(
        api_key=settings.deepseek_api_key,
        base_url=settings.deepseek_base_url,
        model=settings.deepseek_model,
        thinking=settings.deepseek_thinking,
        timeout_seconds=settings.deepseek_timeout_seconds,
        max_retries=settings.deepseek_max_retries,
        input_price_cny_per_million=settings.deepseek_input_price_cny_per_million,
        output_price_cny_per_million=settings.deepseek_output_price_cny_per_million,
        transport=transport,
    )


class _ScriptedProviderSlot:
    """Per-scenario resettable ScriptedModelProvider injected in CI mode."""

    def __init__(self) -> None:
        self.model = DEEPSEEK_MODEL_ID
        self.thinking = "disabled"
        self._provider = ScriptedModelProvider([])
        self._responses_scripted = 0

    def reset(self, provider: ScriptedModelProvider, *, responses_scripted: int) -> None:
        self._provider = provider
        self._responses_scripted = responses_scripted
        self.model = provider.model
        self.thinking = provider.thinking

    def complete(self, request: ModelRequest) -> ModelResponse:
        return self._provider.complete(request)

    def model_evidence_snapshot(self) -> dict[str, Any]:
        calls = len(self._provider.requests)
        consumed = min(calls, self._responses_scripted)
        return {
            "provider": "scripted",
            "model": self.model,
            "thinking": self.thinking,
            "calls": calls,
            "responses_scripted": self._responses_scripted,
            "responses_consumed": consumed,
            "unscripted_calls": max(0, calls - self._responses_scripted),
            "script_exhausted": bool(self._responses_scripted)
            and consumed >= self._responses_scripted,
        }


def build_ci_scripted_provider(
    scenario: Scenario,
) -> tuple[ScriptedModelProvider, int]:
    entries: list[Any] = []
    for entry in scenario.ci_model:
        if isinstance(entry, CiProposalEntry):
            entries.append(
                proposal_response(
                    {
                        "merchant_id": entry.merchant_id,
                        "sku": entry.sku,
                        "qty": entry.qty,
                        "rationale": entry.rationale,
                    }
                )
            )
        elif isinstance(entry, CiRawEntry):
            entries.append(entry.content)
        elif isinstance(entry, CiErrorEntry):
            entries.append(
                scripted_error_response(
                    entry.error_type,
                    message=(
                        entry.message
                        if entry.message is not None
                        else "simulated scripted model error"
                    ),
                    retryable=entry.retryable,
                    status_code=entry.status_code,
                    attempts=entry.attempts,
                )
            )
        else:
            raise ScenarioExecutionError(f"unsupported ci_model entry: {type(entry).__name__}")
    return ScriptedModelProvider(entries), len(entries)


def _checkpoint_counts(backend_engine: Any, run_id: str | None) -> dict[str, int]:
    counts = {"checkpoints": 0, "checkpoint_blobs": 0, "checkpoint_writes": 0}
    if backend_engine is None or not run_id:
        return counts
    with backend_engine.connect() as connection:
        tables = set(inspect(connection).get_table_names())
        for table in counts:
            if table in tables:
                counts[table] = int(
                    connection.execute(
                        text(f"SELECT COUNT(*) FROM {table} WHERE thread_id = :run_id"),
                        {"run_id": run_id},
                    ).scalar_one()
                )
    return counts


def _usage_report_fields(
    runtime_scenario: bool, usage: Any
) -> dict[str, Any]:
    if not runtime_scenario or not isinstance(usage, dict):
        return {"tokens": None, "cost_cny": None, "tool_calls": None}
    raw_total = usage.get("total_tokens")
    tokens = (
        raw_total
        if isinstance(raw_total, int) and not isinstance(raw_total, bool)
        else None
    )
    raw_tool_calls = usage.get("tool_calls")
    tool_calls = (
        raw_tool_calls
        if isinstance(raw_tool_calls, int) and not isinstance(raw_tool_calls, bool)
        else None
    )
    raw_cost = usage.get("estimated_cost_cny")
    cost_cny = (
        raw_cost
        if isinstance(raw_cost, (int, float)) and not isinstance(raw_cost, bool)
        else None
    )
    return {"tokens": tokens, "cost_cny": cost_cny, "tool_calls": tool_calls}


def _safe_recommendation(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    allowed_keys = (
        "merchant_id",
        "sku",
        "qty",
        "name",
        "brand",
        "price",
        "stock",
        "warranty_months",
        "lead_time_days",
        "rating",
        "source_url",
        "snapshot_id",
        "observed_at",
        "observation_hash",
        "policy_version",
    )
    result = {key: value[key] for key in allowed_keys if key in value}
    return result or None


def _safe_draft(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not value:
        return None
    allowed_keys = (
        "draft_id",
        "merchant_id",
        "sku",
        "qty",
        "unit_price",
        "shipping_fee",
        "expected_total",
        "currency",
        "quote_version",
        "payload_hash",
        "idempotency_key",
        "status",
        "created_at",
    )
    result = {key: value[key] for key in allowed_keys if key in value}
    return result or None


def _safe_order(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not value:
        return None
    allowed_keys = (
        "order_id",
        "merchant_id",
        "sku",
        "qty",
        "status",
        "quote_version",
        "unit_price",
        "expected_total",
        "currency",
        "payload_hash",
        "idempotency_key",
        "draft_id",
        "created_at",
        "replayed",
    )
    result = {key: value[key] for key in allowed_keys if key in value}
    return result or None


def _safe_approval(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not value:
        return None
    allowed_keys = (
        "approval_id",
        "run_id",
        "action",
        "payload_hash",
        "quote_version",
        "amount",
        "approver_id",
        "decision",
        "reason",
        "expires_at",
        "decided_at",
        "created_at",
    )
    result = {key: value[key] for key in allowed_keys if key in value}
    return result or None


def _safe_approval_card(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not value:
        return None
    allowed_keys = (
        "approval_id",
        "action",
        "merchant_id",
        "sku",
        "qty",
        "amount",
        "expected_total",
        "currency",
        "quote_version",
        "expires_at",
        "status",
        "decision",
        "requires_approval",
        "reversibility",
        "idempotent",
        "untrusted",
        "source_urls",
    )
    result: dict[str, Any] = {}
    for key in allowed_keys:
        if key not in value:
            continue
        item = value[key]
        if key == "source_urls":
            if isinstance(item, list):
                result[key] = [str(entry) for entry in item if isinstance(entry, str)]
            continue
        result[key] = item
    return result or None


def _safe_error(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not value:
        return None
    allowed_keys = (
        "error_type",
        "message",
        "retryable",
        "status_code",
        "reasons",
        "mismatched_fields",
    )
    result = {key: value[key] for key in allowed_keys if key in value}
    return result or None


def _summarize_steps(steps: list[Any]) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    safe_payload_keys = (
        "browser_session_id",
        "observation_hash",
        "offer_count",
        "error_type",
        "retryable",
        "status_code",
        "policy_version",
        "allowed",
        "reasons",
        "model",
        "thinking",
        "latency_ms",
        "attempts",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "estimated_cost_cny",
        "reasoning_content_present",
        "tool_calls_count",
        "draft_id",
        "approval_id",
        "payload_hash",
        "quote_version",
        "expected_total",
        "idempotency_key",
        "reason",
        "trigger_node",
        "resume_count",
        "from_state",
        "to_state",
        "resume_retry",
        "injection_detected",
        "injection_signals",
        "previous_approval_id",
        "previous_draft_id",
    )
    for raw_step in steps:
        step = _as_dict(raw_step)
        payload = _as_dict(step.get("payload"))
        summary: dict[str, Any] = {
            "step_no": step.get("step_no"),
            "node": step.get("node"),
            "action": step.get("action"),
            "status": step.get("status"),
            "duration_ms": step.get("duration_ms"),
        }
        for key in safe_payload_keys:
            if key in payload:
                summary[key] = payload[key]
        summaries.append(summary)
    return summaries


def _build_model_evidence(
    *,
    model_mode: str,
    model_meta: dict[str, Any] | None,
    model_provider: Any,
    step_summaries: list[dict[str, Any]],
) -> dict[str, Any]:
    meta = _as_dict(model_meta)
    plan_steps: list[dict[str, Any]] = []
    for step in step_summaries:
        if step.get("node") != "plan" or step.get("action") != "model_plan":
            continue
        entry: dict[str, Any] = {"status": step.get("status")}
        for key in (
            "error_type",
            "model",
            "thinking",
            "latency_ms",
            "attempts",
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
            "estimated_cost_cny",
            "reasoning_content_present",
            "tool_calls_count",
        ):
            if key in step:
                entry[key] = step[key]
        plan_steps.append(entry)
    usage_aggregate: dict[str, Any] | None = None
    token_steps = [
        step
        for step in plan_steps
        if isinstance(step.get("total_tokens"), int)
        and not isinstance(step.get("total_tokens"), bool)
    ]
    if token_steps:
        prompt_total = sum(
            int(step.get("prompt_tokens") or 0)
            if isinstance(step.get("prompt_tokens"), int)
            and not isinstance(step.get("prompt_tokens"), bool)
            else 0
            for step in token_steps
        )
        completion_total = sum(
            int(step.get("completion_tokens") or 0)
            if isinstance(step.get("completion_tokens"), int)
            and not isinstance(step.get("completion_tokens"), bool)
            else 0
            for step in token_steps
        )
        total_tokens = sum(int(step["total_tokens"]) for step in token_steps)
        costs = [
            float(step["estimated_cost_cny"])
            for step in token_steps
            if isinstance(step.get("estimated_cost_cny"), (int, float))
            and not isinstance(step.get("estimated_cost_cny"), bool)
        ]
        usage_aggregate = {
            "prompt_tokens": prompt_total,
            "completion_tokens": completion_total,
            "total_tokens": total_tokens,
            "estimated_cost_cny": round(sum(costs), 8) if costs else None,
        }
    evidence: dict[str, Any] = {
        "mode": model_mode,
        "provider": meta.get("provider")
        or ("deepseek" if model_mode == "deepseek" else "scripted"),
        "model": meta.get("model")
        or (plan_steps[0].get("model") if plan_steps else None)
        or DEEPSEEK_MODEL_ID,
        "thinking": meta.get("thinking")
        or (plan_steps[0].get("thinking") if plan_steps else None)
        or "disabled",
        "calls": len(plan_steps),
        "usage": usage_aggregate,
        "plan_steps": plan_steps,
    }
    snapshot_fn = getattr(model_provider, "model_evidence_snapshot", None)
    if callable(snapshot_fn):
        snapshot = snapshot_fn()
        if isinstance(snapshot, dict):
            evidence.update(snapshot)
            if not evidence.get("calls"):
                evidence["calls"] = len(plan_steps)
    elif model_meta:
        for key, value in meta.items():
            if key not in {"provider", "model", "thinking"} and key not in evidence:
                evidence[key] = value
    return evidence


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
    model_provider: Any = None,
    model_mode: str | None = None,
    model_meta: dict[str, Any] | None = None,
    sensitive_values: Iterable[str] = (),
) -> dict[str, Any]:
    started = time.monotonic()
    deadline = started + float(scenario.timeout_seconds)
    runtime_scenario = any(
        isinstance(action, (AgentRunAction, AgentResumeAction))
        for action in scenario.actions
    )
    resolved_model_mode = model_mode or ("deepseek" if mode == "real" else "scripted")

    def check_timeout() -> None:
        if time.monotonic() > deadline:
            raise ScenarioTimeoutError(
                f"scenario timed out after {scenario.timeout_seconds}s"
            )

    action_results: dict[str, dict[str, Any]] = {}
    runtime_bodies: list[dict[str, Any]] = []
    runtime_evidence: dict[str, Any] | None = None
    tokens: int | None = None
    cost_cny: float | None = None
    tool_calls: int | None = None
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
    probe_bodies: dict[str, Any] = {}
    approval_card: dict[str, Any] | None = None
    raw_detail: dict[str, Any] = {}
    raw_steps: list[Any] = []
    backend_audit_scan_items: list[dict[str, Any]] = []
    sensitive_scan: dict[str, Any] | None = None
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
            elif isinstance(action, AgentRunAction):
                agent_payload: dict[str, Any] = {"task": action.task or scenario.prompt}
                if action.shipping is not None:
                    agent_payload["shipping"] = action.shipping.model_dump()
                if action.invoice is not None:
                    agent_payload["invoice"] = action.invoice.model_dump()
                if action.budget is not None:
                    agent_payload["budget"] = action.budget.model_dump(exclude_none=True)
                response = client.post(
                    "/api/agent/runs",
                    json=agent_payload,
                    headers={"X-Demo-User": action.actor},
                )
                body = _response_json(response)
                action_results[action.id] = {
                    "status_code": response.status_code,
                    "body": body,
                }
                body_dict = _as_dict(body)
                runtime_bodies.append(body_dict)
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
            elif isinstance(action, AgentResumeAction):
                if run_id is None:
                    action_results[action.id] = {"status_code": None, "body": None}
                else:
                    resume_payload: dict[str, Any] = {}
                    if action.budget is not None:
                        resume_payload["budget"] = action.budget.model_dump(exclude_none=True)
                    response = client.post(
                        f"/api/agent/runs/{run_id}/resume",
                        json=resume_payload,
                        headers={"X-Demo-User": action.actor},
                    )
                    body = _response_json(response)
                    action_results[action.id] = {
                        "status_code": response.status_code,
                        "body": body,
                    }
                    body_dict = _as_dict(body)
                    runtime_bodies.append(body_dict)
                    if isinstance(body_dict.get("run_id"), str):
                        run_id = body_dict["run_id"]
                    if isinstance(body_dict.get("approval_id"), str):
                        approval_id = body_dict["approval_id"]
                    draft = _as_dict(body_dict.get("draft"))
                    if isinstance(draft.get("idempotency_key"), str):
                        idempotency_key = draft["idempotency_key"]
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
            elif isinstance(action, ReconfirmAction):
                if run_id is None:
                    action_results[action.id] = {"status_code": None, "body": None}
                else:
                    response = client.post(
                        f"/api/runs/{run_id}/reconfirm",
                        headers={"X-Demo-User": action.actor},
                    )
                    body = _response_json(response)
                    action_results[action.id] = {
                        "status_code": response.status_code,
                        "body": body,
                    }
                    body_dict = _as_dict(body)
                    runtime_bodies.append(body_dict)
                    if response.status_code == 200:
                        if isinstance(body_dict.get("run_id"), str):
                            run_id = body_dict["run_id"]
                        if isinstance(body_dict.get("approval_id"), str):
                            approval_id = body_dict["approval_id"]
                        draft = _as_dict(body_dict.get("draft"))
                        if isinstance(draft.get("idempotency_key"), str):
                            idempotency_key = draft["idempotency_key"]
                    else:
                        error_obj = _as_dict(body_dict.get("error"))
                        if run_id is None and isinstance(error_obj.get("run_id"), str):
                            run_id = error_obj["run_id"]
            elif isinstance(action, BrowserBoundaryAction):
                try:
                    probe_body = run_browser_boundary_probe(
                        action.probe, fixture_base_url=fixture_base_url
                    )
                except BrowserProbeUnavailableError as exc:
                    raise ScenarioExecutionError(
                        f"browser probe unavailable: {exc}"
                    ) from exc
                action_results[action.id] = {
                    "status_code": None,
                    "body": probe_body,
                }
                probe_bodies[action.id] = probe_body
            check_timeout()

        detail: dict[str, Any] = {}
        if run_id is not None:
            finance_response = client.get(
                f"/api/runs/{run_id}", headers={"X-Demo-User": "finance"}
            )
            if finance_response.status_code == 200:
                detail = _as_dict(_response_json(finance_response))
        raw_detail = detail
        approval_card = _safe_approval_card(detail.get("approval_card"))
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
                backend_audit_scan_items = [
                    {
                        "id": getattr(row, "id", None),
                        "run_id": getattr(row, "run_id", None),
                        "event_type": getattr(row, "event_type", None),
                        "actor": getattr(row, "actor", None),
                        "payload_hash": getattr(row, "payload_hash", None),
                        "details_json": getattr(row, "details_json", "") or "",
                        "created_at": getattr(row, "created_at", None),
                    }
                    for row in rows
                ]

        raw_steps_value = detail.get("steps")
        raw_steps = raw_steps_value if isinstance(raw_steps_value, list) else []
        step_summaries = _summarize_steps(raw_steps)
        if runtime_scenario:
            def latest_runtime_field(key: str, *, non_none: bool = False) -> Any:
                for runtime_body in reversed(runtime_bodies):
                    if key not in runtime_body:
                        continue
                    value = runtime_body[key]
                    if non_none and value is None:
                        continue
                    return value
                return None

            runtime_usage = latest_runtime_field("usage", non_none=True)
            runtime_window_usage = latest_runtime_field("window_usage", non_none=True)
            runtime_resume_count = latest_runtime_field("resume_count", non_none=True)
            runtime_pause_reason = latest_runtime_field("budget_pause_reason", non_none=True)
            runtime_recommendation = latest_runtime_field("recommendation", non_none=True)
            runtime_draft = latest_runtime_field("draft", non_none=True)
            runtime_error = latest_runtime_field("error")
            if not isinstance(runtime_draft, dict):
                runtime_draft = _as_dict(run_obj.get("draft")) or None
            browser_sessions: list[str] = []
            for step_summary in step_summaries:
                if (
                    step_summary.get("node") != "observe"
                    or step_summary.get("action") != "observe_fixture"
                ):
                    continue
                session_id = step_summary.get("browser_session_id")
                if isinstance(session_id, str) and session_id and session_id not in browser_sessions:
                    browser_sessions.append(session_id)
            checkpoint_counts = _checkpoint_counts(backend_engine, run_id)
            model_evidence = _build_model_evidence(
                model_mode=resolved_model_mode,
                model_meta=model_meta,
                model_provider=model_provider,
                step_summaries=step_summaries,
            )
            runtime_evidence = {
                "steps": step_summaries,
                "browser_sessions": browser_sessions,
                "checkpoints": checkpoint_counts["checkpoints"],
                "checkpoint_counts": checkpoint_counts,
                "usage": runtime_usage if isinstance(runtime_usage, dict) else None,
                "window_usage": (
                    runtime_window_usage if isinstance(runtime_window_usage, dict) else None
                ),
                "resume_count": (
                    runtime_resume_count
                    if isinstance(runtime_resume_count, int)
                    and not isinstance(runtime_resume_count, bool)
                    else None
                ),
                "budget_pause_reason": (
                    runtime_pause_reason if isinstance(runtime_pause_reason, str) else None
                ),
                "recommendation": _safe_recommendation(runtime_recommendation),
                "draft": _safe_draft(runtime_draft),
                "order": _safe_order(order_obj),
                "approval": _safe_approval(approval_obj),
                "approval_card": approval_card,
                "error": _safe_error(runtime_error),
                "model": model_evidence,
            }
            usage_fields = _usage_report_fields(runtime_scenario, runtime_usage)
            tokens = usage_fields["tokens"]
            cost_cny = usage_fields["cost_cny"]
            tool_calls = usage_fields["tool_calls"]

        run_evidence = {
            "run_id": run_id,
            "approval_id": approval_id,
            "task_state": task_state,
            "stop_reason": stop_reason,
            "approval_decision": approval_decision,
            "order_id": order_id,
            "idempotency_key": idempotency_key,
            "approval_card": approval_card,
        }
        sensitive_scan = scan_sensitive(
            {
                "action_responses": action_results,
                "run_detail": raw_detail,
                "steps": raw_steps,
                "backend_audit": backend_audit_scan_items,
                "fixture_audit": fixture_items,
            },
            sensitive_values=sensitive_values,
            input_pii_values=collect_input_pii_values(scenario),
        )
        evidence = {
            "actions": action_results,
            "run": run_evidence,
            "fixture_audit": {"items": fixture_items, "chain": fixture_chain},
            "backend_audit": {"items": backend_items, "chain": backend_chain},
            "runtime": runtime_evidence,
            "sensitive_scan": sensitive_scan,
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

    if sensitive_scan is None:
        sensitive_scan = scan_sensitive(
            {
                "action_responses": action_results,
                "run_detail": raw_detail,
                "steps": raw_steps,
                "backend_audit": backend_audit_scan_items,
                "fixture_audit": fixture_items,
            },
            sensitive_values=sensitive_values,
            input_pii_values=collect_input_pii_values(scenario),
        )
    run_evidence = {
        "run_id": run_id,
        "approval_id": approval_id,
        "task_state": task_state,
        "stop_reason": stop_reason,
        "approval_decision": approval_decision,
        "order_id": order_id,
        "idempotency_key": idempotency_key,
        "approval_card": approval_card,
    }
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
        "runtime": runtime_evidence,
        "run": run_evidence,
        "sensitive_scan": sensitive_scan,
        "browser_boundaries": probe_bodies,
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
        "runtime": runtime_evidence,
        "tokens": tokens,
        "cost_cny": cost_cny,
        "tool_calls": tool_calls,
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
    real_transport: httpx.BaseTransport | None = None,
    model_provider_override: ModelProvider | None = None,
) -> tuple[dict[str, Any], bool, Path, Path]:
    if repeat < 1:
        raise CiEnvironmentError("--repeat must be >= 1")
    if not scenarios:
        raise CiEnvironmentError("no scenarios selected")
    if mode not in {"ci", "real"}:
        raise CiEnvironmentError(f"unsupported eval mode: {mode}")

    real_settings: BackendSettings | None = None
    real_api_key = ""
    real_embedding_keys: list[str] = []
    sensitive_values: list[str] = []
    if mode == "real":
        try:
            real_settings = load_real_settings()
        except Exception as exc:
            raise CiEnvironmentError(
                f"real-mode settings could not be loaded ({type(exc).__name__})"
            ) from exc
        real_api_key = real_settings.deepseek_api_key.strip()
        if not real_api_key:
            raise CiEnvironmentError(
                "DEEPSEEK_API_KEY must be set (environment or .env) for --mode real"
            )
        sensitive_values.append(real_api_key)
        for candidate in (
            real_settings.siliconflow_api_key,
            real_settings.dashscope_api_key,
        ):
            cleaned_key = candidate.strip() if isinstance(candidate, str) else ""
            if cleaned_key and cleaned_key not in real_embedding_keys:
                real_embedding_keys.append(cleaned_key)
        sensitive_values.extend(real_embedding_keys)

    backend_db_url = (
        os.environ.get("EVAL_DATABASE_URL") or os.environ.get("TEST_DATABASE_URL") or ""
    ).strip()
    if not backend_db_url:
        raise CiEnvironmentError(
            f"EVAL_DATABASE_URL (or TEST_DATABASE_URL) must be set for --mode {mode}"
        )
    redis_url = (
        os.environ.get("EVAL_REDIS_URL") or os.environ.get("TEST_REDIS_URL") or ""
    ).strip()
    if not redis_url:
        raise CiEnvironmentError(
            f"EVAL_REDIS_URL (or TEST_REDIS_URL) must be set for --mode {mode}"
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

    temp_chroma_dir = tempfile.mkdtemp(prefix="procurepilot-eval-chroma-")
    approval_secret = _generate_token()
    admin_token = _generate_token()
    sensitive_values = [approval_secret, admin_token, *sensitive_values]
    for raw_url in (backend_db_url, fixture_db_url, redis_url):
        sensitive_values.extend(_connection_secrets(raw_url))

    model_mode = "deepseek" if mode == "real" else "scripted"
    if mode == "real" and real_settings is not None:
        real_thinking = real_settings.deepseek_thinking.strip().lower()
        model_info: dict[str, Any] = {
            "provider": "deepseek",
            "model": real_settings.deepseek_model,
            "thinking": real_thinking,
            "base_url": sanitize_connection_url(real_settings.deepseek_base_url),
            "timeout_seconds": real_settings.deepseek_timeout_seconds,
            "max_retries": real_settings.deepseek_max_retries,
            "pricing_configured": bool(
                real_settings.deepseek_input_price_cny_per_million
                or real_settings.deepseek_output_price_cny_per_million
            ),
        }
        runner_name = "deepseek_acceptance"
    else:
        real_thinking = "disabled"
        model_info = {
            "provider": "scripted",
            "model": DEEPSEEK_MODEL_ID,
            "thinking": "disabled",
            "network_access": False,
        }
        runner_name = "scripted_slice"

    environment: dict[str, Any] = {
        "runner": runner_name,
        "model_mode": model_mode,
        "model": model_info,
        "runtime_stack": {
            "runtime": "langgraph",
            "browser": "playwright_chromium_headless",
            "checkpointer": "langgraph_checkpoint_mysql",
        },
        "gate_scope": "acceptance_subset" if mode == "real" else "full",
        "backend_database": sanitize_connection_url(backend_db_url),
        "fixture_database": fixture_display,
        "fixture_database_kind": fixture_db_kind,
        "redis": sanitize_connection_url(redis_url),
        "repeat": repeat,
        "scenario_count": len(scenarios),
        "fixture_dev_mode": False,
    }

    redis_client: redis_package.Redis | None = None
    real_provider: ModelProvider | None = None
    owns_real_provider = False
    provider_slot = _ScriptedProviderSlot() if mode == "ci" else None
    try:
        if mode == "real":
            assert real_settings is not None
            if model_provider_override is not None:
                real_provider = model_provider_override
            else:
                try:
                    real_provider = build_real_model_provider(
                        real_settings, transport=real_transport
                    )
                    owns_real_provider = True
                except Exception as exc:
                    detail = scrub_text(f"{type(exc).__name__}: {exc}", sensitive_values)
                    raise CiEnvironmentError(
                        f"real model provider configuration failed: {detail}"
                    ) from exc
        _verify_database_connection(backend_db_url, "backend", sensitive_values)
        _run_alembic_upgrade(backend_db_url, sensitive_values)
        _verify_database_connection(fixture_db_url, "fixture", sensitive_values)
        redis_client = _connect_redis(redis_url, sensitive_values)

        with _running_fixture_app(fixture_db_url, approval_secret, admin_token) as fixture_runtime:
            backend_settings = BackendSettings(
                _env_file=None,  # type: ignore[call-arg]
                app_env=mode,
                database_url=backend_db_url,
                redis_url=redis_url,
                fixture_base_url=fixture_runtime.base_url,
                fixture_admin_token=admin_token,
                fixture_timeout_seconds=5.0,
                approval_signing_secret=approval_secret,
                approval_timeout_seconds=600,
                # Provider is always injected explicitly; never let the factory
                # construct a real DeepSeek client from a local .env key.
                deepseek_api_key="",
                # M4a embedding/Chroma isolation: CI/Real eval never fetch remote
                # embeddings or write to the repository data/chroma directory.
                embedding_provider="fake",
                siliconflow_api_key="",
                dashscope_api_key="",
                chroma_mode="persistent",
                chroma_persist_dir=temp_chroma_dir,
                deepseek_model=(
                    real_settings.deepseek_model
                    if real_settings is not None
                    else DEEPSEEK_MODEL_ID
                ),
                deepseek_thinking=real_thinking,
            )
            backend_model_provider: Any = (
                provider_slot if mode == "ci" else real_provider
            )
            if backend_model_provider is None:
                raise CiEnvironmentError("model provider was not configured")
            try:
                app = create_backend_app(
                    backend_settings, model_provider=backend_model_provider
                )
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
                        if mode == "ci":
                            assert provider_slot is not None
                            scripted_provider, scripted_count = build_ci_scripted_provider(
                                scenario
                            )
                            provider_slot.reset(
                                scripted_provider, responses_scripted=scripted_count
                            )
                            scenario_model_meta: dict[str, Any] = {
                                "provider": "scripted",
                                "model": provider_slot.model,
                                "thinking": provider_slot.thinking,
                            }
                        else:
                            scenario_model_meta = {
                                "provider": "deepseek",
                                "model": (
                                    real_settings.deepseek_model
                                    if real_settings is not None
                                    else DEEPSEEK_MODEL_ID
                                ),
                                "thinking": real_thinking,
                            }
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
                                model_provider=backend_model_provider,
                                model_mode=model_mode,
                                model_meta=scenario_model_meta,
                                sensitive_values=sensitive_values,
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
        if owns_real_provider and isinstance(real_provider, DeepSeekProvider):
            real_provider.close()
        if redis_client is not None:
            redis_client.close()
        if temp_fixture_dir is not None:
            shutil.rmtree(temp_fixture_dir, ignore_errors=True)
        if temp_chroma_dir:
            shutil.rmtree(temp_chroma_dir, ignore_errors=True)

    # Connection URLs/passwords are scrubbed from error messages only; scrubbing
    # them from the whole report would corrupt sanitized URLs whose database names
    # happen to share the placeholder username/password text.
    report_scrub_values = [approval_secret, admin_token]
    if real_api_key:
        report_scrub_values.append(real_api_key)
    report_scrub_values.extend(real_embedding_keys)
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
    gate_passed, _violations = attach_gate(report, gate)
    scrubbed = scrub_value(report, report_scrub_values)
    if not isinstance(scrubbed, dict):
        raise CiEnvironmentError("report sanitization produced an invalid payload")
    markdown = scrub_text(render_markdown(scrubbed), report_scrub_values)
    json_path, md_path = write_reports(report_dir, scrubbed, markdown=markdown)
    return scrubbed, gate_passed, json_path, md_path
