from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from backend.app.config import Settings
from backend.app.db import create_db_engine
from backend.app.models import Base, LlmUsageLedger
from backend.app.usage_ledger import SqlAlchemyUsageLedger
from backend.gateway import (
    CallBudget,
    CallContext,
    InMemoryUsageLedger,
    ModelCallLayer,
    TierConfig,
    UsageLedgerEntry,
    UsageLedgerError,
    resolve_tiers,
)
from backend.model.fake import (
    ScriptedModelProvider,
    proposal_response,
    scripted_error_response,
)
from backend.model.provider import (
    ChatMessage,
    DeepSeekProvider,
    ModelRequest,
    ModelResponse,
    ModelUsage,
)
from tests.backend.helpers import TEST_APPROVAL_KEY


class RecordingProvider:
    def __init__(
        self,
        responses: list[Any] | None = None,
        *,
        provider_name: str = "fake_provider",
        model: str = "deepseek-flash",
        thinking: str = "disabled",
        api_key: str = "",
    ) -> None:
        self.provider_name = provider_name
        self.model = model
        self.thinking = thinking
        self._api_key = api_key
        self.responses: list[Any] = list(responses or [])
        self.requests: list[ModelRequest] = []
        self.closed = False

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if not self.responses:
            return scripted_error_response(
                "model_not_scripted", message="no response", retryable=False
            )
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        assert isinstance(item, ModelResponse)
        return item

    def close(self) -> None:
        self.closed = True


def _request(purpose: str = "unit_test") -> ModelRequest:
    return ModelRequest(
        messages=[ChatMessage(role="user", content="Return JSON")],
        response_format={"type": "json_object"},
        purpose=purpose,
    )


def _ok(
    *,
    model: str = "deepseek-flash",
    thinking: str = "disabled",
    prompt_tokens: int = 100,
    completion_tokens: int = 60,
    cost: float | None = 0.05,
    content: str = "{}",
) -> ModelResponse:
    total = prompt_tokens + completion_tokens
    return ModelResponse(
        ok=True,
        content=content,
        usage=ModelUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total,
            estimated_cost_cny=cost,
        ),
        model=model,
        thinking=thinking,
        latency_ms=7,
        attempts=1,
    )


def test_gateway_routes_fast_and_strong_to_distinct_providers_and_validates_tiers() -> None:
    fast = RecordingProvider(
        [_ok(thinking="disabled")], provider_name="fast_fake", thinking="disabled"
    )
    strong = RecordingProvider(
        [_ok(thinking="enabled")], provider_name="strong_fake", thinking="enabled"
    )
    ledger = InMemoryUsageLedger()
    layer = ModelCallLayer(fast_provider=fast, strong_provider=strong, ledger=ledger)
    assert layer.tiers["fast"].model == "deepseek-flash"
    assert layer.tiers["fast"].thinking == "disabled"
    assert layer.tiers["strong"].model == "deepseek-flash"
    assert layer.tiers["strong"].thinking == "enabled"
    context = CallContext(run_id="run_1", actor="demo:employee", purpose="routing")
    fast_response = layer.complete("fast", _request(), context)
    strong_response = layer.complete("strong", _request(), context)
    assert fast_response.ok is True and strong_response.ok is True
    assert len(fast.requests) == 1 and len(strong.requests) == 1
    assert len(ledger.entries) == 2
    by_tier = {entry.tier: entry for entry in ledger.entries}
    assert by_tier["fast"].provider == "fast_fake"
    assert by_tier["fast"].requested_thinking == "disabled"
    assert by_tier["strong"].provider == "strong_fake"
    assert by_tier["strong"].requested_thinking == "enabled"
    assert by_tier["fast"].requested_model == "deepseek-flash"
    assert by_tier["strong"].requested_model == "deepseek-flash"
    assert by_tier["fast"].response_model == "deepseek-flash"
    assert by_tier["strong"].thinking == "enabled"
    assert by_tier["fast"].call_id == fast_response.ledger_call_id

    unknown = layer.complete("slow", _request(), context)
    assert unknown.ok is False and unknown.error is not None
    assert unknown.error.error_type == "model_tier_unknown"
    assert unknown.error.retryable is False
    assert len(fast.requests) == 1 and len(strong.requests) == 1
    assert len(ledger.entries) == 2

    with pytest.raises(ValueError, match="deepseek-flash"):
        TierConfig(name="fast", model="deepseek-chat", thinking="disabled")
    with pytest.raises(ValueError, match="deepseek-flash"):
        TierConfig(name="strong", model="deepseek-flask", thinking="enabled")
    with pytest.raises(ValueError, match="thinking"):
        TierConfig(name="fast", model="deepseek-flash", thinking="enabled")
    with pytest.raises(ValueError):
        resolve_tiers({"slow": TierConfig(name="fast")})
    with pytest.raises(ValueError, match="provider"):
        ModelCallLayer(fast_provider=fast, ledger=ledger)
    with pytest.raises(ValueError, match="provider"):
        ModelCallLayer(ledger=ledger)


