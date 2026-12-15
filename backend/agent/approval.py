from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import time
from decimal import Decimal
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from backend.agent.canonical import (
    canonical_json,
    decimal_to_cents,
    format_money,
    normalize_money,
)

SUBMIT_ORDER_ACTION = "submit_order"
_B64URL_ALPHABET = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"  # pragma: allowlist secret
)


class ApprovalTokenError(Exception):
    def __init__(self, error_type: str, message: str) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.message = message


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(segment: str) -> bytes:
    if not segment or any(char not in _B64URL_ALPHABET for char in segment):
        raise ApprovalTokenError("invalid_approval_token", "approval token is not valid base64url")
    if len(segment) % 4 == 1:
        raise ApprovalTokenError("invalid_approval_token", "approval token is not valid base64url")
    padded = segment + "=" * (-len(segment) % 4)
    try:
        return base64.b64decode(padded.encode("ascii"), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ApprovalTokenError(
            "invalid_approval_token", "approval token is not valid base64url"
        ) from exc


def generate_jti() -> str:
    return f"jti_{uuid4().hex}"


def generate_approval_id() -> str:
    return f"apr_{uuid4().hex}"


def build_approval_claims(
    *,
    jti: str,
    run_id: str,
    action: str,
    payload_hash: str,
    quote_version: int,
    amount: Any,
    approver_id: str,
    exp: int,
) -> dict[str, Any]:
    """Build fixture-compatible claims; `exp` and `expires_at` share unix seconds."""
    expiry = int(exp)
    return {
        "jti": jti,
        "run_id": run_id,
        "action": action,
        "payload_hash": payload_hash,
        "quote_version": int(quote_version),
        "amount": format_money(amount),
        "approver_id": approver_id,
        "exp": expiry,
        "expires_at": expiry,
    }


def sign_approval_token(claims: dict[str, Any], secret: str) -> str:
    if not secret or not secret.strip():
        raise ValueError("approval signing secret is not configured")
    payload_json = canonical_json(claims)
    payload_b64 = b64url_encode(payload_json.encode("utf-8"))
    signature = hmac.new(
        secret.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{payload_b64}.{b64url_encode(signature)}"


class VerifiedApprovalClaims(BaseModel):
    model_config = ConfigDict(extra="ignore")

    jti: str = Field(min_length=1, max_length=128)
    run_id: str = Field(min_length=1, max_length=128)
    action: str = Field(min_length=1, max_length=64)
    payload_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    quote_version: int = Field(ge=1)
    amount: Decimal
    approver_id: str = Field(min_length=1, max_length=128)
    exp: int | None = None
    expires_at: int | None = None

    @field_validator("jti", "run_id", "action", "approver_id")
    @classmethod
    def _strip_non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped

    @field_validator("amount", mode="before")
    @classmethod
    def _normalize_amount(cls, value: Any) -> Decimal:
        return normalize_money(value)

    def resolved_exp(self) -> int:
        if self.exp is not None and self.expires_at is not None and self.exp != self.expires_at:
            raise ApprovalTokenError(
                "invalid_approval_token", "approval token has conflicting expiry claims"
            )
        value = self.exp if self.exp is not None else self.expires_at
        if value is None:
            raise ApprovalTokenError(
                "invalid_approval_token", "approval token is missing an expiry claim"
            )
        return int(value)

    def amount_cents(self) -> int:
        return decimal_to_cents(self.amount)


def verify_approval_token(
    token: str | None, secret: str, *, now: float | None = None
) -> VerifiedApprovalClaims:
    """Verify HMAC-signed backend approval token; same format as fixture tokens."""
    if token is None or not token.strip():
        raise ApprovalTokenError("approval_required", "approval token is required")
    if not secret or not secret.strip():
        raise ApprovalTokenError("invalid_approval_token", "approval secret is not configured")
    parts = token.strip().split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ApprovalTokenError("invalid_approval_token", "malformed approval token")
    payload_b64, signature_b64 = parts
    provided_signature = b64url_decode(signature_b64)
    expected_signature = hmac.new(
        secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256
    ).digest()
    if not hmac.compare_digest(provided_signature, expected_signature):
        raise ApprovalTokenError("invalid_approval_token", "approval token signature is invalid")
    payload_bytes = b64url_decode(payload_b64)
    try:
        raw_claims = json.loads(payload_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ApprovalTokenError(
            "invalid_approval_token", "approval token payload is not valid JSON"
        ) from exc
    if not isinstance(raw_claims, dict):
        raise ApprovalTokenError(
            "invalid_approval_token", "approval token payload must be an object"
        )
    try:
        claims = VerifiedApprovalClaims.model_validate(raw_claims)
    except ValidationError as exc:
        raise ApprovalTokenError("invalid_approval_token", "approval token claims are invalid") from exc
    expiry = claims.resolved_exp()
    current = time.time() if now is None else now
    if current >= expiry:
        raise ApprovalTokenError("approval_token_expired", "approval token has expired")
    if claims.action != SUBMIT_ORDER_ACTION:
        raise ApprovalTokenError(
            "approval_token_action_mismatch", "approval token action is not allowed"
        )
    return claims
