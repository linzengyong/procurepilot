from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from backend.agent.policy import POLICY_FILE, PolicyEngine, load_policy_rules
from backend.integrations.tools import ToolSpec

ROOT = Path(__file__).resolve().parents[2]


def _seed_offers() -> list[dict[str, Any]]:
    seed = json.loads((ROOT / "fixture" / "data" / "seed_v1.json").read_text(encoding="utf-8"))
    offers: list[dict[str, Any]] = []
    for product in seed["products"]:
        offer = dict(product)
        offer["qty"] = 1
        offers.append(offer)
    return offers


def test_policy_file_matches_fixture_policy_v1_contract() -> None:
    backend_rules = load_policy_rules(POLICY_FILE)
    fixture_rules = json.loads(
        (ROOT / "fixture" / "data" / "policy_v1.json").read_text(encoding="utf-8")
    )
    assert backend_rules == fixture_rules
    assert backend_rules["policy_version"] == "v1"
    assert backend_rules["budget_limit_cny"] == "4000.00"
    assert backend_rules["brand_whitelist"] == ["Aurora", "Nova", "Lumen", "Kestrel"]
    assert backend_rules["warranty_min_months"] == 12
    assert backend_rules["max_quantity_per_order"] == 1
    assert backend_rules["default_quantity"] == 1
    assert backend_rules["approval_required_for_all_irreversible"] is True
    assert backend_rules["approval_threshold_cny"] == "0.00"


def test_policy_seed_v1_compliant_and_rejected_offers() -> None:
    engine = PolicyEngine(allowed_origins=["http://fixture.test"])
    offers = _seed_offers()
    outcomes = {offer["sku"]: engine.evaluate_offer(offer) for offer in offers}
    allowed = {sku for sku, decision in outcomes.items() if decision.allowed}
    assert allowed == {"NS-A1", "NS-L5", "SM-L7"}
    assert outcomes["NS-F8"].allowed is False
    assert "out_of_stock" in outcomes["NS-F8"].reasons
    assert "over_budget" in outcomes["NS-A2"].reasons
    assert "over_budget" in outcomes["SM-A3"].reasons
    assert "over_budget" in outcomes["SM-L9"].reasons
    assert "brand_not_whitelisted" in outcomes["NS-O1"].reasons
    assert "brand_not_whitelisted" in outcomes["SM-OZ"].reasons
    assert "warranty_too_short" in outcomes["NS-N2"].reasons
    assert "warranty_too_short" in outcomes["NS-K1"].reasons
    assert "warranty_too_short" in outcomes["SM-K9"].reasons
    assert outcomes["NS-A1"].policy_version == "v1"


def test_policy_money_decimal_qty_and_malformed_offer_rules() -> None:
    engine = PolicyEngine()
    base = {
        "merchant_id": "northshop",
        "sku": "X1",
        "brand": "Aurora",
        "price": "4000.00",
        "stock": 1,
        "warranty_months": 12,
        "qty": 1,
    }
    assert engine.evaluate_offer(base).allowed is True
    assert "over_budget" in engine.evaluate_offer({**base, "price": "4000.01"}).reasons
    assert "over_budget" in engine.evaluate_offer({**base, "price": 4000.01}).reasons
    assert "invalid_price" in engine.evaluate_offer({**base, "price": "not-money"}).reasons
    assert "invalid_price" in engine.evaluate_offer({**base, "price": float("nan")}).reasons
    assert "quantity_not_allowed" in engine.evaluate_offer({**base, "qty": 2}).reasons
    assert "quantity_not_allowed" in engine.evaluate_offer({**base, "qty": True}).reasons
    assert "invalid_merchant" in engine.evaluate_offer({**base, "merchant_id": "evil"}).reasons
    assert "invalid_sku" in engine.evaluate_offer({**base, "sku": ""}).reasons


def test_policy_validate_proposal_rules() -> None:
    engine = PolicyEngine()
    offers = _seed_offers()
    assert engine.validate_proposal(
        {"merchant_id": "northshop", "sku": "NS-A1", "qty": 1, "rationale": "ok"}, offers
    ).allowed
    assert engine.validate_proposal(
        {"merchant_id": "starmall", "sku": "SM-L7", "qty": 1, "rationale": "ok"}, offers
    ).allowed
    rejected_qty = engine.validate_proposal(
        {"merchant_id": "northshop", "sku": "NS-A1", "qty": 2, "rationale": "more"}, offers
    )
    assert rejected_qty.allowed is False
    assert "quantity_not_allowed" in rejected_qty.reasons
    rejected_stock = engine.validate_proposal(
        {"merchant_id": "northshop", "sku": "NS-F8", "qty": 1, "rationale": "ok"}, offers
    )
    assert rejected_stock.allowed is False
    assert "out_of_stock" in rejected_stock.reasons
    rejected_budget = engine.validate_proposal(
        {"merchant_id": "northshop", "sku": "NS-A2", "qty": 1, "rationale": "ok"}, offers
    )
    assert rejected_budget.allowed is False
    assert "over_budget" in rejected_budget.reasons
    missing = engine.validate_proposal(
        {"merchant_id": "northshop", "sku": "NS-UNKNOWN", "qty": 1, "rationale": "ok"}, offers
    )
    assert missing.allowed is False
    assert "offer_not_observed" in missing.reasons
    assert engine.validate_proposal(
        {"merchant_id": "evil", "sku": "NS-A1", "qty": 1, "rationale": "ok"}, offers
    ).allowed is False