def test_gateway_single_provider_reuse_keeps_requested_thinking_in_ledger() -> None:
    shared = RecordingProvider(
        [_ok(thinking="disabled"), _ok(thinking="disabled")],
        provider_name="scripted_fake",
    )
    ledger = InMemoryUsageLedger()
    layer = ModelCallLayer(model_provider=shared, ledger=ledger)
    context = CallContext(actor="demo:employee", purpose="compat")
    assert layer.complete("fast", _request(), context).ok
    assert layer.complete("strong", _request(), context).ok
    assert len(shared.requests) == 2
    entries = ledger.entries
    assert len(entries) == 2
    assert entries[0].requested_thinking == "disabled"
    assert entries[1].requested_thinking == "enabled"
    assert entries[1].tier == "strong"
    # The injected provider's own thinking is preserved on the response.
    assert entries[1].thinking == "disabled"


def test_gateway_retries_retryable_errors_once_ledger_row_and_exhaustion() -> None:
    provider = RecordingProvider(
        [
            scripted_error_response("model_timeout", retryable=True),
            scripted_error_response("model_rate_limited", retryable=True, status_code=429),
            _ok(content='{"ok":true}'),
        ],
        provider_name="retry_fake",
    )
    sleeps: list[float] = []
    ledger = InMemoryUsageLedger()
    layer = ModelCallLayer(
        model_provider=provider,
        ledger=ledger,
        max_retries=2,
        sleep=sleeps.append,
        clock=lambda: 10.0,
    )
    response = layer.complete(
        "fast", _request(), CallContext(run_id="run_retry", actor="a", purpose="p")
    )
    assert response.ok is True
    assert response.attempts == 3
    assert len(provider.requests) == 3
    assert sleeps == [0.2, 0.4]
    assert len(ledger.entries) == 1
    entry = ledger.entries[0]
    assert entry.status == "ok"
    assert entry.attempts == 3
    assert entry.retries == 2
    assert entry.prompt_tokens == 100
    assert entry.completion_tokens == 60
    assert entry.total_tokens == 160
    assert entry.estimated_cost_cny == 0.05

    exhausted_provider = RecordingProvider(
        [
            scripted_error_response("model_server_error", retryable=True, status_code=503),
            scripted_error_response("model_rate_limited", retryable=True, status_code=429),
            scripted_error_response("model_timeout", retryable=True),
        ],
        provider_name="exhausted_fake",
    )
    exhausted_ledger = InMemoryUsageLedger()
    exhausted_sleeps: list[float] = []
    exhausted_layer = ModelCallLayer(
        model_provider=exhausted_provider,
        ledger=exhausted_ledger,
        max_retries=2,
        sleep=exhausted_sleeps.append,
        clock=lambda: 0.0,
    )
    failed = exhausted_layer.complete("fast", _request(), CallContext(purpose="p"))
    assert failed.ok is False and failed.error is not None
    assert failed.error.error_type == "model_timeout"
    assert failed.error.retryable is True
    assert failed.error.attempts == 3
    assert failed.attempts == 3
    assert exhausted_sleeps == [0.2, 0.4]
    assert len(exhausted_ledger.entries) == 1
    row = exhausted_ledger.entries[0]
    assert row.status == "error"
    assert row.error_type == "model_timeout"
    assert row.retryable is True
    assert row.attempts == 3
    assert row.retries == 2
    assert row.total_tokens == 0
    assert row.estimated_cost_cny is None


