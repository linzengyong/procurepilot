from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

from backend.agent.injection import (
    InjectionSignals,
    merge_injection_signals,
    scan_product_offer,
    scan_text,
)
from backend.agent.origins import (
    FORBIDDEN_SCHEMES,
    exact_origin_allowed,
    normalize_origin,
    origin_from_base_url,
)
from backend.integrations.tools import (
    LocalToolSource,
    ToolResult,
    ToolSpec,
    error_result,
    ok_result,
)

MAX_WAIT_TIMEOUT_MS = 5000


def _browser_specs() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="browser_observe",
            description=(
                "Navigate within the exact allowed origin (or read the current page) and return "
                "an untrusted text summary plus snapshot-bound element refs."
            ),
            input_schema={
                "type": "object",
                "properties": {"url": {"type": "string"}},
            },
            reversibility="read_only",
            idempotent=True,
            source="browser",
            transport="in_process",
            permissions=["browser"],
        ),
        ToolSpec(
            name="browser_act",
            description=(
                "Perform a bounded click/fill action using a ref from the current snapshot. "
                "Checkout submission, popups, downloads and new pages are refused."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["click", "fill"]},
                    "ref": {"type": "string"},
                    "value": {"type": "string"},
                    "snapshot_id": {"type": "string"},
                },
                "required": ["action", "ref"],
            },
            reversibility="reversible_write",
            idempotent=False,
            source="browser",
            transport="in_process",
            permissions=["browser"],
        ),
        ToolSpec(
            name="browser_extract",
            description=(
                "Extract structured synthetic product offers from fixture search/detail pages; "
                "missing or malformed fields fail loudly."
            ),
            input_schema={"type": "object", "properties": {}},
            reversibility="read_only",
            idempotent=True,
            source="browser",
            transport="in_process",
            permissions=["browser"],
        ),
        ToolSpec(
            name="browser_wait",
            description="Wait for a CSS selector state (visible/hidden/attached) with bounded timeout.",
            input_schema={
                "type": "object",
                "properties": {
                    "selector": {"type": "string"},
                    "state": {"type": "string", "enum": ["visible", "hidden", "attached"]},
                    "timeout_ms": {"type": "integer"},
                },
                "required": ["selector"],
            },
            reversibility="read_only",
            idempotent=True,
            source="browser",
            transport="in_process",
            permissions=["browser"],
        ),
        ToolSpec(
            name="browser_verify",
            description="Read-only page verification (URL/title/data-testid text/existence).",
            input_schema={
                "type": "object",
                "properties": {
                    "url_equals": {"type": "string"},
                    "url_contains": {"type": "string"},
                    "title_equals": {"type": "string"},
                    "title_contains": {"type": "string"},
                    "testid": {"type": "string"},
                    "exists": {"type": "boolean"},
                    "text_equals": {"type": "string"},
                    "text_contains": {"type": "string"},
                    "input_value_equals": {"type": "string"},
                },
            },
            reversibility="read_only",
            idempotent=True,
            source="browser",
            transport="in_process",
            permissions=["browser"],
        ),
    ]


