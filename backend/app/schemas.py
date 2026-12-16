from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ShippingInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    recipient: str = Field(default="Demo Employee", min_length=1, max_length=100)
    phone: str = Field(default="13800000000", min_length=3, max_length=32)
    address: str = Field(default="合成演示地址 1 号", min_length=1, max_length=300)
    method: str = Field(default="standard", min_length=1, max_length=32)


class InvoiceInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    type: Literal["personal", "company"] = "personal"
    title: str = Field(default="Demo Employee", min_length=1, max_length=200)
    tax_id: str | None = Field(default=None, max_length=64)


class CreateRunRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    task: str = Field(min_length=1, max_length=2000)
    merchant_id: str = Field(min_length=1, max_length=32)
    sku: str = Field(min_length=1, max_length=64)
    qty: int = Field(default=1, ge=1, le=100)
    shipping: ShippingInput = Field(default_factory=ShippingInput)
    invoice: InvoiceInput = Field(default_factory=InvoiceInput)


class RejectRequest(BaseModel):
    # Extra fields (e.g. a spoofed approver_id) are ignored; identity comes from X-Demo-User.
    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")

    reason: str | None = Field(default=None, max_length=500)


class AgentBudgetOverride(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    max_steps: int | None = Field(default=None, ge=1)
    max_tokens: int | None = Field(default=None, ge=1)
    max_tool_calls: int | None = Field(default=None, ge=1)
    max_seconds: float | None = Field(default=None, gt=0)
    max_cost_cny: float | None = Field(default=None, gt=0)


class AgentRunRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    task: str = Field(min_length=1, max_length=2000)
    shipping: ShippingInput = Field(default_factory=ShippingInput)
    invoice: InvoiceInput = Field(default_factory=InvoiceInput)
    budget: AgentBudgetOverride | None = None


class AgentResumeRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    budget: AgentBudgetOverride | None = None


class PolicyQueryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)

    @field_validator("question")
    @classmethod
    def _validate_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("question must not be blank")
        return cleaned

    @field_validator("top_k", mode="before")
    @classmethod
    def _reject_bool_top_k(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("top_k must be an integer between 1 and 20")
        return value
