from __future__ import annotations

import hashlib
import math
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Callable, Sequence
from typing import Any, Literal, Protocol

import httpx


class EmbeddingError(RuntimeError):
    """Structured, secret-safe embedding failure."""

    def __init__(
        self,
        error_type: str,
        message: str,
        *,
        retryable: bool = False,
        status_code: int | None = None,
        attempts: int = 1,
        suggested_fix: str | None = None,
    ) -> None:
        self.error_type = error_type
        self.message = message
        self.retryable = retryable
        self.status_code = status_code
        self.attempts = attempts
        self.suggested_fix = suggested_fix
        super().__init__(message)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error_type": self.error_type,
            "message": self.message,
            "retryable": self.retryable,
            "status_code": self.status_code,
            "attempts": self.attempts,
        }
        if self.suggested_fix is not None:
            payload["suggested_fix"] = self.suggested_fix
        return payload


class EmbeddingConfigurationError(EmbeddingError):
    """Missing key or unsupported embedding provider configuration."""

    def __init__(self, message: str, *, error_type: str = "embedding_not_configured") -> None:
        super().__init__(error_type, message, retryable=False, attempts=0)


class EmbeddingProvider(Protocol):
    @property
    def provider_name(self) -> str: ...

    @property
    def model(self) -> str: ...

    @property
    def dimension(self) -> int | None: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_one(self, text: str) -> list[float]: ...

    def close(self) -> None: ...


class EmbeddingSettingsLike(Protocol):
    embedding_provider: Literal["siliconflow", "dashscope", "fake"]
    siliconflow_api_key: str
    siliconflow_base_url: str
    siliconflow_embedding_model: str
    dashscope_api_key: str
    dashscope_base_url: str
    dashscope_embedding_model: str
    embedding_timeout_seconds: float
    embedding_cache_max_entries: int


def _validate_text(value: Any, *, index: int | None = None) -> str:
    if not isinstance(value, str):
        where = f" at index {index}" if index is not None else ""
        raise EmbeddingError(
            "embedding_invalid_input",
            f"embedding input{where} must be a non-empty string",
            retryable=False,
            attempts=0,
        )
    if not value.strip():
        where = f" at index {index}" if index is not None else ""
        raise EmbeddingError(
            "embedding_invalid_input",
            f"embedding input{where} must be a non-empty string",
            retryable=False,
            attempts=0,
        )
    return value


def _validate_texts(texts: Sequence[str]) -> list[str]:
    if isinstance(texts, (str, bytes)) or not isinstance(texts, Sequence):
        raise EmbeddingError(
            "embedding_invalid_input",
            "embedding input must be a sequence of strings",
            retryable=False,
            attempts=0,
        )
    items: list[str] = []
    for index, text in enumerate(texts):
        items.append(_validate_text(text, index=index))
    return items


def _sanitize_message(value: str, secret: str) -> str:
    text = value
    if secret:
        text = text.replace(secret, "***")
    text = re.sub(r"(?i)authorization\s*[:=].*", "[redacted]", text)
    text = re.sub(r"(?i)bearer\s+\S+", "[redacted]", text)
    text = re.sub(r"sk-[A-Za-z0-9_\-]{4,}", "***", text)
    text = " ".join(text.split())
    return text[:300]


def _validate_vector(vector: Any, *, expected_dimension: int | None) -> list[float]:
    if not isinstance(vector, (list, tuple)) or not vector:
        raise EmbeddingError(
            "embedding_response_invalid",
            "embedding provider returned a malformed vector",
            retryable=False,
        )
    result: list[float] = []
    for value in vector:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise EmbeddingError(
                "embedding_response_invalid",
                "embedding provider returned a non-numeric vector value",
                retryable=False,
            )
        number = float(value)
        if not math.isfinite(number):
            raise EmbeddingError(
                "embedding_response_invalid",
                "embedding provider returned a non-finite vector value",
                retryable=False,
            )
        result.append(number)
    if expected_dimension is not None and len(result) != expected_dimension:
        raise EmbeddingError(
            "embedding_dimension_mismatch",
            f"embedding dimension mismatch: expected {expected_dimension}, got {len(result)}",
            retryable=False,
        )
    return result


