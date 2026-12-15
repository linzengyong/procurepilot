from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from fixture.models import AuditEvent, Order

ADMIN_HEADERS = {"X-Admin-Token": "test-admin-token-0001"}

DEFAULT_SHIPPING = {
    "recipient": "张三",
    "phone": "13800001234",
    "address": "上海市浦东新区合成路 100 号 1 栋 101 室",
}
DEFAULT_INVOICE = {"type": "personal", "title": "张三"}


def draft_body(
    *,
    merchant_id: str = "northshop",
    sku: str = "NS-A1",
    qty: int = 1,
    shipping: dict[str, Any] | None = None,
    invoice: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "merchant_id": merchant_id,
        "sku": sku,
        "qty": qty,
        "shipping": shipping or dict(DEFAULT_SHIPPING),
        "invoice": invoice or dict(DEFAULT_INVOICE),
    }


def create_draft(client: TestClient, **overrides: Any) -> dict[str, Any]:
    response = client.post("/api/drafts", json=draft_body(**overrides))
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def issue_token(
    client: TestClient,
    draft_id: str,
    *,
    run_id: str = "run-test-1",
    approver_id: str = "sup-demo",
    action: str = "submit_order",
    expires_in_seconds: int = 300,
) -> dict[str, Any]:
    response = client.post(
        "/_dev/approval-token",
        json={
            "draft_id": draft_id,
            "run_id": run_id,
            "approver_id": approver_id,
            "action": action,
            "expires_in_seconds": expires_in_seconds,
        },
    )
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def submit_body(
    draft: dict[str, Any],
    token: str | None,
    *,
    draft_id: str | None = None,
    quote_version: int | None = None,
    expected_total: Any = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "draft_id": draft_id if draft_id is not None else draft["draft_id"],
        "quote_version": quote_version if quote_version is not None else draft["quote_version"],
        "expected_total": expected_total if expected_total is not None else draft["expected_total"],
        "idempotency_key": (
            idempotency_key if idempotency_key is not None else draft["idempotency_key"]
        ),
    }
    if token is not None:
        body["approval_token"] = token
    return body


def submit_order(
    client: TestClient,
    draft: dict[str, Any],
    token: str | None,
    **overrides: Any,
) -> Any:
    return client.post("/api/orders", json=submit_body(draft, token, **overrides))


def set_chaos(
    client: TestClient,
    scenarios: list[str],
    *,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    response = client.post(
        "/_chaos",
        json={"scenarios": scenarios},
        headers=headers or ADMIN_HEADERS,
    )
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def order_count(app: FastAPI) -> int:
    with app.state.session_factory() as session:
        return int(session.scalar(select(func.count()).select_from(Order)) or 0)


def audit_count(app: FastAPI) -> int:
    with app.state.session_factory() as session:
        return int(session.scalar(select(func.count()).select_from(AuditEvent)) or 0)


def error_type(response: Any) -> str:
    body = response.json()
    return str(body["error"]["error_type"])
