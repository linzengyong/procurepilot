# ADR 0004：为 MCP 与 n8n 预留接入接口（MVP 不实现）

- 状态：Accepted（M0 v0.2）
- 日期：2026-12-15
- 决策人：项目所有者 / opencode

## 背景

MCP 与 n8n 都是后续可接入能力，但 MVP 范围已明确：

- MCP 不在 MVP 实现（v2 已删除双进程 MCP；MCP 也不是本项目 MVP 的硬性需求）；
- n8n 只做外部 DevOps 门禁/报告，不进入 Agent 运行时；MVP 不交付 n8n 工作流。

项目所有者要求：**现在不实现，但要预留干净的接入接口**，避免未来接入时改 Agent 核心。

## 决策 1：MCP 预留 —— `ToolSource` / `ToolRegistry`

Agent 只依赖 `ToolExecutor`（`list_tools` / `call`），不感知工具来自本地、HTTP 还是 MCP。

```python
class ToolSource(Protocol):
    name: str                      # "local" / "mcp:browser" / "http:orders"
    transport: str                 # "in_process" / "mcp_stdio" / "mcp_http" / "http"
    async def list_tools(self) -> list[ToolSpec]: ...
    async def call(self, name: str, arguments: dict) -> ToolResult: ...

class ToolRegistry:
    def register(self, source: ToolSource) -> None: ...
    async def list_tools(self) -> list[ToolSpec]: ...
    async def call(self, name: str, arguments: dict) -> ToolResult: ...
```

- `ToolSpec` 必带：`name`、`description`、`input_schema`、`side_effect`、`idempotent`、`source`、`transport`、`permissions`。
- MVP 实现：`LocalToolSource`（浏览器工具 + fixture 只读工具/提交工具）。
- Post-MVP：`MCPToolSource` 适配器把 MCP tool list/call 映射成 `ToolSource`；Agent/Policy/审批逻辑不变。
- MVP 验收：用一个 `FakeRemoteToolSource` 契约测试证明“注册第二个 source 后，Agent 无需改代码即可列出/调用工具”。
- **不做**：MCP server、stdio/streamable HTTP 传输、远程工具发现、MCP 权限系统（Post-MVP）。

## 决策 2：n8n 预留 —— `AutomationEventSink` + 稳定报告契约

n8n 作为外部 DevOps 门禁/通知层，不在运行时内。MVP 预留：

```python
class AutomationEvent(BaseModel):
    event_id: str
    type: Literal[
        "run.started", "run.completed", "run.failed",
        "approval.required", "approval.resolved",
        "eval.completed",
    ]
    occurred_at: datetime
    run_id: str | None
    payload: dict

class AutomationEventSink(Protocol):
    async def emit(self, event: AutomationEvent) -> None: ...
```

- MVP 实现：`NullEventSink`（默认，不产生副作用）+ `JsonlEventSink`（写入 `data/automation/events.jsonl`，便于调试）。
- Post-MVP：`WebhookEventSink`（HMAC-SHA256 签名、超时/重试/死信）；n8n 消费 webhook 事件或读取 `eval` 报告 JSON。
- `eval/report.json` 是稳定契约（schema version），n8n 通过报告文件/API 读取，不直连业务 DB。
- 事件不包含密钥、审批 token、完整 PII；只带 ID/hash/摘要。
- **不做**：n8n workflow、n8n credential、业务编排（Post-MVP/可选）。

## 与主叙事的关系

- MCP/n8n 是**扩展缝**，不是 MVP 卖点；对外介绍中最多作为“预留可插拔工具源与自动化事件出口”一句。
- 安全性不依赖它们：MVP 的边界由 PolicyEngine + Tool Gateway + fixture 服务端条件提交/幂等 + 审计保证。

## 验收（M2/M3）

- [ ] `ToolRegistry` 支持注册多个 `ToolSource`，有契约测试（Local + FakeRemote）。
- [ ] `AutomationEventSink` 默认 Null/JSONL；事件 schema 有单测；日志无密钥/token。
- [ ] `eval/report.json` 含 `schema_version`，字段稳定。
- [ ] 无 MCP/n8n 运行时依赖；不安装 `mcp` 包、不启动 n8n。

## 后果

- 未来接 MCP 只需实现 `MCPToolSource`，不改 Agent/Policy/审批；
- n8n 可通过事件/报告接入，不需要改业务 DB；
- 代价是 M2 多几个小接口/测试（约 0.5 天），可接受。
