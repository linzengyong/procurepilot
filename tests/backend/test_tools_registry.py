from __future__ import annotations

import asyncio
from typing import Any

import pytest

from backend.agent.policy import PolicyEngine
from backend.agent.tools import (
    ToolExecutor,
    build_business_tool_source,
    model_tool_schemas,
)
from backend.integrations.tools import (
    LocalToolSource,
    ToolRegistry,
    ToolRegistryError,
    ToolResult,
    ToolSpec,
    error_result,
    ok_result,
)
from tests.backend.helpers import FakeFixtureClient


def _spec(
    name: str,
    *,
    source: str = "local",
    transport: str = "in_process",
    reversibility: str = "read_only",
    idempotent: bool = True,
) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=f"{name} tool",
        input_schema={"type": "object", "properties": {}},
        reversibility=reversibility,  # type: ignore[arg-type]
        idempotent=idempotent,
        source=source,
        transport=transport,
    )


class FakeRemoteToolSource:
    name = "fake_remote"
    transport = "http"

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def list_tools(self) -> list[ToolSpec]:
        return [_spec("remote_ping", source="fake_remote", transport="http")]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        self.calls.append((name, arguments))
        if name != "remote_ping":
            return error_result("unknown_tool", "missing remote tool")
        return ok_result({"pong": arguments.get("value", "ok")})


def test_tool_registry_local_and_fake_remote_contract() -> None:
    local = LocalToolSource(
        name="local",
        tools=[(_spec("local_echo"), lambda args: ok_result({"echo": args.get("value")}))],
    )
    remote = FakeRemoteToolSource()

    async def scenario() -> None:
        registry = ToolRegistry()
        registry.register(local)
        registry.register(remote)
        specs = await registry.list_tools()
        assert [spec.name for spec in specs] == ["local_echo", "remote_ping"]
        assert {spec.source for spec in specs} == {"local", "fake_remote"}
        local_result = await registry.call("local_echo", {"value": "hi"})
        assert local_result.ok and local_result.data == {"echo": "hi"}
        remote_result = await registry.call("remote_ping", {"value": "ping"})
        assert remote_result.ok and remote_result.data == {"pong": "ping"}
        assert remote.calls == [("remote_ping", {"value": "ping"})]
        missing = await registry.call("nope", {})
        assert missing.ok is False
        assert missing.error is not None and missing.error["error_type"] == "unknown_tool"

        with pytest.raises(ToolRegistryError, match="duplicate tool source"):
            registry.register(local)

    asyncio.run(scenario())


def test_tool_registry_rejects_illegal_sources_and_duplicate_tool_names() -> None:
    async def scenario() -> None:
        registry = ToolRegistry()

        class BadNameSource(FakeRemoteToolSource):
            name = ""

        with pytest.raises(ToolRegistryError, match="non-empty name"):
            registry.register(BadNameSource())

        class BadTransportSource(FakeRemoteToolSource):
            name = "bad_transport"
            transport = ""

        with pytest.raises(ToolRegistryError, match="non-empty transport"):
            registry.register(BadTransportSource())

        class MismatchedSource(FakeRemoteToolSource):
            name = "mismatch"
            transport = "http"

            async def list_tools(self) -> list[ToolSpec]:
                return [_spec("bad_spec", source="other", transport="http")]

        registry2 = ToolRegistry()
        registry2.register(MismatchedSource())
        with pytest.raises(ToolRegistryError, match="does not match source"):
            await registry2.list_tools()

        class DuplicateToolSource(FakeRemoteToolSource):
            name = "dup"
            transport = "http"

            async def list_tools(self) -> list[ToolSpec]:
                return [_spec("same", source="dup", transport="http")]

        class DuplicateToolSource2(FakeRemoteToolSource):
            name = "dup2"
            transport = "http"

            async def list_tools(self) -> list[ToolSpec]:
                return [_spec("same", source="dup2", transport="http")]

        registry3 = ToolRegistry()
        registry3.register(DuplicateToolSource())
        registry3.register(DuplicateToolSource2())
        with pytest.raises(ToolRegistryError, match="duplicate tool name"):
            await registry3.list_tools()

    asyncio.run(scenario())


