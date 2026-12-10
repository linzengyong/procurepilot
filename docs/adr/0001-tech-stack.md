# ADR 0001：MVP 技术栈与关键取舍

- 状态：Accepted（M0）
- 日期：2026-12-11
- 决策人：项目所有者（审核）/ opencode（提案与实现）

## 背景

目标岗位是企业级 AI 基础设施 / Agent 平台 / 全栈后端。JD 关键词包括：FastAPI、LangChain/LangGraph、Agent 编排、RAG 知识库、向量库、MySQL/Redis、流式 UI、工作流编排、CI/CD、容器化。项目主叙事是**安全 + 评估**，但必须覆盖这些关键词。

## 决策

### 1. 新仓库 + 选择性移植，而不是继续改 v2

- 新仓库：`procurepilot`（BrowsePilot 的 V3 演进）。
- 移植：`model/`、`app/browser/`、`agent/tools.py`、`agent/tracer.py`、`eval/checks.py`、`eval/harness.py` 的可复用部分 + 相关测试。
- 重写：agent graph（多步 loop）、state、sessions/SSE、前端。
- 丢弃：旧 router/weather/search/fetch、Vue 前端、skills、v1 遗留。

理由：v2 的模型层、浏览器池、评测引擎是稀缺资产；旧 graph 是单轮策略链，与新 loop 范式不同，继续改比重写更贵。

### 2. MySQL + Redis + Chroma

- MySQL：runs/steps/approvals/audit/documents 元数据。
- Redis：幂等键、限流、缓存、SSE 会话。
- Chroma：采购政策/商品/历史轨迹向量。

**不选 Postgres + pgvector**：pgvector 技术上可行，但 JD 明确 MySQL/Redis；同时维护 MySQL + Postgres 两套关系库增加部署与解释成本。Postgres + pgvector 作为生产替换点写入 `docs/post-mvp.md`。

### 3. DeepSeek + 硅基流动 BGE-M3

- Chat/工具调用：DeepSeek `deepseek-chat`（便宜、function calling 可用）。
- Embedding：硅基流动 `BAAI/bge-m3`（免费层/Pro ¥0.07/M tokens，OpenAI 兼容）。
- 备选：阿里云百炼 `text-embedding-v4`（¥0.5/M，batch ¥0.25/M）。
- 测试：本地 fake/hash embedding，CI 无网络。

**不依赖 DeepSeek 官方 embedding**：当前支持情况不稳定/未公开；embedding 用独立 provider，便于替换。

### 4. React + Ant Design X / agentic-ui + React Flow

- 复用成熟 Agent UI 组件，降低前端设计成本。
- React Flow 只做**只读运行图**（live status、审批中断、回放），不做拖拽画布。
- 若复用 DeepSeek Harness/ZCode 的 UI，必须确认 license 并在 NOTICE 标注。

**不做拖拽画布**：Dify/n8n 类低代码编辑器不是本项目差异化，工作量会挤占安全/评估。用 YAML workflow template + 只读运行图覆盖“编排 + 可视化”。

### 5. MCP 作为 adapter，不作为主架构

- 保留 `ToolExecutor` 端口；新增 `MCPToolExecutor` 适配器。
- MCP server 包现有浏览器工具 + 只读业务工具；不重写 BrowserPool。
- 记录 MCP 相对进程内调用的延迟开销。

理由：v2 已删除双进程 MCP；重新引入必须是“可测量的边界”，而不是重复 v1 的复杂度。

### 6. 真实站点只做人工辅助 demo

- 核心评测用双平台 fixture 商城。
- 真实淘宝/京东自动化：登录/验证码/反爬/ToS/页面漂移，不适合公开 MVP/CI。
- 支付永远由人完成；Agent 最多做到 `awaiting_payment`。

## 后果

### 正面

- 覆盖 JD 关键词，同时保留安全/评估差异化。
- 复用 v2 的浏览器/评测资产，降低从零成本。
- 数据层/部署形态更像企业项目。
- 评测可复现、可注入故障、可量化。

### 负面 / 代价

- 多维护 MySQL/Redis/Chroma 三个服务。
- React UI + 运行图仍需 1–2 周。
- RAG/Model Gateway 是支撑模块，可能挤压核心时间；用 MVP-lite 兜底。
- MCP adapter 增加一层调试成本；用延迟 benchmark 证明价值。

## 未决 / 后续

- Langfuse 是否接入：先用 OTel exporter，Langfuse 作为可选后端。
- 历史轨迹 RAG：Should，不是 Must。
- 多租户/Java/Go 服务：Post-MVP。
- 工作流画布：Post-MVP，明确不做。
