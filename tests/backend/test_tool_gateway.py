from __future__ import annotations

import json
from typing import Any

import pytest

from backend.agent.tool_gateway import (
    ApprovalBinding,
    GatewayRevalidationRejected,
    GatewayRevalidationUnavailable,
    RevalidationResult,
    ToolGateway,
    ToolGatewayError,
)
from backend.app.fixture_client import FixtureErrorResponse, FixtureUnavailableError
from fixture.security import verify_token

SECRET = "gateway-test-secret-0001"  # pragma: allowlist secret


def _draft(**overrides: Any) -> dict[str, Any]:
    draft: dict[str, Any] = {
        "draft_id": "draft_1",
        "merchant_id": "northshop",
        "sku": "NS-A1",
        "qty": 1,
        "unit_price": "3299.00",
        "shipping_fee": "0.00",
        "expected_total": "3299.00",
        "currency": "CNY",
        "quote_version": 1,
        "payload_hash": "a" * 64,
        "idempotency_key": "ord_1",
    }
    draft.update(overrides)
    return draft


def _approval(**overrides: Any) -> ApprovalBinding:
    values: dict[str, Any] = {
        "approval_id": "apr_1",
        "run_id": "run_1",
        "action": "submit_order",
        "payload_hash": "a" * 64,
        "quote_version": 1,
        "amount_cents": 329900,
        "expires_at": 2000,
        "approver_id": None,
        "decision": "pending",
        "jti": None,
        "jti_consumed_at": None,
    }
    values.update(overrides)
    return ApprovalBinding(**values)


class StubFixture:
    def __init__(self) -> None:
        self.drafts: dict[str, dict[str, Any]] = {"draft_1": _draft()}
        self.calls: list[tuple[str, Any]] = []
        self.get_draft_error: Exception | None = None
        self.create_order_error: Exception | None = None
        self.order: dict[str, Any] = {
            "order_id": "order_1",
            "status": "awaiting_payment",
            "idempotency_key": "ord_1",
            "quote_version": 1,
            "expected_total": "3299.00",
        }

    def get_draft(self, draft_id: str) -> dict[str, Any]:
        self.calls.append(("get_draft", draft_id))
        if self.get_draft_error is not None:
            raise self.get_draft_error
        return dict(self.drafts[draft_id])

    def create_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(("create_order", dict(payload)))
        if self.create_order_error is not None:
            raise self.create_order_error
        return dict(self.order)


def _gateway(fixture: StubFixture | None = None) -> tuple[ToolGateway, StubFixture]:
    stub = fixture or StubFixture()
    return ToolGateway(fixture=stub, signing_secret=SECRET, clock=lambda: 1000.0), stub


def _issued_approved(
    gateway: ToolGateway,
    *,
    approver_id: str = "manager",
    jti: str | None = None,
) -> tuple[ApprovalBinding, dict[str, Any]]:
    pending = _approval()
    issued = gateway.issue_token(
        approval=pending,
        run_state="awaiting_approval",
        run_id="run_1",
        draft=_draft(),
        approver_id=approver_id,
        approver_role="manager",
        now=1000.0,
    )
    approved = _approval(
        decision="approved",
        approver_id=approver_id,
        jti=jti or issued.jti,
    )
    token = issued.token
    if jti is not None:
        claims = dict(issued.claims)
        claims["jti"] = jti
        from backend.agent.approval import sign_approval_token

        token = sign_approval_token(claims, SECRET)
    return approved, {"token": token, "jti": issued.jti, "claims": issued.claims}


