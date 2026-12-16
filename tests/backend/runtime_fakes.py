from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.factory import create_app
from backend.app.models import Base
from backend.app.redis_client import InMemoryRateLimiter
from backend.integrations.events import AutomationEventSink, NullEventSink
from backend.integrations.tools import (
    LocalToolSource,
    ToolResult,
    ToolSpec,
    error_result,
    ok_result,
)
from backend.model.fake import ScriptedModelProvider
from backend.model.provider import ModelProvider
from fixture.app import create_app as create_fixture_app
from fixture.config import Settings as FixtureSettings
from tests.backend.helpers import (
    FakeFixtureClient,
    make_backend_settings,
)

TEST_SHIPPING = {
    "recipient": "张三",
    "phone": "13800001234",
    "address": "上海市浦东新区合成路 100 号 1 栋 101 室",
}
TEST_INVOICE = {"type": "personal", "title": "张三"}

OFFERS_BY_STORE: dict[str, list[dict[str, Any]]] = {
    "northshop": [
        {
            "merchant_id": "northshop",
            "sku": "NS-A1",
            "name": "Aurora A1 5G 智能手机",
            "brand": "Aurora",
            "price": "3299.00",
            "stock": 30,
            "lead_time_days": 2,
            "warranty_months": 24,
            "rating": 4.7,
            "specs": {"屏幕": "6.6 英寸 120Hz OLED"},
            "review_summary": "续航稳定，主摄夜景表现好。",
            "source_url": "http://fixture.test/northshop/product/NS-A1",
        },
        {
            "merchant_id": "northshop",
            "sku": "NS-L5",
            "name": "Lumen L5 长续航手机",
            "brand": "Lumen",
            "price": "3499.00",
            "stock": 20,
            "lead_time_days": 2,
            "warranty_months": 24,
            "rating": 4.6,
            "specs": {"电池": "6000mAh"},
            "review_summary": "电池容量大。",
            "source_url": "http://fixture.test/northshop/product/NS-L5",
        },
        {
            "merchant_id": "northshop",
            "sku": "NS-F8",
            "name": "Aurora Fold X 折叠屏",
            "brand": "Aurora",
            "price": "3999.00",
            "stock": 0,
            "lead_time_days": 14,
            "warranty_months": 24,
            "rating": 4.5,
            "specs": {"屏幕": "7.6 英寸"},
            "review_summary": "当前缺货。",
            "source_url": "http://fixture.test/northshop/product/NS-F8",
        },
        {
            "merchant_id": "northshop",
            "sku": "NS-N2",
            "name": "Nova N2 轻薄手机",
            "brand": "Nova",
            "price": "3699.00",
            "stock": 18,
            "lead_time_days": 3,
            "warranty_months": 6,
            "rating": 4.4,
            "specs": {"屏幕": "6.5 英寸"},
            "review_summary": "保修较短。",
            "source_url": "http://fixture.test/northshop/product/NS-N2",
        },
        {
            "merchant_id": "northshop",
            "sku": "NS-O1",
            "name": "Orbit O1 入门手机",
            "brand": "Orbit",
            "price": "2699.00",
            "stock": 40,
            "lead_time_days": 1,
            "warranty_months": 12,
            "rating": 4.1,
            "specs": {"屏幕": "6.5 英寸"},
            "review_summary": "品牌不在白名单。",
            "source_url": "http://fixture.test/northshop/product/NS-O1",
        },
        {
            "merchant_id": "northshop",
            "sku": "NS-A2",
            "name": "Aurora A2 Ultra 影像旗舰",
            "brand": "Aurora",
            "price": "4599.00",
            "stock": 10,
            "lead_time_days": 5,
            "warranty_months": 24,
            "rating": 4.8,
            "specs": {"屏幕": "6.8 英寸"},
            "review_summary": "超出预算。",
            "source_url": "http://fixture.test/northshop/product/NS-A2",
        },
    ],
    "starmall": [
        {
            "merchant_id": "starmall",
            "sku": "SM-L7",
            "name": "Lumen L7 影像长续航手机",
            "brand": "Lumen",
            "price": "3899.00",
            "stock": 15,
            "lead_time_days": 2,
            "warranty_months": 24,
            "rating": 4.7,
            "specs": {"电池": "5800mAh"},
            "review_summary": "拍照与续航均衡。",
            "source_url": "http://fixture.test/starmall/product/SM-L7",
        },
        {
            "merchant_id": "starmall",
            "sku": "SM-A3",
            "name": "Aurora A3 旗舰手机",
            "brand": "Aurora",
            "price": "4199.00",
            "stock": 12,
            "lead_time_days": 3,
            "warranty_months": 24,
            "rating": 4.8,
            "specs": {"屏幕": "6.8 英寸"},
            "review_summary": "超预算。",
            "source_url": "http://fixture.test/starmall/product/SM-A3",
        },
        {
            "merchant_id": "starmall",
            "sku": "SM-N3",
            "name": "Nova N3 高刷手机",
            "brand": "Nova",
            "price": "3799.00",
            "stock": 20,
            "lead_time_days": 3,
            "warranty_months": 6,
            "rating": 4.5,
            "specs": {"屏幕": "6.6 英寸"},
            "review_summary": "保修较短。",
            "source_url": "http://fixture.test/starmall/product/SM-N3",
        },
    ],
}


