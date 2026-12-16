from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any, Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field

DEEPSEEK_MODEL_ID = "deepseek-flash"


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant", "tool"]
    content: str


class ToolSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    input_schema: dict[str, Any] = Field(default_factory=dict)


class ModelUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_cny: float | None = None


class ModelToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = None
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ModelErrorInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error_type: str
    message: str
    retryable: bool = False
    status_code: int | None = None
    attempts: int = 1


class ModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[ChatMessage]
    tools: list[ToolSchema] = Field(default_factory=list)
    tool_choice: str | dict[str, Any] | None = None
    response_format: dict[str, Any] | None = None
    temperature: float | None = 0.0
    max_tokens: int | None = None
    purpose: str = ""


class ModelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool = True
    content: str = ""
    structured: dict[str, Any] | None = None
    tool_calls: list[ModelToolCall] = Field(default_factory=list)
    usage: ModelUsage = Field(default_factory=ModelUsage)
    model: str = DEEPSEEK_MODEL_ID
    latency_ms: int = 0
    finish_reason: str | None = None
    thinking: str = "disabled"
    reasoning_content_present: bool = False
    attempts: int = 1
    error: ModelErrorInfo | None = None
    # Set by the gateway (backend/gateway) after a successful ledger write.
    ledger_call_id: str | None = None


class ModelProvider(Protocol):
    model: str

    def complete(self, request: ModelRequest) -> ModelResponse: ...


def _sanitize_message(value: str, secret: str) -> str:
    text = value
    if secret:
        text = text.replace(secret, "***")
    text = " ".join(text.split())
    return text[:300]


