from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, PlainTextResponse

from backend.agent.browser import BrowserSession
from tests.backend.helpers import TEST_ADMIN_TOKEN, TEST_APPROVAL_KEY
from tests.backend.runtime_fakes import free_port, running_fixture_app, wait_healthz

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def fixture_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    with running_fixture_app(
        tmp_path_factory.mktemp("browser-fixture"),
        approval_secret=TEST_APPROVAL_KEY,
        admin_token=TEST_ADMIN_TOKEN,
    ) as server:
        yield server


class BoundaryServer:
    def __init__(self, base_url: str, hits: dict[str, int]) -> None:
        self.base_url = base_url
        self.hits = hits


@pytest.fixture(scope="module")
def boundary_server() -> Iterator[BoundaryServer]:
    hits = {"side_effect": 0, "download": 0, "popup": 0}
    app = FastAPI()

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/side-effect")
    def side_effect() -> dict[str, str]:
        hits["side_effect"] += 1
        return {"status": "side effect"}

    @app.get("/download")
    def download() -> PlainTextResponse:
        hits["download"] += 1
        return PlainTextResponse("file")

    @app.get("/popup-side-effect")
    def popup_side_effect() -> dict[str, str]:
        hits["popup"] += 1
        return {"status": "popup effect"}

    @app.get("/", response_class=HTMLResponse)
    def home() -> str:
        return """<!doctype html><html><head><title>Boundary Test</title></head><body>
        <main data-testid="boundary-page">
          <h1 data-testid="boundary-title">Boundary Test Page</h1>
          <a data-testid="popup-link" href="/side-effect" target="_blank">popup</a>
          <a data-testid="download-link" href="/download" download>download</a>
          <button data-testid="js-popup" onclick="window.open('about:blank')">js popup</button>
          <a data-testid="external-link" href="http://example.com/">external</a>
        </main></body></html>"""

    port = free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    try:
        wait_healthz(base_url)
        yield BoundaryServer(base_url, hits)
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def _ref_by_testid(observe_data: dict[str, Any], testid: str, index: int = 0) -> str:
    matches = [ref for ref in observe_data["refs"] if ref["testid"] == testid]
    assert len(matches) > index, f"missing ref for {testid}: {observe_data['refs']}"
    ref: str = matches[index]["ref"]
    return ref


def test_browser_observe_and_extract_both_stores_search_pages(
    fixture_server: Any,
) -> None:
    session = BrowserSession.from_base_url(fixture_server.base_url, timeout_ms=4000)
    try:
        specs = asyncio.run(session.tool_source().list_tools())
        assert {spec.name for spec in specs} == {
            "browser_observe",
            "browser_act",
            "browser_extract",
            "browser_wait",
            "browser_verify",
        }
        try:
            for store in ("northshop", "starmall"):
                observe = session.observe({"url": f"{fixture_server.base_url}/{store}?q=手机"})
                assert observe.ok is True, observe.error
                data = observe.data
                assert data["url"].startswith(f"{fixture_server.base_url}/{store}")
                assert store == "northshop" and "NorthShop" in data["title"] or (
                    store == "starmall" and "StarMall" in data["title"]
                )
                assert data["snapshot_id"].startswith("snap_")
                assert data["untrusted"] is True
                testids = {ref["testid"] for ref in data["refs"]}
                assert {"search-input", "search-submit", "store-home"} <= testids
                extract = session.extract({})
                assert extract.ok is True, extract.error
                products = extract.data["products"]
                assert products
                assert extract.data["page_type"] == "search"
                for product in products:
                    for key in (
                        "merchant_id",
                        "sku",
                        "name",
                        "brand",
                        "price",
                        "stock",
                        "lead_time_days",
                        "warranty_months",
                        "rating",
                        "specs",
                        "review_summary",
                        "source_url",
                    ):
                        assert key in product, (product.get("sku"), key)
                    assert product["merchant_id"] == store
                    assert isinstance(product["price"], str)
                    assert "." in product["price"] and len(product["price"].split(".")[1]) == 2
                    assert isinstance(product["stock"], int)
                    assert isinstance(product["lead_time_days"], int)
                    assert isinstance(product["warranty_months"], int)
                    assert isinstance(product["rating"], float)
                    assert isinstance(product["specs"], dict) and product["specs"]
                    assert product["source_url"].startswith(
                        f"{fixture_server.base_url}/{store}/product/"
                    )
                    assert product["price"] == f"{float(product['price']):.2f}"
                skus = {product["sku"] for product in products}
                if store == "northshop":
                    assert {"NS-A1", "NS-L5"} <= skus
                else:
                    assert "SM-L7" in skus
        finally:
            session.close()
        assert session.closed is True
        assert session.browser_connected is False
        assert session.page_count() == 0
        closed_result = session.observe({"url": f"{fixture_server.base_url}/northshop"})
        assert closed_result.ok is False
        assert closed_result.error is not None
        assert closed_result.error["error_type"] == "browser_session_closed"
    finally:
        session.close()


