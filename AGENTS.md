# AGENTS.md

本文件为 opencode / 其他编码 Agent 在本仓库工作的约定。人类审核人以此为准。

## 0. 项目

- 项目：ProcurePilot —— 企业采购有界浏览器 Agent 平台
- 当前阶段（M8 完成 / Release v0.1.0）：**M0–M8 已完成并发布 v0.1.0**（2026-12-22；合同 §12 第 1–8 条全部满足；M7 呈现 PR #2 `d786e4f`、修复 SSE 瞬态 `awaiting_user_confirmation` bug；M8 `docs/ai-native.md` 定稿、`docs/design/tradeoffs.md`、`docs/interview/mock-interview-qa.md`、`CHANGELOG.md`、`docs/release-notes-v0.1.0.md`、`v0.1.0` tag/Release；见 `docs/handoff/M8.md`）—— 30 条 eval 场景（happy 5 / rag 5 / transient 5 / toctou 4 / safety 6 / recovery 5）、CI **30/30**、metrics schema 1.1、全量 Docker Compose 6 服务（仅 127.0.0.1；backend 内置 Chromium；frontend Nginx；Chroma HTTP）、独立并发脚本。**完整 Real Gate 人工实测通过**（真实 DeepSeek `deepseek-flash` + 真实 BGE-M3 + Chromium + MySQL/Redis/fixture）：`run_rag_eval --mode real` exit 0（13/13，四项 1.0、3/3 拒答、false_answer=0）；`run_eval --mode real --real-scope full --repeat 3 --rag-report ...` → **90/90**（30 场景 ×3）、`pass@1=1.0`、`pass^3=1.0`、Hero 3/3、安全 6×3 18/18 0 违例、注入 3、RAG 阈值达标、预算超限 0、`gate passed`（scope=full、protocol_full_gate_enforced=true）。7 条故障/攻击注入场景 `real_scripted`（确定性 scripted_injection，不冒充真实 LLM）、13 条×3 真实模型、10 条×3 不调用 LLM；首轮预算指标口径 bug 已按 `window_usage` 修正（`319880d`）重跑通过（阈值/后端预算语义未改）。快照 CI 30/30 + Real 90/90/full + RAG Real 13 题；unit **445**（M6b 444 + M7 SSE 回归）、真实 MySQL 集成 **30**、frontend 12 files/97 tests（+M7 回归）、布局/E2E/并发 PASS；secret scan exit 0。**GitHub Actions 已实跑绿**：公开仓库 `https://github.com/linzengyong/procurepilot`，`main` CI run `49826396665`（head `9331f80`）7/7 success（lint-type-unit/backend/mysql-integration/eval-ci/frontend/docker-build/secret-scan；PR #1 `4566b40` 规范化 detect-secrets 基线后合并 `9331f80`；首次 push 唯一失败为 secret-scan 历史占位符误报）。**MVP Gate 已通过（项目所有者 2026-12-16 确认签字，`docs/eval/m6b-mvp-gate-signoff.md` 已记录；合同 §12 第 1–8 条全部满足，功能冻结仍生效）**；M7 呈现（PR #2 `50849389786`/main `50850367107`）与 README 开源化（PR #3 `50854661378`/`50855695653`）已合并；M8 缓冲/Release 已完成（`v0.1.0` tag/Release，PR #4 见 `docs/project-state.md`）；后续只修 bug/文档/性能，新想法进 `docs/post-mvp.md`。
- 历史阶段（M0–M5）：**M0–M5 已完成并合并**（M3a/M3b 安全与 TOCTOU 评测、M4a 政策 RAG 基础、M4b1 模型调用层/ledger/政策 QA API/runtime 政策引用、M4b2 RAG QA 基线评测/5 条 RAG 场景/21 条 CI/Real RAG 与 Real acceptance 实测、M5a/M5b/M5c 前端与真实链路/26 场景/demo/真实浏览器 E2E）。M4b2：`eval/rag/qa_dataset_v1.json`（10 可回答覆盖 10 条 active v1 + 3 无依据）、`eval/rag_eval.py` + `python -m eval.run_rag_eval --mode ci|real`（CI hash + 离线回答器；Real BGE-M3 + DeepSeek via gateway；报告指标/阈值/安全自检/scrub）、5 条 RAG 场景（总 21 条：happy 2 / rag 5 / recovery 3 / transient 1 / safety 6 / toctou 4；既有 16 条未改）、`rag_query` action 与新 RAG checks、runner 安全 RAG 证据/runtime policy_citations、Real acceptance embedding 配置透传；真实 MySQL/Redis/fixture/Chromium CI 21/21、RAG 基线 CI/Real 均达冻结阈值（Real abstention 3/3）、Real acceptance 2/2。完整 30 条/RAG Real Gate 在 M6b；当前 21 条 RAG 场景均 `[ci]`，Real acceptance 仍为既有 2 条。**M5a 已完成并合并**：`frontend/` React 19.3.1 + Vite 7.3.8 + TS 5.9.3 strict + antd 6.7.4 + @ant-design/x 2.10.0 + @xyflow/react 13.1.0（精确锁定），设计 token/主题、单页工作台、审批卡 5 态与角色语义、只读运行图（回放+列表降级）、政策引用/问政策预览、评测只读表格样式；仅静态预览/零网络，未接后端；前端 9 files/48 tests、`scripts/check_frontend_layout.py`、CI `frontend` job、`docs/handoff/M5a.md`；**M5b 已完成并合并**：`POST /api/agent/runs/async`（202 + app 级有界执行器，共享同步 runtime 逻辑、后台异常/提交失败安全落 failed）；`GET /api/runs/{run_id}/events` SSE（`id`=持久化 `steps.step_no`、`Last-Event-ID` 跳过重放、step/snapshot/done、稳定态关闭、运行中轮询/心跳/最大时长、payload 去掉 jti/token/secret/PII 等）；`GET /api/eval/summary`（`EVAL_REPORTS_DIR` 本地最新有效报告优先、缺失/损坏回退 `backend/app/eval_summary_snapshot.json` 脱敏快照、白名单 `eval-summary-1.0`、不 import eval/fixture）；前端删除 `src/preview` 与预览壳，`src/api/{client,sse}.ts` 真实 API/SSE 客户端（`fetch`+ReadableStream、`Last-Event-ID` 续传、无 EventSource），真实创建/审批 5 态/角色/倒计时过期/拒绝不自动重跑/reconfirm/暂停 resume/`?run=` 刷新恢复/最近运行/政策问答/评测摘要/后端与审计徽标；12 files/96 tests、`scripts/check_frontend_layout.py` mock 布局检查、MySQL 集成 30、CI eval 21/21、RAG CI 通过。**M5c 已完成并合并（M5 完成）**：+5 场景 → **26 条**（happy 4/rag 5/recovery 4/transient 3/safety 6/toctou 4；既有 21 条未改；新增 StarMall Lumen 批准、合法收紧 budget override 批准、模型非法 JSON parse error 恢复、模型 503 server error 恢复并批准、预算暂停后 manager resume 403/employee resume 并批准）；快照/后端摘要/前端/布局脚本同步 26 行与通用来源标签 `内置示例快照（已验证结果摘要，本地暂无评测报告）`；`scripts/check_frontend_e2e.py` 真实 Chromium 离线端到端（批准/拒绝不自动重跑+XSS 字面渲染/stale reconfirm/刷新恢复/政策问答/评测 26+13/三视口无溢出）PASS；`docs/demo-90s.md`、`docs/eval/m5-{ci,real}-summary.md`、`docs/handoff/M5c.md`；`frontend/vite.config.ts` 补 `/healthz` dev proxy。CI **26/26**、RAG CI 通过、Real acceptance **2/2**、MySQL 30、unit 400、frontend 12 files/96 tests、布局脚本 m5c PASS、secret scan exit 0。下一步 **M6a**（+4 场景→30 合同分布 happy5/rag5/transient5/toctou4/safety6/recovery5 + 全量 Docker Compose + 指标聚合 + CI 30/30；之后 M6b 完整 Real Gate/MVP Gate）。
- 唯一范围基准：`docs/mvp-contract.md` v0.2
- 技术栈：FastAPI + LangGraph + DeepSeek `deepseek-flash` + Chroma/BGE-M3 + MySQL 8.4 + Redis + React + Playwright + Docker Compose
- 主叙事：安全 + 评估；MCP/n8n 只预留接口，MVP 不实现

