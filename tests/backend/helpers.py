from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.factory import create_app
from backend.app.fixture_client import FixtureErrorResponse, FixtureUnavailableError
from backend.app.models import Base
from backend.app.redis_client import InMemoryRateLimiter
from fixture.canonical import (
    build_order_payload,
    compute_payload_hash,
    decimal_to_cents,
    format_money,
)
from fixture.security import TokenError, verify_token

TEST_APPROVAL_KEY = "test-hmac-key-m1b1-0001"
TEST_ADMIN_TOKEN = "test-admin-token-m1b1-0001"

EMPLOYEE_HEADERS = {"X-Demo-User": "employee"}
MANAGER_HEADERS = {"X-Demo-User": "manager"}
FINANCE_HEADERS = {"X-Demo-User": "finance"}

TEST_SHIPPING = {
    "recipient": "张三",
    "phone": "13800001234",
    "address": "上海市浦东新区合成路 100 号 1 栋 101 室",
}
TEST_INVOICE = {"type": "personal", "title": "张三"}

PRODUCT_PRICES: dict[str, str] = {
    "NS-A1": "3299.00",
    "NS-L5": "3499.00",
    "SM-L7": "3899.00",
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def run_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "task": "给新同事采购一台 3000-4000 元的安卓手机",
        "merchant_id": "northshop",
        "sku": "NS-A1",
        "qty": 1,
        "shipping": dict(TEST_SHIPPING),
        "invoice": dict(TEST_INVOICE),
    }
    body.update(overrides)
    return body


def error_type(response: Any) -> str:
    value: str = response.json()["error"]["error_type"]
    return value


def make_backend_settings(tmp_path: Path, **overrides: Any) -> Settings:
    db_path = tmp_path / "backend-test.db"
    values: dict[str, Any] = {
        "app_env": "test",
        "database_url": f"sqlite:///{db_path.as_posix()}",
        "redis_url": "redis://localhost:6379/15",
        "fixture_base_url": "http://fixture.test",
        "fixture_admin_token": TEST_ADMIN_TOKEN,
        "fixture_timeout_seconds": 1.0,
        "approval_signing_secret": TEST_APPROVAL_KEY,
        "approval_timeout_seconds": 600,
        "rate_limit_window_seconds": 60,
        "rate_limit_create_run_max": 10000,
        "rate_limit_approval_max": 10000,
        "deepseek_api_key": "",
        "embedding_provider": "fake",
        "siliconflow_api_key": "",
        "dashscope_api_key": "",
        "chroma_mode": "persistent",
        "chroma_persist_dir": str(tmp_path / "chroma"),
        "automation_event_sink": "null",
        "automation_event_log": str(tmp_path / "automation-events.jsonl"),
    }
    values.update(overrides)
    return Settings(**values)


