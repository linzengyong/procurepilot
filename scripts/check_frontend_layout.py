"""M5a frontend layout smoke check with Playwright + Chromium.

Builds the frontend, serves it via ``npm run preview``, checks for page-level
horizontal overflow at desktop/tablet viewports, verifies key preview states,
and saves screenshots under ``data/frontend-review/m5a/`` (gitignored).

Usage: uv run python scripts/check_frontend_layout.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = REPO_ROOT / "frontend"
SCREENSHOT_DIR = REPO_ROOT / "data" / "frontend-review" / "m5a"
BASE_URL = "http://127.0.0.1:4173"
VIEWPORTS: list[tuple[str, int, int]] = [
    ("1440x900", 1440, 900),
    ("1280x800", 1280, 800),
    ("1024x768", 1024, 768),
    ("768x1024", 768, 1024),
]
REQUIRED_SCREENSHOTS = [
    "workbench-empty-1440.png",
    "workbench-pending-1440.png",
    "workbench-stale-1440.png",
    "workbench-approved-1440.png",
    "policy-ask-1440.png",
    "eval-1440.png",
    "narrow-1024.png",
    "narrow-768.png",
]
FORBIDDEN_REQUEST_PREFIXES = ("/api/",)
ALLOWED_REQUEST_PREFIXES = (
    "http://127.0.0.1:4173/",
    "data:",
    "blob:",
    "about:",
)


class LayoutCheckError(RuntimeError):
    """Raised when an assertion about layout or preview behavior fails."""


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


def _assert_visible(page: Page, test_id: str, label: str) -> None:
    locator = page.get_by_test_id(test_id).first
    if locator.count() == 0 or not locator.is_visible():
        raise LayoutCheckError(f"{label}: element [{test_id}] is not visible")


def _assert_hidden(page: Page, test_id: str, label: str) -> None:
    locator = page.get_by_test_id(test_id)
    if locator.count() > 0 and locator.first.is_visible():
        raise LayoutCheckError(f"{label}: element [{test_id}] should be hidden")


def _switch_view(page: Page, label: str) -> None:
    page.get_by_test_id("view-switch").get_by_text(label, exact=True).click()
    page.wait_for_timeout(80)


def _open_right_panel(page: Page) -> None:
    page.get_by_test_id("open-right-panel").click()
    page.get_by_test_id("right-panel").wait_for(state="visible", timeout=3000)
    page.wait_for_timeout(80)


def _close_right_panel(page: Page) -> None:
    close_button = page.get_by_test_id("close-right-panel")
    if close_button.is_visible():
        close_button.click()
        page.wait_for_timeout(80)


def _check_workbench_states(page: Page, width: int, name: str) -> None:
    label = f"{name} workbench"
    _assert_no_horizontal_overflow(page, f"{label} empty")
    _assert_visible(page, "topbar", label)
    _assert_visible(page, "left-sidebar", label)
    _assert_visible(page, "workbench-main", label)
    _assert_visible(page, "preview-banner", label)

    if width >= 1200:
        _assert_visible(page, "right-panel", label)
        _assert_hidden(page, "open-right-panel", label)
    else:
        _assert_hidden(page, "right-panel", label)
        _assert_visible(page, "open-right-panel", label)

    if width < 980:
        box = page.get_by_test_id("left-sidebar").bounding_box()
        if box is None or box["width"] > 60:
            raise LayoutCheckError(f"{label}: left sidebar should be a narrow rail at {name}")

    page.get_by_test_id("use-example-task").click()
    page.get_by_test_id("task-flow").wait_for(state="visible", timeout=3000)
    _assert_no_horizontal_overflow(page, f"{label} pending")
    _assert_visible(page, "recommendation-card", f"{label} pending")
    _assert_visible(page, "approval-card", f"{label} pending")

    if width >= 1200:
        _assert_visible(page, "graph-canvas", f"{label} pending")
        _assert_visible(page, "graph-node-observe", f"{label} pending")
    else:
        _open_right_panel(page)
        _assert_visible(page, "right-panel", f"{label} drawer open")
        _assert_visible(page, "graph-canvas", f"{label} drawer open")
        if width == 1024:
            _screenshot(page, "narrow-1024-panel.png")
        if width == 768:
            _screenshot(page, "narrow-768-panel.png")
        _assert_no_horizontal_overflow(page, f"{label} drawer open")
        _close_right_panel(page)
        _assert_hidden(page, "right-panel", f"{label} drawer closed")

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

    page.get_by_test_id("preview-state-stale").click()
    page.get_by_text("报价已变更，需要重新确认", exact=True).wait_for(timeout=3000)
    _assert_no_horizontal_overflow(page, f"{label} stale")
    if width == 1440:
        _screenshot(page, "workbench-stale-1440.png")

    page.get_by_test_id("preview-state-approved").click()
    page.get_by_text("订单已创建 · 等待人工付款", exact=True).wait_for(timeout=3000)
    _assert_visible(page, "result-card", f"{label} approved")
    _assert_no_horizontal_overflow(page, f"{label} approved")
    if width == 1440:
        _screenshot(page, "workbench-approved-1440.png")

    page.get_by_test_id("preview-state-pending").click()
    page.get_by_test_id("approval-card").wait_for(state="visible", timeout=3000)

    if width < 1200:
        _open_right_panel(page)
    page.get_by_test_id("right-tab-policy").click()
    page.get_by_test_id("citation-card-policy-v1-budget-cap").wait_for(state="visible", timeout=3000)
    _assert_no_horizontal_overflow(page, f"{label} policy citations")
    if width == 1440:
        _screenshot(page, "policy-citations-1440.png")

    page.get_by_test_id("ask-question-budget").click()
    page.get_by_test_id("policy-ask-grounded").wait_for(state="visible", timeout=3000)
    page.get_by_test_id("policy-ask-grounded").scroll_into_view_if_needed()
    _assert_no_horizontal_overflow(page, f"{label} policy ask grounded")
    if width == 1440:
        _screenshot(page, "policy-ask-1440.png")

    page.get_by_test_id("ask-question-travel").click()
    page.get_by_test_id("policy-ask-abstained").wait_for(state="visible", timeout=3000)
    page.get_by_text("未在现行政策中找到依据，已拒答", exact=True).wait_for(timeout=3000)
    _assert_no_horizontal_overflow(page, f"{label} policy ask abstained")
    if width == 1440:
        page.get_by_test_id("policy-ask-abstained").scroll_into_view_if_needed()
        _screenshot(page, "policy-abstain-1440.png")
    if width < 1200:
        _close_right_panel(page)

    _switch_view(page, "评测")
    page.get_by_test_id("eval-view").wait_for(state="visible", timeout=3000)
    _assert_no_horizontal_overflow(page, f"{label} eval")
    _assert_visible(page, "topbar", f"{label} eval")
    _assert_visible(page, "eval-summary", f"{label} eval")
    if page.get_by_test_id("left-sidebar").count() != 0:
        raise LayoutCheckError(f"{label}: left sidebar should be hidden in eval view")
    if page.get_by_test_id("right-panel").count() != 0:
        raise LayoutCheckError(f"{label}: right panel should be hidden in eval view")
    eval_view = page.get_by_test_id("eval-view")
    if eval_view.locator("canvas").count() != 0 or eval_view.locator("svg").count() != 0:
        raise LayoutCheckError(f"{label}: eval view should not render charts (canvas/svg)")
    scenario_rows = page.get_by_test_id("scenario-row").count()
    rag_rows = page.get_by_test_id("rag-row").count()
    if scenario_rows < 8:
        raise LayoutCheckError(f"{label}: expected >= 8 scenario rows, got {scenario_rows}")
    if rag_rows != 13:
        raise LayoutCheckError(f"{label}: expected 13 RAG rows, got {rag_rows}")
    if width == 1440:
        _screenshot(page, "eval-1440.png")
        page.get_by_test_id("rag-row").last.scroll_into_view_if_needed()
        page.wait_for_timeout(100)
        _screenshot(page, "eval-rag-1440.png")
    if width == 768:
        _screenshot(page, "narrow-768-eval.png")
    _switch_view(page, "工作台")
    page.get_by_test_id("task-flow").wait_for(state="visible", timeout=3000)
    _assert_no_horizontal_overflow(page, f"{label} back to workbench")


def _run_browser_checks() -> None:
    page_errors: list[str] = []
    forbidden_requests: list[str] = []
    request_urls: set[str] = set()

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
                if any(prefix in url for prefix in FORBIDDEN_REQUEST_PREFIXES):
                    forbidden_requests.append(url)
                if not url.startswith(ALLOWED_REQUEST_PREFIXES):
                    forbidden_requests.append(url)

            page.on("request", on_request)

            page.goto(BASE_URL + "/", wait_until="load")
            page.get_by_test_id("topbar").wait_for(state="visible", timeout=5000)

            for index, (name, width, height) in enumerate(VIEWPORTS):
                print(f"[layout] checking viewport {name}...")
                page.set_viewport_size({"width": width, "height": height})
                page.goto(BASE_URL + "/", wait_until="load")
                page.get_by_test_id("topbar").wait_for(state="visible", timeout=5000)
                _assert_no_horizontal_overflow(page, f"{name} initial empty")
                if index == 0:
                    _screenshot(page, "workbench-empty-1440.png")
                _check_workbench_states(page, width, name)

            if page_errors:
                raise LayoutCheckError(f"page errors detected: {page_errors}")
            if forbidden_requests:
                raise LayoutCheckError(
                    f"forbidden or non-local requests detected: {sorted(set(forbidden_requests))}"
                )

            context.close()
        finally:
            browser.close()

    print(
        f"[layout] local requests observed: {len(request_urls)} "
        "(all served from 127.0.0.1:4173)"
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
