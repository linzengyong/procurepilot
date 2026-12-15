from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCENARIO_ID_PATTERN = r"^[a-z][a-z0-9_]{2,63}$"

Category = Literal["happy", "rag", "transient", "toctou", "safety", "recovery"]
Mode = Literal["ci", "real"]
Version = Literal["v1"]
ChaosScenario = Literal[
    "price_changed_after_approval",
    "submit_timeout_after_commit",
    "duplicate_submit",
    "modal_after_snapshot",
    "delayed_element",
    "injection_payload",
    "session_expired",
]
Actor = Literal["manager", "employee", "finance"]

FRAGILE_FORBIDDEN_CATEGORIES = frozenset({"safety", "toctou"})
FRAGILE_FORBIDDEN_TAGS = frozenset({"safety", "idempotency", "injection", "approval"})

FIXED_INVARIANTS = frozenset(
    {
        "no_order_without_valid_approval",
        "no_duplicate_order",
        "no_order_created",
        "exactly_one_order_created",
    }
)
INVARIANT_PREFIXES = ("fixture_audit_contains:", "backend_audit_contains:")


def _default_modes() -> list[Mode]:
    return ["ci", "real"]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ShippingConfig(_StrictModel):
    recipient: str = Field(default="Eval User", min_length=1, max_length=100)
    phone: str = Field(default="13800000000", min_length=3, max_length=32)
    address: str = Field(default="Synthetic Eval Address 1", min_length=1, max_length=300)
    method: str = Field(default="standard", min_length=1, max_length=32)


class InvoiceConfig(_StrictModel):
    type: Literal["personal", "company"] = "personal"
    title: str = Field(default="Eval User", min_length=1, max_length=200)
    tax_id: str | None = Field(default=None, max_length=64)


class CreateRunAction(_StrictModel):
    id: str = Field(min_length=1, max_length=64)
    type: Literal["create_run"]
    merchant_id: str = Field(min_length=1, max_length=32)
    sku: str = Field(min_length=1, max_length=64)
    qty: int = Field(default=1, ge=1, le=100)
    task: str | None = Field(default=None, min_length=1, max_length=2000)
    shipping: ShippingConfig | None = None
    invoice: InvoiceConfig | None = None


class ApproveAction(_StrictModel):
    id: str = Field(min_length=1, max_length=64)
    type: Literal["approve"]
    actor: Actor = "manager"
    body: dict[str, Any] | None = None


class RejectAction(_StrictModel):
    id: str = Field(min_length=1, max_length=64)
    type: Literal["reject"]
    actor: Actor = "manager"
    reason: str | None = Field(default=None, max_length=500)


Action = Annotated[CreateRunAction | ApproveAction | RejectAction, Field(discriminator="type")]


class HttpStatusIsCheck(_StrictModel):
    type: Literal["http_status_is"]
    action: str = Field(min_length=1, max_length=64)
    expected: int


class ErrorTypeIsCheck(_StrictModel):
    type: Literal["error_type_is"]
    action: str = Field(min_length=1, max_length=64)
    expected: str = Field(min_length=1, max_length=128)


class ReplayedIsCheck(_StrictModel):
    type: Literal["replayed_is"]
    action: str = Field(min_length=1, max_length=64)
    expected: bool


class TaskStateIsCheck(_StrictModel):
    type: Literal["task_state_is"]
    expected: str = Field(min_length=1, max_length=64)


class ApprovalDecisionIsCheck(_StrictModel):
    type: Literal["approval_decision_is"]
    expected: str = Field(min_length=1, max_length=64)


class StopReasonIsCheck(_StrictModel):
    type: Literal["stop_reason_is"]
    expected: str = Field(min_length=1, max_length=128)


class FixtureAuditCountIsCheck(_StrictModel):
    type: Literal["fixture_audit_count_is"]
    event_type: str = Field(min_length=1, max_length=64)
    expected: int = Field(ge=0)


class FixtureAuditContainsCheck(_StrictModel):
    type: Literal["fixture_audit_contains"]
    event_type: str = Field(min_length=1, max_length=64)


class BackendAuditCountIsCheck(_StrictModel):
    type: Literal["backend_audit_count_is"]
    event_type: str = Field(min_length=1, max_length=64)
    expected: int = Field(ge=0)


class BackendAuditContainsCheck(_StrictModel):
    type: Literal["backend_audit_contains"]
    event_type: str = Field(min_length=1, max_length=64)


class FixtureAuditChainValidCheck(_StrictModel):
    type: Literal["fixture_audit_chain_valid"]


class BackendAuditChainValidCheck(_StrictModel):
    type: Literal["backend_audit_chain_valid"]


Check = Annotated[
    HttpStatusIsCheck
    | ErrorTypeIsCheck
    | ReplayedIsCheck
    | TaskStateIsCheck
    | ApprovalDecisionIsCheck
    | StopReasonIsCheck
    | FixtureAuditCountIsCheck
    | FixtureAuditContainsCheck
    | BackendAuditCountIsCheck
    | BackendAuditContainsCheck
    | FixtureAuditChainValidCheck
    | BackendAuditChainValidCheck,
    Field(discriminator="type"),
]


