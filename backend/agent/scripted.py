from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Any


class SubmitFailureAction(StrEnum):
    MARK_STALE = "mark_stale"
    RECONCILE = "reconcile"
    FAIL = "fail"


def build_draft_plan(
    *,
    merchant_id: str,
    sku: str,
    qty: int,
    shipping: Mapping[str, Any],
    invoice: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "merchant_id": merchant_id,
        "sku": sku,
        "qty": int(qty),
        "shipping": {
            "recipient": str(shipping.get("recipient", "")),
            "phone": str(shipping.get("phone", "")),
            "address": str(shipping.get("address", "")),
            "method": str(shipping.get("method") or "standard"),
        },
        "invoice": {
            "type": str(invoice.get("type") or "personal"),
            "title": str(invoice.get("title", "")),
            "tax_id": str(invoice.get("tax_id") or ""),
        },
    }


def classify_submit_failure(status_code: int, error_type: str) -> SubmitFailureAction:
    if error_type in {"price_changed", "quote_version_mismatch"}:
        return SubmitFailureAction.MARK_STALE
    if status_code == 504 and error_type == "submit_timeout_after_commit":
        return SubmitFailureAction.RECONCILE
    return SubmitFailureAction.FAIL


class ScriptedProcurementAgent:
    """Deterministic (no-LLM) procurement script for the M1b1 vertical slice."""

    def plan_draft(
        self,
        *,
        merchant_id: str,
        sku: str,
        qty: int,
        shipping: Mapping[str, Any],
        invoice: Mapping[str, Any],
    ) -> dict[str, Any]:
        return build_draft_plan(
            merchant_id=merchant_id,
            sku=sku,
            qty=qty,
            shipping=shipping,
            invoice=invoice,
        )

    def classify_submit_failure(
        self, status_code: int, error_type: str
    ) -> SubmitFailureAction:
        return classify_submit_failure(status_code, error_type)