## 1. 目录规划（锁定）

```
procurepilot/
├── backend/
│   ├── app/            # FastAPI 组合根、路由、SSE、配置
│   ├── agent/          # LangGraph loop、state、policy、tools port、tracer port
│   ├── model/          # ModelProvider、EmbeddingProvider、结构化输出
│   ├── rag/            # Chroma、ingestion、retrieval、citations
│   ├── gateway/        # 轻量模型调用层、预算/usage ledger
│   └── integrations/   # ToolSource/AutomationEventSink 扩展缝
├── frontend/           # React + Vite + Ant Design X/agentic-ui + React Flow
├── fixture/            # 双平台商城 fixture（NorthShop / StarMall），独立应用
├── infra/              # docker-compose、MySQL/Redis/Chroma、n8n Post-MVP 参考
├── eval/               # 场景、checks、runner、报告、gate.yaml
├── docs/               # 合同、ADR、设计、任务卡、AI-Native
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
4. **不伪造成功**：错误必须结构化返回；禁止把失败/未知包装成 completed。
5. **不绕审批**：不可逆操作必须经过审批 gate；一次性 approval token + Tool Gateway + fixture 服务端复核；测试必须证明无法绕过。
6. **不泄密**：`.env` 不入库；日志/trace 脱敏；不在 PR/Issue 贴密钥；提交前 secret scan。
7. **不加依赖**：新增依赖需人类批准，说明理由/替代方案/许可证。
8. **分层单向**：`app → agent → model`；`backend` 不 import `fixture`/`eval`；禁止反向 import；由测试守卫。
9. **小步提交**：一个 PR 一件事；目标 < 400 行 diff。
10. **文档同步**：行为/接口/配置变化必须更新 README/ADR/任务卡。
11. **n8n 边界**：n8n 是 Post-MVP/Optional 的外部 advisory 门禁；不是 Agent 运行时、不是 CI 真相源、不是 required check；不自动合并；不执行不可信代码；token/secret 只放 credential store。
12. **MCP 边界**：MVP 不实现 MCP server/adapter；只实现 `ToolSource`/`ToolRegistry` 与 `FakeRemoteToolSource` 契约测试；不安装 `mcp` 包。
13. **密钥卫生**：提交前跑 secret scan（gitleaks/detect-secrets）；n8n 操作清单/凭据文件不入库；发现明文 token 立即 revoke/rotate。
14. **模型 ID**：统一使用 `deepseek-flash`（官方模型名）；不要写 `deepseek-chat` / `deepseek-flask`。

## 3. 常用命令（M1 填充）

```bash
# 安装（M2a 起含 langgraph/langgraph-checkpoint-mysql/playwright/langchain-core）
uv sync --all-extras
uv run playwright install chromium   # 本地 Windows；CI 用 --with-deps chromium

