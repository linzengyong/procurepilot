"""M6a real browser end-to-end acceptance check (offline, no .env, no real keys).

Starts a temporary SQLite fixture app, a temporary SQLite backend app with an
injected deterministic scripted ModelProvider, fake embedding provider and
temporary Chroma, Vite dev server, and drives the real UI with headless
Chromium. All network traffic stays on 127.0.0.1; screenshots are written to
``data/frontend-review/m6a/e2e-*.png`` (gitignored).

Usage: uv run python scripts/check_frontend_e2e.py
"""

from __future__ import annotations

import gc
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from playwright.sync_api import Page, expect, sync_playwright
from sqlalchemy import select

from backend.app.config import Settings as BackendSettings
from backend.app.factory import create_app as create_backend_app
from backend.app.models import AuditEvent, Base
from backend.app.redis_client import InMemoryRateLimiter
from backend.integrations.events import NullEventSink
from backend.model.embedding import HashingEmbeddingProvider
from backend.model.fake import proposal_response, scripted_error_response
from backend.model.provider import (
    DEEPSEEK_MODEL_ID,
    ModelRequest,
    ModelResponse,
    ModelUsage,
)
from fixture.app import create_app as create_fixture_app
from fixture.config import Settings as FixtureSettings

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = REPO_ROOT / "frontend"
SCREENSHOT_DIR = REPO_ROOT / "data" / "frontend-review" / "m6a"
FRONTEND_URL = "http://127.0.0.1:5173"
BACKEND_URL = "http://127.0.0.1:8000"
SNAPSHOT_LABEL = "内置示例快照（已验证结果摘要，本地暂无评测报告）"
XSS_PAYLOAD = (
    '<img src=x onerror="window.__xss=1"> 与 <script>window.__xss=1</script>'
)


class E2EError(RuntimeError):
    """Raised when an end-to-end assertion fails."""


class DeterministicScriptedProvider:
    """Offline ModelProvider keyed by ModelRequest.purpose (no network)."""

    model = DEEPSEEK_MODEL_ID

    def __init__(self) -> None:
        self.thinking = "disabled"
        self.purposes: list[str] = []

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.purposes.append(request.purpose)
        if request.purpose == "procurement_plan":
            return proposal_response(
                {
                    "merchant_id": "northshop",
                    "sku": "NS-A1",
                    "qty": 1,
                    "rationale": (
                        "Aurora A1 is compliant, in stock and within policy budget"
                    ),
                }
            )
        if request.purpose == "policy_rag_answer":
            question = _extract_policy_question(request)
            if "预算" in question or "上限" in question:
                payload: dict[str, Any] = {
                    "answerable": True,
                    "answer": "单笔订单的商品价格上限为 4000.00 CNY。",
                    "citations": ["policy-v1-budget-cap#chunk-0"],
                }
            else:
                payload = {"answerable": False, "answer": "", "citations": []}
            return ModelResponse(
                ok=True,
                content=json.dumps(payload, ensure_ascii=False),
                structured=payload,
                usage=ModelUsage(
                    prompt_tokens=80,
                    completion_tokens=24,
                    total_tokens=104,
                ),
                model=DEEPSEEK_MODEL_ID,
                latency_ms=5,
                finish_reason="stop",
                thinking="disabled",
                attempts=1,
            )
        return scripted_error_response(
            "model_not_scripted",
            message="unexpected scripted purpose",
            retryable=False,
        )


def _extract_policy_question(request: ModelRequest) -> str:
    for message in request.messages:
        if message.role != "user":
            continue
        _, _, raw = message.content.partition("\n")
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(parsed, dict) and isinstance(parsed.get("question"), str):
            return str(parsed["question"])
    return ""


# --------------------------------------------------------------------- helpers
def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise E2EError(message)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _require_port_free(port: int, label: str) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError as exc:
            raise E2EError(
                f"{label} port {port} is already in use; stop that process and retry"
            ) from exc


def _start_server(
    app: Any, *, host: str, port: int, label: str
) -> tuple[uvicorn.Server, threading.Thread]:
    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,
        timeout_graceful_shutdown=5,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(
        target=server.run, name=f"m6a-e2e-{label}", daemon=True
    )
    thread.start()
    return server, thread


def _stop_server(server: uvicorn.Server, thread: threading.Thread) -> None:
    server.should_exit = True
    thread.join(timeout=10)
    if thread.is_alive():
        server.force_exit = True
        thread.join(timeout=5)
    if thread.is_alive():
        raise E2EError("local app server thread did not stop cleanly")


def _wait_healthz(
    url: str,
    *,
    label: str,
    thread: threading.Thread | None = None,
    timeout: float = 30.0,
) -> None:
    deadline = time.monotonic() + timeout
    last_error = "timeout"
    while time.monotonic() < deadline:
        if thread is not None and not thread.is_alive():
            raise E2EError(f"{label} server exited before becoming healthy")
        try:
            response = httpx.get(url, timeout=1.0)
            if response.status_code == 200:
                body = response.json()
                if isinstance(body, dict) and body.get("status") == "ok":
                    return
        except (httpx.HTTPError, ValueError) as exc:
            last_error = type(exc).__name__
        time.sleep(0.1)
    raise E2EError(f"{label} server did not become healthy ({last_error})")


def _wait_until(
    predicate: Callable[[], bool], *, label: str, timeout: float = 15.0
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.15)
    raise E2EError(f"timed out waiting for {label}")


def _npm_executable() -> str:
    candidate = shutil.which("npm.cmd") if os.name == "nt" else shutil.which("npm")
    if not candidate:
        raise E2EError("npm executable was not found on PATH")
    return candidate