def test_gateway_non_retryable_and_read_only_false_do_not_retry() -> None:
    for error_type in (
        "model_auth_error",
        "model_bad_request",
        "model_response_parse_error",
        "model_not_configured",
    ):
        provider = RecordingProvider(
            [scripted_error_response(error_type, retryable=False)],
            provider_name="nr_fake",
        )
        ledger = InMemoryUsageLedger()
        sleeps: list[float] = []
        layer = ModelCallLayer(
            model_provider=provider,
            ledger=ledger,
            max_retries=3,
            sleep=sleeps.append,
        )
        response = layer.complete("fast", _request(), CallContext(purpose="p"))
        assert response.ok is False and response.error is not None
        assert response.error.error_type == error_type
        assert response.attempts == 1
        assert len(provider.requests) == 1
        assert sleeps == []
        assert ledger.entries[0].attempts == 1
        assert ledger.entries[0].retries == 0
        assert ledger.entries[0].status == "error"

    provider = RecordingProvider(
        [
            scripted_error_response("model_timeout", retryable=True),
            scripted_error_response("model_timeout", retryable=True),
        ],
        provider_name="nonro_fake",
    )
    ledger = InMemoryUsageLedger()
    sleeps = []
    layer = ModelCallLayer(
        model_provider=provider, ledger=ledger, max_retries=3, sleep=sleeps.append
    )
    response = layer.complete(
        "fast",
        _request(),
        CallContext(read_only=False, max_attempts=6, purpose="mutation_like"),
    )
    assert response.ok is False and response.error is not None
    assert response.attempts == 1
    assert len(provider.requests) == 1
    assert sleeps == []
    assert ledger.entries[0].read_only is False
    assert ledger.entries[0].attempts == 1
    assert ledger.entries[0].retryable is True

    with pytest.raises(ValueError, match="max_attempts"):
        CallContext(max_attempts=7)
    with pytest.raises(ValueError):
        CallContext(max_attempts=0)
    with pytest.raises(ValueError):
        CallContext(read_only="yes")  # type: ignore[arg-type]


def test_gateway_provider_exceptions_are_structured_scrubbed_and_retried() -> None:
    secret = "sk-gateway-secret-unit-0001"  # pragma: allowlist secret
    provider = RecordingProvider(
        [
            TimeoutError("timed out"),
            RuntimeError(f"boom Authorization: Bearer {secret}"),
        ],
        provider_name="exception_fake",
        api_key=secret,
    )
    ledger = InMemoryUsageLedger()
    sleeps: list[float] = []
    layer = ModelCallLayer(
        model_provider=provider,
        ledger=ledger,
        max_retries=1,
        sleep=sleeps.append,
        clock=lambda: 0.0,
    )
    response = layer.complete(
        "fast",
        _request(),
        CallContext(run_id="run_exc", actor="a", purpose="p"),
    )
    assert response.ok is False and response.error is not None
    assert response.error.error_type == "model_provider_exception"
    assert response.attempts == 2
    assert len(provider.requests) == 2
    assert sleeps == [0.2]
    serialized = response.model_dump_json()
    assert secret not in serialized
    assert "Bearer" not in serialized
    assert secret not in repr(layer)
    assert len(ledger.entries) == 1
    entry = ledger.entries[0]
    assert entry.status == "error"
    assert entry.error_type == "model_provider_exception"
    assert entry.attempts == 2
    assert entry.response_model is None
    assert secret not in json.dumps(entry.to_dict(), ensure_ascii=False)

    timeout_provider = RecordingProvider(
        [TimeoutError("first"), _ok()], provider_name="timeout_fake"
    )
    timeout_layer = ModelCallLayer(
        model_provider=timeout_provider,
        ledger=InMemoryUsageLedger(),
        max_retries=1,
        sleep=lambda _seconds: None,
    )
    recovered = timeout_layer.complete("fast", _request(), CallContext(purpose="p"))
    assert recovered.ok is True
    assert recovered.attempts == 2
    assert len(timeout_provider.requests) == 2