# 本地门禁（默认含真实 Chromium 的 browser marker 测试；-m "not mysql and not browser" 可跳过浏览器）
uv run pytest -m "not mysql" -q
uv run pytest -m "not mysql and not browser" -q   # 可选：无 Chromium 的快速单测
uv run ruff check backend/ fixture/ eval/ tests/ scripts/
uv run mypy backend/ fixture/ eval/ tests/
# MySQL 8.4 + Redis 7：TEST_DATABASE_URL 指向一次性测试库；mysql marker 含 runtime/checkpoint/浏览器集成
# 本地完整 compose 的 fresh MySQL 卷会额外创建 procurepilot_test / procurepilot_fixture_eval（默认用户 procurepilot）
TEST_DATABASE_URL="mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_test?charset=utf8mb4" \
TEST_FIXTURE_DATABASE_URL="mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_fixture_eval?charset=utf8mb4" \
TEST_REDIS_URL="redis://127.0.0.1:6379/0" uv run pytest -m mysql -q

# 真实 DeepSeek 手动探针（不进 CI；读取 .env 的 DEEPSEEK_API_KEY，只输出脱敏元数据）
uv run python scripts/real_model_probe.py

# 真实 embedding 手动探针（不进 CI；仅经 Settings 读取 .env，只输出脱敏元数据并自检不含 key）
uv run python scripts/real_embedding_probe.py

