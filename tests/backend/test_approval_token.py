from __future__ import annotations

import base64
import json
from decimal import Decimal

import pytest

from backend.agent.approval import (
    SUBMIT_ORDER_ACTION,
    build_approval_claims,
    generate_jti,
    sign_approval_token,
)
from backend.agent.canonical import canonical_json
from fixture import security as fixture_security


def _sample_claims(amount: object = "3499.00", exp: int = 2_000_000_000) -> dict[str, object]:
    return build_approval_claims(
        jti="jti_test_1",
        run_id="run_test_1",
        action=SUBMIT_ORDER_ACTION,
        payload_hash="a" * 64,
        quote_version=1,
        amount=amount,
        approver_id="manager",
        exp=exp,
    )


def test_approval_token_claims_use_two_decimal_string_and_exp_alias() -> None:
    claims = _sample_claims(amount=Decimal("3499"))
    assert claims["amount"] == "3499.00"
    assert isinstance(claims["amount"], str)
    assert claims["exp"] == 2_000_000_000
    assert claims["expires_at"] == claims["exp"]
    assert claims["action"] == "submit_order"
    assert claims["approver_id"] == "manager"
    assert set(claims) == {
        "jti",
        "run_id",
        "action",
        "payload_hash",
        "quote_version",
        "amount",
        "approver_id",
        "exp",
        "expires_at",
    }


def test_approval_token_signature_matches_fixture_format_exactly() -> None:
    signing_key = "test-hmac-key-token-compat"
    claims = _sample_claims()
    token = sign_approval_token(claims, signing_key)
    assert token == fixture_security.sign_claims(claims, signing_key)
    assert "=" not in token
    payload_b64, signature_b64 = token.split(".")
    raw_payload = base64.urlsafe_b64decode(payload_b64 + "=" * (-len(payload_b64) % 4))
    assert raw_payload.decode("utf-8") == canonical_json(claims)
    assert json.loads(raw_payload)["amount"] == "3499.00"


def test_approval_token_is_accepted_by_fixture_verify_token() -> None:
    signing_key = "test-hmac-key-token-compat"
    claims = _sample_claims(exp=2_000_000_000)
    token = sign_approval_token(claims, signing_key)
    verified = fixture_security.verify_token(token, signing_key, now=1_999_999_999)
    assert verified.jti == "jti_test_1"
    assert verified.run_id == "run_test_1"
    assert verified.action == "submit_order"
    assert verified.payload_hash == "a" * 64
    assert verified.quote_version == 1
    assert verified.amount_cents() == 349900
    assert verified.approver_id == "manager"
    assert verified.resolved_exp() == 2_000_000_000
    assert fixture_security.claims_to_public_dict(verified)["amount"] == "3499.00"


def test_approval_token_wrong_secret_tamper_and_expiry_rejected_by_fixture() -> None:
    signing_key = "test-hmac-key-token-compat"
    token = sign_approval_token(_sample_claims(exp=2_000_000_000), signing_key)
    with pytest.raises(fixture_security.TokenError) as wrong_secret:
        fixture_security.verify_token(token, "other-key", now=1_999_999_999)
    assert wrong_secret.value.error_type == "invalid_approval_token"

    payload_b64, signature_b64 = token.split(".")
    tampered = f"{payload_b64[:-1]}A.{signature_b64}"
    with pytest.raises(fixture_security.TokenError) as tamper_error:
        fixture_security.verify_token(tampered, signing_key, now=1_999_999_999)
    assert tamper_error.value.error_type == "invalid_approval_token"

    with pytest.raises(fixture_security.TokenError) as expired:
        fixture_security.verify_token(token, signing_key, now=2_000_000_000)
    assert expired.value.error_type == "approval_token_expired"


def test_approval_token_signing_requires_non_empty_secret() -> None:
    with pytest.raises(ValueError):
        sign_approval_token(_sample_claims(), "")
    with pytest.raises(ValueError):
        sign_approval_token(_sample_claims(), "   ")


def test_approval_token_jti_is_unique_and_prefixed() -> None:
    first = generate_jti()
    second = generate_jti()
    assert first.startswith("jti_")
    assert second.startswith("jti_")
    assert first != second
