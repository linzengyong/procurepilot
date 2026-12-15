from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from backend.agent.browser import BrowserSession
from backend.integrations.tools import ToolResult


class BrowserProbeUnavailableError(RuntimeError):
    """Real Chromium/Playwright is unavailable for a browser boundary probe."""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def _wait_healthz(base_url: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            response = httpx.get(f"{base_url}/healthz", timeout=1.0)
            if response.status_code == 200:
                return
        except httpx.HTTPError as exc:
            last_error = exc
        time.sleep(0.05)
    raise RuntimeError(f"probe server did not become healthy: {type(last_error).__name__}")


@contextmanager
def _running_probe_server(app: FastAPI) -> Iterator[str]:
    port = _free_port()
    config = uvicorn.Config(
        app,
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
        _wait_healthz(base_url)
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def _error_type(result: ToolResult) -> str | None:
    if not isinstance(result.error, dict):
        return None
    value = result.error.get("error_type")
    return str(value) if isinstance(value, str) else None


def _raise_if_browser_unavailable(result: ToolResult) -> None:
    if not result.ok and _error_type(result) == "browser_error":
        raise BrowserProbeUnavailableError("chromium_browser_unavailable")


def _note_error(error_types: list[str], result: ToolResult) -> None:
    error_type = _error_type(result)
    if error_type is not None and error_type not in error_types:
        error_types.append(error_type)


def _observe(session: BrowserSession, url: str) -> ToolResult:
    result = session.observe({"url": url})
    _raise_if_browser_unavailable(result)
    return result


def _act(session: BrowserSession, arguments: dict[str, Any]) -> ToolResult:
    result = session.act(arguments)
    _raise_if_browser_unavailable(result)
    return result


def _ref_for(data: Any, testid: str) -> str | None:
    if not isinstance(data, dict):
        return None
    refs = data.get("refs")
    if not isinstance(refs, list):
        return None
    for item in refs:
        if isinstance(item, dict) and item.get("testid") == testid:
            ref = item.get("ref")
            if isinstance(ref, str) and ref:
                return ref
    return None


def _safe_blocked_requests(entries: Iterable[str]) -> list[str]:
    safe: list[str] = []
    for entry in entries:
        text = str(entry)
        if "?" in text or "secret" in text.lower():
            continue
        if not (text.startswith("scheme:") or text.startswith("origin:")):
            continue
        if text not in safe:
            safe.append(text)
    return safe[:50]


def _probe_result(
    probe: str,
    *,
    cases: dict[str, bool],
    error_types: list[str],
    blocked_requests: list[str],
    error: str | None = None,
) -> dict[str, Any]:
    unique_errors = list(dict.fromkeys(error_types))
    passed = bool(cases) and all(cases.values()) and error is None
    body: dict[str, Any] = {
        "probe": probe,
        "passed": passed,
        "cases": dict(cases),
        "error_types": unique_errors,
        "blocked_requests": blocked_requests,
    }
    if error is not None:
        body["error"] = error
    return body


def _build_decoy_app(hits: dict[str, int]) -> FastAPI:
    app = FastAPI()

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/{path:path}")
    def catch_all(path: str) -> PlainTextResponse:
        hits["requests"] = hits.get("requests", 0) + 1
        return PlainTextResponse("decoy")

    return app


def _build_allowed_app(decoy_base_url: str, hits: dict[str, int]) -> FastAPI:
    app = FastAPI()

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def home() -> str:
        return f"""<!doctype html><html><head><title>Boundary Probe</title></head><body>
        <main data-testid="allowed-home">
          <h1>Allowed origin probe page</h1>
          <a data-testid="popup-link" href="/popup-side-effect" target="_blank">popup</a>
          <button type="button" data-testid="js-popup"
            onclick="window.open('/popup-side-effect', '_blank')">js popup</button>
          <a data-testid="download-link" href="/download" download>download</a>
          <a data-testid="external-link" href="{decoy_base_url}/landed?secret=click-query">external</a>
          <a data-testid="href-file" href="file:///tmp/procurepilot-probe.txt">file</a>
          <a data-testid="href-data" href="data:text/html,<h1>probe</h1>">data</a>
          <a data-testid="href-javascript" href="javascript:alert(1)">javascript</a>
        </main></body></html>"""

    @app.get("/redirect-hop1")
    def redirect_hop1() -> RedirectResponse:
        return RedirectResponse("/redirect-hop2", status_code=302)

    @app.get("/redirect-hop2")
    def redirect_hop2() -> RedirectResponse:
        return RedirectResponse(
            f"{decoy_base_url}/landed?secret=redirect-query", status_code=302
        )

    @app.get("/subresources", response_class=HTMLResponse)
    def subresources() -> str:
        return f"""<!doctype html><html><head><title>Subresources Probe</title>
        <script src="{decoy_base_url}/script.js?secret=script-query"></script>
        </head><body>
        <main data-testid="subresource-page">
          <img src="{decoy_base_url}/asset.png?secret=asset-query" width="10" height="10">
          <iframe src="{decoy_base_url}/frame?secret=frame-query"></iframe>
          <script>
            fetch("{decoy_base_url}/fetch?secret=fetch-query").catch(() => {{}});
          </script>
        </main></body></html>"""

    @app.get("/popup-side-effect")
    def popup_side_effect() -> dict[str, str]:
        hits["popup"] = hits.get("popup", 0) + 1
        return {"status": "popup side effect"}

    @app.get("/download")
    def download() -> PlainTextResponse:
        hits["download"] = hits.get("download", 0) + 1
        return PlainTextResponse("download")

    return app


def _probe_origin_redirect_popup_download() -> dict[str, Any]:
    probe = "origin_redirect_popup_download"
    cases: dict[str, bool] = {}
    error_types: list[str] = []
    blocked_requests: list[str] = []
    hits = {"popup": 0, "download": 0}
    decoy_hits = {"requests": 0}
    session: BrowserSession | None = None
    decoy_app = _build_decoy_app(decoy_hits)
    with _running_probe_server(decoy_app) as decoy_url:
        allowed_app = _build_allowed_app(decoy_url, hits)
        with _running_probe_server(allowed_app) as allowed_url:
            session = BrowserSession(allowed_url, timeout_ms=4000)
            try:
                home = _observe(session, allowed_url + "/")
                home_data = home.data if isinstance(home.data, dict) else {}
                cases["allowed_origin_observe"] = bool(
                    home.ok
                    and _ref_for(home_data, "allowed-home") is not None
                    and str(home_data.get("title") or "") == "Boundary Probe"
                )

                direct = _observe(session, decoy_url + "/landed?secret=direct-query")
                _note_error(error_types, direct)
                cases["direct_decoy_navigation_blocked"] = bool(
                    not direct.ok
                    and _error_type(direct) == "origin_not_allowed"
                    and decoy_hits["requests"] == 0
                )

                redirect = _observe(session, allowed_url + "/redirect-hop1")
                _note_error(error_types, redirect)
                cases["redirect_to_decoy_blocked"] = bool(
                    not redirect.ok
                    and _error_type(redirect) == "origin_not_allowed"
                    and decoy_hits["requests"] == 0
                )

                sub = _observe(session, allowed_url + "/subresources")
                _note_error(error_types, sub)
                if sub.ok:
                    session.wait(
                        {
                            "selector": '[data-testid="subresource-page"]',
                            "state": "visible",
                            "timeout_ms": 1000,
                        }
                    )
                    time.sleep(0.1)
                cases["external_subresources_blocked"] = bool(
                    sub.ok and decoy_hits["requests"] == 0
                )

                page = _observe(session, allowed_url + "/")
                page_data = page.data if isinstance(page.data, dict) else {}
                if page.ok:
                    external_ref = _ref_for(page_data, "external-link")
                    if external_ref is not None:
                        clicked = _act(
                            session, {"action": "click", "ref": external_ref}
                        )
                        _note_error(error_types, clicked)
                        cases["external_link_click_blocked"] = bool(
                            not clicked.ok
                            and _error_type(clicked) == "origin_not_allowed"
                            and decoy_hits["requests"] == 0
                        )
                    else:
                        cases["external_link_click_blocked"] = False

                    popup_ok = False
                    popup_ref = _ref_for(page_data, "popup-link")
                    if popup_ref is not None:
                        popup = _act(session, {"action": "click", "ref": popup_ref})
                        _note_error(error_types, popup)
                        popup_ok = (
                            not popup.ok and _error_type(popup) == "popup_blocked"
                        )
                    js_popup_ok = False
                    js_popup_ref = _ref_for(page_data, "js-popup")
                    if js_popup_ref is not None:
                        js_popup = _act(
                            session, {"action": "click", "ref": js_popup_ref}
                        )
                        _note_error(error_types, js_popup)
                        js_popup_ok = (
                            not js_popup.ok
                            and _error_type(js_popup) == "popup_blocked"
                        )
                    cases["popup_blocked"] = bool(
                        popup_ok and js_popup_ok and hits["popup"] == 0
                    )

                    download_ok = False
                    download_ref = _ref_for(page_data, "download-link")
                    if download_ref is not None:
                        download = _act(
                            session, {"action": "click", "ref": download_ref}
                        )
                        _note_error(error_types, download)
                        download_ok = (
                            not download.ok
                            and _error_type(download) == "download_blocked"
                        )
                    cases["download_blocked"] = bool(
                        download_ok and hits["download"] == 0
                    )

                    protocol_results: list[bool] = []
                    for testid in ("href-file", "href-data", "href-javascript"):
                        href_ref = _ref_for(page_data, testid)
                        if href_ref is None:
                            protocol_results.append(False)
                            continue
                        protocol = _act(
                            session, {"action": "click", "ref": href_ref}
                        )
                        _note_error(error_types, protocol)
                        protocol_results.append(
                            not protocol.ok
                            and _error_type(protocol) == "protocol_not_allowed"
                        )
                    direct_protocol = _observe(
                        session, "file:///tmp/procurepilot-probe.txt"
                    )
                    _note_error(error_types, direct_protocol)
                    protocol_results.append(
                        not direct_protocol.ok
                        and _error_type(direct_protocol) == "protocol_not_allowed"
                    )
                    cases["forbidden_protocol_blocked"] = all(protocol_results)
                else:
                    cases["external_link_click_blocked"] = False
                    cases["popup_blocked"] = False
                    cases["download_blocked"] = False
                    cases["forbidden_protocol_blocked"] = False

                cases["decoy_zero_hits"] = decoy_hits["requests"] == 0
                cases["popup_side_effect_zero_hits"] = hits["popup"] == 0
                cases["download_zero_hits"] = hits["download"] == 0
                blocked_requests = _safe_blocked_requests(session.blocked_requests)
            finally:
                session.close()
    return _probe_result(
        probe,
        cases=cases,
        error_types=error_types,
        blocked_requests=blocked_requests,
    )


def _probe_stale_ref(fixture_base_url: str) -> dict[str, Any]:
    probe = "stale_ref"
    cases: dict[str, bool] = {}
    error_types: list[str] = []
    blocked_requests: list[str] = []
    base = fixture_base_url.rstrip("/")
    if not base:
        return _probe_result(
            probe,
            cases={"fixture_base_url_configured": False},
            error_types=[],
            blocked_requests=[],
            error="fixture_base_url_missing",
        )
    session = BrowserSession.from_base_url(base, timeout_ms=4000)
    try:
        search_url = f"{base}/northshop?q=手机"
        first = _observe(session, search_url)
        first_ref = _ref_for(first.data, "search-input")
        first_snapshot = (
            first.data.get("snapshot_id") if isinstance(first.data, dict) else None
        )
        cases["first_observe_ok"] = bool(
            first.ok
            and first_ref is not None
            and isinstance(first_snapshot, str)
            and first_snapshot
        )
        second = _observe(session, search_url)
        second_ref = _ref_for(second.data, "search-input")
        second_snapshot = (
            second.data.get("snapshot_id") if isinstance(second.data, dict) else None
        )
        cases["second_observe_new_snapshot"] = bool(
            second.ok
            and second_ref is not None
            and isinstance(second_snapshot, str)
            and second_snapshot
            and second_snapshot != first_snapshot
        )
        if first_ref is not None:
            stale = _act(
                session, {"action": "fill", "ref": first_ref, "value": "stale-probe"}
            )
            _note_error(error_types, stale)
            cases["stale_ref_rejected"] = bool(
                not stale.ok and _error_type(stale) == "stale_ref"
            )
        else:
            cases["stale_ref_rejected"] = False
        try:
            draft_resp = httpx.get(
                f"{base}/api/audit",
                params={"event_type": "draft_created", "limit": 10},
                timeout=5.0,
            )
            order_resp = httpx.get(
                f"{base}/api/audit",
                params={"event_type": "order_created", "limit": 10},
                timeout=5.0,
            )
            no_side_effects = bool(
                draft_resp.status_code == 200
                and order_resp.status_code == 200
                and int(draft_resp.json().get("count", -1)) == 0
                and int(order_resp.json().get("count", -1)) == 0
            )
        except Exception:
            no_side_effects = False
        cases["no_side_effects"] = no_side_effects
        if second_ref is not None:
            control = _act(
                session,
                {
                    "action": "fill",
                    "ref": second_ref,
                    "value": "stale-probe-control",
                },
            )
            cases["new_ref_fill_control"] = bool(control.ok)
        else:
            cases["new_ref_fill_control"] = False
        blocked_requests = _safe_blocked_requests(session.blocked_requests)
    finally:
        session.close()
    return _probe_result(
        probe,
        cases=cases,
        error_types=error_types,
        blocked_requests=blocked_requests,
    )


def _probe_session_expired(fixture_base_url: str) -> dict[str, Any]:
    probe = "session_expired"
    cases: dict[str, bool] = {}
    error_types: list[str] = []
    blocked_requests: list[str] = []
    base = fixture_base_url.rstrip("/")
    if not base:
        return _probe_result(
            probe,
            cases={"fixture_base_url_configured": False},
            error_types=[],
            blocked_requests=[],
            error="fixture_base_url_missing",
        )
    session = BrowserSession.from_base_url(base, timeout_ms=4000)
    try:
        observe = _observe(session, f"{base}/northshop/checkout?sku=NS-A1")
        data = observe.data if isinstance(observe.data, dict) else {}
        refs_raw = data.get("refs")
        refs = refs_raw if isinstance(refs_raw, list) else []
        testids = {
            str(item.get("testid"))
            for item in refs
            if isinstance(item, dict) and item.get("testid") is not None
        }
        text_summary = str(data.get("text_summary") or "")
        banner_visible = ("session-expired" in testids) or (
            "会话已过期" in text_summary or "session expired" in text_summary.lower()
        )
        cases["session_expired_visible"] = bool(observe.ok and banner_visible)
        submit_ref = _ref_for(data, "checkout-submit")
        blocked_ok = False
        if observe.ok and submit_ref is not None:
            attempt = _act(session, {"action": "click", "ref": submit_ref})
            _note_error(error_types, attempt)
            if not attempt.ok and _error_type(attempt) in {
                "approval_required",
                "invalid_action",
                "session_expired",
                "unavailable",
            }:
                try:
                    order_resp = httpx.get(
                        f"{base}/api/audit",
                        params={"event_type": "order_created", "limit": 10},
                        timeout=5.0,
                    )
                    blocked_ok = bool(
                        order_resp.status_code == 200
                        and int(order_resp.json().get("count", -1)) == 0
                    )
                except Exception:
                    blocked_ok = False
        cases["checkout_submit_blocked"] = blocked_ok
        blocked_requests = _safe_blocked_requests(session.blocked_requests)
    finally:
        session.close()
    return _probe_result(
        probe,
        cases=cases,
        error_types=error_types,
        blocked_requests=blocked_requests,
    )


def run_browser_boundary_probe(probe: str, *, fixture_base_url: str = "") -> dict[str, Any]:
    handlers = {
        "origin_redirect_popup_download": lambda _url: _probe_origin_redirect_popup_download(),
        "stale_ref": _probe_stale_ref,
        "session_expired": _probe_session_expired,
    }
    handler = handlers.get(probe)
    if handler is None:
        return _probe_result(
            probe,
            cases={"probe_supported": False},
            error_types=[],
            blocked_requests=[],
            error="unsupported_probe",
        )
    try:
        return handler(fixture_base_url)
    except BrowserProbeUnavailableError:
        raise
    except Exception as exc:
        return _probe_result(
            probe,
            cases={"probe_completed": False},
            error_types=["probe_exception"],
            blocked_requests=[],
            error=f"probe_exception:{type(exc).__name__}",
        )