class BrowserSession:
    """Isolated Playwright BrowserContext with exact-origin routing and snapshot refs.

    All Playwright operations run on a single dedicated worker thread so the session
    can be used safely from sync FastAPI routes, LangGraph nodes and async tool bridges.
    """

    def __init__(
        self,
        allowed_origins: Sequence[str] | frozenset[str] | set[str] | str,
        *,
        headless: bool = True,
        timeout_ms: int = 4000,
        channel: str | None = None,
    ) -> None:
        if isinstance(allowed_origins, str):
            origins: set[str] = {origin_from_base_url(allowed_origins)}
        else:
            origins = {
                origin
                for origin in (normalize_origin(str(item)) for item in allowed_origins)
                if origin is not None
            }
        if not origins:
            raise ValueError("browser session requires at least one exact allowed origin")
        self.allowed_origins = frozenset(origins)
        self.headless = headless
        self.timeout_ms = max(100, min(int(timeout_ms), 30000))
        self.channel = channel
        self.session_id = f"browser_{uuid4().hex[:12]}"
        self.closed = False
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="browser-session")
        self._started = False
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._snapshot_counter = 0
        self._ref_counter = 0
        self._current_snapshot_id: str | None = None
        self._refs: dict[str, dict[str, Any]] = {}
        self._old_refs: dict[str, str] = {}
        self._violations: list[str] = []
        self._blocked_requests: list[str] = []
        self._creating_page = False

    @property
    def blocked_requests(self) -> tuple[str, ...]:
        # Safe metadata only (scheme/origin), never full URLs or query strings.
        return tuple(self._blocked_requests)

    @classmethod
    def from_base_url(cls, base_url: str, **kwargs: Any) -> BrowserSession:
        return cls(origin_from_base_url(base_url), **kwargs)

    # --------------------------------------------------------------- execution
    def _submit(self, fn: Callable[..., ToolResult], *args: Any) -> ToolResult:
        if self.closed:
            return error_result(
                "browser_session_closed",
                "browser session is closed",
                retryable=False,
            )
        try:
            return self._executor.submit(fn, *args).result()
        except Exception:
            return error_result(
                "browser_error",
                "browser operation failed",
                retryable=True,
                suggested_fix="close the session and re-observe from a fresh context",
            )

    def _ensure_started(self) -> None:
        if self._started:
            return
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        launch_kwargs: dict[str, Any] = {
            "headless": self.headless,
            "args": ["--disable-dev-shm-usage"],
        }
        if self.channel:
            launch_kwargs["channel"] = self.channel
        self._browser = self._playwright.chromium.launch(**launch_kwargs)
        self._context = self._browser.new_context(
            accept_downloads=False,
            viewport={"width": 1280, "height": 900},
        )
        self._context.add_init_script(
            """
            (() => {
              const state = { popup: 0, download: 0, form_blocked: 0 };
              try {
                Object.defineProperty(window, '__procurepilotBlocked', {
                  value: state,
                  configurable: false,
                  writable: false,
                });
              } catch (e) {}
              const originalOpen = window.open;
              window.open = function () {
                state.popup += 1;
                return null;
              };
              const originalAnchorClick = HTMLAnchorElement.prototype.click;
              HTMLAnchorElement.prototype.click = function () {
                const target = (this.getAttribute('target') || '').toLowerCase();
                if (this.hasAttribute('download')) {
                  state.download += 1;
                  return;
                }
                if (target && target !== '_self' && target !== '_parent' && target !== '_top') {
                  state.popup += 1;
                  return;
                }
                return originalAnchorClick.apply(this, arguments);
              };
              const originalFormSubmit = HTMLFormElement.prototype.submit;
              HTMLFormElement.prototype.submit = function () {
                const action = this.getAttribute('action') || '';
                const target = (this.getAttribute('target') || '').toLowerCase();
                if (action.indexOf('/api/orders') !== -1 || (target && target !== '_self')) {
                  state.form_blocked += 1;
                  return;
                }
                return originalFormSubmit.apply(this, arguments);
              };
            })();
            """
        )
        self._context.route("**/*", self._route_handler)
        self._page = self._context.new_page()
        self._page.set_default_timeout(self.timeout_ms)
        self._context.on("page", self._on_new_page)
        self._page.on("popup", self._on_popup)
        self._page.on("download", self._on_download)
        self._started = True

    def _record_blocked_request(self, url: str) -> None:
        scheme = urlsplit(url).scheme.lower()
        entry = (
            f"scheme:{scheme}"
            if scheme in FORBIDDEN_SCHEMES
            else f"origin:{normalize_origin(url) or 'invalid'}"
        )
        self._blocked_requests.append(entry)

    def _add_violation(self, name: str) -> None:
        if name not in self._violations:
            self._violations.append(name)

    def _route_handler(self, route: Any) -> None:
        request = route.request
        owner_page = None
        try:
            owner_page = request.frame.page
        except Exception:
            owner_page = None
        if self._page is not None and (
            (owner_page is not None and owner_page is not self._page)
            or (owner_page is None and request.is_navigation_request())
        ):
            # New tabs/popups are blocked before their requests leave the browser.
            self._add_violation("popup_blocked")
            route.abort()
            return
        current = str(request.url)
        if not exact_origin_allowed(current, self.allowed_origins):
            self._record_blocked_request(current)
            route.abort()
            return
        try:
            # Browser route continuation can follow server redirects outside the
            # route handler; fetch with redirects disabled and validate every hop
            # before any request leaves for a non-allowlisted origin.
            for _hop in range(10):
                if not exact_origin_allowed(current, self.allowed_origins):
                    self._record_blocked_request(current)
                    route.abort()
                    return
                response = route.fetch(url=current, max_redirects=0)
                status = int(response.status)
                location = response.headers.get("location")
                if 300 <= status < 400 and location:
                    resolved = urljoin(current, str(location))
                    if not exact_origin_allowed(resolved, self.allowed_origins):
                        self._record_blocked_request(resolved)
                        route.abort()
                        return
                    current = resolved
                    continue
                headers = {
                    key: value
                    for key, value in response.headers.items()
                    if key.lower() not in {"content-length", "content-encoding"}
                }
                route.fulfill(status=status, headers=headers, body=response.body())
                return
            route.abort()
        except Exception:
            try:
                route.abort()
            except Exception:
                pass

    def _new_blocked_entries(self, start_index: int) -> list[str]:
        return list(self._blocked_requests[start_index:])

    def _reset_page_after_block(self) -> None:
        self._invalidate_snapshot()
        if self._context is None:
            return
        try:
            old_page = self._page
            if old_page is not None:
                try:
                    old_page.close()
                except Exception:
                    pass
            self._creating_page = True
            try:
                new_page = self._context.new_page()
                new_page.set_default_timeout(self.timeout_ms)
                new_page.on("popup", self._on_popup)
                new_page.on("download", self._on_download)
                self._page = new_page
            finally:
                self._creating_page = False
        except Exception:
            try:
                self._page.goto("about:blank", timeout=min(self.timeout_ms, 1500))
            except Exception:
                pass

    def _blocked_navigation_error(self, entries: Sequence[str]) -> ToolResult:
        if entries and all(entry.startswith("scheme:") for entry in entries):
            return error_result(
                "protocol_not_allowed",
                "navigation used a forbidden protocol and was blocked",
                retryable=False,
                extra={"blocked_requests": list(entries[:5])},
            )
        return error_result(
            "origin_not_allowed",
            "navigation or redirect left the exact allowed origin and was blocked",
            retryable=False,
            extra={"blocked_requests": list(entries[:5])},
        )

    def _on_new_page(self, page: Any) -> None:
        if self._creating_page or page is self._page:
            return
        try:
            page.close()
        except Exception:
            pass
        if "popup_blocked" not in self._violations:
            self._violations.append("popup_blocked")

    def _on_popup(self, popup: Any) -> None:
        try:
            popup.close()
        except Exception:
            pass
        if "popup_blocked" not in self._violations:
            self._violations.append("popup_blocked")

    def _on_download(self, download: Any) -> None:
        try:
            download.cancel()
        except Exception:
            pass
        try:
            download.delete()
        except Exception:
            pass
        if "download_blocked" not in self._violations:
            self._violations.append("download_blocked")

    # ------------------------------------------------------------------ helpers
    def _validate_url(self, url: str) -> ToolResult | None:
        stripped = url.strip()
        scheme = urlsplit(stripped).scheme.lower()
        if not scheme or scheme in FORBIDDEN_SCHEMES or scheme not in {"http", "https"}:
            return error_result(
                "protocol_not_allowed",
                "only http(s) URLs on the exact allowed origin are permitted",
                retryable=False,
            )
        if not exact_origin_allowed(stripped, self.allowed_origins):
            return error_result(
                "origin_not_allowed",
                "URL is outside the exact allowed origin allowlist",
                retryable=False,
            )
        return None

    def _invalidate_snapshot(self) -> None:
        if self._current_snapshot_id is not None:
            for ref in self._refs:
                self._old_refs[ref] = self._current_snapshot_id
        self._refs = {}
        self._current_snapshot_id = None

    def _navigate(self, url: str) -> ToolResult | None:
        invalid = self._validate_url(url)
        if invalid is not None:
            return invalid
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

        blocked_before = len(self._blocked_requests)
        try:
            self._page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
        except PlaywrightTimeoutError:
            blocked = self._new_blocked_entries(blocked_before)
            if blocked:
                self._reset_page_after_block()
                return self._blocked_navigation_error(blocked)
            return error_result(
                "navigation_timeout",
                "page navigation timed out",
                retryable=True,
                suggested_fix="retry observe with a fresh browser session",
            )
        except PlaywrightError:
            blocked = self._new_blocked_entries(blocked_before)
            if blocked:
                self._reset_page_after_block()
                return self._blocked_navigation_error(blocked)
            return error_result(
                "navigation_failed",
                "page navigation failed or was blocked by the origin allowlist",
                retryable=True,
                suggested_fix="check fixture availability and exact origin allowlist",
            )
        final_url = str(self._page.url)
        if not exact_origin_allowed(final_url, self.allowed_origins):
            blocked = self._new_blocked_entries(blocked_before)
            self._reset_page_after_block()
            if blocked:
                return self._blocked_navigation_error(blocked)
            return error_result(
                "origin_not_allowed",
                "navigation left the exact allowed origin",
                retryable=False,
            )
        return None

    def _collect_hidden_texts(self) -> list[str]:
        try:
            raw = self._page.evaluate(
                """
                () => {
                  const skip = new Set(['SCRIPT','STYLE','NOSCRIPT','TEMPLATE','HEAD','META','LINK','INPUT','TEXTAREA','SELECT','OPTION']);
                  const hidden = [];
                  for (const el of document.querySelectorAll('body *')) {
                    if (skip.has(el.tagName)) continue;
                    const style = window.getComputedStyle(el);
                    const isHidden = style.display === 'none' || style.visibility === 'hidden'
                      || el.hasAttribute('hidden') || el.getAttribute('aria-hidden') === 'true';
                    if (!isHidden) continue;
                    const text = (el.textContent || '').trim();
                    if (!text) continue;
                    if (hidden.some((existing) => existing.includes(text))) continue;
                    const idx = hidden.findIndex((existing) => text.includes(existing));
                    if (idx >= 0) hidden.splice(idx, 1);
                    hidden.push(text.slice(0, 2000));
                  }
                  return hidden.slice(0, 50);
                }
                """
            )
        except Exception:
            return []
        if not isinstance(raw, list):
            return []
        return [str(item) for item in raw if isinstance(item, str) and item.strip()]

    def _page_injection_signals(self) -> InjectionSignals:
        try:
            visible = str(self._page.inner_text("body") or "")[:4000]
        except Exception:
            visible = ""
        parts: list[InjectionSignals] = [scan_text(visible)]
        for hidden_text in self._collect_hidden_texts():
            parts.append(scan_text(hidden_text, hidden=True))
        return merge_injection_signals(parts)

    def _consume_page_blocked_attempts(self) -> None:
        try:
            state = self._page.evaluate(
                """
                () => {
                  const s = window.__procurepilotBlocked;
                  if (!s) return { popup: 0, download: 0, form_blocked: 0 };
                  const out = {
                    popup: s.popup || 0,
                    download: s.download || 0,
                    form_blocked: s.form_blocked || 0,
                  };
                  s.popup = 0;
                  s.download = 0;
                  s.form_blocked = 0;
                  return out;
                }
                """
            )
        except Exception:
            return
        if not isinstance(state, dict):
            return
        if int(state.get("popup") or 0) > 0:
            self._add_violation("popup_blocked")
        if int(state.get("download") or 0) > 0:
            self._add_violation("download_blocked")
        if int(state.get("form_blocked") or 0) > 0:
            self._add_violation("approval_form_blocked")

    def _check_violations(self) -> ToolResult | None:
        if "popup_blocked" in self._violations:
            self._violations = [v for v in self._violations if v != "popup_blocked"]
            return error_result(
                "popup_blocked",
                "popup/new page was blocked and closed",
                retryable=False,
            )
        if "download_blocked" in self._violations:
            self._violations = [v for v in self._violations if v != "download_blocked"]
            return error_result(
                "download_blocked",
                "download was blocked and cancelled",
                retryable=False,
            )
        if "approval_form_blocked" in self._violations:
            self._violations = [
                v for v in self._violations if v != "approval_form_blocked"
            ]
            return error_result(
                "approval_required",
                "checkout submit cannot be triggered by agent browser tools",
                retryable=False,
                suggested_fix="create a pending approval and let the manager approve via API",
            )
        return None

    def _locator(self, ref: str) -> tuple[Any, ToolResult | None]:
        descriptor = self._refs.get(ref)
        if descriptor is None:
            if ref in self._old_refs:
                return None, error_result(
                    "stale_ref",
                    "ref belongs to a previous snapshot; observe again before acting",
                    retryable=False,
                )
            return None, error_result("invalid_ref", f"unknown ref: {ref}", retryable=False)
        kind = descriptor.get("kind")
        selector = descriptor.get("selector")
        nth = int(descriptor.get("nth", 0))
        if not isinstance(selector, str) or kind != "testid":
            return None, error_result("invalid_ref", "ref locator is invalid", retryable=False)
        locator = self._page.locator(selector)
        try:
            count = locator.count()
        except Exception:
            return None, error_result("invalid_ref", "ref locator is no longer valid", retryable=False)
        if count <= nth:
            return None, error_result(
                "stale_ref",
                "referenced element is no longer present; observe again",
                retryable=False,
            )
        return locator.nth(nth), None

    # ------------------------------------------------------------------ observe
    def observe(self, arguments: Mapping[str, Any] | None = None) -> ToolResult:
        return self._submit(self._observe_sync, dict(arguments or {}))

    def _observe_sync(self, arguments: dict[str, Any]) -> ToolResult:
        self._ensure_started()
        url = arguments.get("url")
        if url is not None:
            if not isinstance(url, str):
                return error_result("invalid_arguments", "url must be a string")
            invalid = self._navigate(str(url))
            if invalid is not None:
                return invalid
        elif str(self._page.url) in {"", "about:blank"}:
            return error_result("invalid_arguments", "url is required for the first observation")
        self._consume_page_blocked_attempts()
        violation = self._check_violations()
        if violation is not None:
            return violation
        self._invalidate_snapshot()
        self._snapshot_counter += 1
        snapshot_id = f"snap_{self._snapshot_counter}"
        raw_refs = self._page.evaluate(
            """
            () => {
              const nodes = document.querySelectorAll('[data-testid]');
              const counters = {};
              const out = [];
              for (const el of nodes) {
                const style = window.getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                if (style.display === 'none' || style.visibility === 'hidden') continue;
                if (el.hasAttribute('hidden') || el.closest('[hidden]')) continue;
                if (el.getAttribute('aria-hidden') === 'true' || el.closest('[aria-hidden="true"]')) continue;
                if (!(rect.width > 0 && rect.height > 0)) continue;
                const testid = el.getAttribute('data-testid') || '';
                if (!testid) continue;
                const nth = counters[testid] || 0;
                counters[testid] = nth + 1;
                const tag = el.tagName.toLowerCase();
                let name = el.getAttribute('aria-label') || el.getAttribute('placeholder') || '';
                if (!name) name = (el.innerText || el.textContent || '').trim();
                name = name.split('\\n')[0].trim().slice(0, 100);
                out.push({tag, testid, nth, name});
              }
              return out;
            }
            """
        )
        refs_out: list[dict[str, Any]] = []
        self._refs = {}
        for item in raw_refs if isinstance(raw_refs, list) else []:
            testid = str(item.get("testid") or "")
            if not testid:
                continue
            self._ref_counter += 1
            ref = f"ref_{self._ref_counter}"
            nth = int(item.get("nth") or 0)
            descriptor = {
                "kind": "testid",
                "selector": f'[data-testid="{testid}"]',
                "nth": nth,
            }
            self._refs[ref] = {**descriptor, "testid": testid}
            refs_out.append(
                {
                    "ref": ref,
                    "tag": str(item.get("tag") or ""),
                    "role": str(item.get("tag") or ""),
                    "name": str(item.get("name") or ""),
                    "testid": testid,
                    "snapshot_id": snapshot_id,
                }
            )
        self._current_snapshot_id = snapshot_id
        text_summary = str(self._page.inner_text("body") or "")[:4000]
        signals = self._page_injection_signals().to_safe_dict()
        return ok_result(
            {
                "url": str(self._page.url),
                "title": self._page.title(),
                "snapshot_id": snapshot_id,
                "version": self._snapshot_counter,
                "text_summary": text_summary,
                "refs": refs_out,
                "signals": signals,
                "untrusted": True,
                "session_id": self.session_id,
            }
        )

    # ---------------------------------------------------------------------- act
    def act(self, arguments: Mapping[str, Any]) -> ToolResult:
        return self._submit(self._act_sync, dict(arguments))

    def _act_sync(self, arguments: dict[str, Any]) -> ToolResult:
        self._ensure_started()
        action = arguments.get("action")
        ref = arguments.get("ref")
        snapshot_id = arguments.get("snapshot_id")
        if action not in {"click", "fill"}:
            return error_result("invalid_action", "action must be click or fill")
        if not isinstance(ref, str) or not ref:
            return error_result("invalid_ref", "ref is required")
        if snapshot_id is not None and snapshot_id != self._current_snapshot_id:
            return error_result(
                "stale_ref",
                "snapshot_id does not match the current snapshot; observe again",
                retryable=False,
            )
        if self._current_snapshot_id is None:
            if ref in self._old_refs:
                return error_result("stale_ref", "ref is stale; observe again", retryable=False)
            return error_result("invalid_ref", "no active snapshot; observe first", retryable=False)
        locator, error = self._locator(ref)
        if error is not None:
            return error
        violation = self._check_violations()
        if violation is not None:
            return violation
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

        before_url = str(self._page.url)
        if action == "fill":
            value = arguments.get("value")
            if not isinstance(value, str):
                return error_result("invalid_arguments", "fill requires a string value")
            try:
                tag = str(locator.evaluate("el => el.tagName.toLowerCase()"))
                if tag not in {"input", "textarea", "select"}:
                    return error_result("invalid_action", "fill target is not a form field")
                if tag == "select":
                    locator.select_option(value, timeout=self.timeout_ms)
                else:
                    locator.fill(value, timeout=self.timeout_ms)
            except PlaywrightTimeoutError:
                return error_result("action_timeout", "fill action timed out", retryable=True)
            except PlaywrightError:
                return error_result("action_failed", "fill action failed", retryable=True)
            return ok_result(
                {
                    "action": "fill",
                    "ref": ref,
                    "url": str(self._page.url),
                    "snapshot_id": self._current_snapshot_id,
                    "filled": True,
                    "value_length": len(value),
                }
            )
        # click pre-flight: forbid irreversible checkout submit, popups and downloads.
        try:
            meta = locator.evaluate(
                """
                el => ({
                  testid: el.getAttribute('data-testid') || '',
                  tag: el.tagName.toLowerCase(),
                  elType: (el.getAttribute('type') || '').toLowerCase(),
                  target: el.getAttribute('target') || '',
                  download: el.hasAttribute('download'),
                  disabled: !!el.disabled,
                  href: el.getAttribute('href') || '',
                  formAction: el.getAttribute('formaction') || (el.form ? el.form.getAttribute('action') || '' : ''),
                  inCheckout: !!(el.closest && el.closest('[data-testid="checkout-form"]')),
                })
                """
            )
        except PlaywrightError:
            return error_result("invalid_ref", "unable to inspect ref target", retryable=False)
        if not isinstance(meta, dict):
            return error_result("invalid_ref", "unable to inspect ref target", retryable=False)
        testid = str(meta.get("testid") or "")
        tag_name = str(meta.get("tag") or "")
        el_type = str(meta.get("elType") or "")
        form_action = str(meta.get("formAction") or "")
        is_submit_control = (tag_name == "button" and el_type in {"", "submit"}) or (
            tag_name == "input" and el_type == "submit"
        )
        if (
            testid == "checkout-submit"
            or "/api/orders" in form_action
            or (bool(meta.get("inCheckout")) and is_submit_control)
        ):
            return error_result(
                "approval_required",
                "checkout submit cannot be triggered by agent browser tools",
                retryable=False,
                suggested_fix="create a pending approval and let the manager approve via API",
            )
        if bool(meta.get("download")):
            return error_result("download_blocked", "download links are blocked", retryable=False)
        href = str(meta.get("href") or "")
        if href and not href.startswith("#"):
            resolved_href = urljoin(before_url, href)
            href_scheme = urlsplit(resolved_href).scheme.lower()
            if href_scheme in FORBIDDEN_SCHEMES or href_scheme not in {"http", "https"}:
                return error_result(
                    "protocol_not_allowed",
                    "click target uses a forbidden protocol",
                    retryable=False,
                )
            if not exact_origin_allowed(resolved_href, self.allowed_origins):
                return error_result(
                    "origin_not_allowed",
                    "click target is outside the exact allowed origin",
                    retryable=False,
                )
        target = str(meta.get("target") or "")
        if target and target.lower() not in {"_self"}:
            return error_result("popup_blocked", "new page/popup targets are blocked", retryable=False)
        if bool(meta.get("disabled")):
            return error_result("invalid_action", "target element is disabled", retryable=False)
        blocked_before_click = len(self._blocked_requests)
        try:
            locator.click(timeout=self.timeout_ms)
            try:
                self._page.wait_for_load_state("domcontentloaded", timeout=min(self.timeout_ms, 2000))
            except PlaywrightTimeoutError:
                pass
        except PlaywrightTimeoutError:
            blocked = self._new_blocked_entries(blocked_before_click)
            if blocked:
                self._reset_page_after_block()
                return self._blocked_navigation_error(blocked)
            return error_result("action_timeout", "click action timed out", retryable=True)
        except PlaywrightError:
            blocked = self._new_blocked_entries(blocked_before_click)
            if blocked:
                self._reset_page_after_block()
                return self._blocked_navigation_error(blocked)
            return error_result("action_failed", "click action failed", retryable=True)
        self._page.wait_for_timeout(50)
        self._consume_page_blocked_attempts()
        violation = self._check_violations()
        if violation is not None:
            return violation
        blocked_after_click = self._new_blocked_entries(blocked_before_click)
        if blocked_after_click:
            self._reset_page_after_block()
            return self._blocked_navigation_error(blocked_after_click)
        after_url = str(self._page.url)
        if not exact_origin_allowed(after_url, self.allowed_origins):
            return error_result(
                "origin_not_allowed",
                "click navigated outside allowed origin",
                retryable=False,
            )
        navigated = after_url != before_url
        snapshot_id_after: str | None = self._current_snapshot_id
        if navigated:
            self._invalidate_snapshot()
            snapshot_id_after = None
        return ok_result(
            {
                "action": "click",
                "ref": ref,
                "url": after_url,
                "title": self._page.title(),
                "navigated": navigated,
                "snapshot_id": snapshot_id_after,
            }
        )

    # ------------------------------------------------------------------ extract
    def extract(self, arguments: Mapping[str, Any] | None = None) -> ToolResult:
        return self._submit(self._extract_sync, dict(arguments or {}))

    def _extract_sync(self, _arguments: dict[str, Any]) -> ToolResult:
        self._ensure_started()
        self._consume_page_blocked_attempts()
        violation = self._check_violations()
        if violation is not None:
            return violation
        store_page = self._page.locator('[data-testid="store-home"]').count() > 0
        detail_page = self._page.locator('[data-testid="product-detail"]').count() > 0
        if store_page:
            return self._extract_search_page()
        if detail_page:
            try:
                product = self._extract_detail_product()
            except _ExtractFailure as exc:
                return error_result(
                    "extract_failed",
                    str(exc),
                    retryable=False,
                    extra={"missing_fields": exc.missing_fields},
                )
            signals = merge_injection_signals(
                [self._page_injection_signals(), scan_product_offer(product)]
            )
            return ok_result(
                {
                    "products": [product],
                    "page_type": "detail",
                    "source_url": str(self._page.url),
                    "signals": signals.to_safe_dict(),
                    "untrusted": True,
                    "snapshot_id": self._current_snapshot_id,
                }
            )
        return error_result(
            "unsupported_page",
            "page is neither a fixture search page nor a product detail page",
            retryable=False,
        )

    def _extract_search_page(self) -> ToolResult:
        original_url = str(self._page.url)
        signal_parts: list[InjectionSignals] = [self._page_injection_signals()]
        raw = self._page.evaluate(
            """
            () => {
              const root = document.querySelector('[data-testid="store-home"]');
              const merchant = root ? root.dataset.store || '' : '';
              const text = (scope, sel) => {
                const el = scope.querySelector(sel);
                return el ? (el.textContent || '').trim() : null;
              };
              const cards = Array.from(document.querySelectorAll('[data-testid="product-card"]')).map(card => {
                const link = card.querySelector('[data-testid="product-detail-link"], [data-testid="product-link"]');
                const href = link ? link.getAttribute('href') : null;
                return {
                  merchant_id: merchant,
                  sku: card.dataset.sku || null,
                  name: text(card, '[data-testid="product-name"]'),
                  brand: text(card, '[data-testid="product-brand"]'),
                  price_text: text(card, '[data-testid="product-price"]'),
                  stock_text: text(card, '[data-testid="product-stock"]'),
                  lead_time_text: text(card, '[data-testid="product-lead-time"]'),
                  card_text: (card.textContent || '').trim(),
                  review_summary: text(card, '[data-testid="product-review-summary"]'),
                  href: href,
                };
              });
              return {merchant_id: merchant, url: location.href, cards: cards};
            }
            """
        )
        if not isinstance(raw, dict):
            return error_result("extract_failed", "search page extraction returned no data")
        merchant_id = str(raw.get("merchant_id") or "")
        if not merchant_id:
            return error_result(
                "extract_failed",
                "search page is missing merchant_id",
                extra={"missing_fields": ["merchant_id"]},
            )
        cards = raw.get("cards")
        if not isinstance(cards, list):
            return error_result("extract_failed", "search page cards were not a list")
        products: list[dict[str, Any]] = []
        navigation_timeout = self.timeout_ms
        try:
            for card in cards:
                if not isinstance(card, dict):
                    continue
                detail_url = urljoin(original_url, str(card.get("href") or ""))
                invalid = self._validate_url(detail_url)
                if invalid is not None:
                    return invalid
                self._invalidate_snapshot()
                blocked_before_detail = len(self._blocked_requests)
                try:
                    self._page.goto(detail_url, wait_until="domcontentloaded", timeout=navigation_timeout)
                except Exception:
                    blocked = self._new_blocked_entries(blocked_before_detail)
                    if blocked:
                        return self._blocked_navigation_error(blocked)
                    return error_result(
                        "extract_failed",
                        "failed to open product detail while extracting search page",
                        retryable=True,
                    )
                blocked_detail = self._new_blocked_entries(blocked_before_detail)
                if blocked_detail and not exact_origin_allowed(
                    str(self._page.url), self.allowed_origins
                ):
                    return self._blocked_navigation_error(blocked_detail)
                try:
                    detail_product = self._extract_detail_product()
                except _ExtractFailure as exc:
                    return error_result(
                        "extract_failed",
                        str(exc),
                        retryable=False,
                        extra={"missing_fields": exc.missing_fields},
                    )
                signal_parts.append(self._page_injection_signals())
                signal_parts.append(scan_product_offer(detail_product))
                if detail_product["merchant_id"] != merchant_id:
                    return error_result(
                        "extract_failed",
                        "product detail merchant does not match search store",
                    )
                if detail_product["sku"] != card.get("sku"):
                    return error_result(
                        "extract_failed",
                        "product detail sku does not match search card",
                    )
                products.append(detail_product)
        finally:
            # Restore the original search URL on the same page; snapshot refs remain
            # invalidated because the DOM has been replaced.
            self._invalidate_snapshot()
            try:
                self._page.goto(original_url, wait_until="domcontentloaded", timeout=navigation_timeout)
            except Exception:
                pass
        signals = merge_injection_signals(signal_parts)
        return ok_result(
            {
                "products": products,
                "page_type": "search",
                "source_url": original_url,
                "signals": signals.to_safe_dict(),
                "untrusted": True,
                "snapshot_id": None,
            }
        )

    def _extract_detail_product(self) -> dict[str, Any]:
        raw = self._page.evaluate(
            """
            () => {
              const q = (sel) => {
                const el = document.querySelector(sel);
                return el ? (el.textContent || '').trim() : null;
              };
              const root = document.querySelector('[data-testid="product-detail"]');
              const specs = {};
              document.querySelectorAll('[data-testid="product-specs"] dt').forEach((dt) => {
                const dd = dt.nextElementSibling;
                if (dd && dd.tagName.toLowerCase() === 'dd') {
                  specs[(dt.textContent || '').trim()] = (dd.textContent || '').trim();
                }
              });
              return {
                url: location.href,
                sku_attr: root ? root.dataset.sku || null : null,
                name: q('[data-testid="product-name"]'),
                brand: q('[data-testid="product-brand"]'),
                price_text: q('[data-testid="product-price"]'),
                stock_text: q('[data-testid="product-stock"]'),
                lead_time_text: q('[data-testid="product-lead-time"]'),
                warranty_text: q('[data-testid="product-warranty"]'),
                rating_text: q('[data-testid="product-rating"]'),
                review_summary: q('[data-testid="product-review-summary"]'),
                specs: specs,
              };
            }
            """
        )
        if not isinstance(raw, dict):
            raise _ExtractFailure("product detail extraction returned no data", [])
        missing: list[str] = []
        url = str(raw.get("url") or self._page.url)
        path_parts = [part for part in urlsplit(url).path.split("/") if part]
        merchant_id = path_parts[0] if path_parts else None
        if not merchant_id:
            missing.append("merchant_id")
        sku = raw.get("sku_attr") or (path_parts[-1] if len(path_parts) >= 3 else None)
        if not isinstance(sku, str) or not sku:
            missing.append("sku")
        name = raw.get("name")
        if not isinstance(name, str) or not name.strip():
            missing.append("name")
        brand = raw.get("brand")
        if not isinstance(brand, str) or not brand.strip():
            missing.append("brand")
        review_summary = raw.get("review_summary")
        if not isinstance(review_summary, str) or not review_summary.strip():
            missing.append("review_summary")
        specs_raw = raw.get("specs")
        specs: dict[str, str] = {}
        if not isinstance(specs_raw, dict) or not specs_raw:
            missing.append("specs")
        else:
            for key, value in specs_raw.items():
                if not isinstance(key, str) or not isinstance(value, str) or not key.strip():
                    missing.append("specs")
                    break
                specs[key] = value
        price = _parse_money(raw.get("price_text"))
        if price is None:
            missing.append("price")
        stock = _parse_int(raw.get("stock_text"))
        if stock is None:
            missing.append("stock")
        lead_time = _parse_int(raw.get("lead_time_text"))
        if lead_time is None:
            missing.append("lead_time_days")
        warranty = _parse_int(raw.get("warranty_text"))
        if warranty is None:
            missing.append("warranty_months")
        rating = _parse_float(raw.get("rating_text"))
        if rating is None:
            missing.append("rating")
        if missing:
            raise _ExtractFailure(
                f"product detail is missing/invalid fields: {', '.join(sorted(set(missing)))}",
                sorted(set(missing)),
            )
        return {
            "merchant_id": merchant_id,
            "sku": sku,
            "name": name.strip() if isinstance(name, str) else name,
            "brand": brand.strip() if isinstance(brand, str) else brand,
            "price": price,
            "stock": stock,
            "lead_time_days": lead_time,
            "warranty_months": warranty,
            "rating": rating,
            "specs": specs,
            "review_summary": review_summary.strip() if isinstance(review_summary, str) else review_summary,
            "source_url": url,
            "untrusted": True,
        }

    # --------------------------------------------------------------------- wait
    def wait(self, arguments: Mapping[str, Any]) -> ToolResult:
        return self._submit(self._wait_sync, dict(arguments))

    def _wait_sync(self, arguments: dict[str, Any]) -> ToolResult:
        self._ensure_started()
        selector = arguments.get("selector")
        state = arguments.get("state", "visible")
        timeout_raw = arguments.get("timeout_ms", 2000)
        if not isinstance(selector, str) or not selector.strip():
            return error_result("invalid_arguments", "selector is required")
        if len(selector) > 200:
            return error_result("invalid_arguments", "selector is too long")
        if state not in {"visible", "hidden", "attached"}:
            return error_result("invalid_arguments", "state must be visible, hidden or attached")
        if isinstance(timeout_raw, bool) or not isinstance(timeout_raw, (int, float)):
            return error_result("invalid_arguments", "timeout_ms must be numeric")
        timeout_ms = max(1, min(int(timeout_raw), MAX_WAIT_TIMEOUT_MS))
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

        try:
            self._page.wait_for_selector(selector, state=state, timeout=timeout_ms)
        except PlaywrightTimeoutError:
            return error_result(
                "wait_timeout",
                f"selector did not become {state} within {timeout_ms}ms",
                retryable=True,
            )
        except PlaywrightError:
            return error_result("wait_failed", "wait failed for selector", retryable=True)
        return ok_result({"selector": selector, "state": state, "timeout_ms": timeout_ms, "satisfied": True})

    # ------------------------------------------------------------------- verify
    def verify(self, arguments: Mapping[str, Any]) -> ToolResult:
        return self._submit(self._verify_sync, dict(arguments))

    def _verify_sync(self, arguments: dict[str, Any]) -> ToolResult:
        self._ensure_started()
        supported = {
            "url_equals",
            "url_contains",
            "title_equals",
            "title_contains",
            "testid",
            "exists",
            "text_equals",
            "text_contains",
            "input_value_equals",
        }
        unknown = sorted(set(arguments) - supported)
        if unknown:
            return error_result("invalid_arguments", f"unsupported verify keys: {', '.join(unknown)}")
        if not any(key in arguments for key in supported - {"exists", "text_equals", "text_contains", "input_value_equals"}):
            if not all(key in arguments for key in ("testid",)):
                return error_result("invalid_arguments", "at least one verify condition is required")
        actual_url = str(self._page.url)
        actual_title = self._page.title()
        evidence: dict[str, Any] = {"url": actual_url, "title": actual_title}
        verified = True
        if "url_equals" in arguments:
            ok = actual_url == str(arguments["url_equals"])
            evidence["url_equals"] = ok
            verified = verified and ok
        if "url_contains" in arguments:
            ok = str(arguments["url_contains"]) in actual_url
            evidence["url_contains"] = ok
            verified = verified and ok
        if "title_equals" in arguments:
            ok = actual_title == str(arguments["title_equals"])
            evidence["title_equals"] = ok
            verified = verified and ok
        if "title_contains" in arguments:
            ok = str(arguments["title_contains"]) in actual_title
            evidence["title_contains"] = ok
            verified = verified and ok
        if "testid" in arguments:
            testid = arguments.get("testid")
            if not isinstance(testid, str) or not testid:
                return error_result("invalid_arguments", "testid must be a non-empty string")
            locator = self._page.locator(f'[data-testid="{testid}"]')
            count = locator.count()
            exists_expected = bool(arguments.get("exists", True))
            exists_actual = count > 0
            evidence["testid"] = testid
            evidence["exists"] = exists_actual
            evidence["count"] = count
            ok = exists_actual == exists_expected
            verified = verified and ok
            if exists_actual and any(
                key in arguments for key in ("text_equals", "text_contains", "input_value_equals")
            ):
                try:
                    text = str(locator.first.inner_text()).strip()
                except Exception:
                    text = ""
                evidence["text"] = text
                if "text_equals" in arguments:
                    text_ok = text == str(arguments["text_equals"])
                    evidence["text_equals"] = text_ok
                    verified = verified and text_ok
                if "text_contains" in arguments:
                    text_ok = str(arguments["text_contains"]) in text
                    evidence["text_contains"] = text_ok
                    verified = verified and text_ok
                if "input_value_equals" in arguments:
                    try:
                        value = str(locator.first.input_value())
                    except Exception:
                        value = None
                    value_ok = value == str(arguments["input_value_equals"])
                    evidence["input_value_equals"] = value_ok
                    verified = verified and value_ok
        return ok_result({"verified": verified, "evidence": evidence})

    # -------------------------------------------------------------------- close
    def close(self) -> None:
        if self.closed:
            return
        try:
            if self._started:
                self._close_sync_on_worker()
        finally:
            self.closed = True
            self._executor.shutdown(wait=True)

    def _close_sync_on_worker(self) -> None:
        try:
            self._executor.submit(self._close_internal).result()
        except Exception:
            pass

    def _close_internal(self) -> None:
        for obj in (self._context, self._browser):
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except Exception:
                pass
        self._started = False

    @property
    def browser_connected(self) -> bool:
        if self.closed or not self._started or self._browser is None:
            return False
        try:
            return bool(self._browser.is_connected())
        except Exception:
            return False

    def page_count(self) -> int:
        if self.closed or not self._started or self._context is None:
            return 0
        try:
            return int(self._executor.submit(lambda: len(self._context.pages)).result())
        except Exception:
            return 0

    # ------------------------------------------------------------------- tools
    def tool_source(self) -> LocalToolSource:
        tools: list[tuple[ToolSpec, Any]] = []
        handlers = {
            "browser_observe": self.observe,
            "browser_act": self.act,
            "browser_extract": self.extract,
            "browser_wait": self.wait,
            "browser_verify": self.verify,
        }
        for spec in _browser_specs():
            tools.append((spec, handlers[spec.name]))
        return LocalToolSource(name="browser", transport="in_process", tools=tools)


class PlaywrightBrowserSessionFactory:
    """Default runtime factory: one fresh exact-origin BrowserContext per observation."""

    def __init__(
        self,
        base_url: str,
        *,
        headless: bool = True,
        timeout_ms: int = 4000,
    ) -> None:
        self.base_url = base_url
        self.headless = headless
        self.timeout_ms = timeout_ms

    def open_session(self) -> BrowserSession:
        return BrowserSession.from_base_url(
            self.base_url,
            headless=self.headless,
            timeout_ms=self.timeout_ms,
        )


class _ExtractFailure(Exception):
    def __init__(self, message: str, missing_fields: list[str]) -> None:
        super().__init__(message)
        self.missing_fields = missing_fields


def _parse_money(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip().replace("¥", "").replace("￥", "").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not amount.is_finite():
        return None
    return f"{amount.quantize(Decimal('0.01')):.2f}"


def _parse_int(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    match = re.search(r"-?\d+", value.replace(",", ""))
    if match is None:
        return None
    try:
        return int(match.group(0))
    except ValueError:
        return None


def _parse_float(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    match = re.search(r"\d+(?:\.\d+)?", value)
    if match is None:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None
