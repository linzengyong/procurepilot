from __future__ import annotations

import json
import math
import re
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from backend.app.config import Settings  # noqa: E402
from backend.model.embedding import (  # noqa: E402
    EmbeddingError,
    EmbeddingProvider,
    build_embedding_provider,
)

PROBE_TEXTS = (
    "单笔订单商品价格上限为 4000.00 CNY，超过预算必须拒绝。",
    "采购预算单笔订单上限 4000.00 CNY，超出预算的采购需要拒绝。",
    "Agent 只创建订单并交接至待付款状态，不执行支付。",
)


def _scrub(value: str, secrets: Sequence[str]) -> str:
    text = value
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    text = re.sub(r"(?i)authorization\s*[:=].*", "[redacted]", text)
    text = re.sub(r"(?i)bearer\s+\S+", "[redacted]", text)
    text = re.sub(r"sk-[A-Za-z0-9_\-]{4,}", "***", text)
    return " ".join(text.split())[:300]


def _secrets(settings: Settings) -> list[str]:
    values = [
        settings.siliconflow_api_key.strip(),
        settings.dashscope_api_key.strip(),
        settings.deepseek_api_key.strip(),
    ]
    return [value for value in values if value]


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left:
        raise ValueError("vectors must be non-empty and share one dimension")
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    norm_left = math.sqrt(sum(a * a for a in left))
    norm_right = math.sqrt(sum(b * b for b in right))
    if norm_left <= 0.0 or norm_right <= 0.0:
        raise ValueError("vectors must have non-zero norm")
    return dot / (norm_left * norm_right)


def _error_summary(
    exc: Exception,
    secrets: Sequence[str],
    *,
    provider: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    summary: dict[str, Any] = {"ok": False}
    if provider is not None:
        summary["provider"] = provider
    if model is not None:
        summary["model"] = model
    if isinstance(exc, EmbeddingError):
        summary["error_type"] = exc.error_type
        summary["message"] = _scrub(exc.message, secrets)
        summary["retryable"] = exc.retryable
        summary["status_code"] = exc.status_code
        summary["attempts"] = exc.attempts
    else:
        summary["error_type"] = "embedding_probe_failed"
        summary["message"] = _scrub(str(exc) or type(exc).__name__, secrets)
    return summary


def _contains_secret(payload: dict[str, Any], secrets: Sequence[str]) -> bool:
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    if any(secret and secret in serialized for secret in secrets):
        return True
    lowered = serialized.lower()
    return "authorization" in lowered or "bearer " in lowered


def run_probe(
    settings: Settings,
    *,
    transport: httpx.BaseTransport | None = None,
    provider: EmbeddingProvider | None = None,
    clock: Callable[[], float] | None = None,
) -> tuple[int, dict[str, Any]]:
    secrets = _secrets(settings)
    owns_provider = provider is None
    resolved_provider = provider
    if resolved_provider is None:
        try:
            resolved_provider = build_embedding_provider(settings, transport=transport)
        except Exception as exc:
            config_error = _error_summary(
                exc,
                secrets,
                provider=settings.embedding_provider,
            )
            if _contains_secret(config_error, secrets):
                config_error = {
                    "ok": False,
                    "provider": settings.embedding_provider,
                    "error_type": "probe_output_self_check_failed",
                    "message": "probe output self-check failed; sensitive material withheld",
                    "self_check_passed": False,
                }
            else:
                config_error["self_check_passed"] = True
            return 1, config_error
    timer = clock or time.monotonic
    started = timer()
    try:
        vectors = resolved_provider.embed(PROBE_TEXTS)
        latency_ms = round((timer() - started) * 1000.0, 2)
        if not isinstance(vectors, list) or len(vectors) != len(PROBE_TEXTS):
            raise EmbeddingError(
                "embedding_response_invalid",
                "embedding provider returned unexpected probe vector count",
                retryable=False,
            )
        if not vectors or not vectors[0]:
            raise EmbeddingError(
                "embedding_response_invalid",
                "embedding provider returned empty probe vectors",
                retryable=False,
            )
        dimension = len(vectors[0])
        for vector in vectors:
            if len(vector) != dimension:
                raise EmbeddingError(
                    "embedding_response_invalid",
                    "embedding provider returned inconsistent probe dimensions",
                    retryable=False,
                )
            for value in vector:
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise EmbeddingError(
                        "embedding_response_invalid",
                        "embedding provider returned non-numeric probe vector value",
                        retryable=False,
                    )
                if not math.isfinite(float(value)):
                    raise EmbeddingError(
                        "embedding_response_invalid",
                        "embedding provider returned non-finite probe vector value",
                        retryable=False,
                    )
        related = round(_cosine(vectors[0], vectors[1]), 4)
        unrelated = round(_cosine(vectors[0], vectors[2]), 4)
        stats_getter = getattr(resolved_provider, "cache_stats", None)
        cache_stats = stats_getter() if callable(stats_getter) else None
        if isinstance(cache_stats, dict):
            safe_cache = {
                str(key): int(value)
                for key, value in cache_stats.items()
                if isinstance(value, int) and not isinstance(value, bool)
            }
        else:
            safe_cache = None
        summary: dict[str, Any] = {
            "ok": True,
            "provider": resolved_provider.provider_name,
            "model": resolved_provider.model,
            "dimension": dimension,
            "vector_count": len(vectors),
            "latency_ms": latency_ms,
            "related_cosine": related,
            "unrelated_cosine": unrelated,
            "cache": safe_cache,
            "self_check_passed": True,
        }
    except Exception as exc:
        error_summary = _error_summary(
            exc,
            secrets,
            provider=resolved_provider.provider_name,
            model=resolved_provider.model,
        )
        if _contains_secret(error_summary, secrets):
            error_summary = {
                "ok": False,
                "provider": resolved_provider.provider_name,
                "model": resolved_provider.model,
                "error_type": "probe_output_self_check_failed",
                "message": "probe output self-check failed; sensitive material withheld",
                "self_check_passed": False,
            }
        else:
            error_summary["self_check_passed"] = True
        return 1, error_summary
    finally:
        if owns_provider:
            resolved_provider.close()

    if _contains_secret(summary, secrets):
        return 1, {
            "ok": False,
            "provider": resolved_provider.provider_name,
            "model": resolved_provider.model,
            "error_type": "probe_output_self_check_failed",
            "message": "probe output self-check failed; sensitive material withheld",
            "self_check_passed": False,
        }
    return 0, summary


def main() -> int:
    try:
        settings = Settings(_env_file=ROOT / ".env")  # type: ignore[call-arg]
    except Exception as exc:
        payload = {
            "ok": False,
            "error_type": "settings_load_failed",
            "message": f"settings could not be loaded ({type(exc).__name__})",
            "self_check_passed": True,
        }
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        return 1
    code, summary = run_probe(settings)
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
