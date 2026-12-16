from __future__ import annotations

import json
import math
from collections.abc import Sequence
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from backend.app.config import Settings
from backend.model.embedding import (
    CachedEmbeddingProvider,
    DashScopeEmbeddingProvider,
    EmbeddingConfigurationError,
    EmbeddingError,
    FakeEmbeddingProvider,
    HashingEmbeddingProvider,
    SiliconFlowEmbeddingProvider,
    build_embedding_provider,
)

TEST_SILICONFLOW_KEY = "test-siliconflow-key-unit-0001"  # pragma: allowlist secret
TEST_DASHSCOPE_KEY = "test-dashscope-key-unit-0002"  # pragma: allowlist secret


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    norm_left = math.sqrt(sum(a * a for a in left))
    norm_right = math.sqrt(sum(b * b for b in right))
    return dot / (norm_left * norm_right)


class CountingEmbeddingProvider:
    provider_name = "counting"
    model = "counting-v1"
    dimension = 3

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.closed = False

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        items = list(texts)
        self.calls.append(items)
        return [
            [float(len(text)), float(sum(ord(char) for char in text) % 11), 1.0]
            for text in items
        ]

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]

    def close(self) -> None:
        self.closed = True


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "embedding_provider": "fake",
        "siliconflow_api_key": "",
        "dashscope_api_key": "",
        "chroma_mode": "persistent",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def test_hashing_embedding_is_deterministic_normalized_and_chinese_aware() -> None:
    provider = HashingEmbeddingProvider()
    assert isinstance(provider, FakeEmbeddingProvider)
    assert provider.provider_name == "fake"
    assert provider.dimension == 384
    query = "采购预算上限是多少？超过 4000.00 CNY 是否允许"
    related = "采购预算上限（v1）：单笔订单商品价格上限为 4000.00 CNY，超过必须拒绝。"
    unrelated = "Agent 只创建订单并交接至待付款状态，不执行支付。"
    first = provider.embed([query, related, unrelated])
    second = HashingEmbeddingProvider().embed([query, related, unrelated])
    assert first == second
    assert all(len(vector) == 384 for vector in first)
    for vector in first:
        assert math.isclose(math.sqrt(sum(v * v for v in vector)), 1.0, rel_tol=1e-6)
    related_similarity = _cosine(first[0], first[1])
    unrelated_similarity = _cosine(first[0], first[2])
    assert related_similarity > 0.35
    assert related_similarity > unrelated_similarity + 0.2
    assert provider.embed([]) == []
    assert provider.embed_one("采购预算") == provider.embed(["采购预算"])[0]
    assert "secret" not in repr(provider).lower()


def test_hashing_embedding_rejects_empty_and_non_string_inputs() -> None:
    provider = HashingEmbeddingProvider()
    assert provider.embed([]) == []
    for bad in ("", "   ", "\n\t"):
        with pytest.raises(EmbeddingError) as exc_info:
            provider.embed([bad])
        assert exc_info.value.error_type == "embedding_invalid_input"
        assert exc_info.value.retryable is False
    with pytest.raises(EmbeddingError):
        provider.embed([123])  # type: ignore[list-item]
    with pytest.raises(EmbeddingError):
        provider.embed("not-a-sequence")
    with pytest.raises(EmbeddingError):
        provider.embed_one("")
    with pytest.raises(EmbeddingError):
        provider.embed_one(None)  # type: ignore[arg-type]
    punctuation = provider.embed_one("！！！")
    assert len(punctuation) == 384
    with pytest.raises(EmbeddingConfigurationError):
        HashingEmbeddingProvider(dimension=8)


