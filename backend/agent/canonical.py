from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

MONEY_QUANT = Decimal("0.01")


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
