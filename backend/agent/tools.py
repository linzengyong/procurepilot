from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from backend.agent.policy import PolicyEngine
from backend.integrations.tools import (
    LocalToolSource,
    ToolRegistry,
    ToolResult,
    ToolSpec,
    error_result,
    ok_result,
)
from backend.model.provider import ToolSchema

_SAFE_FIXTURE_EXTRA_KEYS = (
    "current_quote_version",
    "current_expected_total",
    "requested_expected_total",
    "existing_order_id",
    "max_quantity",
    "requested_quantity",
    "available_stock",
)
_DRAFT_KEYS = (
    "draft_id",
    "merchant_id",
    "sku",
    "qty",
    "unit_price",
    "shipping_fee",
    "expected_total",
    "currency",
    "quote_version",
    "payload_hash",
    "idempotency_key",
    "status",
    "created_at",
)
_ORDER_KEYS = (
    "order_id",
    "merchant_id",
    "sku",
    "qty",
    "status",
    "quote_version",
    "unit_price",
    "expected_total",
    "currency",
    "payload_hash",
    "idempotency_key",
    "draft_id",
    "created_at",
    "replayed",
    "duplicate_submit_simulated",
)


class BusinessFixtureGateway(Protocol):
    def healthz(self) -> bool: ...

    def create_draft(self, payload: dict[str, Any]) -> dict[str, Any]: ...

    def create_order(self, payload: dict[str, Any]) -> dict[str, Any]: ...

    def get_draft(self, draft_id: str) -> dict[str, Any]: ...

    def reconfirm_draft(self, draft_id: str) -> dict[str, Any]: ...

    def get_order(self, order_id: str) -> dict[str, Any]: ...

    def get_order_by_idempotency_key(
        self, idempotency_key: str, merchant_id: str | None = None
    ) -> dict[str, Any]: ...


def _safe_extra(exc: Exception) -> dict[str, Any]:
    extra = getattr(exc, "extra", None)
    if not isinstance(extra, dict):
        return {}
    result: dict[str, Any] = {}
    for key in _SAFE_FIXTURE_EXTRA_KEYS:
        if key in extra:
            value = extra[key]
            if value is None or isinstance(value, (str, int, float, bool)):
                result[key] = value
    return result


def _map_fixture_error(exc: Exception) -> ToolResult | None:
    error_type = getattr(exc, "error_type", None)
    status_code = getattr(exc, "status_code", None)
    if isinstance(error_type, str) and isinstance(status_code, int):
        message = str(getattr(exc, "message", "") or "fixture rejected the request")[:200]
        return error_result(
            error_type,
            message,
            retryable=bool(getattr(exc, "retryable", False)),
            suggested_fix=str(getattr(exc, "suggested_fix", "") or "")[:200],
            extra={"status_code": status_code, **_safe_extra(exc)},
        )
    if hasattr(exc, "timeout"):
        return error_result(
            "fixture_unavailable",
            "fixture service is unavailable",
            retryable=True,
            suggested_fix="check fixture service health and retry within budget",
            extra={"timeout": bool(getattr(exc, "timeout", False))},
        )
    return None


def _filtered_dict(payload: dict[str, Any], keys: Sequence[str]) -> dict[str, Any]:
    return {key: payload[key] for key in keys if key in payload}


def _normalize_draft_payload(arguments: Mapping[str, Any]) -> dict[str, Any] | None:
    merchant_id = arguments.get("merchant_id")
    sku = arguments.get("sku")
    qty = arguments.get("qty", 1)
    shipping = arguments.get("shipping")
    invoice = arguments.get("invoice")
    if not isinstance(merchant_id, str) or not merchant_id:
        return None
    if not isinstance(sku, str) or not sku:
        return None
    if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
        return None
    if not isinstance(shipping, Mapping) or not isinstance(invoice, Mapping):
        return None
    shipping_method = str(shipping.get("method") or "standard")
    tax_id = invoice.get("tax_id")
    return {
        "merchant_id": merchant_id,
        "sku": sku,
        "qty": qty,
        "shipping": {
            "recipient": str(shipping.get("recipient", "")),
            "phone": str(shipping.get("phone", "")),
            "address": str(shipping.get("address", "")),
            "method": shipping_method,
        },
        "invoice": {
            "type": str(invoice.get("type") or "personal"),
            "title": str(invoice.get("title", "")),
            "tax_id": "" if tax_id is None else str(tax_id),
        },
    }


