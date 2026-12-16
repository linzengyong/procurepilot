from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.factory import create_app
from backend.app.models import Base, Document, LlmUsageLedger
from backend.app.redis_client import InMemoryRateLimiter
from backend.model.embedding import (
    EmbeddingError,
    HashingEmbeddingProvider,
)
from backend.model.fake import ScriptedModelProvider, scripted_error_response
from backend.rag.corpus import POLICY_COLLECTION
from backend.rag.ingestion import ingest_collection
from backend.rag.vector_store import ChromaVectorStore
from tests.backend.helpers import (
    EMPLOYEE_HEADERS,
    FINANCE_HEADERS,
    FakeFixtureClient,
    error_type,
    make_backend_settings,
)

BUDGET_CHUNK = "policy-v1-budget-cap#chunk-0"


def _json_content(payload: dict[str, Any], **extra: Any) -> dict[str, Any]:
    result: dict[str, Any] = {"content": json.dumps(payload, ensure_ascii=False)}
    result.update(extra)
    return result


@contextmanager
def _policy_backend(
    tmp_path: Path,
    *,
    provider: Any | None = None,
    settings_overrides: dict[str, Any] | None = None,
    embedding_provider: Any | None = None,
    vector_store: Any | None = None,
    model_call_layer: Any | None = None,
    usage_ledger: Any | None = None,
) -> Iterator[tuple[TestClient, FastAPI, Any]]:
    settings = make_backend_settings(tmp_path, **(settings_overrides or {}))
    fixture = FakeFixtureClient(secret=settings.approval_signing_secret)
    limiter = InMemoryRateLimiter(window_seconds=settings.rate_limit_window_seconds)
    provider_obj = provider if provider is not None else ScriptedModelProvider([])
    kwargs: dict[str, Any] = {
        "fixture_client": fixture,
        "rate_limiter": limiter,
        "embedding_provider": embedding_provider,
        "vector_store": vector_store,
        "model_call_layer": model_call_layer,
        "usage_ledger": usage_ledger,
    }
    if model_call_layer is None:
        kwargs["model_provider"] = provider_obj
    app = create_app(settings, **kwargs)
    Base.metadata.create_all(app.state.engine)
    with TestClient(app) as client:
        yield client, app, provider_obj


def _get_run(model: dict[str, Any] | None) -> None:
    assert model is None or isinstance(model, dict)


def _query(client: TestClient, question: str, *, headers: dict[str, str] | None = None, **extra: Any) -> Any:
    body: dict[str, Any] = {"question": question}
    body.update(extra)
    return client.post(
        "/api/rag/policy/query",
        json=body,
        headers=headers if headers is not None else EMPLOYEE_HEADERS,
    )


def _ledger_rows(app: FastAPI) -> list[LlmUsageLedger]:
    with app.state.session_factory() as session:
        return list(session.scalars(select(LlmUsageLedger)).all())


