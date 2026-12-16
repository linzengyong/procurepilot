from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.app.config import Settings
from backend.app.db import create_db_engine
from backend.app.models import Base
from backend.model.embedding import EmbeddingError, HashingEmbeddingProvider
from backend.rag.corpus import POLICY_COLLECTION, PRODUCT_COLLECTION
from backend.rag.errors import CollectionModelMismatchError, RagValidationError
from backend.rag.ingestion import ingest_collections
from backend.rag.metadata import RagMetadataStore
from backend.rag.vector_store import ChromaVectorStore
from scripts import real_embedding_probe as probe_script
from scripts import rebuild_rag_collections as rebuild_script

TEST_PROBE_KEY = "test-probe-siliconflow-key-0001"  # pragma: allowlist secret
TEST_DASHSCOPE_KEY = "test-probe-dashscope-key-0002"  # pragma: allowlist secret
TEST_DB_PASSWORD = "test-db-password-super-secret"  # pragma: allowlist secret
NOW = "2026-12-16T00:00:00+00:00"


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "app_env": "test",
        "database_url": f"sqlite:///{(tmp_path / 'rag.db').as_posix()}",
        "approval_signing_secret": "",
        "deepseek_api_key": "",
        "embedding_provider": "fake",
        "siliconflow_api_key": "",
        "dashscope_api_key": "",
        "chroma_mode": "persistent",
        "chroma_persist_dir": str(tmp_path / "chroma"),
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def _metadata_store(tmp_path: Path) -> tuple[Any, RagMetadataStore]:
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'rag.db').as_posix()}")
    Base.metadata.create_all(engine)
    return engine, RagMetadataStore(engine)


