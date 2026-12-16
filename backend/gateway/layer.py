from __future__ import annotations

import re
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx

from backend.gateway.ledger import InMemoryUsageLedger, UsageLedger
from backend.gateway.tiers import OFFICIAL_MODEL_ID, TierConfig, resolve_tiers
from backend.gateway.types import CallContext, LedgerTotals, UsageLedgerEntry
from backend.model.provider import (
    ModelErrorInfo,
    ModelProvider,
    ModelRequest,
    ModelResponse,
)

MAX_ATTEMPTS_CAP = 6


def _clip(value: str | None, max_length: int) -> str | None:
    if value is None:
        return None
    return value[:max_length]


def _sanitize_message(value: str, secrets: Sequence[str]) -> str:
    text = value or ""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    text = re.sub(r"(?i)authorization\s*[:=].*", "[redacted]", text)
    text = re.sub(r"(?i)bearer\s+\S+", "[redacted]", text)
    text = re.sub(r"sk-[A-Za-z0-9_\-]{4,}", "***", text)
    text = " ".join(text.split())
    return text[:300]


def _collect_secrets(provider: Any) -> list[str]:
    secrets: list[str] = []
    for attr in ("_api_key", "api_key"):
        try:
            value = getattr(provider, attr, None)
        except Exception:
            value = None
        if isinstance(value, str) and value.strip():
            secrets.append(value.strip())
    return sorted(set(secrets), key=len, reverse=True)


def _safe_provider_name(provider: Any) -> str:
    try:
        named = getattr(provider, "provider_name", None)
    except Exception:
        named = None
    if isinstance(named, str) and named.strip():
        raw = named.strip()
    else:
        class_name = type(provider).__name__
        lowered = class_name.lower()
        if "deepseek" in lowered:
            raw = "deepseek"
        elif "scripted" in lowered:
            raw = "scripted"
        else:
            raw = class_name.lstrip("_") or "unknown"
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", raw)[:64]
    return safe or "unknown"


def _classify_exception(exc: Exception) -> tuple[str, bool]:
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return "model_timeout", True
    if isinstance(exc, httpx.HTTPError):
        return "model_connection_error", True
    return "model_provider_exception", True


def _backoff_seconds(attempts: int) -> float:
    return min(0.2 * (2 ** max(0, attempts - 1)), 1.0)