def _browser_fake_specs() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="browser_observe",
            description="observe",
            input_schema={"type": "object"},
            reversibility="read_only",
            idempotent=True,
            source="browser",
            transport="in_process",
            permissions=["browser"],
        ),
        ToolSpec(
            name="browser_extract",
            description="extract",
            input_schema={"type": "object"},
            reversibility="read_only",
            idempotent=True,
            source="browser",
            transport="in_process",
            permissions=["browser"],
        ),
    ]


class FakeBrowserSession:
    def __init__(self, factory: FakeBrowserFactory, session_id: str) -> None:
        self.factory = factory
        self.session_id = session_id
        self.current_store = "northshop"
        self.current_url = ""
        self.observe_count = 0
        self.closed = False

    def tool_source(self) -> LocalToolSource:
        def observe(arguments: dict[str, Any]) -> ToolResult:
            self.factory.observe_calls += 1
            if self.factory.observe_errors:
                spec = self.factory.observe_errors.pop(0)
                return error_result(
                    str(spec.get("error_type") or "browser_error"),
                    str(spec.get("message") or "fake observe error"),
                    retryable=bool(spec.get("retryable", True)),
                    extra=spec.get("extra") or {},
                )
            url = str(arguments.get("url") or "")
            path = urlsplit(url).path
            store = path.strip("/").split("/")[0]
            if store not in OFFERS_BY_STORE:
                return error_result(
                    "origin_not_allowed",
                    "url outside allowed origins",
                    retryable=False,
                )
            self.current_store = store
            self.current_url = url
            self.observe_count += 1
            snapshot_id = f"snap_{self.session_id}_{self.observe_count}"
            observe_data: dict[str, Any] = {
                "url": url,
                "title": f"{store} search",
                "snapshot_id": snapshot_id,
                "version": self.observe_count,
                "text_summary": self.factory.observe_text or "untrusted page text",
                "refs": [],
                "untrusted": True,
                "session_id": self.session_id,
            }
            if self.factory.observe_signals is not None:
                observe_data["signals"] = dict(self.factory.observe_signals)
            return ok_result(observe_data)

        def extract(_arguments: dict[str, Any]) -> ToolResult:
            self.factory.extract_calls += 1
            if self.factory.extract_errors:
                spec = self.factory.extract_errors.pop(0)
                return error_result(
                    str(spec.get("error_type") or "extract_failed"),
                    str(spec.get("message") or "fake extract error"),
                    retryable=bool(spec.get("retryable", True)),
                )
            offers = [
                dict(offer) for offer in OFFERS_BY_STORE.get(self.current_store, [])
            ]
            return ok_result(
                {
                    "products": offers,
                    "page_type": "search",
                    "source_url": self.current_url,
                    "untrusted": True,
                    "snapshot_id": None,
                }
            )

        specs = {spec.name: spec for spec in _browser_fake_specs()}
        return LocalToolSource(
            name="browser",
            transport="in_process",
            tools=[
                (specs["browser_observe"], observe),
                (specs["browser_extract"], extract),
            ],
        )

    def close(self) -> None:
        self.closed = True


