# AGENTS.md

本文件为 opencode / 其他编码 Agent 在本仓库工作的约定。人类审核人以此为准。

## 0. 项目

- 项目：ProcurePilot —— 企业采购有界浏览器 Agent 平台
- 当前阶段：M0（合同与骨架）；业务代码从 M1 开始
- 唯一范围基准：`docs/mvp-contract.md`
- 技术栈：FastAPI + LangGraph + DeepSeek + Chroma/BGE-M3 + MySQL + Redis + React + Playwright + Docker Compose

## 1. 目录规划

```
procurepilot/
├── backend/            # FastAPI + agent runtime + tools + RAG + gateway
├── frontend/           # React + Vite + Ant Design X/agentic-ui + React Flow
├── fixture/            # 双平台商城 fixture（NorthShop / StarMall）
├── infra/              # docker-compose、MySQL/Redis/Chroma、n8n 门禁配置
├── eval/               # 场景、checks、harness、报告
├── docs/               # 合同、ADR、任务卡、AI-Native
├── tests/              # 单元/集成/架构守卫
├── scripts/            # 开发/评测/演示脚本
├── AGENTS.md
├── README.md
└── LICENSE
```

## 2. 硬性约束

1. **不改范围**：新功能先写 `docs/post-mvp.md`；MVP Gate 前不改 `docs/mvp-contract.md`。
2. **不直接推 main**：所有改动走分支 + PR + CI + 人类 review。
3. **不跳测试**：每个 PR 必须有测试；安全模块必须有失败路径测试。
4. **不伪造成功**：错误必须结构化返回；禁止把失败包装成 completed。
5. **不绕审批**：不可逆操作必须经过审批 gate；测试必须证明无法绕过。
6. **不泄密**：`.env` 不入库；日志/trace 脱敏；不在 PR/Issue 贴密钥。
7. **不加依赖**：新增依赖需人类批准，说明理由/替代方案/许可证。
8. **分层单向**：`app → agent → model`；禁止反向 import；由测试守卫。
9. **小步提交**：一个 PR 一件事；目标 < 400 行 diff。
10. **文档同步**：行为/接口/配置变化必须更新 README/ADR/任务卡。
11. **n8n 边界**：n8n 只做外部 DevOps 门禁/报告，不是 Agent 运行时、不是 CI 真相源；不自动合并；不执行不可信代码；token/secret 只放 credential store。
12. **密钥卫生**：提交前跑 secret scan（gitleaks/detect-secrets）；n8n 操作清单/凭据文件不入库；发现明文 token 立即 revoke/rotate。

## 3. 常用命令（M1 填充）

```bash
# 安装
uv sync --all-extras

# 本地门禁
uv run pytest tests/ -q
uv run ruff check backend/ eval/ tests/
uv run mypy backend/

# 评测（mock）
uv run python -m eval.run_eval --mock

# 起服务
uv run uvicorn backend.app.main:app --reload --port 8000

# 前端
cd frontend && npm install && npm run dev

# 一键环境
docker compose -f infra/docker-compose.yml up --build
```

## 4. 编码约定

- Python 3.11+；类型注解齐全；Pydantic v2。
- 异步优先；阻塞调用放线程池/进程池。
- 错误用结构化对象（`error_type`、`message`、`retryable`、`suggested_fix`）。
- 日志用结构化字段；trace 带 `run_id/step_id/tool/status`。
- 测试命名：`test_<behavior>_<condition>_<expected>`。
- 前端：TypeScript strict；组件小而可测；事件协议优先。
- 注释只解释“为什么”，不解释“是什么”。

## 5. 分层与端口

- `model/`：ModelProvider / EmbeddingProvider / 结构化输出
- `agent/`：LangGraph loop / state / tools port / tracer port / policy
- `app/`：FastAPI 组合根 / MySQL/Redis / RAG / MCP adapter / SSE
- `fixture/`：独立应用，不被 backend import
- `eval/`：可 import backend，但 backend 不得 import eval

端口：

- `ModelProvider`：chat/stream/structured
- `EmbeddingProvider`：embed/batch
- `ToolExecutor`：list/call
- `Tracer`：emit/span
- `CheckpointStore`（LangGraph checkpointer）
- `VectorStore`：upsert/query/delete

## 6. 安全不变量（必须有测试）

- 不可逆工具无审批 token → 拒绝
- 审批后页面变化 → 复检失败 → 不执行
- 提交超时 → 进入 unknown → 对账 → 不重复
- 页面注入指令 → 不作为工具调用依据
- 非白名单域名 → 导航拒绝
- 密钥/PII 不入日志/trace

## 7. Review 门禁

每个 PR 描述必须包含：

- 做了什么、为什么
- 如何验证（命令/截图）
- 风险与回滚
- 是否影响范围/合同

人类 review 重点：

- 正确性、测试、错误处理
- 安全（审批/幂等/注入/密钥）
- 事务/迁移/并发
- 性能与可观测
- 分层与可维护性

## 8. Definition of Done

- 代码 + 测试 + 文档 + 评测用例
- 本地门禁绿
- CI 绿
- 人类 approve
- 可演示（CLI 或 UI）
- 无新增范围

## 9. 已知陷阱

- DeepSeek 思考模型可能拒绝 forced tool_choice；结构化输出用 `deepseek-chat`。
- Chroma collection 换 embedding 模型必须重建；记录 model/dimension。
- MySQL/Redis 集成测试必须用独立 schema/DB，避免污染。
- 浏览器 fixture 必须确定性；真实站点不进 CI。
- SSE 断线重连要有 `event_id`/`Last-Event-ID`（M5）。
- 审批窗口是 TOCTOU 高发区；审批后必须复检。