class ModelCallLayer:
    """Budget-aware, retry-bounded model call layer over ModelProvider(s)."""

    def __init__(
        self,
        *,
        model_provider: ModelProvider | None = None,
        fast_provider: ModelProvider | None = None,
        strong_provider: ModelProvider | None = None,
        providers: Mapping[str, ModelProvider] | None = None,
        ledger: UsageLedger | None = None,
        max_retries: int = 2,
        max_attempts: int | None = None,
        sleep: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
        tiers: Mapping[str, TierConfig] | None = None,
        owned_providers: Sequence[Any] = (),
        owned_resources: Sequence[Any] = (),
    ) -> None:
        if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
            raise ValueError("max_retries must be a non-negative integer")
        if max_attempts is not None:
            if (
                isinstance(max_attempts, bool)
                or not isinstance(max_attempts, int)
                or not 1 <= max_attempts <= MAX_ATTEMPTS_CAP
            ):
                raise ValueError("max_attempts must be an integer between 1 and 6")
            default_attempts = max_attempts
        else:
            default_attempts = min(MAX_ATTEMPTS_CAP, max(1, 1 + max_retries))
        self._tiers: dict[str, TierConfig] = dict(resolve_tiers(tiers))
        resolved: dict[str, ModelProvider] = {}
        if providers is not None:
            if not isinstance(providers, Mapping):
                raise ValueError("providers must be a mapping keyed by tier")
            for key, provider in providers.items():
                if key not in {"fast", "strong"}:
                    raise ValueError(f"unknown model tier provider: {key!r}")
                if provider is None:
                    raise ValueError(f"provider for tier {key!r} is required")
                resolved[str(key)] = provider
        if fast_provider is not None:
            resolved["fast"] = fast_provider
        if strong_provider is not None:
            resolved["strong"] = strong_provider
        if model_provider is not None:
            resolved.setdefault("fast", model_provider)
            resolved.setdefault("strong", model_provider)
        missing = [tier for tier in ("fast", "strong") if tier not in resolved]
        if missing:
            raise ValueError(
                "ModelCallLayer requires a provider for every tier: "
                + ", ".join(missing)
            )
        self._providers: dict[str, ModelProvider] = resolved
        self.ledger: UsageLedger = ledger if ledger is not None else InMemoryUsageLedger()
        self.max_retries = max_retries
        self.default_max_attempts = default_attempts
        self._sleep = sleep or time.sleep
        self._clock = clock or time.monotonic
        self._owned_providers: list[Any] = []
        seen: set[int] = set()
        for item in [*owned_providers, *owned_resources]:
            if item is None or id(item) in seen:
                continue
            seen.add(id(item))
            self._owned_providers.append(item)
        self._closed = False

    @property
    def providers(self) -> dict[str, ModelProvider]:
        return dict(self._providers)

    @property
    def tiers(self) -> dict[str, TierConfig]:
        return dict(self._tiers)

    def __repr__(self) -> str:
        provider_types = {
            tier: type(provider).__name__ for tier, provider in self._providers.items()
        }
        return (
            f"ModelCallLayer(tiers={sorted(self._tiers)!r}, "
            f"providers={provider_types!r}, ledger={type(self.ledger).__name__}, "
            f"default_max_attempts={self.default_max_attempts})"
        )

    def provider_for_tier(self, tier: str) -> ModelProvider | None:
        return self._providers.get(tier)

    def provider_name_for_tier(self, tier: str) -> str:
        provider = self._providers.get(tier)
        return _safe_provider_name(provider) if provider is not None else "unknown"

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for resource in reversed(self._owned_providers):
            close_fn = getattr(resource, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass

    # ------------------------------------------------------------------ helpers
    def _elapsed_ms(self, started: float) -> int:
        return max(0, int((self._clock() - started) * 1000))

    def _ledger_error_response(
        self,
        *,
        tier_config: TierConfig,
        attempts: int,
        latency_ms: int,
    ) -> ModelResponse:
        return ModelResponse(
            ok=False,
            model=tier_config.model,
            thinking=tier_config.thinking,
            latency_ms=latency_ms,
            attempts=attempts,
            error=ModelErrorInfo(
                error_type="model_ledger_error",
                message="failed to record or read model usage ledger",
                retryable=False,
                attempts=attempts,
            ),
        )

    def _record_or_error(
        self,
        entry: UsageLedgerEntry,
        *,
        tier_config: TierConfig,
        latency_ms: int,
    ) -> ModelResponse | None:
        try:
            self.ledger.record(entry)
        except Exception:
            return self._ledger_error_response(
                tier_config=tier_config,
                attempts=entry.attempts,
                latency_ms=latency_ms,
            )
        return None

    def _budget_denial_reason(
        self,
        context: CallContext,
        *,
        tier_config: TierConfig,
    ) -> tuple[str | None, ModelResponse | None]:
        budget = context.budget
        if budget is None:
            return None, None
        if context.run_id is not None:
            try:
                totals = self.ledger.totals_for_run(context.run_id)
            except Exception:
                return None, self._ledger_error_response(
                    tier_config=tier_config,
                    attempts=0,
                    latency_ms=0,
                )
        else:
            totals = LedgerTotals()
        if budget.max_calls is not None and totals.calls >= budget.max_calls:
            return "max_calls", None
        if budget.max_tokens is not None and totals.total_tokens >= budget.max_tokens:
            return "max_tokens", None
        if budget.max_cost_cny is not None:
            if totals.cost_unknown_calls > 0:
                return "max_cost_cny_unknown_cost", None
            if totals.cost_cny >= budget.max_cost_cny:
                return "max_cost_cny", None
        return None, None

    # ----------------------------------------------------------------- complete
    def complete(
        self,
        tier: str,
        request: ModelRequest,
        context: CallContext | None = None,
    ) -> ModelResponse:
        if context is None:
            context = CallContext(
                actor="unknown",
                purpose=request.purpose if isinstance(request, ModelRequest) else "",
            )
        if not isinstance(context, CallContext):
            raise ValueError("context must be a CallContext")

        if not isinstance(tier, str) or tier not in self._tiers or tier not in self._providers:
            return ModelResponse(
                ok=False,
                model=OFFICIAL_MODEL_ID,
                thinking="disabled",
                attempts=0,
                error=ModelErrorInfo(
                    error_type="model_tier_unknown",
                    message="unknown model tier; expected fast or strong",
                    retryable=False,
                    attempts=0,
                ),
            )
        tier_config = self._tiers[tier]
        provider = self._providers[tier]
        provider_name = _safe_provider_name(provider)
        secrets = _collect_secrets(provider)
        call_id = f"llm_{uuid4().hex}"
        started = self._clock()
        purpose = _clip(context.purpose or request.purpose, 64) or ""
        actor = _clip(context.actor, 128) or "unknown"
        run_id = _clip(context.run_id, 64)
        request_id = _clip(context.request_id, 64)

        denial_reason, ledger_read_error = self._budget_denial_reason(
            context, tier_config=tier_config
        )
        if ledger_read_error is not None:
            return ledger_read_error
        if denial_reason is not None:
            latency_ms = self._elapsed_ms(started)
            message = (
                "model call budget denied: model cost is unknown "
                "(estimated_cost_cny is null)"
                if denial_reason == "max_cost_cny_unknown_cost"
                else f"model call budget exceeded ({denial_reason})"
            )
            entry = UsageLedgerEntry(
                call_id=call_id,
                run_id=run_id,
                request_id=request_id,
                actor=actor,
                tier=tier,
                purpose=purpose,
                provider=provider_name,
                requested_model=tier_config.model,
                requested_thinking=tier_config.thinking,
                response_model=None,
                thinking=None,
                status="budget_denied",
                error_type="model_budget_exceeded",
                retryable=False,
                attempts=0,
                retries=0,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                estimated_cost_cny=None,
                latency_ms=latency_ms,
                created_at=datetime.now(UTC).isoformat(),
                read_only=context.read_only,
            )
            ledger_error = self._record_or_error(
                entry, tier_config=tier_config, latency_ms=latency_ms
            )
            if ledger_error is not None:
                return ledger_error
            return ModelResponse(
                ok=False,
                model=tier_config.model,
                thinking=tier_config.thinking,
                latency_ms=latency_ms,
                attempts=0,
                error=ModelErrorInfo(
                    error_type="model_budget_exceeded",
                    message=message,
                    retryable=False,
                    attempts=0,
                ),
                ledger_call_id=call_id,
            )

        if not context.read_only:
            attempts_limit = 1
        elif context.max_attempts is not None:
            attempts_limit = context.max_attempts
        else:
            attempts_limit = self.default_max_attempts
        attempts_limit = max(1, min(MAX_ATTEMPTS_CAP, attempts_limit))

        attempts = 0
        final: ModelResponse | None = None
        got_provider_response = False
        while attempts < attempts_limit:
            attempts += 1
            try:
                response = provider.complete(request)
            except Exception as exc:
                exc_error_type, exc_retryable = _classify_exception(exc)
                raw = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
                final = ModelResponse(
                    ok=False,
                    model=tier_config.model,
                    thinking=tier_config.thinking,
                    attempts=attempts,
                    error=ModelErrorInfo(
                        error_type=exc_error_type,
                        message=_sanitize_message(raw, secrets),
                        retryable=exc_retryable,
                        status_code=None,
                        attempts=attempts,
                    ),
                )
                got_provider_response = False
                if exc_retryable and attempts < attempts_limit:
                    self._sleep(_backoff_seconds(attempts))
                    continue
                break
            if not isinstance(response, ModelResponse):
                final = ModelResponse(
                    ok=False,
                    model=tier_config.model,
                    thinking=tier_config.thinking,
                    attempts=attempts,
                    error=ModelErrorInfo(
                        error_type="model_provider_exception",
                        message="model provider returned an invalid response object",
                        retryable=False,
                        attempts=attempts,
                    ),
                )
                got_provider_response = False
                break
            got_provider_response = True
            if response.ok:
                final = response
                break
            error = response.error or ModelErrorInfo(
                error_type="model_error",
                message="model call failed",
                retryable=False,
                attempts=attempts,
            )
            safe_error = error.model_copy(
                update={
                    "message": _sanitize_message(error.message, secrets),
                    "attempts": attempts,
                }
            )
            final = response.model_copy(
                update={"ok": False, "attempts": attempts, "error": safe_error}
            )
            if safe_error.retryable and attempts < attempts_limit:
                self._sleep(_backoff_seconds(attempts))
                continue
            break

        if final is None:
            final = ModelResponse(
                ok=False,
                model=tier_config.model,
                thinking=tier_config.thinking,
                attempts=attempts,
                error=ModelErrorInfo(
                    error_type="model_error",
                    message="model call failed",
                    retryable=False,
                    attempts=attempts,
                ),
            )
        latency_ms = self._elapsed_ms(started)

        budget = context.budget
        cost_unknown_denial = bool(
            budget is not None
            and budget.max_cost_cny is not None
            and final.ok
            and final.usage.estimated_cost_cny is None
        )
        if cost_unknown_denial:
            status = "budget_denied"
            final_error_type: str | None = "model_budget_exceeded"
            final_retryable = False
            final = ModelResponse(
                ok=False,
                content="",
                structured=None,
                tool_calls=[],
                usage=final.usage,
                model=final.model,
                latency_ms=latency_ms,
                thinking=final.thinking,
                reasoning_content_present=final.reasoning_content_present,
                attempts=attempts,
                error=ModelErrorInfo(
                    error_type="model_budget_exceeded",
                    message=(
                        "model call budget denied: model cost is unknown "
                        "(estimated_cost_cny is null)"
                    ),
                    retryable=False,
                    attempts=attempts,
                ),
            )
        else:
            status = "ok" if final.ok else "error"
            final_error_type = (
                None
                if final.ok
                else (final.error.error_type if final.error is not None else "model_error")
            )
            final_retryable = bool(final.error.retryable) if final.error is not None else False
            safe_final_error = (
                final.error.model_copy(
                    update={
                        "message": _sanitize_message(final.error.message, secrets),
                        "attempts": attempts,
                    }
                )
                if final.error is not None
                else None
            )
            final = final.model_copy(
                update={
                    "attempts": attempts,
                    "latency_ms": latency_ms,
                    "error": safe_final_error,
                }
            )

        usage = final.usage
        entry = UsageLedgerEntry(
            call_id=call_id,
            run_id=run_id,
            request_id=request_id,
            actor=actor,
            tier=tier,
            purpose=purpose,
            provider=provider_name,
            requested_model=tier_config.model,
            requested_thinking=tier_config.thinking,
            response_model=(
                _clip(final.model, 64) if got_provider_response else None
            ),
            thinking=(
                _clip(final.thinking, 16) if got_provider_response else None
            ),
            status=status,
            error_type=_clip(final_error_type, 64),
            retryable=final_retryable,
            attempts=attempts,
            retries=max(0, attempts - 1),
            prompt_tokens=int(usage.prompt_tokens),
            completion_tokens=int(usage.completion_tokens),
            total_tokens=int(usage.total_tokens),
            estimated_cost_cny=usage.estimated_cost_cny,
            latency_ms=latency_ms,
            created_at=datetime.now(UTC).isoformat(),
            read_only=context.read_only,
        )
        ledger_error = self._record_or_error(
            entry, tier_config=tier_config, latency_ms=latency_ms
        )
        if ledger_error is not None:
            return ledger_error
        return final.model_copy(update={"ledger_call_id": call_id})