def test_browser_act_fill_click_search_detail_and_blocks_checkout_submit(
    fixture_server: Any,
) -> None:
    session = BrowserSession.from_base_url(fixture_server.base_url, timeout_ms=4000)
    try:
        observe = session.observe({"url": f"{fixture_server.base_url}/northshop?q=手机"})
        assert observe.ok
        input_ref = _ref_by_testid(observe.data, "search-input")
        submit_ref = _ref_by_testid(observe.data, "search-submit")
        fill = session.act({"action": "fill", "ref": input_ref, "value": "Aurora"})
        assert fill.ok is True, fill.error
        assert fill.data["filled"] is True
        verification = session.verify(
            {"testid": "search-input", "input_value_equals": "Aurora"}
        )
        assert verification.ok and verification.data["verified"] is True
        click = session.act({"action": "click", "ref": submit_ref})
        assert click.ok is True, click.error
        assert click.data["navigated"] is True
        assert "q=Aurora" in click.data["url"]
        # Navigation invalidated the old snapshot.
        stale_after_nav = session.act({"action": "fill", "ref": input_ref, "value": "x"})
        assert stale_after_nav.ok is False
        assert stale_after_nav.error is not None
        assert stale_after_nav.error["error_type"] == "stale_ref"

        detail_observe = session.observe(
            {"url": f"{fixture_server.base_url}/northshop?q=手机"}
        )
        assert detail_observe.ok
        detail_ref = _ref_by_testid(detail_observe.data, "product-detail-link")
        detail_click = session.act({"action": "click", "ref": detail_ref})
        assert detail_click.ok is True, detail_click.error
        assert "/northshop/product/" in detail_click.data["url"]
        detail_verify = session.verify(
            {"testid": "product-detail", "exists": True, "title_contains": "NorthShop"}
        )
        assert detail_verify.ok and detail_verify.data["verified"] is True
        detail_extract = session.extract({})
        assert detail_extract.ok is True, detail_extract.error
        assert detail_extract.data["page_type"] == "detail"
        assert len(detail_extract.data["products"]) == 1
        product = detail_extract.data["products"][0]
        assert product["merchant_id"] == "northshop"
        assert product["specs"]

        checkout = session.observe(
            {"url": f"{fixture_server.base_url}/northshop/checkout?sku=NS-A1"}
        )
        assert checkout.ok
        checkout_submit_ref = _ref_by_testid(checkout.data, "checkout-submit")
        blocked = session.act({"action": "click", "ref": checkout_submit_ref})
        assert blocked.ok is False
        assert blocked.error is not None
        assert blocked.error["error_type"] == "approval_required"
        audit = httpx.get(
            f"{fixture_server.base_url}/api/audit",
            params={"event_type": "order_created"},
            timeout=5.0,
        )
        assert audit.status_code == 200
        assert audit.json()["count"] == 0
    finally:
        session.close()


def test_browser_act_stale_ref_and_unknown_origin_protocol_rejected(
    fixture_server: Any,
) -> None:
    session = BrowserSession.from_base_url(fixture_server.base_url, timeout_ms=4000)
    try:
        first = session.observe({"url": f"{fixture_server.base_url}/northshop?q=手机"})
        assert first.ok
        old_snapshot = first.data["snapshot_id"]
        old_ref = _ref_by_testid(first.data, "search-input")
        second = session.observe({"url": f"{fixture_server.base_url}/northshop?q=手机"})
        assert second.ok
        assert second.data["snapshot_id"] != old_snapshot
        stale = session.act({"action": "fill", "ref": old_ref, "value": "x"})
        assert stale.ok is False and stale.error is not None
        assert stale.error["error_type"] == "stale_ref"
        stale_snapshot = session.act(
            {
                "action": "fill",
                "ref": _ref_by_testid(second.data, "search-input"),
                "snapshot_id": old_snapshot,
                "value": "x",
            }
        )
        assert stale_snapshot.ok is False and stale_snapshot.error is not None
        assert stale_snapshot.error["error_type"] == "stale_ref"
        invalid = session.act({"action": "click", "ref": "ref_999999"})
        assert invalid.ok is False and invalid.error is not None
        assert invalid.error["error_type"] == "invalid_ref"
        invalid_action = session.act({"action": "evaluate", "ref": old_ref})
        assert invalid_action.ok is False and invalid_action.error is not None
        assert invalid_action.error["error_type"] == "invalid_action"

        for url, expected in (
            ("http://example.com/", "origin_not_allowed"),
            ("https://127.0.0.1/", "origin_not_allowed"),
            (fixture_server.base_url.replace("127.0.0.1", "localhost") + "/northshop", "origin_not_allowed"),
            ("file:///C:/Windows/win.ini", "protocol_not_allowed"),
            ("data:text/html,<h1>x</h1>", "protocol_not_allowed"),
            ("javascript:alert(1)", "protocol_not_allowed"),
        ):
            result = session.observe({"url": url})
            assert result.ok is False, url
            assert result.error is not None
            assert result.error["error_type"] == expected, (url, result.error)
    finally:
        session.close()