class OpenAICompatibleEmbeddingProvider:
    """httpx-only OpenAI-compatible /embeddings client (no embedding SDK)."""

    provider_name: str = "openai_compatible"
    batch_size: int = 16
    default_base_url: str = ""
    default_model: str = ""
    key_env_name: str = "EMBEDDING_API_KEY"
    known_dimensions: dict[str, int] = {}

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        dimension: int | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if not isinstance(api_key, str) or not api_key.strip():
            raise EmbeddingConfigurationError(f"{self.key_env_name} is not configured")
        resolved_base_url = (base_url or self.default_base_url).strip().rstrip("/")
        resolved_model = (model or self.default_model).strip()
        if not resolved_base_url:
            raise EmbeddingConfigurationError(
                f"{self.key_env_name} embedding base URL is not configured",
                error_type="embedding_configuration_error",
            )
        if not resolved_model:
            raise EmbeddingConfigurationError(
                f"{self.key_env_name} embedding model is not configured",
                error_type="embedding_configuration_error",
            )
        if timeout_seconds <= 0:
            raise EmbeddingConfigurationError(
                "EMBEDDING_TIMEOUT_SECONDS must be greater than 0",
                error_type="embedding_configuration_error",
            )
        if dimension is not None and (
            isinstance(dimension, bool) or not isinstance(dimension, int) or dimension <= 0
        ):
            raise EmbeddingConfigurationError(
                "embedding dimension must be a positive integer",
                error_type="embedding_configuration_error",
            )
        self._api_key = api_key.strip()
        self.base_url = resolved_base_url
        self.model = resolved_model
        self.timeout_seconds = float(timeout_seconds)
        self.max_retries = max(0, int(max_retries))
        self._dimension: int | None = (
            dimension if dimension is not None else self.known_dimensions.get(resolved_model)
        )
        self._sleep = sleep or time.sleep
        self._clock = clock or time.monotonic
        self._client = httpx.Client(
            timeout=self.timeout_seconds,
            transport=transport,
            trust_env=True,
        )

    @property
    def dimension(self) -> int | None:
        return self._dimension

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(provider={self.provider_name!r}, model={self.model!r}, "
            f"base_url={self.base_url!r}, batch_size={self.batch_size}, "
            f"dimension={self._dimension}, api_key='***')"
        )

    def close(self) -> None:
        self._client.close()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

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
            if isinstance(message, str) and message:
                return message
        return ""

    def _parse_success(
        self,
        body: Any,
        *,
        expected_count: int,
        attempts: int,
    ) -> list[list[float]]:
        if not isinstance(body, dict):
            raise EmbeddingError(
                "embedding_response_invalid",
                "embedding provider response was not a JSON object",
                retryable=False,
                status_code=200,
                attempts=attempts,
            )
        data = body.get("data")
        if not isinstance(data, list) or len(data) != expected_count:
            raise EmbeddingError(
                "embedding_response_invalid",
                "embedding provider response count did not match request",
                retryable=False,
                status_code=200,
                attempts=attempts,
            )
        indexed: dict[int, list[float]] = {}
        for item in data:
            if not isinstance(item, dict):
                raise EmbeddingError(
                    "embedding_response_invalid",
                    "embedding provider response item was malformed",
                    retryable=False,
                    status_code=200,
                    attempts=attempts,
                )
            index = item.get("index")
            if (
                isinstance(index, bool)
                or not isinstance(index, int)
                or index < 0
                or index >= expected_count
                or index in indexed
            ):
                raise EmbeddingError(
                    "embedding_response_invalid",
                    "embedding provider response indexes were invalid",
                    retryable=False,
                    status_code=200,
                    attempts=attempts,
                )
            try:
                vector = _validate_vector(
                    item.get("embedding"), expected_dimension=self._dimension
                )
            except EmbeddingError as exc:
                raise EmbeddingError(
                    exc.error_type,
                    exc.message,
                    retryable=False,
                    status_code=200,
                    attempts=attempts,
                ) from None
            indexed[index] = vector
        if len(indexed) != expected_count:
            raise EmbeddingError(
                "embedding_response_invalid",
                "embedding provider response was missing indexes",
                retryable=False,
                status_code=200,
                attempts=attempts,
            )
        ordered = [indexed[index] for index in range(expected_count)]
        lengths = {len(vector) for vector in ordered}
        if len(lengths) != 1:
            raise EmbeddingError(
                "embedding_response_invalid",
                "embedding provider returned inconsistent vector dimensions",
                retryable=False,
                status_code=200,
                attempts=attempts,
            )
        if self._dimension is not None and next(iter(lengths)) != self._dimension:
            raise EmbeddingError(
                "embedding_dimension_mismatch",
                (
                    f"embedding dimension mismatch: expected {self._dimension}, "
                    f"got {next(iter(lengths))}"
                ),
                retryable=False,
                status_code=200,
                attempts=attempts,
            )
        return ordered

    def _request_batch(self, batch: Sequence[str]) -> list[list[float]]:
        payload = {"model": self.model, "input": list(batch)}
        url = f"{self.base_url}/embeddings"
        last_error: EmbeddingError | None = None
        attempts = 0
        while attempts <= self.max_retries:
            attempts += 1
            try:
                response = self._client.post(
                    url,
                    headers=self._headers(),
                    json=payload,
                    timeout=self.timeout_seconds,
                )
            except httpx.TimeoutException:
                last_error = EmbeddingError(
                    "embedding_timeout",
                    "embedding request timed out",
                    retryable=True,
                    attempts=attempts,
                )
                if attempts <= self.max_retries:
                    self._sleep(min(0.2 * (2 ** (attempts - 1)), 1.0))
                    continue
                raise last_error from None
            except httpx.HTTPError:
                last_error = EmbeddingError(
                    "embedding_connection_error",
                    "embedding request failed due to a connection error",
                    retryable=True,
                    attempts=attempts,
                )
                if attempts <= self.max_retries:
                    self._sleep(min(0.2 * (2 ** (attempts - 1)), 1.0))
                    continue
                raise last_error from None
            except Exception as exc:
                raise EmbeddingError(
                    "embedding_error",
                    f"embedding request failed ({type(exc).__name__})",
                    retryable=False,
                    attempts=attempts,
                ) from None

            status = response.status_code
            if status == 200:
                try:
                    body = response.json()
                except ValueError:
                    raise EmbeddingError(
                        "embedding_response_invalid",
                        "embedding provider returned invalid JSON",
                        retryable=False,
                        status_code=status,
                        attempts=attempts,
                    ) from None
                vectors = self._parse_success(
                    body, expected_count=len(batch), attempts=attempts
                )
                if self._dimension is None:
                    self._dimension = len(vectors[0])
                return vectors

            detail = self._extract_error_detail(response)
            if status == 429:
                error_type, retryable = "embedding_rate_limited", True
            elif status in {401, 403}:
                error_type, retryable = "embedding_auth_error", False
            elif status in {400, 404, 405, 422}:
                error_type, retryable = "embedding_bad_request", False
            elif status == 408:
                error_type, retryable = "embedding_timeout", True
            elif status >= 500:
                error_type, retryable = "embedding_server_error", True
            else:
                error_type, retryable = "embedding_http_error", False
            safe_detail = _sanitize_message(
                detail or f"embedding provider returned HTTP {status}", self._api_key
            )
            last_error = EmbeddingError(
                error_type,
                safe_detail,
                retryable=retryable,
                status_code=status,
                attempts=attempts,
            )
            if retryable and attempts <= self.max_retries:
                self._sleep(min(0.2 * (2 ** (attempts - 1)), 1.0))
                continue
            raise last_error
        if last_error is not None:
            raise last_error
        raise EmbeddingError(
            "embedding_error",
            "embedding request failed",
            retryable=False,
            attempts=attempts,
        )

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        items = _validate_texts(texts)
        if not items:
            return []
        vectors: list[list[float]] = []
        for start in range(0, len(items), self.batch_size):
            batch = items[start : start + self.batch_size]
            vectors.extend(self._request_batch(batch))
        dimensions = {len(vector) for vector in vectors}
        if len(dimensions) != 1:
            raise EmbeddingError(
                "embedding_response_invalid",
                "embedding provider returned inconsistent vector dimensions",
                retryable=False,
            )
        resolved_dimension = next(iter(dimensions))
        if self._dimension is None:
            self._dimension = resolved_dimension
        elif resolved_dimension != self._dimension:
            raise EmbeddingError(
                "embedding_dimension_mismatch",
                (
                    f"embedding dimension mismatch: expected {self._dimension}, "
                    f"got {resolved_dimension}"
                ),
                retryable=False,
            )
        return vectors

    def embed_one(self, text: str) -> list[float]:
        valid = _validate_text(text)
        return self.embed([valid])[0]