def test_cached_embedding_dedupes_batch_caches_lru_and_isolates_models() -> None:
    inner = CountingEmbeddingProvider()
    cached = CachedEmbeddingProvider(inner, max_entries=2)
    assert cached.provider_name == "counting"
    assert cached.model == "counting-v1"
    assert cached.dimension == 3

    first = cached.embed(["alpha", "beta", "alpha", "alpha"])
    assert inner.calls == [["alpha", "beta"]]
    assert len(first) == 4
    assert first[0] == first[2] == first[3]
    stats = cached.cache_stats()
    assert stats["requests"] == 4
    assert stats["misses"] == 2
    assert stats["hits"] == 0
    assert stats["duplicate_texts"] == 2
    assert stats["embedded_texts"] == 2
    assert stats["inner_calls"] == 1
    assert stats["entries"] == 2

    second = cached.embed(["beta", "alpha"])
    assert inner.calls == [["alpha", "beta"]]
    assert second[0] == first[1]
    assert second[1] == first[0]
    stats = cached.cache_stats()
    assert stats["hits"] == 2
    assert stats["requests"] == 6

    cached.embed(["gamma"])
    assert inner.calls == [["alpha", "beta"], ["gamma"]]
    stats = cached.cache_stats()
    assert stats["entries"] == 2
    assert stats["evictions"] == 1

    # Most recently used order was beta -> alpha (beta moved first, then alpha);
    # gamma insertion evicted beta. Alpha is still cached.
    cached.embed(["alpha"])
    assert len(inner.calls) == 2
    cached.embed(["beta"])
    assert len(inner.calls) == 3

    cached.embed_one("alpha")
    assert len(inner.calls) == 3
    cached.embed_one("delta")
    assert len(inner.calls) == 4
    assert cached.cache_stats()["embed_one_calls"] == 2

    inner.model = "counting-v2"
    cached.embed(["alpha"])
    assert len(inner.calls) == 5
    assert cached.model == "counting-v2"
    inner.provider_name = "counting-alt"
    cached.embed(["alpha"])
    assert len(inner.calls) == 6
    assert cached.provider_name == "counting-alt"
    assert cached.embed([]) == []
    cached.close()
    assert inner.closed is True


def test_cached_embedding_zero_entries_disables_cache_and_validates_inputs() -> None:
    inner = CountingEmbeddingProvider()
    cached = CachedEmbeddingProvider(inner, max_entries=0)
    cached.embed(["alpha"])
    cached.embed(["alpha"])
    assert inner.calls == [["alpha"], ["alpha"]]
    cached.embed_one("alpha")
    assert inner.calls == [["alpha"], ["alpha"], ["alpha"]]
    stats = cached.cache_stats()
    assert stats["entries"] == 0
    assert stats["hits"] == 0
    assert stats["max_entries"] == 0
    assert stats["misses"] == 3

    with pytest.raises(EmbeddingError):
        cached.embed([""])
    with pytest.raises(EmbeddingError):
        cached.embed_one("  ")
    assert len(inner.calls) == 3
    with pytest.raises(EmbeddingConfigurationError):
        CachedEmbeddingProvider(inner, max_entries=-1)


def test_siliconflow_request_headers_batch_split_and_out_of_order_index() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        payload = json.loads(request.content)
        inputs = payload["input"]
        data: list[dict[str, Any]] = []
        for index, text in enumerate(inputs):
            marker = int(text.split("-")[1])
            data.append(
                {
                    "index": index,
                    "embedding": [float(marker + 1), 0.5, 0.25, 0.125],
                }
            )
        # Deliberately return records out of index order.
        data.reverse()
        return httpx.Response(200, json={"data": data})

    sleeps: list[float] = []
    provider = SiliconFlowEmbeddingProvider(
        TEST_SILICONFLOW_KEY,
        model="test-embedding-model",
        base_url="https://api.siliconflow.test/v1",
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
        clock=lambda: 0.0,
    )
    texts = [f"text-{index}" for index in range(33)]
    vectors = provider.embed(texts)
    assert provider.dimension == 4
    assert len(vectors) == 33
    assert [vector[0] for vector in vectors] == [float(i + 1) for i in range(33)]
    assert len(captured) == 2
    assert len(json.loads(captured[0].content)["input"]) == 32
    assert len(json.loads(captured[1].content)["input"]) == 1
    request = captured[0]
    assert request.url == httpx.URL("https://api.siliconflow.test/v1/embeddings")
    assert request.headers["authorization"] == f"Bearer {TEST_SILICONFLOW_KEY}"
    assert request.headers["content-type"] == "application/json"
    body = json.loads(request.content)
    assert body["model"] == "test-embedding-model"
    assert sleeps == []
    assert TEST_SILICONFLOW_KEY not in repr(provider)
    assert "api_key='***'" in repr(provider)
    assert provider.embed([]) == []
    with pytest.raises(EmbeddingError):
        provider.embed([""])
    provider.close()


