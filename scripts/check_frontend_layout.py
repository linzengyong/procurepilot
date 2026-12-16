"""M5b frontend layout smoke check with Playwright + Chromium.

Builds the frontend, serves it via ``npm run preview``, mocks every ``/api/**``
and ``/healthz`` request with Playwright ``page.route`` (JSON + SSE), checks
page-level overflow and key UI states across desktop/tablet viewports, and
saves screenshots under ``data/frontend-review/m5b/`` (gitignored).

No real backend / database / network dependency is used; only local static
resources from the preview server are allowed.

Usage: uv run python scripts/check_frontend_layout.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, Route, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = REPO_ROOT / "frontend"
SCREENSHOT_DIR = REPO_ROOT / "data" / "frontend-review" / "m5b"
SNAPSHOT_FILE = REPO_ROOT / "backend" / "app" / "eval_summary_snapshot.json"
BASE_URL = "http://127.0.0.1:4173"
VIEWPORTS: list[tuple[str, int, int]] = [
    ("1440x900", 1440, 900),
    ("1280x800", 1280, 800),
    ("1024x768", 1024, 768),
    ("768x1024", 768, 1024),
]
REQUIRED_SCREENSHOTS = [
    "workbench-empty-1440.png",
    "workbench-running-1440.png",
    "workbench-pending-1440.png",
    "workbench-stale-1440.png",
    "workbench-rejected-1440.png",
    "workbench-expired-1440.png",
    "workbench-paused-budget-1440.png",
    "workbench-approved-1440.png",
    "workbench-error-1440.png",
    "policy-grounded-1440.png",
    "policy-abstain-1440.png",
    "eval-local-1440.png",
    "eval-fallback-1440.png",
    "narrow-1024.png",
    "narrow-768.png",
]
ALLOWED_REQUEST_PREFIXES = (
    "http://127.0.0.1:4173/",
    "data:",
    "blob:",
    "about:",
)
FORBIDDEN_TEXTS = (
    "界面预览",
    "未连接后端",
    "预览响应",
    "M5b 接入",
    "本地预览状态",
    "仅本地状态",
    "静态预览",
    "PREVIEW_",
)


class LayoutCheckError(RuntimeError):
    """Raised when an assertion about layout or real UI behavior fails."""


# --------------------------------------------------------------------- preview server
def _npm_executable() -> str:
    candidate = shutil.which("npm.cmd") if os.name == "nt" else shutil.which("npm")
    if not candidate:
        raise LayoutCheckError("npm executable was not found on PATH")
    return candidate


def _run_build(npm: str) -> None:
    if not (FRONTEND_DIR / "node_modules").exists():
        raise LayoutCheckError(
            "frontend/node_modules is missing; run `npm install` in frontend/ first"
        )
    print("[layout] building frontend (npm run build)...")
    completed = subprocess.run(
        [npm, "run", "build"],
        cwd=FRONTEND_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != 0:
        sys.stderr.write(completed.stdout)
        sys.stderr.write(completed.stderr)
        raise LayoutCheckError(f"npm run build failed with exit code {completed.returncode}")


def _start_preview(npm: str) -> subprocess.Popen[bytes]:
    command = [
        npm,
        "run",
        "preview",
        "--",
        "--host",
        "127.0.0.1",
        "--port",
        "4173",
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
    deadline = time.monotonic() + 30.0
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise LayoutCheckError(
                f"npm run preview exited early with exit code {process.returncode}"
            )
        try:
            with urllib.request.urlopen(BASE_URL + "/", timeout=1.0) as response:
                if response.status == 200:
                    return process
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last_error = exc
        time.sleep(0.25)
    _stop_preview(process)
    raise LayoutCheckError(f"preview server did not become ready: {last_error}")


def _stop_preview(process: subprocess.Popen[bytes]) -> None:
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


# ----------------------------------------------------------------------- mock data
def _citation_budget() -> dict[str, Any]:
    return {
        "source_id": "policy-v1-budget-cap",
        "title": "采购预算上限（v1）",
        "version": "v1",
        "chunk_id": "policy-v1-budget-cap#chunk-0",
        "chunk_index": 0,
        "score": 0.942,
        "effective_date": "2026-01-01",
        "status": "active",
        "effective_to": None,
        "excerpt": (
            "采购预算上限（v1）：单笔订单的商品价格上限为 4000.00 CNY，含商品单价与数量相乘后的"
            "订单商品总额；超过 4000.00 CNY 的采购必须拒绝。预算硬约束由确定性 PolicyEngine 执行。"
        ),
    }


def _citation_approval() -> dict[str, Any]:
    return {
        "source_id": "policy-v1-approval",
        "title": "审批规则（v1）",
        "version": "v1",
        "chunk_id": "policy-v1-approval#chunk-0",
        "chunk_index": 0,
        "score": 0.918,
        "effective_date": "2026-01-01",
        "status": "active",
        "effective_to": None,
        "excerpt": (
            "审批规则（v1）：所有不可逆采购（包括提交订单）均必须获得主管（manager）审批；"
            "审批阈值金额为 0.00 CNY；审批超时默认拒绝（approval_expired）。"
        ),
    }


def _steps(run_kind: str) -> list[dict[str, Any]]:
    base = [
        {
            "step_id": "step_1",
            "step_no": 1,
            "node": "observe",
            "action": "observe_fixture",
            "status": "ok",
            "duration_ms": 420,
            "created_at": "2026-12-16T05:00:00+00:00",
            "payload": {"offer_count": 16, "untrusted": True, "injection_detected": False},
        },
        {
            "step_id": "step_2",
            "step_no": 2,
            "node": "plan",
            "action": "model_plan",
            "status": "ok",
            "duration_ms": 680,
            "created_at": "2026-12-16T05:00:00+00:00",
            "payload": {
                "proposal": {
                    "merchant_id": "northshop",
                    "sku": "NS-A1",
                    "qty": 1,
                    "rationale": "Aurora A1 合规且在预算内",
                },
                "policy_retrieval": {"status": "ok", "hit_count": 2},
            },
        },
        {
            "step_id": "step_3",
            "step_no": 3,
            "node": "validate",
            "action": "validate_policy",
            "status": "ok",
            "duration_ms": 35,
            "created_at": "2026-12-16T05:00:00+00:00",
            "payload": {"allowed": True, "policy_version": "v1"},
        },
        {
            "step_id": "step_4",
            "step_no": 4,
            "node": "act",
            "action": "create_draft",
            "status": "ok",
            "duration_ms": 510,
            "created_at": "2026-12-16T05:00:00+00:00",
            "payload": {"draft_id": "draft_layout_1", "quote_version": 1},
        },
        {
            "step_id": "step_5",
            "step_no": 5,
            "node": "verify",
            "action": "verify_draft",
            "status": "ok",
            "duration_ms": 90,
            "created_at": "2026-12-16T05:00:00+00:00",
            "payload": {"matched": True, "read_only": True},
        },
        {
            "step_id": "step_6",
            "step_no": 6,
            "node": "approval_gate",
            "action": "request_approval",
            "status": "pending",
            "duration_ms": 40,
            "created_at": "2026-12-16T05:00:00+00:00",
            "payload": {"approval_id": "apr_layout_1", "quote_version": 1},
        },
        {
            "step_id": "step_7",
            "step_no": 7,
            "node": "finish",
            "action": "finish_run",
            "status": "ok",
            "duration_ms": 20,
            "created_at": "2026-12-16T05:00:00+00:00",
            "payload": {"stop_reason": "awaiting_approval"},
        },
    ]
    if run_kind == "running":
        return [base[0]]
    if run_kind == "paused":
        return [
            base[0],
            {
                "step_id": "step_2",
                "step_no": 2,
                "node": "observe",
                "action": "budget_pause",
                "status": "paused_budget",
                "duration_ms": 10,
                "created_at": "2026-12-16T05:00:00+00:00",
                "payload": {"reason": "max_steps"},
            },
        ]
    if run_kind == "stale":
        return [
            *base,
            {
                "step_id": "step_8",
                "step_no": 8,
                "node": "tool_gateway",
                "action": "submit_order",
                "status": "error",
                "duration_ms": 60,
                "created_at": "2026-12-16T05:00:00+00:00",
                "payload": {"error_type": "price_changed", "approval_decision": "stale"},
            },
            {
                "step_id": "step_9",
                "step_no": 9,
                "node": "scripted_agent",
                "action": "await_user_reconfirmation",
                "status": "ok",
                "duration_ms": 5,
                "created_at": "2026-12-16T05:00:00+00:00",
                "payload": {"reason": "price_changed"},
            },
        ]
    if run_kind == "rejected":
        return [
            *base,
            {
                "step_id": "step_8",
                "step_no": 8,
                "node": "approval_gate",
                "action": "reject",
                "status": "ok",
                "duration_ms": 20,
                "created_at": "2026-12-16T05:00:00+00:00",
                "payload": {"reason": "当前批次需求暂缓，暂不采购。"},
            },
        ]
    if run_kind == "expired":
        return [
            *base,
            {
                "step_id": "step_8",
                "step_no": 8,
                "node": "approval_gate",
                "action": "approval_timeout",
                "status": "expired",
                "duration_ms": 5,
                "created_at": "2026-12-16T05:00:00+00:00",
                "payload": {"reason": "approval_expired"},
            },
        ]
    if run_kind == "approved":
        return [
            *base,
            {
                "step_id": "step_8",
                "step_no": 8,
                "node": "approval_gate",
                "action": "approve",
                "status": "ok",
                "duration_ms": 80,
                "created_at": "2026-12-16T05:00:00+00:00",
                "payload": {"approval_id": "apr_layout_1", "approver_id": "manager"},
            },
            {
                "step_id": "step_9",
                "step_no": 9,
                "node": "tool_gateway",
                "action": "submit_order",
                "status": "ok",
                "duration_ms": 300,
                "created_at": "2026-12-16T05:00:00+00:00",
                "payload": {"order_id": "ORD-20261216-0001", "status": "awaiting_payment"},
            },
            {
                "step_id": "step_10",
                "step_no": 10,
                "node": "tool_gateway",
                "action": "verify_order",
                "status": "ok",
                "duration_ms": 120,
                "created_at": "2026-12-16T05:00:00+00:00",
                "payload": {"order_id": "ORD-20261216-0001", "status": "awaiting_payment"},
            },
        ]
    return base


def _approval_card(
    run_id: str,
    *,
    decision: str = "pending",
    reason: str | None = None,
    approver_id: str | None = None,
    decided_at: str | None = None,
    expires_at: int,
    expected_total: str = "3299.00",
    quote_version: int = 1,
) -> dict[str, Any]:
    return {
        "approval_id": "apr_layout_1",
        "run_id": run_id,
        "action": "submit_order",
        "merchant_id": "northshop",
        "merchant_name": "NorthShop",
        "sku": "NS-A1",
        "product_name": "Aurora A1 5G 智能手机",
        "draft_id": "draft_layout_1",
        "qty": 1,
        "unit_price": expected_total,
        "shipping_fee": "0.00",
        "expected_total": expected_total,
        "amount": expected_total,
        "currency": "CNY",
        "quote_version": quote_version,
        "shipping": {
            "recipient": "张*",
            "phone": "138****1234",
            "address_hash": "sha256:4f2a9c1b7e8d3a06",
            "method": "standard",
        },
        "invoice": {"type": "personal", "title": "张*", "tax_id": ""},
        "reversibility": "irreversible_write",
        "idempotent": True,
        "requires_approval": True,
        "side_effect": {
            "reversibility": "irreversible_write",
            "idempotent": True,
            "requires_approval": True,
            "description": (
                "创建一笔不可逆商城订单；一次性审批凭证绑定当前报价，不自动重试提交。"
            ),
            "retry_policy": "Use same idempotency key for read-only reconciliation.",
        },
        "expected_result": {
            "description": (
                "创建订单并只读校验，状态交接为待付款（awaiting_payment）；"
                "ProcurePilot 不执行支付。"
            ),
            "task_state": "awaiting_payment",
            "auto_payment": False,
        },
        "expires_at": expires_at,
        "created_at": "2026-12-16T05:00:00+00:00",
        "requested_by": "employee",
        "status": decision,
        "decision": decision,
        "approver_id": approver_id,
        "decided_at": decided_at,
        "reason": reason,
    }


def _approval_meta(
    *,
    decision: str = "pending",
    reason: str | None = None,
    approver_id: str | None = None,
    decided_at: str | None = None,
    expires_at: int,
    expected_total: str = "3299.00",
) -> dict[str, Any]:
    return {
        "approval_id": "apr_layout_1",
        "decision": decision,
        "approver_id": approver_id,
        "reason": reason,
        "decided_at": decided_at,
        "expires_at": expires_at,
        "quote_version": 1,
        "amount": expected_total,
    }


def _recommendation() -> dict[str, Any]:
    return {
        "merchant_id": "northshop",
        "sku": "NS-A1",
        "qty": 1,
        "rationale": "Aurora A1 5G 在预算内，保修 24 个月，满足政策白名单要求。",
        "name": "Aurora A1 5G 智能手机",
        "brand": "Aurora",
        "price": "3299.00",
        "stock": 30,
        "warranty_months": 24,
        "lead_time_days": 2,
        "rating": 4.7,
        "source_url": "http://fixture.test/northshop/product/NS-A1",
        "observed_at": "2026-12-16T05:00:00+00:00",
        "policy_version": "v1",
    }


def _draft() -> dict[str, Any]:
    return {
        "draft_id": "draft_layout_1",
        "merchant_id": "northshop",
        "sku": "NS-A1",
        "qty": 1,
        "unit_price": "3299.00",
        "shipping_fee": "0.00",
        "expected_total": "3299.00",
        "currency": "CNY",
        "quote_version": 1,
        "status": "open",
        "created_at": "2026-12-16T05:00:00+00:00",
    }


def _order() -> dict[str, Any]:
    return {
        "order_id": "ORD-20261216-0001",
        "status": "awaiting_payment",
        "merchant_id": "northshop",
        "sku": "NS-A1",
        "qty": 1,
        "unit_price": "3299.00",
        "expected_total": "3299.00",
        "currency": "CNY",
        "quote_version": 1,
        "created_at": "2026-12-16T05:01:00+00:00",
    }


def _snapshot(
    run_id: str,
    kind: str,
    expires_at: int,
) -> dict[str, Any]:
    task = "为新同事采购一台 4000 元以内的手机，优先考虑续航与保修。"
    event_id = len(_steps(kind)) and _steps(kind)[-1]["step_no"] or 0
    run: dict[str, Any] = {
        "run_id": run_id,
        "task": task,
        "task_state": "awaiting_approval",
        "run_status": "paused",
        "stop_reason": "awaiting_approval",
        "policy_version": "v1",
        "created_at": "2026-12-16T05:00:00+00:00",
        "updated_at": "2026-12-16T05:00:01+00:00",
    }
    card: dict[str, Any] | None = _approval_card(run_id, expires_at=expires_at)
    approval: dict[str, Any] | None = _approval_meta(expires_at=expires_at)
    recommendation: dict[str, Any] | None = _recommendation()
    draft: dict[str, Any] | None = _draft()
    order: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    citations = [_citation_budget(), _citation_approval()]
    if kind == "pending":
        pass
    elif kind == "running":
        run.update(
            {
                "task_state": "planning",
                "run_status": "running",
                "stop_reason": None,
            }
        )
        card = None
        approval = None
        recommendation = None
        draft = None
        citations = []
        event_id = 1
    elif kind == "approved":
        run.update(
            {
                "task_state": "awaiting_payment",
                "run_status": "paused",
                "stop_reason": "awaiting_payment",
            }
        )
        card = _approval_card(
            run_id,
            decision="approved",
            approver_id="manager",
            decided_at="2026-12-16T05:01:00+00:00",
            expires_at=expires_at,
        )
        approval = _approval_meta(
            decision="approved",
            approver_id="manager",
            decided_at="2026-12-16T05:01:00+00:00",
            expires_at=expires_at,
        )
        order = _order()
    elif kind == "stale":
        run.update(
            {
                "task_state": "awaiting_user_confirmation",
                "run_status": "paused",
                "stop_reason": "price_changed",
            }
        )
        card = _approval_card(
            run_id,
            decision="stale",
            reason="price_changed",
            approver_id="manager",
            decided_at="2026-12-16T05:01:00+00:00",
            expires_at=expires_at,
        )
        approval = _approval_meta(
            decision="stale",
            reason="price_changed",
            approver_id="manager",
            decided_at="2026-12-16T05:01:00+00:00",
            expires_at=expires_at,
        )
    elif kind == "rejected":
        run.update(
            {
                "task_state": "rejected",
                "run_status": "failed",
                "stop_reason": "approval_rejected",
            }
        )
        card = _approval_card(
            run_id,
            decision="rejected",
            reason="当前批次需求暂缓，暂不采购。",
            approver_id="manager",
            decided_at="2026-12-16T05:02:00+00:00",
            expires_at=expires_at,
        )
        approval = _approval_meta(
            decision="rejected",
            reason="当前批次需求暂缓，暂不采购。",
            approver_id="manager",
            decided_at="2026-12-16T05:02:00+00:00",
            expires_at=expires_at,
        )
    elif kind == "expired":
        run.update(
            {
                "task_state": "rejected",
                "run_status": "failed",
                "stop_reason": "approval_expired",
            }
        )
        expired_at = int(time.time()) - 60
        card = _approval_card(
            run_id,
            decision="rejected",
            reason="approval_expired",
            expires_at=expired_at,
        )
        approval = _approval_meta(
            decision="rejected",
            reason="approval_expired",
            decided_at="2026-12-16T05:06:00+00:00",
            expires_at=expired_at,
        )
    elif kind == "paused":
        run.update(
            {
                "task_state": "paused_budget",
                "run_status": "paused",
                "stop_reason": "budget_exhausted",
            }
        )
        card = None
        approval = None
        recommendation = None
        draft = None
        citations = []
        event_id = 2
    return {
        "event_id": event_id,
        "type": "snapshot",
        "run_id": run_id,
        "run": run,
        "approval_card": card,
        "approval": approval,
        "recommendation": recommendation,
        "policy_citations": citations,
        "draft": draft,
        "order": order,
        "error": error,
    }


def _sse_body(events: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for index, event in enumerate(events):
        if index == 3:
            blocks.append(": keep-alive\n\n")
        blocks.append(
            f"id: {int(event.get('event_id', 0))}\n"
            f"event: {event['type']}\n"
            f"data: {json.dumps(event, ensure_ascii=False, separators=(',', ':'))}\n\n"
        )
    return "".join(blocks)


def _stream_for(kind: str, expires_at: int) -> str:
    run_id = f"run_{kind}"
    steps = _steps(kind)
    snapshot = _snapshot(run_id, kind, expires_at)
    events: list[dict[str, Any]] = [
        {
            "event_id": step["step_no"],
            "type": "step",
            "run_id": run_id,
            "step": step,
        }
        for step in steps
    ]
    events.append(snapshot)
    if kind != "running":
        events.append(
            {
                "event_id": snapshot["event_id"],
                "type": "done",
                "run_id": run_id,
                "task_state": snapshot["run"]["task_state"],
                "run_status": snapshot["run"]["run_status"],
                "stop_reason": snapshot["run"]["stop_reason"],
            }
        )
    return _sse_body(events)


def _eval_payload(mode: str, snapshot_file: dict[str, Any]) -> dict[str, Any]:
    if mode == "local":
        generated = "2026-12-16T06:00:00+00:00"
        base_meta = {"source": "local_report", "generated_at": generated}
        ci_meta = {**base_meta, "report": "m4b2-main-ci"}
        real_meta = {**base_meta, "report": "m4b2-main-real"}
        rag_meta = {**base_meta, "report": "m4-rag-main-real"}
        top_source = "local_reports"
        label = "本地最新评测报告"
    else:
        meta = {
            "source": "snapshot",
            "report": "eval_summary_snapshot.json",
            "generated_at": str(snapshot_file.get("generated_at", "")),
        }
        ci_meta = real_meta = rag_meta = meta
        top_source = "snapshot"
        label = "内置示例快照（M4 已验证结果摘要，本地暂无评测报告）"
    ci = {**ci_meta, "mode": "ci", **snapshot_file["ci"]}
    real = {**real_meta, "mode": "real", **snapshot_file["real"]}
    rag = {**rag_meta, **snapshot_file["rag"]}
    return {
        "schema_version": "eval-summary-1.0",
        "source": top_source,
        "source_label": label,
        "ci": ci,
        "real": real,
        "rag": rag,
        "scenarios": snapshot_file["scenarios"],
        "rag_cases": snapshot_file["rag_cases"],
    }


def _recent_items() -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    specs = [
        ("run_pending", "为新同事采购一台 4000 元以内的手机", "awaiting_approval", 0),
        ("run_stale", "报价变更后的采购处理", "awaiting_user_confirmation", 7),
        ("run_rejected", "市场部备用机采购", "rejected", 25),
        ("run_approved", "财务部备用机采购", "awaiting_payment", 60),
        ("run_paused", "预算暂停的采购任务", "paused_budget", 120),
    ]
    items = []
    for run_id, task, state, minutes in specs:
        created = (now - timedelta(minutes=minutes)).isoformat()
        run_status = {
            "awaiting_approval": "paused",
            "awaiting_user_confirmation": "paused",
            "rejected": "failed",
            "awaiting_payment": "paused",
            "paused_budget": "paused",
        }[state]
        items.append(
            {
                "run_id": run_id,
                "task": task,
                "task_state": state,
                "run_status": run_status,
                "stop_reason": None,
                "created_at": created,
                "updated_at": created,
            }
        )
    return items


# ----------------------------------------------------------------------- mock router
class MockBackend:
    def __init__(self) -> None:
        self.snapshot_file = json.loads(SNAPSHOT_FILE.read_text(encoding="utf-8"))
        self.expires_at = int(time.time()) + 298
        self.state: dict[str, Any] = {
            "eval_mode": "local",
            "fail_create": False,
            "create_run": "run_pending",
        }
        self.streams = {
            "run_pending": _stream_for("pending", self.expires_at),
            "run_running": _stream_for("running", self.expires_at),
            "run_approved": _stream_for("approved", self.expires_at),
            "run_stale": _stream_for("stale", self.expires_at),
            "run_rejected": _stream_for("rejected", self.expires_at),
            "run_expired": _stream_for("expired", self.expires_at),
            "run_paused": _stream_for("paused", self.expires_at),
        }
        self.routed_paths: set[str] = set()

    def handle(self, route: Route) -> None:
        request = route.request
        url = request.url
        path = re.sub(r"^https?://[^/]+", "", url).split("?", 1)[0]
        self.routed_paths.add(path)
        method = request.method.upper()
        if path == "/healthz":
            self._json(
                route,
                200,
                {"status": "ok", "database": "ok", "redis": "ok", "fixture": "ok"},
            )
            return
        if method == "GET" and path == "/api/audit/verify":
            self._json(route, 200, {"valid": True, "count": 42})
            return
        if method == "GET" and path == "/api/runs":
            items = _recent_items()
            self._json(route, 200, {"items": items, "count": len(items)})
            return
        if method == "POST" and path == "/api/agent/runs/async":
            if self.state["fail_create"]:
                self._json(
                    route,
                    503,
                    {
                        "error": {
                            "error_type": "fixture_unavailable",
                            "message": "fixture unavailable",
                            "retryable": True,
                            "suggested_fix": "retry later",
                        }
                    },
                )
                return
            run_id = str(self.state["create_run"])
            self._json(
                route,
                202,
                {
                    "run_id": run_id,
                    "task_state": "planning",
                    "run_status": "running",
                    "stop_reason": None,
                    "events_url": f"/api/runs/{run_id}/events",
                    "created_at": datetime.now(UTC).isoformat(),
                },
            )
            return
        match = re.match(r"^/api/runs/([^/]+)/events$", path)
        if method == "GET" and match:
            run_id = match.group(1)
            body = self.streams.get(run_id)
            if body is None:
                self._json(
                    route,
                    404,
                    {
                        "error": {
                            "error_type": "run_not_found",
                            "message": "run not found",
                            "retryable": False,
                        }
                    },
                )
                return
            route.fulfill(
                status=200,
                headers={
                    "Content-Type": "text/event-stream; charset=utf-8",
                    "Cache-Control": "no-cache, no-transform",
                    "X-Accel-Buffering": "no",
                },
                body=body,
            )
            return
        match = re.match(r"^/api/runs/([^/]+)$", path)
        if method == "GET" and match:
            run_id = match.group(1)
            self._json(
                route,
                200,
                {
                    "run": {
                        "run_id": run_id,
                        "task": "为新同事采购一台 4000 元以内的手机",
                        "task_state": "rejected",
                        "run_status": "failed",
                        "stop_reason": "approval_expired",
                        "policy_version": "v1",
                        "created_at": "2026-12-16T05:00:00+00:00",
                        "updated_at": "2026-12-16T05:06:00+00:00",
                    },
                    "steps": [],
                    "approval": None,
                    "approval_card": None,
                    "order": None,
                    "policy_citations": [],
                },
            )
            return
        match = re.match(r"^/api/approvals/([^/]+)/(approve|reject)$", path)
        if method == "POST" and match:
            self._json(route, 200, {"task_state": "awaiting_payment"})
            return
        match = re.match(r"^/api/runs/([^/]+)/reconfirm$", path)
        if method == "POST" and match:
            self._json(route, 200, {"task_state": "awaiting_approval"})
            return
        match = re.match(r"^/api/agent/runs/([^/]+)/resume$", path)
        if method == "POST" and match:
            self._json(route, 200, {"task_state": "awaiting_approval"})
            return
        if method == "POST" and path == "/api/rag/policy/query":
            post_data = request.post_data
            question = ""
            if post_data:
                try:
                    question = str(json.loads(post_data).get("question", ""))
                except (json.JSONDecodeError, AttributeError):
                    question = ""
            if "预算" in question or "上限" in question:
                self._json(
                    route,
                    200,
                    {
                        "request_id": "rag_layout_1",
                        "question": question,
                        "answerable": True,
                        "abstained": False,
                        "abstention_reason": None,
                        "answer": (
                            "单笔订单的商品价格上限为 4000.00 CNY，含商品单价与数量相乘后的"
                            "订单商品总额；超过 4000.00 CNY 的采购必须拒绝。现行有效版本为 v1。"
                        ),
                        "citations": [_citation_budget()],
                        "policy_version": "v1",
                        "corpus_version": "policy-v1",
                        "embedding": {
                            "provider": "fake",
                            "model": "deterministic-hash-v1",
                            "dimension": 384,
                        },
                        "model": None,
                        "retrieval": {"top_k": 5, "top_score": 0.942, "hit_count": 2},
                    },
                )
            else:
                self._json(
                    route,
                    200,
                    {
                        "request_id": "rag_layout_2",
                        "question": question,
                        "answerable": False,
                        "abstained": True,
                        "abstention_reason": "no_relevant_policy",
                        "answer": "",
                        "citations": [],
                        "policy_version": "v1",
                        "corpus_version": "policy-v1",
                        "embedding": {
                            "provider": "fake",
                            "model": "deterministic-hash-v1",
                            "dimension": 384,
                        },
                        "model": None,
                        "retrieval": {"top_k": 5, "top_score": 0.093081, "hit_count": 0},
                    },
                )
            return
        if method == "GET" and path == "/api/eval/summary":
            self._json(
                route,
                200,
                _eval_payload(str(self.state["eval_mode"]), self.snapshot_file),
            )
            return
        self._json(
            route,
            404,
            {
                "error": {
                    "error_type": "route_not_found",
                    "message": "mock route not found",
                    "retryable": False,
                }
            },
        )

    @staticmethod
    def _json(route: Route, status: int, body: Any) -> None:
        route.fulfill(
            status=status,
            headers={"Content-Type": "application/json; charset=utf-8"},
            body=json.dumps(body, ensure_ascii=False),
        )


# --------------------------------------------------------------------- assertions
def _screenshot(page: Page, name: str) -> None:
    page.wait_for_timeout(120)
    target = SCREENSHOT_DIR / name
    page.screenshot(path=str(target), full_page=False)
    print(f"[layout] screenshot saved: {target}")


def _assert_no_horizontal_overflow(page: Page, label: str) -> None:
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
        raise LayoutCheckError(
            f"{label}: horizontal overflow detected "
            f"(documentElement={doc_width}, body={body_width}, innerWidth={inner_width})"
        )


def _assert_visible(page: Page, test_id: str, label: str, timeout: int = 4000) -> None:
    locator = page.get_by_test_id(test_id).first
    try:
        locator.wait_for(state="visible", timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        raise LayoutCheckError(f"{label}: element [{test_id}] is not visible: {exc}") from exc


def _assert_hidden(page: Page, test_id: str, label: str) -> None:
    locator = page.get_by_test_id(test_id)
    if locator.count() > 0 and locator.first.is_visible():
        raise LayoutCheckError(f"{label}: element [{test_id}] should be hidden")


def _assert_no_forbidden_text(page: Page, label: str) -> None:
    body_text = page.locator("body").inner_text()
    for forbidden in FORBIDDEN_TEXTS:
        if forbidden in body_text:
            raise LayoutCheckError(f"{label}: forbidden preview/placeholder text '{forbidden}'")


def _switch_view(page: Page, label: str) -> None:
    page.get_by_test_id("view-switch").get_by_text(label, exact=True).click()
    page.wait_for_timeout(100)


def _open_right_panel(page: Page) -> None:
    button = page.get_by_test_id("open-right-panel")
    if button.is_visible():
        button.click()
    page.get_by_test_id("right-panel").wait_for(state="visible", timeout=3000)
    page.wait_for_timeout(100)


def _close_right_panel(page: Page) -> None:
    close_button = page.get_by_test_id("close-right-panel")
    if close_button.is_visible():
        close_button.click()
        page.wait_for_timeout(100)


def _goto_run(page: Page, run_id: str) -> None:
    page.goto(f"{BASE_URL}/?run={run_id}", wait_until="load")
    page.get_by_test_id("topbar").wait_for(state="visible", timeout=5000)


def _check_graph_panel(page: Page, width: int, label: str) -> None:
    if width >= 1200:
        _assert_visible(page, "right-panel", label)
        _assert_hidden(page, "open-right-panel", label)
        _assert_visible(page, "graph-canvas", label)
        _assert_visible(page, "graph-node-observe", label)
    else:
        _assert_hidden(page, "right-panel", label)
        _assert_visible(page, "open-right-panel", label)
        _open_right_panel(page)
        _assert_visible(page, "graph-canvas", f"{label} drawer")
        _assert_visible(page, "graph-node-observe", f"{label} drawer")
        _assert_no_horizontal_overflow(page, f"{label} drawer open")
        _close_right_panel(page)
        _assert_hidden(page, "right-panel", f"{label} drawer closed")


def _check_workbench_states(
    page: Page,
    width: int,
    name: str,
    backend: MockBackend,
) -> None:
    label = f"{name} workbench"
    backend.state["fail_create"] = False
    backend.state["create_run"] = "run_pending"
    page.goto(BASE_URL + "/", wait_until="load")
    page.get_by_test_id("topbar").wait_for(state="visible", timeout=5000)
    _assert_visible(page, "empty-state", label)
    _assert_visible(page, "use-example-task", label)
    _assert_no_forbidden_text(page, label)
    _assert_no_horizontal_overflow(page, f"{label} empty")
    _assert_visible(page, "left-sidebar", label)
    _assert_visible(page, "workbench-main", label)
    _assert_visible(page, "backend-status-badge", label)
    _assert_visible(page, "audit-status-badge", label)
    if width < 980:
        box = page.get_by_test_id("left-sidebar").bounding_box()
        if box is None or box["width"] > 60:
            raise LayoutCheckError(f"{label}: left sidebar should be a narrow rail at {name}")

    if width == 1440:
        _screenshot(page, "workbench-empty-1440.png")

    # Creation error state (no optimistic fake success, input preserved).
    if width == 1440:
        backend.state["fail_create"] = True
        page.get_by_test_id("use-example-task").click()
        _assert_visible(page, "action-error", f"{label} create error")
        error_text = page.get_by_test_id("action-error").inner_text()
        if "商城服务暂时不可用" not in error_text or "<html" in error_text.lower():
            raise LayoutCheckError(f"{label}: create error should show friendly Chinese message")
        _assert_no_horizontal_overflow(page, f"{label} create error")
        _screenshot(page, "workbench-create-error-1440.png")
        backend.state["fail_create"] = False
        page.reload(wait_until="load")
        page.get_by_test_id("topbar").wait_for(state="visible", timeout=5000)

    # Real create flow via async endpoint + SSE -> pending approval card.
    page.get_by_test_id("use-example-task").click()
    _assert_visible(page, "task-flow", f"{label} pending")
    _assert_visible(page, "recommendation-card", f"{label} pending")
    _assert_visible(page, "approval-card", f"{label} pending")
    if page.get_by_test_id("approval-card").get_attribute("data-status") != "pending":
        raise LayoutCheckError(f"{label}: pending card status mismatch")
    _assert_no_horizontal_overflow(page, f"{label} pending")
    _check_graph_panel(page, width, f"{label} pending")
    if width == 1440:
        _screenshot(page, "workbench-pending-1440.png")
        page.get_by_test_id("approval-card").evaluate("el => el.scrollIntoView({ block: 'start' })")
        _screenshot(page, "workbench-pending-approval-1440.png")
        page.get_by_test_id("workbench-scroll").evaluate("el => el.scrollTo({ top: 0 })")
    if width == 1280:
        _screenshot(page, "workbench-pending-1280.png")
    if width == 1024:
        _screenshot(page, "narrow-1024.png")
    if width == 768:
        _screenshot(page, "narrow-768.png")

    # Running state: stream closes without done; reconnect banner is visible.
    _goto_run(page, "run_running")
    _assert_visible(page, "task-flow", f"{label} running")
    if page.get_by_test_id("agent-state-tag").inner_text() != "规划中":
        raise LayoutCheckError(f"{label}: running state tag mismatch")
    _assert_visible(page, "reconnect-banner", f"{label} reconnecting")
    if "连接中断，正在从上次事件续传…" not in page.get_by_test_id("reconnect-banner").inner_text():
        raise LayoutCheckError(f"{label}: reconnect banner text mismatch")
    _assert_no_horizontal_overflow(page, f"{label} running")
    if width == 1440:
        _screenshot(page, "workbench-running-1440.png")

    # Stale state.
    _goto_run(page, "run_stale")
    card = page.get_by_test_id("approval-card")
    card.wait_for(state="visible", timeout=4000)
    if card.get_attribute("data-status") != "stale":
        raise LayoutCheckError(f"{label}: stale card status mismatch")
    if "报价已变更，需要重新确认" not in card.inner_text():
        raise LayoutCheckError(f"{label}: stale copy missing")
    _assert_no_horizontal_overflow(page, f"{label} stale")
    if width == 1440:
        _screenshot(page, "workbench-stale-1440.png")

    # Rejected state.
    _goto_run(page, "run_rejected")
    card = page.get_by_test_id("approval-card")
    card.wait_for(state="visible", timeout=4000)
    if card.get_attribute("data-status") != "rejected":
        raise LayoutCheckError(f"{label}: rejected card status mismatch")
    if "不会自动重跑" not in card.inner_text() or "新建采购" not in card.inner_text():
        raise LayoutCheckError(f"{label}: rejected copy missing")
    _assert_no_horizontal_overflow(page, f"{label} rejected")
    if width == 1440:
        _screenshot(page, "workbench-rejected-1440.png")

    # Expired state.
    _goto_run(page, "run_expired")
    card = page.get_by_test_id("approval-card")
    card.wait_for(state="visible", timeout=4000)
    if card.get_attribute("data-status") != "expired":
        raise LayoutCheckError(f"{label}: expired card status mismatch")
    if "审批已过期，默认拒绝" not in card.inner_text():
        raise LayoutCheckError(f"{label}: expired copy missing")
    _assert_no_horizontal_overflow(page, f"{label} expired")
    if width == 1440:
        _screenshot(page, "workbench-expired-1440.png")

    # Paused budget state.
    _goto_run(page, "run_paused")
    paused = page.get_by_test_id("budget-paused-card")
    paused.wait_for(state="visible", timeout=4000)
    if "预算窗口已用尽，已暂停" not in paused.inner_text():
        raise LayoutCheckError(f"{label}: budget paused copy missing")
    _assert_visible(page, "resume-button", f"{label} paused")
    _assert_no_horizontal_overflow(page, f"{label} paused_budget")
    if width == 1440:
        _screenshot(page, "workbench-paused-budget-1440.png")

    # Approved result state.
    _goto_run(page, "run_approved")
    result = page.get_by_test_id("result-card")
    result.wait_for(state="visible", timeout=4000)
    result_text = result.inner_text()
    for expected in (
        "订单已创建 · 等待人工付款",
        "ORD-20261216-0001",
        "审计校验通过",
        "ProcurePilot 不执行支付",
    ):
        if expected not in result_text:
            raise LayoutCheckError(f"{label}: approved result missing '{expected}'")
    buttons = result.locator("button")
    for index in range(buttons.count()):
        text = buttons.nth(index).inner_text()
        if re.search(r"支付|付款", text):
            raise LayoutCheckError(f"{label}: approved result must not render a payment button")
    _assert_no_horizontal_overflow(page, f"{label} approved")
    if width == 1440:
        _screenshot(page, "workbench-approved-overview-1440.png")
        result.evaluate("el => el.scrollIntoView({ block: 'start' })")
        _screenshot(page, "workbench-approved-1440.png")
        page.get_by_test_id("workbench-scroll").evaluate("el => el.scrollTo({ top: 0 })")

    # Missing run error state + explicit new purchase.
    _goto_run(page, "run_missing")
    _assert_visible(page, "run-error-state", f"{label} error state")
    if "未找到该采购运行" not in page.get_by_test_id("run-error-state").inner_text():
        raise LayoutCheckError(f"{label}: missing run error copy mismatch")
    _assert_no_horizontal_overflow(page, f"{label} error state")
    if width == 1440:
        _screenshot(page, "workbench-error-1440.png")
    page.get_by_test_id("new-purchase-from-error").click()
    _assert_visible(page, "empty-state", f"{label} new purchase from error")

    # Policy citations + grounded + abstained via real mocked policy API.
    _goto_run(page, "run_pending")
    _assert_visible(page, "approval-card", f"{label} policy pending")
    if width < 1200:
        _open_right_panel(page)
    page.get_by_test_id("right-tab-policy").click()
    _assert_visible(page, "citation-card-policy-v1-budget-cap#chunk-0", f"{label} citations")
    _assert_no_horizontal_overflow(page, f"{label} citations")
    if width == 1440:
        _screenshot(page, "policy-citations-1440.png")
    page.get_by_test_id("ask-question-budget").click()
    _assert_visible(page, "policy-ask-grounded", f"{label} policy grounded")
    page.get_by_test_id("policy-ask-grounded").scroll_into_view_if_needed()
    _assert_no_horizontal_overflow(page, f"{label} policy grounded")
    if width == 1440:
        _screenshot(page, "policy-grounded-1440.png")
    page.get_by_test_id("ask-question-travel").click()
    _assert_visible(page, "policy-ask-abstained", f"{label} policy abstained")
    if "未在现行政策中找到依据，已拒答" not in page.get_by_test_id("policy-ask-abstained").inner_text():
        raise LayoutCheckError(f"{label}: policy abstain copy missing")
    page.get_by_test_id("policy-ask-abstained").scroll_into_view_if_needed()
    _assert_no_horizontal_overflow(page, f"{label} policy abstained")
    if width == 1440:
        _screenshot(page, "policy-abstain-1440.png")
    if width < 1200:
        _close_right_panel(page)

    # Eval local report + fallback snapshot.
    backend.state["eval_mode"] = "local"
    _switch_view(page, "评测")
    _assert_visible(page, "eval-view", f"{label} eval local")
    _assert_visible(page, "eval-summary", f"{label} eval local")
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"eval-source\"]')?.textContent?.includes('本地最新评测报告')",
        timeout=4000,
    )
    _assert_eval_layout(page, f"{label} eval local")
    if width == 1440:
        _screenshot(page, "eval-local-1440.png")

    _switch_view(page, "工作台")
    page.get_by_test_id("workbench-main").wait_for(state="visible", timeout=3000)
    backend.state["eval_mode"] = "snapshot"
    _switch_view(page, "评测")
    _assert_visible(page, "eval-view", f"{label} eval fallback")
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"eval-source\"]')?.textContent?.includes('内置示例快照')",
        timeout=4000,
    )
    _assert_eval_layout(page, f"{label} eval fallback")
    if width == 1440:
        _screenshot(page, "eval-fallback-1440.png")
    if width == 768:
        _screenshot(page, "narrow-768-eval.png")
        page.get_by_test_id("rag-row").last.scroll_into_view_if_needed()
        page.wait_for_timeout(100)
        _screenshot(page, "narrow-768-eval-rag.png")
    if width == 1440:
        page.get_by_test_id("rag-row").last.scroll_into_view_if_needed()
        page.wait_for_timeout(100)
        _screenshot(page, "eval-rag-1440.png")
    _switch_view(page, "工作台")
    page.get_by_test_id("workbench-main").wait_for(state="visible", timeout=3000)
    _assert_no_horizontal_overflow(page, f"{label} back to workbench")


def _assert_eval_layout(page: Page, label: str) -> None:
    _assert_no_horizontal_overflow(page, label)
    _assert_visible(page, "topbar", label)
    if page.get_by_test_id("left-sidebar").count() != 0:
        raise LayoutCheckError(f"{label}: left sidebar should be hidden in eval view")
    if page.get_by_test_id("right-panel").count() != 0:
        raise LayoutCheckError(f"{label}: right panel should be hidden in eval view")
    eval_view = page.get_by_test_id("eval-view")
    if eval_view.locator("canvas").count() != 0 or eval_view.locator("svg").count() != 0:
        raise LayoutCheckError(f"{label}: eval view should not render charts (canvas/svg)")
    scenario_rows = page.get_by_test_id("scenario-row").count()
    rag_rows = page.get_by_test_id("rag-row").count()
    if scenario_rows != 21:
        raise LayoutCheckError(f"{label}: expected 21 scenario rows, got {scenario_rows}")
    if rag_rows != 13:
        raise LayoutCheckError(f"{label}: expected 13 RAG rows, got {rag_rows}")
    if "只读 · 无图表" not in eval_view.inner_text():
        raise LayoutCheckError(f"{label}: eval read-only label missing")


def _run_browser_checks() -> None:
    page_errors: list[str] = []
    forbidden_requests: list[str] = []
    request_urls: set[str] = set()
    backend = MockBackend()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()
            page.emulate_media(reduced_motion="reduce")
            page.on("pageerror", lambda error: page_errors.append(str(error)))

            def on_request(request: object) -> None:
                url = getattr(request, "url", "")
                if not isinstance(url, str):
                    return
                request_urls.add(url)
                if not url.startswith(ALLOWED_REQUEST_PREFIXES):
                    forbidden_requests.append(url)

            page.on("request", on_request)
            page.route("**/api/**", backend.handle)
            page.route("**/healthz", backend.handle)

            for index, (name, width, height) in enumerate(VIEWPORTS):
                print(f"[layout] checking viewport {name}...")
                page.set_viewport_size({"width": width, "height": height})
                _check_workbench_states(page, width, name, backend)
                if index == 0:
                    # First viewport also validates no stray non-mocked API calls occurred.
                    pass

            if page_errors:
                raise LayoutCheckError(f"page errors detected: {page_errors}")
            if forbidden_requests:
                raise LayoutCheckError(
                    f"forbidden or external requests detected: {sorted(set(forbidden_requests))}"
                )
            observed_api = {
                re.sub(r"^https?://[^/]+", "", url).split("?", 1)[0]
                for url in request_urls
                if "/api/" in url or url.endswith("/healthz")
            }
            unrouted = sorted(observed_api - backend.routed_paths)
            if unrouted:
                raise LayoutCheckError(f"unmocked API paths requested: {unrouted}")

            context.close()
        finally:
            browser.close()

    print(
        f"[layout] local requests observed: {len(request_urls)} "
        f"(mocked API paths: {len(backend.routed_paths)}, all served from 127.0.0.1:4173)"
    )


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    preview_process: subprocess.Popen[bytes] | None = None
    try:
        npm = _npm_executable()
        _run_build(npm)
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        preview_process = _start_preview(npm)
        print(f"[layout] preview server ready at {BASE_URL}")
        _run_browser_checks()
        missing = [
            name for name in REQUIRED_SCREENSHOTS if not (SCREENSHOT_DIR / name).is_file()
        ]
        if missing:
            raise LayoutCheckError(f"required screenshots missing: {missing}")
        print(f"[layout] PASS — screenshots in {SCREENSHOT_DIR}")
        return 0
    except Exception as exc:  # noqa: BLE001 - CLI script reports failure and exits non-zero
        print(f"[layout] FAIL: {exc}", file=sys.stderr)
        return 1
    finally:
        if preview_process is not None:
            _stop_preview(preview_process)


if __name__ == "__main__":
    raise SystemExit(main())
