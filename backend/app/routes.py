from concurrent.futures import Executor
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse, StreamingResponse

from backend.app.config import Settings
from backend.app.demo_auth import DemoUser, get_demo_user, require_role
from backend.app.errors import AppError
from backend.app.eval_summary import build_eval_summary
from backend.app.runtime_service import AgentRuntimeService
from backend.app.schemas import (
    AgentResumeRequest,
    AgentRunRequest,
    CreateRunRequest,
    PolicyQueryRequest,
    RejectRequest,
)
from backend.app.service import ProcurementService
from backend.app.sse import (
    parse_last_event_id,
    run_event_stream,
)
from backend.app.sse import run_exists as sse_run_exists
from backend.integrations.events import AutomationEventSink, emit_event_sync, make_event
from backend.model.embedding import EmbeddingError
from backend.rag.errors import RagError
from backend.rag.qa import PolicyQAError, PolicyQAService, map_rag_error_for_api


def create_router(
    service: ProcurementService,
    settings: Settings,
    runtime_service: AgentRuntimeService | None = None,
    event_sink: AutomationEventSink | None = None,
    policy_qa_service: PolicyQAService | None = None,
    run_executor: Executor | None = None,
) -> APIRouter:
    router = APIRouter()

    @router.get("/healthz")
    def healthz() -> JSONResponse:
        status_code, body = service.health()
        return JSONResponse(status_code=status_code, content=body)

    @router.post("/api/runs")
    def create_run(
        payload: CreateRunRequest,
        user: Annotated[DemoUser, Depends(require_role("employee"))],
    ) -> dict[str, Any]:
        service.enforce_rate_limit(
            "create_run", user.username, settings.rate_limit_create_run_max
        )
        return service.create_run(user=user, payload=payload)

    @router.post("/api/agent/runs")
    def create_agent_run(
        payload: AgentRunRequest,
        user: Annotated[DemoUser, Depends(require_role("employee"))],
    ) -> dict[str, Any]:
        if runtime_service is None:
            raise RuntimeError("agent runtime service is not configured")
        service.enforce_rate_limit(
            "agent_run", user.username, settings.rate_limit_create_run_max
        )
        return runtime_service.create_agent_run(user=user, payload=payload)

    @router.post("/api/agent/runs/async")
    def create_agent_run_async(
        payload: AgentRunRequest,
        user: Annotated[DemoUser, Depends(require_role("employee"))],
    ) -> JSONResponse:
        if runtime_service is None:
            raise RuntimeError("agent runtime service is not configured")
        if run_executor is None:
            raise RuntimeError("background run executor is not configured")
        service.enforce_rate_limit(
            "agent_run", user.username, settings.rate_limit_create_run_max
        )
        body = runtime_service.start_agent_run_async(
            user=user, payload=payload, executor=run_executor
        )
        return JSONResponse(status_code=202, content=body)

    @router.get("/api/runs/{run_id}/events")
    async def stream_run_events(
        run_id: str,
        _user: Annotated[DemoUser, Depends(get_demo_user)],
        last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
    ) -> StreamingResponse:
        parsed_last_event_id = parse_last_event_id(last_event_id)
        if not sse_run_exists(service.session_factory, run_id):
            raise AppError(
                404,
                "run_not_found",
                f"run {run_id} was not found",
                suggested_fix="check run_id",
            )
        stream = run_event_stream(
            session_factory=service.session_factory,
            run_id=run_id,
            last_event_id=parsed_last_event_id,
            poll_interval=settings.sse_poll_interval_seconds,
            heartbeat_interval=settings.sse_heartbeat_interval_seconds,
            max_stream_seconds=settings.sse_max_stream_seconds,
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

    @router.post("/api/agent/runs/{run_id}/resume")
    def resume_agent_run(
        run_id: str,
        user: Annotated[DemoUser, Depends(require_role("employee"))],
        payload: AgentResumeRequest | None = None,
    ) -> dict[str, Any]:
        if runtime_service is None:
            raise RuntimeError("agent runtime service is not configured")
        service.enforce_rate_limit(
            "agent_resume", user.username, settings.rate_limit_create_run_max
        )
        return runtime_service.resume_agent_run(
            user=user, run_id=run_id, payload=payload
        )

    @router.post("/api/runs/{run_id}/reconfirm")
    def reconfirm_run(
        run_id: str,
        user: Annotated[DemoUser, Depends(require_role("employee"))],
    ) -> dict[str, Any]:
        service.enforce_rate_limit(
            "run_reconfirm", user.username, settings.rate_limit_create_run_max
        )
        return service.reconfirm_run(user=user, run_id=run_id)

    @router.get("/api/runs")
    def list_runs(
        _user: Annotated[DemoUser, Depends(get_demo_user)],
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> dict[str, Any]:
        return service.list_runs(limit=limit)

    @router.get("/api/runs/{run_id}")
    def get_run(
        run_id: str,
        _user: Annotated[DemoUser, Depends(get_demo_user)],
    ) -> dict[str, Any]:
        return service.get_run(run_id)

    @router.get("/api/approvals/{approval_id}")
    def get_approval(
        approval_id: str,
        _user: Annotated[DemoUser, Depends(get_demo_user)],
    ) -> dict[str, Any]:
        return service.get_approval(approval_id)

    @router.post("/api/approvals/{approval_id}/approve")
    def approve_approval(
        approval_id: str,
        user: Annotated[DemoUser, Depends(require_role("manager"))],
    ) -> dict[str, Any]:
        service.enforce_rate_limit(
            "approval", user.username, settings.rate_limit_approval_max
        )
        result = service.approve(user=user, approval_id=approval_id)
        order = result.get("order") if isinstance(result.get("order"), dict) else None
        payload: dict[str, Any] = {
            "approval_id": approval_id,
            "decision": result.get("approval_decision"),
            "task_state": result.get("task_state"),
            "run_status": result.get("run_status"),
            "stop_reason": result.get("stop_reason"),
            "replayed": bool(result.get("replayed", False)),
        }
        if order is not None and order.get("order_id") is not None:
            payload["order_id"] = order.get("order_id")
        try:
            emit_event_sync(
                event_sink,
                make_event("approval.resolved", run_id=result.get("run_id"), payload=payload),
            )
        except Exception:
            pass
        if result.get("task_state") in {"awaiting_payment", "completed"}:
            completed_payload: dict[str, Any] = {
                "approval_id": approval_id,
                "task_state": result.get("task_state"),
                "stop_reason": result.get("stop_reason"),
                "replayed": bool(result.get("replayed", False)),
            }
            if order is not None and order.get("order_id") is not None:
                completed_payload["order_id"] = order.get("order_id")
            try:
                emit_event_sync(
                    event_sink,
                    make_event(
                        "run.completed",
                        run_id=result.get("run_id"),
                        payload=completed_payload,
                    ),
                )
            except Exception:
                pass
        return result

    @router.post("/api/approvals/{approval_id}/reject")
    def reject_approval(
        approval_id: str,
        user: Annotated[DemoUser, Depends(require_role("manager"))],
        payload: RejectRequest | None = None,
    ) -> dict[str, Any]:
        service.enforce_rate_limit(
            "approval", user.username, settings.rate_limit_approval_max
        )
        reason = payload.reason if payload is not None else None
        result = service.reject(user=user, approval_id=approval_id, reason=reason)
        try:
            emit_event_sync(
                event_sink,
                make_event(
                    "approval.resolved",
                    run_id=result.get("run_id"),
                    payload={
                        "approval_id": approval_id,
                        "decision": result.get("approval_decision"),
                        "task_state": result.get("task_state"),
                        "run_status": result.get("run_status"),
                        "stop_reason": result.get("stop_reason"),
                        "replayed": bool(result.get("replayed", False)),
                    },
                ),
            )
        except Exception:
            pass
        return result

    @router.get("/api/audit/verify")
    def verify_audit(
        _user: Annotated[DemoUser, Depends(get_demo_user)],
    ) -> dict[str, Any]:
        return service.verify_audit()

    @router.get("/api/eval/summary")
    def eval_summary(
        _user: Annotated[DemoUser, Depends(get_demo_user)],
    ) -> JSONResponse:
        return JSONResponse(
            content=build_eval_summary(settings),
            headers={"Cache-Control": "no-store"},
        )

    @router.post("/api/rag/policy/query")
    def policy_query(
        payload: PolicyQueryRequest,
        user: Annotated[DemoUser, Depends(get_demo_user)],
    ) -> dict[str, Any]:
        if policy_qa_service is None:
            raise RuntimeError("policy QA service is not configured")
        service.enforce_rate_limit(
            "policy_query", user.username, settings.rate_limit_create_run_max
        )
        try:
            result = policy_qa_service.answer(
                payload.question,
                top_k=payload.top_k,
                actor=f"demo:{user.username}",
                request_id=f"rag_{uuid4().hex}",
            )
            return result.to_safe_dict()
        except PolicyQAError as exc:
            raise AppError(
                exc.status_code,
                exc.error_type,
                exc.message,
                retryable=exc.retryable,
                suggested_fix=exc.suggested_fix,
                extra=exc.extra,
            ) from None
        except (RagError, EmbeddingError) as exc:
            mapped = map_rag_error_for_api(exc)
            raise AppError(
                mapped.status_code,
                mapped.error_type,
                mapped.message,
                retryable=mapped.retryable,
                suggested_fix=mapped.suggested_fix,
                extra=mapped.extra,
            ) from None

    return router