class SiliconFlowEmbeddingProvider(OpenAICompatibleEmbeddingProvider):
    provider_name = "siliconflow"
    batch_size = 32
    default_base_url = "https://api.siliconflow.cn/v1"
    default_model = "BAAI/bge-m3"
    key_env_name = "SILICONFLOW_API_KEY"
    known_dimensions = {"BAAI/bge-m3": 1024}


class DashScopeEmbeddingProvider(OpenAICompatibleEmbeddingProvider):
    provider_name = "dashscope"
    batch_size = 10
    default_base_url = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    default_model = "text-embedding-v4"
    key_env_name = "DASHSCOPE_API_KEY"
    known_dimensions = {"text-embedding-v4": 1024}


_CJK_RUN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_WORD_TOKEN = re.compile(r"[a-zA-Z0-9]+")


class HashingEmbeddingProvider:
    """Deterministic offline embedding using signed feature hashing (CJK + words)."""

    provider_name = "fake"
    model = "deterministic-hash-v1"
    default_dimension = 384

    def __init__(
        self,
        *,
        dimension: int = 384,
        model: str | None = None,
        provider_name: str | None = None,
    ) -> None:
        if isinstance(dimension, bool) or not isinstance(dimension, int) or dimension < 16:
            raise EmbeddingConfigurationError(
                "hashing embedding dimension must be an integer >= 16",
                error_type="embedding_configuration_error",
            )
        self._dimension = dimension
        self.model = model or type(self).model
        self.provider_name = provider_name or type(self).provider_name

    @property
    def dimension(self) -> int:
        return self._dimension

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(provider={self.provider_name!r}, "
            f"model={self.model!r}, dimension={self._dimension})"
        )

    def close(self) -> None:
        return None

    def _tokens(self, text: str) -> list[tuple[str, float]]:
        normalized = unicodedata.normalize("NFKC", text).lower()
        tokens: list[tuple[str, float]] = []
        for match in _CJK_RUN.finditer(normalized):
            run = match.group(0)
            for char in run:
                tokens.append((f"c:{char}", 1.0))
            for index in range(len(run) - 1):
                tokens.append((f"b:{run[index : index + 2]}", 1.6))
        for match in _WORD_TOKEN.finditer(normalized):
            word = match.group(0)
            if word:
                tokens.append((f"w:{word}", 2.5))
        if not tokens:
            tokens.append((f"raw:{normalized}", 1.0))
        return tokens

    def _embed_text(self, text: str) -> list[float]:
        vector = [0.0] * self._dimension
        for token, weight in self._tokens(text):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=12).digest()
            idx1 = int.from_bytes(digest[0:4], "little") % self._dimension
            sign1 = 1.0 if (digest[4] & 1) == 0 else -1.0
            idx2 = int.from_bytes(digest[5:9], "little") % self._dimension
            sign2 = 1.0 if (digest[9] & 1) == 0 else -1.0
            vector[idx1] += sign1 * weight
            vector[idx2] += sign2 * weight * 0.5
        norm = math.sqrt(sum(value * value for value in vector))
        if norm <= 0.0:
            # Extremely unlikely cancellation fallback: deterministic unit vector.
            digest = hashlib.blake2b(text.encode("utf-8"), digest_size=8).digest()
            vector[int.from_bytes(digest[:4], "little") % self._dimension] = 1.0
            norm = 1.0
        return [round(value / norm, 8) for value in vector]

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        items = _validate_texts(texts)
        return [self._embed_text(item) for item in items]

    def embed_one(self, text: str) -> list[float]:
        valid = _validate_text(text)
        return self._embed_text(valid)