def test_gateway_budget_denies_without_provider_call_and_writes_budget_row() -> None:
    provider = RecordingProvider([_ok(), _ok(), _ok()], provider_name="budget_fake")
    ledger = InMemoryUsageLedger()
    layer = ModelCallLayer(model_provider=provider, ledger=ledger)
    first = layer.complete(
        "fast",
        _request(),
        CallContext(run_id="run_budget", actor="a", purpose="p"),
    )
    assert first.ok is True
    assert len(provider.requests) == 1

    for budget in (
        CallBudget(max_calls=1),
        CallBudget(max_tokens=160),
        CallBudget(max_cost_cny=0.05),
    ):
        denied = layer.complete(
            "fast",
            _request(),
            CallContext(run_id="run_budget", actor="a", purpose="p", budget=budget),
        )
        assert denied.ok is False and denied.error is not None
        assert denied.error.error_type == "model_budget_exceeded"
        assert denied.error.retryable is False
        assert denied.attempts == 0
        assert len(provider.requests) == 1
    budget_rows = [entry for entry in ledger.entries if entry.status == "budget_denied"]
    assert len(budget_rows) == 3
    assert all(entry.error_type == "model_budget_exceeded" for entry in budget_rows)
    assert all(entry.attempts == 0 and entry.retries == 0 for entry in budget_rows)
    assert all(entry.run_id == "run_budget" for entry in budget_rows)
    totals = ledger.totals_for_run("run_budget")
    assert totals.calls == 4
    assert totals.total_tokens == 160
    assert totals.cost_cny == 0.05
    assert totals.cost_unknown_calls == 0

    zero_provider = RecordingProvider([_ok()], provider_name="zero_fake")
    zero_ledger = InMemoryUsageLedger()
    zero_layer = ModelCallLayer(model_provider=zero_provider, ledger=zero_ledger)
    denied_zero = zero_layer.complete(
        "fast",
        _request(),
        CallContext(run_id="run_zero", actor="a", purpose="p", budget=CallBudget(max_calls=0)),
    )
    assert denied_zero.ok is False
    assert len(zero_provider.requests) == 0
    assert zero_ledger.entries[0].status == "budget_denied"


def test_gateway_budget_cost_unknown_fails_closed_before_and_after_call() -> None:
    provider = RecordingProvider(
        [_ok(cost=None), _ok(cost=None)], provider_name="unknown_cost_fake"
    )
    ledger = InMemoryUsageLedger()
    layer = ModelCallLayer(model_provider=provider, ledger=ledger)
    response = layer.complete(
        "fast",
        _request(),
        CallContext(
            run_id="run_unknown_cost",
            actor="a",
            purpose="p",
            budget=CallBudget(max_cost_cny=1.0),
        ),
    )
    assert response.ok is False and response.error is not None
    assert response.error.error_type == "model_budget_exceeded"
    assert len(provider.requests) == 1
    assert ledger.entries[0].status == "budget_denied"
    assert ledger.entries[0].estimated_cost_cny is None
    totals = ledger.totals_for_run("run_unknown_cost")
    assert totals.calls == 1
    assert totals.cost_unknown_calls == 0  # budget_denied is not a priced call

    # A prior ok/error call with unknown cost blocks later cost-limited calls.
    preloaded = InMemoryUsageLedger()
    preloaded.record(
        UsageLedgerEntry(
            call_id="llm_prior",
            run_id="run_prior",
            actor="a",
            tier="fast",
            purpose="p",
            provider="fake",
            requested_model="deepseek-flash",
            requested_thinking="disabled",
            response_model="deepseek-flash",
            thinking="disabled",
            status="ok",
            attempts=1,
            retries=0,
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
            estimated_cost_cny=None,
        )
    )
    provider2 = RecordingProvider([_ok()], provider_name="unknown_cost_fake_2")
    layer2 = ModelCallLayer(model_provider=provider2, ledger=preloaded)
    denied = layer2.complete(
        "fast",
        _request(),
        CallContext(
            run_id="run_prior",
            actor="a",
            purpose="p",
            budget=CallBudget(max_cost_cny=1.0),
        ),
    )
    assert denied.ok is False and denied.error is not None
    assert denied.error.error_type == "model_budget_exceeded"
    assert len(provider2.requests) == 0
    assert preloaded.list_for_run("run_prior")[-1].status == "budget_denied"
    assert preloaded.totals_for_run("run_prior").cost_unknown_calls == 1


