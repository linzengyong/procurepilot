from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
import redis as redis_package

from backend.app.config import Settings
from backend.app.factory import create_app
from backend.app.fixture_client import (
    FixtureClient,
    FixtureErrorResponse,
    FixtureUnavailableError,
)
from backend.app.redis_client import InMemoryRateLimiter, RedisRateLimiter
from tests.backend.helpers import TEST_APPROVAL_KEY


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": f"sqlite:///{(tmp_path / 'db.sqlite').as_posix()}",
        "approval_signing_secret": TEST_APPROVAL_KEY,
    }
    values.update(overrides)
    # Unit tests must be hermetic and never read a developer's local .env file.
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def test_settings_missing_approval_secret_fails_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path, approval_signing_secret="")
    with pytest.raises(RuntimeError, match="APPROVAL_SIGNING_SECRET"):
        settings.validate_runtime()
    with pytest.raises(RuntimeError, match="APPROVAL_SIGNING_SECRET"):
        create_app(settings)
    blank = _settings(tmp_path, approval_signing_secret="   ")
    with pytest.raises(RuntimeError):
        blank.validate_runtime()
    assert Settings.model_fields["approval_signing_secret"].default == ""


def test_settings_database_url_resolution_from_mysql_variables(tmp_path: Path) -> None:
    explicit = _settings(tmp_path, database_url="mysql+pymysql://u:p@db:3306/app")
    assert explicit.resolved_database_url() == "mysql+pymysql://u:p@db:3306/app"
    assembled = _settings(
        tmp_path,
        database_url="",
        mysql_host="127.0.0.1",
        mysql_port=3307,
        mysql_database="procurepilot",
        mysql_user="user",
        mysql_password="p@ss:word/1",  # pragma: allowlist secret
    )
    url = assembled.resolved_database_url()
    assert url.startswith(
        "mysql+pymysql://user:p%40ss%3Aword%2F1@127.0.0.1:3307/procurepilot"  # pragma: allowlist secret
    )
    assert "charset=utf8mb4" in url
    defaults = _settings(tmp_path, database_url="")
    assert "localhost:3306/procurepilot" in defaults.resolved_database_url()
    assert defaults.redis_url.startswith("redis://localhost:6379/")
    assert defaults.fixture_base_url.startswith("http://localhost:8100")


