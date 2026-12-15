from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.agent.state_machine import InvalidStateTransition
from backend.app.config import Settings
from backend.app.db import create_db_engine, create_session_factory
from backend.app.errors import AppError
from backend.app.fixture_client import FixtureClient, FixtureGateway
from backend.app.redis_client import RateLimiter, RedisRateLimiter
from backend.app.routes import create_router
from backend.app.service import ProcurementService

logger = logging.getLogger("procurepilot.backend")


def create_app(
    settings: Settings | None = None,
    *,
    rate_limiter: RateLimiter | None = None,
    fixture_client: FixtureGateway | None = None,
    clock: Callable[[], float] | None = None,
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
    service = ProcurementService(
        settings=app_settings,
        engine=engine,
        session_factory=session_factory,
        fixture_client=fixture,
        rate_limiter=limiter,
        clock=clock,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        app_settings.validate_runtime()
        try:
            yield
        finally:
            fixture.close()
            limiter.close()
            engine.dispose()

    app = FastAPI(
        title="ProcurePilot API",
        version="0.1.0",
        description=(
            "M1b1 backend core: state machine, headless approvals with one-time HMAC "
            "tokens, scripted procurement vertical slice, MySQL audit hash chain and "
            "Redis rate limiting."
        ),
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.service = service
    app.state.rate_limiter = limiter
    app.state.fixture_client = fixture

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

    app.include_router(create_router(service, app_settings))
    return app
