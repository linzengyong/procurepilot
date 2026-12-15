from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from backend.agent.canonical import format_money, normalize_money
from backend.agent.origins import normalize_origin

MERCHANT_NAMES: dict[str, str] = {
    "northshop": "NorthShop",
    "starmall": "StarMall",
}

SIDE_EFFECT_DESCRIPTION = (
    "Create one irreversible marketplace order via the Tool Gateway with a single-use "
    "bound approval token and server-side conditional submit; no automatic payment."
)
RETRY_POLICY = (
    "Use the same idempotency_key and read-only reconciliation after unknown outcomes; "
    "server conditional submit remains the final TOCTOU guard; never blind-retry."
)
EXPECTED_RESULT_DESCRIPTION = (
    "Create the order, verify it read-only by order_id/idempotency_key, and hand off in "
    "awaiting_payment (no automatic payment)."
)


def build_approval_card(
    *,
    approval_id: str,
    run_id: str,
    action: str,
    draft: Mapping[str, Any] | None,
    expires_at: int,
    created_at: str,
    requested_by: str | None,
    status: str = "pending",
    decision: str | None = None,
    approver_id: str | None = None,
    decided_at: str | None = None,
    reason: str | None = None,
    product_name: str | None = None,
    merchant_name: str | None = None,
    shipping_redacted: Mapping[str, Any] | None = None,
    invoice_redacted: Mapping[str, Any] | None = None,
    source_urls: Sequence[str] | None = None,
    observed_at: str | None = None,
    observation_hash: str | None = None,
    snapshot_versions: Mapping[str, Any] | None = None,
    summary: str | None = None,
    source_url: str | None = None,
) -> dict[str, Any]:
    draft_map: Mapping[str, Any] = draft if isinstance(draft, Mapping) else {}
    merchant_id = str(draft_map.get("merchant_id") or "")
    sku = str(draft_map.get("sku") or "")
    qty_raw = draft_map.get("qty")
    qty = int(qty_raw) if isinstance(qty_raw, int) and not isinstance(qty_raw, bool) else None
    unit_price = _money_or_none(draft_map.get("unit_price"))
    shipping_fee = _money_or_none(draft_map.get("shipping_fee", "0.00"))
    expected_total = _money_or_none(draft_map.get("expected_total"))
    currency = str(draft_map.get("currency") or "CNY")
    quote_raw = draft_map.get("quote_version")
    quote_version = (
        int(quote_raw)
        if isinstance(quote_raw, int) and not isinstance(quote_raw, bool)
        else None
    )
    sources = [str(item) for item in (source_urls or []) if isinstance(item, str) and item]
    primary_source = source_url or (sources[0] if sources else None)
    if primary_source and primary_source not in sources:
        sources.insert(0, primary_source)
    page_summary = {
        "source_urls": sources,
        "observed_at": observed_at,
        "observation_hash": observation_hash,
        "snapshot_versions": dict(snapshot_versions or {}),
        "untrusted": True,
        "summary": summary
        or (
            f"{product_name or sku} x {qty if qty is not None else '?'} at "
            f"{expected_total or '?'} {currency}"
        ),
    }
    side_effect = {
        "reversibility": "irreversible_write",
        "idempotent": True,
        "requires_approval": True,
        "description": SIDE_EFFECT_DESCRIPTION,
        "retry_policy": RETRY_POLICY,
    }
    expected_result = {
        "description": EXPECTED_RESULT_DESCRIPTION,
        "task_state": "awaiting_payment",
        "auto_payment": False,
    }
    decision_value = decision or status
    payload_hash = draft_map.get("payload_hash")
    idempotency_key = draft_map.get("idempotency_key")
    return {
        "approval_id": approval_id,
        "run_id": run_id,
        "action": action,
        "merchant_id": merchant_id or None,
        "merchant_name": merchant_name or MERCHANT_NAMES.get(merchant_id),
        "sku": sku or None,
        "product_name": product_name,
        "source_url": primary_source,
        "origin": normalize_origin(primary_source) if primary_source else None,
        "source_urls": sources,
        "draft_id": draft_map.get("draft_id"),
        "qty": qty,
        "unit_price": unit_price,
        "shipping_fee": shipping_fee,
        "expected_total": expected_total,
        "amount": expected_total,
        "currency": currency,
        "quote_version": quote_version,
        "payload_hash": str(payload_hash) if isinstance(payload_hash, str) else None,
        "idempotency_key": str(idempotency_key) if isinstance(idempotency_key, str) else None,
        "shipping": dict(shipping_redacted) if shipping_redacted is not None else None,
        "invoice": dict(invoice_redacted) if invoice_redacted is not None else None,
        # Flattened side-effect flags plus grouped object for consumers.
        "reversibility": side_effect["reversibility"],
        "idempotent": side_effect["idempotent"],
        "requires_approval": side_effect["requires_approval"],
        "side_effect": side_effect,
        "page_summary": page_summary,
        "observed_at": observed_at,
        "observation_hash": observation_hash,
        "snapshot_versions": page_summary["snapshot_versions"],
        "untrusted": True,
        "summary": page_summary["summary"],
        "expected_result": expected_result,
        "expires_at": int(expires_at),
        "created_at": created_at,
        "requested_by": requested_by,
        "status": status,
        "decision": decision_value,
        "approver_id": approver_id,
        "decided_at": decided_at,
        "reason": reason,
    }


def merge_card_with_approval(
    card: Mapping[str, Any],
    *,
    status: str,
    approver_id: str | None,
    decided_at: str | None,
    reason: str | None,
    expires_at: int | None = None,
) -> dict[str, Any]:
    merged = dict(card)
    merged["status"] = status
    merged["decision"] = status
    merged["approver_id"] = approver_id
    merged["decided_at"] = decided_at
    merged["reason"] = reason
    if expires_at is not None:
        merged["expires_at"] = int(expires_at)
    return merged


def _money_or_none(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return format_money(normalize_money(value))
    except (TypeError, ValueError):
        return None
