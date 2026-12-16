from __future__ import annotations

from typing import Literal
from urllib.parse import quote_plus

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Backend configuration sourced from environment variables (see .env.example)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "dev"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    app_log_level: str = "INFO"

    database_url: str = ""
    mysql_host: str = "localhost"
    mysql_port: int = 3306
    mysql_database: str = "procurepilot"
    mysql_user: str = "procurepilot"
    mysql_password: str = "procurepilot"

    redis_url: str = "redis://localhost:6379/0"
    fixture_base_url: str = "http://localhost:8100"
    fixture_admin_token: str = Field(default="", repr=False)
    fixture_timeout_seconds: float = Field(default=5.0, gt=0)

    approval_signing_secret: str = Field(default="", repr=False)
    approval_timeout_seconds: int = Field(default=600, ge=0)

    # DeepSeek (OpenAI-compatible Chat Completions). The key is only held in memory
    # and passed to DeepSeekProvider; it must never be logged/serialized/reported.
    deepseek_api_key: str = Field(default="", repr=False)
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"
    deepseek_thinking: str = "disabled"
    deepseek_timeout_seconds: float = Field(default=30.0, gt=0)
    deepseek_max_retries: int = Field(default=2, ge=0, le=5)
    # CNY per 1M tokens; 0.0 means pricing is not configured and estimated_cost_cny
    # is reported as null (never fabricated).
    deepseek_input_price_cny_per_million: float = Field(default=0.0, ge=0)
    deepseek_output_price_cny_per_million: float = Field(default=0.0, ge=0)

    # Embedding (M4a). Code default is offline fake; .env.example uses siliconflow.
    # API keys are held in memory only and never serialized/logged/reported.
    embedding_provider: Literal["siliconflow", "dashscope", "fake"] = "fake"
    siliconflow_api_key: str = Field(default="", repr=False)
    siliconflow_base_url: str = "https://api.siliconflow.cn/v1"
    siliconflow_embedding_model: str = "BAAI/bge-m3"
    dashscope_api_key: str = Field(default="", repr=False)
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    dashscope_embedding_model: str = "text-embedding-v4"
    embedding_timeout_seconds: float = Field(default=30.0, gt=0)
    embedding_cache_max_entries: int = Field(default=4096, ge=0)

    # Chroma (M4a). PersistentClient is the offline/local default; http targets
    # the compose `chroma` service (profile m4).
    chroma_mode: Literal["persistent", "http"] = "persistent"
    chroma_host: str = "localhost"
    chroma_port: int = Field(default=8001, ge=1, le=65535)
    chroma_persist_dir: str = "./data/chroma"

    # Policy QA (M4b1): minimum cosine similarity for grounded answering; below
    # threshold the service abstains deterministically without calling the model.
    rag_min_score: float = Field(default=0.25, ge=0.0, le=1.0)

    max_steps: int = Field(default=30, ge=1)
    max_tokens_per_run: int = Field(default=80000, ge=1)
    max_seconds_per_run: int = Field(default=300, ge=1)
    max_tool_calls_per_run: int = Field(default=60, ge=1)
    # 0.0 disables the cost ceiling (estimated_cost_cny is still recorded when pricing is set).
    max_cost_cny_per_run: float = Field(default=0.0, ge=0)

    rate_limit_window_seconds: int = Field(default=60, ge=1)
    rate_limit_create_run_max: int = Field(default=60, ge=1)
    rate_limit_approval_max: int = Field(default=120, ge=1)

    automation_event_sink: Literal["null", "jsonl"] = "null"
    automation_event_log: str = "./data/automation/events.jsonl"

    # M5b: evaluation summary endpoint scans this fixed root for local report.json files.
    eval_reports_dir: str = "./data/eval-reports"

    # M5b: bounded async run executor + SSE polling/heartbeat/max stream duration.
    async_run_max_workers: int = Field(default=2, ge=1, le=8)
    sse_poll_interval_seconds: float = Field(default=0.5, gt=0, le=60.0)
    sse_heartbeat_interval_seconds: float = Field(default=15.0, gt=0, le=300.0)
    sse_max_stream_seconds: float = Field(default=120.0, gt=0, le=3600.0)

    @field_validator("deepseek_model")
    @classmethod
    def _validate_deepseek_model(cls, value: str) -> str:
        if value.strip() != "deepseek-flash":
            raise ValueError(
                "DEEPSEEK_MODEL must be the official model id deepseek-flash"
            )
        return "deepseek-flash"

    @field_validator("rag_min_score")
    @classmethod
    def _validate_rag_min_score(cls, value: float) -> float:
        if value != value or value in {float("inf"), float("-inf")}:
            raise ValueError("RAG_MIN_SCORE must be a finite number in [0, 1]")
        return value

    @field_validator(
        "sse_poll_interval_seconds",
        "sse_heartbeat_interval_seconds",
        "sse_max_stream_seconds",
    )
    @classmethod
    def _validate_sse_seconds(cls, value: float) -> float:
        if value != value or value in {float("inf"), float("-inf")}:
            raise ValueError("SSE timing settings must be finite positive numbers")
        return value

    def resolved_database_url(self) -> str:
        if self.database_url.strip():
            return self.database_url.strip()
        user = quote_plus(self.mysql_user)
        password = quote_plus(self.mysql_password)
        return (
            f"mysql+pymysql://{user}:{password}@"
            f"{self.mysql_host}:{self.mysql_port}/{self.mysql_database}?charset=utf8mb4"
        )

    def validate_runtime(self) -> None:
        if not self.approval_signing_secret.strip():
            raise RuntimeError(
                "APPROVAL_SIGNING_SECRET must be set to a non-empty value "
                "(fail-closed; it must match the fixture FIXTURE_APPROVAL_SECRET)"
            )