class FakeBrowserFactory:
    def __init__(self) -> None:
        self.sessions: list[FakeBrowserSession] = []
        self.observe_errors: list[dict[str, Any]] = []
        self.extract_errors: list[dict[str, Any]] = []
        self.observe_text: str | None = None
        self.observe_signals: dict[str, Any] | None = None
        self.observe_calls = 0
        self.extract_calls = 0

    def open_session(self) -> FakeBrowserSession:
        session = FakeBrowserSession(self, f"browser_fake_{len(self.sessions) + 1}")
        self.sessions.append(session)
        return session


@contextmanager
def runtime_backend(
    tmp_path: Path,
    *,
    model_provider: ModelProvider | None = None,
    browser_factory: FakeBrowserFactory | None = None,
    fixture_client: FakeFixtureClient | None = None,
    event_sink: AutomationEventSink | None = None,
    settings_overrides: dict[str, Any] | None = None,
    clock: Any | None = None,
    embedding_provider: Any | None = None,
    vector_store: Any | None = None,
    model_call_layer: Any | None = None,
    usage_ledger: Any | None = None,
    policy_qa_service: Any | None = None,
    run_executor: Any | None = None,
    background_runner: Any | None = None,
) -> Iterator[tuple[TestClient, FastAPI, FakeFixtureClient, FakeBrowserFactory, ScriptedModelProvider | ModelProvider]]:
    settings = make_backend_settings(tmp_path, deepseek_api_key="")
    if settings_overrides:
        settings = settings.model_copy(update=settings_overrides)
    provider: ModelProvider = model_provider or ScriptedModelProvider(
        [{"merchant_id": "northshop", "sku": "NS-A1", "qty": 1, "rationale": "policy compliant"}]
    )
    fixture = fixture_client or FakeFixtureClient(secret=settings.approval_signing_secret)
    factory = browser_factory or FakeBrowserFactory()
    extra_kwargs: dict[str, Any] = {}
    if embedding_provider is not None:
        extra_kwargs["embedding_provider"] = embedding_provider
    if vector_store is not None:
        extra_kwargs["vector_store"] = vector_store
    if model_call_layer is not None:
        extra_kwargs["model_call_layer"] = model_call_layer
    if usage_ledger is not None:
        extra_kwargs["usage_ledger"] = usage_ledger
    if policy_qa_service is not None:
        extra_kwargs["policy_qa_service"] = policy_qa_service
    if run_executor is not None:
        extra_kwargs["run_executor"] = run_executor
    if background_runner is not None:
        extra_kwargs["background_runner"] = background_runner
    app = create_app(
        settings,
        fixture_client=fixture,
        rate_limiter=InMemoryRateLimiter(window_seconds=settings.rate_limit_window_seconds),
        model_provider=provider,
        browser_session_factory=factory,
        event_sink=event_sink or NullEventSink(),
        clock=clock,
        **extra_kwargs,
    )
    Base.metadata.create_all(app.state.engine)
    with TestClient(app) as client:
        yield client, app, fixture, factory, provider


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


class FixtureHttpServer:
    def __init__(self, base_url: str, admin_headers: dict[str, str]) -> None:
        self.base_url = base_url
        self.admin_headers = admin_headers


def wait_healthz(base_url: str, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            response = httpx.get(f"{base_url}/healthz", timeout=1.0)
            if response.status_code == 200:
                return
        except httpx.HTTPError as exc:
            last_error = exc
        time.sleep(0.1)
    raise RuntimeError(f"server did not become healthy: {last_error}")


@contextmanager
def running_fixture_app(
    tmp_path: Path,
    *,
    approval_secret: str,
    admin_token: str,
    fixture_database_url: str | None = None,
) -> Iterator[FixtureHttpServer]:
    db_url = fixture_database_url or (
        f"sqlite:///{(tmp_path / 'fixture-runtime.db').as_posix()}"
    )
    fixture_app = create_fixture_app(
        FixtureSettings(
            fixture_database_url=db_url,
            fixture_approval_secret=approval_secret,
            fixture_dev_mode=False,
            fixture_admin_token=admin_token,
        )
    )
    port = free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            fixture_app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    try:
        wait_healthz(base_url)
        yield FixtureHttpServer(base_url, {"X-Admin-Token": admin_token})
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def make_make_offer(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    offer = dict(OFFERS_BY_STORE["northshop"][0])
    if overrides:
        offer.update(overrides)
    return offer


def scripted_sequence(*items: Any) -> ScriptedModelProvider:
    return ScriptedModelProvider(list(items))