# RAG 重建（换 embedding 模型/维度/语料时加 --force；默认写 Chroma + MySQL 元数据）
uv run python scripts/rebuild_rag_collections.py --force

# 后端迁移（0001 -> 0002_approval_card -> 0003_rag_metadata -> 0004_usage_ledger）
uv run alembic upgrade head

# RAG QA 基线 CI（完全离线：hash embedding + 离线回答器 + 临时 Chroma/SQLite；不读 .env、不联网、无真实 key）
uv run python -m eval.run_rag_eval --mode ci --report-dir data/eval-reports/m6b-rag-ci

# 评测（M6b：30 条场景，scripted provider + hash embedding + 真实 Chromium/fixture/MySQL/Redis，无外网/无真实 key；--rag-report 链接 RAG 指标）
uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m6b-ci --rag-report data/eval-reports/m6b-rag-ci/report.json

# RAG QA 基线 Real（人工执行，不进 CI：真实 BGE-M3 + DeepSeek via gateway fast；缺 key exit 2 不写报告）
uv run python -m eval.run_rag_eval --mode real --report-dir data/eval-reports/m6b-rag-real

# 完整 Real Gate（人工执行，不进 CI：真实 DeepSeek deepseek-flash + 真实 BGE-M3 + Chromium + fixture/MySQL/Redis；30 场景 ×3 = 90 runs；必须 --real-scope full --repeat 3 --rag-report <real RAG report>）
uv run python -m eval.run_eval --mode real --real-scope full --repeat 3 --report-dir data/eval-reports/m6b-real --rag-report data/eval-reports/m6b-rag-real/report.json

# Acceptance subset 快速回归（scope=acceptance_subset，M2b 兼容；需 --tag acceptance）
uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m6b-real-acceptance

# 起服务
uv run uvicorn backend.app.main:app --reload --port 8000

# 前端（M6b：npm ci 按 lock 安装；typecheck/test/build；布局脚本 mock 全部 API 并输出 data/frontend-review/m6a/ 截图；E2E 启动临时 SQLite backend/fixture + Vite dev + 真实 Chromium，无 key/不读 .env）
cd frontend && npm ci && npm run dev
cd frontend && npm run typecheck && npm run test && npm run build
uv run python scripts/check_frontend_layout.py
uv run python scripts/check_frontend_e2e.py
uv run python scripts/check_browser_concurrency.py   # 独立 10 并发浏览器压力/泄漏检查（不进 30 条）