def test_dashscope_batch_size_and_endpoint() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        inputs = json.loads(request.content)["input"]
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": index, "embedding": [1.0, 0.0, 0.0]}
                    for index in range(len(inputs))
                ]
            },
        )

    provider = DashScopeEmbeddingProvider(
        TEST_DASHSCOPE_KEY,
        base_url="https://dashscope.test/compatible-mode/v1",
        model="text-embedding-v4",
        transport=httpx.MockTransport(handler),
    )
    assert provider.provider_name == "dashscope"
    assert provider.dimension == 1024
    # Use an unknown model to avoid forcing 1024-dim mock vectors.
    provider = DashScopeEmbeddingProvider(
        TEST_DASHSCOPE_KEY,
        base_url="https://dashscope.test/compatible-mode/v1",
        model="text-embedding-test",
        transport=httpx.MockTransport(handler),
    )
    vectors = provider.embed([f"item-{index}" for index in range(12)])
    assert len(vectors) == 12
    assert [len(json.loads(req.content)["input"]) for req in captured] == [10, 2]
    assert captured[0].url == httpx.URL(
        "https://dashscope.test/compatible-mode/v1/embeddings"
    )
    assert captured[0].headers["authorization"] == f"Bearer {TEST_DASHSCOPE_KEY}"
    assert captured[0].headers["content-type"] == "application/json"
    assert provider.dimension == 3
    assert TEST_DASHSCOPE_KEY not in repr(provider)
    provider.close()


def test_siliconflow_default_model_dimension_and_missing_keys_fail_loud() -> None:
    provider = SiliconFlowEmbeddingProvider(TEST_SILICONFLOW_KEY)
    assert provider.model == "BAAI/bge-m3"
    assert provider.base_url == "https://api.siliconflow.cn/v1"
    assert provider.dimension == 1024
    assert TEST_SILICONFLOW_KEY not in repr(provider)
    provider.close()
    with pytest.raises(EmbeddingConfigurationError) as exc_info:
        SiliconFlowEmbeddingProvider("  ")
    assert "SILICONFLOW_API_KEY" in exc_info.value.message
    with pytest.raises(EmbeddingConfigurationError) as exc_info:
        DashScopeEmbeddingProvider("")
    assert "DASHSCOPE_API_KEY" in exc_info.value.message


@pytest.mark.parametrize(
    ("status", "error_type", "expected_attempts", "retryable"),
    [
        (401, "embedding_auth_error", 1, False),
        (400, "embedding_bad_request", 1, False),
        (429, "embedding_rate_limited", 3, True),
        (500, "embedding_server_error", 3, True),
    ],
)
def test_siliconflow_http_errors_retry_policy_and_secret_scrub(
    status: int,
    error_type: str,
    expected_attempts: int,
    retryable: bool,
) -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            status,
            json={
                "error": {
                    "message": (
                        f"upstream rejected key {TEST_SILICONFLOW_KEY} "
                        "Authorization: Bearer leaked-token full-body-sentinel"
                    )
                }
            },
        )

    provider = SiliconFlowEmbeddingProvider(
        TEST_SILICONFLOW_KEY,
        model="test-embedding-model",
        max_retries=2,
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
    )
    with pytest.raises(EmbeddingError) as exc_info:
        provider.embed(["hello"])
    error = exc_info.value
    assert error.error_type == error_type
    assert error.status_code == status
    assert error.attempts == expected_attempts
    assert error.retryable is retryable
    assert calls == expected_attempts
    assert len(sleeps) == expected_attempts - 1
    text = f"{error} {error.message} {repr(error)}"
    assert TEST_SILICONFLOW_KEY not in text
    assert "leaked-token" not in text
    assert "Authorization" not in text
    assert "full-body-sentinel" not in text
    provider.close()