def test_browser_wait_verify_and_context_close_no_leak(fixture_server: Any) -> None:
    session = BrowserSession.from_base_url(fixture_server.base_url, timeout_ms=4000)
    try:
        observe = session.observe({"url": f"{fixture_server.base_url}/northshop?q=手机"})
        assert observe.ok
        assert session.page_count() == 1
        wait = session.wait(
            {"selector": '[data-testid="search-input"]', "state": "visible", "timeout_ms": 1000}
        )
        assert wait.ok is True, wait.error
        missing = session.wait(
            {"selector": '[data-testid="does-not-exist"]', "state": "visible", "timeout_ms": 150}
        )
        assert missing.ok is False and missing.error is not None
        assert missing.error["error_type"] == "wait_timeout"
        clamped = session.wait(
            {
                "selector": '[data-testid="search-input"]',
                "state": "attached",
                "timeout_ms": 999999,
            }
        )
        assert clamped.ok is True
        assert clamped.data["timeout_ms"] == 5000
        verify_ok = session.verify(
            {
                "url_contains": "/northshop?q=",
                "title_contains": "NorthShop",
                "testid": "result-count",
                "exists": True,
                "text_contains": "共",
            }
        )
        assert verify_ok.ok and verify_ok.data["verified"] is True
        assert verify_ok.data["evidence"]["url"].startswith(fixture_server.base_url)
        verify_missing = session.verify({"testid": "no-such-testid", "exists": False})
        assert verify_missing.ok and verify_missing.data["verified"] is True
        verify_false = session.verify({"title_contains": "Not Present"})
        assert verify_false.ok and verify_false.data["verified"] is False
        bad_verify = session.verify({"unknown_key": "x"})
        assert bad_verify.ok is False

        # delayed_element chaos: wait until JS reveals checkout-submit.
        reset = httpx.post(
            f"{fixture_server.base_url}/_admin/reset",
            headers={"X-Admin-Token": TEST_ADMIN_TOKEN},
            timeout=5.0,
        )
        assert reset.status_code == 200
        chaos = httpx.post(
            f"{fixture_server.base_url}/_chaos",
            headers={"X-Admin-Token": TEST_ADMIN_TOKEN},
            json={"scenarios": ["delayed_element"]},
            timeout=5.0,
        )
        assert chaos.status_code == 200
        try:
            checkout = session.observe(
                {"url": f"{fixture_server.base_url}/northshop/checkout?sku=NS-A1"}
            )
            assert checkout.ok
            revealed = session.wait(
                {
                    "selector": '[data-testid="checkout-submit"]',
                    "state": "visible",
                    "timeout_ms": 3000,
                }
            )
            assert revealed.ok is True, revealed.error
        finally:
            httpx.delete(
                f"{fixture_server.base_url}/_chaos",
                headers={"X-Admin-Token": TEST_ADMIN_TOKEN},
                timeout=5.0,
            )
    finally:
        session.close()
    assert session.closed is True
    assert session.page_count() == 0
    assert session.browser_connected is False

    replacement = BrowserSession.from_base_url(fixture_server.base_url, timeout_ms=4000)
    try:
        assert replacement.observe({"url": f"{fixture_server.base_url}/northshop"}).ok
        assert replacement.page_count() == 1
    finally:
        replacement.close()
    assert replacement.closed is True


def test_browser_blocks_popup_download_new_page_without_side_effects(
    boundary_server: BoundaryServer,
) -> None:
    boundary_server.hits.update({"side_effect": 0, "download": 0, "popup": 0})
    session = BrowserSession.from_base_url(boundary_server.base_url, timeout_ms=4000)
    try:
        observe = session.observe({"url": boundary_server.base_url + "/"})
        assert observe.ok, observe.error
        popup_ref = _ref_by_testid(observe.data, "popup-link")
        download_ref = _ref_by_testid(observe.data, "download-link")
        js_popup_ref = _ref_by_testid(observe.data, "js-popup")

        unsupported = session.extract({})
        assert unsupported.ok is False
        assert unsupported.error is not None
        assert unsupported.error["error_type"] == "unsupported_page"

        popup = session.act({"action": "click", "ref": popup_ref})
        assert popup.ok is False and popup.error is not None
        assert popup.error["error_type"] == "popup_blocked"
        assert boundary_server.hits["side_effect"] == 0

        download = session.act({"action": "click", "ref": download_ref})
        assert download.ok is False and download.error is not None
        assert download.error["error_type"] == "download_blocked"
        assert boundary_server.hits["download"] == 0

        js_popup = session.act({"action": "click", "ref": js_popup_ref})
        assert js_popup.ok is False and js_popup.error is not None
        assert js_popup.error["error_type"] == "popup_blocked"
        assert boundary_server.hits["popup"] == 0
        assert session.page_count() == 1

        # External navigation/link is refused by exact origin policy too.
        external_ref = _ref_by_testid(observe.data, "external-link")
        # Snapshot may still be valid because blocked clicks did not navigate.
        external = session.act({"action": "click", "ref": external_ref})
        assert external.ok is False
        assert boundary_server.hits["side_effect"] == 0
        assert session.page_count() == 1
    finally:
        session.close()
    assert session.closed is True
    assert session.page_count() == 0