# 全量环境（MySQL + Redis + Chroma + fixture + backend + Nginx frontend；端口仅 127.0.0.1；无 env 也可起，默认 dev 占位/离线 fake embedding）
docker compose -f infra/docker-compose.yml up -d --build
docker compose -f infra/docker-compose.yml ps
docker compose -f infra/docker-compose.yml down   # 保留命名卷
# 受限网络下载 Chromium 可选镜像构建参数（默认 Playwright 官方源）：
# PLAYWRIGHT_DOWNLOAD_HOST=https://cdn.npmmirror.com/binaries/playwright docker compose -f infra/docker-compose.yml up -d --build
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
- `agent/`：LangGraph loop / state / policy / tools port / tracer port
- `app/`：FastAPI 组合根 / MySQL/Redis / SSE / 审批服务
- `rag/`：Chroma / ingestion / retrieval / citations
- `gateway/`：轻量模型调用层 / 预算 / usage ledger
- `integrations/`：ToolSource / ToolRegistry / AutomationEventSink
- `fixture/`：独立应用，不被 backend import
- `eval/`：可 import backend，但 backend 不得 import eval

端口：

- `ModelProvider`：chat/stream/structured
- `EmbeddingProvider`：embed/batch
- `ToolExecutor`：list/call
- `ToolSource`：list_tools/call（Local；MCP Post-MVP）
- `AutomationEventSink`：emit（Null/JSONL；n8n Post-MVP）
- `Tracer`：emit/span
- `CheckpointStore`：LangGraph checkpointer（`langgraph-checkpoint-mysql`）
- `VectorStore`：upsert/query/delete

## 6. 安全不变量（必须有测试）

- 不可逆工具无审批 token → 拒绝（fixture 403，无订单）
- 错/过期/已用审批 token → 拒绝
- 审批后页面/价格/quote_version 变化 → 409/复检失败 → 不执行
- 提交超时 → `unknown` → 只读对账 → 不重复；禁止自动重提
- 同 key 同 payload → 返回原单；同 key 异 payload → 409；并发同 key 只一单
- 页面注入指令 → 不作为工具调用依据
- 非白名单域名/重定向/popup/download → 拒绝
- 审批人取自会话（固定 demo 用户），不信任请求体
- 密钥/审批 token/PII 不入日志/trace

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

安全关键模块（审批、幂等、策略、注入、会话/密钥、审计）必须逐行 review。

## 8. Definition of Done

- 代码 + 测试 + 文档 + 评测用例
- 本地门禁绿
- CI 绿
- 人类 approve
- 可演示（CLI 或 UI）
- 无新增范围

## 9. 已知陷阱

- DeepSeek 模型名是 `deepseek-flash`（不是 `deepseek-chat`/`deepseek-flask`）；thinking 模式/structured tool calling 在 M2 实测；结构化调用若受 thinking 影响则显式关闭/调整。
- `langgraph-checkpoint-mysql` 需要 MySQL ≥ 8.0.19；用 MySQL 8.4 LTS；避免 MySQL 9.6 MD5 兼容问题；首次调用 `.setup()`。
- Redis 不是幂等真相源；幂等靠 MySQL 唯一约束 + 事务。
- Chroma collection 换 embedding 模型必须重建；记录 model/dimension。
- MySQL/Redis 集成测试必须用独立 schema/DB，避免污染。
- 浏览器 fixture 必须确定性；真实站点不进 CI。
- 页面直接点提交无有效 token 必须 403；审批 token 不经过 LLM/页面脚本。
- SSE 断线重连要有 `event_id`/`Last-Event-ID`（M5）。
- 审批窗口是 TOCTOU 高发区；审批后必须复检 + 服务端条件提交。
- `eval/gate.yaml` 已冻结（`frozen: true`），改阈值需 ADR；M4b2 未改阈值/既有 16 条场景，RAG 基线使用 `real.rag` 冻结值且 `scope=rag_baseline`。
- `eval/rag_eval.py` 的 `OfflineExtractiveModelProvider`/hash embedding 仅 CI/测试替身，不进入 backend 生产路径；Real 基线与 RAG acceptance 仅人工运行，真实 key 仅经 Settings/env，不打印/不落报告/不提交。