def test_gateway_ledger_failure_is_fail_loud_model_ledger_error() -> None:
    class FailingLedger:
        def __init__(self) -> None:
            self.record_calls = 0
            self.totals_calls = 0

        def record(self, entry: UsageLedgerEntry) -> None:
            self.record_calls += 1
            raise RuntimeError("db password=secret-ledger-unit")

        def totals_for_run(self, run_id: str) -> Any:
            self.totals_calls += 1
            raise RuntimeError("db password=secret-ledger-unit")

        def list_for_run(self, run_id: str) -> list[UsageLedgerEntry]:
            return []

    provider = RecordingProvider([_ok(), _ok()], provider_name="ledger_fail_fake")
    ledger = FailingLedger()
    layer = ModelCallLayer(model_provider=provider, ledger=ledger)
    response = layer.complete(
        "fast", _request(), CallContext(run_id="run_ledger", actor="a", purpose="p")
    )
    assert response.ok is False and response.error is not None
    assert response.error.error_type == "model_ledger_error"
    assert response.error.retryable is False
    assert "secret-ledger-unit" not in response.model_dump_json()
    assert response.ledger_call_id is None
    assert ledger.record_calls == 1

    read_error = layer.complete(
        "fast",
        _request(),
        CallContext(
            run_id="run_ledger",
            actor="a",
            purpose="p",
            budget=CallBudget(max_calls=1),
        ),
    )
    assert read_error.ok is False and read_error.error is not None
    assert read_error.error.error_type == "model_ledger_error"
    assert ledger.totals_calls == 1
    assert "secret-ledger-unit" not in read_error.model_dump_json()

    # Budget-denied ledger write failure must not fake a clean budget denial.
    class RecordFailOnly(FailingLedger):
        def totals_for_run(self, run_id: str) -> Any:
            from backend.gateway import LedgerTotals

            return LedgerTotals(calls=5)

    record_fail = RecordFailOnly()
    layer2 = ModelCallLayer(model_provider=provider, ledger=record_fail)
    denied = layer2.complete(
        "fast",
        _request(),
        CallContext(
            run_id="run_ledger",
            actor="a",
            purpose="p",
            budget=CallBudget(max_calls=1),
        ),
    )
    assert denied.ok is False and denied.error is not None
    assert denied.error.error_type == "model_ledger_error"
    assert record_fail.record_calls == 1


def test_sqlalchemy_usage_ledger_records_totals_list_and_unique_call_id(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'ledger.db').as_posix()}")
    Base.metadata.create_all(engine)
    try:
        ledger = SqlAlchemyUsageLedger(engine=engine)
        ok_entry = UsageLedgerEntry(
            call_id="llm_sql_1",
            run_id="run_sql",
            request_id="req_sql",
            actor="demo:employee",
            tier="fast",
            purpose="procurement_plan",
            provider="scripted",
            requested_model="deepseek-flash",
            requested_thinking="disabled",
            response_model="deepseek-flash",
            thinking="disabled",
            status="ok",
            error_type=None,
            retryable=False,
            attempts=2,
            retries=1,
            prompt_tokens=110,
            completion_tokens=50,
            total_tokens=160,
            estimated_cost_cny=0.0123,
            latency_ms=12,
            created_at="2026-12-16T00:00:00+00:00",
        )
        error_entry = UsageLedgerEntry(
            call_id="llm_sql_2",
            run_id="run_sql",
            request_id="req_sql_2",
            actor="demo:employee",
            tier="fast",
            purpose="policy_rag_answer",
            provider="deepseek",
            requested_model="deepseek-flash",
            requested_thinking="disabled",
            status="error",
            error_type="model_timeout",
            retryable=True,
            attempts=3,
            retries=2,
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            estimated_cost_cny=None,
            latency_ms=30,
            created_at="2026-12-16T00:00:01+00:00",
            read_only=True,
        )
        ledger.record(ok_entry)
        ledger.record(error_entry)
        totals = ledger.totals_for_run("run_sql")
        assert totals == {
            "calls": 2,
            "total_tokens": 160,
            "prompt_tokens": 110,
            "completion_tokens": 50,
            "cost_cny": 0.0123,
            "cost_unknown_calls": 1,
        }
        assert totals.calls == 2 and totals.cost_unknown_calls == 1
        rows = ledger.list_for_run("run_sql")
        assert [row.call_id for row in rows] == ["llm_sql_1", "llm_sql_2"]
        assert rows[0].attempts == 2 and rows[0].retries == 1
        assert rows[0].estimated_cost_cny == pytest.approx(0.0123)
        assert rows[1].error_type == "model_timeout"
        assert rows[1].estimated_cost_cny is None
        with engine.connect() as connection:
            stored = connection.execute(select(LlmUsageLedger.call_id)).scalars().all()
            assert list(stored) == ["llm_sql_1", "llm_sql_2"]
        with pytest.raises(UsageLedgerError):
            ledger.record(ok_entry)
    finally:
        engine.dispose()


