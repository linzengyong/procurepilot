from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

logger = logging.getLogger("procurepilot.integrations.events")

EVENT_TYPES = (
    "run.started",
    "run.completed",
    "run.failed",
    "approval.required",
    "approval.resolved",
    "eval.completed",
)

_ALLOWED_TOKEN_KEYS = frozenset(
    {
        "total_tokens",
        "prompt_tokens",
        "completion_tokens",
        "token_count",
        "max_tokens",
        "max_tokens_per_run",
        "max_tool_calls",
    }
)
_SECRET_MARKERS = ("secret", "password", "authorization", "api_key", "apikey")
_PII_KEYS = frozenset(
    {
        "shipping",
        "invoice",
        "recipient",
        "phone",
        "address",
        "tax_id",
        "approval_token",
    }
)


def _check_payload(value: Any, path: str = "payload") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key)
            lowered = key_text.lower()
            if lowered in _PII_KEYS or any(marker in lowered for marker in _SECRET_MARKERS):
                raise ValueError(f"automation event {path} contains forbidden key: {key_text}")
            if "token" in lowered and lowered not in _ALLOWED_TOKEN_KEYS:
                raise ValueError(f"automation event {path} contains forbidden key: {key_text}")
            _check_payload(child, f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _check_payload(item, f"{path}[{index}]")


class AutomationEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=128)
    type: Literal[
        "run.started",
        "run.completed",
        "run.failed",
        "approval.required",
        "approval.resolved",
        "eval.completed",
    ]
    occurred_at: datetime
    run_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("occurred_at")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value

    @field_validator("payload")
    @classmethod
    def _validate_payload(cls, value: dict[str, Any]) -> dict[str, Any]:
        _check_payload(value)
        return value


def make_event(
    event_type: str,
    *,
    run_id: str | None,
    payload: dict[str, Any] | None = None,
    event_id: str | None = None,
    occurred_at: datetime | None = None,
) -> AutomationEvent:
    return AutomationEvent(
        event_id=event_id or f"evt_{uuid4().hex}",
        type=event_type,  # type: ignore[arg-type]
        occurred_at=occurred_at or datetime.now(UTC),
        run_id=run_id,
        payload=payload or {},
    )


class AutomationEventSink(Protocol):
    async def emit(self, event: AutomationEvent) -> None: ...


class NullEventSink:
    async def emit(self, event: AutomationEvent) -> None:
        return None


class JsonlEventSink:
    def __init__(self, log_path: str | Path) -> None:
        self.log_path = Path(log_path)
        self._lock = threading.Lock()

    async def emit(self, event: AutomationEvent) -> None:
        try:
            line = json.dumps(
                event.model_dump(mode="json"),
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            )
            with self._lock:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.log_path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
        except (OSError, ValueError, TypeError):
            # Event sink failure must never affect the business path.
            logger.warning(
                "automation event sink write failed",
                extra={"event_type": event.type, "run_id": event.run_id},
            )


def build_event_sink(kind: str, log_path: str) -> AutomationEventSink:
    if kind == "jsonl":
        return JsonlEventSink(log_path)
    return NullEventSink()


def emit_event_sync(sink: AutomationEventSink | None, event: AutomationEvent) -> None:
    if sink is None:
        return
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        try:
            asyncio.run(sink.emit(event))
        except Exception:
            logger.warning(
                "automation event sink emit failed",
                extra={"event_type": event.type, "run_id": event.run_id},
            )
        return
    # Called from a thread that already owns a loop: execute in a helper thread.
    thread = threading.Thread(target=lambda: emit_event_sync(sink, event), daemon=True)
    thread.start()
    thread.join()


def log_path_from_env(default: str = "./data/automation/events.jsonl") -> Path:
    return Path(os.environ.get("AUTOMATION_EVENT_LOG", default))
