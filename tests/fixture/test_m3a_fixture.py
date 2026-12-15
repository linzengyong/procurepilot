from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from fixture.models import Draft, DraftQuote, Product, UsedToken
from tests.fixture.helpers import (
    ADMIN_HEADERS,
    DEFAULT_INVOICE,
    DEFAULT_SHIPPING,
    create_draft,
    error_type,
    issue_token,
    order_count,
    set_chaos,
    submit_order,
)


def _count(app: FastAPI, model: Any) -> int:
    with app.state.session_factory() as session:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)


def _audit(app: FastAPI, **params: Any) -> list[dict[str, Any]]:
    with app.state.session_factory() as session:
        from fixture.audit import list_audit_events

        return list_audit_events(session, **params)


def _product(session: Any, merchant_id: str, sku: str) -> Product:
    product = session.scalars(
        select(Product).where(Product.merchant_id == merchant_id, Product.sku == sku)
    ).one()
    return product


def test_quote_version_chaos_bumps_version_once_without_price_or_order(
    client: TestClient, app: FastAPI
) -> None:
    set_chaos(client, ["quote_version_changed_after_approval"])
    draft = create_draft(client, sku="NS-A1")
    issued = issue_token(client, draft["draft_id"])

    rejected = submit_order(client, draft, issued["approval_token"])
    assert rejected.status_code == 409
    assert error_type(rejected) == "quote_version_mismatch"
    assert rejected.json()["error"]["current_quote_version"] == 2
    assert rejected.json()["error"]["current_expected_total"] == "3299.00"
    assert order_count(app) == 0
    assert _count(app, UsedToken) == 0

    refreshed = client.get(f"/api/drafts/{draft['draft_id']}").json()
    assert refreshed["quote_version"] == 2
    assert refreshed["expected_total"] == draft["expected_total"] == "3299.00"
    assert refreshed["unit_price"] == draft["unit_price"] == "3299.00"
    assert refreshed["payload_hash"] != draft["payload_hash"]
    assert refreshed["idempotency_key"] == draft["idempotency_key"]

    with app.state.session_factory() as session:
        quotes = session.scalars(
            select(DraftQuote).where(DraftQuote.draft_id == draft["draft_id"])
        ).all()
        assert [(quote.quote_version, quote.expected_total_cents) for quote in quotes] == [
            (1, 329900)
        ]

    # One-time: the chaos scenario is consumed on trigger.
    chaos = client.get("/_chaos", headers=ADMIN_HEADERS).json()
    assert chaos["scenarios"] == []
    assert chaos["active"] is False
    mismatches = _audit(app, event_type="quote_version_mismatch")
    assert len(mismatches) == 1
    assert mismatches[0]["details"]["reason"] == "quote_version_mismatch"
    assert mismatches[0]["details"]["current_quote_version"] == 2

    # Reconfirming creates a fresh draft, and submitting it no longer re-triggers chaos.
    reconfirmed = client.post(f"/api/drafts/{draft['draft_id']}/reconfirm")
    assert reconfirmed.status_code == 200, reconfirmed.text
    new_draft = reconfirmed.json()
    assert new_draft["draft_id"] != draft["draft_id"]
    assert new_draft["idempotency_key"] != draft["idempotency_key"]
    assert new_draft["payload_hash"] != refreshed["payload_hash"]
    assert new_draft["quote_version"] == 1
    assert new_draft["expected_total"] == "3299.00"
    new_token = issue_token(client, new_draft["draft_id"])
    accepted = submit_order(client, new_draft, new_token["approval_token"])
    assert accepted.status_code == 200, accepted.text
    assert order_count(app) == 1
    assert len(_audit(app, event_type="quote_version_mismatch")) == 1


