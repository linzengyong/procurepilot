from __future__ import annotations

import time
from decimal import Decimal

import pytest

from fixture.canonical import (
    build_order_payload,
    canonical_json,
    decimal_to_cents,
    format_cents,
    format_money,
    normalize_money,
    redact_invoice,
    redact_shipping,
)
from fixture.security import (
    TokenError,
    build_approval_claims,
    sign_claims,
    verify_token,
)

HMAC_KEY = "unit-test-hmac-key-0001"


def test_canonical_json_is_order_independent_and_compact() -> None:
    left = canonical_json({"b": 1, "a": {"z": "中文", "y": [1, 2]}})
    right = canonical_json({"a": {"y": [1, 2], "z": "中文"}, "b": 1})
    assert left == right == '{"a":{"y":[1,2],"z":"中文"},"b":1}'


def test_money_helpers_round_trip_cents() -> None:
    assert normalize_money("3299") == Decimal("3299.00")
    assert normalize_money(3299.005) == Decimal("3299.01")
    assert format_money(Decimal("12.3")) == "12.30"
    assert decimal_to_cents("3499.00") == 349900
    assert format_cents(349900) == "3499.00"
    with pytest.raises(ValueError):
        normalize_money("NaN")
    with pytest.raises(ValueError):
        normalize_money("not-a-number")


def test_build_order_payload_contains_contract_fields() -> None:
    payload = build_order_payload(
        merchant_id="northshop",
        sku="NS-A1",
        qty=1,
        unit_price_cents=329900,
        quote_version=1,
        shipping={
            "recipient": "张三",
            "phone": "13800001234",
            "address": "合成地址",
            "method": "standard",
            "fee_cents": 0,
        },
        invoice={"type": "personal", "title": "张三", "tax_id": ""},
    )
    assert set(payload) == {
        "merchant_id",
        "sku",
        "qty",
        "unit_price",
        "quote_version",
        "shipping",
        "invoice",
    }
    assert payload["unit_price"] == "3299.00"
    assert payload["shipping"]["fee"] == "0.00"
    assert payload["shipping"]["recipient"] == "张三"
    assert payload["invoice"] == {"type": "personal", "title": "张三", "tax_id": ""}


def test_redaction_masks_pii() -> None:
    shipping = redact_shipping(
        {
            "recipient": "张三丰",
            "phone": "13800001234",
            "address": "上海市浦东新区合成路 100 号",
            "method": "standard",
        }
    )
    assert shipping["recipient"] == "张**"
    assert shipping["phone"] == "138****1234"
    assert shipping["address_hash"].startswith("sha256:")
    assert "合成路" not in canonical_json(shipping)

    invoice = redact_invoice({"type": "company", "title": "合成科技有限公司", "tax_id": "TAX123456"})
    assert invoice["title"].startswith("合")
    assert "有限公司" not in invoice["title"]
    assert invoice["tax_id"].startswith("sha256:")
    assert "TAX123456" not in canonical_json(invoice)


def test_token_round_trip_and_alias_expiry() -> None:
    claims = build_approval_claims(
        jti="jti-1",
        run_id="run-1",
        action="submit_order",
        payload_hash="a" * 64,
        quote_version=1,
        amount="3299.00",
        approver_id="sup-demo",
        exp=int(time.time()) + 300,
    )
    token = sign_claims(claims, HMAC_KEY)
    verified = verify_token(token, HMAC_KEY)
    assert verified.jti == "jti-1"
    assert verified.amount == Decimal("3299.00")
    assert verified.resolved_exp() == claims["exp"]

    alias_claims = dict(claims)
    alias_claims.pop("exp")
    alias_token = sign_claims(alias_claims, HMAC_KEY)
    assert verify_token(alias_token, HMAC_KEY).jti == "jti-1"

    conflicting = dict(claims)
    conflicting["expires_at"] = claims["exp"] + 10
    with pytest.raises(TokenError) as exc_info:
        verify_token(sign_claims(conflicting, HMAC_KEY), HMAC_KEY)
    assert exc_info.value.error_type == "invalid_approval_token"


def test_token_rejects_tampering_expiry_and_missing_claims() -> None:
    exp = int(time.time()) + 300
    claims = build_approval_claims(
        jti="jti-2",
        run_id="run-2",
        action="submit_order",
        payload_hash="b" * 64,
        quote_version=1,
        amount="10.00",
        approver_id="sup-demo",
        exp=exp,
    )
    token = sign_claims(claims, HMAC_KEY)
    payload_part, sig_part = token.split(".")

    with pytest.raises(TokenError) as exc_info:
        verify_token("only-one-part", HMAC_KEY)
    assert exc_info.value.error_type == "invalid_approval_token"

    with pytest.raises(TokenError) as exc_info:
        verify_token(token, "different-key")
    assert exc_info.value.error_type == "invalid_approval_token"

    # Mutate a middle base64url char: the final char of a 43-char signature can
    # differ only in padding bits and decode to the same 32-byte HMAC.
    tampered_sig = sig_part[:10] + ("A" if sig_part[10] != "A" else "B") + sig_part[11:]
    with pytest.raises(TokenError) as exc_info:
        verify_token(f"{payload_part}.{tampered_sig}", HMAC_KEY)
    assert exc_info.value.error_type == "invalid_approval_token"

    with pytest.raises(TokenError) as exc_info:
        verify_token(token, HMAC_KEY, now=exp)
    assert exc_info.value.error_type == "approval_token_expired"

    bad_claims = dict(claims)
    bad_claims.pop("jti")
    with pytest.raises(TokenError) as exc_info:
        verify_token(sign_claims(bad_claims, HMAC_KEY), HMAC_KEY)
    assert exc_info.value.error_type == "invalid_approval_token"

    with pytest.raises(TokenError) as exc_info:
        verify_token("", HMAC_KEY)
    assert exc_info.value.error_type == "approval_required"