FakeEmbeddingProvider = HashingEmbeddingProvider


class CachedEmbeddingProvider:
    """Thread-safe LRU embedding cache with in-batch deduplication."""

    def __init__(self, inner: EmbeddingProvider, *, max_entries: int = 4096) -> None:
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or max_entries < 0:
            raise EmbeddingConfigurationError(
                "EMBEDDING_CACHE_MAX_ENTRIES must be an integer >= 0",
                error_type="embedding_configuration_error",
            )
        self._inner = inner
        self.max_entries = max_entries
        self._cache: OrderedDict[tuple[str, str, str], list[float]] = OrderedDict()
        self._lock = threading.RLock()
        self._stats: dict[str, int] = {
            "requests": 0,
            "hits": 0,
            "misses": 0,
            "embedded_texts": 0,
            "duplicate_texts": 0,
            "inner_calls": 0,
            "evictions": 0,
            "embed_one_calls": 0,
        }

    @property
    def provider_name(self) -> str:
        return self._inner.provider_name

    @property
    def model(self) -> str:
        return self._inner.model

    @property
    def dimension(self) -> int | None:
        return self._inner.dimension

    def __repr__(self) -> str:
        return (
            f"CachedEmbeddingProvider(provider={self.provider_name!r}, model={self.model!r}, "
            f"max_entries={self.max_entries}, entries={len(self._cache)})"
        )

    def _key(self, text: str) -> tuple[str, str, str]:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return (self._inner.provider_name, self._inner.model, digest)

    def _store(self, key: tuple[str, str, str], vector: list[float]) -> None:
        if self.max_entries == 0:
            return
        self._cache[key] = list(vector)
        self._cache.move_to_end(key)
        while len(self._cache) > self.max_entries:
            self._cache.popitem(last=False)
            self._stats["evictions"] += 1

    def cache_stats(self) -> dict[str, int]:
        with self._lock:
            stats = dict(self._stats)
            stats["entries"] = len(self._cache)
            stats["max_entries"] = self.max_entries
            return stats

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        items = _validate_texts(texts)
        if not items:
            return []
        with self._lock:
            self._stats["requests"] += len(items)
            results: list[list[float] | None] = [None] * len(items)
            missing_order: list[tuple[tuple[str, str, str], str]] = []
            positions: dict[tuple[str, str, str], list[int]] = {}
            for index, text in enumerate(items):
                key = self._key(text)
                cached = self._cache.get(key)
                if cached is not None:
                    self._cache.move_to_end(key)
                    self._stats["hits"] += 1
                    results[index] = list(cached)
                    continue
                if key in positions:
                    self._stats["duplicate_texts"] += 1
                    positions[key].append(index)
                    continue
                positions[key] = [index]
                missing_order.append((key, text))
                self._stats["misses"] += 1

            if missing_order:
                missing_texts = [text for _key, text in missing_order]
                raw_vectors = self._inner.embed(missing_texts)
                if not isinstance(raw_vectors, list) or len(raw_vectors) != len(missing_texts):
                    raise EmbeddingError(
                        "embedding_response_invalid",
                        "embedding provider returned an unexpected number of vectors",
                        retryable=False,
                    )
                expected_dimension = self._inner.dimension
                vectors: list[list[float]] = []
                for raw in raw_vectors:
                    vectors.append(
                        _validate_vector(raw, expected_dimension=expected_dimension)
                    )
                if len({len(vector) for vector in vectors}) != 1:
                    raise EmbeddingError(
                        "embedding_response_invalid",
                        "embedding provider returned inconsistent vector dimensions",
                        retryable=False,
                    )
                self._stats["inner_calls"] += 1
                self._stats["embedded_texts"] += len(missing_texts)
                for (key, _text), vector in zip(missing_order, vectors, strict=True):
                    self._store(key, vector)
                    for index in positions[key]:
                        results[index] = list(vector)

            if any(result is None for result in results):
                raise EmbeddingError(
                    "embedding_response_invalid",
                    "embedding cache failed to resolve all inputs",
                    retryable=False,
                )
            return [result for result in results if result is not None]

    def embed_one(self, text: str) -> list[float]:
        valid = _validate_text(text)
        with self._lock:
            self._stats["embed_one_calls"] += 1
        return self.embed([valid])[0]

    def close(self) -> None:
        self._inner.close()