def test_run_rebuild_collections_force_and_skip_metadata(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _, metadata = _metadata_store(tmp_path)
    provider = HashingEmbeddingProvider()
    store = ChromaVectorStore(
        mode="persistent", persist_dir=str(tmp_path / "chroma")
    )
    reports = rebuild_script.run_rebuild(
        settings,
        collections="all",
        embedding_provider=provider,
        vector_store=store,
        metadata_store=metadata,
        now=NOW,
    )
    assert [report.collection for report in reports] == [
        POLICY_COLLECTION,
        PRODUCT_COLLECTION,
    ]
    assert [report.rebuilt for report in reports] == [False, False]
    assert len(metadata.list_documents(POLICY_COLLECTION)) == 12
    assert len(metadata.list_chunks(PRODUCT_COLLECTION)) == 16

    single = rebuild_script.run_rebuild(
        settings,
        collections="procurement_policy",
        embedding_provider=provider,
        vector_store=store,
        metadata_store=metadata,
    )
    assert len(single) == 1
    assert single[0].collection == POLICY_COLLECTION
    assert single[0].rebuilt is False

    forced = rebuild_script.run_rebuild(
        settings,
        collections="procurement_policy,product_catalog",
        force=True,
        embedding_provider=provider,
        vector_store=store,
        metadata_store=metadata,
    )
    assert [report.rebuilt for report in forced] == [True, True]
    assert store.count(POLICY_COLLECTION) == 12
    assert store.count(PRODUCT_COLLECTION) == 16

    with pytest.raises(RagValidationError):
        rebuild_script.run_rebuild(
            settings,
            collections="unknown_collection",
            embedding_provider=provider,
            vector_store=store,
            metadata_store=metadata,
        )
    with pytest.raises(RagValidationError):
        rebuild_script.run_rebuild(
            settings,
            collections="",
            embedding_provider=provider,
            vector_store=store,
            metadata_store=metadata,
        )

    class SpyMetadata:
        def __init__(self) -> None:
            self.calls = 0

        def replace_collection(self, *args: Any, **kwargs: Any) -> Any:
            self.calls += 1
            return None

    spy = SpyMetadata()
    skip_store = ChromaVectorStore(
        mode="persistent", persist_dir=str(tmp_path / "chroma-skip")
    )
    skip_settings = _settings(
        tmp_path,
        database_url="not-a-valid-database-url",
        chroma_persist_dir=str(tmp_path / "chroma-skip"),
    )
    skip_reports = rebuild_script.run_rebuild(
        skip_settings,
        collections="procurement_policy",
        skip_metadata=True,
        embedding_provider=provider,
        vector_store=skip_store,
        metadata_store=spy,  # type: ignore[arg-type]
    )
    assert len(skip_reports) == 1
    assert spy.calls == 0
    assert skip_reports[0].chunk_count == 12


def test_run_rebuild_mismatch_requires_force_and_updates_metadata(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _, metadata = _metadata_store(tmp_path)
    provider_a = HashingEmbeddingProvider()
    store = ChromaVectorStore(
        mode="persistent", persist_dir=str(tmp_path / "chroma")
    )
    ingest_collections(
        embedding_provider=provider_a,
        vector_store=store,
        metadata_store=metadata,
        now=NOW,
    )
    provider_b = HashingEmbeddingProvider(dimension=128, model="deterministic-hash-v2")
    with pytest.raises(CollectionModelMismatchError) as exc_info:
        rebuild_script.run_rebuild(
            settings,
            collections="all",
            embedding_provider=provider_b,
            vector_store=store,
            metadata_store=metadata,
        )
    assert "--force" in exc_info.value.message
    assert store.count(POLICY_COLLECTION) == 12
    assert metadata.list_documents(POLICY_COLLECTION)[0][
        "embedding_model"
    ] == "deterministic-hash-v1"

    forced = rebuild_script.run_rebuild(
        settings,
        collections="all",
        force=True,
        embedding_provider=provider_b,
        vector_store=store,
        metadata_store=metadata,
        now="2026-12-16T03:00:00+00:00",
    )
    assert [report.rebuilt for report in forced] == [True, True]
    assert all(report.model == "deterministic-hash-v2" for report in forced)
    assert all(report.dimension == 128 for report in forced)
    assert metadata.list_documents(POLICY_COLLECTION)[0][
        "embedding_model"
    ] == "deterministic-hash-v2"
    assert metadata.list_documents(PRODUCT_COLLECTION)[0][
        "embedding_dimension"
    ] == 128


def test_rebuild_cli_help_success_failure_and_scrub(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def _forbid_settings() -> Settings:
        raise AssertionError("--help must not load settings")

    monkeypatch.setattr(rebuild_script, "load_settings", _forbid_settings)
    with pytest.raises(SystemExit) as help_exit:
        rebuild_script.main(["--help"])
    assert help_exit.value.code == 0
    help_output = capsys.readouterr().out
    assert "--collections" in help_output
    assert "--force" in help_output
    assert "--skip-metadata" in help_output

    success_settings = _settings(tmp_path)
    monkeypatch.setattr(rebuild_script, "load_settings", lambda: success_settings)
    assert (
        rebuild_script.main(
            ["--collections", "procurement_policy", "--skip-metadata"]
        )
        == 0
    )
    success_payload = json.loads(capsys.readouterr().out)
    assert success_payload["ok"] is True
    collection_payload = success_payload["collections"][0]
    assert collection_payload["collection"] == POLICY_COLLECTION
    assert collection_payload["provider"] == "fake"
    assert collection_payload["model"] == "deterministic-hash-v1"
    assert collection_payload["dimension"] == 384
    assert collection_payload["chunk_count"] == 12
    assert collection_payload["rebuilt"] is False
    assert "key" not in json.dumps(success_payload).lower()
    assert "authorization" not in json.dumps(success_payload).lower()

    failure_settings = _settings(
        tmp_path,
        embedding_provider="siliconflow",
        siliconflow_api_key="",
    )
    monkeypatch.setattr(rebuild_script, "load_settings", lambda: failure_settings)
    assert (
        rebuild_script.main(
            ["--collections", "procurement_policy", "--skip-metadata"]
        )
        == 1
    )
    failure_output = capsys.readouterr().out
    failure_payload = json.loads(failure_output)
    assert failure_payload["ok"] is False
    assert failure_payload["error"]["error_type"] == "embedding_not_configured"
    assert "SILICONFLOW_API_KEY" in failure_payload["error"]["message"]
    assert "Traceback" not in failure_output

    scrub_settings = _settings(
        tmp_path,
        embedding_provider="siliconflow",
        siliconflow_api_key=TEST_PROBE_KEY,
        dashscope_api_key=TEST_DASHSCOPE_KEY,
        database_url=(
            f"mysql+pymysql://user:{TEST_DB_PASSWORD}@127.0.0.1:3306/app"
        ),
    )
    raw = (
        f"boom key={TEST_PROBE_KEY} dash={TEST_DASHSCOPE_KEY} "
        f"password={TEST_DB_PASSWORD} Authorization: Bearer leak-token "
        f"url=mysql+pymysql://user:{TEST_DB_PASSWORD}@127.0.0.1:3306/app"
    )
    scrubbed = rebuild_script.scrub_text(raw, scrub_settings)
    assert TEST_PROBE_KEY not in scrubbed
    assert TEST_DASHSCOPE_KEY not in scrubbed
    assert TEST_DB_PASSWORD not in scrubbed
    assert "Authorization" not in scrubbed
    assert "Bearer" not in scrubbed
    assert "leak-token" not in scrubbed

    payload = rebuild_script._error_payload(
        RuntimeError(f"failed with {TEST_PROBE_KEY} password={TEST_DB_PASSWORD}"),
        scrub_settings,
    )
    serialized = json.dumps(payload)
    assert TEST_PROBE_KEY not in serialized
    assert TEST_DB_PASSWORD not in serialized
    assert payload["ok"] is False


def _probe_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "app_env": "test",
        "embedding_provider": "siliconflow",
        "siliconflow_api_key": TEST_PROBE_KEY,
        "siliconflow_base_url": "https://api.siliconflow.test/v1",
        "siliconflow_embedding_model": "test-embedding-model",
        "embedding_timeout_seconds": 5.0,
        "embedding_cache_max_entries": 8,
        "chroma_mode": "persistent",
        "chroma_persist_dir": str(tmp_path / "chroma"),
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def test_real_probe_safe_metadata_with_fake_transport_and_no_key_leak(
    tmp_path: Path,
) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        inputs = json.loads(request.content)["input"]
        assert len(inputs) == 3
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 0, "embedding": [1.0, 0.0, 0.0, 0.0]},
                    {"index": 1, "embedding": [0.8, 0.6, 0.0, 0.0]},
                    {"index": 2, "embedding": [0.0, 0.0, 1.0, 0.0]},
                ]
            },
        )

    times = iter([10.0, 10.125])
    code, summary = probe_script.run_probe(
        _probe_settings(tmp_path),
        transport=httpx.MockTransport(handler),
        clock=lambda: next(times),
    )
    assert code == 0
    assert summary["ok"] is True
    assert summary["provider"] == "siliconflow"
    assert summary["model"] == "test-embedding-model"
    assert summary["dimension"] == 4
    assert summary["vector_count"] == 3
    assert summary["latency_ms"] == 125.0
    assert summary["related_cosine"] == 0.8
    assert summary["unrelated_cosine"] == 0.0
    assert summary["self_check_passed"] is True
    assert summary["cache"]["entries"] == 3
    assert summary["cache"]["misses"] == 3
    assert len(captured) == 1
    assert captured[0].headers["authorization"] == f"Bearer {TEST_PROBE_KEY}"
    serialized = json.dumps(summary, ensure_ascii=False, sort_keys=True)
    assert TEST_PROBE_KEY not in serialized
    assert "Bearer" not in serialized
    assert "Authorization" not in serialized
    assert "vectors" not in serialized
    assert "embedding" not in summary