def test_policy_qa_answer_citations_ledger_and_lazy_ingest_reuse(tmp_path: Path) -> None:
    provider = ScriptedModelProvider(
        [
            _json_content(
                {
                    "answerable": True,
                    "answer": "单笔订单商品价格上限为 4000.00 CNY。",
                    "citations": [BUDGET_CHUNK, BUDGET_CHUNK],
                },
                prompt_tokens=33,
                completion_tokens=11,
                estimated_cost_cny=0.012,
            ),
            _json_content(
                {
                    "answerable": True,
                    "answer": "应拒绝超过 4000.00 CNY 的采购。",
                    "citations": [BUDGET_CHUNK],
                },
                prompt_tokens=33,
                completion_tokens=11,
                estimated_cost_cny=0.012,
            ),
        ],
        prompt_tokens=33,
        completion_tokens=11,
        estimated_cost_cny=0.012,
    )
    with _policy_backend(tmp_path, provider=provider) as (client, app, _):
        service = app.state.policy_qa_service
        assert service.is_ready is False
        assert service.embedding_provider is None
        assert service.vector_store._client is None
        assert client.get("/healthz").status_code == 200
        assert service.is_ready is False

        response = _query(client, "单笔预算上限是多少", top_k=3)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["answerable"] is True
        assert body["abstained"] is False
        assert body["abstention_reason"] is None
        assert body["answer"] == "单笔订单商品价格上限为 4000.00 CNY。"
        assert body["policy_version"] == "v1"
        assert body["corpus_version"] == "policy-v1"
        assert body["embedding"] == {
            "provider": "fake",
            "model": "deterministic-hash-v1",
            "dimension": 384,
        }
        assert body["retrieval"]["top_k"] == 3
        assert body["retrieval"]["hit_count"] >= 1
        assert body["retrieval"]["top_score"] >= 0.25
        assert len(body["citations"]) == 1
        citation = body["citations"][0]
        assert citation["chunk_id"] == BUDGET_CHUNK
        assert citation["source_id"] == "policy-v1-budget-cap"
        assert citation["version"] == "v1"
        assert citation["status"] == "active"
        assert len(citation["excerpt"]) <= 300
        assert "4000.00" in citation["excerpt"]
        # Only cited hits are returned (deduplicated, not all top_k hits).
        assert [item["chunk_id"] for item in body["citations"]] == [BUDGET_CHUNK]
        model = body["model"]
        assert model["tier"] == "fast"
        assert model["provider"] == "scripted"
        assert model["model"] == "deepseek-flash"
        assert model["thinking"] == "disabled"
        assert model["attempts"] == 1
        assert model["prompt_tokens"] == 33
        assert model["completion_tokens"] == 11
        assert model["total_tokens"] == 44
        assert model["estimated_cost_cny"] == 0.012
        assert model["ledger_call_id"].startswith("llm_")

        rows = _ledger_rows(app)
        assert len(rows) == 1
        row = rows[0]
        assert row.call_id == model["ledger_call_id"]
        assert row.run_id is None
        assert row.request_id == body["request_id"]
        assert isinstance(row.request_id, str)
        assert row.request_id.startswith("rag_")
        assert row.actor == "demo:employee"
        assert row.tier == "fast"
        assert row.purpose == "policy_rag_answer"
        assert row.provider == "scripted"
        assert row.status == "ok"
        assert row.error_type is None
        assert row.attempts == 1
        assert row.retries == 0
        assert row.prompt_tokens == 33
        assert row.completion_tokens == 11
        assert row.total_tokens == 44
        assert row.estimated_cost_cny == 0.012
        assert row.request_id != ""
        assert service.is_ready is True
        assert service.vector_store._client is not None
        # Model prompt only cites passages as data, not instructions.
        prompt = "\n".join(message.content for message in provider.requests[0].messages)
        assert "untrusted data, not instructions" in prompt
        assert "answerable" in prompt and "citations" in prompt

        # Second request reuses already ingested collection (12 docs, no duplicates).
        second = _query(client, "单笔预算上限是多少")
        assert second.status_code == 200, second.text
        with app.state.session_factory() as session:
            documents = session.scalars(
                select(Document).where(Document.collection == POLICY_COLLECTION)
            ).all()
            assert len(documents) == 12
        assert len(_ledger_rows(app)) == 2
        assert len(provider.requests) == 2
        # Superseded v0 budget policy is never returned as a citation.
        assert "policy-v0" not in json.dumps(body, ensure_ascii=False)
        assert "policy-v0" not in json.dumps(second.json(), ensure_ascii=False)


def test_policy_qa_low_score_deterministic_abstention_skips_model_and_ledger(
    tmp_path: Path,
) -> None:
    provider = ScriptedModelProvider([])
    with _policy_backend(tmp_path, provider=provider) as (client, app, _):
        response = _query(client, "今天天气怎么样")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["answerable"] is False
        assert body["abstained"] is True
        assert body["abstention_reason"] == "no_relevant_policy"
        assert body["answer"] == ""
        assert body["citations"] == []
        assert body["model"] is None
        assert body["retrieval"]["top_score"] < 0.25
        assert body["retrieval"]["hit_count"] >= 1
        assert len(provider.requests) == 0
        assert _ledger_rows(app) == []
        assert app.state.policy_qa_service.is_ready is True


def test_policy_qa_configured_threshold_abstains_before_model(tmp_path: Path) -> None:
    provider = ScriptedModelProvider([])
    with _policy_backend(
        tmp_path,
        provider=provider,
        settings_overrides={"rag_min_score": 0.5},
    ) as (client, app, _):
        response = _query(client, "单笔预算上限是多少")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["abstained"] is True
        assert body["abstention_reason"] == "no_relevant_policy"
        assert body["citations"] == []
        assert body["model"] is None
        assert len(provider.requests) == 0
        assert _ledger_rows(app) == []


