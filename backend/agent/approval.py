from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
from typing import Any
from uuid import uuid4

from backend.agent.canonical import canonical_json, format_money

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