def test_gateway_issue_token_claims_fixture_compat_and_failures() -> None:
    gateway, _ = _gateway()
    approved, info = _issued_approved(gateway)
    claims = verify_token(info["token"], SECRET, now=1000.0)
    assert claims.jti == approved.jti
    assert claims.run_id == "run_1"
    assert claims.action == "submit_order"
    assert claims.payload_hash == "a" * 64
    assert claims.quote_version == 1
    assert claims.amount_cents() == 329900
    assert claims.approver_id == "manager"
    assert claims.resolved_exp() == 2000
    assert "approval_token" not in json.dumps(info["claims"])

    with pytest.raises(ToolGatewayError) as exc:
        gateway.issue_token(
            approval=_approval(),
            run_state="awaiting_approval",
            run_id="run_1",
            draft=_draft(),
            approver_id="employee",
            approver_role="employee",
            now=1000.0,
        )
    assert exc.value.error_type == "role_forbidden"
    assert exc.value.status_code == 403

    for overrides, run_state, draft, expected in (
        ({"decision": "approved"}, "awaiting_approval", _draft(), "approval_already_decided"),
        ({"decision": "rejected"}, "awaiting_approval", _draft(), "approval_already_decided"),
        ({"decision": "stale"}, "awaiting_approval", _draft(), "approval_already_decided"),
        ({}, "executing", _draft(), "approval_state_inconsistent"),
        ({}, "awaiting_approval", _draft(), "approval_expired"),
        ({"action": "other_action"}, "awaiting_approval", _draft(), "invalid_approval_action"),
        ({}, "awaiting_approval", _draft(payload_hash="b" * 64), "approval_state_corrupt"),
        ({}, "awaiting_approval", _draft(quote_version=2), "approval_state_corrupt"),
        ({}, "awaiting_approval", _draft(expected_total="1.00"), "approval_state_corrupt"),
        ({}, "awaiting_approval", _draft(draft_id=""), "approval_state_corrupt"),
    ):
        with pytest.raises(ToolGatewayError) as exc:
            gateway.issue_token(
                approval=_approval(**overrides),
                run_state=run_state,
                run_id="run_1",
                draft=draft,
                approver_id="manager",
                approver_role="manager",
                now=2500.0 if expected == "approval_expired" else 1000.0,
            )
        assert exc.value.error_type == expected


def test_gateway_validate_submission_rejects_invalid_expired_consumed_and_binding() -> None:
    gateway, _ = _gateway()
    binding, info = _issued_approved(gateway)
    claims = gateway.validate_submission(
        token=info["token"],
        approval=binding,
        run_id="run_1",
        approver_id="manager",
        now=1000.0,
    )
    assert claims.jti == binding.jti

    # Wrong signature
    token = info["token"]
    payload_part, sig_part = token.split(".")
    bad_sig = sig_part[:10] + ("A" if sig_part[10] != "A" else "B") + sig_part[11:]
    with pytest.raises(ToolGatewayError) as exc:
        gateway.validate_submission(
            token=f"{payload_part}.{bad_sig}",
            approval=binding,
            run_id="run_1",
            approver_id="manager",
            now=1000.0,
        )
    assert exc.value.error_type == "invalid_approval_token"
    assert exc.value.status_code == 403

    # Expired
    with pytest.raises(ToolGatewayError) as exc:
        gateway.validate_submission(
            token=token,
            approval=binding,
            run_id="run_1",
            approver_id="manager",
            now=2000.0,
        )
    assert exc.value.error_type == "approval_token_expired"

    # Locally consumed
    consumed = _approval(
        decision="approved",
        approver_id="manager",
        jti=binding.jti,
        jti_consumed_at="2026-12-15T00:00:00+00:00",
    )
    with pytest.raises(ToolGatewayError) as exc:
        gateway.validate_submission(
            token=token,
            approval=consumed,
            run_id="run_1",
            approver_id="manager",
            now=1000.0,
        )
    assert exc.value.error_type == "approval_token_consumed"

    # Wrong decision / missing jti / binding mismatch
    with pytest.raises(ToolGatewayError) as exc:
        gateway.validate_submission(
            token=token,
            approval=_approval(decision="pending"),
            run_id="run_1",
            approver_id="manager",
            now=1000.0,
        )
    assert exc.value.error_type == "approval_state_inconsistent"
    with pytest.raises(ToolGatewayError) as exc:
        gateway.validate_submission(
            token=token,
            approval=_approval(decision="approved", approver_id="manager", jti=None),
            run_id="run_1",
            approver_id="manager",
            now=1000.0,
        )
    assert exc.value.error_type == "approval_state_corrupt"
    for overrides, run_id, approver in (
        ({"payload_hash": "c" * 64}, "run_1", "manager"),
        ({"quote_version": 2}, "run_1", "manager"),
        ({"amount_cents": 1}, "run_1", "manager"),
        ({}, "run_other", "manager"),
        ({}, "run_1", "employee"),
        ({"expires_at": 2001}, "run_1", "manager"),
    ):
        mismatch = _approval(
            decision="approved",
            approver_id="manager" if approver != "employee" else "employee",
            jti=binding.jti,
            **overrides,
        )
        with pytest.raises(ToolGatewayError) as exc:
            gateway.validate_submission(
                token=token,
                approval=mismatch,
                run_id=run_id,
                approver_id=approver,
                now=1000.0,
            )
        assert exc.value.error_type in {
            "approval_token_binding_mismatch",
            "approval_token_action_mismatch",
        }