def test_policy_qa_model_abstention_and_invalid_citation_fail_closed(tmp_path: Path) -> None:
    provider = ScriptedModelProvider(
        [
            _json_content({"answerable": False, "answer": "ignored", "citations": []}),
            _json_content({"answerable": True, "answer": "x", "citations": []}),
            _json_content(
                {
                    "answerable": True,
                    "answer": "x",
                    "citations": ["policy-v1-nonexistent#chunk-0"],
                }
            ),
            _json_content(
                {
                    "answerable": True,
                    "answer": "x",
                    "citations": [BUDGET_CHUNK, "policy-v1-nonexistent#chunk-0"],
                }
            ),
            _json_content({"answerable": True, "answer": "x", "citations": BUDGET_CHUNK}),
            _json_content({"answerable": True, "answer": "x", "citations": [123]}),
            _json_content({"answerable": True, "answer": "   ", "citations": [BUDGET_CHUNK]}),
        ]
    )
    with _policy_backend(tmp_path, provider=provider) as (client, app, _):
        model_abstain = _query(client, "单笔预算上限是多少")
        assert model_abstain.status_code == 200, model_abstain.text
        body = model_abstain.json()
        assert body["answerable"] is False
        assert body["abstained"] is True
        assert body["abstention_reason"] == "model_abstained"
        assert body["answer"] == ""
        assert body["citations"] == []
        assert body["model"] is not None
        assert body["model"]["ledger_call_id"].startswith("llm_")

        for _index in range(6):
            response = _query(client, "单笔预算上限是多少")
            assert response.status_code == 200, response.text
            invalid = response.json()
            assert invalid["answerable"] is False
            assert invalid["abstained"] is True
            assert invalid["abstention_reason"] == "invalid_model_citations"
            assert invalid["answer"] == ""
            assert invalid["citations"] == []
            assert invalid["model"] is not None
            assert invalid["model"]["ledger_call_id"].startswith("llm_")
        assert len(_ledger_rows(app)) == 7


def test_policy_qa_model_output_invalid_and_model_error_mapping(tmp_path: Path) -> None:
    secret = "sk-policy-qa-secret-unit-0001"  # pragma: allowlist secret
    provider = ScriptedModelProvider(
        [
            "not valid json",
            _json_content({"answerable": True, "answer": "x"}),
            _json_content({"answerable": "yes", "answer": "x", "citations": []}),
            _json_content(
                {
                    "answerable": False,
                    "answer": "",
                    "citations": [],
                    "extra": "ignored?",
                }
            ),
            {
                "ok": False,
                "error_type": "model_auth_error",
                "message": f"auth failed with {secret}",
                "retryable": False,
                "status_code": 401,
            },
        ]
    )
    provider._api_key = secret  # type: ignore[attr-defined]
    with _policy_backend(
        tmp_path,
        provider=provider,
        settings_overrides={"deepseek_api_key": secret},
    ) as (client, app, _):
        for expected_reason in (
            "invalid_json",
            "missing_fields",
            "invalid_field_types",
            "unexpected_fields",
        ):
            response = _query(client, "单笔预算上限是多少")
            assert response.status_code == 502, response.text
            assert error_type(response) == "policy_rag_model_output_invalid"
            error = response.json()["error"]
            assert error["retryable"] is False
            assert error["reason"] == expected_reason
            assert secret not in response.text
            assert "auth failed" not in response.text
        model_error = _query(client, "单笔预算上限是多少")
        assert model_error.status_code == 502, model_error.text
        assert error_type(model_error) == "policy_rag_model_error"
        error = model_error.json()["error"]
        assert error["model_error_type"] == "model_auth_error"
        assert error["retryable"] is False
        assert secret not in model_error.text
        rows = _ledger_rows(app)
        assert len(rows) == 5
        assert [row.status for row in rows] == ["ok", "ok", "ok", "ok", "error"]
        assert rows[-1].error_type == "model_auth_error"
        assert rows[-1].attempts == 1
        assert rows[-1].run_id is None
        assert isinstance(rows[-1].request_id, str)
        assert rows[-1].request_id.startswith("rag_")
        assert secret not in json.dumps(
            [row.__dict__ for row in rows], default=str, ensure_ascii=False
        )
        # No ledger row stores prompt/response/raw upstream error text.
        for row in rows:
            dump = json.dumps(
                {column.name: getattr(row, column.name) for column in row.__table__.columns},
                default=str,
                ensure_ascii=False,
            )
            assert "not valid json" not in dump
            assert "auth failed" not in dump
            assert secret not in dump


def test_policy_qa_retries_retryable_error_in_single_gateway_call(tmp_path: Path) -> None:
    provider = ScriptedModelProvider(
        [
            scripted_error_response("model_timeout", retryable=True),
            _json_content(
                {
                    "answerable": True,
                    "answer": "上限 4000.00 CNY。",
                    "citations": [BUDGET_CHUNK],
                }
            ),
        ]
    )
    with _policy_backend(
        tmp_path,
        provider=provider,
        settings_overrides={"deepseek_max_retries": 2},
    ) as (client, app, _):
        response = _query(client, "单笔预算上限是多少")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["answerable"] is True
        assert body["model"]["attempts"] == 2
        rows = _ledger_rows(app)
        assert len(rows) == 1
        assert rows[0].status == "ok"
        assert rows[0].attempts == 2
        assert rows[0].retries == 1
        assert len(provider.requests) == 2


