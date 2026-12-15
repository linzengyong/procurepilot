"""Extension seams (ADR 0004): ToolSource/ToolRegistry and AutomationEventSink."""

from backend.integrations.events import (
    AutomationEvent,
    AutomationEventSink,
    JsonlEventSink,
    NullEventSink,
    build_event_sink,
    emit_event_sync,
    make_event,
)
from backend.integrations.tools import (
    LocalToolSource,
    ToolRegistry,
    ToolRegistryError,
    ToolResult,
    ToolSource,
    ToolSpec,
    error_result,
    ok_result,
)

__all__ = [
    "AutomationEvent",
    "AutomationEventSink",
    "JsonlEventSink",
    "LocalToolSource",
    "NullEventSink",
    "ToolRegistry",
    "ToolRegistryError",
    "ToolResult",
    "ToolSource",
    "ToolSpec",
    "build_event_sink",
    "emit_event_sync",
    "error_result",
    "make_event",
    "ok_result",
]