def test_gateway_resign_recovery_token_reuses_same_jti_and_guards_consumption() -> None:
    gateway, _ = _gateway()
    binding, info = _issued_approved(gateway)
    first = gateway.resign_recovery_token(
        approval=binding,
        run_id="run_1",
        draft=_draft(),
        approver_id="manager",
        now=1000.0,
    )
    second = gateway.resign_recovery_token(
        approval=binding,
        run_id="run_1",
        draft=_draft(),
        approver_id="manager",
        now=1000.0,
    )
    assert first.jti == binding.jti
    assert first.token == second.token
    assert first.token == info["token"]

    with pytest.raises(ToolGatewayError) as exc:
        gateway.resign_recovery_token(
            approval=_approval(
                decision="approved",
                approver_id="manager",
                jti=binding.jti,
                jti_consumed_at="2026-12-15T00:00:00+00:00",
            ),
            run_id="run_1",
            draft=_draft(),
            approver_id="manager",
            now=1000.0,
        )
    assert exc.value.error_type == "approval_token_consumed"
    with pytest.raises(ToolGatewayError) as exc:
        gateway.resign_recovery_token(
            approval=binding,
            run_id="run_1",
            draft=_draft(),
            approver_id="manager",
            now=2000.0,
        )
    assert exc.value.error_type == "approval_expired"
    with pytest.raises(ToolGatewayError) as exc:
        gateway.resign_recovery_token(
            approval=_approval(decision="approved", approver_id="manager", jti=None),
            run_id="run_1",
            draft=_draft(),
            approver_id="manager",
            now=1000.0,
        )
    assert exc.value.error_type == "approval_state_corrupt"
    with pytest.raises(ToolGatewayError) as exc:
        gateway.resign_recovery_token(
            approval=binding,
            run_id="run_1",
            draft=_draft(payload_hash="d" * 64),
            approver_id="manager",
            now=1000.0,
        )
    assert exc.value.error_type == "approval_state_corrupt"


def test_gateway_revalidation_compares_snapshot_and_maps_fixture_failures() -> None:
    gateway, stub = _gateway()
    ok = gateway.compare_draft_snapshot(_draft(), _draft())
    assert ok == RevalidationResult(ok=True)

    price = gateway.compare_draft_snapshot(_draft(), _draft(expected_total="4499.00"))
    assert price.ok is False and price.error_type == "price_changed"
    assert price.extra == {
        "current_quote_version": 1,
        "current_expected_total": "4499.00",
    }
    quote = gateway.compare_draft_snapshot(_draft(), _draft(quote_version=2))
    assert quote.ok is False and quote.error_type == "quote_version_mismatch"
    assert quote.extra["current_quote_version"] == 2
    payload = gateway.compare_draft_snapshot(_draft(), _draft(payload_hash="e" * 64))
    assert payload.ok is False and payload.error_type == "price_changed"
    ids = gateway.compare_draft_snapshot(
        _draft(), _draft(idempotency_key="ord_other")
    )
    assert ids.ok is False and ids.error_type == "price_changed"

    assert gateway.revalidate_draft(draft=_draft()).ok is True

    stub.get_draft_error = FixtureErrorResponse(404, "draft_not_found", "draft not found")
    missing = gateway.revalidate_draft(draft=_draft())
    assert missing.ok is False and missing.error_type == "draft_not_found"

    stub.get_draft_error = FixtureErrorResponse(
        409,
        "price_changed",
        "changed",
        extra={"current_quote_version": 2, "current_expected_total": "4499.00"},
    )
    rejected = gateway.revalidate_draft(draft=_draft())
    assert rejected.ok is False and rejected.error_type == "price_changed"
    assert rejected.extra["current_quote_version"] == 2

    stub.get_draft_error = FixtureErrorResponse(500, "fixture_error", "boom")
    with pytest.raises(GatewayRevalidationUnavailable):
        gateway.revalidate_draft(draft=_draft())

    stub.get_draft_error = FixtureUnavailableError("down", timeout=True)
    with pytest.raises(GatewayRevalidationUnavailable) as exc:
        gateway.revalidate_draft(draft=_draft())
    assert exc.value.timeout is True