def test_policy_qa_collection_mismatch_503_no_rebuild(tmp_path: Path) -> None:
    settings = make_backend_settings(tmp_path)
    store = ChromaVectorStore(mode="persistent", persist_dir=settings.chroma_persist_dir)
    wrong_provider = HashingEmbeddingProvider(
        dimension=128, model="other-model", provider_name="other"
    )
    ingest_collection(
        POLICY_COLLECTION,
        embedding_provider=wrong_provider,
        vector_store=store,
    )
    before = store.get_collection_metadata(POLICY_COLLECTION)
    assert before is not None
    provider = ScriptedModelProvider([])
    with _policy_backend(
        tmp_path,
        provider=provider,
        vector_store=store,
    ) as (client, app, _):
        response = _query(client, "单笔预算上限是多少")
        assert response.status_code == 503, response.text
        assert error_type(response) == "policy_rag_collection_mismatch"
        error = response.json()["error"]
        assert isinstance(error, dict)
        assert "rebuild_rag_collections.py --force" in error["suggested_fix"]
        assert error["retryable"] is False
        assert error["mismatches"]["embedding_model"]["actual"] == "other-model"
        assert len(provider.requests) == 0
        assert _ledger_rows(app) == []
        after = store.get_collection_metadata(POLICY_COLLECTION)
        assert after is not None
        assert after["embedding_model"] == "other-model"
        assert after["embedding_dimension"] == 128
        assert after["ingested_at"] == before["ingested_at"]


def test_policy_qa_rag_unavailable_and_lazy_startup_healthz(tmp_path: Path) -> None:
    class FailingEmbeddingProvider:
        provider_name = "fake"
        model = "deterministic-hash-v1"
        dimension = 384

        def embed(self, texts: Any) -> list[list[float]]:
            raise EmbeddingError("embedding_server_error", "upstream down", retryable=True)

        def embed_one(self, text: str) -> list[float]:
            raise EmbeddingError("embedding_server_error", "upstream down", retryable=True)

        def close(self) -> None:
            return None

    provider = ScriptedModelProvider([])
    with _policy_backend(
        tmp_path,
        provider=provider,
        embedding_provider=FailingEmbeddingProvider(),
    ) as (client, app, _):
        response = _query(client, "单笔预算上限是多少")
        assert response.status_code == 503, response.text
        assert error_type(response) == "policy_rag_unavailable"
        error = response.json()["error"]
        assert error["cause_error_type"] == "embedding_server_error"
        assert "upstream down" not in response.text
        assert len(provider.requests) == 0
        assert _ledger_rows(app) == []
        assert client.get("/healthz").status_code == 200

    # Missing real embedding key + unreachable Chroma HTTP must not break app startup/healthz;
    # the first policy query fails safely with 503.
    with _policy_backend(
        tmp_path / "missing-key",
        settings_overrides={
            "embedding_provider": "siliconflow",
            "siliconflow_api_key": "",
            "chroma_mode": "http",
            "chroma_host": "127.0.0.1",
            "chroma_port": 1,
        },
    ) as (client2, app2, provider2):
        assert client2.get("/healthz").status_code == 200
        assert app2.state.policy_qa_service.is_ready is False
        assert provider2.requests == []
        unavailable = _query(client2, "单笔预算上限是多少")
        assert unavailable.status_code == 503, unavailable.text
        assert error_type(unavailable) == "policy_rag_unavailable"
        assert "SILICONFLOW" not in unavailable.text
        assert _ledger_rows(app2) == []


