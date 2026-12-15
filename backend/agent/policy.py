from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.agent.canonical import normalize_money
from backend.agent.origins import FORBIDDEN_SCHEMES, exact_origin_allowed, normalize_origin

POLICY_VERSION = "v1"
POLICY_FILE = Path(__file__).resolve().parent / "policies" / "policy_v1.json"
KNOWN_MERCHANTS = frozenset({"northshop", "starmall"})
_URL_KEYS = frozenset(
    {"url", "href", "source_url", "origin", "redirect_url", "base_url", "target_url"}
)


class PolicyDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: bool
    reasons: list[str] = Field(default_factory=list)
    policy_version: str = POLICY_VERSION
    offer: dict[str, Any] | None = None


def load_policy_rules(path: Path | None = None) -> dict[str, Any]:
    policy_path = path or POLICY_FILE
    raw = json.loads(policy_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("policy file must contain a JSON object")
    return raw


def _rejected(*reasons: str, offer: dict[str, Any] | None = None) -> PolicyDecision:
    return PolicyDecision(
        allowed=False,
        reasons=list(reasons),
        policy_version=POLICY_VERSION,
        offer=offer,
    )


class PolicyEngine:
    """Deterministic v1 procurement policy; LLM output is only an untrusted proposal."""

    version = POLICY_VERSION

    def __init__(
        self,
        *,
        policy_path: Path | None = None,
        allowed_origins: Sequence[str] | frozenset[str] | set[str] | None = None,
    ) -> None:
        rules = load_policy_rules(policy_path)
        if str(rules.get("policy_version")) != POLICY_VERSION:
            raise ValueError(f"unsupported policy version: {rules.get('policy_version')}")
        self.rules = rules
        self.budget_limit_cny = normalize_money(rules["budget_limit_cny"])
        self.brand_whitelist = tuple(str(b) for b in rules["brand_whitelist"])
        self.warranty_min_months = int(rules["warranty_min_months"])
        self.max_quantity_per_order = int(rules["max_quantity_per_order"])
        self.default_quantity = int(rules["default_quantity"])
        self.approval_required_for_all_irreversible = bool(
            rules["approval_required_for_all_irreversible"]
        )
        self.approval_threshold_cny = normalize_money(rules["approval_threshold_cny"])
        self.allowed_origins = frozenset(
            origin for origin in (normalize_origin(o) for o in (allowed_origins or ())) if origin
        )

    def policy_summary(self) -> dict[str, Any]:
        return {
            "policy_version": self.version,
            "currency": str(self.rules.get("currency") or "CNY"),
            "budget_limit_cny": f"{self.budget_limit_cny:.2f}",
            "brand_whitelist": list(self.brand_whitelist),
            "warranty_min_months": self.warranty_min_months,
            "max_quantity_per_order": self.max_quantity_per_order,
            "default_quantity": self.default_quantity,
            "approval_required_for_all_irreversible": (
                self.approval_required_for_all_irreversible
            ),
            "approval_threshold_cny": f"{self.approval_threshold_cny:.2f}",
        }

    # ------------------------------------------------------------------ offers
    def evaluate_offer(self, offer: Mapping[str, Any]) -> PolicyDecision:
        reasons: list[str] = []
        normalized = dict(offer)
        if not isinstance(offer.get("merchant_id"), str) or not offer["merchant_id"].strip():
            reasons.append("invalid_merchant")
        elif offer["merchant_id"] not in KNOWN_MERCHANTS:
            reasons.append("invalid_merchant")
        if not isinstance(offer.get("sku"), str) or not offer["sku"].strip():
            reasons.append("invalid_sku")

        try:
            price = normalize_money(offer.get("price"))
        except (ValueError, TypeError):
            reasons.append("invalid_price")
            price = None
        if price is not None and price > self.budget_limit_cny:
            reasons.append("over_budget")

        brand = offer.get("brand")
        if not isinstance(brand, str) or brand.strip() not in self.brand_whitelist:
            reasons.append("brand_not_whitelisted")

        warranty = offer.get("warranty_months")
        if isinstance(warranty, bool) or not isinstance(warranty, int):
            reasons.append("invalid_warranty")
        elif warranty < self.warranty_min_months:
            reasons.append("warranty_too_short")

        stock = offer.get("stock")
        if isinstance(stock, bool) or not isinstance(stock, int):
            reasons.append("invalid_stock")
        elif stock <= 0:
            reasons.append("out_of_stock")

        raw_qty = offer.get("qty", self.default_quantity)
        if isinstance(raw_qty, bool) or not isinstance(raw_qty, int):
            reasons.append("quantity_not_allowed")
            qty = None
        else:
            qty = raw_qty
        if qty is not None and qty != self.max_quantity_per_order:
            reasons.append("quantity_not_allowed")
        if (
            qty is not None
            and isinstance(stock, int)
            and not isinstance(stock, bool)
            and stock > 0
            and qty > stock
        ):
            reasons.append("insufficient_stock")

        if price is not None:
            normalized["price"] = f"{price:.2f}"
        if reasons:
            return _rejected(*reasons, offer=normalized)
        return PolicyDecision(
            allowed=True,
            reasons=[],
            policy_version=self.version,
            offer=normalized,
        )

    def validate_proposal(
        self,
        proposal: Mapping[str, Any],
        offers: Sequence[Mapping[str, Any]],
    ) -> PolicyDecision:
        reasons: list[str] = []
        merchant_id = proposal.get("merchant_id")
        sku = proposal.get("sku")
        qty = proposal.get("qty", self.default_quantity)
        if not isinstance(merchant_id, str) or not merchant_id.strip():
            reasons.append("invalid_merchant")
        elif merchant_id not in KNOWN_MERCHANTS:
            reasons.append("invalid_merchant")
        if not isinstance(sku, str) or not sku.strip():
            reasons.append("invalid_sku")
        if isinstance(qty, bool) or not isinstance(qty, int):
            reasons.append("quantity_not_allowed")
        elif qty != self.max_quantity_per_order:
            reasons.append("quantity_not_allowed")
        if reasons:
            return _rejected(*reasons)

        matched: Mapping[str, Any] | None = None
        for offer in offers:
            if offer.get("merchant_id") == merchant_id and offer.get("sku") == sku:
                matched = offer
                break
        if matched is None:
            return _rejected("offer_not_observed")
        offer_for_eval = dict(matched)
        offer_for_eval["qty"] = qty
        decision = self.evaluate_offer(offer_for_eval)
        if not decision.allowed:
            return PolicyDecision(
                allowed=False,
                reasons=decision.reasons,
                policy_version=self.version,
                offer=decision.offer,
            )
        return decision

    # -------------------------------------------------------------- tool calls
    def _validate_arguments(self, arguments: Mapping[str, Any]) -> list[str]:
        reasons: list[str] = []

        def walk(value: Any, key: str | None) -> None:
            if isinstance(value, Mapping):
                for child_key, child in value.items():
                    walk(child, str(child_key))
                return
            if isinstance(value, (list, tuple)):
                for item in value:
                    walk(item, key)
                return
            if not isinstance(value, str):
                return
            stripped = value.strip()
            lowered = stripped.lower()
            scheme = lowered.split(":", 1)[0] if ":" in lowered else ""
            if scheme in FORBIDDEN_SCHEMES or lowered.startswith(("file:", "data:", "javascript:")):
                reasons.append("protocol_not_allowed")
                return
            if key is not None and key.lower() in _URL_KEYS:
                if not exact_origin_allowed(stripped, self.allowed_origins):
                    reasons.append("origin_not_allowed")

        walk(arguments, None)
        return sorted(set(reasons))

    def validate_tool_call(
        self,
        spec: Any,
        arguments: Mapping[str, Any],
        context: Mapping[str, Any],
    ) -> PolicyDecision:
        if spec is None:
            return _rejected("unknown_tool")
        name = str(getattr(spec, "name", ""))
        reversibility = str(getattr(spec, "reversibility", ""))
        if not name or reversibility not in {"read_only", "reversible_write", "irreversible_write"}:
            return _rejected("invalid_tool_spec")

        reasons = self._validate_arguments(arguments)
        if reasons:
            return _rejected(*reasons)

        if reversibility == "irreversible_write" or name == "submit_order":
            approved = context.get("approval_granted") is True
            stage = context.get("stage")
            if not (approved and stage == "tool_gateway"):
                return _rejected("approval_required")
            return PolicyDecision(allowed=True, reasons=[], policy_version=self.version)

        if reversibility == "read_only":
            return PolicyDecision(allowed=True, reasons=[], policy_version=self.version)

        # reversible_write: allowed only after deterministic policy validation by the runtime.
        if context.get("policy_validated") is not True:
            return _rejected("policy_validation_required")
        if name == "create_draft":
            proposal = context.get("validated_proposal")
            if not isinstance(proposal, Mapping):
                return _rejected("policy_validation_required")
            qty = arguments.get("qty", self.default_quantity)
            if isinstance(qty, bool) or not isinstance(qty, int) or qty != self.max_quantity_per_order:
                return _rejected("quantity_not_allowed")
            if arguments.get("merchant_id") != proposal.get("merchant_id"):
                return _rejected("proposal_mismatch")
            if arguments.get("sku") != proposal.get("sku"):
                return _rejected("proposal_mismatch")
            if context.get("offer_allowed") is False:
                return _rejected("policy_rejected")
        if name == "browser_act":
            action = arguments.get("action")
            if action not in {"click", "fill"}:
                return _rejected("invalid_action")
            if not isinstance(arguments.get("ref"), str) or not str(arguments.get("ref")).strip():
                return _rejected("invalid_ref")
        return PolicyDecision(allowed=True, reasons=[], policy_version=self.version)

    # --------------------------------------------------------------- metadata
    def side_effect_policy(self, spec: Any) -> dict[str, Any]:
        """Map reversibility x idempotency to approval/retry policy (contract §8.1)."""
        reversibility = str(getattr(spec, "reversibility", ""))
        idempotent = bool(getattr(spec, "idempotent", False))
        if reversibility == "read_only":
            return {
                "reversibility": reversibility,
                "idempotent": idempotent,
                "approval_required": False,
                "retry_policy": "auto_retry",
                "reconcile_before_retry": False,
                "requires_idempotency_key": False,
            }
        if reversibility == "reversible_write":
            if idempotent:
                return {
                    "reversibility": reversibility,
                    "idempotent": True,
                    "approval_required": False,
                    "retry_policy": "retry_with_backoff",
                    "reconcile_before_retry": False,
                    "requires_idempotency_key": False,
                }
            return {
                "reversibility": reversibility,
                "idempotent": False,
                "approval_required": False,
                "retry_policy": "reconcile_before_retry",
                "reconcile_before_retry": True,
                "requires_idempotency_key": True,
            }
        if reversibility == "irreversible_write":
            return {
                "reversibility": reversibility,
                "idempotent": idempotent,
                "approval_required": self.approval_required_for_all_irreversible,
                "retry_policy": "no_blind_retry",
                "reconcile_before_retry": True,
                "requires_idempotency_key": True,
            }
        return {
            "reversibility": reversibility,
            "idempotent": idempotent,
            "approval_required": True,
            "retry_policy": "deny",
            "reconcile_before_retry": True,
            "requires_idempotency_key": True,
        }

    def approval_required_for_tool(self, spec: Any) -> bool:
        reversibility = str(getattr(spec, "reversibility", ""))
        if reversibility == "irreversible_write":
            return self.approval_required_for_all_irreversible
        return False

    def approval_required_for_amount(self, amount: Any) -> bool:
        price = normalize_money(amount)
        if self.approval_required_for_all_irreversible:
            return True
        return price >= self.approval_threshold_cny