def test_business_tools_specs_and_model_tool_list_excludes_submit_order() -> None:
    fixture = FakeFixtureClient(secret="test-hmac-key-m1b1-0001")
    source = build_business_tool_source(fixture)

    async def scenario() -> None:
        registry = ToolRegistry()
        registry.register(source)
        specs = {spec.name: spec for spec in await registry.list_tools()}
        assert set(specs) == {"get_draft", "get_order", "create_draft", "submit_order"}
        assert specs["get_draft"].reversibility == "read_only"
        assert specs["get_draft"].side_effect == "read_only"
        assert specs["get_draft"].idempotent is True
        assert specs["create_draft"].reversibility == "reversible_write"
        assert specs["create_draft"].idempotent is False
        assert specs["submit_order"].reversibility == "irreversible_write"
        assert specs["submit_order"].approval_required is True
        assert specs["submit_order"].permissions == ["manager_approval", "tool_gateway"]
        for spec in specs.values():
            assert spec.source == "local"
            assert spec.transport == "in_process"
            assert isinstance(spec.input_schema, dict)
        model_tools = await registry.list_model_tools()
        model_names = {spec.name for spec in model_tools}
        assert "submit_order" not in model_names
        assert {"get_draft", "get_order", "create_draft"} <= model_names
        schema_names = {schema.name for schema in model_tool_schemas(list(specs.values()))}
        assert "submit_order" not in schema_names

    asyncio.run(scenario())


def test_tool_executor_policy_blocks_submit_order_and_unknown_tools() -> None:
    fixture = FakeFixtureClient(secret="test-hmac-key-m1b1-0001")
    source = build_business_tool_source(fixture)
    policy = PolicyEngine(allowed_origins=["http://fixture.test"])

    async def scenario() -> None:
        registry = ToolRegistry()
        registry.register(source)
        executor = ToolExecutor(registry, policy)
        submit_args = {
            "draft_id": "d1",
            "quote_version": 1,
            "expected_total": "3299.00",
            "idempotency_key": "ord_1",
        }
        runtime_denied = await executor.call(
            "submit_order", submit_args, {"stage": "agent_runtime", "policy_validated": True}
        )
        assert runtime_denied.ok is False
        assert runtime_denied.error is not None
        assert runtime_denied.error["error_type"] == "approval_required"
        assert fixture.call_count("POST /api/orders") == 0

        # Even a gateway-labeled policy context cannot make the local submit tool execute:
        # the handler itself never calls fixture create_order (M1 service is the only submit path).
        gateway_result = await executor.call(
            "submit_order",
            submit_args,
            {"stage": "tool_gateway", "approval_granted": True},
        )
        assert gateway_result.ok is False
        assert gateway_result.error is not None
        assert gateway_result.error["error_type"] == "approval_required"
        assert fixture.call_count("POST /api/orders") == 0

        unknown = await executor.call("submit_order_bogus", {}, {"stage": "agent_runtime"})
        assert unknown.ok is False
        assert unknown.error is not None
        assert unknown.error["error_type"] == "unknown_tool"

        draft_args = {
            "merchant_id": "northshop",
            "sku": "NS-A1",
            "qty": 1,
            "shipping": {
                "recipient": "张三",
                "phone": "13800001234",
                "address": "合成地址 1 号",
            },
            "invoice": {"type": "personal", "title": "张三"},
        }
        no_context = await executor.call("create_draft", draft_args, {"stage": "agent_runtime"})
        assert no_context.ok is False
        assert no_context.error is not None
        assert no_context.error["error_type"] == "policy_denied"
        assert fixture.call_count("POST /api/drafts") == 0
        allowed = await executor.call(
            "create_draft",
            draft_args,
            {
                "stage": "agent_runtime",
                "policy_validated": True,
                "validated_proposal": {
                    "merchant_id": "northshop",
                    "sku": "NS-A1",
                    "qty": 1,
                },
            },
        )
        assert allowed.ok is True
        draft_id = allowed.data["draft_id"]
        assert fixture.call_count("POST /api/drafts") == 1
        fetched = await executor.call("get_draft", {"draft_id": draft_id}, {"stage": "agent_runtime"})
        assert fetched.ok is True
        assert fetched.data["draft_id"] == draft_id
        assert "shipping" not in fetched.data and "invoice" not in fetched.data

    asyncio.run(scenario())
