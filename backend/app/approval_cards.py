from __future__ import annotations

import json
from typing import Any

from backend.agent.approval_card import build_approval_card, merge_card_with_approval
from backend.agent.canonical import canonical_json, format_cents
from backend.app.models import Approval, Run


def approval_card_for(approval: Approval, run: Run | None = None) -> dict[str, Any]:
    """Return the persisted safe card merged with live decision fields.

    Legacy approval rows created before migration 0002 fall back to a safe card
    synthesized from the approval row and the run's draft summary.
    """
    stored: dict[str, Any] | None = None
    if approval.card_json:
        try:
            parsed = json.loads(approval.card_json)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            stored = parsed
    if stored is None:
        draft: dict[str, Any] | None = None
        if run is not None and run.result_json:
            try:
                result = json.loads(run.result_json)
            except json.JSONDecodeError:
                result = {}
            if isinstance(result, dict) and isinstance(result.get("draft"), dict):
                draft = result["draft"]
        legacy_draft: dict[str, Any] = {
            "merchant_id": (draft or {}).get("merchant_id"),
            "sku": (draft or {}).get("sku"),
            "qty": (draft or {}).get("qty"),
            "unit_price": (draft or {}).get("unit_price"),
            "shipping_fee": (draft or {}).get("shipping_fee", "0.00"),
            "expected_total": format_cents(approval.amount_cents),
            "currency": (draft or {}).get("currency", "CNY"),
            "quote_version": approval.quote_version,
            "payload_hash": approval.payload_hash,
            "idempotency_key": (draft or {}).get("idempotency_key"),
            "draft_id": (draft or {}).get("draft_id"),
        }
        stored = build_approval_card(
            approval_id=approval.approval_id,
            run_id=approval.run_id,
            action=approval.action,
            draft=legacy_draft,
            expires_at=approval.expires_at,
            created_at=approval.created_at,
            requested_by=None,
            status=approval.decision,
            decision=approval.decision,
        )
    return merge_card_with_approval(
        stored,
        status=approval.decision,
        approver_id=approval.approver_id,
        decided_at=approval.decided_at,
        reason=approval.reason,
        expires_at=approval.expires_at,
    )


def card_json_for(card: dict[str, Any]) -> str:
    return canonical_json(card)


def sync_card_decision(approval: Approval) -> None:
    """Keep the persisted card snapshot aligned with live approval decision fields."""
    if not approval.card_json:
        return
    try:
        parsed = json.loads(approval.card_json)
    except json.JSONDecodeError:
        return
    if not isinstance(parsed, dict):
        return
    parsed["status"] = approval.decision
    parsed["decision"] = approval.decision
    parsed["approver_id"] = approval.approver_id
    parsed["decided_at"] = approval.decided_at
    parsed["reason"] = approval.reason
    approval.card_json = canonical_json(parsed)
