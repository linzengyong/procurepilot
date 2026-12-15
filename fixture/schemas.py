from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator

from fixture.canonical import format_money, normalize_money

MoneyStr = Annotated[
    Decimal,
    PlainSerializer(lambda value: format_money(value), return_type=str, when_used="json"),
]


class ShippingInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    recipient: str = Field(min_length=1, max_length=100)
    phone: str = Field(min_length=3, max_length=32)
    address: str = Field(min_length=1, max_length=300)
    method: str = Field(default="standard", min_length=1, max_length=32)


class InvoiceInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    type: Literal["personal", "company"] = "personal"
    title: str = Field(min_length=1, max_length=200)
    tax_id: str | None = Field(default=None, max_length=64)


class DraftCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchant_id: str = Field(min_length=1, max_length=32)
    sku: str = Field(min_length=1, max_length=64)
    qty: int = Field(default=1, ge=1, le=100)
    shipping: ShippingInput
    invoice: InvoiceInput


class DraftResponse(BaseModel):
    draft_id: str
    merchant_id: str
    sku: str
    qty: int
    unit_price: MoneyStr
    shipping_fee: MoneyStr
    expected_total: MoneyStr
    currency: str = "CNY"
    quote_version: int
    payload_hash: str
    idempotency_key: str
    status: str = "open"
    created_at: str

    model_config = ConfigDict(extra="forbid")


class OrderCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    draft_id: str = Field(min_length=1, max_length=64)
    quote_version: int = Field(ge=1)
    expected_total: Decimal
    idempotency_key: str = Field(min_length=1, max_length=96)
    approval_token: str | None = Field(default=None, max_length=8192)

    @field_validator("expected_total", mode="before")
    @classmethod
    def _normalize_expected_total(cls, value: Any) -> Decimal:
        return normalize_money(value)


class OrderResponse(BaseModel):
    order_id: str
    merchant_id: str
    sku: str
    qty: int
    status: str
    quote_version: int
    unit_price: MoneyStr
    expected_total: MoneyStr
    currency: str = "CNY"
    payload_hash: str
    idempotency_key: str
    draft_id: str
    created_at: str
    replayed: bool = False
    duplicate_submit_simulated: bool = False

    model_config = ConfigDict(extra="forbid")


class DevTokenRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    draft_id: str = Field(min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=128)
    approver_id: str = Field(min_length=1, max_length=128)
    action: str = Field(default="submit_order", min_length=1, max_length=64)
    expires_in_seconds: int = Field(default=300, ge=-86400, le=86400)


class DevTokenResponse(BaseModel):
    approval_token: str
    jti: str
    run_id: str
    action: str
    payload_hash: str
    quote_version: int
    amount: MoneyStr
    approver_id: str
    exp: int
    expires_at: int


class ChaosRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenarios: list[str] = Field(default_factory=list)
    scenario: str | None = None

    def requested_scenarios(self) -> list[str]:
        requested = list(self.scenarios)
        if self.scenario is not None:
            requested.append(self.scenario)
        return requested


class ChaosResponse(BaseModel):
    scenarios: list[str]
    active: bool


class AuditVerifyResponse(BaseModel):
    valid: bool
    count: int
    broken_at: int | None = None
    reason: str | None = None

    model_config = ConfigDict(extra="forbid")