class FakeFixtureClient:
    """In-memory fixture stand-in; verifies backend tokens with fixture.security."""

    def __init__(self, *, secret: str, submit_mode: str = "normal") -> None:
        self.secret = secret
        self.submit_mode = submit_mode
        self.healthy = True
        self.reconcile_unavailable = False
        self.create_draft_error: Exception | None = None
        self.create_draft_error_queue: list[Exception] = []
        self.get_draft_error_queue: list[Exception] = []
        self.reconfirm_draft_error: Exception | None = None
        self.reconfirm_draft_error_queue: list[Exception] = []
        self.product_prices: dict[str, str] = dict(PRODUCT_PRICES)
        self.draft_overrides: dict[str, dict[str, Any]] = {}
        self.unexpected_before_create_error: Exception | None = None
        self.unexpected_after_create_error: Exception | None = None
        self.calls: list[str] = []
        self.drafts: dict[str, dict[str, Any]] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.order_ids_by_key: dict[str, str] = {}
        self.used_jtis: set[str] = set()
        self.last_token: str | None = None
        self._counter = 0

    def call_count(self, label: str) -> int:
        return sum(1 for call in self.calls if call == label)

    def healthz(self) -> bool:
        return self.healthy

    def create_draft(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append("POST /api/drafts")
        if self.create_draft_error_queue:
            raise self.create_draft_error_queue.pop(0)
        if self.create_draft_error is not None:
            raise self.create_draft_error
        return self._build_draft(payload)

    def _build_draft(self, payload: dict[str, Any]) -> dict[str, Any]:
        sku = str(payload["sku"])
        unit_price = self.product_prices.get(sku, "3299.00")
        unit_cents = decimal_to_cents(unit_price)
        qty = int(payload.get("qty", 1))
        expected_total = format_money(Decimal(unit_cents * qty) / Decimal(100))
        shipping = {
            "recipient": payload["shipping"]["recipient"],
            "phone": payload["shipping"]["phone"],
            "address": payload["shipping"]["address"],
            "method": payload["shipping"].get("method") or "standard",
        }
        invoice = {
            "type": payload["invoice"].get("type") or "personal",
            "title": payload["invoice"]["title"],
            "tax_id": payload["invoice"].get("tax_id") or "",
        }
        order_payload = build_order_payload(
            merchant_id=str(payload["merchant_id"]),
            sku=sku,
            qty=qty,
            unit_price_cents=unit_cents,
            quote_version=1,
            shipping=shipping,
            invoice=invoice,
            shipping_fee_cents=0,
        )
        payload_hash = compute_payload_hash(order_payload)
        self._counter += 1
        draft = {
            "draft_id": f"draft_fake_{self._counter}",
            "merchant_id": payload["merchant_id"],
            "sku": sku,
            "qty": qty,
            "unit_price": unit_price,
            "shipping_fee": "0.00",
            "expected_total": expected_total,
            "currency": "CNY",
            "quote_version": 1,
            "payload_hash": payload_hash,
            "idempotency_key": f"ord_fake_{self._counter}",
            "status": "open",
            "created_at": _now_iso(),
            "shipping": shipping,
            "invoice": invoice,
        }
        self.drafts[draft["draft_id"]] = draft
        return {
            key: value
            for key, value in draft.items()
            if key not in {"shipping", "invoice"}
        }

    def reconfirm_draft(self, draft_id: str) -> dict[str, Any]:
        self.calls.append("POST /api/drafts/{id}/reconfirm")
        if self.reconfirm_draft_error_queue:
            raise self.reconfirm_draft_error_queue.pop(0)
        if self.reconfirm_draft_error is not None:
            raise self.reconfirm_draft_error
        old = self.drafts.get(draft_id)
        if old is None:
            raise FixtureErrorResponse(404, "draft_not_found", "draft not found")
        payload = {
            "merchant_id": old["merchant_id"],
            "sku": old["sku"],
            "qty": old["qty"],
            "shipping": dict(old["shipping"]),
            "invoice": dict(old["invoice"]),
        }
        return self._build_draft(payload)

    def get_draft(self, draft_id: str) -> dict[str, Any]:
        self.calls.append("GET /api/drafts/{id}")
        if self.get_draft_error_queue:
            raise self.get_draft_error_queue.pop(0)
        draft = self.drafts.get(draft_id)
        if draft is None:
            raise FixtureErrorResponse(404, "draft_not_found", "draft not found")
        result = {
            key: value
            for key, value in draft.items()
            if key not in {"shipping", "invoice"}
        }
        result.update(self.draft_overrides.get(draft_id, {}))
        return result

    def create_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append("POST /api/orders")
        token = payload.get("approval_token")
        self.last_token = token if isinstance(token, str) else None
        if self.unexpected_before_create_error is not None:
            error = self.unexpected_before_create_error
            self.unexpected_before_create_error = None
            raise error
        try:
            claims = verify_token(token, self.secret)
        except TokenError as exc:
            raise FixtureErrorResponse(403, exc.error_type, exc.message) from exc
        draft = self.drafts.get(str(payload["draft_id"]))
        if draft is None:
            raise FixtureErrorResponse(404, "draft_not_found", "draft not found")
        if claims.quote_version != int(payload["quote_version"]):
            raise FixtureErrorResponse(
                403,
                "approval_token_binding_mismatch",
                "quote_version mismatch",
            )
        if claims.amount_cents() != decimal_to_cents(payload["expected_total"]):
            raise FixtureErrorResponse(
                403,
                "approval_token_binding_mismatch",
                "amount mismatch",
            )
        if claims.payload_hash != draft["payload_hash"]:
            raise FixtureErrorResponse(
                403,
                "approval_token_binding_mismatch",
                "payload_hash mismatch",
            )
        if claims.jti in self.used_jtis:
            existing = self.order_ids_by_key.get(draft["idempotency_key"])
            if existing is not None:
                return dict(self.orders[existing])
            raise FixtureErrorResponse(409, "approval_token_used", "token used")

        mode = self.submit_mode
        if mode == "token_error":
            raise FixtureErrorResponse(403, "invalid_approval_token", "simulated invalid token")
        if mode == "price_changed":
            raise FixtureErrorResponse(
                409,
                "price_changed",
                "current quote total differs from expected_total",
                extra={
                    "current_quote_version": 2,
                    "current_expected_total": "4499.00",
                },
            )
        if mode == "quote_version_mismatch":
            raise FixtureErrorResponse(
                409,
                "quote_version_mismatch",
                "quote_version mismatch",
                extra={
                    "current_quote_version": 2,
                    "current_expected_total": "4499.00",
                },
            )
        if mode == "timeout_not_found":
            raise FixtureErrorResponse(
                504,
                "submit_timeout_after_commit",
                "simulated timeout after commit",
            )
        if mode == "transport_unreachable":
            self.reconcile_unavailable = True
            raise FixtureUnavailableError("simulated transport timeout", timeout=True)

        existing_id = self.order_ids_by_key.get(draft["idempotency_key"])
        if existing_id is not None:
            return dict(self.orders[existing_id])
        order_id = f"order_fake_{len(self.orders) + 1}"
        order = {
            "order_id": order_id,
            "merchant_id": draft["merchant_id"],
            "sku": draft["sku"],
            "qty": draft["qty"],
            "status": "awaiting_payment",
            "quote_version": draft["quote_version"],
            "unit_price": draft["unit_price"],
            "expected_total": draft["expected_total"],
            "currency": "CNY",
            "payload_hash": draft["payload_hash"],
            "idempotency_key": draft["idempotency_key"],
            "draft_id": draft["draft_id"],
            "created_at": _now_iso(),
            "replayed": False,
            "duplicate_submit_simulated": False,
        }
        self.orders[order_id] = order
        self.order_ids_by_key[draft["idempotency_key"]] = order_id
        self.used_jtis.add(claims.jti)
        if self.unexpected_after_create_error is not None:
            error = self.unexpected_after_create_error
            self.unexpected_after_create_error = None
            raise error
        if mode == "timeout_found":
            raise FixtureErrorResponse(
                504,
                "submit_timeout_after_commit",
                "order committed but response timeout",
            )
        if mode == "transport_timeout_found":
            raise FixtureUnavailableError("simulated read timeout", timeout=True)
        if mode == "duplicate_submit":
            order = {**order, "duplicate_submit_simulated": True}
        return dict(order)

    def get_order(self, order_id: str) -> dict[str, Any]:
        self.calls.append("GET /api/orders/{id}")
        if self.reconcile_unavailable:
            raise FixtureUnavailableError("simulated fixture unavailable")
        order = self.orders.get(order_id)
        if order is None:
            raise FixtureErrorResponse(404, "order_not_found", "order not found")
        return {**order, "replayed": False, "duplicate_submit_simulated": False}

    def get_order_by_idempotency_key(
        self, idempotency_key: str, merchant_id: str | None = None
    ) -> dict[str, Any]:
        self.calls.append("GET /api/orders?idempotency_key")
        if self.reconcile_unavailable:
            raise FixtureUnavailableError("simulated fixture unavailable")
        order_id = self.order_ids_by_key.get(idempotency_key)
        if order_id is None:
            raise FixtureErrorResponse(404, "order_not_found", "order not found")
        order = self.orders[order_id]
        if merchant_id is not None and order["merchant_id"] != merchant_id:
            raise FixtureErrorResponse(404, "order_not_found", "order not found")
        return {**order, "replayed": False, "duplicate_submit_simulated": False}

    def close(self) -> None:
        return None


@contextmanager
def sqlite_backend(
    tmp_path: Path,
    *,
    fake: FakeFixtureClient | None = None,
    limiter: Any | None = None,
    raise_server_exceptions: bool = True,
    **overrides: Any,
) -> Iterator[tuple[TestClient, FastAPI, FakeFixtureClient]]:
    settings = make_backend_settings(tmp_path, **overrides)
    fake_client = fake or FakeFixtureClient(secret=settings.approval_signing_secret)
    rate_limiter = limiter or InMemoryRateLimiter(
        window_seconds=settings.rate_limit_window_seconds
    )
    app = create_app(
        settings,
        fixture_client=fake_client,
        rate_limiter=rate_limiter,
    )
    Base.metadata.create_all(app.state.engine)
    with TestClient(app, raise_server_exceptions=raise_server_exceptions) as client:
        yield client, app, fake_client