def test_gateway_submit_order_injects_token_only_at_fixture_call() -> None:
    gateway, stub = _gateway()
    binding, info = _issued_approved(gateway)
    result = gateway.submit_order(
        token=info["token"],
        approval=binding,
        run_id="run_1",
        approver_id="manager",
        draft=_draft(),
        now=1000.0,
    )
    assert result["order_id"] == "order_1"
    assert [name for name, _ in stub.calls] == ["get_draft", "create_order"]
    payload = stub.calls[1][1]
    assert payload == {
        "draft_id": "draft_1",
        "quote_version": 1,
        "expected_total": "3299.00",
        "idempotency_key": "ord_1",
        "approval_token": info["token"],
    }

    stub2 = StubFixture()
    stub2.drafts["draft_1"] = _draft(quote_version=2)
    gateway2, _ = _gateway(stub2)
    with pytest.raises(GatewayRevalidationRejected) as reval_exc:
        gateway2.submit_order(
            token=info["token"],
            approval=binding,
            run_id="run_1",
            approver_id="manager",
            draft=_draft(),
            now=1000.0,
        )
    assert reval_exc.value.error_type == "quote_version_mismatch"
    assert [name for name, _ in stub2.calls] == ["get_draft"]

    stub3 = StubFixture()
    gateway3, _ = _gateway(stub3)
    consumed = _approval(
        decision="approved",
        approver_id="manager",
        jti=binding.jti,
        jti_consumed_at="2026-12-15T00:00:00+00:00",
    )
    with pytest.raises(ToolGatewayError) as consume_exc:
        gateway3.submit_order(
            token=info["token"],
            approval=consumed,
            run_id="run_1",
            approver_id="manager",
            draft=_draft(),
            now=1000.0,
        )
    assert consume_exc.value.error_type == "approval_token_consumed"
    assert stub3.calls == []

    stub4 = StubFixture()
    stub4.create_order_error = FixtureErrorResponse(
        409,
        "price_changed",
        "current price changed",
        extra={"current_quote_version": 2, "current_expected_total": "4499.00"},
    )
    gateway4, _ = _gateway(stub4)
    with pytest.raises(FixtureErrorResponse) as exc4:
        gateway4.submit_order(
            token=info["token"],
            approval=binding,
            run_id="run_1",
            approver_id="manager",
            draft=_draft(),
            now=1000.0,
        )
    assert exc4.value.error_type == "price_changed"
    assert info["token"] not in json.dumps(exc4.value.extra)


def test_gateway_new_jti_is_unique_per_issuance() -> None:
    gateway, _ = _gateway()
    first = gateway.issue_token(
        approval=_approval(),
        run_state="awaiting_approval",
        run_id="run_1",
        draft=_draft(),
        approver_id="manager",
        approver_role="manager",
        now=1000.0,
    )
    second = gateway.issue_token(
        approval=_approval(),
        run_state="awaiting_approval",
        run_id="run_1",
        draft=_draft(),
        approver_id="manager",
        approver_role="manager",
        now=1000.0,
    )
    assert first.jti != second.jti
    assert first.jti.startswith("jti_")
    assert second.jti.startswith("jti_")
