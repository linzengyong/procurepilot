from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator

Reversibility = Literal["read_only", "reversible_write", "irreversible_write"]


class ToolSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=1, max_length=2000)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    reversibility: Reversibility
    idempotent: bool
    source: str = Field(min_length=1, max_length=64)
    transport: str = Field(min_length=1, max_length=64)
    permissions: list[str] = Field(default_factory=list)
    approval_required: bool = False

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped or any(ch.isspace() for ch in stripped):
            raise ValueError("tool name must not contain whitespace")
        return stripped

    @property
    def side_effect(self) -> str:
        return self.reversibility


class ToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    data: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] | None = None


def ok_result(data: Mapping[str, Any] | None = None) -> ToolResult:
    return ToolResult(ok=True, data=dict(data or {}), error=None)


def error_result(
    error_type: str,
    message: str,
    *,
    retryable: bool = False,
    suggested_fix: str = "",
    extra: Mapping[str, Any] | None = None,
) -> ToolResult:
    error: dict[str, Any] = {
        "error_type": error_type,
        "message": message,
        "retryable": retryable,
        "suggested_fix": suggested_fix,
    }
    if extra:
        error.update(extra)
    return ToolResult(ok=False, data={}, error=error)


@runtime_checkable
class ToolSource(Protocol):
    name: str
    transport: str

    async def list_tools(self) -> list[ToolSpec]: ...

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult: ...


class ToolRegistryError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


LocalHandler = Callable[[dict[str, Any]], ToolResult]


class LocalToolSource:
    """In-process ToolSource wrapping local sync handlers (thread-offloaded call)."""

    def __init__(
        self,
        *,
        name: str,
        transport: str = "in_process",
        tools: list[tuple[ToolSpec, LocalHandler]] | None = None,
    ) -> None:
        if not name or not name.strip() or not transport or not transport.strip():
            raise ToolRegistryError("local tool source requires a name and transport")
        self.name = name
        self.transport = transport
        self._specs: dict[str, ToolSpec] = {}
        self._handlers: dict[str, LocalHandler] = {}
        for spec, handler in tools or []:
            self.add_tool(spec, handler)

    def add_tool(self, spec: ToolSpec, handler: LocalHandler) -> None:
        if spec.source != self.name or spec.transport != self.transport:
            raise ToolRegistryError(
                f"tool {spec.name} source/transport does not match local source {self.name}"
            )
        if spec.name in self._specs:
            raise ToolRegistryError(f"duplicate tool name: {spec.name}")
        if not callable(handler):
            raise ToolRegistryError(f"tool handler for {spec.name} is not callable")
        self._specs[spec.name] = spec
        self._handlers[spec.name] = handler

    async def list_tools(self) -> list[ToolSpec]:
        return [self._specs[name].model_copy(deep=True) for name in sorted(self._specs)]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        handler = self._handlers.get(name)
        if handler is None:
            return error_result("unknown_tool", f"tool {name} is not provided by {self.name}")
        try:
            result = await asyncio.to_thread(handler, dict(arguments))
        except Exception:
            # Never leak raw exception text (it might contain credentials or PII).
            return error_result(
                "tool_execution_error",
                "tool execution failed",
                retryable=True,
                suggested_fix="inspect tool steps and retry within budget",
            )
        if not isinstance(result, ToolResult):
            return error_result(
                "invalid_tool_result",
                "tool returned an unexpected result object",
            )
        return result


class ToolRegistry:
    """Routes list_tools/call across registered ToolSources (ADR 0004 contract)."""

    def __init__(self) -> None:
        self._sources: dict[str, ToolSource] = {}
        self._index: dict[str, tuple[ToolSource, ToolSpec]] | None = None

    def register(self, source: ToolSource) -> None:
        name = getattr(source, "name", None)
        transport = getattr(source, "transport", None)
        if not isinstance(name, str) or not name.strip():
            raise ToolRegistryError("tool source requires a non-empty name")
        if not isinstance(transport, str) or not transport.strip():
            raise ToolRegistryError(f"tool source {name} requires a non-empty transport")
        if name in self._sources:
            raise ToolRegistryError(f"duplicate tool source name: {name}")
        if not callable(getattr(source, "list_tools", None)) or not callable(
            getattr(source, "call", None)
        ):
            raise ToolRegistryError(f"tool source {name} does not implement ToolSource")
        self._sources[name] = source
        self._index = None

    async def _build_index(self) -> dict[str, tuple[ToolSource, ToolSpec]]:
        index: dict[str, tuple[ToolSource, ToolSpec]] = {}
        for source_name, source in self._sources.items():
            try:
                specs = await source.list_tools()
            except Exception as exc:
                raise ToolRegistryError(
                    f"tool source {source_name} failed to list tools"
                ) from exc
            for spec in specs:
                if not isinstance(spec, ToolSpec):
                    raise ToolRegistryError(
                        f"tool source {source_name} returned a non-ToolSpec entry"
                    )
                if spec.source != source.name or spec.transport != source.transport:
                    raise ToolRegistryError(
                        f"tool {spec.name} source/transport ({spec.source}/{spec.transport}) "
                        f"does not match source {source.name}/{source.transport}"
                    )
                if spec.name in index:
                    raise ToolRegistryError(f"duplicate tool name across sources: {spec.name}")
                index[spec.name] = (source, spec)
        self._index = index
        return index

    async def list_tools(self) -> list[ToolSpec]:
        index = await self._build_index()
        return [index[name][1].model_copy(deep=True) for name in sorted(index)]

    async def list_model_tools(self) -> list[ToolSpec]:
        """Tool list exposed to the LLM: irreversible tools are never offered."""
        specs = await self.list_tools()
        return [
            spec
            for spec in specs
            if spec.reversibility != "irreversible_write" and spec.name != "submit_order"
        ]

    async def get_spec(self, name: str) -> ToolSpec | None:
        index = self._index if self._index is not None else await self._build_index()
        entry = index.get(name)
        return entry[1].model_copy(deep=True) if entry is not None else None

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        index = self._index if self._index is not None else await self._build_index()
        entry = index.get(name)
        if entry is None:
            return error_result("unknown_tool", f"tool {name} is not registered")
        source, _spec = entry
        try:
            result = await source.call(name, dict(arguments))
        except Exception:
            return error_result(
                "tool_source_error",
                f"tool source {source.name} failed",
                retryable=True,
            )
        if not isinstance(result, ToolResult):
            return error_result(
                "invalid_tool_result",
                f"tool source {source.name} returned an unexpected result",
            )
        return result


def run_async(coro: Awaitable[Any]) -> Any:
    """Run an async ToolSource/sink coroutine from sync runtime code safely."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)  # type: ignore[arg-type]
    # Running loop in current thread: execute the coroutine in a dedicated loop thread.
    import threading

    result: dict[str, Any] = {}

    def runner() -> None:
        try:
            result["value"] = asyncio.run(coro)  # type: ignore[arg-type]
        except BaseException as exc:  # pragma: no cover - defensive bridge
            result["error"] = exc

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    thread.join()
    if "error" in result:
        raise result["error"]
    return result.get("value")
