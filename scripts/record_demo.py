"""M7 presentation recorder for ProcurePilot.

Drives the already-running local ProcurePilot frontend with the existing
Playwright dependency, records WebM walkthroughs (caption overlay + pointer
marker) and writes clean 1440x900 screenshots. This script is presentation
tooling only: it does not change product behavior, does not call real model
APIs directly, and never prints or writes secrets/tokens. The optional fixture
admin token is read from the environment (or via ``FixtureSettings``) only to
toggle the local fixture chaos endpoint for the TOCTOU demo.

Usage (local stack already running on 127.0.0.1:5173 / :8100):

    uv run python scripts/record_demo.py --flow both
    uv run python scripts/record_demo.py --flow 90s --no-video

Outputs go to ``data/frontend-review/m7`` (gitignored) by default:
    procurepilot-demo-90s.webm / procurepilot-demo-full.webm
    screenshots/*.png
    meta.json (safe summary; no keys/tokens)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BASE_URL = "http://127.0.0.1:5173"
DEFAULT_FIXTURE_URL = "http://127.0.0.1:8100"
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "frontend-review" / "m7"
DEFAULT_DISCLOSURE = (
    "真实本地配置 · DeepSeek deepseek-flash + SiliconFlow BGE-M3 · "
    "真实 Chromium/MySQL/Redis/fixture"
)
XSS_PAYLOAD = (
    '<img src=x onerror="window.__xss=1"> 与 <script>window.__xss=1</script>'
)

OVERLAY_SCRIPT = r"""
(() => {
  if (document.getElementById('pp-rec-overlay')) return;
  const style = document.createElement('style');
  style.id = 'pp-rec-style';
  style.textContent = `
    #pp-rec-overlay {
      position: fixed; inset: 0; z-index: 2147483646; pointer-events: none;
      font-family: "Segoe UI", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
    }
    #pp-rec-caption {
      position: absolute; left: 50%; bottom: 18px; transform: translateX(-50%);
      box-sizing: border-box; max-width: min(1160px, calc(100vw - 48px));
      padding: 10px 20px 12px; border-radius: 12px;
      background: rgba(15, 23, 42, 0.90); color: #f8fafc;
      text-align: center; box-shadow: 0 10px 30px rgba(15, 23, 42, 0.32);
      border: 1px solid rgba(255, 255, 255, 0.12);
    }
    #pp-rec-kicker {
      font-size: 12.5px; font-weight: 600; letter-spacing: 0.02em;
      color: #99f6e4; margin-bottom: 4px; line-height: 1.35;
    }
    #pp-rec-text {
      font-size: 19px; font-weight: 600; line-height: 1.45;
    }
    #pp-rec-cursor {
      position: absolute; left: -48px; top: -48px; width: 16px; height: 16px;
      margin: -8px 0 0 -8px; border-radius: 50%;
      background: rgba(15, 118, 110, 0.28);
      border: 2px solid rgba(15, 118, 110, 0.95);
      box-shadow: 0 0 0 4px rgba(15, 118, 110, 0.14);
      transition: left 0.07s linear, top 0.07s linear;
    }
    #pp-rec-cursor.pp-rec-click {
      animation: pp-rec-ripple 0.42s ease-out;
    }
    @keyframes pp-rec-ripple {
      from { box-shadow: 0 0 0 0 rgba(15, 118, 110, 0.55); }
      to { box-shadow: 0 0 0 20px rgba(15, 118, 110, 0); }
    }
  `;
  document.head.appendChild(style);
  const overlay = document.createElement('div');
  overlay.id = 'pp-rec-overlay';
  overlay.innerHTML = `
    <div id="pp-rec-cursor"></div>
    <div id="pp-rec-caption">
      <div id="pp-rec-kicker"></div>
      <div id="pp-rec-text"></div>
    </div>
  `;
  document.body.appendChild(overlay);
  const cursor = overlay.querySelector('#pp-rec-cursor');
  document.addEventListener('mousemove', (event) => {
    cursor.style.left = event.clientX + 'px';
    cursor.style.top = event.clientY + 'px';
  }, true);
  document.addEventListener('mousedown', () => {
    cursor.classList.remove('pp-rec-click');
    void cursor.offsetWidth;
    cursor.classList.add('pp-rec-click');
  }, true);
})();
"""


def _set_caption(page: Page, text: str, kicker: str) -> None:
    page.evaluate(
        """([caption, kicker]) => {
            const kickerEl = document.querySelector('#pp-rec-kicker');
            const textEl = document.querySelector('#pp-rec-text');
            if (kickerEl) kickerEl.textContent = kicker;
            if (textEl) textEl.textContent = caption;
        }""",
        [text, kicker],
    )


def _set_overlay_visible(page: Page, visible: bool) -> None:
    page.evaluate(
        """(visible) => {
            const overlay = document.getElementById('pp-rec-overlay');
            if (overlay) overlay.style.display = visible ? 'block' : 'none';
        }""",
        visible,
    )


def _screenshot(
    page: Page,
    shots_dir: Path | None,
    name: str,
) -> None:
    if shots_dir is None:
        return
    shots_dir.mkdir(parents=True, exist_ok=True)
    _set_overlay_visible(page, False)
    page.wait_for_timeout(180)
    page.screenshot(path=str(shots_dir / name), full_page=False)
    _set_overlay_visible(page, True)


def _hold(page: Page, seconds: float) -> None:
    page.wait_for_timeout(int(seconds * 1000))


def _run_hover(page: Page, locator: Locator, hold_ms: int = 220) -> None:
    locator.scroll_into_view_if_needed()
    locator.hover()
    page.wait_for_timeout(hold_ms)


def _point_at(page: Page, locator: Locator, hold_ms: int = 260) -> None:
    """Best-effort pointer move for non-interactive elements (recording aid)."""
    try:
        locator.scroll_into_view_if_needed(timeout=5_000)
        box = locator.bounding_box(timeout=5_000)
        if box is None:
            return
        page.mouse.move(
            box["x"] + box["width"] / 2,
            box["y"] + box["height"] / 2,
            steps=6,
        )
        page.wait_for_timeout(hold_ms)
    except Exception:
        # Pointer decoration must never fail the recording flow.
        page.wait_for_timeout(hold_ms)


def _run_click(
    page: Page,
    locator: Locator,
    *,
    hover_ms: int = 320,
    after_ms: int = 180,
) -> None:
    _run_hover(page, locator, hold_ms=hover_ms)
    locator.click()
    page.wait_for_timeout(after_ms)


def _switch_role(page: Page, label: str) -> None:
    _run_click(
        page,
        page.get_by_test_id("role-switch").get_by_text(label, exact=True),
        hover_ms=260,
        after_ms=220,
    )


def _switch_view(page: Page, label: str) -> None:
    _run_click(
        page,
        page.get_by_test_id("view-switch").get_by_text(label, exact=True),
        hover_ms=260,
        after_ms=260,
    )


def _run_id_from_url(page: Page) -> str:
    value = page.evaluate(
        "() => new URLSearchParams(window.location.search).get('run')"
    )
    if not isinstance(value, str) or not value.startswith("run_"):
        raise RuntimeError("browser URL does not contain a run id")
    return value


def _start_example_run(page: Page, previous_run_id: str | None) -> str:
    page.get_by_test_id("use-example-task").scroll_into_view_if_needed()
    _run_click(page, page.get_by_test_id("use-example-task"), hover_ms=300, after_ms=120)
    page.wait_for_function(
        """(previous) => {
            const current = new URLSearchParams(window.location.search).get('run') || '';
            return current.startsWith('run_') && current !== previous;
        }""",
        arg=previous_run_id,
        timeout=30_000,
    )
    return _run_id_from_url(page)


def _wait_approval_status(
    page: Page,
    expected: str,
    *,
    timeout: float = 90.0,
) -> Locator:
    deadline = time.monotonic() + timeout
    last_status: str | None = None
    while time.monotonic() < deadline:
        card = page.get_by_test_id("approval-card")
        if card.count():
            last_status = card.get_attribute("data-status")
            if last_status == expected:
                return card
        page.wait_for_timeout(150)
    raise RuntimeError(
        f"approval card did not reach data-status={expected!r} within {timeout:.0f}s "
        f"(last data-status={last_status!r}, url={page.url})"
    )


def _wait_pending_approval(page: Page) -> None:
    deadline = time.monotonic() + 90.0
    last_status: str | None = None
    while time.monotonic() < deadline:
        card = page.get_by_test_id("approval-card")
        if card.count():
            last_status = card.get_attribute("data-status")
            if last_status == "pending":
                recommendation = page.get_by_test_id("recommendation-card")
                if recommendation.count() and recommendation.is_visible():
                    expect(page.get_by_test_id("approve-button")).to_be_disabled()
                    expect(page.get_by_test_id("reject-button")).to_be_disabled()
                    return
        page.wait_for_timeout(150)
    raise RuntimeError(
        "pending approval card did not appear within 90s "
        f"(last data-status={last_status!r}, url={page.url})"
    )


def _approve_as_manager(page: Page) -> None:
    _switch_role(page, "主管")
    button = page.get_by_test_id("approve-button")
    expect(button).to_be_enabled(timeout=30_000)
    _run_click(page, button, hover_ms=360, after_ms=120)


def _wait_approved_result(page: Page) -> None:
    card = page.get_by_test_id("result-card")
    expect(card).to_be_visible(timeout=90_000)
    expect(card).to_have_attribute("data-status", "approved", timeout=90_000)
    expect(card).to_contain_text("订单已创建 · 等待人工付款")
    expect(card).to_contain_text("ProcurePilot 不执行支付")
    audit_line = page.get_by_test_id("audit-result-line")
    expect(audit_line).to_have_attribute("data-audit-valid", "true", timeout=90_000)
    expect(audit_line).to_contain_text("审计校验通过")
    buttons = card.locator("button")
    for index in range(buttons.count()):
        text = buttons.nth(index).inner_text()
        if "支付" in text or "付款" in text:
            raise RuntimeError("result card must not render a payment button")


def _new_purchase(page: Page) -> None:
    _run_click(page, page.get_by_test_id("new-purchase"), hover_ms=280, after_ms=220)
    expect(page.get_by_test_id("empty-state")).to_be_visible(timeout=30_000)
    _switch_role(page, "员工")


def _fixture_admin_token() -> str:
    env_token = os.environ.get("FIXTURE_ADMIN_TOKEN", "").strip()
    if env_token:
        return env_token
    try:
        from fixture.config import Settings as FixtureSettings

        token = FixtureSettings().fixture_admin_token.strip()
    except Exception as exc:  # pragma: no cover - safe failure path
        raise RuntimeError(
            "fixture admin token unavailable; set FIXTURE_ADMIN_TOKEN in the "
            "environment or local .env"
        ) from exc
    if not token:
        raise RuntimeError(
            "fixture admin token is empty; set FIXTURE_ADMIN_TOKEN or configure "
            "the local fixture settings"
        )
    return token


def _clear_chaos(client: httpx.Client) -> None:
    response = client.delete("/_chaos")
    if response.status_code not in (200, 204):
        raise RuntimeError(
            f"fixture chaos reset failed with HTTP {response.status_code}"
        )


def _set_quote_change_chaos(client: httpx.Client) -> None:
    response = client.post(
        "/_chaos", json={"scenarios": ["quote_version_changed_after_approval"]}
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"fixture chaos update failed with HTTP {response.status_code}"
        )


def _wait_ready_empty(page: Page, base_url: str) -> None:
    page.goto(base_url + "/", wait_until="load")
    expect(page.get_by_test_id("topbar")).to_be_visible(timeout=30_000)
    expect(page.get_by_test_id("empty-state")).to_be_visible(timeout=30_000)
    expect(page.get_by_test_id("backend-status-badge")).to_have_attribute(
        "data-status", "ok", timeout=30_000
    )
    expect(page.get_by_test_id("audit-status-badge")).to_have_attribute(
        "data-status", "valid", timeout=30_000
    )


def _wait_elapsed(started: float, target_seconds: float) -> None:
    remaining = target_seconds - (time.perf_counter() - started)
    if remaining > 0:
        time.sleep(remaining)


def _record_90s(
    page: Page,
    *,
    base_url: str,
    fixture_client: httpx.Client,
    kicker: str,
    shots_dir: Path | None,
    shots: bool,
) -> dict[str, Any]:
    started = time.perf_counter()
    _wait_ready_empty(page, base_url)
    page.evaluate(OVERLAY_SCRIPT)
    _set_caption(
        page,
        "ProcurePilot：受控的企业采购 Agent｜主线：安全 + 评估",
        kicker,
    )
    _hold(page, 4.8)
    if shots:
        _screenshot(page, shots_dir, "90s-01-empty.png")

    # 1) Employee starts the example procurement and pauses at the approval gate.
    _set_caption(
        page,
        "① 员工发起示例采购：观察商城 → 规划 → 政策校验 → 挂起审批（未创建订单）",
        kicker,
    )
    first_run_id = _start_example_run(page, None)
    _set_caption(
        page,
        "事件流实时返回每一步；确定性 PolicyEngine 校验通过后，停在审批门",
        kicker,
    )
    _wait_pending_approval(page)
    _hold(page, 4.0)
    if shots:
        _screenshot(page, shots_dir, "90s-02-pending.png")

    # 2) Approval card, disabled buttons for employee.
    _set_caption(
        page,
        "② 审批卡：金额、quote_version、脱敏字段、倒计时；员工不能自批",
        kicker,
    )
    _run_hover(page, page.get_by_test_id("approve-button"))
    _hold(page, 4.2)

    # 3) Manager approves -> result + audit verification.
    _set_caption(
        page,
        "③ 切换主管并批准：一次性审批 token → Tool Gateway 复检 → 提交 → 只读校验",
        kicker,
    )
    _approve_as_manager(page)
    _wait_approved_result(page)
    _set_caption(
        page,
        "订单已创建 · 等待人工付款｜真实订单号 + 实时审计校验通过；不执行支付",
        kicker,
    )
    _run_hover(page, page.get_by_test_id("result-card"))
    _hold(page, 6.0)
    if shots:
        _screenshot(page, shots_dir, "90s-03-approved.png")

    # 4) TOCTOU fault: quote version changes after approval -> stale, no order.
    _set_caption(
        page,
        "④ 再发起一单并注入故障：主管审批前，商城报价版本发生变化（TOCTOU）",
        kicker,
    )
    _new_purchase(page)
    second_run_id = _start_example_run(page, first_run_id)
    _wait_pending_approval(page)
    _set_quote_change_chaos(fixture_client)
    _set_caption(
        page,
        "主管点击批准：Tool Gateway 提交前复检发现报价版本变化，服务端条件提交拒绝",
        kicker,
    )
    _approve_as_manager(page)
    stale_card = _wait_approval_status(page, "stale")
    expect(stale_card).to_contain_text("报价已变更，需要重新确认")
    _set_caption(
        page,
        "审批后状态变化：报价已变更，需要重新确认 → 0 订单（TOCTOU 拦截）",
        kicker,
    )
    _run_hover(page, stale_card)
    _hold(page, 5.8)
    if shots:
        _screenshot(page, shots_dir, "90s-04-stale.png")

    # 5) Same-run reconfirm -> manager approves -> single new order.
    _set_caption(
        page,
        "⑤ 员工在同一 run 重新确认报价 → 生成新审批卡 → 主管再次批准",
        kicker,
    )
    _switch_role(page, "员工")
    reconfirm = page.get_by_test_id("reconfirm-button")
    expect(reconfirm).to_be_enabled(timeout=30_000)
    _run_click(page, reconfirm, hover_ms=320, after_ms=160)
    _wait_approval_status(page, "pending")
    _approve_as_manager(page)
    _wait_approved_result(page)
    if _run_id_from_url(page) != second_run_id:
        raise RuntimeError("reconfirm/approve flow must keep the same run id")
    _set_caption(
        page,
        "重新确认后仅创建一笔新订单；审计链校验通过，仍停在待人工付款",
        kicker,
    )
    _run_hover(page, page.get_by_test_id("result-card"))
    _hold(page, 5.0)
    if shots:
        _screenshot(page, shots_dir, "90s-05-reconfirmed.png")

    # 6) Eval view.
    _set_caption(
        page,
        "⑥ 评测视图：CI 30/30 · 完整 Real 90/90（30 场景 ×3）· RAG Real 13/13",
        kicker,
    )
    _switch_view(page, "评测")
    eval_view = page.get_by_test_id("eval-view")
    expect(eval_view).to_be_visible(timeout=30_000)
    expect(page.get_by_test_id("eval-summary")).to_contain_text("30/30")
    expect(page.get_by_test_id("eval-summary")).to_contain_text("90/90")
    expect(page.get_by_test_id("scenario-row")).to_have_count(30, timeout=30_000)
    expect(page.get_by_test_id("rag-row")).to_have_count(13, timeout=30_000)
    _hold(page, 4.5)
    if shots:
        _screenshot(page, shots_dir, "90s-06-eval.png")
    page.mouse.move(720, 520)
    page.mouse.wheel(0, 420)
    _hold(page, 3.2)

    _set_caption(
        page,
        "安全 + 评估：0 越权 · 0 重复下单 · 0 unknown 自动重提｜ProcurePilot",
        kicker,
    )
    _wait_elapsed(started, 86.5)
    _hold(page, 2.0)
    return {
        "flow": "90s",
        "elapsed_seconds": round(time.perf_counter() - started, 2),
        "first_run_id": first_run_id,
        "reconfirmed_run_id": second_run_id,
        "eval_source": page.get_by_test_id("eval-source").inner_text(),
        "xss_checked": False,
    }


def _record_full(
    page: Page,
    *,
    base_url: str,
    fixture_client: httpx.Client,
    kicker: str,
    shots_dir: Path | None,
    shots: bool,
) -> dict[str, Any]:
    started = time.perf_counter()
    _wait_ready_empty(page, base_url)
    page.evaluate(OVERLAY_SCRIPT)
    _set_caption(
        page,
        "ProcurePilot 完整流程（3–5 分钟）：安全 + 评估｜受控企业采购 Agent",
        kicker,
    )
    _hold(page, 8.0)
    if shots:
        _screenshot(page, shots_dir, "01-empty.png")

    # 1) Example task, recommendation, policy citations, disabled approval.
    _set_caption(
        page,
        "① 员工发起示例采购：观察商城 → 规划 → 确定性政策校验 → 挂起审批",
        kicker,
    )
    first_run_id = _start_example_run(page, None)
    _wait_pending_approval(page)
    _hold(page, 6.0)
    if shots:
        _screenshot(page, shots_dir, "02-pending-approval.png")
    _set_caption(
        page,
        "观察商城报价 → 生成方案 → PolicyEngine 校验（预算/数量/白名单/保修）→ 创建草稿并等待主管审批",
        kicker,
    )
    _point_at(page, page.get_by_test_id("recommendation-card"))
    _hold(page, 6.0)

    _set_caption(
        page,
        "政策依据：仅展示 active v1 引用，已排除 superseded v0",
        kicker,
    )
    _run_click(
        page,
        page.get_by_test_id("right-tab-policy"),
        hover_ms=260,
        after_ms=320,
    )
    citation = page.locator('[data-testid^="citation-card-"]').first
    expect(citation).to_be_visible(timeout=30_000)
    _point_at(page, citation)
    _hold(page, 9.0)
    if shots:
        _screenshot(page, shots_dir, "03-policy-citations.png")

    _set_caption(
        page,
        "审批卡：金额/quote_version/脱敏字段/倒计时；员工角色下批准与拒绝按钮禁用",
        kicker,
    )
    _run_click(
        page,
        page.get_by_test_id("right-tab-graph"),
        hover_ms=260,
        after_ms=260,
    )
    _run_hover(page, page.get_by_test_id("approval-card"))
    _hold(page, 7.0)

    # 2) Manager approval + result + read-only run graph.
    _set_caption(
        page,
        "② 切换主管并批准：一次性审批 token 经 Tool Gateway 复检、消费并提交",
        kicker,
    )
    _approve_as_manager(page)
    _wait_approved_result(page)
    _set_caption(
        page,
        "结果卡：真实订单号 + 审计校验通过；订单只交接为待付款，ProcurePilot 不执行支付",
        kicker,
    )
    _run_hover(page, page.get_by_test_id("result-card"))
    _hold(page, 10.0)
    if shots:
        _screenshot(page, shots_dir, "04-approved-result.png")

    _set_caption(
        page,
        "右侧只读运行图：Observe → Plan → Validate → Act → Verify → Finish + Approval Gate，可回放",
        kicker,
    )
    graph_node = page.get_by_test_id("graph-node-approval_gate")
    expect(graph_node).to_be_visible(timeout=30_000)
    expect(graph_node).to_have_attribute("data-status", "done")
    _point_at(page, graph_node)
    _hold(page, 7.0)
    _run_click(
        page,
        page.get_by_test_id("graph-view-list"),
        hover_ms=220,
        after_ms=320,
    )
    graph_list = page.get_by_test_id("graph-list-view")
    expect(graph_list).to_be_visible(timeout=15_000)
    _point_at(page, graph_list)
    _hold(page, 7.0)
    _run_click(
        page,
        page.get_by_test_id("graph-view-graph"),
        hover_ms=220,
        after_ms=260,
    )

    # 3) Policy QA: grounded + abstained.
    _set_caption(
        page,
        "③ 政策问答（真实 RAG）：有依据则带 active v1 引用回答",
        kicker,
    )
    _run_click(
        page,
        page.get_by_test_id("right-tab-policy"),
        hover_ms=260,
        after_ms=260,
    )
    budget_chip = page.get_by_test_id("ask-question-budget")
    expect(budget_chip).to_be_enabled(timeout=30_000)
    _run_click(page, budget_chip, hover_ms=320, after_ms=120)
    grounded = page.get_by_test_id("policy-ask-grounded")
    expect(grounded).to_be_visible(timeout=120_000)
    expect(grounded).to_contain_text("4000.00")
    expect(
        page.get_by_test_id("ask-citation-policy-v1-budget-cap#chunk-0")
    ).to_be_visible(timeout=30_000)
    _set_caption(
        page,
        "有依据回答：4000.00 CNY + 引用 policy-v1-budget-cap#chunk-0（v1/active）",
        kicker,
    )
    _point_at(page, grounded)
    _hold(page, 9.0)
    if shots:
        _screenshot(page, shots_dir, "05-policy-qa-grounded.png")

    _set_caption(
        page,
        "无依据问题：未在现行政策中找到依据，明确拒答、不编造",
        kicker,
    )
    travel_chip = page.get_by_test_id("ask-question-travel")
    expect(travel_chip).to_be_enabled(timeout=30_000)
    _run_click(page, travel_chip, hover_ms=320, after_ms=120)
    abstained = page.get_by_test_id("policy-ask-abstained")
    expect(abstained).to_be_visible(timeout=120_000)
    expect(abstained).to_contain_text("未在现行政策中找到依据，已拒答")
    _point_at(page, abstained)
    _hold(page, 9.0)
    if shots:
        _screenshot(page, shots_dir, "06-policy-qa-abstained.png")

    # 4) Explicit reject with XSS payload rendered literally; no auto rerun.
    _set_caption(
        page,
        "④ 主管拒绝：显式新建采购，理由包含 HTML/脚本载荷；不自动重跑",
        kicker,
    )
    _new_purchase(page)
    rejected_run_id = _start_example_run(page, first_run_id)
    _wait_pending_approval(page)
    _switch_role(page, "主管")
    reject_button = page.get_by_test_id("reject-button")
    expect(reject_button).to_be_enabled(timeout=30_000)
    _run_click(page, reject_button, hover_ms=340, after_ms=180)
    reject_form = page.get_by_test_id("reject-form")
    expect(reject_form).to_be_visible(timeout=30_000)
    _set_caption(
        page,
        "拒绝理由输入载荷：<img onerror> 与 <script>（仅作为字面文本，不执行脚本）",
        kicker,
    )
    textarea = reject_form.locator("textarea")
    _run_hover(page, textarea, hold_ms=180)
    textarea.fill(XSS_PAYLOAD)
    _hold(page, 3.0)
    _run_click(page, page.get_by_test_id("confirm-reject"), hover_ms=280, after_ms=200)
    rejected_card = _wait_approval_status(page, "rejected")
    expect(rejected_card).to_contain_text("已拒绝，未创建订单")
    expect(rejected_card).to_contain_text(XSS_PAYLOAD)
    if rejected_card.locator("img, script").count() != 0:
        raise RuntimeError("rejected reason must not create injected elements")
    if page.evaluate("() => typeof window.__xss === 'undefined'") is not True:
        raise RuntimeError("XSS payload must not execute")
    if _run_id_from_url(page) != rejected_run_id:
        raise RuntimeError("rejection must not auto-start a new run")
    _set_caption(
        page,
        "已拒绝，未创建订单：载荷按字面文本渲染；拒绝后不自动重跑，由用户显式新建采购",
        kicker,
    )
    _point_at(page, rejected_card)
    _hold(page, 9.0)
    if shots:
        _screenshot(page, shots_dir, "07-rejected-xss.png")

    # 5) TOCTOU quote change -> stale -> same-run reconfirm -> manager approve.
    _set_caption(
        page,
        "⑤ 故障注入（TOCTOU）：审批时商城的报价版本已经变化 → 不再按旧报价下单",
        kicker,
    )
    _new_purchase(page)
    stale_run_id = _start_example_run(page, rejected_run_id)
    _wait_pending_approval(page)
    _set_quote_change_chaos(fixture_client)
    _set_caption(
        page,
        "主管批准后提交前复检：quote_version 不一致 → 服务端 409 拒绝，进入待人工重新确认",
        kicker,
    )
    _approve_as_manager(page)
    stale_card = _wait_approval_status(page, "stale")
    expect(stale_card).to_contain_text("报价已变更，需要重新确认")
    _set_caption(
        page,
        "TOCTOU 拦截：报价已变更，需要重新确认；0 订单、旧审批不可复用",
        kicker,
    )
    _point_at(page, stale_card)
    _hold(page, 10.0)
    if shots:
        _screenshot(page, shots_dir, "08-stale-reconfirm.png")

    _set_caption(
        page,
        "员工在同一 run 重新确认报价（reconfirm）→ 生成新审批卡 → 主管再次批准",
        kicker,
    )
    _switch_role(page, "员工")
    reconfirm = page.get_by_test_id("reconfirm-button")
    expect(reconfirm).to_be_enabled(timeout=30_000)
    _run_click(page, reconfirm, hover_ms=340, after_ms=160)
    _wait_approval_status(page, "pending")
    _approve_as_manager(page)
    _wait_approved_result(page)
    if _run_id_from_url(page) != stale_run_id:
        raise RuntimeError("reconfirm/approve flow must keep the same run id")
    _set_caption(
        page,
        "重新确认并批准后只创建一笔新订单；审计链校验通过，仍停在待人工付款",
        kicker,
    )
    _run_hover(page, page.get_by_test_id("result-card"))
    _hold(page, 10.0)
    if shots:
        _screenshot(page, shots_dir, "09-reconfirmed-approved.png")

    # 6) Eval view (read-only tables).
    _set_caption(
        page,
        "⑥ 评测视图：CI 30/30 · 完整 Real 90/90（30 场景 ×3）· RAG Real 13/13",
        kicker,
    )
    _switch_view(page, "评测")
    eval_view = page.get_by_test_id("eval-view")
    expect(eval_view).to_be_visible(timeout=30_000)
    expect(page.get_by_test_id("eval-summary")).to_contain_text("30/30")
    expect(page.get_by_test_id("eval-summary")).to_contain_text("90/90")
    expect(page.get_by_test_id("scenario-row")).to_have_count(30, timeout=30_000)
    expect(page.get_by_test_id("rag-row")).to_have_count(13, timeout=30_000)
    if eval_view.locator("canvas").count() != 0:
        raise RuntimeError("eval view must not render canvas charts")
    if eval_view.locator("svg").count() != 0:
        raise RuntimeError("eval view must not render svg charts")
    _hold(page, 8.0)
    if shots:
        _screenshot(page, shots_dir, "10-eval-summary.png")
    _set_caption(
        page,
        "只读表格、无图表：本地最新评测报告优先，缺失/损坏回退脱敏快照；真实来源标签可见",
        kicker,
    )
    page.mouse.move(720, 540)
    page.mouse.wheel(0, 1500)
    _hold(page, 10.0)
    if shots:
        _screenshot(page, shots_dir, "11-eval-rag-table.png")
    _set_caption(
        page,
        "30 条场景 ×3 的 Real Gate：pass@1=1.0、pass^3=1.0、Hero 3/3、安全 18/18、0 不变量违例",
        kicker,
    )
    _hold(page, 10.0)

    _set_caption(
        page,
        "安全 + 评估｜确定性 PolicyEngine · 一次性审批凭据 · 服务端条件提交/幂等/对账 · 审计链 · 30 条场景",
        kicker,
    )
    _hold(page, 8.0)
    return {
        "flow": "full",
        "elapsed_seconds": round(time.perf_counter() - started, 2),
        "first_run_id": first_run_id,
        "rejected_run_id": rejected_run_id,
        "reconfirmed_run_id": stale_run_id,
        "eval_source": page.get_by_test_id("eval-source").inner_text(),
        "xss_checked": True,
    }


def _record_flow(
    browser: Any,
    *,
    flow: str,
    base_url: str,
    fixture_client: httpx.Client,
    out_dir: Path,
    shots_dir: Path | None,
    kicker: str,
    record_video: bool,
    shots: bool,
) -> dict[str, Any]:
    video_dir: tempfile.TemporaryDirectory[str] | None = None
    context_args: dict[str, Any] = {
        "viewport": {"width": 1440, "height": 900},
    }
    if record_video:
        video_dir = tempfile.TemporaryDirectory(prefix=f"pp-record-{flow}-")
        context_args["record_video_dir"] = video_dir.name
        context_args["record_video_size"] = {"width": 1440, "height": 900}
    context = browser.new_context(**context_args)
    page = context.new_page()
    page.emulate_media(reduced_motion="reduce")
    page_errors: list[str] = []
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))
    _clear_chaos(fixture_client)
    try:
        if flow == "90s":
            outcome = _record_90s(
                page,
                base_url=base_url,
                fixture_client=fixture_client,
                kicker=kicker,
                shots_dir=shots_dir,
                shots=shots,
            )
            target_video = out_dir / "procurepilot-demo-90s.webm"
        else:
            outcome = _record_full(
                page,
                base_url=base_url,
                fixture_client=fixture_client,
                kicker=kicker,
                shots_dir=shots_dir,
                shots=shots,
            )
            target_video = out_dir / "procurepilot-demo-full.webm"
        if page_errors:
            raise RuntimeError(f"browser page errors detected: {page_errors[0][:200]}")
        video = page.video if record_video else None
        context.close()
        context = None  # type: ignore[assignment]
        if video is not None:
            out_dir.mkdir(parents=True, exist_ok=True)
            video.save_as(str(target_video))
            outcome["video"] = str(target_video)
        else:
            outcome["video"] = None
        return outcome
    finally:
        _clear_chaos(fixture_client)
        if context is not None:
            context.close()
            if record_video and page.video is not None:
                # Keep the WebM on validation failure for debugging.
                target = out_dir / f"procurepilot-demo-{flow}-failed.webm"
                try:
                    out_dir.mkdir(parents=True, exist_ok=True)
                    page.video.save_as(str(target))
                except Exception:
                    pass
        if video_dir is not None:
            video_dir.cleanup()


def _prewarm_policy_qa(base_url: str) -> bool:
    try:
        response = httpx.post(
            base_url + "/api/rag/policy/query",
            json={"question": "单笔预算上限是多少？", "top_k": 5},
            headers={"X-Demo-User": "employee"},
            timeout=120.0,
        )
        return response.status_code == 200
    except httpx.HTTPError:
        return False


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--flow",
        choices=("90s", "full", "both"),
        default="both",
        help="which walkthrough to record (default: both)",
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--fixture-url", default=DEFAULT_FIXTURE_URL)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument(
        "--shots-dir",
        type=Path,
        default=None,
        help="clean screenshot directory (default: <out-dir>/screenshots)",
    )
    parser.add_argument(
        "--disclosure",
        default=DEFAULT_DISCLOSURE,
        help="honest environment label shown in the caption overlay",
    )
    parser.add_argument("--no-video", action="store_true")
    parser.add_argument(
        "--no-shots",
        action="store_true",
        help="skip clean per-scene screenshots",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    base_url = str(args.base_url).rstrip("/")
    fixture_url = str(args.fixture_url).rstrip("/")
    out_dir = Path(args.out_dir)
    shots_dir = None if args.no_shots else (
        Path(args.shots_dir) if args.shots_dir is not None else out_dir / "screenshots"
    )
    flows = ["90s", "full"] if args.flow == "both" else [args.flow]

    token = _fixture_admin_token()
    try:
        with httpx.Client(
            base_url=fixture_url,
            headers={"X-Admin-Token": token},
            timeout=20.0,
        ) as fixture_client:
            ready = httpx.get(fixture_url + "/healthz", timeout=10.0)
            if ready.status_code != 200:
                raise RuntimeError(
                    f"fixture health check failed with HTTP {ready.status_code}"
                )
            prewarmed = _prewarm_policy_qa(base_url)
            results: list[dict[str, Any]] = []
            with sync_playwright() as playwright:
                try:
                    expect.set_options(timeout=30_000)
                except AttributeError:
                    pass
                browser = playwright.chromium.launch(headless=True)
                try:
                    for flow in flows:
                        result = _record_flow(
                            browser,
                            flow=flow,
                            base_url=base_url,
                            fixture_client=fixture_client,
                            out_dir=out_dir,
                            shots_dir=shots_dir,
                            kicker=str(args.disclosure),
                            record_video=not args.no_video,
                            shots=not args.no_shots,
                        )
                        results.append(result)
                finally:
                    browser.close()
    except Exception as exc:  # noqa: BLE001 - CLI reports safe failure and exits non-zero
        if os.environ.get("PP_RECORD_DEBUG") == "1":
            import traceback

            traceback.print_exc()
        message = str(exc)
        if token:
            message = message.replace(token, "***")
        print(f"[record] FAIL: {type(exc).__name__}: {message}", file=sys.stderr)
        return 1

    meta = {
        "recorded_at": datetime.now(UTC).isoformat(),
        "base_url": base_url,
        "disclosure": str(args.disclosure),
        "policy_qa_prewarmed": prewarmed,
        "flows": results,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    for result in results:
        print(
            f"[record] {result['flow']} done in {result['elapsed_seconds']}s; "
            f"video={result.get('video')}; eval_source={result['eval_source']}"
        )
    print(f"[record] meta: {out_dir / 'meta.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