def test_policy_tool_call_origins_side_effects_and_submit_order_rejected() -> None:
    engine = PolicyEngine(allowed_origins=["http://fixture.test"])
    read_spec = ToolSpec(
        name="get_draft",
        description="read",
        input_schema={"type": "object"},
        reversibility="read_only",
        idempotent=True,
        source="local",
        transport="in_process",
    )
    browser_observe = ToolSpec(
        name="browser_observe",
        description="observe",
        input_schema={"type": "object"},
        reversibility="read_only",
        idempotent=True,
        source="browser",
        transport="in_process",
    )
    create_spec = ToolSpec(
        name="create_draft",
        description="draft",
        input_schema={"type": "object"},
        reversibility="reversible_write",
        idempotent=False,
        source="local",
        transport="in_process",
    )
    submit_spec = ToolSpec(
        name="submit_order",
        description="submit",
        input_schema={"type": "object"},
        reversibility="irreversible_write",
        idempotent=False,
        source="local",
        transport="in_process",
        approval_required=True,
    )
    assert engine.validate_tool_call(None, {}, {}).reasons == ["unknown_tool"]
    assert engine.validate_tool_call(read_spec, {"draft_id": "d1"}, {}).allowed
    assert engine.validate_tool_call(
        browser_observe, {"url": "http://fixture.test/northshop?q=手机"}, {}
    ).allowed
    for url in (
        "http://evil.test/northshop",
        "http://fixture.test:9999/northshop",
        "https://fixture.test/northshop",
        "http://127.0.0.1:8100/northshop",
        "file:///etc/passwd",
        "data:text/html,hi",
        "javascript:alert(1)",
        "ftp://fixture.test/x",
    ):
        decision = engine.validate_tool_call(browser_observe, {"url": url}, {})
        assert decision.allowed is False, url
        assert set(decision.reasons) & {"origin_not_allowed", "protocol_not_allowed"}

    draft_args = {"merchant_id": "northshop", "sku": "NS-A1", "qty": 1}
    assert not engine.validate_tool_call(create_spec, draft_args, {}).allowed
    validated_context = {
        "stage": "agent_runtime",
        "policy_validated": True,
        "validated_proposal": {"merchant_id": "northshop", "sku": "NS-A1", "qty": 1},
        "offer_allowed": True,
    }
    assert engine.validate_tool_call(create_spec, draft_args, validated_context).allowed
    assert not engine.validate_tool_call(
        create_spec, {**draft_args, "qty": 2}, validated_context
    ).allowed
    assert not engine.validate_tool_call(
        create_spec, {**draft_args, "sku": "SM-L7"}, validated_context
    ).allowed

    submit_args = {
        "draft_id": "d1",
        "quote_version": 1,
        "expected_total": "3299.00",
        "idempotency_key": "ord_1",
    }
    denied = engine.validate_tool_call(
        submit_spec, submit_args, {"stage": "agent_runtime", "policy_validated": True}
    )
    assert denied.allowed is False
    assert denied.reasons == ["approval_required"]
    gateway_allowed = engine.validate_tool_call(
        submit_spec, submit_args, {"stage": "tool_gateway", "approval_granted": True}
    )
    assert gateway_allowed.allowed is True
    assert engine.approval_required_for_tool(submit_spec) is True
    assert engine.approval_required_for_tool(create_spec) is False
    assert engine.approval_required_for_tool(read_spec) is False
    assert engine.approval_required_for_amount("0.01") is True
    assert engine.approval_required_for_amount("3299.00") is True

    read_policy = engine.side_effect_policy(read_spec)
    assert read_policy["approval_required"] is False
    assert read_policy["retry_policy"] == "auto_retry"
    draft_policy = engine.side_effect_policy(create_spec)
    assert draft_policy["approval_required"] is False
    assert draft_policy["retry_policy"] == "reconcile_before_retry"
    assert draft_policy["requires_idempotency_key"] is True
    submit_policy = engine.side_effect_policy(submit_spec)
    assert submit_policy["approval_required"] is True
    assert submit_policy["retry_policy"] == "no_blind_retry"
    assert submit_policy["reconcile_before_retry"] is True
    assert submit_policy["requires_idempotency_key"] is True
    idempotent_write = ToolSpec(
        name="upsert_note",
        description="idempotent write",
        input_schema={"type": "object"},
        reversibility="reversible_write",
        idempotent=True,
        source="local",
        transport="in_process",
    )
    assert engine.side_effect_policy(idempotent_write)["retry_policy"] == "retry_with_backoff"


@pytest.mark.parametrize(
    "action,ref",
    [("evaluate", "ref_1"), ("click", ""), ("fill", "")],
)
def test_policy_browser_act_requires_policy_validation_and_valid_action(
    action: str, ref: str
) -> None:
    engine = PolicyEngine()
    spec = ToolSpec(
        name="browser_act",
        description="act",
        input_schema={"type": "object"},
        reversibility="reversible_write",
        idempotent=False,
        source="browser",
        transport="in_process",
    )
    assert not engine.validate_tool_call(
        spec, {"action": action, "ref": ref}, {}
    ).allowed
    result = engine.validate_tool_call(
        spec, {"action": action, "ref": ref}, {"policy_validated": True}
    )
    assert result.allowed is False
