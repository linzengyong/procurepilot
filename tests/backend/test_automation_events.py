from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.integrations.events import (
    AutomationEvent,
    JsonlEventSink,
    NullEventSink,
    build_event_sink,
    make_event,
)


def test_automation_event_schema_accepts_valid_types_and_rejects_unknown() -> None:
    for event_type in (
        "run.started",
        "run.completed",
        "run.failed",
        "approval.required",
        "approval.resolved",
        "eval.completed",
    ):
        event = make_event(
            event_type,
            run_id="run_1",
            payload={"task_state": "awaiting_approval", "total_tokens": 10},
        )
        assert event.type == event_type
        assert event.run_id == "run_1"
        assert event.event_id.startswith("evt_")
        assert event.occurred_at.tzinfo is not None
    with pytest.raises(ValidationError):
        AutomationEvent(
            event_id="evt_1",
            type="run.unknown",  # type: ignore[arg-type]
            occurred_at=datetime.now(UTC),
            run_id="run_1",
            payload={},
        )
    with pytest.raises(ValidationError):
        AutomationEvent(
            event_id="evt_1",
            type="run.started",
            occurred_at=datetime.now(UTC),
            run_id="run_1",
            payload={},
            unexpected_field=1,  # type: ignore[call-arg]
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"approval_token": "jwt-like"},
        {"token": "abc"},
        {"api_key": "x"},
        {"secret": "x"},
        {"password": "x"},
        {"authorization": "Bearer x"},
        {"shipping": {"recipient": "张三"}},
        {"invoice": {"title": "张三"}},
        {"phone": "13800001234"},
        {"address": "合成地址"},
        {"nested": {"recipient": "张三"}},
        {"nested": [{"tax_id": "TAX"}]},
    ],
)
def test_automation_event_rejects_secret_and_pii_payload_keys(payload: dict) -> None:
    with pytest.raises(ValidationError):
        make_event("run.started", run_id="run_1", payload=payload)


def test_null_and_jsonl_event_sinks_append_without_leaking_sensitive_data(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        null_sink = NullEventSink()
        await null_sink.emit(make_event("run.started", run_id="run_1", payload={}))
        assert isinstance(build_event_sink("null", "unused"), NullEventSink)

        log_path = tmp_path / "nested" / "automation" / "events.jsonl"
        sink = JsonlEventSink(log_path)
        assert isinstance(build_event_sink("jsonl", str(log_path)), JsonlEventSink)
        e1 = make_event(
            "run.started",
            run_id="run_1",
            payload={"policy_version": "v1", "budget": {"max_steps": 30}},
        )
        e2 = make_event(
            "approval.required",
            run_id="run_1",
            payload={"approval_id": "apr_1", "amount": "3299.00", "total_tokens": 160},
        )
        await sink.emit(e1)
        await sink.emit(e2)
        lines = log_path.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2
        parsed = [json.loads(line) for line in lines]
        assert [item["type"] for item in parsed] == ["run.started", "approval.required"]
        assert set(parsed[0]) == {"event_id", "type", "occurred_at", "run_id", "payload"}
        text = log_path.read_text(encoding="utf-8")
        assert "approval_token" not in text
        assert "api_key" not in text
        assert "13800001234" not in text
        assert "Authorization" not in text

    asyncio.run(scenario())


def test_run_completed_event_schema_accepts_safe_payload_and_rejects_sensitive_keys() -> None:
    completed = make_event(
        "run.completed",
        run_id="run_1",
        payload={
            "approval_id": "apr_1",
            "task_state": "awaiting_payment",
            "stop_reason": "awaiting_payment",
            "order_id": "order_1",
            "replayed": False,
        },
    )
    dumped = completed.model_dump_json()
    assert completed.type == "run.completed"
    assert "order_1" in dumped
    assert "approval_token" not in dumped
    assert "authorization" not in dumped.lower()
    with pytest.raises(ValidationError):
        make_event(
            "run.completed",
            run_id="run_1",
            payload={"approval_token": "jwt-like", "order_id": "order_1"},
        )
    with pytest.raises(ValidationError):
        make_event(
            "run.completed",
            run_id="run_1",
            payload={"phone": "13800001234", "order_id": "order_1"},
        )


def test_jsonl_event_sink_failure_does_not_break_business(tmp_path: Path) -> None:
    blocking_file = tmp_path / "blocking"
    blocking_file.write_text("not a directory", encoding="utf-8")
    sink = JsonlEventSink(blocking_file / "events.jsonl")

    async def scenario() -> None:
        await sink.emit(make_event("run.started", run_id="run_1", payload={}))

    # Must not raise even though the parent path cannot be created.
    asyncio.run(scenario())