def build_embedding_provider(
    settings: EmbeddingSettingsLike,
    *,
    transport: httpx.BaseTransport | None = None,
) -> EmbeddingProvider:
    provider_name = settings.embedding_provider
    if provider_name == "fake":
        return HashingEmbeddingProvider()
    if provider_name == "siliconflow":
        if not settings.siliconflow_api_key.strip():
            raise EmbeddingConfigurationError(
                "SILICONFLOW_API_KEY is not configured for EMBEDDING_PROVIDER=siliconflow"
            )
        inner: EmbeddingProvider = SiliconFlowEmbeddingProvider(
            settings.siliconflow_api_key,
            base_url=settings.siliconflow_base_url,
            model=settings.siliconflow_embedding_model,
            timeout_seconds=settings.embedding_timeout_seconds,
            transport=transport,
        )
        return CachedEmbeddingProvider(
            inner, max_entries=settings.embedding_cache_max_entries
        )
    if provider_name == "dashscope":
        if not settings.dashscope_api_key.strip():
            raise EmbeddingConfigurationError(
                "DASHSCOPE_API_KEY is not configured for EMBEDDING_PROVIDER=dashscope"
            )
        inner = DashScopeEmbeddingProvider(
            settings.dashscope_api_key,
            base_url=settings.dashscope_base_url,
            model=settings.dashscope_embedding_model,
            timeout_seconds=settings.embedding_timeout_seconds,
            transport=transport,
        )
        return CachedEmbeddingProvider(
            inner, max_entries=settings.embedding_cache_max_entries
        )
    raise EmbeddingConfigurationError(
        f"unsupported EMBEDDING_PROVIDER: {provider_name!r}",
        error_type="embedding_configuration_error",
    )
