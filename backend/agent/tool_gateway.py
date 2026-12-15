from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from backend.agent.approval import (
    SUBMIT_ORDER_ACTION,
    ApprovalTokenError,
    VerifiedApprovalClaims,
    build_approval_claims,
    generate_jti,
    sign_approval_token,
    verify_approval_token,
)
from backend.agent.canonical import (
    decimal_to_cents,
    format_cents,
    format_money,
    normalize_money,
)


class GatewayFixture(Protocol):
    def get_draft(self, draft_id: str) -> dict[str, Any]: ...

    def create_order(self, payload: dict[str, Any]) -> dict[str, Any]: ...


@dataclass(frozen=True)
class ApprovalBinding:
    approval_id: str
    run_id: str
    action: str
    payload_hash: str
    quote_version: int
    amount_cents: int
    expires_at: int
    approver_id: str | None = None
    decision: str = "pending"
    jti: str | None = None
    jti_consumed_at: str | None = None


@dataclass(frozen=True)
class IssuedToken:
    jti: str
    token: str
    claims: dict[str, Any]
    expires_at: int


@dataclass(frozen=True)
class RevalidationResult:
    ok: bool
    error_type: str | None = None
    message: str = ""
    mismatched_fields: tuple[str, ...] = ()
    extra: dict[str, Any] = field(default_factory=dict)


class ToolGatewayError(Exception):
    """Structured gateway failure without token material."""

    def __init__(
        self,
        error_type: str,
        message: str,
        *,
        status_code: int = 409,
        retryable: bool = False,
        suggested_fix: str = "",
    ) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.message = message
        self.status_code = status_code
        self.retryable = retryable
        self.suggested_fix = suggested_fix


class GatewayRevalidationRejected(Exception):
    def __init__(self, result: RevalidationResult) -> None:
        super().__init__(result.message or "draft revalidation rejected")
        self.result = result
        self.error_type = result.error_type or "price_changed"
        self.message = result.message
        self.extra = result.extra