def test_factory_default_layer_constructs_locked_deepseek_providers_and_closes() -> None:
    secret = "sk-factory-default-unit-0001"  # pragma: allowlist secret
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "model": "deepseek-flash",
                "choices": [
                    {
                        "message": {"content": '{"ok":true}'},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
            },
        )

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        approval_signing_secret=TEST_APPROVAL_KEY,
        deepseek_api_key=secret,
        deepseek_base_url="https://deepseek.test",
        deepseek_timeout_seconds=5.0,
        deepseek_max_retries=2,
        deepseek_input_price_cny_per_million=2.0,
        deepseek_output_price_cny_per_million=8.0,
    )
    from backend.app.model_gateway import build_model_call_layer

    ledger = InMemoryUsageLedger()
    layer = build_model_call_layer(
        settings,
        ledger=ledger,
        transport=httpx.MockTransport(handler),
        sleep=lambda _seconds: None,
        clock=lambda: 0.0,
    )
    try:
        fast_provider = layer.provider_for_tier("fast")
        strong_provider = layer.provider_for_tier("strong")
        assert isinstance(fast_provider, DeepSeekProvider)
        assert isinstance(strong_provider, DeepSeekProvider)
        assert fast_provider is not strong_provider
        assert fast_provider.thinking == "disabled"
        assert strong_provider.thinking == "enabled"
        assert fast_provider.max_retries == 0
        assert strong_provider.max_retries == 0
        assert fast_provider.model == "deepseek-flash"
        assert strong_provider.model == "deepseek-flash"
        assert secret not in repr(layer)
        context = CallContext(run_id="run_factory", actor="a", purpose="p")
        assert layer.complete("fast", _request(), context).ok is True
        assert layer.complete("strong", _request(), context).ok is True
        assert len(captured) == 2
        bodies = [json.loads(request.content) for request in captured]
        assert bodies[0]["model"] == "deepseek-flash"
        assert bodies[0]["thinking"] == {"type": "disabled"}
        assert bodies[1]["model"] == "deepseek-flash"
        assert bodies[1]["thinking"] == {"type": "enabled"}
        assert all(secret not in json.dumps(entry.to_dict()) for entry in ledger.entries)
        assert len(ledger.entries) == 2
        assert ledger.entries[0].provider == "deepseek"
        assert ledger.entries[0].requested_thinking == "disabled"
        assert ledger.entries[1].requested_thinking == "enabled"
        assert ledger.entries[0].estimated_cost_cny == pytest.approx(
            (11 * 2.0 + 7 * 8.0) / 1_000_000
        )
    finally:
        layer.close()
    fast_provider_after = layer.provider_for_tier("fast")
    strong_provider_after = layer.provider_for_tier("strong")
    assert isinstance(fast_provider_after, DeepSeekProvider)
    assert isinstance(strong_provider_after, DeepSeekProvider)
    assert fast_provider_after._client.is_closed is True
    assert strong_provider_after._client.is_closed is True

    injected = ScriptedModelProvider(
        [proposal_response({"merchant_id": "northshop", "sku": "NS-A1", "qty": 1, "rationale": "ok"})]
    )
    injected_layer = build_model_call_layer(
        settings, model_provider=injected, ledger=InMemoryUsageLedger()
    )
    assert injected_layer.provider_for_tier("fast") is injected
    assert injected_layer.provider_for_tier("strong") is injected
    injected_layer.close()
    # Injected providers are owned by the caller and never closed by the layer.
    assert injected.model == "deepseek-flash"

    with_source_key = Settings(
        _env_file=None,  # type: ignore[call-arg]
        approval_signing_secret=TEST_APPROVAL_KEY,
        deepseek_api_key=secret,
    )
    assert secret not in repr(with_source_key)
    assert "sk-" not in repr(layer)