def test_quote_version_chaos_not_triggered_by_binding_key_mismatch_or_replay(
    client: TestClient, app: FastAPI
) -> None:
    set_chaos(client, ["quote_version_changed_after_approval"])
    draft_a = create_draft(client, sku="NS-A1")
    draft_b = create_draft(
        client,
        sku="NS-A1",
        shipping={
            "recipient": "李四",
            "phone": "13900001234",
            "address": "北京市合成路 200 号",
        },
    )
    token_a = issue_token(client, draft_a["draft_id"])["approval_token"]
    token_b = issue_token(client, draft_b["draft_id"])["approval_token"]

    binding = submit_order(client, draft_b, token_a)
    assert binding.status_code == 403
    assert error_type(binding) == "approval_token_binding_mismatch"
    wrong_key = submit_order(
        client, draft_b, token_b, idempotency_key="ord_not_the_draft_key"
    )
    assert wrong_key.status_code == 409
    assert error_type(wrong_key) == "idempotency_key_mismatch"
    assert order_count(app) == 0
    assert _count(app, UsedToken) == 0
    assert len(_audit(app, event_type="quote_version_mismatch")) == 0
    refreshed_b = client.get(f"/api/drafts/{draft_b['draft_id']}").json()
    assert refreshed_b["quote_version"] == 1
    assert client.get("/_chaos", headers=ADMIN_HEADERS).json()["scenarios"] == [
        "quote_version_changed_after_approval"
    ]

    # Valid submit consumes the one-time chaos and fails with quote_version_mismatch.
    valid = submit_order(client, draft_b, token_b)
    assert valid.status_code == 409
    assert error_type(valid) == "quote_version_mismatch"
    assert order_count(app) == 0
    assert len(_audit(app, event_type="quote_version_mismatch")) == 1
    assert client.get("/_chaos", headers=ADMIN_HEADERS).json()["scenarios"] == []

    # Replay of an existing order must not mutate the draft or consume chaos.
    order_draft = create_draft(client, sku="NS-L5")
    order_token = issue_token(client, order_draft["draft_id"])["approval_token"]
    first = submit_order(client, order_draft, order_token)
    assert first.status_code == 200, first.text
    set_chaos(client, ["quote_version_changed_after_approval"])
    replay = submit_order(client, order_draft, order_token)
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert order_count(app) == 1
    refreshed_order_draft = client.get(
        f"/api/drafts/{order_draft['draft_id']}"
    ).json()
    assert refreshed_order_draft["quote_version"] == 1
    assert refreshed_order_draft["expected_total"] == "3499.00"
    assert client.get("/_chaos", headers=ADMIN_HEADERS).json()["scenarios"] == [
        "quote_version_changed_after_approval"
    ]
    assert len(_audit(app, event_type="quote_version_mismatch")) == 1


def test_reconfirm_draft_endpoint_creates_new_draft_with_current_price_no_order(
    client: TestClient, app: FastAPI
) -> None:
    old = create_draft(client, sku="NS-L5", shipping=dict(DEFAULT_SHIPPING), invoice=dict(DEFAULT_INVOICE))
    with app.state.session_factory() as session:
        product = _product(session, "northshop", "NS-L5")
        product.price_cents = 449900
        session.commit()

    response = client.post(f"/api/drafts/{old['draft_id']}/reconfirm")
    assert response.status_code == 200, response.text
    new = response.json()
    assert new["draft_id"] != old["draft_id"]
    assert new["idempotency_key"] != old["idempotency_key"]
    assert new["payload_hash"] != old["payload_hash"]
    assert new["quote_version"] == 1
    assert new["unit_price"] == "4499.00"
    assert new["expected_total"] == "4499.00"
    assert new["merchant_id"] == old["merchant_id"]
    assert new["sku"] == old["sku"]
    assert new["qty"] == old["qty"]
    assert "shipping" not in new and "invoice" not in new
    assert order_count(app) == 0
    assert _count(app, UsedToken) == 0

    old_after = client.get(f"/api/drafts/{old['draft_id']}").json()
    assert old_after["quote_version"] == 1
    assert old_after["expected_total"] == "3499.00"
    assert old_after["payload_hash"] == old["payload_hash"]

    events = _audit(app, event_type="draft_reconfirmed")
    assert len(events) == 1
    details = events[0]["details"]
    assert details["draft_id"] == new["draft_id"]
    assert details["merchant_id"] == "northshop"
    assert details["sku"] == "NS-L5"
    assert details["qty"] == 1
    assert details["expected_total"] == "4499.00"
    assert details["shipping"]["recipient"] == "张*"
    assert details["shipping"]["phone"] == "138****1234"
    assert details["invoice"]["title"] == "张*"
    audit_text = json.dumps(events, ensure_ascii=False)
    assert DEFAULT_SHIPPING["phone"] not in audit_text
    assert DEFAULT_SHIPPING["address"] not in audit_text
    assert DEFAULT_SHIPPING["recipient"] not in audit_text
    assert "approval_token" not in audit_text
    assert client.get("/api/audit/verify").json()["valid"] is True

    missing = client.post("/api/drafts/draft_missing/reconfirm")
    assert missing.status_code == 404
    assert error_type(missing) == "draft_not_found"

    with app.state.session_factory() as session:
        product = _product(session, "northshop", "NS-L5")
        product.stock = 0
        session.commit()
    out_of_stock = client.post(f"/api/drafts/{old['draft_id']}/reconfirm")
    assert out_of_stock.status_code == 409
    assert error_type(out_of_stock) == "out_of_stock"
    assert len(_audit(app, event_type="draft_reconfirmed")) == 1
    assert _count(app, Draft) == 2
    assert order_count(app) == 0