def test_siliconflow_retries_429_then_succeeds() -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, json={"error": {"message": "busy"}})
        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [1.0, 2.0, 3.0]}]},
        )

    provider = SiliconFlowEmbeddingProvider(
        TEST_SILICONFLOW_KEY,
        model="test-embedding-model",
        max_retries=2,
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
    )
    vectors = provider.embed_one("hello")
    assert vectors == [1.0, 2.0, 3.0]
    assert calls == 2
    assert sleeps == [0.2]
    provider.close()


def test_siliconflow_timeout_connection_and_4xx_not_retried_paths() -> None:
    timeout_calls = 0
    sleeps: list[float] = []

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        nonlocal timeout_calls
        timeout_calls += 1
        raise httpx.ReadTimeout("timed out", request=request)

    provider = SiliconFlowEmbeddingProvider(
        TEST_SILICONFLOW_KEY,
        model="test-embedding-model",
        max_retries=2,
        transport=httpx.MockTransport(timeout_handler),
        sleep=sleeps.append,
    )
    with pytest.raises(EmbeddingError) as exc_info:
        provider.embed(["hello"])
    assert exc_info.value.error_type == "embedding_timeout"
    assert exc_info.value.retryable is True
    assert exc_info.value.attempts == 3
    assert timeout_calls == 3
    assert sleeps == [0.2, 0.4]
    provider.close()

    connection_calls = 0

    def connection_handler(request: httpx.Request) -> httpx.Response:
        nonlocal connection_calls
        connection_calls += 1
        raise httpx.ConnectError("connection refused", request=request)

    provider = SiliconFlowEmbeddingProvider(
        TEST_SILICONFLOW_KEY,
        model="test-embedding-model",
        max_retries=1,
        transport=httpx.MockTransport(connection_handler),
        sleep=lambda _seconds: None,
    )
    with pytest.raises(EmbeddingError) as exc_info:
        provider.embed(["hello"])
    assert exc_info.value.error_type == "embedding_connection_error"
    assert exc_info.value.attempts == 2
    assert connection_calls == 2
    provider.close()


@pytest.mark.parametrize(
    "body",
    [
        {"data": "not-a-list"},
        {"data": []},
        {"data": [{"index": 0, "embedding": [1.0, 2.0]}, {"index": 0, "embedding": [1.0, 2.0]}]},
        {"data": [{"index": 2, "embedding": [1.0, 2.0]}, {"index": 0, "embedding": [1.0, 2.0]}]},
        {"data": [{"index": 0, "embedding": [1.0, "bad"]}]},
        {"data": [{"index": 0, "embedding": []}]},
    ],
)
def test_siliconflow_malformed_response_fails_loud_without_retry(body: dict[str, Any]) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=body)

    provider = SiliconFlowEmbeddingProvider(
        TEST_SILICONFLOW_KEY,
        model="test-embedding-model",
        transport=httpx.MockTransport(handler),
        sleep=lambda _seconds: None,
    )
    with pytest.raises(EmbeddingError) as exc_info:
        provider.embed(["a", "b"])
    assert exc_info.value.error_type == "embedding_response_invalid"
    assert exc_info.value.retryable is False
    assert calls == 1
    assert TEST_SILICONFLOW_KEY not in str(exc_info.value)
    provider.close()


