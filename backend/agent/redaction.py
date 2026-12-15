from __future__ import annotations

from typing import Any

from backend.agent.canonical import sha256_hex

DEFAULT_SHIPPING_METHOD = "standard"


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
