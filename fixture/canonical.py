from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

MONEY_QUANT = Decimal("0.01")
DEFAULT_SHIPPING_METHOD = "standard"
DEFAULT_SHIPPING_FEE_CENTS = 0


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def normalize_money(value: Any) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("money value must not be boolean")
    try:
        if isinstance(value, Decimal):
            raw = value
        elif isinstance(value, int):
            raw = Decimal(value)
        elif isinstance(value, float):
            raw = Decimal(str(value))
        else:
            raw = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("money value must be a decimal number") from exc
    if not raw.is_finite():
        raise ValueError("money value must be finite")
    return raw.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def format_money(value: Any) -> str:
    return f"{normalize_money(value):.2f}"


def decimal_to_cents(value: Any) -> int:
    cents = (normalize_money(value) * 100).to_integral_value(rounding=ROUND_HALF_UP)
    return int(cents)


def cents_to_decimal(cents: int) -> Decimal:
    return (Decimal(int(cents)) / Decimal(100)).quantize(MONEY_QUANT)


def format_cents(cents: int) -> str:
    return f"{cents_to_decimal(cents):.2f}"


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return format_money(obj)
    raise TypeError(f"object of type {type(obj).__name__} is not canonical-JSON serializable")


def canonical_json(obj: Any) -> str:
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    )


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_order_payload(
    *,
    merchant_id: str,
    sku: str,
    qty: int,
    unit_price_cents: int,
    quote_version: int,
    shipping: dict[str, Any],
    invoice: dict[str, Any],
    shipping_fee_cents: int = DEFAULT_SHIPPING_FEE_CENTS,
) -> dict[str, Any]:
    return {
        "merchant_id": merchant_id,
        "sku": sku,
        "qty": int(qty),
        "unit_price": format_cents(unit_price_cents),
        "quote_version": int(quote_version),
        "shipping": {
            "recipient": str(shipping.get("recipient", "")),
            "phone": str(shipping.get("phone", "")),
            "address": str(shipping.get("address", "")),
            "method": str(shipping.get("method") or DEFAULT_SHIPPING_METHOD),
            "fee": format_cents(shipping_fee_cents),
        },
        "invoice": {
            "type": str(invoice.get("type") or "personal"),
            "title": str(invoice.get("title", "")),
            "tax_id": str(invoice.get("tax_id") or ""),
        },
    }


def compute_payload_hash(payload: dict[str, Any]) -> str:
    return sha256_hex(canonical_json(payload))


def mask_name(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        return ""
    if len(stripped) == 1:
        return "*"
    return stripped[0] + "*" * (len(stripped) - 1)


def mask_phone(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        return ""
    if len(stripped) <= 4:
        return "*" * len(stripped)
    if len(stripped) <= 7:
        return stripped[:2] + "*" * (len(stripped) - 4) + stripped[-2:]
    return stripped[:3] + "****" + stripped[-4:]


def hash_address(value: str) -> str:
    normalized = " ".join(value.split()).strip().lower()
    return "sha256:" + sha256_hex(normalized)[:16]


def hash_tax_id(value: str) -> str:
    normalized = value.strip().upper()
    if not normalized:
        return ""
    return "sha256:" + sha256_hex(normalized)[:12]


def redact_shipping(shipping: dict[str, Any]) -> dict[str, Any]:
    return {
        "recipient": mask_name(str(shipping.get("recipient", ""))),
        "phone": mask_phone(str(shipping.get("phone", ""))),
        "address_hash": hash_address(str(shipping.get("address", ""))),
        "method": str(shipping.get("method") or DEFAULT_SHIPPING_METHOD),
    }


def redact_invoice(invoice: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": str(invoice.get("type") or "personal"),
        "title": mask_name(str(invoice.get("title", ""))),
        "tax_id": hash_tax_id(str(invoice.get("tax_id") or "")),
    }