class DeepSeekProvider:
    """DeepSeek OpenAI-compatible /chat/completions client using httpx directly."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.deepseek.com",
        model: str = DEEPSEEK_MODEL_ID,
        thinking: str = "disabled",
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        input_price_cny_per_million: float = 0.0,
        output_price_cny_per_million: float = 0.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if model != DEEPSEEK_MODEL_ID:
            raise ValueError("DeepSeek model must be the official model id deepseek-flash")
        normalized_thinking = thinking.strip().lower()
        if normalized_thinking not in {"disabled", "enabled"}:
            raise ValueError("deepseek thinking must be 'disabled' or 'enabled'")
        self._api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.thinking = normalized_thinking
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(0, int(max_retries))
        self._input_price = max(0.0, float(input_price_cny_per_million))
        self._output_price = max(0.0, float(output_price_cny_per_million))
        self._sleep = sleep or time.sleep
        self._clock = clock or time.monotonic
        self._client = httpx.Client(
            timeout=timeout_seconds,
            transport=transport,
            trust_env=True,
        )

    def __repr__(self) -> str:
        return (
            f"DeepSeekProvider(model={self.model!r}, base_url={self.base_url!r}, "
            f"thinking={self.thinking!r}, api_key='***')"
        )

    def close(self) -> None:
        self._client.close()

    # ------------------------------------------------------------------ helpers
    def _build_payload(self, request: ModelRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [message.model_dump() for message in request.messages],
            "stream": False,
            "thinking": {"type": self.thinking},
        }
        if request.temperature is not None and self.thinking != "enabled":
            payload["temperature"] = request.temperature
        if request.max_tokens is not None:
            payload["max_tokens"] = int(request.max_tokens)
        if request.tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.input_schema,
                    },
                }
                for tool in request.tools
            ]
        if request.tool_choice is not None:
            payload["tool_choice"] = request.tool_choice
        if request.response_format is not None:
            payload["response_format"] = request.response_format
        return payload

    def _estimate_cost(self, prompt_tokens: int, completion_tokens: int) -> float | None:
        if self._input_price <= 0 and self._output_price <= 0:
            return None
        raw = (
            prompt_tokens * self._input_price + completion_tokens * self._output_price
        ) / 1_000_000
        return round(raw, 8)

    def _usage_from_payload(self, usage: Any) -> ModelUsage:
        if not isinstance(usage, dict):
            return ModelUsage()
        prompt = int(usage.get("prompt_tokens") or 0)
        completion = int(usage.get("completion_tokens") or 0)
        total = int(usage.get("total_tokens") or (prompt + completion))
        return ModelUsage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=total,
            estimated_cost_cny=self._estimate_cost(prompt, completion),
        )

    def _error_response(
        self,
        *,
        error_type: str,
        message: str,
        retryable: bool,
        attempts: int,
        started: float,
        status_code: int | None = None,
    ) -> ModelResponse:
        return ModelResponse(
            ok=False,
            content="",
            usage=ModelUsage(),
            model=self.model,
            latency_ms=int((self._clock() - started) * 1000),
            thinking=self.thinking,
            attempts=attempts,
            error=ModelErrorInfo(
                error_type=error_type,
                message=_sanitize_message(message, self._api_key),
                retryable=retryable,
                status_code=status_code,
                attempts=attempts,
            ),
        )

    def _parse_success(self, body: Any, request: ModelRequest, latency_ms: int, attempts: int) -> ModelResponse:
        if not isinstance(body, dict):
            return ModelResponse(
                ok=False,
                model=self.model,
                latency_ms=latency_ms,
                thinking=self.thinking,
                attempts=attempts,
                error=ModelErrorInfo(
                    error_type="model_response_parse_error",
                    message="model response was not a JSON object",
                    retryable=False,
                    attempts=attempts,
                ),
            )
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return ModelResponse(
                ok=False,
                model=self.model,
                latency_ms=latency_ms,
                thinking=self.thinking,
                attempts=attempts,
                error=ModelErrorInfo(
                    error_type="model_response_parse_error",
                    message="model response did not include a choice",
                    retryable=False,
                    attempts=attempts,
                ),
            )
        choice = choices[0]
        message = choice.get("message")
        if not isinstance(message, dict):
            message = {}
        content_value = message.get("content")
        content = content_value if isinstance(content_value, str) else ""
        reasoning_present = bool(message.get("reasoning_content"))
        tool_calls: list[ModelToolCall] = []
        raw_tool_calls = message.get("tool_calls")
        if raw_tool_calls is not None:
            if not isinstance(raw_tool_calls, list):
                return ModelResponse(
                    ok=False,
                    model=self.model,
                    latency_ms=latency_ms,
                    thinking=self.thinking,
                    attempts=attempts,
                    error=ModelErrorInfo(
                        error_type="model_response_parse_error",
                        message="model tool_calls field was malformed",
                        retryable=False,
                        attempts=attempts,
                    ),
                )
            for raw_call in raw_tool_calls:
                if not isinstance(raw_call, dict):
                    continue
                function = raw_call.get("function")
                if not isinstance(function, dict):
                    continue
                name = function.get("name")
                raw_arguments = function.get("arguments")
                if not isinstance(name, str) or not name:
                    continue
                parsed_args: dict[str, Any] = {}
                if isinstance(raw_arguments, str) and raw_arguments.strip():
                    try:
                        loaded = json.loads(raw_arguments)
                    except json.JSONDecodeError:
                        return ModelResponse(
                            ok=False,
                            model=self.model,
                            latency_ms=latency_ms,
                            thinking=self.thinking,
                            attempts=attempts,
                            error=ModelErrorInfo(
                                error_type="model_tool_call_parse_error",
                                message="model tool call arguments were not valid JSON",
                                retryable=False,
                                attempts=attempts,
                            ),
                        )
                    if not isinstance(loaded, dict):
                        return ModelResponse(
                            ok=False,
                            model=self.model,
                            latency_ms=latency_ms,
                            thinking=self.thinking,
                            attempts=attempts,
                            error=ModelErrorInfo(
                                error_type="model_tool_call_parse_error",
                                message="model tool call arguments must be an object",
                                retryable=False,
                                attempts=attempts,
                            ),
                        )
                    parsed_args = loaded
                elif isinstance(raw_arguments, dict):
                    parsed_args = raw_arguments
                tool_calls.append(
                    ModelToolCall(
                        id=str(raw_call.get("id")) if raw_call.get("id") is not None else None,
                        name=name,
                        arguments=parsed_args,
                    )
                )
        structured: dict[str, Any] | None = None
        wants_json = bool(
            isinstance(request.response_format, dict)
            and request.response_format.get("type") == "json_object"
        )
        if wants_json and content.strip():
            try:
                loaded_content = json.loads(content)
            except json.JSONDecodeError:
                loaded_content = None
            if isinstance(loaded_content, dict):
                structured = loaded_content
        returned_model = body.get("model")
        return ModelResponse(
            ok=True,
            content=content,
            structured=structured,
            tool_calls=tool_calls,
            usage=self._usage_from_payload(body.get("usage")),
            model=str(returned_model) if isinstance(returned_model, str) and returned_model else self.model,
            latency_ms=latency_ms,
            finish_reason=str(choice.get("finish_reason")) if choice.get("finish_reason") is not None else None,
            thinking=self.thinking,
            reasoning_content_present=reasoning_present,
            attempts=attempts,
        )

    # ------------------------------------------------------------------ complete
    def complete(self, request: ModelRequest) -> ModelResponse:
        if not self._api_key.strip():
            return ModelResponse(
                ok=False,
                model=self.model,
                thinking=self.thinking,
                error=ModelErrorInfo(
                    error_type="model_not_configured",
                    message="DEEPSEEK_API_KEY is not configured",
                    retryable=False,
                    attempts=0,
                ),
            )
        payload = self._build_payload(request)
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        started = self._clock()
        attempts = 0
        last_error: ModelErrorInfo | None = None
        while attempts <= self.max_retries:
            attempts += 1
            try:
                response = self._client.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=self.timeout_seconds,
                )
            except httpx.TimeoutException:
                last_error = ModelErrorInfo(
                    error_type="model_timeout",
                    message="model request timed out",
                    retryable=True,
                    attempts=attempts,
                )
                if attempts <= self.max_retries:
                    self._sleep(min(0.2 * (2 ** (attempts - 1)), 1.0))
                    continue
                break
            except httpx.HTTPError:
                last_error = ModelErrorInfo(
                    error_type="model_connection_error",
                    message="model request failed due to a connection error",
                    retryable=True,
                    attempts=attempts,
                )
                if attempts <= self.max_retries:
                    self._sleep(min(0.2 * (2 ** (attempts - 1)), 1.0))
                    continue
                break

            status = response.status_code
            if status == 200:
                try:
                    body = response.json()
                except ValueError:
                    last_error = ModelErrorInfo(
                        error_type="model_response_parse_error",
                        message="model returned invalid JSON",
                        retryable=False,
                        status_code=status,
                        attempts=attempts,
                    )
                    break
                latency_ms = int((self._clock() - started) * 1000)
                return self._parse_success(body, request, latency_ms, attempts)

            detail = self._extract_error_detail(response)
            if status == 429:
                error_type, retryable = "model_rate_limited", True
            elif status in {401, 403}:
                error_type, retryable = "model_auth_error", False
            elif status in {400, 404, 405, 422}:
                error_type, retryable = "model_bad_request", False
            elif status == 408:
                error_type, retryable = "model_timeout", True
            elif status >= 500:
                error_type, retryable = "model_server_error", True
            else:
                error_type, retryable = "model_http_error", False
            last_error = ModelErrorInfo(
                error_type=error_type,
                message=_sanitize_message(detail or f"model returned HTTP {status}", self._api_key),
                retryable=retryable,
                status_code=status,
                attempts=attempts,
            )
            if retryable and attempts <= self.max_retries:
                self._sleep(min(0.2 * (2 ** (attempts - 1)), 1.0))
                continue
            break
        latency_ms = int((self._clock() - started) * 1000)
        final_error = last_error or ModelErrorInfo(
            error_type="model_error",
            message="model request failed",
            retryable=False,
            attempts=attempts,
        )
        return ModelResponse(
            ok=False,
            model=self.model,
            latency_ms=latency_ms,
            thinking=self.thinking,
            attempts=attempts,
            error=final_error,
        )

    def _extract_error_detail(self, response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return ""
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                message = error.get("message")
                if isinstance(message, str) and message:
                    return message
            message = body.get("message")
            if isinstance(message, str):
                return message
        return ""
