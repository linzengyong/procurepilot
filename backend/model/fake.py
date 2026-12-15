from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from backend.model.provider import (
    DEEPSEEK_MODEL_ID,
    ModelErrorInfo,
    ModelRequest,
    ModelResponse,
    ModelToolCall,
    ModelUsage,
)


def proposal_response(
    proposal: dict[str, Any],
    *,
    prompt_tokens: int = 120,
    completion_tokens: int = 40,
    estimated_cost_cny: float | None = None,
    model: str = DEEPSEEK_MODEL_ID,
    thinking: str = "disabled",
    latency_ms: int = 5,
) -> ModelResponse:
    content = json.dumps(proposal, ensure_ascii=False)
    total = prompt_tokens + completion_tokens
    return ModelResponse(
        ok=True,
        content=content,
        structured=proposal,
        usage=ModelUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total,
            estimated_cost_cny=estimated_cost_cny,
        ),
        model=model,
        latency_ms=latency_ms,
        finish_reason="stop",
        thinking=thinking,
        attempts=1,
    )


def scripted_error_response(
    error_type: str = "model_timeout",
    *,
    message: str = "simulated scripted model error",
    retryable: bool = True,
    status_code: int | None = None,
    attempts: int = 1,
) -> ModelResponse:
    return ModelResponse(
        ok=False,
        model=DEEPSEEK_MODEL_ID,
        attempts=attempts,
        error=ModelErrorInfo(
            error_type=error_type,
            message=message,
            retryable=retryable,
            status_code=status_code,
            attempts=attempts,
        ),
    )


def tool_call_response(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    prompt_tokens: int = 30,
    completion_tokens: int = 10,
) -> ModelResponse:
    total = prompt_tokens + completion_tokens
    return ModelResponse(
        ok=True,
        content="",
        tool_calls=[
            ModelToolCall(id="call_scripted_1", name=tool_name, arguments=arguments)
        ],
        usage=ModelUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total,
        ),
        model=DEEPSEEK_MODEL_ID,
        attempts=1,
    )


class ScriptedModelProvider:
    """Offline scripted ModelProvider for unit/CI tests (never touches the network)."""

    def __init__(
        self,
        responses: Sequence[ModelResponse | dict[str, Any] | str | Exception] | None = None,
        *,
        default_response: ModelResponse | dict[str, Any] | str | None = None,
        model: str = DEEPSEEK_MODEL_ID,
        thinking: str = "disabled",
        prompt_tokens: int = 120,
        completion_tokens: int = 40,
        estimated_cost_cny: float | None = None,
        latency_ms: int = 5,
    ) -> None:
        self._queue: list[ModelResponse | dict[str, Any] | str | Exception] = list(
            responses or []
        )
        self.default_response = default_response
        self.model = model
        self.thinking = thinking
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.estimated_cost_cny = estimated_cost_cny
        self.latency_ms = latency_ms
        self.requests: list[ModelRequest] = []

    def _coerce(self, item: ModelResponse | dict[str, Any] | str | Exception) -> ModelResponse:
        if isinstance(item, ModelResponse):
            if item.model == DEEPSEEK_MODEL_ID:
                item.model = self.model
            if item.thinking == "disabled" and self.thinking != "disabled":
                item.thinking = self.thinking
            return item
        if isinstance(item, Exception):
            return scripted_error_response(
                error_type="model_exception",
                message=f"scripted provider raised {type(item).__name__}",
                retryable=False,
            )
        if isinstance(item, str):
            return ModelResponse(
                ok=True,
                content=item,
                usage=ModelUsage(
                    prompt_tokens=self.prompt_tokens,
                    completion_tokens=self.completion_tokens,
                    total_tokens=self.prompt_tokens + self.completion_tokens,
                    estimated_cost_cny=self.estimated_cost_cny,
                ),
                model=self.model,
                thinking=self.thinking,
                latency_ms=self.latency_ms,
                attempts=1,
            )
        if isinstance(item, dict):
            if item.get("ok") is False or "error_type" in item:
                error = item.get("error", item)
                return scripted_error_response(
                    error_type=str(error.get("error_type", "model_error")),
                    message=str(error.get("message", "scripted model error")),
                    retryable=bool(error.get("retryable", False)),
                    status_code=error.get("status_code"),
                    attempts=int(error.get("attempts", 1)),
                )
            if "content" in item and "structured" not in item and "merchant_id" not in item:
                content = str(item.get("content") or "")
                structured = None
                try:
                    parsed = json.loads(content)
                    if isinstance(parsed, dict):
                        structured = parsed
                except json.JSONDecodeError:
                    pass
                return ModelResponse(
                    ok=True,
                    content=content,
                    structured=structured,
                    usage=ModelUsage(
                        prompt_tokens=int(item.get("prompt_tokens", self.prompt_tokens)),
                        completion_tokens=int(
                            item.get("completion_tokens", self.completion_tokens)
                        ),
                        total_tokens=int(
                            item.get(
                                "total_tokens",
                                int(item.get("prompt_tokens", self.prompt_tokens))
                                + int(item.get("completion_tokens", self.completion_tokens)),
                            )
                        ),
                        estimated_cost_cny=item.get(
                            "estimated_cost_cny", self.estimated_cost_cny
                        ),
                    ),
                    model=self.model,
                    thinking=self.thinking,
                    latency_ms=self.latency_ms,
                    attempts=1,
                )
            return proposal_response(
                item,
                prompt_tokens=int(item.get("prompt_tokens", self.prompt_tokens)),
                completion_tokens=int(item.get("completion_tokens", self.completion_tokens)),
                estimated_cost_cny=item.get("estimated_cost_cny", self.estimated_cost_cny),
                model=self.model,
                thinking=self.thinking,
                latency_ms=self.latency_ms,
            )
        raise TypeError("unsupported scripted response")

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if self._queue:
            item = self._queue.pop(0)
            return self._coerce(item)
        if self.default_response is not None:
            return self._coerce(self.default_response)
        return scripted_error_response(
            error_type="model_not_scripted",
            message="no scripted response available",
            retryable=False,
        )


# Helper alias used by callers that want a simple deterministic fake.
FakeModelProvider = ScriptedModelProvider
