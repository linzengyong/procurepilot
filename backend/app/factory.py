from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.agent.checkpoint import CheckpointerHandle, create_checkpointer
from backend.agent.runtime import BrowserSessionFactory
from backend.agent.state_machine import InvalidStateTransition
from backend.app.config import Settings
from backend.app.db import create_db_engine, create_session_factory
from backend.app.errors import AppError
from backend.app.fixture_client import FixtureClient, FixtureGateway
from backend.app.redis_client import RateLimiter, RedisRateLimiter
from backend.app.routes import create_router
from backend.app.runtime_service import AgentRuntimeService
from backend.app.service import ProcurementService
from backend.integrations.events import (
    AutomationEventSink,
    build_event_sink,
)
from backend.model.provider import DeepSeekProvider, ModelProvider

logger = logging.getLogger("procurepilot.backend")


def create_app(
    settings: Settings | None = None,
    *,
    rate_limiter: RateLimiter | None = None,
    fixture_client: FixtureGateway | None = None,
    clock: Callable[[], float] | None = None,
    model_provider: ModelProvider | None = None,
    checkpointer: Any | None = None,
    event_sink: AutomationEventSink | None = None,
    browser_session_factory: BrowserSessionFactory | None = None,
) -> FastAPI:
    app_settings = settings or Settings()
    app_settings.validate_runtime()
    engine = create_db_engine(app_settings.resolved_database_url())
    session_factory = create_session_factory(engine)
    limiter: RateLimiter = (
        rate_limiter
        if rate_limiter is not None
        else RedisRateLimiter(
            app_settings.redis_url,
            window_seconds=app_settings.rate_limit_window_seconds,
        )
    )
    fixture: FixtureGateway = (
        fixture_client
        if fixture_client is not None
        else FixtureClient(
            app_settings.fixture_base_url,
            admin_token=app_settings.fixture_admin_token,
            timeout=app_settings.fixture_timeout_seconds,
        )
    )
    if event_sink is not None:
        sink: AutomationEventSink = event_sink
    else:
        sink = build_event_sink(
            app_settings.automation_event_sink, app_settings.automation_event_log
        )
    owns_model_provider = model_provider is None
    provider: ModelProvider = (
        model_provider
        if model_provider is not None
        else DeepSeekProvider(
            api_key=app_settings.deepseek_api_key,
            base_url=app_settings.deepseek_base_url,
            model=app_settings.deepseek_model,
            thinking=app_settings.deepseek_thinking,
            timeout_seconds=app_settings.deepseek_timeout_seconds,
            max_retries=app_settings.deepseek_max_retries,
            input_price_cny_per_million=app_settings.deepseek_input_price_cny_per_million,
            output_price_cny_per_million=app_settings.deepseek_output_price_cny_per_million,
        )
    )
    checkpointer_handle: CheckpointerHandle = (
        CheckpointerHandle(saver=checkpointer, kind="injected")
        if checkpointer is not None
        else create_checkpointer(app_settings.resolved_database_url())
    )
    service = ProcurementService(
        settings=app_settings,
        engine=engine,
        session_factory=session_factory,
        fixture_client=fixture,
        rate_limiter=limiter,
        clock=clock,
    )
    runtime_service = AgentRuntimeService(
        settings=app_settings,
        engine=engine,
        session_factory=session_factory,
        fixture_client=fixture,
        model_provider=provider,
        event_sink=sink,
        checkpointer=checkpointer_handle.saver,
        clock=clock,
        browser_session_factory=browser_session_factory,
    )
    service.runtime_gate = runtime_service

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        app_settings.validate_runtime()
        try:
            yield
        finally:
            fixture.close()
            limiter.close()
            checkpointer_handle.close()
            if owns_model_provider:
                close_provider = getattr(provider, "close", None)
                if callable(close_provider):
                    close_provider()
            engine.dispose()

    app = FastAPI(
        title="ProcurePilot API",
        version="0.2.0",
        description=(
            "M2a backend: bounded LangGraph procurement runtime with DeepSeek deepseek-flash, "
            "deterministic PolicyEngine, Playwright browser tools, MySQL checkpoints/budgets, "
            "M1 headless approvals/audit and extension seams (ToolSource/AutomationEventSink)."
        ),
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.service = service
    app.state.agent_runtime_service = runtime_service
    app.state.rate_limiter = limiter
    app.state.fixture_client = fixture
    app.state.event_sink = sink
    app.state.model_provider = provider
    app.state.checkpointer_handle = checkpointer_handle

    @app.exception_handler(AppError)
    async def _app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_body())

    @app.exception_handler(InvalidStateTransition)
    async def _state_error_handler(
        _request: Request, exc: InvalidStateTransition
    ) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    **exc.to_dict(),
                    "suggested_fix": "internal state guard rejected the operation",
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "error_type": "validation_error",
                    "message": "request validation failed",
                    "retryable": False,
                    "suggested_fix": "fix request fields according to /openapi.json",
                    "details": jsonable_encoder(exc.errors()),
                }
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error_handler(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "error_type": "http_error",
                    "message": str(exc.detail),
                    "retryable": False,
                    "suggested_fix": "check the HTTP method and path",
                }
            },
        )

    @app.exception_handler(Exception)
    async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "unhandled backend error",
            extra={"method": request.method, "path": request.url.path},
        )
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "error_type": "internal_error",
                    "message": "internal server error",
                    "retryable": False,
                    "suggested_fix": "check backend logs and retry later",
                }
            },
        )

    app.include_router(create_router(service, app_settings, runtime_service, sink))
    return app
