# ADR 0001：MVP 技术栈与关键取舍

- 状态：Accepted（M0 v0.2）
- 日期：2026-12-15
- 决策人：项目所有者（审核）/ opencode（提案与实现）

## 背景

项目面向企业级 AI 基础设施 / Agent 平台 / 全栈后端方向，技术栈覆盖：FastAPI、LangChain/LangGraph、Agent 编排、RAG 知识库、向量库、MySQL/Redis、流式 UI、工作流编排、CI/CD、容器化。项目主叙事是**安全 + 评估**，技术选型服务于这一主线。

## 决策

### 1. 新仓库 + 选择性移植，而不是继续改 v2

- 新仓库：`procurepilot`（BrowsePilot 的 V3 演进）。
- 包布局（锁定）：

```
backend/{app,agent,model,rag,gateway,integrations}
fixture/  eval/  tests/  infra/  frontend/
```

- 移植候选：v2 的 `model/`（provider/structured/messages）、`app/browser/`（pool/actions/policy/snapshot）、`agent/tools.py`、`agent/tracer.py`、`eval/checks.py`、`eval/harness.py` 的可复用部分 + 相关测试。
- 重写：agent graph（多步 loop）、state、sessions/SSE、前端。
- 丢弃：旧 router/weather/search/fetch、Vue 前端、skills、v1 遗留。
- M1 出 `docs/design/transplant-manifest.md`：记录 v2 源 commit、每个文件源→目标路径、携带测试、预计 LOC/工时、排除项。

理由：v2 的模型层、浏览器池、评测引擎是稀缺资产；旧 graph 是单轮策略链，与新 loop 范式不同，继续改比重写更贵。

### 2. MySQL 8.4 + Redis + Chroma

- MySQL 8.4 LTS：runs/steps/approvals/audit/documents 元数据；LangGraph checkpoint 用 `langgraph-checkpoint-mysql` v3.0.0（MIT；MySQL ≥8.0.19，避免 9.6 MD5 兼容问题）。
- Redis：限流、缓存、快速预检/短锁、SSE 会话；**不是幂等真相源**（真相源是 MySQL 原子幂等表）。
- Chroma：采购政策（Must）/商品静态知识（Should）/历史轨迹（Post-MVP）向量。

**不选 Postgres + pgvector**：pgvector 技术上可行，但本项目数据层选型为 MySQL/Redis；同时维护 MySQL + Postgres 两套关系库增加部署与解释成本。Postgres + pgvector 作为生产替换点写入 `docs/post-mvp.md`。

### 3. DeepSeek `deepseek-flash` + 硅基流动 BGE-M3

- Chat/工具调用：DeepSeek **`deepseek-flash`**（官方模型 ID；V4.1-Flash-1214，1M 上下文，支持 JSON 输出/Tool Calls；思考模式可配）。
- Embedding：硅基流动 `BAAI/bge-m3`（免费层/Pro ¥0.07/M tokens，OpenAI 兼容）。
- 备选：阿里云百炼 `text-embedding-v4`（¥0.5/M，batch ¥0.25/M）。
- 测试：本地 fake/hash embedding，CI 无网络。
- 结构化/工具调用在 M2 实测 thinking/non-thinking 配置；失败重试/降级在轻量 Model Call Layer 中实现。

**不依赖 DeepSeek 官方 embedding**：当前支持情况不稳定/未公开；embedding 用独立 provider，便于替换。

### 4. React + Ant Design X / agentic-ui + React Flow

- 复用成熟 Agent UI 组件，降低前端设计成本。
- React Flow 只做**只读运行图**（live status、审批中断、回放），不做拖拽画布。
- 若复用 DeepSeek Harness/ZCode 的 UI，必须确认 license 并在 THIRD_PARTY_NOTICES 标注。
- **不做拖拽画布，也不做通用 YAML 工作流引擎**：workflow-as-code = LangGraph 图定义；只读运行图覆盖“编排可视化 + 回放”。

### 5. MCP：只预留接口，MVP 不实现

- 保留 `ToolExecutor`；新增 `ToolSource` / `ToolRegistry` 抽象（ADR 0004）。
- MVP 只实现 `LocalToolSource`（浏览器 + fixture 工具）+ `FakeRemoteToolSource` 契约测试。
- Post-MVP 实现 `MCPToolSource`，不改 Agent/Policy/审批。
- 理由：v2 已删除双进程 MCP；MCP 也不是本项目 MVP 的硬性需求；避免重蹈 v1 复杂度。

### 6. n8n：只预留事件/报告接口，MVP 不交付

- 预留 `AutomationEventSink`（Null/JSONL）与 `eval/report.json` 稳定契约（ADR 0004）。
- n8n DevOps 门禁为 Post-MVP/可选、advisory；不作为 required check（ADR 0002）。
- 理由：n8n 是外部 DevOps 能力，不是 Agent 运行时；避免挤占安全/评估。

### 7. 真实站点只做人工辅助 demo

- 核心评测用双平台 fixture 商城（seed v1 + policy v1）。
- 真实淘宝/京东自动化：登录/验证码/反爬/ToS/页面漂移，不适合公开 MVP/CI。
- 支付永远由人完成；Agent 最多做到 `awaiting_payment`。

## 后果

### 正面

- 覆盖目标技术栈，同时保留安全/评估差异化。
- 复用 v2 的浏览器/评测资产，降低从零成本。
- 数据层/部署形态更像企业项目。
- 评测可复现、可注入故障、可量化。
- 预留 MCP/n8n 接口，未来接入不改核心。

### 负面 / 代价

- 多维护 MySQL/Redis/Chroma 三个服务；需要验证 `langgraph-checkpoint-mysql` 兼容性。
- React UI + 运行图仍需 1–2 周。
- RAG/模型调用层是支撑模块，可能挤压核心时间；按砍单阶梯降级。
- 预留接口增加少量契约测试成本（约 0.5 天）。

## 未决 / 后续

- OTel/Langfuse：Post-MVP/Should；先用 JSONL。
- 历史轨迹 RAG：Post-MVP。
- 多租户/RBAC、Java/Go 服务：Post-MVP。
- 工作流画布/YAML 引擎、MCP adapter、n8n 门禁：Post-MVP。