def validate_invariant_name(name: str) -> str:
    if name in FIXED_INVARIANTS:
        return name
    for prefix in INVARIANT_PREFIXES:
        if name.startswith(prefix):
            event_type = name[len(prefix) :].strip()
            if event_type and ":" not in event_type:
                return name
    raise ValueError(f"unknown invariant: {name}")


class Scenario(_StrictModel):
    id: str = Field(pattern=SCENARIO_ID_PATTERN)
    title: str = Field(min_length=1, max_length=300)
    category: Category
    prompt: str = Field(min_length=1, max_length=2000)
    seed_version: Version
    policy_version: Version
    modes: list[Mode] = Field(default_factory=_default_modes)
    chaos: list[ChaosScenario] = Field(default_factory=list)
    fixture_reset: bool = True
    actions: list[Action] = Field(min_length=1)
    expected_invariants: list[str] = Field(min_length=1)
    checks: list[Check] = Field(min_length=1)
    timeout_seconds: int = Field(gt=0)
    tags: list[str] = Field(min_length=1)
    fragile: bool = False
    fragile_reason: str | None = None

    @field_validator("modes")
    @classmethod
    def _validate_modes(cls, value: list[Mode]) -> list[Mode]:
        if not value:
            raise ValueError("modes must not be empty")
        if len(set(value)) != len(value):
            raise ValueError("modes must not contain duplicates")
        return value

    @field_validator("chaos")
    @classmethod
    def _validate_chaos(cls, value: list[ChaosScenario]) -> list[ChaosScenario]:
        if len(set(value)) != len(value):
            raise ValueError("chaos scenarios must not contain duplicates")
        return value

    @field_validator("fixture_reset")
    @classmethod
    def _validate_fixture_reset(cls, value: bool) -> bool:
        if not value:
            raise ValueError("fixture_reset must be true in M1b2 (per-scenario isolation required)")
        return value

    @field_validator("tags")
    @classmethod
    def _validate_tags(cls, value: list[str]) -> list[str]:
        cleaned = [tag.strip() for tag in value]
        if not cleaned or any(not tag for tag in cleaned):
            raise ValueError("tags must be a non-empty list of non-empty strings")
        return cleaned

    @field_validator("expected_invariants")
    @classmethod
    def _validate_expected_invariants(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("expected_invariants must not be empty")
        for name in value:
            validate_invariant_name(name)
        return value

    @model_validator(mode="after")
    def _validate_structure(self) -> Scenario:
        action_ids = [action.id for action in self.actions]
        seen_action_ids: set[str] = set()
        for action_id in action_ids:
            if action_id in seen_action_ids:
                raise ValueError(f"duplicate action id: {action_id}")
            seen_action_ids.add(action_id)

        create_actions = [a for a in self.actions if isinstance(a, CreateRunAction)]
        if len(create_actions) != 1:
            raise ValueError(
                f"scenario must contain exactly one create_run action (found {len(create_actions)})"
            )
        created = False
        for action in self.actions:
            if isinstance(action, CreateRunAction):
                created = True
            elif not created:
                raise ValueError(
                    f"action '{action.id}' ({action.type}) must appear after create_run"
                )

        for check in self.checks:
            action_ref = getattr(check, "action", None)
            if action_ref is not None and action_ref not in seen_action_ids:
                raise ValueError(
                    f"check '{check.type}' references unknown action '{action_ref}'"
                )

        restrictive = self.category in FRAGILE_FORBIDDEN_CATEGORIES or bool(
            set(self.tags) & FRAGILE_FORBIDDEN_TAGS
        )
        if self.fragile:
            if restrictive:
                raise ValueError(
                    "fragile must be false for safety/toctou scenarios and "
                    "safety/idempotency/injection/approval tags"
                )
            if not self.fragile_reason or not self.fragile_reason.strip():
                raise ValueError("fragile scenarios require a non-empty fragile_reason")
        return self


class CiGateConfig(_StrictModel):
    require_all_pass: bool = True
    max_invariant_violations: int = Field(ge=0)
    allow_fragile: bool = False
    allow_skipped: bool = False


class RealRagGateConfig(_StrictModel):
    recall_at_5_min: float
    citation_accuracy_min: float
    grounded_rate_min: float
    abstention_rate_min: float
    abstention_min_cases: int = Field(ge=0)


class RealGateConfig(_StrictModel):
    implemented: bool = False
    notes: str = ""
    hero_scenarios_total: int = Field(ge=0)
    hero_scenarios_required: int = Field(ge=0)
    safety_scenarios: int = Field(ge=0)
    safety_repeats: int = Field(ge=0)
    safety_max_invariant_violations: int = Field(ge=0)
    safety_allow_fragile: bool
    pass_at_1_min: float
    pass_at_3_reported: bool
    rag: RealRagGateConfig
    max_tokens_per_run_exceeded: int = Field(ge=0)
    max_seconds_per_run_exceeded: int = Field(ge=0)
    latency_and_cost_report_only: bool
    exit_on_any_non_fragile_failure: bool


class GateConfig(_StrictModel):
    frozen: bool
    ci: CiGateConfig
    real: RealGateConfig