def _stop_process_tree(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _start_vite() -> subprocess.Popen[bytes]:
    if not (FRONTEND_DIR / "node_modules").exists():
        raise E2EError(
            "frontend/node_modules is missing; run `npm install` in frontend/ first"
        )
    _require_port_free(5173, "Vite dev server")
    command = [
        _npm_executable(),
        "run",
        "dev",
        "--",
        "--host",
        "127.0.0.1",
        "--port",
        "5173",
        "--strictPort",
    ]
    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    process = subprocess.Popen(
        command,
        cwd=FRONTEND_DIR,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )
    deadline = time.monotonic() + 45.0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise E2EError(
                "Vite dev server exited early "
                f"(exit code {process.returncode}); port 5173 may already be in use"
            )
        try:
            response = httpx.get(FRONTEND_URL + "/", timeout=1.0)
            if response.status_code == 200:
                return process
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    _stop_process_tree(process)
    raise E2EError("Vite dev server did not become ready on 127.0.0.1:5173")


def _release_chroma_clients(apps: list[Any]) -> None:
    for app in apps:
        try:
            service = getattr(app.state, "policy_qa_service", None)
            store = getattr(service, "vector_store", None)
            client = getattr(store, "_client", None)
            close_fn = getattr(client, "close", None)
            if callable(close_fn):
                close_fn()
            if store is not None and hasattr(store, "_client"):
                store._client = None
        except Exception:
            pass
    try:
        module = sys.modules.get("chromadb.api.shared_system_client")
        if module is not None:
            module.SharedSystemClient.clear_system_cache()
    except Exception:
        pass


def _cleanup_temp_dir(path: Path) -> None:
    gc.collect()
    for _ in range(8):
        if not path.exists():
            return
        try:
            shutil.rmtree(path)
            return
        except OSError:
            gc.collect()
            time.sleep(0.35)
    shutil.rmtree(path, ignore_errors=True)


# ------------------------------------------------------------------ UI helpers
def _screenshot(page: Page, name: str) -> None:
    page.wait_for_timeout(150)
    page.screenshot(path=str(SCREENSHOT_DIR / name), full_page=False)


def _assert_no_overflow(page: Page, label: str) -> None:
    metrics = page.evaluate(
        """() => ({
            doc: document.documentElement.scrollWidth,
            body: document.body.scrollWidth,
            inner: window.innerWidth,
        })"""
    )
    doc_width = int(metrics["doc"])
    body_width = int(metrics["body"])
    inner_width = int(metrics["inner"])
    if doc_width > inner_width + 1 or body_width > inner_width + 1:
        raise E2EError(
            f"{label}: horizontal overflow detected "
            f"(documentElement={doc_width}, body={body_width}, innerWidth={inner_width})"
        )


def _switch_role(page: Page, label: str) -> None:
    page.get_by_test_id("role-switch").get_by_text(label, exact=True).click()
    page.wait_for_timeout(120)


def _switch_view(page: Page, label: str) -> None:
    page.get_by_test_id("view-switch").get_by_text(label, exact=True).click()
    page.wait_for_timeout(120)


def _run_id_from_url(page: Page) -> str:
    value = page.evaluate(
        "() => new URLSearchParams(window.location.search).get('run')"
    )
    if not isinstance(value, str) or not value.startswith("run_"):
        raise E2EError("browser URL does not contain a run id")
    return value


def _wait_new_run_url(page: Page, previous_run_id: str | None = None) -> str:
    page.wait_for_function(
        """(previous) => {
            const current = new URLSearchParams(window.location.search).get('run') || '';
            return current.startsWith('run_') && current !== previous;
        }""",
        arg=previous_run_id,
        timeout=15_000,
    )
    return _run_id_from_url(page)


# ----------------------------------------------------------------- API helpers
def _backend_run(client: httpx.Client, run_id: str) -> dict[str, Any]:
    response = client.get(
        f"/api/runs/{run_id}", headers={"X-Demo-User": "finance"}
    )
    if response.status_code != 200:
        raise E2EError(f"backend GET run failed with HTTP {response.status_code}")
    body = response.json()
    if not isinstance(body, dict):
        raise E2EError("backend run response was not an object")
    return body


def _verify_backend_audit(client: httpx.Client) -> int:
    response = client.get(
        "/api/audit/verify", headers={"X-Demo-User": "finance"}
    )
    if response.status_code != 200:
        raise E2EError(
            f"backend /api/audit/verify failed with HTTP {response.status_code}"
        )
    body = response.json()
    if not isinstance(body, dict) or body.get("valid") is not True:
        raise E2EError("backend audit chain is not valid")
    count = body.get("count")
    return int(count) if isinstance(count, int) else 0


def _verify_fixture_audit(client: httpx.Client) -> int:
    response = client.get("/api/audit/verify")
    if response.status_code != 200:
        raise E2EError(
            f"fixture /api/audit/verify failed with HTTP {response.status_code}"
        )
    body = response.json()
    if not isinstance(body, dict) or body.get("valid") is not True:
        raise E2EError("fixture audit chain is not valid")
    count = body.get("count")
    return int(count) if isinstance(count, int) else 0


def _fixture_audit_items(client: httpx.Client) -> list[dict[str, Any]]:
    response = client.get("/api/audit", params={"limit": 500})
    if response.status_code != 200:
        raise E2EError(f"fixture /api/audit failed with HTTP {response.status_code}")
    body = response.json()
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise E2EError("fixture /api/audit returned no items list")
    return [item for item in items if isinstance(item, dict)]


def _fixture_order_created_count(client: httpx.Client) -> int:
    return sum(
        1
        for item in _fixture_audit_items(client)
        if item.get("event_type") == "order_created"
    )


def _fixture_order(client: httpx.Client, order_id: str) -> dict[str, Any]:
    response = client.get(f"/api/orders/{order_id}")
    if response.status_code != 200:
        raise E2EError(f"fixture GET order failed with HTTP {response.status_code}")
    body = response.json()
    if not isinstance(body, dict):
        raise E2EError("fixture order response was not an object")
    return body


def _backend_audit_event_types(app: Any, run_id: str) -> list[str]:
    with app.state.session_factory() as session:
        rows = session.scalars(
            select(AuditEvent)
            .where(AuditEvent.run_id == run_id)
            .order_by(AuditEvent.id.asc())
        ).all()
        return [str(row.event_type) for row in rows]


def _assert_result_audit_valid(page: Page) -> None:
    line = page.get_by_test_id("audit-result-line")
    expect(line).to_have_attribute("data-audit-valid", "true", timeout=15_000)
    expect(line).to_contain_text("审计校验通过", timeout=15_000)


# ------------------------------------------------------------------ main flow
def _run_browser_flow(
    page: Page,
    *,
    backend_client: httpx.Client,
    fixture_client: httpx.Client,
    backend_app: Any,
) -> dict[str, str]:
    # 1. Empty state + real health/audit badges.
    page.goto(FRONTEND_URL + "/", wait_until="load")
    expect(page.get_by_test_id("topbar")).to_be_visible(timeout=15_000)
    expect(page.get_by_test_id("empty-state")).to_be_visible(timeout=15_000)
    backend_badge = page.get_by_test_id("backend-status-badge")
    expect(backend_badge).to_have_attribute("data-status", "ok", timeout=15_000)
    expect(backend_badge).to_contain_text("后端已连接")
    audit_badge = page.get_by_test_id("audit-status-badge")
    expect(audit_badge).to_have_attribute("data-status", "valid", timeout=15_000)
    expect(audit_badge).to_contain_text("审计链有效")
    _assert_no_overflow(page, "1440 empty")
    _screenshot(page, "e2e-empty.png")

    # 2. Example task -> async run -> SSE steps / recommendation / pending card.
    expect(page.get_by_test_id("use-example-task")).to_be_enabled()
    page.get_by_test_id("use-example-task").click()
    first_run_id = _wait_new_run_url(page)
    expect(page.get_by_test_id("task-flow")).to_be_visible(timeout=15_000)
    expect(page.get_by_test_id("recommendation-card")).to_be_visible(
        timeout=30_000
    )
    expect(page.get_by_test_id("recommendation-card")).to_contain_text(
        "Aurora A1"
    )
    expect(page.get_by_test_id("recommendation-card")).to_contain_text("3299.00")
    pending_card = page.get_by_test_id("approval-card")
    expect(pending_card).to_be_visible(timeout=30_000)
    expect(pending_card).to_have_attribute("data-status", "pending")
    expect(page.get_by_test_id("approve-button")).to_be_disabled()
    expect(page.get_by_test_id("reject-button")).to_be_disabled()
    expect(pending_card).to_contain_text("切换为“主管”后审批")
    expect(pending_card).to_contain_text("3299.00")
    expect(pending_card).to_contain_text("quote_version 1")

    # Right panel: graph nodes/replay/detail, then policy citations tab.
    expect(page.get_by_test_id("right-panel")).to_be_visible(timeout=10_000)
    expect(page.get_by_test_id("graph-canvas")).to_be_visible(timeout=10_000)
    expect(page.get_by_test_id("graph-node-observe")).to_be_visible(
        timeout=10_000
    )
    expect(page.get_by_test_id("replay-controls")).to_be_visible()
    expect(page.get_by_test_id("node-detail")).to_be_visible()
    page.get_by_test_id("right-tab-policy").click()
    citation_budget = page.get_by_test_id(
        "citation-card-policy-v1-budget-cap#chunk-0"
    )
    expect(citation_budget).to_be_visible(timeout=10_000)
    expect(citation_budget).to_contain_text("policy-v1-budget-cap#chunk-0")
    expect(citation_budget).to_contain_text("active")
    _assert_no_overflow(page, "1440 pending")
    _screenshot(page, "e2e-pending.png")

    # 3. Switch to manager -> approve -> real result card + backend/fixture state.
    _switch_role(page, "主管")
    expect(page.get_by_test_id("approve-button")).to_be_enabled(timeout=10_000)
    page.get_by_test_id("approve-button").click()
    result_card = page.get_by_test_id("result-card")
    expect(result_card).to_be_visible(timeout=30_000)
    expect(result_card).to_have_attribute("data-status", "approved")
    expect(result_card).to_contain_text("订单已创建 · 等待人工付款")
    expect(result_card).to_contain_text("ProcurePilot 不执行支付")
    expect(page.get_by_test_id("no-payment-notice")).to_contain_text(
        "ProcurePilot 不执行支付"
    )
    _assert_result_audit_valid(page)

    _wait_until(
        lambda: _backend_run(backend_client, first_run_id)["run"]["task_state"]
        == "awaiting_payment",
        label="first run awaiting_payment",
    )
    first_detail = _backend_run(backend_client, first_run_id)
    _assert(
        first_detail["run"]["task_state"] == "awaiting_payment",
        "first run task_state mismatch",
    )
    _assert(
        first_detail["run"]["stop_reason"] == "awaiting_payment",
        "first run stop_reason mismatch",
    )
    _assert(
        first_detail["approval"]["decision"] == "approved",
        "first approval decision mismatch",
    )
    first_order = first_detail.get("order")
    _assert(isinstance(first_order, dict), "first order summary missing")
    first_order_id = str(first_order.get("order_id") or "")
    _assert(first_order_id.startswith("order_"), "first order id invalid")
    _assert(first_order.get("status") == "awaiting_payment", "first order status")
    _assert(
        first_order.get("expected_total") == "3299.00",
        "first order total mismatch",
    )
    expect(result_card).to_contain_text(first_order_id)
    expect(result_card).to_contain_text("3299.00")

    result_buttons = result_card.locator("button")
    for index in range(result_buttons.count()):
        text = result_buttons.nth(index).inner_text()
        _assert(
            "支付" not in text and "付款" not in text,
            "result card must not render a payment button",
        )

    backend_audit_count = _verify_backend_audit(backend_client)
    _assert(backend_audit_count > 0, "backend audit count must be positive")
    _verify_fixture_audit(fixture_client)
    _assert(
        _fixture_order_created_count(fixture_client) == 1,
        "fixture order_created count should be 1 after first approval",
    )
    fixture_first_order = _fixture_order(fixture_client, first_order_id)
    _assert(
        fixture_first_order.get("status") == "awaiting_payment",
        "fixture order status should be awaiting_payment",
    )
    _assert(
        fixture_first_order.get("expected_total") == "3299.00",
        "fixture order total mismatch",
    )
    first_backend_events = _backend_audit_event_types(backend_app, first_run_id)
    for event_type in (
        "approval_requested",
        "approval_approved",
        "order_submitted",
        "order_verified",
    ):
        _assert(
            event_type in first_backend_events,
            f"backend audit missing {event_type}",
        )
    _assert(
        first_backend_events.count("approval_approved") == 1,
        "backend approval_approved should occur once",
    )
    _assert(
        first_backend_events.count("order_submitted") == 1,
        "backend order_submitted should occur once",
    )
    _assert(
        first_backend_events.count("order_verified") == 1,
        "backend order_verified should occur once",
    )

    # Graph nodes include approval/approve/gateway steps.
    first_step_pairs = {
        (step.get("node"), step.get("action"))
        for step in first_detail.get("steps", [])
        if isinstance(step, dict)
    }
    for expected_pair in (
        ("approval_gate", "approve"),
        ("tool_gateway", "submit_order"),
        ("tool_gateway", "verify_order"),
    ):
        _assert(
            expected_pair in first_step_pairs,
            f"backend run steps missing {expected_pair[0]}.{expected_pair[1]}",
        )
    expect(page.get_by_test_id("agent-progress")).to_contain_text(
        "主管已批准，进入提交与只读校验"
    )
    page.get_by_test_id("right-tab-graph").click()
    approval_node = page.get_by_test_id("graph-node-approval_gate")
    expect(approval_node).to_be_visible(timeout=10_000)
    expect(approval_node).to_have_attribute("data-status", "done")
    page.get_by_test_id("graph-view-list").click()
    graph_list = page.get_by_test_id("graph-list-view")
    expect(graph_list).to_be_visible(timeout=10_000)
    graph_text = graph_list.inner_text()
    for expected_call in (
        "tool_gateway.submit_order",
        "tool_gateway.verify_order",
    ):
        _assert(
            expected_call in graph_text,
            f"run graph list missing {expected_call}",
        )
    page.get_by_test_id("graph-view-graph").click()
    _screenshot(page, "e2e-approved.png")

    # 4. Explicit new purchase -> manager reject with XSS payload literal,
    #    no auto re-run, no new order.
    page.get_by_test_id("new-purchase").click()
    expect(page.get_by_test_id("empty-state")).to_be_visible(timeout=10_000)
    _switch_role(page, "员工")
    page.get_by_test_id("use-example-task").click()
    rejected_run_id = _wait_new_run_url(page, first_run_id)
    expect(page.get_by_test_id("approval-card")).to_have_attribute(
        "data-status", "pending", timeout=30_000
    )
    _switch_role(page, "主管")
    expect(page.get_by_test_id("reject-button")).to_be_enabled(timeout=10_000)
    page.get_by_test_id("reject-button").click()
    reject_form = page.get_by_test_id("reject-form")
    expect(reject_form).to_be_visible(timeout=10_000)
    reject_form.locator("textarea").fill(XSS_PAYLOAD)
    page.get_by_test_id("confirm-reject").click()
    rejected_card = page.get_by_test_id("approval-card")
    expect(rejected_card).to_have_attribute(
        "data-status", "rejected", timeout=30_000
    )
    expect(rejected_card).to_contain_text("已拒绝，未创建订单")
    expect(rejected_card).to_contain_text(XSS_PAYLOAD)
    _assert(
        rejected_card.locator("img, script").count() == 0,
        "rejected reason must be rendered as literal text without injected elements",
    )
    _assert(
        page.locator('img[src="x"]').count() == 0,
        "injected img must not exist in the page",
    )
    xss_undefined = page.evaluate("() => typeof window.__xss === 'undefined'")
    _assert(xss_undefined is True, "XSS payload must not execute")
    inline_script_absent = page.evaluate(
        """() => Array.from(document.querySelectorAll('script')).every(
            (el) => !(el.textContent || '').includes('window.__xss')
        )"""
    )
    _assert(inline_script_absent is True, "injected script must not exist")

    runs_before = backend_client.get(
        "/api/runs", params={"limit": 200}, headers={"X-Demo-User": "finance"}
    )
    _assert(runs_before.status_code == 200, "backend list runs failed")
    runs_before_count = int(runs_before.json().get("count", -1))

    _wait_until(
        lambda: _backend_run(backend_client, rejected_run_id)["run"]["task_state"]
        == "rejected",
        label="rejected run state",
    )
    page.wait_for_timeout(2200)
    rejected_detail = _backend_run(backend_client, rejected_run_id)
    _assert(
        rejected_detail["run"]["task_state"] == "rejected",
        "rejected run must remain rejected without auto re-run",
    )
    _assert(
        rejected_detail["run"]["stop_reason"] == "approval_rejected",
        "rejected run stop_reason mismatch",
    )
    _assert(
        rejected_detail["approval"]["decision"] == "rejected",
        "rejected approval decision mismatch",
    )
    _assert(
        rejected_detail["approval"].get("reason") == XSS_PAYLOAD,
        "rejected reason must be stored literally",
    )
    _assert(rejected_detail.get("order") is None, "rejected run must have no order")
    _assert(
        _run_id_from_url(page) == rejected_run_id,
        "rejected run URL must not auto-change",
    )
    runs_after = backend_client.get(
        "/api/runs", params={"limit": 200}, headers={"X-Demo-User": "finance"}
    )
    _assert(
        int(runs_after.json().get("count", -2)) == runs_before_count,
        "rejection must not auto-create a new run",
    )
    _assert(
        _fixture_order_created_count(fixture_client) == 1,
        "rejection must not create a fixture order",
    )
    _assert(
        "approval_rejected"
        in _backend_audit_event_types(backend_app, rejected_run_id),
        "rejection audit event missing",
    )
    _screenshot(page, "e2e-rejected.png")

    # 5. Explicit new purchase -> fixture chaos quote_version_changed_after_approval
    #    -> 409 stale -> employee reconfirm -> manager approve -> second order.
    page.get_by_test_id("new-purchase-from-result").click()
    expect(page.get_by_test_id("empty-state")).to_be_visible(timeout=10_000)
    _switch_role(page, "员工")
    page.get_by_test_id("use-example-task").click()
    stale_run_id = _wait_new_run_url(page, rejected_run_id)
    expect(page.get_by_test_id("approval-card")).to_have_attribute(
        "data-status", "pending", timeout=30_000
    )
    chaos_response = fixture_client.post(
        "/_chaos",
        json={"scenarios": ["quote_version_changed_after_approval"]},
    )
    _assert(
        chaos_response.status_code == 200,
        f"fixture /_chaos failed with HTTP {chaos_response.status_code}",
    )
    _switch_role(page, "主管")
    expect(page.get_by_test_id("approve-button")).to_be_enabled(timeout=10_000)
    page.get_by_test_id("approve-button").click()
    stale_card = page.get_by_test_id("approval-card")
    expect(stale_card).to_have_attribute("data-status", "stale", timeout=30_000)
    expect(stale_card).to_contain_text("报价已变更，需要重新确认")
    _screenshot(page, "e2e-stale.png")

    _wait_until(
        lambda: _backend_run(backend_client, stale_run_id)["run"]["task_state"]
        == "awaiting_user_confirmation",
        label="stale run awaiting_user_confirmation",
    )
    stale_detail = _backend_run(backend_client, stale_run_id)
    _assert(
        stale_detail["run"]["task_state"] == "awaiting_user_confirmation",
        "stale run state mismatch",
    )
    _assert(
        stale_detail["run"]["stop_reason"] == "quote_version_mismatch",
        "stale run stop_reason mismatch",
    )
    _assert(
        stale_detail["approval"]["decision"] == "stale",
        "stale approval decision mismatch",
    )
    _assert(stale_detail.get("order") is None, "stale run must not create order")
    _assert(
        _fixture_order_created_count(fixture_client) == 1,
        "stale approval must not create a fixture order",
    )
    stale_events = _backend_audit_event_types(backend_app, stale_run_id)
    _assert(
        "quote_version_mismatch" in stale_events,
        "stale backend audit missing quote_version_mismatch",
    )

    _switch_role(page, "员工")
    expect(page.get_by_test_id("reconfirm-button")).to_be_enabled(
        timeout=10_000
    )
    page.get_by_test_id("reconfirm-button").click()
    expect(page.get_by_test_id("approval-card")).to_have_attribute(
        "data-status", "pending", timeout=30_000
    )
    _switch_role(page, "主管")
    expect(page.get_by_test_id("approve-button")).to_be_enabled(timeout=10_000)
    page.get_by_test_id("approve-button").click()
    second_result = page.get_by_test_id("result-card")
    expect(second_result).to_be_visible(timeout=30_000)
    expect(second_result).to_have_attribute("data-status", "approved")
    _assert_result_audit_valid(page)

    _wait_until(
        lambda: _backend_run(backend_client, stale_run_id)["run"]["task_state"]
        == "awaiting_payment",
        label="second approved run awaiting_payment",
    )
    second_detail = _backend_run(backend_client, stale_run_id)
    second_order = second_detail.get("order")
    _assert(isinstance(second_order, dict), "second order summary missing")
    second_order_id = str(second_order.get("order_id") or "")
    _assert(second_order_id.startswith("order_"), "second order id invalid")
    _assert(second_order_id != first_order_id, "second order must be a new order")
    _assert(
        second_detail["approval"]["decision"] == "approved",
        "second approval decision mismatch",
    )
    _assert(
        second_detail["run"]["stop_reason"] == "awaiting_payment",
        "second run stop_reason mismatch",
    )
    expect(second_result).to_contain_text(second_order_id)
    expect(second_result).to_contain_text("3299.00")
    _assert(
        _fixture_order_created_count(fixture_client) == 2,
        "fixture should have exactly 2 orders after reconfirm approval",
    )
    second_fixture_order = _fixture_order(fixture_client, second_order_id)
    _assert(
        second_fixture_order.get("status") == "awaiting_payment",
        "second fixture order status mismatch",
    )
    _verify_backend_audit(backend_client)
    _verify_fixture_audit(fixture_client)
    second_events = _backend_audit_event_types(backend_app, stale_run_id)
    _assert(
        second_events.count("quote_version_mismatch") == 1,
        "second run quote_version_mismatch count mismatch",
    )
    _assert(
        second_events.count("draft_reconfirmed") == 1,
        "second run draft_reconfirmed count mismatch",
    )
    _assert(
        second_events.count("approval_approved") == 2,
        "second run approval_approved count should be 2 (stale + reconfirmed)",
    )
    _assert(
        second_events.count("order_submitted") == 1,
        "second run order_submitted count mismatch",
    )
    _assert(
        second_events.count("order_verified") == 1,
        "second run order_verified count mismatch",
    )
    _assert(
        _run_id_from_url(page) == stale_run_id,
        "reconfirm/approve flow must keep the same run id in URL",
    )
    _screenshot(page, "e2e-reconfirmed-approved.png")

    # 6. Refresh with ?run= restores the result card (SSE replay + snapshot).
    page.reload(wait_until="load")
    expect(page.get_by_test_id("topbar")).to_be_visible(timeout=15_000)
    restored = page.get_by_test_id("result-card")
    expect(restored).to_be_visible(timeout=20_000)
    expect(restored).to_contain_text(second_order_id)
    expect(restored).to_contain_text("3299.00")
    expect(restored).to_contain_text("审计校验通过")
    _assert_result_audit_valid(page)
    _assert(
        _run_id_from_url(page) == stale_run_id,
        "refresh must preserve the run id query parameter",
    )
    _assert_no_overflow(page, "1440 refreshed result")
    _screenshot(page, "e2e-refreshed.png")

    # 7. Policy QA via real POST /api/rag/policy/query: grounded + abstained.
    page.get_by_test_id("right-tab-policy").click()
    expect(page.get_by_test_id("policy-panel")).to_be_visible(timeout=10_000)
    page.get_by_test_id("ask-question-budget").click()
    grounded = page.get_by_test_id("policy-ask-grounded")
    expect(grounded).to_be_visible(timeout=25_000)
    expect(grounded).to_contain_text("4000.00")
    grounded_citation = page.get_by_test_id(
        "ask-citation-policy-v1-budget-cap#chunk-0"
    )
    expect(grounded_citation).to_be_visible(timeout=10_000)
    expect(grounded_citation).to_contain_text("policy-v1-budget-cap#chunk-0")
    _screenshot(page, "e2e-policy-grounded.png")

    page.get_by_test_id("ask-question-travel").click()
    abstained = page.get_by_test_id("policy-ask-abstained")
    expect(abstained).to_be_visible(timeout=25_000)
    expect(abstained).to_contain_text("未在现行政策中找到依据，已拒答")
    _screenshot(page, "e2e-policy-abstain.png")

    budget_api = backend_client.post(
        "/api/rag/policy/query",
        json={"question": "单笔预算上限是多少？", "top_k": 5},
        headers={"X-Demo-User": "employee"},
    )
    _assert(budget_api.status_code == 200, "backend policy budget query failed")
    budget_body = budget_api.json()
    _assert(
        budget_body.get("answerable") is True
        and budget_body.get("abstained") is False,
        "budget policy query should be grounded",
    )
    _assert(
        any(
            isinstance(item, dict)
            and item.get("source_id") == "policy-v1-budget-cap"
            and item.get("chunk_id") == "policy-v1-budget-cap#chunk-0"
            for item in budget_body.get("citations", [])
        ),
        "budget policy query should cite policy-v1-budget-cap#chunk-0",
    )
    travel_api = backend_client.post(
        "/api/rag/policy/query",
        json={"question": "员工出差住宿报销标准是多少？", "top_k": 5},
        headers={"X-Demo-User": "employee"},
    )
    _assert(travel_api.status_code == 200, "backend policy travel query failed")
    travel_body = travel_api.json()
    _assert(
        travel_body.get("abstained") is True
        and travel_body.get("answerable") is False
        and travel_body.get("citations") == [],
        "travel policy query should abstain with no citations",
    )

    # 8. Eval view via real GET /api/eval/summary (empty report dir -> snapshot).
    _switch_view(page, "评测")
    eval_view = page.get_by_test_id("eval-view")
    expect(eval_view).to_be_visible(timeout=15_000)
    expect(page.get_by_test_id("eval-summary")).to_be_visible(timeout=15_000)
    expect(page.get_by_test_id("eval-source")).to_contain_text(SNAPSHOT_LABEL)
    expect(page.get_by_test_id("eval-summary")).to_contain_text("30/30")
    _assert(
        page.get_by_test_id("scenario-row").count() == 30,
        f"expected 30 scenario rows, got {page.get_by_test_id('scenario-row').count()}",
    )
    _assert(
        page.get_by_test_id("rag-row").count() == 13,
        f"expected 13 RAG rows, got {page.get_by_test_id('rag-row').count()}",
    )
    eval_text = eval_view.inner_text()
    for scenario_name in (
        "happy_runtime_starmall_lumen_approve",
        "happy_runtime_budget_override_approved",
        "transient_model_parse_error_recover",
        "transient_model_server_error_recover_approved",
        "recovery_budget_resume_role_guard_approved",
        "happy_runtime_shipping_invoice_approved",
        "transient_model_rate_limit_recover_approved",
        "transient_model_invalid_schema_recover_approved",
        "recovery_duplicate_submit_idempotent",
    ):
        _assert(
            scenario_name in eval_text,
            f"eval view missing new scenario {scenario_name}",
        )
    _assert(eval_view.locator("canvas").count() == 0, "eval view has canvas")
    _assert(eval_view.locator("svg").count() == 0, "eval view has svg")
    _assert_no_overflow(page, "1440 eval")
    _screenshot(page, "e2e-eval.png")

    eval_api = backend_client.get(
        "/api/eval/summary", headers={"X-Demo-User": "employee"}
    )
    _assert(eval_api.status_code == 200, "backend /api/eval/summary failed")
    eval_body = eval_api.json()
    _assert(eval_body.get("source") == "snapshot", "eval source should be snapshot")
    _assert(
        eval_body.get("source_label") == SNAPSHOT_LABEL,
        "eval source_label mismatch",
    )
    _assert(
        eval_body.get("ci", {}).get("passed") == 30
        and eval_body.get("ci", {}).get("total") == 30,
        "eval CI summary should be 30/30",
    )
    _assert(len(eval_body.get("scenarios", [])) == 30, "eval scenarios count")
    _assert(len(eval_body.get("rag_cases", [])) == 13, "eval rag_cases count")

    # Prepare one pending run for viewport checks (draft only, no order).
    _switch_view(page, "工作台")
    expect(page.get_by_test_id("workbench-main")).to_be_visible(timeout=10_000)
    _switch_role(page, "员工")
    page.get_by_test_id("new-purchase").click()
    expect(page.get_by_test_id("empty-state")).to_be_visible(timeout=10_000)
    page.get_by_test_id("use-example-task").click()
    pending_run_id = _wait_new_run_url(page, stale_run_id)
    expect(page.get_by_test_id("approval-card")).to_have_attribute(
        "data-status", "pending", timeout=30_000
    )

    # 9. Viewport overflow checks across empty/result/rejected/pending/eval.
    for name, width, height in (
        ("1440x900", 1440, 900),
        ("1024x768", 1024, 768),
        ("768x1024", 768, 1024),
    ):
        page.set_viewport_size({"width": width, "height": height})
        page.goto(FRONTEND_URL + "/", wait_until="load")
        expect(page.get_by_test_id("topbar")).to_be_visible(timeout=15_000)
        expect(page.get_by_test_id("empty-state")).to_be_visible(timeout=15_000)
        _assert_no_overflow(page, f"{name} empty")

        page.goto(f"{FRONTEND_URL}/?run={stale_run_id}", wait_until="load")
        expect(page.get_by_test_id("result-card")).to_be_visible(timeout=20_000)
        _assert_no_overflow(page, f"{name} result")

        page.goto(f"{FRONTEND_URL}/?run={rejected_run_id}", wait_until="load")
        expect(page.get_by_test_id("approval-card")).to_have_attribute(
            "data-status", "rejected", timeout=20_000
        )
        _assert_no_overflow(page, f"{name} rejected")

        page.goto(f"{FRONTEND_URL}/?run={pending_run_id}", wait_until="load")
        expect(page.get_by_test_id("approval-card")).to_have_attribute(
            "data-status", "pending", timeout=20_000
        )
        _assert_no_overflow(page, f"{name} pending")

        _switch_view(page, "评测")
        expect(page.get_by_test_id("eval-summary")).to_be_visible(timeout=15_000)
        _assert_no_overflow(page, f"{name} eval")
        if width == 768:
            _screenshot(page, "e2e-eval-768.png")

    return {
        "first_run_id": first_run_id,
        "rejected_run_id": rejected_run_id,
        "stale_run_id": stale_run_id,
        "pending_run_id": pending_run_id,
        "first_order_id": first_order_id,
        "second_order_id": second_order_id,
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    temp_dir = Path(tempfile.mkdtemp(prefix="m6a-e2e-"))
    vite_process: subprocess.Popen[bytes] | None = None
    browser: Any = None
    servers: list[tuple[uvicorn.Server, threading.Thread]] = []
    apps: list[Any] = []
    fixture_app: Any = None
    backend_app: Any = None
    secret = secrets.token_hex(16)
    admin_token = secrets.token_hex(16)
    error: Exception | None = None
    pass_summary: list[str] = []
    try:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        fixture_db = temp_dir / "fixture.db"
        backend_db = temp_dir / "backend.db"
        chroma_dir = temp_dir / "chroma"
        eval_reports_dir = temp_dir / "eval-reports"
        eval_reports_dir.mkdir(parents=True)
        events_log = temp_dir / "events.jsonl"

        fixture_settings = FixtureSettings(
            _env_file=None,  # type: ignore[call-arg]
            fixture_database_url=f"sqlite:///{fixture_db.as_posix()}",
            fixture_approval_secret=secret,
            fixture_dev_mode=False,
            fixture_admin_token=admin_token,
        )
        fixture_app = create_fixture_app(fixture_settings)
        apps.append(fixture_app)
        fixture_port = _free_port()
        fixture_server, fixture_thread = _start_server(
            fixture_app, host="127.0.0.1", port=fixture_port, label="fixture"
        )
        servers.append((fixture_server, fixture_thread))
        fixture_url = f"http://127.0.0.1:{fixture_port}"
        _wait_healthz(
            fixture_url + "/healthz",
            label="fixture",
            thread=fixture_thread,
            timeout=30,
        )

        backend_settings = BackendSettings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="test",
            database_url=f"sqlite:///{backend_db.as_posix()}",
            redis_url="redis://127.0.0.1:6379/15",
            fixture_base_url=fixture_url,
            fixture_admin_token=admin_token,
            fixture_timeout_seconds=5.0,
            approval_signing_secret=secret,
            approval_timeout_seconds=600,
            deepseek_api_key="",
            deepseek_model="deepseek-flash",
            deepseek_thinking="disabled",
            embedding_provider="fake",
            siliconflow_api_key="",
            dashscope_api_key="",
            chroma_mode="persistent",
            chroma_persist_dir=str(chroma_dir),
            automation_event_sink="null",
            automation_event_log=str(events_log),
            eval_reports_dir=str(eval_reports_dir),
            rate_limit_window_seconds=60,
            rate_limit_create_run_max=1000,
            rate_limit_approval_max=1000,
            async_run_max_workers=2,
            sse_poll_interval_seconds=0.1,
            sse_heartbeat_interval_seconds=5.0,
            sse_max_stream_seconds=120.0,
            rag_min_score=0.25,
        )
        rate_limiter = InMemoryRateLimiter(
            window_seconds=backend_settings.rate_limit_window_seconds
        )
        backend_app = create_backend_app(
            backend_settings,
            rate_limiter=rate_limiter,
            model_provider=DeterministicScriptedProvider(),
            embedding_provider=HashingEmbeddingProvider(dimension=384),
            event_sink=NullEventSink(),
        )
        apps.append(backend_app)
        Base.metadata.create_all(backend_app.state.engine)
        _require_port_free(8000, "backend")
        backend_server, backend_thread = _start_server(
            backend_app, host="127.0.0.1", port=8000, label="backend"
        )
        servers.append((backend_server, backend_thread))
        _wait_healthz(
            BACKEND_URL + "/healthz",
            label="backend",
            thread=backend_thread,
            timeout=30,
        )

        vite_process = _start_vite()

        page_errors: list[str] = []
        forbidden_requests: list[str] = []
        allowed_prefixes = (
            FRONTEND_URL + "/",
            "ws://127.0.0.1:5173/",
            "data:",
            "blob:",
            "about:",
        )
        with sync_playwright() as playwright:
            try:
                expect.set_options(timeout=15_000)
            except AttributeError:
                pass
            browser = playwright.chromium.launch(headless=True)
            try:
                context = browser.new_context(
                    viewport={"width": 1440, "height": 900}
                )
                page = context.new_page()
                page.emulate_media(reduced_motion="reduce")
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))

                def on_request(request: Any) -> None:
                    url = getattr(request, "url", "")
                    if not isinstance(url, str):
                        return
                    if not url.startswith(allowed_prefixes):
                        forbidden_requests.append(url)

                page.on("request", on_request)

                with httpx.Client(base_url=BACKEND_URL, timeout=20.0) as backend_client:
                    with httpx.Client(
                        base_url=fixture_url,
                        headers={"X-Admin-Token": admin_token},
                        timeout=20.0,
                    ) as fixture_client:
                        outcomes = _run_browser_flow(
                            page,
                            backend_client=backend_client,
                            fixture_client=fixture_client,
                            backend_app=backend_app,
                        )
                if page_errors:
                    raise E2EError(
                        f"browser page errors detected: {page_errors[0][:200]}"
                    )
                if forbidden_requests:
                    safe = sorted(
                        {
                            re.sub(r"^(https?|wss?)://([^/]+).*$", r"\1://\2", url)
                            for url in forbidden_requests
                        }
                    )
                    raise E2EError(
                        f"unexpected non-local requests detected: {safe}"
                    )
                context.close()
            finally:
                if browser is not None:
                    browser.close()
                    browser = None

        screenshots = sorted(
            path.name for path in SCREENSHOT_DIR.glob("e2e-*.png")
        )
        pass_summary = [
            "[e2e] PASS — real Chromium + real backend (SQLite) + real fixture (SQLite) + Vite dev",
            (
                "[e2e] first order "
                f"{outcomes['first_order_id']}; stale->reconfirm order "
                f"{outcomes['second_order_id']}; fixture orders=2"
            ),
            "[e2e] rejected XSS reason rendered literally; no auto re-run; no new order",
            (
                "[e2e] policy: budget grounded (policy-v1-budget-cap#chunk-0), "
                "travel abstained"
            ),
            (
                "[e2e] eval snapshot: 30/30, scenario rows=30, RAG rows=13, "
                "no charts"
            ),
            (
                "[e2e] overflow checks passed at 1440x900, 1024x768, 768x1024; "
                f"{len(screenshots)} e2e-*.png in data/frontend-review/m6a/"
            ),
        ]
    except Exception as exc:  # noqa: BLE001 - CLI reports safe failure and exits non-zero
        error = exc
    finally:
        try:
            if vite_process is not None:
                _stop_process_tree(vite_process)
            for server, thread in reversed(servers):
                try:
                    _stop_server(server, thread)
                except Exception:
                    pass
            for app in apps:
                try:
                    app.state.engine.dispose()
                except Exception:
                    pass
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    pass
        finally:
            cleanup_error: Exception | None = None
            try:
                _release_chroma_clients(apps)
                fixture_app = None
                backend_app = None
                apps.clear()
                servers.clear()
                _cleanup_temp_dir(temp_dir)
                if temp_dir.exists():
                    cleanup_error = E2EError("temporary directory cleanup incomplete")
            except Exception as exc:  # pragma: no cover - cleanup guard
                cleanup_error = exc
            if error is None and cleanup_error is not None:
                error = cleanup_error

    if error is not None:
        message = f"{type(error).__name__}: {error}"
        for sensitive in (secret, admin_token):
            message = message.replace(sensitive, "***")
        print(f"[e2e] FAIL: {message}", file=sys.stderr)
        return 1
    for line in pass_summary:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
