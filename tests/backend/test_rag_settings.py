from __future__ import annotations

from pathlib import Path

import pytest

from tests.backend.helpers import make_backend_settings

ROOT = Path(__file__).resolve().parents[2]


def test_backend_settings_embedding_and_chroma_defaults_are_offline_safe() -> None:
    from backend.app.config import Settings

    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.embedding_provider == "fake"
    assert settings.siliconflow_api_key == ""
    assert settings.dashscope_api_key == ""
    assert settings.siliconflow_base_url == "https://api.siliconflow.cn/v1"
    assert settings.siliconflow_embedding_model == "BAAI/bge-m3"
    assert settings.dashscope_base_url == "https://dashscope.aliyuncs.com/compatible-mode/v1"
    assert settings.dashscope_embedding_model == "text-embedding-v4"
    assert settings.embedding_timeout_seconds == 30.0
    assert settings.embedding_cache_max_entries == 4096
    assert settings.chroma_mode == "persistent"
    assert settings.chroma_host == "localhost"
    assert settings.chroma_port == 8001
    assert settings.chroma_persist_dir == "./data/chroma"


def test_make_backend_settings_isolates_fake_embedding_and_tmp_chroma(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EMBEDDING_PROVIDER", "siliconflow")
    monkeypatch.setenv("SILICONFLOW_API_KEY", "test-env-key-should-not-be-used")  # pragma: allowlist secret
    monkeypatch.setenv("CHROMA_PERSIST_DIR", "./data/chroma-should-not-be-used")
    settings = make_backend_settings(tmp_path)
    assert settings.embedding_provider == "fake"
    assert settings.siliconflow_api_key == ""
    assert settings.dashscope_api_key == ""
    assert settings.chroma_mode == "persistent"
    assert settings.chroma_persist_dir == str(tmp_path / "chroma")


def test_env_example_has_only_placeholders_and_rag_placeholders() -> None:
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for line in (
        "EMBEDDING_PROVIDER=siliconflow",
        "SILICONFLOW_API_KEY=",
        "DASHSCOPE_API_KEY=",
        "EMBEDDING_TIMEOUT_SECONDS=30",
        "EMBEDDING_CACHE_MAX_ENTRIES=4096",
        "CHROMA_MODE=persistent",
        "CHROMA_HOST=localhost",
        "CHROMA_PORT=8001",
        "CHROMA_PERSIST_DIR=./data/chroma",
    ):
        assert line in example
    assert "test-env-key-should-not-be-used" not in example
    assert "sk-" not in example


def test_eval_runner_explicitly_isolates_embedding_and_chroma() -> None:
    source = (ROOT / "eval" / "runner.py").read_text(encoding="utf-8")
    assert 'embedding_provider_name = "fake"' in source
    assert 'siliconflow_api_key = ""' in source
    assert 'dashscope_api_key = ""' in source
    assert 'embedding_provider_name = real_settings.embedding_provider' in source
    assert "siliconflow_api_key = real_settings.siliconflow_api_key" in source
    assert "dashscope_api_key = real_settings.dashscope_api_key" in source
    assert "embedding_provider=embedding_provider_name" in source
    assert 'chroma_mode="persistent"' in source
    assert "chroma_persist_dir=temp_chroma_dir" in source
    assert "tempfile.mkdtemp(prefix=\"procurepilot-eval-chroma-\")" in source
    assert "delete(LlmUsageLedger)" in source
    clear_source = source.split("def _clear_backend_tables", 1)[1].split(
        "def load_real_settings", 1
    )[0]
    assert "delete(Document" not in clear_source
    assert "DELETE FROM documents" not in clear_source
    assert "DELETE FROM chunks" not in clear_source


def test_rag_min_score_settings_defaults_bounds_and_env_example() -> None:
    from pydantic import ValidationError

    from backend.app.config import Settings

    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.rag_min_score == 0.25
    assert Settings(_env_file=None, rag_min_score=0.0).rag_min_score == 0.0  # type: ignore[call-arg]
    assert Settings(_env_file=None, rag_min_score=1.0).rag_min_score == 1.0  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Settings(_env_file=None, rag_min_score=-0.01)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Settings(_env_file=None, rag_min_score=1.01)  # type: ignore[call-arg]
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "RAG_MIN_SCORE=0.25" in example
    assert "sk-" not in example
