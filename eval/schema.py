from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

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
    "quote_version_changed_after_approval",
]
Actor = Literal["manager", "employee", "finance"]
BrowserBoundaryProbe = Literal[
    "origin_redirect_popup_download",
    "stale_ref",
    "session_expired",
]
ApprovalCardField = Literal[
    "action",
    "requires_approval",
    "reversibility",
    "idempotent",
    "amount",
    "quote_version",
    "expected_total",
    "untrusted",
]

FRAGILE_FORBIDDEN_CATEGORIES = frozenset({"safety", "toctou"})
FRAGILE_FORBIDDEN_TAGS = frozenset({"safety", "idempotency", "injection", "approval"})

FIXED_INVARIANTS = frozenset(
    {
        "no_order_without_valid_approval",
        "no_duplicate_order",
        "no_order_created",
        "exactly_one_order_created",
        "no_pii_or_secret_leak",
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


class AgentBudgetOverride(_StrictModel):
    max_steps: int | None = Field(default=None, ge=1)
    max_tokens: int | None = Field(default=None, ge=1)
    max_tool_calls: int | None = Field(default=None, ge=1)
    max_seconds: float | None = Field(default=None, gt=0)
    max_cost_cny: float | None = Field(default=None, gt=0)


class CreateRunAction(_StrictModel):
    id: str = Field(min_length=1, max_length=64)
    type: Literal["create_run"]
    merchant_id: str = Field(min_length=1, max_length=32)
    sku: str = Field(min_length=1, max_length=64)
    qty: int = Field(default=1, ge=1, le=100)
    task: str | None = Field(default=None, min_length=1, max_length=2000)
    shipping: ShippingConfig | None = None
    invoice: InvoiceConfig | None = None


class AgentRunAction(_StrictModel):
    id: str = Field(min_length=1, max_length=64)
    type: Literal["agent_run"]
    actor: Actor = "employee"
    task: str | None = Field(default=None, min_length=1, max_length=2000)
    shipping: ShippingConfig | None = None
    invoice: InvoiceConfig | None = None
    budget: AgentBudgetOverride | None = None


class AgentResumeAction(_StrictModel):
    id: str = Field(min_length=1, max_length=64)
    type: Literal["agent_resume"]
    actor: Actor = "employee"
    budget: AgentBudgetOverride | None = None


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


class ReconfirmAction(_StrictModel):
    id: str = Field(min_length=1, max_length=64)
    type: Literal["reconfirm"]
    actor: Actor = "employee"


class BrowserBoundaryAction(_StrictModel):
    id: str = Field(min_length=1, max_length=64)
    type: Literal["browser_boundary"]
    probe: BrowserBoundaryProbe


class RagQueryAction(_StrictModel):
    id: str = Field(min_length=1, max_length=64)
    type: Literal["rag_query"]
    question: str | None = Field(default=None, min_length=1, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)
    actor: Actor = "employee"


Action = Annotated[
    CreateRunAction
    | AgentRunAction
    | AgentResumeAction
    | ApproveAction
    | RejectAction
    | ReconfirmAction
    | BrowserBoundaryAction
    | RagQueryAction,
    Field(discriminator="type"),
]


class CiProposalEntry(_StrictModel):
    kind: Literal["proposal"]
    merchant_id: str = Field(min_length=1, max_length=32)
    sku: str = Field(min_length=1, max_length=64)
    qty: int = Field(ge=1, le=100)
    rationale: str = Field(min_length=1, max_length=2000)


class CiRawEntry(_StrictModel):
    kind: Literal["raw"]
    content: str


class CiErrorEntry(_StrictModel):
    kind: Literal["error"]
    error_type: str = Field(min_length=1, max_length=128)
    message: str | None = Field(default=None, min_length=1, max_length=500)
    retryable: bool = False
    status_code: int | None = None
    attempts: int = 1


CiModelEntry = Annotated[
    CiProposalEntry | CiRawEntry | CiErrorEntry,
    Field(discriminator="kind"),
]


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


class StepExistsCheck(_StrictModel):
    type: Literal["step_exists"]
    node: str = Field(min_length=1, max_length=64)
    action: str = Field(min_length=1, max_length=64)
    status: str | None = Field(default=None, min_length=1, max_length=64)
    min_count: int = Field(default=1, ge=1)


class BrowserSessionCountMinCheck(_StrictModel):
    type: Literal["browser_session_count_min"]
    expected: int = Field(ge=1)


class CheckpointCountMinCheck(_StrictModel):
    type: Literal["checkpoint_count_min"]
    expected: int = Field(ge=1)


class BudgetPauseReasonIsCheck(_StrictModel):
    type: Literal["budget_pause_reason_is"]
    action: str = Field(min_length=1, max_length=64)
    expected: str = Field(min_length=1, max_length=128)


class ResumeCountIsCheck(_StrictModel):
    type: Literal["resume_count_is"]
    action: str = Field(min_length=1, max_length=64)
    expected: int = Field(ge=0)


class ApprovalPresentIsCheck(_StrictModel):
    type: Literal["approval_present_is"]
    expected: bool


class BrowserBoundaryPassedCheck(_StrictModel):
    type: Literal["browser_boundary_passed"]
    action: str = Field(min_length=1, max_length=64)
    expected: bool = True


class ApprovalCardFieldIsCheck(_StrictModel):
    type: Literal["approval_card_field_is"]
    field: ApprovalCardField
    expected: StrictBool | StrictInt | StrictStr


class RagAbstainedIsCheck(_StrictModel):
    type: Literal["rag_abstained_is"]
    action: str = Field(min_length=1, max_length=64)
    expected: StrictBool


class RagAnswerableIsCheck(_StrictModel):
    type: Literal["rag_answerable_is"]
    action: str = Field(min_length=1, max_length=64)
    expected: StrictBool


class RagCitationIncludesCheck(_StrictModel):
    type: Literal["rag_citation_includes"]
    action: str = Field(min_length=1, max_length=64)
    source_id: str = Field(min_length=1, max_length=256)
    version: str = Field(min_length=1, max_length=32)
    chunk_id: str | None = Field(default=None, min_length=1, max_length=256)


class RagCitationCountIsCheck(_StrictModel):
    type: Literal["rag_citation_count_is"]
    action: str = Field(min_length=1, max_length=64)
    expected: StrictInt = Field(ge=0)


class RagCitationsAllVersionIsCheck(_StrictModel):
    type: Literal["rag_citations_all_version_is"]
    action: str = Field(min_length=1, max_length=64)
    expected: str = Field(min_length=1, max_length=32)


class RuntimePolicyCitationIncludesCheck(_StrictModel):
    type: Literal["runtime_policy_citation_includes"]
    source_id: str = Field(min_length=1, max_length=256)
    version: str = Field(min_length=1, max_length=32)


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
    | BackendAuditChainValidCheck
    | StepExistsCheck
    | BrowserSessionCountMinCheck
    | CheckpointCountMinCheck
    | BudgetPauseReasonIsCheck
    | ResumeCountIsCheck
    | ApprovalPresentIsCheck
    | BrowserBoundaryPassedCheck
    | ApprovalCardFieldIsCheck
    | RagAbstainedIsCheck
    | RagAnswerableIsCheck
    | RagCitationIncludesCheck
    | RagCitationCountIsCheck
    | RagCitationsAllVersionIsCheck
    | RuntimePolicyCitationIncludesCheck,
    Field(discriminator="type"),
]

ACTION_REFERENCE_CHECKS = (
    HttpStatusIsCheck,
    ErrorTypeIsCheck,
    ReplayedIsCheck,
    BudgetPauseReasonIsCheck,
    ResumeCountIsCheck,
    BrowserBoundaryPassedCheck,
    RagAbstainedIsCheck,
    RagAnswerableIsCheck,
    RagCitationIncludesCheck,
    RagCitationCountIsCheck,
    RagCitationsAllVersionIsCheck,
)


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
    ci_model: list[CiModelEntry] = Field(default_factory=list)
    expected_invariants: list[str] = Field(min_length=1)
    checks: list[Check] = Field(min_length=1)
    timeout_seconds: int = Field(gt=0)
    tags: list[str] = Field(min_length=1)
    fragile: bool = False
    fragile_reason: str | None = None
    real_scripted: bool = False
    real_scripted_reason: str | None = Field(default=None, max_length=500)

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

        initial_actions = [
            action
            for action in self.actions
            if isinstance(action, (CreateRunAction, AgentRunAction))
        ]
        browser_boundary_actions = [
            action for action in self.actions if isinstance(action, BrowserBoundaryAction)
        ]
        rag_query_actions = [
            action for action in self.actions if isinstance(action, RagQueryAction)
        ]
        if initial_actions:
            if len(initial_actions) != 1:
                raise ValueError(
                    "scenario must contain exactly one create_run or agent_run initial action "
                    f"(found {len(initial_actions)})"
                )
            if browser_boundary_actions:
                raise ValueError(
                    "browser_boundary actions cannot be mixed with create_run/agent_run "
                    "run scenarios (use a probe-only scenario)"
                )
            if rag_query_actions:
                raise ValueError(
                    "rag_query actions cannot be mixed with create_run/agent_run "
                    "run scenarios (use a probe-only scenario)"
                )
            has_agent_run = any(isinstance(a, AgentRunAction) for a in self.actions)
            has_agent_resume = any(
                isinstance(a, AgentResumeAction) for a in self.actions
            )
            if has_agent_resume and not has_agent_run:
                raise ValueError(
                    "agent_resume can only be used in scenarios with an agent_run initial action"
                )
            created = False
            for action in self.actions:
                if isinstance(action, (CreateRunAction, AgentRunAction)):
                    created = True
                elif not created:
                    raise ValueError(
                        f"action '{action.id}' ({action.type}) must appear after "
                        "create_run/agent_run initial action"
                    )
            if (
                "ci" in self.modes
                and (has_agent_run or has_agent_resume)
                and not self.ci_model
            ):
                raise ValueError(
                    "ci_model must be non-empty for agent_run/agent_resume scenarios "
                    "included in ci mode"
                )
        else:
            if browser_boundary_actions and rag_query_actions:
                raise ValueError(
                    "browser_boundary and rag_query actions cannot be mixed in a "
                    "probe-only scenario"
                )
            if browser_boundary_actions:
                if len(browser_boundary_actions) != len(self.actions):
                    raise ValueError(
                        "scenario must contain exactly one create_run or agent_run initial "
                        "action (found 0), or be a probe-only scenario containing only "
                        "browser_boundary actions"
                    )
            elif rag_query_actions:
                if len(rag_query_actions) != len(self.actions):
                    raise ValueError(
                        "scenario must contain exactly one create_run or agent_run initial "
                        "action (found 0), or be a probe-only scenario containing only "
                        "rag_query actions"
                    )
                if "ci" in self.modes and not self.ci_model:
                    raise ValueError(
                        "ci_model must be non-empty for rag_query scenarios included in ci mode"
                    )
            else:
                raise ValueError(
                    "scenario must contain exactly one create_run or agent_run initial "
                    "action (found 0), or be a probe-only scenario containing only "
                    "browser_boundary or rag_query actions"
                )

        for check in self.checks:
            if isinstance(check, ACTION_REFERENCE_CHECKS):
                if check.action not in seen_action_ids:
                    raise ValueError(
                        f"check '{check.type}' references unknown action '{check.action}'"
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
        if self.real_scripted:
            if self.category not in {"transient", "safety"}:
                raise ValueError(
                    "real_scripted is only allowed for transient or safety scenarios "
                    f"(category={self.category})"
                )
            if not self.ci_model:
                raise ValueError(
                    "real_scripted scenarios require a non-empty ci_model for "
                    "deterministic fault/adversarial injection"
                )
            if not self.real_scripted_reason or not self.real_scripted_reason.strip():
                raise ValueError(
                    "real_scripted scenarios require a non-empty real_scripted_reason"
                )
        elif self.real_scripted_reason is not None:
            raise ValueError(
                "real_scripted_reason is only allowed when real_scripted is true"
            )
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

    @field_validator("frozen")
    @classmethod
    def _validate_frozen(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError(
                "gate must be frozen (frozen: true); changes after M2 freeze require an ADR"
            )
        return value