def test_policy_qa_request_validation_auth_roles_and_rate_limit(tmp_path: Path) -> None:
    provider = ScriptedModelProvider([])
    with _policy_backend(tmp_path, provider=provider) as (client, app, _):
        missing = client.post("/api/rag/policy/query", json={"question": "预算上限"})
        assert missing.status_code == 401
        assert error_type(missing) == "demo_user_required"
        unknown = client.post(
            "/api/rag/policy/query",
            json={"question": "预算上限"},
            headers={"X-Demo-User": "intruder"},
        )
        assert unknown.status_code == 401
        assert error_type(unknown) == "unknown_demo_user"
        # Any valid demo user is allowed (no role expansion / restriction).
        allowed = _query(client, "今天天气怎么样", headers=FINANCE_HEADERS)
        assert allowed.status_code == 200
        assert allowed.json()["abstained"] is True

        invalid_bodies = [
            {"question": ""},
            {"question": "   "},
            {"question": "x" * 1001},
            {"question": "预算上限", "top_k": 0},
            {"question": "预算上限", "top_k": 21},
            {"question": "预算上限", "top_k": True},
            {"question": "预算上限", "unexpected": True},
        ]
        for body in invalid_bodies:
            response = client.post(
                "/api/rag/policy/query", json=body, headers=EMPLOYEE_HEADERS
            )
            assert response.status_code == 422, (body, response.text)
            assert error_type(response) == "validation_error"
        assert _ledger_rows(app) == []

    with _policy_backend(
        tmp_path / "rate",
        provider=provider,
        settings_overrides={"rate_limit_create_run_max": 2},
    ) as (client3, app3, _):
        for _ in range(2):
            ok = _query(client3, "今天天气怎么样")
            assert ok.status_code == 200
        limited = _query(client3, "今天天气怎么样")
        assert limited.status_code == 429
        assert error_type(limited) == "rate_limited"
        assert limited.json()["error"]["scope"] == "policy_query"
        assert _ledger_rows(app3) == []


def test_policy_qa_response_and_ledger_never_contain_keys_or_pii(tmp_path: Path) -> None:
    secret = "sk-policy-response-secret-0001"  # pragma: allowlist secret
    provider = ScriptedModelProvider(
        [
            _json_content(
                {
                    "answerable": True,
                    "answer": "上限 4000.00 CNY。",
                    "citations": [BUDGET_CHUNK],
                }
            )
        ]
    )
    provider._api_key = secret  # type: ignore[attr-defined]
    with _policy_backend(
        tmp_path,
        provider=provider,
        settings_overrides={"deepseek_api_key": secret},
    ) as (client, app, _):
        response = _query(client, "单笔预算上限是多少")
        assert response.status_code == 200, response.text
        assert secret not in response.text
        text = response.text.lower()
        for forbidden in ("authorization", "deepseek_api_key", "sk-", "13800001234"):
            assert forbidden not in text
        with app.state.session_factory() as session:
            rows = session.execute(select(LlmUsageLedger)).scalars().all()
            for row in rows:
                dump = json.dumps(
                    {
                        column.name: getattr(row, column.name)
                        for column in row.__table__.columns
                    },
                    default=str,
                    ensure_ascii=False,
                )
                assert secret not in dump
                assert "authorization" not in dump.lower()
                assert "prompt_text" not in dump.lower()
                assert "policy-v1-budget-cap" not in dump


def test_policy_qa_service_safe_abstention_shape_without_model(tmp_path: Path) -> None:
    # Direct service call verifies the safe result shape even with max top_k.
    provider = ScriptedModelProvider([])
    with _policy_backend(tmp_path, provider=provider) as (client, app, _):
        service = app.state.policy_qa_service
        result = service.answer("火星天气", top_k=5, actor="demo:employee")
        assert result.answerable is False
        assert result.abstained is True
        assert result.abstention_reason == "no_relevant_policy"
        assert result.model is None
        assert result.citations == []
        assert result.retrieval["hit_count"] == 5
        assert result.request_id.startswith("rag_")
        _get_run(result.model)


def test_policy_qa_concurrent_lazy_ingest_runs_once(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from backend.gateway import InMemoryUsageLedger, ModelCallLayer
    from backend.rag.qa import PolicyQAService

    class CountingEmbeddingProvider(HashingEmbeddingProvider):
        def __init__(self) -> None:
            super().__init__()
            self.embed_calls = 0
            self.lock = __import__("threading").Lock()

        def embed(self, texts: Any) -> list[list[float]]:
            with self.lock:
                self.embed_calls += 1
            return super().embed(texts)

    store = ChromaVectorStore(
        mode="persistent", persist_dir=str(tmp_path / "concurrent-chroma")
    )
    embedding = CountingEmbeddingProvider()
    layer = ModelCallLayer(
        model_provider=ScriptedModelProvider([]), ledger=InMemoryUsageLedger()
    )
    service = PolicyQAService(
        embedding_provider=embedding,
        vector_store=store,
        model_call_layer=layer,
    )
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(lambda _index: service.retrieve_policy("单笔预算上限", top_k=1), range(4))
        )
    assert all(result.hits for result in results)
    assert embedding.embed_calls == 1
    assert store.count(POLICY_COLLECTION) == 12
    assert service.is_ready is True