def test_siliconflow_non_finite_vector_and_dimension_mismatch_fail_loud() -> None:
    def nan_handler(_request: httpx.Request) -> httpx.Response:
        payload = {"data": [{"index": 0, "embedding": [1.0, float("nan")]}]}
        return httpx.Response(
            200,
            content=json.dumps(payload).encode("utf-8"),
            headers={"content-type": "application/json"},
        )

    provider = SiliconFlowEmbeddingProvider(
        TEST_SILICONFLOW_KEY,
        model="test-embedding-model",
        transport=httpx.MockTransport(nan_handler),
    )
    with pytest.raises(EmbeddingError) as exc_info:
        provider.embed(["a"])
    assert exc_info.value.error_type == "embedding_response_invalid"
    provider.close()

    def bad_dimension_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [1.0, 2.0, 3.0]}]},
        )

    provider = SiliconFlowEmbeddingProvider(
        TEST_SILICONFLOW_KEY,
        transport=httpx.MockTransport(bad_dimension_handler),
    )
    assert provider.model == "BAAI/bge-m3"
    with pytest.raises(EmbeddingError) as exc_info:
        provider.embed(["a"])
    assert exc_info.value.error_type == "embedding_dimension_mismatch"
    assert provider.dimension == 1024
    provider.close()


def test_build_embedding_provider_selects_and_isolates_configuration() -> None:
    fake = build_embedding_provider(_settings())
    assert isinstance(fake, HashingEmbeddingProvider)
    with pytest.raises(EmbeddingConfigurationError) as exc_info:
        build_embedding_provider(
            _settings(embedding_provider="siliconflow", siliconflow_api_key="")
        )
    assert "SILICONFLOW_API_KEY" in exc_info.value.message
    with pytest.raises(EmbeddingConfigurationError) as exc_info:
        build_embedding_provider(
            _settings(embedding_provider="dashscope", dashscope_api_key="")
        )
    assert "DASHSCOPE_API_KEY" in exc_info.value.message
    with pytest.raises(ValidationError):
        _settings(embedding_cache_max_entries=-1)
    with pytest.raises(ValidationError):
        _settings(chroma_port=70000)

    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        inputs = json.loads(request.content)["input"]
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": index, "embedding": [1.0, 0.0, 0.0, 0.0]}
                    for index in range(len(inputs))
                ]
            },
        )

    settings = _settings(
        embedding_provider="siliconflow",
        siliconflow_api_key=TEST_SILICONFLOW_KEY,
        siliconflow_embedding_model="test-embedding-model",
        embedding_cache_max_entries=8,
    )
    assert TEST_SILICONFLOW_KEY not in repr(settings)
    assert TEST_SILICONFLOW_KEY not in str(settings)
    remote = build_embedding_provider(
        settings, transport=httpx.MockTransport(handler)
    )
    assert isinstance(remote, CachedEmbeddingProvider)
    assert remote.provider_name == "siliconflow"
    assert remote.model == "test-embedding-model"
    first = remote.embed(["hello", "hello"])
    second = remote.embed(["hello"])
    assert first[0] == second[0] == [1.0, 0.0, 0.0, 0.0]
    assert len(requests) == 1
    assert remote.dimension == 4
    assert TEST_SILICONFLOW_KEY not in repr(remote)
    remote.close()

    dash = _settings(
        embedding_provider="dashscope",
        dashscope_api_key=TEST_DASHSCOPE_KEY,
        dashscope_embedding_model="test-embedding-model",
        embedding_cache_max_entries=0,
    )
    assert TEST_DASHSCOPE_KEY not in repr(dash)
    remote_dash = build_embedding_provider(
        dash, transport=httpx.MockTransport(handler)
    )
    assert isinstance(remote_dash, CachedEmbeddingProvider)
    assert remote_dash.provider_name == "dashscope"
    remote_dash.embed(["hello"])
    remote_dash.embed(["hello"])
    assert len(requests) == 3
    remote_dash.close()