def test_real_probe_missing_key_and_upstream_error_are_safe(tmp_path: Path) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"data": []})

    missing_code, missing_summary = probe_script.run_probe(
        _probe_settings(tmp_path, siliconflow_api_key=""),
        transport=httpx.MockTransport(handler),
    )
    assert missing_code == 1
    assert missing_summary["ok"] is False
    assert missing_summary["error_type"] == "embedding_not_configured"
    assert "SILICONFLOW_API_KEY" in missing_summary["message"]
    assert missing_summary["self_check_passed"] is True
    assert calls == 0

    def failing_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={
                "error": {
                    "message": (
                        f"bad key {TEST_PROBE_KEY} Authorization: Bearer echo-token"
                    )
                }
            },
        )

    error_code, error_summary = probe_script.run_probe(
        _probe_settings(tmp_path, embedding_cache_max_entries=0),
        transport=httpx.MockTransport(failing_handler),
    )
    assert error_code == 1
    assert error_summary["ok"] is False
    assert error_summary["error_type"] == "embedding_auth_error"
    assert error_summary["self_check_passed"] is True
    serialized_error = json.dumps(error_summary)
    assert TEST_PROBE_KEY not in serialized_error
    assert "echo-token" not in serialized_error
    assert "Authorization" not in serialized_error
    assert "Bearer" not in serialized_error

    class LeakingErrorProvider:
        provider_name = "leaky"
        model = "leaky-model"
        dimension = 3

        def embed(self, texts: Sequence[str]) -> list[list[float]]:
            raise EmbeddingError(
                "embedding_error", f"provider failed using {TEST_PROBE_KEY}"
            )

        def embed_one(self, text: str) -> list[float]:
            raise EmbeddingError(
                "embedding_error", f"provider failed using {TEST_PROBE_KEY}"
            )

        def close(self) -> None:
            return None

    leak_code, leak_summary = probe_script.run_probe(
        _probe_settings(tmp_path), provider=LeakingErrorProvider()
    )
    assert leak_code == 1
    assert leak_summary["ok"] is False
    assert leak_summary["error_type"] == "embedding_error"
    assert leak_summary["self_check_passed"] is True
    assert TEST_PROBE_KEY not in json.dumps(leak_summary)
    assert probe_script._contains_secret(
        {"message": f"leak {TEST_PROBE_KEY}"}, [TEST_PROBE_KEY]
    )
    assert not probe_script._contains_secret({"message": "safe"}, [TEST_PROBE_KEY])