def test_settings_budget_defaults(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    assert settings.approval_timeout_seconds == 600
    assert settings.max_steps > 0
    assert settings.max_tokens_per_run > 0
    assert settings.max_seconds_per_run > 0
    assert settings.fixture_admin_token == ""


def test_fixture_client_parses_success_and_structured_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/drafts":
            return httpx.Response(200, json={"draft_id": "draft_1", "quote_version": 1})
        if request.url.path == "/api/orders":
            return httpx.Response(
                409,
                json={
                    "error": {
                        "error_type": "price_changed",
                        "message": "price changed",
                        "retryable": False,
                        "suggested_fix": "reapprove",
                        "current_quote_version": 2,
                        "current_expected_total": "4499.00",
                    }
                },
            )
        return httpx.Response(404, json={"detail": "missing"})

    transport = httpx.MockTransport(handler)
    client = FixtureClient("http://fixture.test", timeout=1.0, transport=transport)
    draft = client.create_draft({"merchant_id": "northshop"})
    assert draft["draft_id"] == "draft_1"
    with pytest.raises(FixtureErrorResponse) as exc_info:
        client.create_order({"approval_token": "not-a-real-token"})
    error = exc_info.value
    assert error.status_code == 409
    assert error.error_type == "price_changed"
    assert error.retryable is False
    assert error.suggested_fix == "reapprove"
    assert error.extra == {
        "current_quote_version": 2,
        "current_expected_total": "4499.00",
    }
    client.close()


def test_fixture_client_maps_timeouts_and_transport_failures() -> None:
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated timeout", request=request)

    client = FixtureClient(
        "http://fixture.test",
        timeout=1.0,
        transport=httpx.MockTransport(timeout_handler),
    )
    with pytest.raises(FixtureUnavailableError) as exc_info:
        client.create_order({"approval_token": "x"})
    assert exc_info.value.timeout is True
    assert client.healthz() is False
    client.close()

    def ok_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/healthz":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(502, text="not json")

    healthy_client = FixtureClient(
        "http://fixture.test",
        timeout=1.0,
        transport=httpx.MockTransport(ok_handler),
    )
    assert healthy_client.healthz() is True
    with pytest.raises(FixtureUnavailableError):
        healthy_client.get_order("order_1")
    healthy_client.close()


def test_in_memory_rate_limiter_allows_then_blocks_and_expires() -> None:
    clock = [100.0]
    limiter = InMemoryRateLimiter(window_seconds=10, clock=lambda: clock[0])
    assert limiter.ping() is True
    first = limiter.hit("create_run", "employee", limit=2)
    second = limiter.hit("create_run", "employee", limit=2)
    third = limiter.hit("create_run", "employee", limit=2)
    assert (first.allowed, second.allowed, third.allowed) == (True, True, False)
    assert third.remaining == 0
    assert second.remaining == 0
    assert third.retry_after_seconds >= 1
    assert limiter.hit("create_run", "manager", limit=1).allowed is True
    assert limiter.hit("approval", "employee", limit=1).allowed is True
    clock[0] = 111.0
    assert limiter.hit("create_run", "employee", limit=2).allowed is True
    limiter.close()


class _FakeRedis:
    """Models the Lua script's atomic INCR + TTL repair semantics."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.counts: dict[str, int] = {}
        self.expires: dict[str, int] = {}
        self.eval_calls = 0
        self.last_script = ""

    def eval(self, script: str, numkeys: int, *keys_and_args: object) -> list[int]:
        if self.fail:
            raise redis_package.ConnectionError("redis down")
        assert numkeys == 1
        key = str(keys_and_args[0])
        window = int(str(keys_and_args[1]))
        self.eval_calls += 1
        self.last_script = script
        count = self.counts.get(key, 0) + 1
        self.counts[key] = count
        ttl = self.expires.get(key, -1)
        if count == 1 or ttl < 0:
            self.expires[key] = window
            ttl = window
        return [count, ttl]

    def ping(self) -> bool:
        if self.fail:
            raise redis_package.ConnectionError("redis down")
        return True

    def close(self) -> None:
        return None


def test_redis_rate_limiter_lua_is_atomic_repairs_ttl_and_fails_open() -> None:
    fake = _FakeRedis()
    limiter = RedisRateLimiter(
        "redis://unused:6379/0",
        window_seconds=30,
        key_prefix="procurepilot:test",
        client=fake,
    )
    first = limiter.hit("create_run", "employee", limit=1)
    second = limiter.hit("create_run", "employee", limit=1)
    assert first.allowed is True
    assert second.allowed is False
    assert second.remaining == 0
    assert second.retry_after_seconds == 30
    key = "procurepilot:test:create_run:employee"
    assert fake.counts[key] == 2
    assert fake.expires[key] == 30
    assert "INCR" in fake.last_script
    assert "EXPIRE" in fake.last_script
    assert fake.eval_calls == 2
    assert limiter.ping() is True

    # An existing key without TTL (e.g. crash between legacy INCR/EXPIRE) gets repaired.
    orphan_key = "procurepilot:test:create_run:orphan"
    fake.counts[orphan_key] = 4
    repaired = limiter.hit("create_run", "orphan", limit=5)
    assert repaired.allowed is True
    assert repaired.retry_after_seconds == 0
    assert fake.expires[orphan_key] == 30

    # Existing positive TTL is preserved rather than reset on every hit.
    fake.expires[key] = 7
    third = limiter.hit("create_run", "employee", limit=5)
    assert third.allowed is True
    assert fake.expires[key] == 7

    failing = RedisRateLimiter(
        "redis://unused:6379/0",
        window_seconds=30,
        client=_FakeRedis(fail=True),
    )
    result = failing.hit("create_run", "employee", limit=1)
    assert result.allowed is True
    assert result.degraded is True
    assert result.remaining == 1
    assert result.retry_after_seconds == 0
    assert failing.ping() is False
    limiter.close()
    failing.close()
