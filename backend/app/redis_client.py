from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import redis as redis_package

logger = logging.getLogger("procurepilot.backend.redis")


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int
    degraded: bool = False


class RateLimiter(Protocol):
    def hit(self, scope: str, identity: str, *, limit: int) -> RateLimitResult: ...

    def ping(self) -> bool: ...

    def close(self) -> None: ...


class RedisRateLimiter:
    """Simple fixed-window limiter backed by Redis INCR + EXPIRE.

    Redis is deliberately only a throttling aid: if Redis is unavailable the
    limiter fails open (logs a warning) so correctness never depends on Redis.
    """

    def __init__(
        self,
        redis_url: str,
        *,
        window_seconds: int = 60,
        key_prefix: str = "procurepilot:ratelimit",
        client: Any | None = None,
    ) -> None:
        self.window_seconds = window_seconds
        self.key_prefix = key_prefix
        self._client: Any = (
            client
            if client is not None
            else redis_package.Redis.from_url(
                redis_url,
                socket_connect_timeout=2,
                socket_timeout=2,
                decode_responses=True,
            )
        )

    def _key(self, scope: str, identity: str) -> str:
        return f"{self.key_prefix}:{scope}:{identity}"

    def hit(self, scope: str, identity: str, *, limit: int) -> RateLimitResult:
        key = self._key(scope, identity)
        try:
            count = int(self._client.incr(key))
            if count == 1:
                self._client.expire(key, self.window_seconds)
            ttl_raw = self._client.ttl(key)
            ttl = int(ttl_raw) if isinstance(ttl_raw, int) and ttl_raw > 0 else self.window_seconds
            allowed = count <= limit
            return RateLimitResult(
                allowed=allowed,
                limit=limit,
                remaining=max(0, limit - count),
                retry_after_seconds=max(1, ttl) if not allowed else 0,
                degraded=False,
            )
        except redis_package.RedisError:
            logger.warning(
                "redis rate limiter unavailable; allowing request (fail-open)",
                extra={"redis_degraded": True, "rate_limit_scope": scope},
            )
            return RateLimitResult(
                allowed=True,
                limit=limit,
                remaining=limit,
                retry_after_seconds=0,
                degraded=True,
            )

    def ping(self) -> bool:
        try:
            return bool(self._client.ping())
        except redis_package.RedisError:
            return False

    def close(self) -> None:
        close_fn = getattr(self._client, "close", None)
        if callable(close_fn):
            close_fn()


class InMemoryRateLimiter:
    """Process-local fixed-window limiter used by unit tests when Redis is absent."""

    def __init__(
        self,
        *,
        window_seconds: int = 60,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.window_seconds = window_seconds
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[int, float]] = {}

    def hit(self, scope: str, identity: str, *, limit: int) -> RateLimitResult:
        key = f"{scope}:{identity}"
        now = self._clock()
        with self._lock:
            count, expires_at = self._buckets.get(key, (0, now + self.window_seconds))
            if now >= expires_at:
                count = 0
                expires_at = now + self.window_seconds
            count += 1
            self._buckets[key] = (count, expires_at)
            allowed = count <= limit
            return RateLimitResult(
                allowed=allowed,
                limit=limit,
                remaining=max(0, limit - count),
                retry_after_seconds=(
                    max(1, math.ceil(expires_at - now)) if not allowed else 0
                ),
                degraded=False,
            )

    def ping(self) -> bool:
        return True

    def close(self) -> None:
        return None