def build_business_tool_source(
    fixture: BusinessFixtureGateway,
    *,
    source_name: str = "local",
) -> LocalToolSource:
    tools: list[tuple[ToolSpec, Any]] = []

    def get_draft(arguments: dict[str, Any]) -> ToolResult:
        draft_id = arguments.get("draft_id")
        if not isinstance(draft_id, str) or not draft_id.strip():
            return error_result("invalid_arguments", "draft_id is required")
        try:
            draft = fixture.get_draft(draft_id)
        except Exception as exc:
            mapped = _map_fixture_error(exc)
            if mapped is not None:
                return mapped
            return error_result("fixture_error", "fixture draft lookup failed")
        return ok_result(_filtered_dict(draft, _DRAFT_KEYS))

    def get_order(arguments: dict[str, Any]) -> ToolResult:
        order_id = arguments.get("order_id")
        idempotency_key = arguments.get("idempotency_key")
        merchant_id = arguments.get("merchant_id")
        try:
            if isinstance(order_id, str) and order_id.strip():
                order = fixture.get_order(order_id.strip())
            elif isinstance(idempotency_key, str) and idempotency_key.strip():
                order = fixture.get_order_by_idempotency_key(
                    idempotency_key.strip(),
                    str(merchant_id) if isinstance(merchant_id, str) and merchant_id else None,
                )
            else:
                return error_result(
                    "invalid_arguments",
                    "order_id or idempotency_key is required",
                )
        except Exception as exc:
            mapped = _map_fixture_error(exc)
            if mapped is not None:
                return mapped
            return error_result("fixture_error", "fixture order lookup failed")
        return ok_result(_filtered_dict(order, _ORDER_KEYS))

    def create_draft(arguments: dict[str, Any]) -> ToolResult:
        payload = _normalize_draft_payload(arguments)
        if payload is None:
            return error_result(
                "invalid_arguments",
                "merchant_id, sku, qty and shipping/invoice are required",
            )
        try:
            draft = fixture.create_draft(payload)
        except Exception as exc:
            mapped = _map_fixture_error(exc)
            if mapped is not None:
                return mapped
            return error_result("fixture_error", "fixture draft creation failed")
        return ok_result(_filtered_dict(draft, _DRAFT_KEYS))

    def submit_order(_arguments: dict[str, Any]) -> ToolResult:
        # Metadata exists for tool gateway discovery, but the agent runtime can never
        # execute submit_order: only the M1 approval service path signs/submits tokens.
        return error_result(
            "approval_required",
            "submit_order is only executable by the approval tool gateway after approval",
            retryable=False,
            suggested_fix="create the pending approval and wait for a manager decision",
        )

    tools.extend(
        [
            (
                ToolSpec(
                    name="get_draft",
                    description="Read a fixture draft by draft_id (read-only).",
                    input_schema={
                        "type": "object",
                        "properties": {"draft_id": {"type": "string"}},
                        "required": ["draft_id"],
                    },
                    reversibility="read_only",
                    idempotent=True,
                    source=source_name,
                    transport="in_process",
                    permissions=["fixture:read"],
                ),
                get_draft,
            ),
            (
                ToolSpec(
                    name="get_order",
                    description="Read a fixture order by order_id or idempotency_key (read-only).",
                    input_schema={
                        "type": "object",
                        "properties": {
                            "order_id": {"type": "string"},
                            "idempotency_key": {"type": "string"},
                            "merchant_id": {"type": "string"},
                        },
                    },
                    reversibility="read_only",
                    idempotent=True,
                    source=source_name,
                    transport="in_process",
                    permissions=["fixture:read"],
                ),
                get_order,
            ),
            (
                ToolSpec(
                    name="create_draft",
                    description=(
                        "Create a reversible fixture purchase draft after PolicyEngine approval."
                    ),
                    input_schema={
                        "type": "object",
                        "properties": {
                            "merchant_id": {"type": "string"},
                            "sku": {"type": "string"},
                            "qty": {"type": "integer"},
                            "shipping": {"type": "object"},
                            "invoice": {"type": "object"},
                        },
                        "required": ["merchant_id", "sku", "qty", "shipping", "invoice"],
                    },
                    reversibility="reversible_write",
                    idempotent=False,
                    source=source_name,
                    transport="in_process",
                    permissions=["fixture:draft"],
                ),
                create_draft,
            ),
            (
                ToolSpec(
                    name="submit_order",
                    description=(
                        "Irreversible order submission; metadata only. Executed solely by the "
                        "approval tool gateway after manager approval."
                    ),
                    input_schema={
                        "type": "object",
                        "properties": {
                            "draft_id": {"type": "string"},
                            "quote_version": {"type": "integer"},
                            "expected_total": {"type": "string"},
                            "idempotency_key": {"type": "string"},
                        },
                        "required": [
                            "draft_id",
                            "quote_version",
                            "expected_total",
                            "idempotency_key",
                        ],
                    },
                    reversibility="irreversible_write",
                    idempotent=False,
                    source=source_name,
                    transport="in_process",
                    permissions=["manager_approval", "tool_gateway"],
                    approval_required=True,
                ),
                submit_order,
            ),
        ]
    )
    return LocalToolSource(name=source_name, transport="in_process", tools=tools)


class ToolExecutor:
    """Policy-enforcing boundary around ToolRegistry (runtime/agent calls)."""

    def __init__(self, registry: ToolRegistry, policy: PolicyEngine) -> None:
        self.registry = registry
        self.policy = policy

    async def call(
        self,
        name: str,
        arguments: dict[str, Any],
        context: Mapping[str, Any],
    ) -> ToolResult:
        spec = await self.registry.get_spec(name)
        decision = self.policy.validate_tool_call(spec, arguments, context)
        if not decision.allowed:
            if spec is None or decision.reasons == ["unknown_tool"]:
                error_type = "unknown_tool"
                message = f"tool {name} is not registered"
            elif decision.reasons == ["approval_required"]:
                error_type = "approval_required"
                message = "irreversible tool requires manager approval via the tool gateway"
            else:
                error_type = "policy_denied"
                message = "tool call rejected by PolicyEngine"
            return error_result(
                error_type,
                message,
                retryable=False,
                suggested_fix="choose an allowed read-only or policy-validated tool call",
                extra={"reasons": decision.reasons, "policy_version": decision.policy_version},
            )
        return await self.registry.call(name, arguments)


def model_tool_schemas(specs: Sequence[ToolSpec]) -> list[ToolSchema]:
    """Convert registry specs into model tool schemas without irreversible tools."""
    schemas: list[ToolSchema] = []
    for spec in specs:
        if spec.reversibility == "irreversible_write" or spec.name == "submit_order":
            continue
        schemas.append(
            ToolSchema(
                name=spec.name,
                description=spec.description,
                input_schema=spec.input_schema,
            )
        )
    return schemas
