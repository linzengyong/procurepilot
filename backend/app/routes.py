from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from backend.app.config import Settings
from backend.app.demo_auth import DemoUser, get_demo_user, require_role
from backend.app.schemas import CreateRunRequest, RejectRequest
from backend.app.service import ProcurementService


def create_router(service: ProcurementService, settings: Settings) -> APIRouter:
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
        return service.approve(user=user, approval_id=approval_id)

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
        return service.reject(user=user, approval_id=approval_id, reason=reason)

    @router.get("/api/audit/verify")
    def verify_audit(
        _user: Annotated[DemoUser, Depends(get_demo_user)],
    ) -> dict[str, Any]:
        return service.verify_audit()

    return router