class GatewayRevalidationUnavailable(Exception):
    def __init__(self, message: str, *, timeout: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.timeout = timeout


class ToolGateway:
    """Owns approval token lifecycle, pre-submit read-only revalidation and injection."""

    def __init__(
        self,
        *,
        fixture: GatewayFixture,
        signing_secret: str,
        clock: Callable[[], float],
    ) -> None:
        self.fixture = fixture
        self.signing_secret = signing_secret
        self.clock = clock

    # ------------------------------------------------------------------ binding
    @staticmethod
    def draft_binding_mismatches(
        draft: Mapping[str, Any], approval: ApprovalBinding
    ) -> list[str]:
        mismatched: list[str] = []
        if not isinstance(draft.get("draft_id"), str) or not str(draft.get("draft_id")).strip():
            mismatched.append("draft_id")
        if (
            not isinstance(draft.get("idempotency_key"), str)
            or not str(draft.get("idempotency_key")).strip()
        ):
            mismatched.append("idempotency_key")
        if draft.get("payload_hash") != approval.payload_hash:
            mismatched.append("payload_hash")
        raw_qv = draft.get("quote_version")
        if (
            isinstance(raw_qv, bool)
            or not isinstance(raw_qv, int)
            or raw_qv != approval.quote_version
        ):
            mismatched.append("quote_version")
        try:
            total_cents = decimal_to_cents(draft.get("expected_total"))
        except (TypeError, ValueError):
            total_cents = -1
        if total_cents != approval.amount_cents:
            mismatched.append("expected_total")
        return mismatched

    # ----------------------------------------------------------------- issuance
    def issue_token(
        self,
        *,
        approval: ApprovalBinding,
        run_state: str,
        run_id: str,
        draft: Mapping[str, Any],
        approver_id: str,
        approver_role: str,
        now: float,
    ) -> IssuedToken:
        if approver_role != "manager" or not approver_id.strip():
            raise ToolGatewayError(
                "role_forbidden",
                "manager session is required to issue an approval token",
                status_code=403,
            )
        if approval.decision != "pending":
            raise ToolGatewayError(
                "approval_already_decided",
                f"approval is already in decision {approval.decision}",
                status_code=409,
            )
        if run_state != "awaiting_approval":
            raise ToolGatewayError(
                "approval_state_inconsistent",
                f"run must be awaiting_approval to issue a token, got {run_state}",
                status_code=409,
            )
        if approval.action != SUBMIT_ORDER_ACTION:
            raise ToolGatewayError(
                "invalid_approval_action",
                "approval action is not allowed",
                status_code=409,
            )
        if approval.run_id != run_id:
            raise ToolGatewayError(
                "approval_state_corrupt",
                "approval run binding does not match the target run",
                status_code=500,
            )
        if now >= float(approval.expires_at):
            raise ToolGatewayError(
                "approval_expired",
                "approval window has expired; approval is rejected by default",
                status_code=409,
                suggested_fix="create a new run to obtain a fresh approval",
            )
        mismatched = self.draft_binding_mismatches(draft, approval)
        if mismatched:
            raise ToolGatewayError(
                "approval_state_corrupt",
                "draft snapshot does not match approval binding: " + ", ".join(mismatched),
                status_code=500,
                suggested_fix="inspect run/approval state and create a new run",
            )
        jti = generate_jti()
        expiry = int(approval.expires_at)
        claims = build_approval_claims(
            jti=jti,
            run_id=run_id,
            action=approval.action,
            payload_hash=approval.payload_hash,
            quote_version=approval.quote_version,
            amount=format_cents(approval.amount_cents),
            approver_id=approver_id,
            exp=expiry,
        )
        token = sign_approval_token(claims, self.signing_secret)
        return IssuedToken(jti=jti, token=token, claims=claims, expires_at=expiry)

    def resign_recovery_token(
        self,
        *,
        approval: ApprovalBinding,
        run_id: str,
        draft: Mapping[str, Any],
        approver_id: str,
        now: float,
    ) -> IssuedToken:
        if approval.decision != "approved" or not approval.jti or not approval.approver_id:
            raise ToolGatewayError(
                "approval_state_corrupt",
                "approved approval is missing jti/approver for safe recovery",
                status_code=409,
            )
        if approval.approver_id != approver_id:
            raise ToolGatewayError(
                "approval_state_corrupt",
                "stored approver does not match recovery approver",
                status_code=500,
            )
        if approval.jti_consumed_at is not None:
            raise ToolGatewayError(
                "approval_token_consumed",
                "approval token was already consumed locally",
                status_code=409,
            )
        if now >= float(approval.expires_at):
            raise ToolGatewayError(
                "approval_expired",
                "approval window has expired; refusing to re-sign recovery token",
                status_code=409,
            )
        mismatched = self.draft_binding_mismatches(draft, approval)
        if mismatched:
            raise ToolGatewayError(
                "approval_state_corrupt",
                "draft snapshot does not match approval binding: " + ", ".join(mismatched),
                status_code=500,
            )
        expiry = int(approval.expires_at)
        claims = build_approval_claims(
            jti=approval.jti,
            run_id=run_id,
            action=approval.action,
            payload_hash=approval.payload_hash,
            quote_version=approval.quote_version,
            amount=format_cents(approval.amount_cents),
            approver_id=approver_id,
            exp=expiry,
        )
        token = sign_approval_token(claims, self.signing_secret)
        return IssuedToken(
            jti=approval.jti, token=token, claims=claims, expires_at=expiry
        )

    # --------------------------------------------------------------- validation
    def validate_submission(
        self,
        *,
        token: str,
        approval: ApprovalBinding,
        run_id: str,
        approver_id: str,
        now: float,
    ) -> VerifiedApprovalClaims:
        if approval.decision != "approved":
            raise ToolGatewayError(
                "approval_state_inconsistent",
                f"approval is not approved (decision={approval.decision})",
                status_code=409,
            )
        if not approval.jti or not approval.approver_id:
            raise ToolGatewayError(
                "approval_state_corrupt",
                "approved approval is missing jti/approver binding",
                status_code=500,
            )
        if approval.jti_consumed_at is not None:
            raise ToolGatewayError(
                "approval_token_consumed",
                "approval token was already consumed locally",
                status_code=409,
                suggested_fix="reconcile the existing order by idempotency_key; never resubmit",
            )
        try:
            claims = verify_approval_token(token, self.signing_secret, now=now)
        except ApprovalTokenError as exc:
            raise ToolGatewayError(
                exc.error_type,
                exc.message,
                status_code=403,
                suggested_fix="obtain a fresh manager approval before submitting",
            ) from exc
        expected_binding = (
            claims.jti == approval.jti
            and claims.run_id == run_id == approval.run_id
            and claims.action == SUBMIT_ORDER_ACTION
            and claims.payload_hash == approval.payload_hash
            and claims.quote_version == approval.quote_version
            and claims.amount_cents() == approval.amount_cents
            and claims.approver_id == approval.approver_id == approver_id
            and claims.resolved_exp() == int(approval.expires_at)
        )
        if not expected_binding:
            raise ToolGatewayError(
                "approval_token_binding_mismatch",
                "approval token claims do not match the approved binding",
                status_code=403,
                suggested_fix="use the token issued for this exact approval and run",
            )
        return claims

    # ------------------------------------------------------------ revalidation
    @staticmethod
    def compare_draft_snapshot(
        expected: Mapping[str, Any], actual: Mapping[str, Any]
    ) -> RevalidationResult:
        mismatched: list[str] = []
        if actual.get("draft_id") != expected.get("draft_id"):
            mismatched.append("draft_id")
        if actual.get("idempotency_key") != expected.get("idempotency_key"):
            mismatched.append("idempotency_key")
        if actual.get("payload_hash") != expected.get("payload_hash"):
            mismatched.append("payload_hash")
        expected_qv = expected.get("quote_version")
        actual_qv = actual.get("quote_version")
        if (
            isinstance(expected_qv, bool)
            or not isinstance(expected_qv, int)
            or isinstance(actual_qv, bool)
            or not isinstance(actual_qv, int)
            or expected_qv != actual_qv
        ):
            mismatched.append("quote_version")
        try:
            expected_total = format_money(normalize_money(expected.get("expected_total")))
        except (TypeError, ValueError):
            expected_total = None
        try:
            actual_total = format_money(normalize_money(actual.get("expected_total")))
        except (TypeError, ValueError):
            actual_total = None
        if expected_total is None or actual_total is None or expected_total != actual_total:
            mismatched.append("expected_total")
        if not mismatched:
            return RevalidationResult(ok=True)
        extra: dict[str, Any] = {}
        if isinstance(actual_qv, int) and not isinstance(actual_qv, bool):
            extra["current_quote_version"] = actual_qv
        if actual_total is not None:
            extra["current_expected_total"] = actual_total
        if "expected_total" in mismatched:
            error_type = "price_changed"
            message = "current quote total differs from the approved snapshot"
        elif "quote_version" in mismatched:
            error_type = "quote_version_mismatch"
            message = "current draft quote_version differs from the approved snapshot"
        else:
            error_type = "price_changed"
            message = "current draft payload no longer matches the approved snapshot"
        return RevalidationResult(
            ok=False,
            error_type=error_type,
            message=message,
            mismatched_fields=tuple(mismatched),
            extra=extra,
        )

    def revalidate_draft(
        self, *, draft: Mapping[str, Any]
    ) -> RevalidationResult:
        draft_id = draft.get("draft_id")
        if not isinstance(draft_id, str) or not draft_id:
            return RevalidationResult(
                ok=False,
                error_type="draft_missing",
                message="approved draft snapshot has no draft_id",
                mismatched_fields=("draft_id",),
            )
        try:
            fixture_draft = self.fixture.get_draft(draft_id)
        except Exception as exc:
            error_type = getattr(exc, "error_type", None)
            status_code = getattr(exc, "status_code", None)
            if isinstance(error_type, str) and isinstance(status_code, int):
                if status_code >= 500:
                    raise GatewayRevalidationUnavailable(
                        "fixture returned a server error during draft revalidation",
                        timeout=False,
                    ) from exc
                extra: dict[str, Any] = {"status_code": status_code}
                fixture_extra = getattr(exc, "extra", None)
                if isinstance(fixture_extra, dict):
                    for key in ("current_quote_version", "current_expected_total"):
                        if key in fixture_extra and isinstance(
                            fixture_extra[key], (str, int, float, bool)
                        ):
                            extra[key] = fixture_extra[key]
                return RevalidationResult(
                    ok=False,
                    error_type=error_type,
                    message=str(getattr(exc, "message", "") or "draft lookup failed")[:200],
                    extra=extra,
                )
            if hasattr(exc, "timeout") or hasattr(exc, "message"):
                raise GatewayRevalidationUnavailable(
                    "fixture service is unavailable during draft revalidation",
                    timeout=bool(getattr(exc, "timeout", False)),
                ) from exc
            raise
        if not isinstance(fixture_draft, dict):
            raise GatewayRevalidationUnavailable(
                "fixture returned an invalid draft payload during revalidation"
            )
        return self.compare_draft_snapshot(draft, fixture_draft)

    # ------------------------------------------------------------------ submit
    def submit_order(
        self,
        *,
        token: str,
        approval: ApprovalBinding,
        run_id: str,
        approver_id: str,
        draft: Mapping[str, Any],
        now: float | None = None,
        revalidate: bool = True,
    ) -> dict[str, Any]:
        current = float(self.clock()) if now is None else float(now)
        self.validate_submission(
            token=token,
            approval=approval,
            run_id=run_id,
            approver_id=approver_id,
            now=current,
        )
        if revalidate:
            outcome = self.revalidate_draft(draft=draft)
            if not outcome.ok:
                raise GatewayRevalidationRejected(outcome)
        draft_id = str(draft.get("draft_id"))
        idempotency_key = str(draft.get("idempotency_key"))
        payload = {
            "draft_id": draft_id,
            "quote_version": int(approval.quote_version),
            "expected_total": format_cents(approval.amount_cents),
            "idempotency_key": idempotency_key,
            "approval_token": token,
        }
        return self.fixture.create_order(payload)
