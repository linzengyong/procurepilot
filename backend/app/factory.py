from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from concurrent.futures import Executor, ThreadPoolExecutor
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
from backend.app.model_gateway import build_model_call_layer
from backend.app.redis_client import RateLimiter, RedisRateLimiter
from backend.app.routes import create_router
from backend.app.runtime_service import AgentRuntimeService
from backend.app.service import ProcurementService
from backend.gateway import ModelCallLayer, UsageLedger
from backend.integrations.events import (
    AutomationEventSink,
    build_event_sink,
)
from backend.model.embedding import EmbeddingProvider, build_embedding_provider
from backend.model.provider import ModelProvider
from backend.rag.metadata import RagMetadataStore
from backend.rag.qa import PolicyQAService
from backend.rag.vector_store import ChromaVectorStore, VectorStore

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
    embedding_provider: EmbeddingProvider | None = None,
    vector_store: VectorStore | None = None,
    model_call_layer: ModelCallLayer | None = None,
    usage_ledger: UsageLedger | None = None,
    policy_qa_service: PolicyQAService | None = None,
    run_executor: Executor | None = None,
    background_runner: Callable[[str, str, dict[str, Any]], Any] | None = None,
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
    owns_model_call_layer = model_call_layer is None
    if model_call_layer is not None:
        layer = model_call_layer
    else:
        layer = build_model_call_layer(
            app_settings,
            model_provider=model_provider,
            ledger=usage_ledger,
            engine=engine,
            session_factory=session_factory,
            clock=clock,
        )
    resolved_ledger: UsageLedger | None = usage_ledger or getattr(layer, "ledger", None)
    provider_for_state: Any = (
        model_provider
        if model_provider is not None
        else layer.provider_for_tier("fast")
    )
    if provider_for_state is None and model_provider is not None:
        provider_for_state = model_provider
    policy_store: VectorStore = (
        vector_store
        if vector_store is not None
        else ChromaVectorStore(
            mode=app_settings.chroma_mode,
            persist_dir=app_settings.chroma_persist_dir,
            host=app_settings.chroma_host,
            port=app_settings.chroma_port,
        )
    )
    owns_policy_qa_service = policy_qa_service is None
    if policy_qa_service is not None:
        policy_service = policy_qa_service
    else:
        embedding_factory = (
            None
            if embedding_provider is not None
            else (lambda: build_embedding_provider(app_settings))
        )
        policy_service = PolicyQAService(
            embedding_provider=embedding_provider,
            embedding_provider_factory=embedding_factory,
            vector_store=policy_store,
            metadata_store=RagMetadataStore(engine),
            model_call_layer=layer,
            rag_min_score=app_settings.rag_min_score,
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
        model_provider=provider_for_state,
        event_sink=sink,
        checkpointer=checkpointer_handle.saver,
        clock=clock,
        browser_session_factory=browser_session_factory,
        model_call_layer=layer,
        policy_qa_service=policy_service,
        background_runner=background_runner,
    )
    service.runtime_gate = runtime_service
    owns_run_executor = run_executor is None
    executor: Executor = (
        run_executor
        if run_executor is not None
        else ThreadPoolExecutor(
            max_workers=app_settings.async_run_max_workers,
            thread_name_prefix="procurepilot-run",
        )
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        app_settings.validate_runtime()
        try:
            yield
        finally:
            runtime_service.shutdown_background_jobs(timeout=2.0)
            shutdown_fn = getattr(executor, "shutdown", None)
            if callable(shutdown_fn):
                try:
                    shutdown_fn(wait=False, cancel_futures=True)
                except TypeError:
                    try:
                        shutdown_fn(wait=False)
                    except Exception:
                        pass
                except Exception:
                    pass
            fixture.close()
            limiter.close()
            checkpointer_handle.close()
            if owns_policy_qa_service:
                policy_service.close()
            if owns_model_call_layer:
                layer.close()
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
    app.state.model_provider = provider_for_state
    app.state.model_call_layer = layer
    app.state.usage_ledger = resolved_ledger
    app.state.policy_qa_service = policy_service
    app.state.embedding_provider = embedding_provider
    app.state.checkpointer_handle = checkpointer_handle
    app.state.run_executor = executor
    app.state.background_runner = background_runner
    app.state.owns_run_executor = owns_run_executor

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

    app.include_router(
        create_router(
            service,
            app_settings,
            runtime_service,
            sink,
            policy_service,
            run_executor=executor,
        )
    )
    return app
