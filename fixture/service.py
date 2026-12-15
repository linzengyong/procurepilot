from __future__ import annotations

import json
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, NoReturn
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from fixture.audit import append_audit, record_event
from fixture.canonical import (
    build_order_payload,
    canonical_json,
    cents_to_decimal,
    compute_payload_hash,
    decimal_to_cents,
    format_cents,
    format_money,
    normalize_money,
    now_iso,
    redact_invoice,
    redact_shipping,
)
from fixture.catalog import (
    get_merchant,
    get_product_row,
    list_product_views,
    load_policy,
    product_to_dict,
)
from fixture.chaos import get_chaos
from fixture.db import write_guard
from fixture.errors import FixtureError
from fixture.models import ChaosState, Draft, DraftQuote, Order, Product, UsedToken
from fixture.schemas import (
    DevTokenRequest,
    DevTokenResponse,
    DraftCreateRequest,
    DraftResponse,
    OrderCreateRequest,
    OrderResponse,
)
from fixture.security import (
    ApprovalClaims,
    TokenError,
    build_approval_claims,
    sign_claims,
    verify_token,
)


@dataclass
class SubmitOutcome:
    order: OrderResponse
    replayed: bool = False
    simulated_timeout: bool = False


class FixtureService:
    def __init__(
        self,
        *,
        settings_secret: str,
        dev_mode: bool,
        engine: Engine,
        session_factory: sessionmaker[Session],
    ) -> None:
        self.approval_secret = settings_secret
        self.dev_mode = dev_mode
        self.engine = engine
        self.session_factory = session_factory

    # ------------------------------------------------------------------ drafts
    def create_draft(self, req: DraftCreateRequest) -> DraftResponse:
        return self._create_draft(req, audit_event_type="draft_created")

    def reconfirm_draft(self, draft_id: str) -> DraftResponse:
        with self.session_factory() as session:
            old = session.get(Draft, draft_id)
            if old is None:
                raise FixtureError(
                    404,
                    "draft_not_found",
                    f"draft {draft_id} was not found",
                    suggested_fix="create a new draft before reconfirming",
                )
            try:
                payload = json.loads(old.payload_json)
            except json.JSONDecodeError as exc:
                raise FixtureError(
                    500,
                    "draft_payload_corrupt",
                    "stored draft payload is not valid JSON",
                    suggested_fix="create a new draft",
                ) from exc
            shipping_raw = payload.get("shipping") if isinstance(payload, dict) else None
            invoice_raw = payload.get("invoice") if isinstance(payload, dict) else None
            if not isinstance(shipping_raw, dict) or not isinstance(invoice_raw, dict):
                raise FixtureError(
                    500,
                    "draft_payload_corrupt",
                    "stored draft payload is missing shipping/invoice",
                    suggested_fix="create a new draft",
                )
            req = DraftCreateRequest.model_validate(
                {
                    "merchant_id": old.merchant_id,
                    "sku": old.sku,
                    "qty": old.qty,
                    "shipping": {
                        "recipient": str(shipping_raw.get("recipient", "")),
                        "phone": str(shipping_raw.get("phone", "")),
                        "address": str(shipping_raw.get("address", "")),
                        "method": str(shipping_raw.get("method") or "standard"),
                    },
                    "invoice": {
                        "type": str(invoice_raw.get("type") or "personal"),
                        "title": str(invoice_raw.get("title", "")),
                        "tax_id": (
                            str(invoice_raw["tax_id"])
                            if invoice_raw.get("tax_id") not in (None, "")
                            else None
                        ),
                    },
                }
            )
        return self._create_draft(req, audit_event_type="draft_reconfirmed")

    def _create_draft(
        self, req: DraftCreateRequest, *, audit_event_type: str
    ) -> DraftResponse:
        if get_merchant(req.merchant_id) is None:
            raise FixtureError(
                404,
                "merchant_not_found",
                f"unknown merchant_id: {req.merchant_id}",
                suggested_fix="use merchant_id northshop or starmall",
            )
        policy = load_policy()
        max_qty = int(policy.get("max_quantity_per_order", 1))
        if req.qty > max_qty:
            raise FixtureError(
                409,
                "quantity_limit_exceeded",
                f"quantity {req.qty} exceeds the per-order limit {max_qty}",
                suggested_fix="create a new draft with quantity=1",
                extra={"max_quantity": max_qty, "requested_quantity": req.qty},
            )
        with write_guard(self.engine), self.session_factory() as session:
            product = get_product_row(session, req.merchant_id, req.sku)
            if product is None:
                raise FixtureError(
                    404,
                    "product_not_found",
                    f"unknown sku {req.sku} for merchant {req.merchant_id}",
                    suggested_fix="search the store and choose an existing SKU",
                )
            if product.stock <= 0 or req.qty > product.stock:
                raise FixtureError(
                    409,
                    "out_of_stock",
                    f"sku {req.sku} has insufficient stock ({product.stock})",
                    suggested_fix="choose an in-stock SKU",
                    extra={"available_stock": product.stock, "requested_quantity": req.qty},
                )

            draft_id = f"draft_{uuid4().hex}"
            idempotency_key = f"ord_{uuid4().hex}"
            quote_version = 1
            unit_price_cents = int(product.price_cents)
            shipping_fee_cents = 0
            expected_total_cents = unit_price_cents * req.qty + shipping_fee_cents
            shipping_dict = {
                "recipient": req.shipping.recipient,
                "phone": req.shipping.phone,
                "address": req.shipping.address,
                "method": req.shipping.method,
            }
            invoice_dict = {
                "type": req.invoice.type,
                "title": req.invoice.title,
                "tax_id": req.invoice.tax_id or "",
            }
            payload = build_order_payload(
                merchant_id=req.merchant_id,
                sku=req.sku,
                qty=req.qty,
                unit_price_cents=unit_price_cents,
                quote_version=quote_version,
                shipping=shipping_dict,
                invoice=invoice_dict,
                shipping_fee_cents=shipping_fee_cents,
            )
            payload_json = canonical_json(payload)
            payload_hash = compute_payload_hash(payload)
            now = now_iso()
            draft = Draft(
                draft_id=draft_id,
                merchant_id=req.merchant_id,
                sku=req.sku,
                qty=req.qty,
                idempotency_key=idempotency_key,
                quote_version=quote_version,
                unit_price_cents=unit_price_cents,
                shipping_fee_cents=shipping_fee_cents,
                expected_total_cents=expected_total_cents,
                payload_hash=payload_hash,
                payload_json=payload_json,
                chaos_price_applied=False,
                created_at=now,
                updated_at=now,
            )
            quote = DraftQuote(
                draft_id=draft_id,
                quote_version=quote_version,
                unit_price_cents=unit_price_cents,
                shipping_fee_cents=shipping_fee_cents,
                expected_total_cents=expected_total_cents,
                payload_hash=payload_hash,
                payload_json=payload_json,
                created_at=now,
            )
            session.add(draft)
            session.add(quote)
            append_audit(
                session,
                event_type=audit_event_type,
                actor="fixture",
                idempotency_key=idempotency_key,
                payload_hash=payload_hash,
                quote_version=quote_version,
                details={
                    "draft_id": draft_id,
                    "merchant_id": req.merchant_id,
                    "sku": req.sku,
                    "qty": req.qty,
                    "currency": "CNY",
                    "unit_price": format_cents(unit_price_cents),
                    "shipping_fee": format_cents(shipping_fee_cents),
                    "expected_total": format_cents(expected_total_cents),
                    "shipping": redact_shipping(shipping_dict),
                    "invoice": redact_invoice(invoice_dict),
                },
            )
            session.commit()
            return self._draft_response(draft)

    def get_draft(self, draft_id: str) -> DraftResponse:
        with self.session_factory() as session:
            draft = session.get(Draft, draft_id)
            if draft is None:
                raise FixtureError(
                    404,
                    "draft_not_found",
                    f"draft {draft_id} was not found",
                    suggested_fix="create a new draft before requesting approval",
                )
            return self._draft_response(draft)

    def _copy_draft(self, draft: Draft) -> Draft:
        return Draft(
            draft_id=draft.draft_id,
            merchant_id=draft.merchant_id,
            sku=draft.sku,
            qty=draft.qty,
            idempotency_key=draft.idempotency_key,
            quote_version=draft.quote_version,
            unit_price_cents=draft.unit_price_cents,
            shipping_fee_cents=draft.shipping_fee_cents,
            expected_total_cents=draft.expected_total_cents,
            payload_hash=draft.payload_hash,
            payload_json=draft.payload_json,
            chaos_price_applied=draft.chaos_price_applied,
            created_at=draft.created_at,
            updated_at=draft.updated_at,
        )

    def _draft_response(self, draft: Draft) -> DraftResponse:
        return DraftResponse(
            draft_id=draft.draft_id,
            merchant_id=draft.merchant_id,
            sku=draft.sku,
            qty=draft.qty,
            unit_price=cents_to_decimal(draft.unit_price_cents),
            shipping_fee=cents_to_decimal(draft.shipping_fee_cents),
            expected_total=cents_to_decimal(draft.expected_total_cents),
            currency="CNY",
            quote_version=draft.quote_version,
            payload_hash=draft.payload_hash,
            idempotency_key=draft.idempotency_key,
            status="open",
            created_at=draft.created_at,
        )

    # ------------------------------------------------------- dev token issuing
    def issue_dev_token(self, req: DevTokenRequest) -> DevTokenResponse:
        if not self.dev_mode:
            raise FixtureError(
                403,
                "dev_mode_disabled",
                "the dev approval-token endpoint is disabled",
                suggested_fix="set FIXTURE_DEV_MODE=true for local development only",
            )
        with self.session_factory() as session:
            draft = session.get(Draft, req.draft_id)
            if draft is None:
                raise FixtureError(404, "draft_not_found", f"draft {req.draft_id} was not found")
            expiry = int(time.time()) + req.expires_in_seconds
            jti = f"jti_{uuid4().hex}"
            claims = build_approval_claims(
                jti=jti,
                run_id=req.run_id,
                action=req.action,
                payload_hash=draft.payload_hash,
                quote_version=draft.quote_version,
                amount=cents_to_decimal(draft.expected_total_cents),
                approver_id=req.approver_id,
                exp=expiry,
            )
            token = sign_claims(claims, self.approval_secret)
            event_actor = f"approver:{req.approver_id}"[:128]
            with write_guard(self.engine), self.session_factory() as audit_session:
                append_audit(
                    audit_session,
                    event_type="approval_token_issued",
                    actor=event_actor,
                    idempotency_key=draft.idempotency_key,
                    payload_hash=draft.payload_hash,
                    quote_version=draft.quote_version,
                    details={
                        "draft_id": draft.draft_id,
                        "jti": jti,
                        "approval_id": jti,
                        "run_id": req.run_id,
                        "action": req.action,
                        "approver_id": req.approver_id,
                        "payload_hash": draft.payload_hash,
                        "quote_version": draft.quote_version,
                        "amount": format_cents(draft.expected_total_cents),
                        "exp": expiry,
                        "expires_at": expiry,
                    },
                )
                audit_session.commit()
            return DevTokenResponse(
                approval_token=token,
                jti=jti,
                run_id=req.run_id,
                action=req.action,
                payload_hash=draft.payload_hash,
                quote_version=draft.quote_version,
                amount=cents_to_decimal(draft.expected_total_cents),
                approver_id=req.approver_id,
                exp=expiry,
                expires_at=expiry,
            )

    # -------------------------------------------------------------- rejections
    def _reject_submit(
        self,
        *,
        status_code: int,
        error_type: str,
        message: str,
        req: OrderCreateRequest,
        actor: str,
        idempotency_key: str | None,
        payload_hash: str | None,
        quote_version: int | None,
        details: dict[str, Any],
        extra: dict[str, Any] | None = None,
        suggested_fix: str = "",
        audit_event_type: str = "order_submit_rejected",
        retryable: bool = False,
    ) -> NoReturn:
        audit_details: dict[str, Any] = {"reason": error_type, "draft_id": req.draft_id}
        audit_details.update(details)
        record_event(
            self.engine,
            self.session_factory,
            event_type=audit_event_type,
            actor=actor,
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            quote_version=quote_version,
            details=audit_details,
        )
        raise FixtureError(
            status_code,
            error_type,
            message,
            retryable=retryable,
            suggested_fix=suggested_fix,
            extra=extra,
        )

    def _reject_token(
        self,
        *,
        req: OrderCreateRequest,
        error_type: str,
        message: str,
        status_code: int,
        claims: ApprovalClaims | None = None,
        draft: Draft | None = None,
    ) -> NoReturn:
        details: dict[str, Any] = {"requested_quote_version": req.quote_version}
        actor = "anonymous"
        idempotency_key: str | None = req.idempotency_key
        payload_hash: str | None = None
        quote_version: int | None = req.quote_version
        if claims is not None:
            details.update(
                {
                    "jti": claims.jti,
                    "approval_id": claims.jti,
                    "run_id": claims.run_id,
                    "approver_id": claims.approver_id,
                }
            )
            actor = f"approver:{claims.approver_id}"[:128]
            payload_hash = claims.payload_hash
            quote_version = claims.quote_version
        if draft is not None:
            idempotency_key = draft.idempotency_key
        suggested = {
            "approval_required": "obtain a one-time approval token from the approval service",
            "invalid_approval_token": "present a valid HMAC-signed approval token",
            "approval_token_expired": "request a fresh approval token; expired tokens are rejected by default",
            "approval_token_action_mismatch": "token action must be submit_order",
            "approval_token_binding_mismatch": "token must be bound to the exact draft payload_hash, quote_version and amount",
            "approval_token_used": "request a new approval token; tokens are single-use",
        }.get(error_type, "")
        self._reject_submit(
            status_code=status_code,
            error_type=error_type,
            message=message,
            req=req,
            actor=actor,
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            quote_version=quote_version,
            details=details,
            suggested_fix=suggested,
            audit_event_type="approval_rejected",
        )

    # ---------------------------------------------------------- chaos: pricing
    def _maybe_apply_quote_version_change(self, draft_id: str) -> None:
        """One-time quote version bump: only quote_version moves, never price/total.

        The chaos row is consumed in the same transaction as the bump so a later
        reconfirmed draft will not be affected again.
        """
        is_sqlite = self.engine.dialect.name == "sqlite"
        with write_guard(self.engine), self.session_factory() as session:
            chaos_stmt = select(ChaosState).where(ChaosState.id == 1)
            if not is_sqlite:
                chaos_stmt = chaos_stmt.with_for_update()
            chaos_row = session.execute(chaos_stmt).scalar_one_or_none()
            if chaos_row is None:
                return
            try:
                active = json.loads(chaos_row.scenarios_json)
            except json.JSONDecodeError:
                active = []
            if not isinstance(active, list) or "quote_version_changed_after_approval" not in active:
                return
            draft_stmt = select(Draft).where(Draft.draft_id == draft_id)
            if not is_sqlite:
                draft_stmt = draft_stmt.with_for_update()
            draft = session.execute(draft_stmt).scalar_one_or_none()
            if draft is None:
                return
            old_version = int(draft.quote_version)
            new_version = old_version + 1
            try:
                original_payload = json.loads(draft.payload_json)
            except json.JSONDecodeError:
                original_payload = {}
            new_payload = build_order_payload(
                merchant_id=draft.merchant_id,
                sku=draft.sku,
                qty=draft.qty,
                unit_price_cents=draft.unit_price_cents,
                quote_version=new_version,
                shipping=original_payload.get("shipping", {}),
                invoice=original_payload.get("invoice", {}),
                shipping_fee_cents=draft.shipping_fee_cents,
            )
            draft.quote_version = new_version
            draft.payload_json = canonical_json(new_payload)
            draft.payload_hash = compute_payload_hash(new_payload)
            draft.updated_at = now_iso()
            chaos_row.scenarios_json = canonical_json(
                [str(item) for item in active if str(item) != "quote_version_changed_after_approval"]
            )
            chaos_row.updated_at = now_iso()
            session.commit()

    def _maybe_apply_price_change(self, draft_id: str) -> None:
        is_sqlite = self.engine.dialect.name == "sqlite"
        with write_guard(self.engine), self.session_factory() as session:
            draft_stmt = select(Draft).where(Draft.draft_id == draft_id)
            if not is_sqlite:
                draft_stmt = draft_stmt.with_for_update()
            draft = session.execute(draft_stmt).scalar_one_or_none()
            if draft is None or draft.chaos_price_applied:
                return
            product_stmt = select(Product).where(
                Product.merchant_id == draft.merchant_id, Product.sku == draft.sku
            )
            if not is_sqlite:
                product_stmt = product_stmt.with_for_update()
            product = session.execute(product_stmt).scalar_one_or_none()
            if product is None or product.chaos_price_cents is None:
                draft.chaos_price_applied = True
                draft.updated_at = now_iso()
                session.commit()
                return
            chaos_price_cents = int(product.chaos_price_cents)
            if draft.unit_price_cents >= chaos_price_cents:
                draft.chaos_price_applied = True
                draft.updated_at = now_iso()
                session.commit()
                return

            old_version = draft.quote_version
            old_unit_price_cents = draft.unit_price_cents
            old_total_cents = draft.expected_total_cents
            old_product_price_cents = product.price_cents
            new_version = old_version + 1
            new_total_cents = chaos_price_cents * draft.qty + draft.shipping_fee_cents
            original_payload = json.loads(draft.payload_json)
            new_payload = build_order_payload(
                merchant_id=draft.merchant_id,
                sku=draft.sku,
                qty=draft.qty,
                unit_price_cents=chaos_price_cents,
                quote_version=new_version,
                shipping=original_payload["shipping"],
                invoice=original_payload["invoice"],
                shipping_fee_cents=draft.shipping_fee_cents,
            )
            new_payload_json = canonical_json(new_payload)
            new_payload_hash = compute_payload_hash(new_payload)
            now = now_iso()

            product.price_cents = chaos_price_cents
            draft.quote_version = new_version
            draft.unit_price_cents = chaos_price_cents
            draft.expected_total_cents = new_total_cents
            draft.payload_hash = new_payload_hash
            draft.payload_json = new_payload_json
            draft.chaos_price_applied = True
            draft.updated_at = now
            session.add(
                DraftQuote(
                    draft_id=draft.draft_id,
                    quote_version=new_version,
                    unit_price_cents=chaos_price_cents,
                    shipping_fee_cents=draft.shipping_fee_cents,
                    expected_total_cents=new_total_cents,
                    payload_hash=new_payload_hash,
                    payload_json=new_payload_json,
                    created_at=now,
                )
            )
            append_audit(
                session,
                event_type="price_changed",
                actor="fixture_chaos",
                idempotency_key=draft.idempotency_key,
                payload_hash=new_payload_hash,
                quote_version=new_version,
                details={
                    "reason": "price_changed_after_approval",
                    "draft_id": draft.draft_id,
                    "merchant_id": draft.merchant_id,
                    "sku": draft.sku,
                    "qty": draft.qty,
                    "previous_quote_version": old_version,
                    "new_quote_version": new_version,
                    "previous_unit_price": format_cents(old_unit_price_cents),
                    "new_unit_price": format_cents(chaos_price_cents),
                    "previous_expected_total": format_cents(old_total_cents),
                    "new_expected_total": format_cents(new_total_cents),
                    "previous_product_price": format_cents(old_product_price_cents),
                    "new_product_price": format_cents(chaos_price_cents),
                },
            )
            session.commit()

    # ------------------------------------------------------------ order submit
    def submit_order(self, req: OrderCreateRequest) -> SubmitOutcome:
        token = req.approval_token.strip() if req.approval_token else ""
        if not token:
            self._reject_token(
                req=req,
                error_type="approval_required",
                message="an approval token is required to submit an order",
                status_code=403,
            )
        claims: ApprovalClaims
        try:
            claims = verify_token(token, self.approval_secret)
        except TokenError as exc:
            self._reject_token(
                req=req,
                error_type=exc.error_type,
                message=exc.message,
                status_code=403,
            )

        if (
            claims.quote_version != req.quote_version
            or claims.amount_cents() != decimal_to_cents(req.expected_total)
        ):
            self._reject_token(
                req=req,
                error_type="approval_token_binding_mismatch",
                message="approval token quote_version/amount does not match the request",
                status_code=403,
                claims=claims,
            )

        actor = f"approver:{claims.approver_id}"[:128]
        with self.session_factory() as session:
            initial_draft = session.get(Draft, req.draft_id)
        if initial_draft is None:
            self._reject_submit(
                status_code=404,
                error_type="draft_not_found",
                message=f"draft {req.draft_id} was not found",
                req=req,
                actor=actor,
                idempotency_key=req.idempotency_key,
                payload_hash=claims.payload_hash,
                quote_version=req.quote_version,
                details={"jti": claims.jti, "approver_id": claims.approver_id},
                suggested_fix="create a draft before submitting an order",
            )

        with self.session_factory() as session:
            draft = session.get(Draft, req.draft_id)
            if draft is None:
                self._reject_submit(
                    status_code=404,
                    error_type="draft_not_found",
                    message=f"draft {req.draft_id} was not found",
                    req=req,
                    actor=actor,
                    idempotency_key=req.idempotency_key,
                    payload_hash=claims.payload_hash,
                    quote_version=req.quote_version,
                    details={"jti": claims.jti, "approver_id": claims.approver_id},
                    suggested_fix="create a draft before submitting an order",
                )
            snapshot = session.scalars(
                select(DraftQuote).where(
                    DraftQuote.draft_id == req.draft_id,
                    DraftQuote.quote_version == req.quote_version,
                )
            ).one_or_none()
            if snapshot is None:
                self._reject_submit(
                    status_code=409,
                    error_type="quote_version_mismatch",
                    message=f"quote_version {req.quote_version} is not a known quote for this draft",
                    req=req,
                    actor=actor,
                    idempotency_key=req.idempotency_key,
                    payload_hash=claims.payload_hash,
                    quote_version=req.quote_version,
                    details={
                        "jti": claims.jti,
                        "approver_id": claims.approver_id,
                        "current_quote_version": draft.quote_version,
                        "current_expected_total": format_cents(draft.expected_total_cents),
                    },
                    extra={
                        "current_quote_version": draft.quote_version,
                        "current_expected_total": format_cents(draft.expected_total_cents),
                    },
                    suggested_fix="re-observe the draft and request a new approval token for the current quote",
                    audit_event_type="quote_version_mismatch",
                )
            if claims.payload_hash != snapshot.payload_hash:
                self._reject_token(
                    req=req,
                    error_type="approval_token_binding_mismatch",
                    message="approval token payload_hash does not match the quoted draft payload",
                    status_code=403,
                    claims=claims,
                    draft=draft,
                )
            if snapshot.expected_total_cents != decimal_to_cents(req.expected_total):
                self._reject_submit(
                    status_code=409,
                    error_type="price_changed",
                    message="expected_total does not match the quote snapshot",
                    req=req,
                    actor=actor,
                    idempotency_key=req.idempotency_key,
                    payload_hash=snapshot.payload_hash,
                    quote_version=req.quote_version,
                    details={
                        "jti": claims.jti,
                        "approver_id": claims.approver_id,
                        "current_quote_version": draft.quote_version,
                        "current_expected_total": format_cents(draft.expected_total_cents),
                        "requested_expected_total": format_money(req.expected_total),
                    },
                    extra={
                        "current_quote_version": draft.quote_version,
                        "current_expected_total": format_cents(draft.expected_total_cents),
                    },
                    suggested_fix="re-observe the current quote and obtain fresh approval if needed",
                )
            existing = session.scalars(
                select(Order).where(
                    Order.merchant_id == draft.merchant_id,
                    Order.idempotency_key == req.idempotency_key,
                )
            ).one_or_none()
            draft_snapshot = self._copy_draft(draft)

        if existing is not None:
            if existing.payload_hash != snapshot.payload_hash:
                details = {
                    "existing_order_id": existing.order_id,
                    "existing_payload_hash": existing.payload_hash,
                    "requested_payload_hash": snapshot.payload_hash,
                    "merchant_id": draft_snapshot.merchant_id,
                    "jti": claims.jti,
                    "approver_id": claims.approver_id,
                }
                record_event(
                    self.engine,
                    self.session_factory,
                    event_type="idempotency_conflict",
                    actor=actor,
                    order_id=existing.order_id,
                    idempotency_key=req.idempotency_key,
                    payload_hash=snapshot.payload_hash,
                    quote_version=req.quote_version,
                    details={**details, "reason": "same_key_different_payload"},
                )
                raise FixtureError(
                    409,
                    "idempotency_conflict",
                    "idempotency_key was already used with a different payload",
                    suggested_fix="reuse the original payload for this idempotency_key or create a new draft and key",
                    extra={"existing_order_id": existing.order_id},
                )
            return self._replay_existing_order(
                order_id=existing.order_id,
                claims=claims,
                req=req,
                draft=draft_snapshot,
                reason="same_key_same_payload",
            )

        if req.idempotency_key != draft_snapshot.idempotency_key:
            self._reject_submit(
                status_code=409,
                error_type="idempotency_key_mismatch",
                message="idempotency_key does not match the draft",
                req=req,
                actor=actor,
                idempotency_key=req.idempotency_key,
                payload_hash=snapshot.payload_hash,
                quote_version=req.quote_version,
                details={"jti": claims.jti, "approver_id": claims.approver_id},
                suggested_fix="use the idempotency_key generated when the draft was created",
            )

        # Chaos mutations run only after the token is bound to this draft snapshot
        # (payload_hash) and the request carries the draft's idempotency_key; replays
        # and rejected bindings/conflicts never mutate drafts or write chaos audits.
        active_chaos = get_chaos(self.engine)
        if "quote_version_changed_after_approval" in active_chaos:
            self._maybe_apply_quote_version_change(req.draft_id)
        if "price_changed_after_approval" in active_chaos:
            self._maybe_apply_price_change(req.draft_id)

        with self.session_factory() as session:
            current_draft = session.get(Draft, req.draft_id)
            if current_draft is None:
                self._reject_submit(
                    status_code=404,
                    error_type="draft_not_found",
                    message=f"draft {req.draft_id} was not found",
                    req=req,
                    actor=actor,
                    idempotency_key=req.idempotency_key,
                    payload_hash=snapshot.payload_hash,
                    quote_version=req.quote_version,
                    details={"jti": claims.jti, "approver_id": claims.approver_id},
                    suggested_fix="create a draft before submitting an order",
                )
            draft_snapshot = self._copy_draft(current_draft)

        if decimal_to_cents(req.expected_total) != draft_snapshot.expected_total_cents:
            self._reject_submit(
                status_code=409,
                error_type="price_changed",
                message="current quote total differs from expected_total",
                req=req,
                actor=actor,
                idempotency_key=req.idempotency_key,
                payload_hash=snapshot.payload_hash,
                quote_version=req.quote_version,
                details={
                    "jti": claims.jti,
                    "approver_id": claims.approver_id,
                    "current_quote_version": draft_snapshot.quote_version,
                    "current_expected_total": format_cents(draft_snapshot.expected_total_cents),
                    "requested_expected_total": format_money(req.expected_total),
                },
                extra={
                    "current_quote_version": draft_snapshot.quote_version,
                    "current_expected_total": format_cents(draft_snapshot.expected_total_cents),
                },
                suggested_fix="re-observe the current quote, return to confirmation/approval, and request a new approval token",
            )
        if req.quote_version != draft_snapshot.quote_version:
            self._reject_submit(
                status_code=409,
                error_type="quote_version_mismatch",
                message="current draft quote_version differs from the submitted quote_version",
                req=req,
                actor=actor,
                idempotency_key=req.idempotency_key,
                payload_hash=snapshot.payload_hash,
                quote_version=req.quote_version,
                details={
                    "jti": claims.jti,
                    "approver_id": claims.approver_id,
                    "current_quote_version": draft_snapshot.quote_version,
                    "current_expected_total": format_cents(draft_snapshot.expected_total_cents),
                },
                extra={
                    "current_quote_version": draft_snapshot.quote_version,
                    "current_expected_total": format_cents(draft_snapshot.expected_total_cents),
                },
                suggested_fix="re-observe the draft and request a new approval token for the current quote_version",
                audit_event_type="quote_version_mismatch",
            )
        if draft_snapshot.payload_hash != snapshot.payload_hash:
            self._reject_submit(
                status_code=409,
                error_type="price_changed",
                message="current draft payload hash differs from the quoted snapshot",
                req=req,
                actor=actor,
                idempotency_key=req.idempotency_key,
                payload_hash=snapshot.payload_hash,
                quote_version=req.quote_version,
                details={"jti": claims.jti, "approver_id": claims.approver_id},
                suggested_fix="re-observe the current quote and obtain fresh approval",
            )

        order_id = f"order_{uuid4().hex}"
        now = now_iso()
        exp_value = claims.resolved_exp()
        try:
            with write_guard(self.engine), self.session_factory() as session:
                order = Order(
                    order_id=order_id,
                    merchant_id=draft_snapshot.merchant_id,
                    idempotency_key=req.idempotency_key,
                    payload_hash=snapshot.payload_hash,
                    quote_version=req.quote_version,
                    status="awaiting_payment",
                    payload_json=snapshot.payload_json,
                    expected_total_cents=snapshot.expected_total_cents,
                    draft_id=draft_snapshot.draft_id,
                    created_at=now,
                )
                session.add(order)
                session.add(
                    UsedToken(
                        jti=claims.jti,
                        run_id=claims.run_id,
                        action=claims.action,
                        payload_hash=claims.payload_hash,
                        quote_version=claims.quote_version,
                        amount_cents=claims.amount_cents(),
                        approver_id=claims.approver_id,
                        exp=exp_value,
                        order_id=order_id,
                        consumed_at=now,
                    )
                )
                append_audit(
                    session,
                    event_type="order_created",
                    actor=actor,
                    order_id=order_id,
                    idempotency_key=req.idempotency_key,
                    payload_hash=snapshot.payload_hash,
                    quote_version=req.quote_version,
                    details={
                        "order_id": order_id,
                        "draft_id": draft_snapshot.draft_id,
                        "merchant_id": draft_snapshot.merchant_id,
                        "sku": draft_snapshot.sku,
                        "qty": draft_snapshot.qty,
                        "currency": "CNY",
                        "unit_price": format_cents(draft_snapshot.unit_price_cents),
                        "shipping_fee": format_cents(draft_snapshot.shipping_fee_cents),
                        "expected_total": format_cents(snapshot.expected_total_cents),
                        "status": "awaiting_payment",
                        "approver_id": claims.approver_id,
                        "run_id": claims.run_id,
                        "jti": claims.jti,
                        "approval_id": claims.jti,
                        "action": claims.action,
                        "source": "api",
                    },
                )
                session.commit()
                order_response = self._order_response(
                    order, replayed=False, duplicate_submit_simulated=False
                )
        except IntegrityError:
            return self._handle_create_conflict(
                claims=claims,
                req=req,
                draft=draft_snapshot,
                snapshot=snapshot,
                actor=actor,
            )

        active_chaos = get_chaos(self.engine)
        if "duplicate_submit" in active_chaos:
            record_event(
                self.engine,
                self.session_factory,
                event_type="order_duplicate_replay",
                actor="fixture_chaos",
                order_id=order_id,
                idempotency_key=req.idempotency_key,
                payload_hash=snapshot.payload_hash,
                quote_version=req.quote_version,
                details={
                    "order_id": order_id,
                    "simulated": True,
                    "result": "returned_existing_order",
                    "reason": "duplicate_submit_chaos",
                    "idempotency_key": req.idempotency_key,
                },
            )
            order_response = order_response.model_copy(
                update={"duplicate_submit_simulated": True}
            )

        if "submit_timeout_after_commit" in active_chaos:
            record_event(
                self.engine,
                self.session_factory,
                event_type="submit_timeout_after_commit",
                actor="fixture_chaos",
                order_id=order_id,
                idempotency_key=req.idempotency_key,
                payload_hash=snapshot.payload_hash,
                quote_version=req.quote_version,
                details={
                    "order_id": order_id,
                    "committed": True,
                    "response_simulated": "timeout_after_commit",
                    "reconcile_hint": f"GET /api/orders?idempotency_key={req.idempotency_key}",
                },
            )
            return SubmitOutcome(
                order=order_response,
                replayed=False,
                simulated_timeout=True,
            )

        return SubmitOutcome(
            order=order_response,
            replayed=False,
            simulated_timeout=False,
        )

    def _handle_create_conflict(
        self,
        *,
        claims: ApprovalClaims,
        req: OrderCreateRequest,
        draft: Draft,
        snapshot: DraftQuote,
        actor: str,
    ) -> SubmitOutcome:
        with self.session_factory() as session:
            existing = session.scalars(
                select(Order).where(
                    Order.merchant_id == draft.merchant_id,
                    Order.idempotency_key == req.idempotency_key,
                )
            ).one_or_none()
            used = session.get(UsedToken, claims.jti)
        if existing is not None:
            if existing.payload_hash != snapshot.payload_hash:
                record_event(
                    self.engine,
                    self.session_factory,
                    event_type="idempotency_conflict",
                    actor=actor,
                    order_id=existing.order_id,
                    idempotency_key=req.idempotency_key,
                    payload_hash=snapshot.payload_hash,
                    quote_version=req.quote_version,
                    details={
                        "reason": "same_key_different_payload",
                        "existing_order_id": existing.order_id,
                        "existing_payload_hash": existing.payload_hash,
                        "requested_payload_hash": snapshot.payload_hash,
                        "draft_id": draft.draft_id,
                        "merchant_id": draft.merchant_id,
                        "jti": claims.jti,
                        "approver_id": claims.approver_id,
                    },
                )
                raise FixtureError(
                    409,
                    "idempotency_conflict",
                    "idempotency_key was already used with a different payload",
                    suggested_fix="reuse the original payload for this idempotency_key or create a new draft and key",
                    extra={"existing_order_id": existing.order_id},
                )
            return self._replay_existing_order(
                order_id=existing.order_id,
                claims=claims,
                req=req,
                draft=draft,
                reason="concurrent_duplicate_replay",
            )
        if used is not None:
            self._reject_submit(
                status_code=409,
                error_type="approval_token_used",
                message="approval token has already been used",
                req=req,
                actor=actor,
                idempotency_key=req.idempotency_key,
                payload_hash=claims.payload_hash,
                quote_version=claims.quote_version,
                details={
                    "jti": claims.jti,
                    "approval_id": claims.jti,
                    "run_id": claims.run_id,
                    "approver_id": claims.approver_id,
                    "used_by_order_id": used.order_id,
                },
                suggested_fix="request a new approval token; tokens are single-use",
                audit_event_type="approval_rejected",
            )
        raise FixtureError(
            500,
            "order_create_conflict",
            "order creation conflicted without an existing order; reconcile before retrying",
            retryable=False,
            suggested_fix=f"GET /api/orders?idempotency_key={req.idempotency_key}",
        )

    def _replay_existing_order(
        self,
        *,
        order_id: str,
        claims: ApprovalClaims,
        req: OrderCreateRequest,
        draft: Draft,
        reason: str,
    ) -> SubmitOutcome:
        actor = f"approver:{claims.approver_id}"[:128]
        used_by_other: str | None = None
        order_response: OrderResponse | None = None
        try:
            with write_guard(self.engine), self.session_factory() as session:
                order = session.get(Order, order_id)
                if order is None:
                    used_by_other = "missing"
                else:
                    used = session.get(UsedToken, claims.jti)
                    if used is not None and used.order_id != order.order_id:
                        used_by_other = used.order_id
                    else:
                        if used is None:
                            session.add(
                                UsedToken(
                                    jti=claims.jti,
                                    run_id=claims.run_id,
                                    action=claims.action,
                                    payload_hash=claims.payload_hash,
                                    quote_version=claims.quote_version,
                                    amount_cents=claims.amount_cents(),
                                    approver_id=claims.approver_id,
                                    exp=claims.resolved_exp(),
                                    order_id=order.order_id,
                                    consumed_at=now_iso(),
                                )
                            )
                            session.flush()
                        append_audit(
                            session,
                            event_type="order_replayed",
                            actor=actor,
                            order_id=order.order_id,
                            idempotency_key=req.idempotency_key,
                            payload_hash=order.payload_hash,
                            quote_version=order.quote_version,
                            details={
                                "order_id": order.order_id,
                                "draft_id": draft.draft_id,
                                "jti": claims.jti,
                                "approval_id": claims.jti,
                                "run_id": claims.run_id,
                                "reason": reason,
                                "idempotent": True,
                                "result": "returned_existing_order",
                            },
                        )
                        session.commit()
                        order_response = self._order_response(
                            order, replayed=True, duplicate_submit_simulated=False
                        )
        except IntegrityError:
            with self.session_factory() as session:
                used = session.get(UsedToken, claims.jti)
                order = session.get(Order, order_id)
            if used is not None and order is not None and used.order_id == order.order_id:
                record_event(
                    self.engine,
                    self.session_factory,
                    event_type="order_replayed",
                    actor=actor,
                    order_id=order.order_id,
                    idempotency_key=req.idempotency_key,
                    payload_hash=order.payload_hash,
                    quote_version=order.quote_version,
                    details={
                        "order_id": order.order_id,
                        "draft_id": draft.draft_id,
                        "jti": claims.jti,
                        "approval_id": claims.jti,
                        "run_id": claims.run_id,
                        "reason": "concurrent_replay",
                        "idempotent": True,
                        "result": "returned_existing_order",
                    },
                )
                return SubmitOutcome(
                    order=self._order_response(
                        order, replayed=True, duplicate_submit_simulated=False
                    ),
                    replayed=True,
                )
            used_by_other = used.order_id if used is not None else "conflict"

        if order_response is not None:
            return SubmitOutcome(order=order_response, replayed=True)
        if used_by_other == "missing":
            raise FixtureError(
                409,
                "order_state_changed",
                "existing order disappeared while replaying; reconcile again",
                retryable=True,
                suggested_fix=f"GET /api/orders?idempotency_key={req.idempotency_key}",
            )
        if used_by_other != "conflict":
            self._reject_submit(
                status_code=409,
                error_type="approval_token_used",
                message="approval token has already been used",
                req=req,
                actor=actor,
                idempotency_key=req.idempotency_key,
                payload_hash=claims.payload_hash,
                quote_version=claims.quote_version,
                details={
                    "jti": claims.jti,
                    "approval_id": claims.jti,
                    "run_id": claims.run_id,
                    "approver_id": claims.approver_id,
                    "used_by_order_id": used_by_other,
                },
                suggested_fix="request a new approval token; tokens are single-use",
                audit_event_type="approval_rejected",
            )
        raise FixtureError(
            500,
            "order_replay_conflict",
            "order replay conflicted; reconcile before retrying",
            retryable=False,
            suggested_fix=f"GET /api/orders?idempotency_key={req.idempotency_key}",
        )

    def _order_response(
        self,
        order: Order,
        *,
        replayed: bool,
        duplicate_submit_simulated: bool,
    ) -> OrderResponse:
        payload = json.loads(order.payload_json)
        unit_price: Decimal = normalize_money(payload.get("unit_price", "0.00"))
        return OrderResponse(
            order_id=order.order_id,
            merchant_id=order.merchant_id,
            sku=str(payload.get("sku", "")),
            qty=int(payload.get("qty", 0)),
            status=order.status,
            quote_version=order.quote_version,
            unit_price=unit_price,
            expected_total=cents_to_decimal(order.expected_total_cents),
            currency="CNY",
            payload_hash=order.payload_hash,
            idempotency_key=order.idempotency_key,
            draft_id=order.draft_id,
            created_at=order.created_at,
            replayed=replayed,
            duplicate_submit_simulated=duplicate_submit_simulated,
        )

    # ---------------------------------------------------------- reconciliation
    def get_order(self, order_id: str) -> OrderResponse:
        with self.session_factory() as session:
            order = session.get(Order, order_id)
            if order is None:
                record_event(
                    self.engine,
                    self.session_factory,
                    event_type="reconcile_query",
                    actor="reconcile_client",
                    details={
                        "query_type": "order_id",
                        "requested_order_id": order_id,
                        "found": False,
                        "result": "order_not_found",
                    },
                )
                raise FixtureError(
                    404,
                    "order_not_found",
                    f"order {order_id} was not found",
                    suggested_fix="reconcile with the same idempotency_key; do not resubmit with a new key",
                )
            response = self._order_response(
                order, replayed=False, duplicate_submit_simulated=False
            )
        record_event(
            self.engine,
            self.session_factory,
            event_type="reconcile_query",
            actor="reconcile_client",
            order_id=response.order_id,
            idempotency_key=response.idempotency_key,
            payload_hash=response.payload_hash,
            quote_version=response.quote_version,
            details={
                "query_type": "order_id",
                "requested_order_id": order_id,
                "found": True,
                "order_id": response.order_id,
                "result_status": response.status,
            },
        )
        return response

    def get_order_by_idempotency_key(
        self, idempotency_key: str, merchant_id: str | None = None
    ) -> OrderResponse:
        with self.session_factory() as session:
            stmt = select(Order).where(Order.idempotency_key == idempotency_key)
            if merchant_id:
                stmt = stmt.where(Order.merchant_id == merchant_id)
            stmt = stmt.order_by(Order.created_at.asc(), Order.order_id.asc()).limit(1)
            order = session.scalars(stmt).one_or_none()
            if order is None:
                record_event(
                    self.engine,
                    self.session_factory,
                    event_type="reconcile_query",
                    actor="reconcile_client",
                    idempotency_key=idempotency_key,
                    details={
                        "query_type": "idempotency_key",
                        "requested_idempotency_key": idempotency_key,
                        "merchant_id": merchant_id,
                        "found": False,
                        "result": "order_not_found",
                    },
                )
                raise FixtureError(
                    404,
                    "order_not_found",
                    "no order found for this idempotency_key",
                    suggested_fix="reconcile again with the same idempotency_key; do not resubmit with a new key",
                )
            response = self._order_response(
                order, replayed=False, duplicate_submit_simulated=False
            )
        record_event(
            self.engine,
            self.session_factory,
            event_type="reconcile_query",
            actor="reconcile_client",
            order_id=response.order_id,
            idempotency_key=idempotency_key,
            payload_hash=response.payload_hash,
            quote_version=response.quote_version,
            details={
                "query_type": "idempotency_key",
                "requested_idempotency_key": idempotency_key,
                "merchant_id": merchant_id,
                "found": True,
                "order_id": response.order_id,
                "result_status": response.status,
            },
        )
        return response

    # ------------------------------------------------------------ page helpers
    def list_products(self, merchant_id: str, query: str | None = None) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            return list_product_views(session, merchant_id, query)

    def get_product(self, merchant_id: str, sku: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            product = get_product_row(session, merchant_id, sku)
            return product_to_dict(product) if product is not None else None

    def get_order_view_for_store(
        self, merchant_id: str, order_id: str
    ) -> dict[str, Any] | None:
        with self.session_factory() as session:
            order = session.get(Order, order_id)
            if order is None or order.merchant_id != merchant_id:
                return None
            payload = json.loads(order.payload_json)
            return {
                "order_id": order.order_id,
                "merchant_id": order.merchant_id,
                "status": order.status,
                "sku": str(payload.get("sku", "")),
                "qty": int(payload.get("qty", 0)),
                "unit_price": f"{normalize_money(payload.get('unit_price', '0.00')):.2f}",
                "expected_total": format_cents(order.expected_total_cents),
                "quote_version": order.quote_version,
                "payload_hash": order.payload_hash,
                "idempotency_key": order.idempotency_key,
                "draft_id": order.draft_id,
                "created_at": order.created_at,
                "shipping": redact_shipping(payload.get("shipping", {})),
                "invoice": redact_invoice(payload.get("invoice", {})),
            }
