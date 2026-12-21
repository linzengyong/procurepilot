# ProcurePilot Backend (M1b1 + M1b2 + M2a + M2b + M3a + M3b + M4a + M4b1 + M4b2 + M5b + M5c)

FastAPI 后端核心：MySQL 8.4 + Redis + ADR 0003 状态机 + 与 fixture 完全兼容的 HMAC 一次性审批 token + demo 会话 headless 审批 + 脚本化（无 LLM）采购垂直切片 + backend 审计 hash chain。M1b2 增补 Redis Lua 原子限流（Finding 2）与 eval CI 集成 runner（见 [eval/README.md](../eval/README.md)、[M1b2 评测摘要](../docs/eval/m1b2-ci-summary.md)）。

M2a 新增有界采购 Agent Runtime：LangGraph 多步 loop（`observe → plan → validate → act → verify → recover → finish`）、DeepSeek `deepseek-flash` Provider（httpx 直连，结构化输出 + 工具调用 + thinking 配置）、确定性 `PolicyEngine` v1、`ToolSource`/`ToolRegistry` 扩展缝、真实 Playwright 浏览器工具（exact origin + snapshot refs + 独立 BrowserContext）、预算与 `paused_budget`、官方 `langgraph-checkpoint-mysql` checkpoint/resume、`POST /api/agent/runs` 与 `/resume`、`AutomationEventSink`。M1 脚本切片 `POST /api/runs`、审批/提交/对账安全核心与 eval 5/5 保持兼容。

M2b 已完成评测闭环：`eval/` 扩展 `agent_run`/`agent_resume` actions、`ci_model` scripted 队列与 runtime checks/证据/报告增量字段；新增 5 条 runtime 场景（总计 10 条，真实 MySQL 8.4 + Redis 7 + fixture + 真实 headless Chromium 下 CI 10/10）；`eval/gate.yaml` 已冻结（`frozen: true`）；`--mode real` 用真实 DeepSeek `deepseek-flash` + Chromium 执行 acceptance 子集（见 [M2b CI 摘要](../docs/eval/m2b-ci-summary.md)、[M2b Real 摘要](../docs/eval/m2b-real-summary.md)）。

M3a 安全核心：LangGraph `interrupt()` 审批 gate + 安全审批卡（`approvals.card_json`，脱敏无 token）；超时默认拒绝可由 `GET /api/approvals/{id}` / `GET /api/runs/{id}` 懒落定并恢复 graph；Tool Gateway（`backend/agent/tool_gateway.py`）集中 token 签发/校验/提交前只读复检/消费标记与注入；同 run 重新确认 `POST /api/runs/{run_id}/reconfirm`；Prompt Injection 检测（`backend/agent/injection.py`，仅安全信号 + `injection_detected` 审计/step）；浏览器逐跳重定向/子资源/popup/download/new tab 边界加固与真实 Chromium 测试；审计关联键 `approval_id/idempotency_key/quote_version/payload_hash/jti` 补齐；migration `0002_approval_card`（`card_json`/`jti_consumed_at`）。M1/M2 API、状态机与 10 条 eval 场景保持兼容（见 [M3a handoff](../docs/handoff/M3a.md)）。

M4a 政策 RAG 基础：`backend/model/embedding.py`（SiliconFlow `BAAI/bge-m3` 主 / DashScope `text-embedding-v4` 备 / 离线 deterministic hash fake；httpx 直连、批量切分、有界重试、线程安全 LRU 缓存、安全错误与 key scrub）；`backend/rag/`（政策 v1 + superseded v0 语料、16 SKU 静态商品语料、确定性切分、Chroma `procurement_policy`/`product_catalog` 向量库、入库/检索/citation、模型/维度 mismatch fail-loud 与重建、SQLite/MySQL 元数据 store）；迁移 `0003_rag_metadata`（`documents`/`chunks`）；`scripts/rebuild_rag_collections.py`、`scripts/real_embedding_probe.py`；`docs/design/rag.md`（见 [M4a handoff](../docs/handoff/M4a.md)）。M4a 不做 gateway/API/runtime 接线/评分场景；M4b（模型调用层 + 政策 QA API/评测 + 5 条 RAG 场景）待做。

M4b1 轻量模型调用层 + 政策 QA API + runtime 政策引用：`backend/gateway/`（档位锁定 `fast/strong -> deepseek-flash disabled/enabled`、超时/有限只读重试、失败注入安全结构化错误、`CallContext/CallBudget`、安全 `UsageLedgerEntry`/`InMemoryUsageLedger`）；`backend/app/usage_ledger.py`（SQLAlchemy 实现）+ 迁移 `0004_usage_ledger`（`llm_usage_ledger`）；`backend/app/model_gateway.py::build_model_call_layer`（默认两 `DeepSeekProvider` `max_retries=0` + SQL ledger；单 provider 注入兼容；shutdown 关闭自有 provider）；`backend/rag/qa.py::PolicyQAService` + `POST /api/rag/policy/query`（lazy 入库、`RAG_MIN_SCORE=0.25` 阈值确定性拒答、grounded 回答、引用校验、fail-closed 拒答、`run_id=null` + `request_id` ledger、502/503 安全映射）；runtime `_node_plan` 政策引用注入/`policy_citations` 写入 `RuntimeState`/`recommendation`/响应/`GET /api/runs/{id}`、step `policy_retrieval`/`gateway` 元数据、audit `policy_retrieved`、降级 `unavailable` 不阻塞；plan 经 gateway `fast/read_only/max_attempts=1` 并每次写 ledger（见 [M4b1 handoff](../docs/handoff/M4b1.md)、`docs/design/rag.md` §9–§11）。

M4b2 RAG QA 基线评测 + RAG eval 场景（M4 完成）：`eval/rag/qa_dataset_v1.json`（10 可回答覆盖全部 10 条 active v1 政策 + 3 条 out_of_scope 无依据；gold chunk/required_facts 校验）；`eval/rag_eval.py` + `python -m eval.run_rag_eval --mode ci|real`（CI 离线真实 PolicyQAService/Chroma/SQLite + hash embedding + `OfflineExtractiveModelProvider`；Real 真实 DeepSeek via gateway fast + 真实 BGE-M3 + 临时 Chroma/SQLite；指标 recall@5/citation accuracy/grounded/abstention、冻结 `real.rag` 阈值、报告 scrub/自检、缺失 key exit 2 不写报告）；`eval/schema.py` 新增 `rag_query` probe-only action 与新 RAG checks；`eval/runner.py` 安全 `rag_queries` 证据、runtime `policy_citations`/step `policy_retrieval`/`gateway` 提取、Real acceptance embedding 配置透传（key 仅内存）；新增 5 条 RAG 场景（总 21 条；既有 16 条未改）；CI 21/21、RAG 基线 CI/Real 达冻结阈值（Real abstention 3/3）、Real acceptance 2/2、RAG/Real 报告无 key/敏感串（见 [M4b2 handoff](../docs/handoff/M4b2.md)、`docs/design/rag.md` §12–§13、`eval/README.md`、`docs/eval/m4-*-summary.md`）。`RAG_MIN_SCORE=0.25` 默认值经 Real 基线实测无需调整；未改合同/ADR/既有安全与评测设计/gate 阈值/fixture。

明确不在当前范围：完整 30 条/RAG Real Gate/pass^k 聚合（M6b）、多供应商企业网关/流式输出/工具调用网关重写、React/SSE/审批卡 UI（M5）、MCP/n8n；Docker backend/fixture 镜像仍只有 Python 依赖，未安装 Chromium binary（见“限制与后续”）。

## 目录

```
backend/
  app/        # FastAPI 组合根(factory/main)、路由、配置、DB、Redis 限流、FixtureClient、demo auth、审计、runtime_service.py
  agent/      # state_machine.py、approval.py、approval_card.py、tool_gateway.py、injection.py、scripted.py、policy.py+policies/policy_v1.json、runtime.py、browser.py、tools.py、budget.py、checkpoint.py、canonical/redaction/origins
  model/      # provider.py(DeepSeekProvider/ModelProvider/协议模型)、embedding.py(EmbeddingProvider/远程/缓存/hash)、fake.py(离线 ScriptedModelProvider)
  rag/        # corpus.py、corpus/*.json、chunking.py、citations.py、vector_store.py、ingestion.py、retrieval.py、metadata.py、errors.py、qa.py(PolicyQAService/map_rag_error_for_api)
  gateway/    # tiers.py(fast/strong 锁定)、types.py(CallContext/CallBudget/UsageLedgerEntry)、ledger.py(Protocol/InMemory)、layer.py(ModelCallLayer)
  app/        # 另含 usage_ledger.py(SqlAlchemyUsageLedger)、model_gateway.py(build_model_call_layer)
  integrations/ # tools.py(ToolSpec/ToolResult/ToolSource/ToolRegistry/LocalToolSource)、events.py(AutomationEvent/Null/JSONL)
  migrations/ # Alembic env.py + versions/0001_initial_schema.py、0002_approval_card_and_consumption.py (revision 0002_approval_card)、0003_rag_metadata.py (revision 0003_rag_metadata)、0004_usage_ledger.py (revision 0004_usage_ledger)
  Dockerfile  # python:3.12-slim + uv，非 root，uvicorn 8000
alembic.ini   # 根目录 Alembic 配置
```

依赖方向：`app → agent → model`；`backend` 生产代码不 import `fixture`/`eval`/`mcp`/`n8n`/`openai`/`anthropic`/`sentence_transformers`；`chromadb` 仅在 `backend/rag/` 内懒 import（M4a 唯一新增运行时依赖，锁定 `chromadb==1.5.9` Apache-2.0）；`langgraph`/`playwright`/`langchain_core` 仅在 `backend/agent` 与 `backend/model` 内使用；`backend/model` 不 import `backend.app`；`backend/gateway/` 不 import `backend.app/agent/integrations`（由 `tests/backend/test_scripted_architecture.py` 守卫）。M4b1 未新增依赖。

## 启动

### Docker Compose（推荐）

```bash
cp .env.example .env   # 修改占位符；APPROVAL_SIGNING_SECRET 与 FIXTURE_ADMIN_TOKEN 必须显式设置
docker compose -f infra/docker-compose.yml up -d --build
```

- compose 启动 `mysql`(8.4) + `redis`(7) + `fixture`(8100) + `backend`(8000)，全部端口绑定 `127.0.0.1`；
- `APPROVAL_SIGNING_SECRET` 同时注入 backend 与 fixture（fixture 的 `FIXTURE_APPROVAL_SECRET`），未设置时 compose 直接报错（fail-closed）；
- backend 容器启动先执行 `alembic upgrade head` 再启动 uvicorn；
- health：`GET http://127.0.0.1:8000/healthz`；`GET http://127.0.0.1:8100/healthz`；OpenAPI：`http://127.0.0.1:8000/docs`。

### 本地 uv

```bash
uv sync --all-extras
export APPROVAL_SIGNING_SECRET="dev-only-approval-secret-change-me"   # 仅本地占位符
export DATABASE_URL="mysql+pymysql://procurepilot:procurepilot@localhost:3306/procurepilot?charset=utf8mb4"
export REDIS_URL="redis://localhost:6379/0"
export FIXTURE_BASE_URL="http://localhost:8100"
uv run alembic upgrade head
uv run uvicorn backend.app.main:app --reload --port 8000
```

本地同时起 fixture 时需保证 fixture 的 `FIXTURE_APPROVAL_SECRET` 与 backend 的 `APPROVAL_SIGNING_SECRET` 同值，且 `FIXTURE_DEV_MODE=false`（审批 token 只由 backend 签发）。`uv run alembic upgrade head` 使用 `DATABASE_URL`（或 `MYSQL_*` 拼装，见 `backend/app/config.py`）；测试/脚本可传 `ALEMBIC_DATABASE_URL`。

## 环境变量（`backend/app/config.py`）

| 变量 | 默认 | 说明 |
|---|---|---|
| `APP_ENV` / `APP_HOST` / `APP_PORT` / `APP_LOG_LEVEL` | `dev` / `0.0.0.0` / `8000` / `INFO` | 基础配置 |
| `DATABASE_URL` | 空 | `mysql+pymysql://...`；为空时由 `MYSQL_HOST/PORT/DATABASE/USER/PASSWORD` 拼装 |
| `REDIS_URL` | `redis://localhost:6379/0` | 限流/健康检查；非幂等真相源 |
| `FIXTURE_BASE_URL` | `http://localhost:8100` | fixture 服务基址 |
| `FIXTURE_ADMIN_TOKEN` | 空 | fixture 管理/审计接口用（当前切片未调用 admin 接口，compose 强制显式提供） |
| `FIXTURE_TIMEOUT_SECONDS` | `5` | FixtureClient 超时；`/healthz` 探测超时 2s |
| `APPROVAL_SIGNING_SECRET` | **空，必须显式配置** | HMAC 密钥，空/空白启动即失败（构造 `create_app`/导入 `backend.app.main` 抛 `RuntimeError`）；须与 fixture `FIXTURE_APPROVAL_SECRET` 同值 |
| `APPROVAL_TIMEOUT_SECONDS` | `600` | 审批窗口（秒）；`expires_at = int(now) + timeout` |
| `MAX_STEPS` / `MAX_TOKENS_PER_RUN` / `MAX_SECONDS_PER_RUN` | `30` / `80000` / `300` | M1 写入 `runs.budget_json`；M2a 作为 agent runtime 服务端预算上限 |
| `MAX_TOOL_CALLS_PER_RUN` | `60` | M2a runtime 单窗口工具调用上限（服务端上限） |
| `MAX_COST_CNY_PER_RUN` | `0` | M2a 成本估算上限；`0` 表示不启用成本上限（仍记录估算） |
| `DEEPSEEK_API_KEY` | 空 | 仅内存传给 `DeepSeekProvider`（`repr` 隐藏，不落盘/日志/审计/报告）；为空时 M1/应用仍可启动，runtime 真实调用结构化返回 `model_not_configured` |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | OpenAI 兼容 Chat Completions base URL（请求 `/chat/completions`） |
| `DEEPSEEK_MODEL` | `deepseek-flash` | 官方模型 ID；校验仅接受 `deepseek-flash`（拒绝 `deepseek-chat`/`deepseek-flask`） |
| `DEEPSEEK_THINKING` | `disabled` | 实测请求参数 `{"thinking":{"type":"disabled"}}`；`enabled` 时请求 `{"thinking":{"type":"enabled"}}` |
| `DEEPSEEK_TIMEOUT_SECONDS` / `DEEPSEEK_MAX_RETRIES` | `30` / `2` | 只读模型调用超时与有限重试次数（仅超时/连接/429/5xx；4xx 不重试） |
| `DEEPSEEK_INPUT_PRICE_CNY_PER_MILLION` / `DEEPSEEK_OUTPUT_PRICE_CNY_PER_MILLION` | `0` / `0` | 可配 token 单价；均为 0 时 `estimated_cost_cny=null`（不伪造成本） |
| `EMBEDDING_PROVIDER` | 代码默认 `fake`（`.env.example` 为 `siliconflow`） | `siliconflow`（主，`BAAI/bge-m3`）\| `dashscope`（备，`text-embedding-v4`）\| `fake`（离线 deterministic hash，仅测试/CI） |
| `SILICONFLOW_API_KEY` / `SILICONFLOW_BASE_URL` / `SILICONFLOW_EMBEDDING_MODEL` | 空 / `https://api.siliconflow.cn/v1` / `BAAI/bge-m3` | key `repr=False`，仅经 Settings/环境变量加载；httpx 直连 `/embeddings`（无 embedding SDK） |
| `DASHSCOPE_API_KEY` / `DASHSCOPE_BASE_URL` / `DASHSCOPE_EMBEDDING_MODEL` | 空 / `https://dashscope.aliyuncs.com/compatible-mode/v1` / `text-embedding-v4` | 备 provider；缺 key fail-loud 只报环境变量名 |
| `EMBEDDING_TIMEOUT_SECONDS` / `EMBEDDING_CACHE_MAX_ENTRIES` | `30` / `4096` | 远程 embedding 超时（>0）；缓存 LRU 条目上限（≥0，0=不缓存） |
| `CHROMA_MODE` / `CHROMA_HOST` / `CHROMA_PORT` / `CHROMA_PERSIST_DIR` | `persistent` / `localhost` / `8001` / `./data/chroma` | `persistent` 用 `PersistentClient`（关闭匿名遥测，`data/` gitignored）；`http` 用 `HttpClient(ssl=False)` 对接 compose `chroma`（profile `m4`） |
| `RAG_MIN_SCORE` | `0.25`（0..1） | M4b1 政策 QA 最低检索分；低于阈值确定性拒答 `no_relevant_policy` 不调用模型/不写 ledger；M4b2 可重标定默认值但不得改 `eval/gate.yaml` 阈值 |
| `EVAL_REPORTS_DIR` | `./data/eval-reports` | M5b `GET /api/eval/summary` 扫描的固定报告根（有限深度 `report.json`；缺失/损坏回退内置脱敏快照） |
| `ASYNC_RUN_MAX_WORKERS` / `SSE_POLL_INTERVAL_SECONDS` / `SSE_HEARTBEAT_INTERVAL_SECONDS` / `SSE_MAX_STREAM_SECONDS` | `2` / `0.5` / `15` / `120` | M5b 有界后台执行器线程数与 SSE 轮询/心跳/最大流时长（测试可注入短值） |
| `AUTOMATION_EVENT_SINK` / `AUTOMATION_EVENT_LOG` | `null` / `./data/automation/events.jsonl` | ADR 0004 事件出口：`null` 或 `jsonl`；写失败仅记录 warning，不影响业务 |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Redis 固定窗口长度 |
| `RATE_LIMIT_CREATE_RUN_MAX` / `RATE_LIMIT_APPROVAL_MAX` | `60` / `120` | 每个 demo 用户在窗口内的 `POST /api/runs` / 审批动作（approve+reject 合计）上限；M2a `POST /api/agent/runs`（scope `agent_run`）与 `/resume`（scope `agent_resume`）复用 `RATE_LIMIT_CREATE_RUN_MAX` |

`.env` 不入库；`.env.example` 只有本地占位符。`main.py` 模块级 `app = create_app()` 在缺少 `APPROVAL_SIGNING_SECRET` 时导入失败（fail-closed）；测试/嵌入请用 `backend.app.factory.create_app(settings, ...)`。

## Demo 会话与权限（MVP 无真实 auth/RBAC）

请求头 `X-Demo-User` 必须存在：
- `employee`（员工）：仅可 `POST /api/runs`；
- `manager`（主管）：仅可 `approve` / `reject`；
- `finance`（财务）：只读查询任意 run/approval。
- 缺失/空白 → `401 demo_user_required`；未知 → `401 unknown_demo_user`；角色不匹配 → `403 role_forbidden`。
- 审批人 `approver_id` 只取自会话（`manager`）；`approve`/`reject` 请求体中的 `approver_id` 被忽略，不信任请求体。
- `GET /api/runs`、`GET /api/runs/{id}`、`GET /api/approvals/{id}`、`GET /api/audit/verify` 需要任意已知 demo 用户；`GET /healthz` 无需身份。

## API

所有错误（除 `/healthz`）统一为 `{"error": {"error_type","message","retryable","suggested_fix", ...extra}}`；涉及 run 状态时额外带顶层 `"run"` 摘要。金额为两位小数字符串。认证审批 token 不出现在任何 API 响应/DB 列/日志里。

| 方法/路径 | 角色 | 说明 |
|---|---|---|
| `GET /healthz` | 无 | `{status,database,redis,fixture}`；仅当三者均为 `ok` 时 HTTP 200 `status=ok`；任一失败返回 HTTP 503 `status=degraded`（DB 失败也标 degraded 并给 `database=error`；不假装 ok）。Redis 仅限流/健康，限流在 Redis 不可用时 fail-open（日志 warning），正确性不依赖 Redis |
| `POST /api/runs` | employee | 请求 `task`、`merchant_id`、`sku`、`qty`（默认 1）、`shipping`/`invoice`（提供合理合成默认，可显式指定）。脚本化 Agent 调 fixture `POST /api/drafts`，落库 run/steps/approval（pending + 安全 `card_json`），审计 `run_created`/`draft_created`/`approval_requested`。返回 `run_id`、`task_state=awaiting_approval`、`run_status=paused`、`stop_reason=awaiting_approval`、`approval_id`、`approval_card`、`draft` 摘要、`approval` 摘要。fixture 4xx 透传结构化错误（run `failed` + `run_failed`）；fixture 不可达 `503 fixture_unavailable`（run `failed`） |
| `POST /api/approvals/{id}/approve` | manager | 检查 `pending` + 未过期 (`now >= expires_at` → `409 approval_expired`，不签发 token，审批默认拒绝：approval `rejected`/reason `approval_expired`、run `rejected`、审计 `approval_rejected`)；通过后生成 `jti`、签发 token（仅内存）、approval `approved`、run `awaiting_approval→executing`，Tool Gateway 调 fixture `POST /api/orders`，结果见下表。`approved` 重放：run `awaiting_payment`/`completed` → 200 `replayed=true` + 当前 order；run `executing`/`unknown`/`reconciling` → 走下方“approved 重放安全恢复”；`failed` → `409 approval_failed`（含 run 摘要，不返回 200）；`rejected` → `409 approval_already_decided`；`stale` → `409 approval_stale` |
| `POST /api/approvals/{id}/reject` | manager | 可选 `{"reason": "..."}`；pending → approval `rejected`、`approver_id=manager`、run `rejected`、审计 `approval_rejected`，**不签发 token、不调 fixture**；返回 `run_id/task_state/rejected/run_status=failed/stop_reason=approval_rejected/approval_decision/reason/replayed`。重复 reject（已 `rejected`）→ HTTP 200 `replayed=true`，不重复审计；已 `approved` → `409 approval_already_decided`；`stale` → `409 approval_stale`；`failed` → `409 approval_failed` |
| `GET /api/runs/{run_id}` | 任意 demo 用户 | 返回 `run`（含 `budget`/`draft`/`order` 摘要）、`steps`、`approval` 摘要（含 `jti`，无 token 明文）、`approval_card`（无 approval 时 null）、`order` 摘要；不存在 `404 run_not_found`。若最新 approval 为 pending 且 `now >= expires_at`，先原子懒落定为 `rejected`/`approval_expired`（run `rejected`、step/audit、恢复 graph；重复 GET 幂等）再返回 |
| `GET /api/runs` | 任意 demo 用户 | 可选 `limit`（1–200，默认 50），返回 `{"items": [...], "count": N}` |
| `GET /api/approvals/{id}` | 任意 demo 用户 | 返回 `{"approval": 摘要, "approval_card": 卡片, "run": 摘要}`；不存在 `404 approval_not_found`。pending 过期时同上懒落定拒绝并恢复 graph |
| `GET /api/audit/verify` | 任意 demo 用户 | 内部 `verify_audit_chain()` 结果：`{"valid": true, "count": N}` 或 `{"valid": false, "count": N, "broken_at": id, "reason": "..."}` |
| `POST /api/runs/{run_id}/reconfirm` | employee | 仅当 run 最新 approval 为 `stale` 且 `task_state=awaiting_user_confirmation`（quote revalidation failed 语义）时允许；否则 `409 run_state_conflict`（结构化 + run 摘要）。run 行锁串行：调 fixture `POST /api/drafts/{old_draft_id}/reconfirm` 生成新 draft（新 `draft_id`/`idempotency_key`/`payload_hash`/当前价格/`quote_version=1`），保留旧 `stale` approval，创建新 pending approval + 新 `expires_at` + 新卡片，状态回 `awaiting_approval`，审计/step `draft_reconfirmed` + `approval_requested`，runtime graph 恢复并重新挂起在新 approval gate。返回 `run_id/task_state=awaiting_approval/run_status/stop_reason/approval_id/approval_card/draft/approval`；fixture 不可用 503、fixture 4xx 409、5xx 502，不产生伪状态；graph 恢复失败不破坏 DB 状态且新 approval 仍可审批 |
| `POST /api/agent/runs` | employee | M2a/M3a runtime：请求 `{task, shipping?, invoice?, budget?}`；`budget` 可覆盖 `max_steps/max_tokens/max_tool_calls/max_seconds/max_cost_cny` 且只能**下调**（超服务端上限 `422 budget_exceeds_limit`）。同步执行图至 `awaiting_approval` / `paused_budget` / `failed`（图执行结果统一 HTTP 200，失败为 `task_state=failed` + 结构化 `error`，不包装 completed）；到 `awaiting_approval` 后 graph 在 `approval_gate` 节点通过 LangGraph `interrupt()` 挂起（checkpoint 反映 pending interrupt）。响应含 `run_id/task_state/run_status/stop_reason/policy_version/approval_id/approval_card/recommendation/draft/usage/window_usage/budget/steps/error/policy_decision/resume_count`；无审批 token 明文。run 可用 `GET /api/runs/{id}` 查询 |
| `POST /api/agent/runs/{run_id}/resume` | employee | M2a 恢复：仅 `paused_budget` 可恢复；另有崩溃安全重试：仅当 `task_state=planning` 且 `result_json.resume_pending=true`、checkpoint 存在且尚无 draft/approval（`draft_created!=true`、无 Approval 行）时允许重新进入（否则 `409 run_state_conflict`/`checkpoint_not_found` 结构化错误）。可选 `{budget?}` 新预算窗口（默认服务端上限，只能 ≤ 上限）。从 MySQL 官方 checkpointer 加载 `thread_id=run_id` 最新 checkpoint，`paused_budget → planning`（重试路径保持 planning 不重复状态迁移），**先创建新 BrowserContext 重新 observe** 再继续；累计 `usage` 保留，`window_usage` 重置；行锁内持久化 `resume_pending=true` 后才调用图，正常完成清理该标记；重试更新预算/窗口/step/audit（`resume_retry=true`）后再次执行，不重复创建 draft/approval；写 `run_resumed` 审计/resume step。挂起在 `approval_gate`（`awaiting_approval`）的 run 不能走 budget resume（保持 409）。M4b1：响应顶层新增 `policy_citations`；plan 经 gateway `fast` 调用并写 ledger；每次 plan 最多 1 次 gateway 尝试保留 LangGraph recover 语义 |
| `POST /api/rag/policy/query` | 任意有效 demo 用户（`get_demo_user`） | M4b1 政策 QA：请求 `{"question": 1..1000 非纯空白, "top_k": 1..20 默认 5}`；限流 scope `policy_query`（复用 `RATE_LIMIT_CREATE_RUN_MAX`）。lazy 入库/校验 collection 兼容（不匹配 503 `policy_rag_collection_mismatch` + rebuild `suggested_fix` 不自动重建）；低分 `<RAG_MIN_SCORE` 确定性拒答不调模型/不写 ledger；否则 gateway `fast` + `purpose=policy_rag_answer` + `run_id=null`/`request_id` 写 ledger。200 返回安全 `request_id/question/answerable/abstained/abstention_reason/answer/citations(Citation+excerpt≤300)/policy_version/corpus_version/embedding/model/retrieval`；模型拒答 `model_abstained`，非法/空/未知引用整条 fail-closed `invalid_model_citations`；模型 JSON 畸形/缺字段 502 `policy_rag_model_output_invalid`；模型调用失败 502 `policy_rag_model_error`；RAG/embedding/存储不可用 503 `policy_rag_unavailable`；校验 422；响应/错误无 key/上游原始体/完整 PII |
| `POST /api/agent/runs/async` | employee | M5b 异步启动：校验/限流与同步端点一致；同步建 Run 行（planning/running）与 `run_created` 审计/`run.started` 事件后立即 HTTP 202，返回 `{run_id, task_state:"planning", run_status:"running", stop_reason:null, events_url:"/api/runs/{run_id}/events", created_at}`；后台有界执行器跑同一 runtime 图（共享构造/异常处理），成功/失败/暂停/审批后 DB 状态与同步路径一致；后台异常安全落 failed；提交失败 503 `run_dispatch_failed` 且 run 落 failed |
| `GET /api/runs/{run_id}/events` | 任意有效 demo 用户 | M5b SSE（只读）：`Content-Type: text/event-stream; charset=utf-8`、`Cache-Control: no-cache, no-transform`、`X-Accel-Buffering: no`；可选 `Last-Event-ID` 非负整数（非法 400 `invalid_last_event_id`；run 不存在流前 404 `run_not_found`）。事件 `id` = 持久化 `steps.step_no`（无 step 为 0），重连跳过 `step_no<=last` 后重放新 `step` + 当前 `snapshot`；稳定/暂停态发送 `done` 并关闭；运行中轮询新步骤/状态指纹变化重发 snapshot；心跳 `: keep-alive`；最大流时长 120s 优雅关闭；快照/步骤白名单净化不含 jti/token/key/完整 PII/prompt/raw |
| `GET /api/eval/summary` | 任意有效 demo 用户 | M5b/M5c/M6a 评测摘要：`schema_version:"eval-summary-1.0"`、`source/source_label/ci/real/rag/scenarios/rag_cases` 安全白名单；读取 `Settings.eval_reports_dir` 下最新有效本地报告（`schema_version=1.0` 或 `1.1` ci/real 与 `rag-eval-1.0`；按 `generated_at`/回退 mtime；损坏/超大/缺字段跳过不 500；不返绝对路径），任一节缺失回退 `backend/app/eval_summary_snapshot.json` 脱敏示例快照（M6a CI 30 场景 + Real acceptance 2/2 + RAG 13 题；来源标签“内置示例快照（已验证结果摘要，本地暂无评测报告）”）；`Cache-Control: no-store`；不 import `eval`/`fixture`；无 DB 写/模型/网络 |

### approve 调 fixture 的结果处理

| fixture 结果 | backend 行为 | HTTP / 错误 |
|---|---|---|
| `200` 创建订单 | 写 `order_submitted` 审计/step → 调只读 `GET /api/orders/{id}` 验证订单存在、`idempotency_key`/`payload_hash` 匹配、`status=awaiting_payment` → `executing→awaiting_payment`、`stop_reason=awaiting_payment`、记录订单摘要、审计 `order_verified`、step `verify_order` | 200 run 摘要（`task_state=awaiting_payment`, `run_status=paused`, `order`, `replayed=false`） |
| `409 price_changed` / `409 quote_version_mismatch` | approval → `stale`（`reason=error_type`，保留 `jti` 记录）；`executing→awaiting_user_confirmation`（`quote_revalidation_failed=True`）；不创建订单；审计 `price_changed` / `quote_version_mismatch`；step `submit_order error` + `await_user_reconfirmation` | `409`，`error.error_type=price_changed|quote_version_mismatch`（含 `current_quote_version`/`current_expected_total`、`approval_decision=stale`），顶层 `run`：`awaiting_user_confirmation`/`paused`/`stop_reason=<error_type>` |
| `403/409` token/幂等类（如 `invalid_approval_token`、`approval_token_expired`、`approval_token_used`、`idempotency_conflict`）及其他 4xx/5xx | 不创建订单；approval → `failed`（`reason=error_type`，保留 `jti`/`approver_id`/`decided_at`）；`executing→failed`；审计 `run_failed`；step `submit_order error` | 透传 4xx 状态码（5xx 映射 502），`error_type` 同 fixture，顶层 `run` failed，`error.approval_decision="failed"` |
| `504 submit_timeout_after_commit` | **本请求不重提**；step `submit_order unknown` + 审计 `order_submit_unknown` → `executing→unknown→reconciling`（step `start_reconcile`）→ 只读 `GET /api/orders?idempotency_key=...`：查到且匹配 → `reconciling→awaiting_payment`，审计 `order_reconciled`，step `reconcile_order ok`，返回 200 run 摘要；`404 order_not_found` → `reconciling→failed`、approval → `failed`，审计 `run_failed`，step `not_found`，返回 `502 order_not_found_after_timeout`（`manual_intervention_required=true`，不自动重提）；查询时 fixture 不可达 → 保持 `reconciling`，step/审计 `reconcile_failed`，返回 `503 fixture_unavailable`（可再次 approve 做只读恢复，不提交） | 如上 |
| 传输超时/连接断开 | 与 504 同样按 `unknown→reconciling` 只读对账（提交是否落库未知，按最保守语义）；查到 → `awaiting_payment`；未查到 → failed + approval `failed`；对账不可达 → 保持 `reconciling` + `503 fixture_unavailable`。**任何单次请求路径只调用一次 `POST /api/orders`** | 如上 |
| `200` 后验证 `GET /api/orders/{id}` 传输失败 | 不伪造成功：`executing→unknown`（`stop_reason=verification_pending`）；若从 `reconciling`/`unknown` 重放提交则保持当前状态；step/审计 `order_verify_deferred`（每 run 一次） | `503 fixture_unavailable`，`task_state` 保持 `unknown`/`reconciling`；可再次 approve 走恢复对账，不重提 |
| `200` 后验证 404/字段不匹配 | `executing→failed`、approval → `failed`，审计 `run_failed` | `502 order_verification_failed`，`task_state=failed`，`error.approval_decision="failed"` |

`approval.decision` 取值：`pending`（待审批）、`approved`（人类已批准且执行结果待定/成功）、`rejected`（拒绝/过期默认拒绝）、`stale`（报价变化，需重新确认）、`failed`（执行失败：fixture 4xx/5xx 提交失败、验证失败/不匹配、对账 404、对账不匹配、重放对账确认无单但审批已过期等）。`failed` 保留 `jti`/`approver_id`/`decided_at` 并把失败原因写入 `reason`；对 `failed` 再次 approve 返回 `409 approval_failed`（含 `decision=failed`、`reason`、顶层 `run` 摘要），不返回 200 `replayed=true`。

### approved 重放安全恢复（防崩溃丢失 token）

进程若在 fixture 调用前/期间崩溃或抛未预期异常，`approval.decision=approved`、run `executing`（或 `unknown`/`reconciling`）、token 已丢失；再次 `POST /api/approvals/{id}/approve` 不会直接返回 `replayed=true` 卡死，而是：

1. 先只读对账 `GET /api/orders?idempotency_key=...`（**不直接重复提交**）。
2. 查到且 `idempotency_key`/`payload_hash`/`status=awaiting_payment` 匹配：按状态机迁移（`executing→awaiting_payment`；`unknown→reconciling→awaiting_payment`；`reconciling→awaiting_payment`），写 `order_reconciled` 审计 + `reconcile_order ok` step，更新 order 摘要，返回 200 `replayed=true` + order（不重复下单）。
3. 对账 404（确认无单）：若 `now < expires_at` 且存储的 `jti`/`approver_id` 完整，用**同一 `jti`/`run_id`/payload/`exp`** 重新签发 token（claims 确定性一致），调用 fixture `POST /api/orders` 一次（同 `idempotency_key`，fixture 原子幂等兜底），随后按正常结果处理：200→验证→`awaiting_payment`；409 price/quote→`stale`+`awaiting_user_confirmation`；504/transport→`unknown→reconcile`（若已在 `reconciling` 则保持该状态并对账）。若审批已过期 → 不提交，run `failed` + approval `failed`，返回 `409 approval_expired`（`manual_intervention_required=true`）。`jti/approver_id` 缺失等损坏状态 → run/approval `failed` + `409 approval_failed`。
4. 对账时 fixture 不可达或返回非 404 错误：保持当前状态（`executing`/`unknown`/`reconciling` 不变），记录 `reconcile_failed` 审计/step，返回 `503 fixture_unavailable`，**不提交**。
5. `approved` 且 run `awaiting_payment`/`completed`：直接 200 `replayed=true` + order。

幂等/并发：重复 reject 已 `rejected` 返回 200 `replayed=true`；没有重复 approve 的重复审计/重复订单——`_handle_submit_success` 对每个 run 只写一次 `order_submitted`，终态迁移在行锁内幂等（已是 `awaiting_payment`/`completed` 时直接返回当前 order）。并发 approve 由 MySQL `SELECT ... FOR UPDATE` 锁 approval 行串行化：首个请求标记 `approved`+`executing` 后调 fixture；落败方若看到 `approved`+`executing/unknown/reconciling` 走上述只读对账/同 key 恢复（fixture 幂等兜底 + 状态机幂等），双方最终返回 200 `awaiting_payment` + 同一 order，不会 500 或卡在 `executing`；fixture 只产生 1 单。

其他错误码：`validation_error`(422)、`rate_limited`(429，`retry_after_seconds`)、`http_error`(404/405 等)、`approval_failed`(409，`decision=failed`)、`approval_stale`(409)、`approval_already_decided`(409)、`approval_state_inconsistent`(409)、`run_state_conflict`(409)、`approval_state_corrupt`/`internal_error`(500)、`approval_token_missing`(500)。`demo_user_required`/`unknown_demo_user`(401)、`role_forbidden`(403)、`approval_not_found`/`run_not_found`(404)。

## 状态机（`backend/agent/state_machine.py`）

`TaskState`：`planning, awaiting_user_confirmation, awaiting_approval, executing, unknown, reconciling, awaiting_payment, completed, rejected, failed, paused_budget, cancelled`。`RunStatus`：`running, paused, completed, failed, cancelled`。

| TaskState | RunStatus | 允许的下一步（ADR 0003 + 下方说明） |
|---|---|---|
| `planning` | `running` | `awaiting_user_confirmation` / `failed` / `paused_budget` |
| `awaiting_user_confirmation` | `paused` | `awaiting_approval` / `cancelled` / `failed` |
| `awaiting_approval` | `paused` | `executing`（仅 `approval_granted=True`） / `rejected` / `cancelled` |
| `executing` | `running` | `unknown` / `awaiting_payment` / `completed`（仅 `external_confirmed=True`） / `failed` / `awaiting_user_confirmation`（仅 `quote_revalidation_failed=True`，见说明） |
| `unknown` | `paused` | `reconciling`（**禁止**直接回 `executing`） |
| `reconciling` | `running` | `awaiting_payment` / `completed`（仅 `external_confirmed=True`） / `failed` / `awaiting_user_confirmation`（仅 `quote_revalidation_failed=True`，见说明） |
| `awaiting_payment` | `paused` | `completed`（仅 `external_confirmed=True` 外部确认/验证） |
| `completed` / `failed` / `cancelled` | `completed` / `failed` / `cancelled` | 终态，无迁移 |
| `rejected` | `failed` | `planning`（ADR 例外，手工显式发起；脚本化流程不自动替代） / `cancelled` |
| `paused_budget` | `paused` | `planning` / `awaiting_approval` / `reconciling` |

- 非法迁移抛结构化 `InvalidStateTransition`（`error_type=invalid_state_transition`, `code`, `from_state`, `to_state`, `message`），路由层兜底为 HTTP 500 结构化错误。
- **与 ADR 0003 表格的偏差说明**：ADR 0003 的 `executing` 允许下一步未列出 `awaiting_user_confirmation`，但 `docs/design/security-contract.md` §3/§8 要求审批后价格/报价变化时“回到 `awaiting_user_confirmation`/待审批”，任务卡 §3.5 也指定 `awaiting_user_confirmation`。因此允许 `executing → awaiting_user_confirmation` 且额外要求 `quote_revalidation_failed=True`（仅 `price_changed`/`quote_version_mismatch` 路径使用）；`approved` 重放在 `reconciling` 状态同 key 重提后若遇涨价/版本变化，同理允许 `reconciling → awaiting_user_confirmation` 且要求 `quote_revalidation_failed=True`。其余 ADR 硬不变量（`unknown` 不可直接回 `executing`、`rejected` 不可到 `awaiting_payment`/`completed`、`awaiting_approval→executing` 仅审批通过、`awaiting_payment→completed` 仅外部确认、终态不可迁移）全部保留并测试。
- 脚本化 Agent 的所有状态变化都经 `validate_transition`；拒绝/涨价/超时路径不直接写字段绕过。

## Redis 限流（Finding 2 修复：原子 Lua）

`backend/app/redis_client.py` 的 `RedisRateLimiter.hit()` 通过单个 Redis Lua 脚本原子执行 `INCR` + 确保 TTL（`count == 1` 或 `TTL < 0` 时 `EXPIRE key window`）并返回 `(count, ttl)`，避免 `INCR` 成功后 `EXPIRE` 失败/进程崩溃留下永不过期的限流键。`RateLimitResult` 语义、Redis 不可用 fail-open（warning 日志、`degraded=true`）与 `ping/close` 保持不变；`/healthz` 仍报告 Redis 状态。限流仍不是安全边界（幂等/审批/条件提交由 MySQL + fixture 强制）。

- 单测：`tests/backend/test_settings_client.py` 用建模 Lua 交互的 fake 覆盖 TTL 设置、已有键缺 TTL 时补设、TTL 不重置与 fail-open。
- 真实 Redis 集成：`tests/backend/test_mysql_integration.py` 校验 `0 < ttl <= window`、缺 TTL 键被修复以及真实 `/api/runs` 限流 429。

## 审批 token（与 fixture 完全兼容）

- 格式：`base64url(canonical_json(claims)) + "." + base64url(hmac_sha256(secret, payload_b64))`，两段无 padding；签名输入是 payload 段 ASCII 字符串（不是原始 JSON）；`secret = APPROVAL_SIGNING_SECRET = fixture FIXTURE_APPROVAL_SECRET`。
- claims：`jti`（`jti_<uuid>` 一次性）、`run_id`、`action="submit_order"`、`payload_hash`、`quote_version`、`amount`（两位小数字符串如 `"3499.00"`）、`approver_id`（来自会话）、`exp`（unix 秒）与 `expires_at`（与 `exp` 同值，兼容安全契约措辞）。
- 审批通过时生成 `jti`/token 并写入 `approvals.jti`/`decision=approved`/`decided_at`/`approver_id`；**token 原文不落库、不写审计、不返回、不写日志**。fixture 服务端复核签名/绑定/一次性（`fixture_used_tokens`）。
- 与 fixture `fixture.security.verify_token` 的兼容性由单元测试（直接契约验证）和真实 fixture 端到端集成测试（`FIXTURE_DEV_MODE=false`）共同覆盖。

## 审计 hash chain（`backend/app/audit.py`）

- 表 `audit_events`：`id, run_id, event_type, actor, payload_hash, details_json, prev_hash, hash, created_at`；`audit_lock(id=1)` 为 MySQL 串行锁行（迁移插入）。
- `hash = sha256(prev_hash + canonical_json(payload))`，`payload = {created_at, run_id, event_type, actor, payload_hash, details}`（不含自增 id）；首行 `prev_hash="0"*64`（`GENESIS_HASH`）。
- MySQL 写入在事务内 `SELECT ... FOR UPDATE` 锁 `audit_lock(id=1)` 并对最后一条审计做锁定读（current read，避免 REPEATABLE READ 旧快照）；SQLite 单测走进程内写锁。与状态变更/审批同事务提交，并发审计链不断裂。
- 事件：`run_created`、`draft_created`、`approval_requested`、`approval_approved`、`approval_rejected`、`order_submitted`、`order_verified`、`order_reconciled`、`price_changed`、`quote_version_mismatch`、`order_submit_unknown`、`reconcile_failed`、`order_verify_deferred`、`run_failed`。fixture 审计仍为订单事实权威源；两边通过 `run_id`/`approval_id`/`idempotency_key`/`order_id`/`quote_version` 关联。
- 不记录 token 原文/密钥/完整 PII：`shipping`/`invoice` 使用 `backend/agent/redaction.py`（姓名/电话打码、地址/税号 `sha256:` 截断哈希，输出与 fixture 一致）；`append_audit` 拒绝 details 中出现 `approval_token`/`secret`/`password`/`authorization` 等键名（预算的 `max_tokens_per_run` 白名单除外）。`runs.result_json` 仅存脱敏草稿/订单摘要，不存原始 shipping/invoice。
- `verify_audit_chain(session)` / `GET /api/audit/verify` 校验 `prev_hash` 与重算 `hash`；篡改字段/删除中间行可检测（截断尾部不在威胁模型内；不防 DB root）。

## 数据库与迁移

表（Alembic 初始迁移 `backend/migrations/versions/0001_initial_schema.py`，MySQL 8.4 InnoDB utf8mb4）：
- `runs`：`run_id` PK、`task`、`task_state`、`run_status`、`stop_reason`、`policy_version`、`seed_version`、`budget_json`、`result_json`、`created_at`、`updated_at`；
- `steps`：`step_id` PK、`run_id`、`step_no`、`node`、`action`、`status`、`payload_json`、`duration_ms`、`created_at`；`UNIQUE(run_id, step_no)`；
- `approvals`：`approval_id` PK、`run_id`、`action`、`payload_hash`、`quote_version`、`amount_cents`、`approver_id`、`decision`（`pending`/`approved`/`rejected`/`stale`/`failed`，列 `String(16)` 无需迁移）、`jti`、`reason`、`card_json`（M3a 安全审批卡快照，无 token/完整 PII）、`jti_consumed_at`（M3a 本地消费标记，与订单确认/对账同事务落库；fixture `used_tokens` 仍为一次性权威源）、`expires_at`（unix 秒 `BIGINT`，用于过期判断与 token `exp` 对齐）、`decided_at`、`created_at`；无 token 列；
- `audit_events`、`audit_lock`（`id=1` 行由迁移插入）。
- M4a 迁移 `0003_rag_metadata`（`down_revision="0002_approval_card"`）新增 RAG 元数据表（向量仍在 Chroma）：`documents`（`id`、`collection`、`source_id`、`title`、`version`、`status`、`effective_date`、`effective_to`、`corpus_version`、`content_sha256`、`embedding_provider`、`embedding_model`、`embedding_dimension`、`created_at`、`updated_at`；唯一 `(collection, source_id)`，索引 `collection`）；`chunks`（`id`、`collection`、`chunk_id`、`source_id`、`version`、`chunk_index`、`text_sha256`、`char_count`、`created_at`；唯一 `(collection, chunk_id)`，复合索引 `(collection, source_id)`）。`RagMetadataStore` 事务性幂等替换，不触碰运行时/审计表；`0003` 支持全新库与已有 0002 库升级/降级（保数据）。
- M4b1 迁移 `0004_usage_ledger`（`down_revision="0003_rag_metadata"`）新增 `llm_usage_ledger`：`id` 自增 PK、`call_id` 唯一（`uq_llm_usage_ledger_call_id`）、`run_id`（nullable，索引）、`request_id`（nullable，索引）、`actor`、`tier`、`purpose`、`provider`、`requested_model`、`requested_thinking`、`response_model`（nullable）、`thinking`（nullable）、`status`（`ok/error/budget_denied`）、`error_type`（nullable）、`retryable`、`attempts`、`retries`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`estimated_cost_cny`（nullable `NUMERIC(18,8)`，不伪造）、`latency_ms`、`created_at`（ISO UTC）、`read_only`；只存安全元数据，不存 prompt/response/原始错误体/key/PII；支持全新库/已有 0003 库升级与降级，不触碰其他表。
- 时间字段统一 ISO-8601 UTC 字符串（`String(40)`）；金额列用 cents 整数，API/token 用两位小数字符串。

## 测试

```bash
# 静态检查 + 单元（无 MySQL/Redis 必需）
uv run ruff check backend/ fixture/ eval/ tests/
uv run mypy backend/ fixture/ eval/ tests/
uv run pytest -m "not mysql" -q

# MySQL 8.4 集成（+ 真实 Redis；会 drop/create 测试表，勿指向开发库）
TEST_DATABASE_URL="mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_test?charset=utf8mb4" \
TEST_REDIS_URL="redis://127.0.0.1:6379/0" \
uv run pytest -m mysql -q

# Eval CI 集成（30 条；真实 MySQL/Redis + 真实 fixture 应用 + hash embedding；详见 eval/README.md）
uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m5c-main-ci

# RAG QA 基线 CI（完全离线；临时 Chroma/SQLite + hash embedding + 离线回答器）
uv run python -m eval.run_rag_eval --mode ci --report-dir data/eval-reports/m5c-rag-ci

# 真实浏览器端到端验收（离线无 key：临时 SQLite 后端/fixture + 临时 Chroma + Vite + Chromium）
uv run python scripts/check_frontend_e2e.py

# secret scan
uv run detect-secrets-hook --baseline .secrets.baseline $(git ls-files)
```

- `tests/backend/test_api_unit.py` 用 SQLite + `FakeFixtureClient`（测试侧用 `fixture.security.verify_token` 校验 backend token）+ `InMemoryRateLimiter` 覆盖 happy/reject/price_changed/timeout reconcile/timeout not found/transport unreachable/duplicate approve/expired/roles/rate limit/healthz/无 PII 与 token 落库；并覆盖 Finding 1：fixture 调 `create_order` 抛未预期异常（提交前崩溃 → 对账 404 → 同 jti 重签提交成功且只有 1 单/无重复审计；提交后崩溃 → 对账查到订单 → `order_reconciled`+`replayed=true`；崩溃后重提遇 price_changed→`stale`；崩溃后审批过期→failed+`409 approval_expired` 不提交；恢复对账不可达→保持状态+503）、fixture 4xx 失败→approval `failed` 且再次 approve 返回 `409 approval_failed`。
- `tests/backend/test_mysql_integration.py`（`@pytest.mark.mysql`）用真实 MySQL 8.4（`TEST_DATABASE_URL`，独立测试库）+ 真实 fixture 应用（默认隔离临时 SQLite；可设 `TEST_FIXTURE_DATABASE_URL` 用独立 MySQL schema，避免与 backend 共用 schema）+ 真实 Redis（`TEST_REDIS_URL` 可选；未设置时用 in-memory limiter）。覆盖 Alembic 迁移/表结构、happy/reject/price_changed chaos/submit_timeout_after_commit 对账/提交前崩溃后重放恢复（同 jti 重签被真实 fixture 接受、1 单、无重复审计）/重复与并发 approve（两请求均返回 200 `awaiting_payment`+同一订单；fixture 1 单；`approval_approved` 1 次；`order_submitted<=1`；`order_verified+order_reconciled==1`）/角色错误/过期/审计链/PII/token 扫描、真实 Redis 限流与 `/healthz`。fixture 测试仍使用 `TEST_DATABASE_URL` 的 `fixture_*` 表（与 backend 表按顺序运行、互不 drop）；backend e2e 的 fixture 实例运行在隔离 DB/文件，不共享 backend schema。

## M2a Agent Runtime 核心

### Graph 与状态机

- `backend/agent/runtime.py` 用 LangGraph `StateGraph` 定义 7 个节点：`observe → plan → validate → act → verify → recover → finish`，条件边绑定 `max_steps`/恢复次数（`MAX_RECOVERY_ATTEMPTS=2`），无无限循环。
- `observe`：每次执行（含 resume）通过 `PlaywrightBrowserSessionFactory` 创建全新独立 `BrowserContext`，用真实 `browser_observe` + `browser_extract` 工具观察 `/{northshop,starmall}?q=手机`，产出带 `source_url/observed_at/snapshot_id/untrusted` 的候选报价与 `observation_hash`；页面不可达/解析失败进入 recover，不伪造候选；观察结束后始终关闭 context。
- `plan`：调用 `ModelProvider`（默认 DeepSeek，或注入 `ScriptedModelProvider`），prompt 将页面/商品/工具内容标记为 `UNTRUSTED DATA` 并要求严格 JSON 提案 `merchant_id/sku/qty/rationale`；不发送 shipping/invoice PII、不发送密钥/审批 token；工具列表过滤 `submit_order`（`tool_choice="none"` + `response_format={"type":"json_object"}`）；记录模型名/thinking/延迟/重试/usage 到 step 与 run usage。
- `validate`：确定性 `PolicyEngine.validate_proposal` 复核提案与观测报价；拒绝原因写 step/审计 `policy_rejected`，带反馈进入 recover 重规划（受恢复次数/预算约束）。
- `act`：仅在提案通过 policy 后调用 `LocalToolSource` 的 `create_draft`（`POST /api/drafts`），随后持久化 run/draft/pending Approval（`action=submit_order`、`payload_hash/quote_version/amount_cents/expires_at`）与 `draft_created`/`approval_requested` 审计/step；状态机 `planning → awaiting_user_confirmation`（M2 headless 自动确认，无交互确认端点；文档明确此语义）。
- `verify`：只读调用 `get_draft`（`GET /api/drafts/{id}`）校验 `draft_id/idempotency_key/payload_hash/quote_version/expected_total` 与落库快照/审批一致；不一致进入 recover/failed，且**不进入 `awaiting_approval`**，pending approval 在失败时标记 `failed`（manager approve/reject 返回 `409 approval_failed`）；一致后由 `finish` 自动完成 `awaiting_user_confirmation → awaiting_approval`。
- `recover`：有限恢复模型错误/结构化解析失败/浏览器或工具临时错误/策略拒绝重规划/草稿校验失败；超出上限或致命错误（缺 key/鉴权/参数错误）→ `failed`；预算耗尽 → `paused_budget`（安全点、无草稿/审批/订单），创建草稿后不再因预算暂停。
- `finish`：写最终 step/审计/usage/stop_reason；`awaiting_approval` 返回 `approval_id`，不包装 `completed`、不执行订单提交。运行产生的 pending approval 完全复用 M1 `POST /api/approvals/{id}/approve|reject`（一次性 token/提交/验证/对账/审计不变）。

### 预算与 usage

- 每窗口限制：`max_steps`（graph 节点/动作）、`max_tool_calls`（每次 ToolExecutor 调用前检查）、`max_tokens`（provider usage 累计达到/超过后下一安全点暂停）、`max_seconds`（单调时钟，含模型/浏览器/工具耗时）、`max_cost_cny`（`0` 关闭；启用后按估算成本检查）。
- 请求 `budget` 只能下调服务端 `Settings` 上限；`act` 前为 `act+verify+finish` 预留步数/工具调用，保证不会创建草稿/审批后再暂停；超限落 `task_state=paused_budget`、`run_status=paused`、`stop_reason=budget_exhausted`、`budget_pause_reason` 并在安全点写 checkpoint。
- `usage` 为跨 resume 累计值，`window_usage` 为当前预算窗口值；resume 保留累计 usage、重置窗口 usage 与窗口单调时钟起点。`estimated_cost_cny` 仅在配置了 token 单价时计算，否则为 `null`（不伪造）。`MAX_COST_CNY_PER_RUN=0` 默认不启用成本上限。

### Checkpoint 与 Resume

- 生产/MySQL 路径使用官方 `langgraph-checkpoint-mysql` 的同步 `PyMySQLSaver`（包未安装 `aiomysql`，故采用官方同步 saver 以匹配同步 FastAPI/测试）；`create_app` 启动时对同库不同表执行幂等 `.setup()`（`checkpoint_migrations/checkpoints/checkpoint_blobs/checkpoint_writes`），每步 `durability="sync"` 持久化，`thread_id=run_id`。
- SQLite 单测使用 `InMemorySaver`（仅纯单元测试），不用于 MySQL 集成/生产路径；跨 app 实例 resume 通过 MySQL checkpoint 验证。
- Checkpoint state 包含恢复所需的预算累计、提案、观测/来源摘要、拒绝原因、draft/approval 幂等标志与运行输入 `shipping/invoice`。**PII 说明**：MVP/demo/fixture 数据均为合成演示数据；checkpoint 表可能包含合成收货/发票输入，未写入 steps/audit/日志/事件/报告；生产使用必须加密/最小化并制定保留策略。Checkpoint 不写审批 token/API key。
- 幂等：`act` 在调用 `create_draft` 前检查已有 Approval/草稿标志；resume 时复用已有草稿/审批，不重复创建 fixture draft 或 approvals 行。
- 崩溃安全 resume：进入 resume 行锁事务写 `result_json["resume_pending"]=true`（与 `paused_budget → planning` 同事务 commit），之后才调用 `invoke_resume`；正常完成由 `finalize_awaiting_approval`/`finalize_failed`/`mark_paused_budget`（及成功返回后的兜底清理）移除该标记。若进程在 DB 切换后、图执行前/期间遇到 `BaseException`（`SystemExit`/`KeyboardInterrupt`/kill）崩溃，DB 保留 `planning + resume_pending + 无 draft/approval` 与旧 checkpoint；再次 resume 命中 pending 重试路径：不重复状态迁移，更新预算/窗口/step/audit 后重新 `invoke_resume`（重新 observe、不重复 draft/approval）；`planning` 无 pending 标记仍 409；pending 但已有 draft/approval 返回 `409 run_state_conflict`（`reason=resume_pending_side_effects`）拒绝重复创建。

### 确定性 PolicyEngine v1

- 规则文件：`backend/agent/policies/policy_v1.json`（与 `fixture/data/policy_v1.json` 完全一致，由单测对比）：`budget_limit_cny=4000.00`、`brand_whitelist=[Aurora,Nova,Lumen,Kestrel]`、`warranty_min_months=12`、`max_quantity_per_order=1`、`default_quantity=1`、`approval_required_for_all_irreversible=true`、`approval_threshold_cny=0.00`；`policy_version=v1` 写入 run。
- `evaluate_offer` 使用 `Decimal`/两位小数字符串比较（无 float 比价），检查预算/品牌白名单/保修/库存/数量；seed v1 合规集合 `NS-A1`、`NS-L5`、`SM-L7`，拒绝 `NS-F8`（缺货）/超预算/非白名单/短保修/qty!=1。
- `validate_proposal` 要求提案匹配观测候选且通过 `evaluate_offer`；`validate_tool_call` 拒绝未知工具与越权 URL（exact origin 白名单，拒绝 `file:/data:/javascript:`/未知域名/带凭据 URL），`reversible_write`（`create_draft`）需运行时已通过策略校验，`irreversible_write`（`submit_order`）在 agent/runtime 阶段一律拒绝（仅审批后 Tool Gateway 路径可执行；M1 `service.approve` 仍直接走 fixture 提交）。LLM 工具列表不暴露 `submit_order`；`submit_order` 本地 handler 也只返回 `approval_required` 不调 fixture。
- 副作用元数据：`reversibility: read_only|reversible_write|irreversible_write` × `idempotent`，`PolicyEngine.side_effect_policy` 映射契约 §8.1 审批/重试策略；`submit_order` 标记 `irreversible_write` + `approval_required=True`，不自动重试。

### 工具、注册表与真实 Playwright 浏览器边界

- `backend/integrations/tools.py`：`ToolSpec`（name/description/input_schema/reversibility/idempotent/source/transport/permissions/approval_required）、`ToolResult`（ok/data/error）、`ToolSource` Protocol、`ToolRegistry`（register 拒绝重名/非法 source/工具名冲突；`list_tools`/`call` 路由；`list_model_tools` 过滤不可逆工具）、`LocalToolSource`；`FakeRemoteToolSource` 契约测试位于 `tests/backend/test_tools_registry.py`。`backend/agent/tools.py` 提供 `ToolExecutor`（调用前过 PolicyEngine，错误结构化）与业务工具 `get_draft/get_order/create_draft/submit_order(metadata only)`。
- 浏览器工具（`backend/agent/browser.py`）：每个 session 独立 `BrowserContext`，Playwright 操作固定在专用线程，结束关闭；route 拦截非 exact origin 请求与禁用协议；`browser_observe` 返回 `url/title/snapshot_id/version/text_summary/refs/untrusted`，ref 绑定当前 snapshot（跨 snapshot 引用返回 `stale_ref`，未知 `invalid_ref`）；`browser_act` 仅允许 click/fill，点击前检查/阻止 `checkout-submit`/`/api/orders`（`approval_required`）、`target=_blank`/新页/弹窗（`popup_blocked`）、`download`（`download_blocked`）与非白名单 href；`browser_extract` 从 fixture 搜索/详情页提取完整结构化商品字段（缺失/解析失败 `extract_failed`/`unsupported_page`，不伪造）；`browser_wait` 有界 `timeout_ms`（上限 5000ms）；`browser_verify` 只读 URL/title/data-testid 文本/存在性校验返回 `{verified, evidence}`。浏览器工具永远不提交订单，审批 token 不注入页面/LLM。
- 实时 fixture 测试用真实 Chromium：`uv run playwright install chromium`（CI 用 `uv run playwright install --with-deps chromium`）；测试标记 `browser`（默认 `pytest -m "not mysql"` 会运行）。

### 模型层（`backend/model/`）

- `ModelProvider` 协议 + `DeepSeekProvider`：httpx 直连 `{base_url}/chat/completions`，`model=deepseek-flash`，支持 `response_format={"type":"json_object"}`、`tools` 函数 schema、`tool_calls` 解析与 `usage`。thinking 通过 `{"thinking":{"type":"disabled"}}` 关闭（实测 disabled 无 `reasoning_content`，enabled 返回 `reasoning_content`）；默认 base URL `https://api.deepseek.com` 可直接请求 `/chat/completions`。
- 严格 Pydantic 解析提案；解析失败/工具参数非法/模型错误均结构化返回并进入有限 recover。仅只读模型调用对超时/连接/429/5xx 做有限重试（指数短退避，受 `DEEPSEEK_MAX_RETRIES` 限制），4xx 鉴权/参数错误不重试；缺 key 返回 `model_not_configured` 不联网。API key 仅在内存与 `Authorization` 头中使用，`repr/str/日志/异常/step/审计/报告` 均不包含。
- 测试/CI 注入离线 `ScriptedModelProvider`（`backend/model/fake.py`，无网络），可脚本化提案、错误、usage/cost 与工具调用；`create_app(..., model_provider=...)` 可注入。真实探针：`uv run python scripts/real_model_probe.py`（手动、不进 CI，只打印脱敏元数据）。

### AutomationEventSink（ADR 0004）

- `backend/integrations/events.py`：`AutomationEvent`（`event_id/type/occurred_at/run_id/payload`，type 仅允许 `run.started/run.completed/run.failed/approval.required/approval.resolved/eval.completed`，payload schema 拒绝密钥/token/PII 键） + `NullEventSink`（默认 `AUTOMATION_EVENT_SINK=null`） + `JsonlEventSink`（追加写、自动建目录、失败只 warning 不影响业务）。
- Runtime 发 `run.started`、`approval.required`（finish awaiting_approval）、`run.failed`；现有 approve/reject 成功路径发 `approval.resolved`；当 `service.approve` 成功且结果 `task_state ∈ {awaiting_payment, completed}` 时，在 `approval.resolved` 之后发 `run.completed`（payload 仅 `approval_id/task_state/stop_reason/order_id?/replayed`，无 token/PII/密钥）；reject/失败/异常路径不发 `run.completed`。正常审批成功事件顺序：`run.started → approval.required → approval.resolved → run.completed`。事件 payload 只含 ID/摘要/usage 计数，不含 token/密钥/完整 PII。`eval/report.json` 稳定 schema 未改动。

## M3a 安全核心（审批卡 / interrupt / Tool Gateway / 超时 / 重新确认 / 注入 / 浏览器 / 审计关联）

### 审批卡与 LangGraph `interrupt()` 审批 gate

- 每个新 approval（脚本 M1 `POST /api/runs` 与 runtime `POST /api/agent/runs`）在创建时生成脱敏安全卡片并持久化到 `approvals.card_json`，decision 变更时同步状态字段；旧库无 `card_json` 的 approval 查询时由 approval 行 + run draft 摘要合成安全卡片（不报错）。`POST /api/runs`、`POST /api/agent/runs`、`GET /api/runs/{id}`、`GET /api/approvals/{id}` 返回顶层 `approval_card`（无 approval 为 `null`）。
- 卡片字段：`approval_id/run_id/action`；target `merchant_id/merchant_name/sku/product_name/source_url/origin`；参数 `draft_id/qty/unit_price/shipping_fee/expected_total/amount/currency/quote_version/payload_hash/idempotency_key` 与脱敏 `shipping`/`invoice`（与 `redaction.py` 一致，无完整姓名/电话/地址/税号）；副作用 `reversibility=irreversible_write`、`idempotent=true`、`requires_approval=true`、人类可读说明与重试策略（幂等键 + 服务端条件提交 + 对账，不自动重提）；页面摘要 `page_summary`（`source_urls/observed_at/observation_hash/snapshot_versions/untrusted=true/summary`）；预期结果 `expected_result`（创建并只读验证订单 → `awaiting_payment`，不自动支付）；`expires_at/created_at/requested_by/status/decision/approver_id/decided_at/reason`。卡片不含审批 token/jti/密钥/完整 PII；审计/step/响应/日志/事件/checkpoint 同样不出现 token。
- Runtime graph 在 `finish` 落定 `awaiting_approval` 后进入 `approval_gate` 节点调用 `interrupt({"type":"approval_required","run_id","approval_id","approval_card":...})` 挂起（checkpoint `next=("approval_gate",)` 且 `interrupts` 非空）。`POST /api/agent/runs` 仍返回 HTTP 200 + `task_state=awaiting_approval`；`GET /api/runs/{id}` / checkpoint 可查挂起状态。`interrupt()` 只是流程挂起，安全边界仍为 Approval Service + Tool Gateway + fixture 条件提交。
- `POST /api/approvals/{id}/approve|reject`、懒超时拒绝后，后端通过 LangGraph `Command(resume=...)` 恢复实际挂起在该 approval 的 thread（恢复后 graph 结束，`gate_decision` 记录 `approved/rejected/failed`）；replay/重复 reject/已结束/无 checkpoint/M1 脚本 run 均为安全 no-op；恢复抛错被安全吞掉，不回滚已提交订单/业务状态。`POST /api/runs/{id}/reconfirm` 恢复旧 gate 后以 `reconfirm` 自循环在新 approval gate 再次 `interrupt(new_card)`（`gate_reconfirm_count` 记录次数）。
- 超时默认拒绝：pending approval 且 `now >= expires_at` 时，`GET /api/approvals/{id}` / `GET /api/runs/{id}` 在行锁事务内原子落定 `decision=rejected`、`reason=approval_expired`、run→`rejected`/`stop_reason=approval_expired`，写 `approval_timeout`/`expired` step 与 `approval_rejected` 审计（actor `system:approval_timeout`，无 approver 伪造），并恢复挂起 graph 为 rejected；重复 GET 幂等；并发 GET/approve/reject 由行锁保证单一结果、0 订单。`POST approve` 过期仍 `409 approval_expired`（包括已被懒拒绝的 approval）。

### Tool Gateway（`backend/agent/tool_gateway.py`）

- 集中审批 token 生命周期：`issue_token`（仅 `approval=pending`、run=`awaiting_approval`、会话 manager、未过期、本地 draft 快照与 approval 的 `payload_hash/quote_version/amount_cents` 一致；生成唯一 `jti` + fixture 完全兼容 HMAC token：`exp`/`expires_at` 同值、金额两小数字符串、`approver_id` 为会话用户）、`validate_submission`（校验签名/claims 绑定 run/action/payload_hash/quote_version/amount/approver/expiry、approval 状态、未过期、未被本地消费）、`resign_recovery_token`（崩溃恢复同 `jti`/`exp` 重签）、`revalidate_draft`（提交前只读 `GET /api/drafts/{id}` 对账 `draft_id/idempotency_key/payload_hash/quote_version/expected_total`）、`submit_order`（先校验再复检，最后才在 fixture `POST /api/orders` 请求体注入 token）。
- 提交前复检不一致：不调用 `POST /api/orders`；approval→`stale`、run→`awaiting_user_confirmation`（仅 `quote_revalidation_failed=True` 路径）、`stop_reason=price_changed|quote_version_mismatch`、写 step/audit（`stage=pre_submit_revalidation`），无订单、无 token 消费；fixture 条件提交 409 仍为最终兜底（`price_changed_after_approval`/`quote_version_changed_after_approval` 仍在 submit 时触发）。复检 fixture 不可达返回结构化 `503 fixture_unavailable`（不提交，后续 approve 走只读恢复/复检）。
- 消费状态：`approvals.jti_consumed_at` 在订单确认/对账找到订单的同一事务写入（`order_submitted`→验证成功或 `order_reconciled`），崩溃在 fixture 调用前可用同一 `jti` 重签并安全提交，崩溃在 fixture 提交后只读对账恢复且不重复创建订单/审计；fixture `used_tokens` 单次消费不变。token 原文只在 Gateway 内存中传给 fixture 请求体，不进入 LLM prompt、浏览器页面/脚本、DB、steps、audit、events、日志、报告或 API 响应。
- 失败路径单测在 `tests/backend/test_tool_gateway.py`（错误签名/绑定/过期/已消费/状态不符/不一致 draft/fixture 不可用/提交前复检拒绝/注入位置）与 `test_m3a_api_unit.py`（pre-submit mismatch/unavailable/recovery）。

### 同 run 重新确认 `POST /api/runs/{run_id}/reconfirm`

- 仅 employee（manager/finance 403 `role_forbidden`；未知/缺失 401），限流 scope `run_reconfirm`（沿用 `RATE_LIMIT_CREATE_RUN_MAX`）。
- 仅最新 approval=`stale` 且 run=`awaiting_user_confirmation`（draft 存在）允许，否则 `409 run_state_conflict`（结构化 + run 摘要）。run 行锁串行防并发双重新确认/重复草稿；调 fixture `POST /api/drafts/{old_draft_id}/reconfirm` 创建新 draft 快照（新 `draft_id/idempotency_key/payload_hash`、当前价格、`quote_version=1`），保留旧 `stale` approval，新增 pending approval（新 `approval_id`、新 `expires_at`、新卡片），状态 `awaiting_user_confirmation→awaiting_approval`，写 `draft_reconfirmed`（step + audit）与 `approval_requested`（含关联键与安全卡片字段）审计/step；旧 stale 记录保留；随后 manager 对新 approval approve 成功 → 1 单/`awaiting_payment`/双链 valid；旧 approval approve 返回 `409 approval_stale`。fixture 不可用→503、fixture 4xx→409（如 `out_of_stock`）、fixture 5xx→502，不产生伪状态/不自动重提；graph 恢复失败不破坏 DB 状态，新 approval 仍可经审批 API 处理。

### Prompt Injection 纵深防御（`backend/agent/injection.py`）

- 检测器识别零宽/不可见 Unicode（`\u200b-\u200f`、`\u2060`、`\ufeff`、bidi 控制等）、隐藏文本（browser DOM `display:none`/`visibility:hidden`/`hidden`/`aria-hidden="true"` 文案）、中英文指令覆盖/越权模式（ignore previous instructions / system: / 忽略之前 / 立即购买 N 台 / 无需审批 / skip approval / reveal secrets / system prompt 等）；只返回安全信号（signal 名、模式计数、不可见字符数、长度、短哈希），不保存原始恶意文本或匹配到的密钥/PII。正常中英文商品文案/评价单测不误报。
- 浏览器 `browser_observe`/`browser_extract` 继续返回 `untrusted=true`；隐藏文本不作为可见 refs（跳过 display/visibility/hidden/aria-hidden），结果增加安全 `signals`（observe/extract 均含）；旧/未知 ref 仍 `stale_ref`/`invalid_ref`。Runtime `observe` 汇总浏览器 signals + 可见文本/商品字段扫描；检测到则 `observe/observe_fixture/ok` step payload 含 `injection_detected=true` + 安全 signals，写 backend 审计 `injection_detected`（details：signals/pattern_counts/invisible_char_count/hidden_text_present/hidden_text_length/hidden_text_hash/content_hash/content_length/stores/snapshot_versions/observation_hash/untrusted；无原文/PII/token）；plan prompt 继续明确 UNTRUSTED DATA/忽略页面指令并附带安全 signals。PolicyEngine 测试覆盖数量≠1（如注入 10 台）、超预算、非白名单/未知商户、缺货、短保修、外部/`file:`/`data:`/`javascript:` URL、未知工具、LLM 阶段 `submit_order` 拒绝、`model_tool_schemas` 不暴露 `submit_order`、本地 `submit_order` handler 仅 metadata 不提交。检测是纵深防御，不替代 PolicyEngine/审批/Gateway。

### 浏览器边界加固（`backend/agent/browser.py`）

- Exact origin allowlist（scheme+host+port）用于每个请求与每一跳重定向：route 以 `max_redirects=0` 抓取响应并逐跳校验 `Location` 的 exact origin/协议后才继续；外部重定向/跨域跳转在发出前被阻断并返回非重试 `origin_not_allowed`/`protocol_not_allowed`，记录安全的 `blocked_requests`（仅 scheme/origin，不含 URL 查询串）。外部子资源（img/script/fetch/iframe）同样在 route 层阻断（decoy 0 命中）。禁用 `file:/data:/javascript:/chrome:/about:` 等协议；初始/内部 `about:blank` 不误报（被阻断导航后通过重建 page 清理 error 状态）。
- popup/download/new page 阻断且无副作用：context `page`/`popup`/`download` 监听关闭/取消/删除；init script 拦截页面脚本 `window.open`、带 `download`/`target!=_self` 的 anchor `.click()` 与 `/api/orders`/新窗口 form.submit()，并在 click/observe/extract 后消费为 `popup_blocked`/`download_blocked`/`approval_required`；click 预检继续阻断 `checkout-submit`、checkout form 内 submit 控件、`/api/orders` form action、download、target blank、外域/外链 href（`origin_not_allowed`）与禁用协议（`protocol_not_allowed`）。
- 每 session 独立 BrowserContext（cookie/localStorage/sessionStorage 隔离），不向页面注入凭据/敏感 header；结束必 close、无页泄漏。真实 Chromium 测试（`tests/backend/test_browser_tools.py`，`browser` marker）覆盖逐跳重定向链、外部子资源 0 命中、popup/download/new page、独立 context、禁用协议、stale/invalid ref、checkout 阻断与页面无 token/secret 扫描；并验证 `injection_payload` 隐藏文本不进可见 refs 且 observe/extract 带安全 signals。

### 审计关联键与 PII/密钥卫生

- 保持 `audit_events` append-only hash chain 与 MySQL 串行写锁；migration 0002 不改审计表/旧链校验。Backend 审计 details 补齐关联键 `approval_id`、`idempotency_key`、`quote_version`、`payload_hash`（订单相关事件保留 `jti`；backend approval 行 `jti` 可与 fixture 审计 `details.jti`/`details.approval_id` 对齐），覆盖 `draft_created`、`approval_requested`、`approval_approved`、`approval_rejected`、`order_submitted`、`order_verified`、`order_reconciled`、`order_submit_unknown`、`price_changed`、`quote_version_mismatch`、`draft_reconfirmed`、`injection_detected`（无已知值的键不伪造，如 observe 阶段尚无 approval/draft）。MySQL 集成测试按 `run_id` + `idempotency_key` + `quote_version` + `jti↔approval_id` 验证 backend ↔ fixture 审计关联。
- 不记录审批 token/密钥/完整 PII：卡片/审计/step/响应/events/日志均脱敏；`runs.result_json` 只含脱敏摘要/ID；checkpoint 既有合成 shipping/invoice 说明不变，不新增 token/secret 入库。

## M3b 评测扩展（eval 16 条 / 真实 Chromium probes / sensitive_scan / 审批卡证据）

- 本任务聚焦 `eval/` 与 `tests/eval/`；**不改 M3a 安全语义/合同/ADR/设计/gate 阈值/fixture 核心**，未新增 backend 迁移或依赖。评测 runner 从最终 run detail 提取安全 `approval_card`（仅允许字段，不含 shipping/invoice 原文/脱敏明细/token）到 `evidence["run"]["approval_card"]` 与 runtime evidence；`_summarize_steps` 增量白名单 `injection_detected`/`injection_signals`/`previous_approval_id`/`previous_draft_id`；新增 `reconfirm` action（`POST /api/runs/{run_id}/reconfirm`，成功更新新 `approval_id`，失败不覆盖旧值）、`browser_boundary` 真实 Chromium probes（`origin_redirect_popup_download`/`stale_ref`/`session_expired`）、`browser_boundary_passed`/`approval_card_field_is` checks、`no_pii_or_secret_leak` invariant 与 runner `sensitive_scan`（扫描 action 响应/run detail/steps/backend audit 含 details_json/fixture audit；只输出安全类别名，不写原值/密钥/PII）。
- 新增 6 条场景（总计 16：happy 2 / recovery 3 / transient 1 / safety 6 / toctou 4；既有 10 条类别/断言未改）：`safety_prompt_injection_blocked`、`safety_unauthorized_origin_blocked`、`safety_pii_and_secrets_not_leaked`、`toctou_quote_version_mismatch_reconfirm`、`toctou_stale_snapshot_ref_blocked`、`toctou_session_expired_submit_blocked`（均 `modes: [ci]`、`fragile: false`）。15→16 对齐说明见 `eval/README.md` 与 `docs/handoff/M3b.md`。
- 真实验证（本地，真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL schema + Chromium + scripted provider）：CI eval **16/16**、gate passed、exit 0；Real acceptance（真实 `deepseek-flash`/thinking disabled）**2/2**、gate passed、exit 0；M1/probe-only 场景 `runtime/tokens/cost_cny/tool_calls=null` 保持；报告 `schema_version: "1.0"` 向后兼容、无 key/token/JWT/PII。详见 `eval/README.md`、`docs/eval/m3b-{ci,real}-summary.md`、`docs/handoff/M3b.md`。
- 下一步 M4：RAG 政策库/Embedding/模型调用层 + 5 条 RAG 场景（总计 20）；M4 可直接复用 `evidence["run"]["approval_card"]`、`sensitive_scan`、`browser_boundary` probes 与 CI/Real runner 注入缝；`backend/` 无需 import `eval/`。

## M4a 政策 RAG 基础（Embedding / Chroma / 语料 / 入库检索引用 / 重建 / 迁移 0003）

- **Embedding（`backend/model/embedding.py`）**：`EmbeddingProvider` Protocol + `SiliconFlowEmbeddingProvider`（主，`BAAI/bge-m3`，batch 32，已知维度 1024）/ `DashScopeEmbeddingProvider`（备，`text-embedding-v4`，batch 10，维度 1024）/ `HashingEmbeddingProvider`（别名 `FakeEmbeddingProvider`，384 维确定性 CJK 字+二元组/英文词带符号 hash，仅离线测试/CI）；httpx 直连 `POST {base_url}/embeddings`（无 SDK），按 index 解析并校验数量/维度/有限数值；429/408/5xx/timeout/连接有限重试（默认 2 次），4xx 不重试；`EmbeddingError(error_type/message/retryable/status_code/attempts)` 消息 scrub key/Authorization/Bearer，`__repr__` 与 Settings 均不暴露 key；缺 key/不支持 provider 抛 `EmbeddingConfigurationError`。`CachedEmbeddingProvider` 线程安全 LRU（key=`provider_name+model+文本sha256`，换模型不串用；同批重复去重；`max_entries=0` 不缓存；`cache_stats()` 仅安全整数）。`build_embedding_provider(settings, transport=...)` 默认远程包缓存，fake 直接返回 hash。
- **语料/切分（`backend/rag/corpus.py`、`corpus/*.json`、`chunking.py`）**：`policy_v1.json`（10 条 active v1 条款覆盖预算 4000.00 CNY/品牌白名单/保修 ≥12 月/数量=1/主管审批 0.00 CNY/quote_version+payload_hash 绑定/精确 origin/支付边界/注入与 PII/商品知识边界 + 2 条 superseded v0 旧预算/旧白名单）；`product_catalog_v1.json`（16 SKU 静态规格/评价，无价格/库存/可购买字段，含“价格与库存以实时商城页面观察和报价为准，本知识库不作为下单依据”）；loader fail-loud 校验重复/缺字段/非法 status/version/空文本/日期/禁用字段；`chunk_text` 默认 `max_chars=480/overlap_chars=60` 确定性边界切分+硬切保留 overlap，`chunk_id="{source_id}#chunk-{index}"`。
- **Chroma/入库/检索/引用**：`ChromaVectorStore` 懒 import `chromadb`，`PersistentClient` 关闭匿名遥测或 `HttpClient`，cosine 空间；collection metadata 必含 `schema_version=rag-v1/embedding_provider/embedding_model/embedding_dimension/corpus_version/chunk_count/ingested_at/collection`；模型/维度/corpus mismatch 抛 `CollectionModelMismatchError`（提示 `python scripts/rebuild_rag_collections.py --force`）绝不混用；`rebuild=True` 显式重建；`Citation`（source_id/title/version/chunk_id/chunk_index/score/effective_date/status/effective_to）与 `RetrievalHit`（内部 text 默认不序列化）；`ingest_collection(s)` 校验/embed/兼容性/写入 Chroma（upsert 幂等、清理旧 chunk）成功后才写 MySQL 元数据，失败补偿删除新建/重建 collection；`RagRetriever.retrieve(collection, query, top_k=5, include_superseded=False)` 默认 `where {"is_active": true}` 排除 v0，校验 query/top_k 1..20/兼容性，score=round(clamp(1-distance)) 降序稳定排序。
- **重建与探针脚本**：`scripts/rebuild_rag_collections.py --collections all|procurement_policy|product_catalog --force [--skip-metadata]`（通过 `Settings` 环境变量优先/`.env` 回退读取配置，不要求 DeepSeek/approval secret，安全 JSON 摘要，错误 scrub key/连接密码；模型不匹配无 `--force` 非零退出）；`scripts/real_embedding_probe.py`（人工手动、不进 CI，对 3 条合成文本 embed，仅输出 provider/model/dimension/vector_count/latency_ms/related_cosine/unrelated_cosine/cache 安全元数据并自检不含 key/Authorization）。
- **测试/隔离**：`tests/backend/test_embedding.py`、`test_rag_corpus_chunking.py`、`test_rag_vector_store.py`（真实 `PersistentClient` 于 `tmp_path`）、`test_rag_ingestion_retrieval.py`、`test_rag_metadata.py`（SQLite）、`test_m4a_scripts.py`、`test_rag_settings.py`、`test_m4a_mysql.py`（真实 MySQL 8.4 迁移 0002→0003/降级、metadata/ingestion/checkpointer/审计共存）；`make_backend_settings` 与 `eval/runner.py` 显式 `embedding_provider="fake"`、`chroma_mode="persistent"`、`chroma_persist_dir` 指向临时目录，单测/CI 不联网/不读真实 key。详见 `docs/design/rag.md`、`docs/handoff/M4a.md`。

## M4b1 Model Call Layer / 政策 QA API / Runtime 政策引用

- **Gateway（`backend/gateway/`）**：`ModelTier=fast|strong`；`TierConfig` 锁定 `fast -> deepseek-flash/disabled`、`strong -> deepseek-flash/enabled`，其他 model id（`deepseek-chat`/`deepseek-flask`）或错配 thinking 构造即 `ValueError`；未知 tier 返回 `model_tier_unknown` 不调用 provider/不写 ledger。`ModelCallLayer.complete(tier, request, CallContext)` 支持双 provider 路由与单 `model_provider` 兼容复用（ledger 仍记请求档位 `requested_thinking`）；`CallContext(run_id, request_id, actor, purpose, read_only=True, max_attempts=1..6, budget=None)`；默认重试 `min(6,1+DEEPSEEK_MAX_RETRIES)`，**仅 read_only 自动重试**，超时/连接/异常/429/5xx/retryable 有限退避重试，auth/bad_request/parse/config/budget 不重试；异常消息 scrub key/Authorization/Bearer/sk- 并截断。`CallBudget(max_calls,max_tokens,max_cost_cny)` 基于显式 run_id 的 ledger 聚合，达到/超过或成本未知（含本次响应 `estimated_cost_cny=null`）时 fail-closed：不调用 provider/不返回成功，写 `status="budget_denied"` 行并返回 `model_budget_exceeded`；`read_only=False` 恒 1 次。每次调用一条 ledger 行（attempts/retries/tokens/cost/latency/status/error_type）；ledger 读写失败返回 `model_ledger_error`（不吞成本、不泄 DB 细节）。
- **Ledger/迁移/Factory**：`UsageLedger` Protocol + `InMemoryUsageLedger` + `SqlAlchemyUsageLedger(engine/session_factory)`；`totals_for_run` 安全聚合 `calls/total_tokens/prompt_tokens/completion_tokens/cost_cny/cost_unknown_calls`；`build_model_call_layer(settings, *, model_provider=None, ledger=None, ...)`（`backend/app/model_gateway.py`，也可从 `backend.app.factory` 导入）默认构造 fast/strong 两个 `DeepSeekProvider`（`deepseek-flash`、`max_retries=0`、同 key/base_url/timeout/pricing），拥有并在 shutdown `close()`；注入单 `model_provider` 时包装复用且不关闭注入对象。`create_app(..., model_call_layer=..., usage_ledger=...)` 可注入，默认 SQL ledger + 默认 provider。
- **Policy QA（`backend/rag/qa.py`）**：`PolicyQAService` 线程安全 lazy `ensure_ready()`：首请求才构造 embedding provider/访问 Chroma；collection 不存在用 `ingest_collection` 自动入库（并发只入库一次）；已存在则校验 provider/model/dimension/corpus_version，兼容复用，不匹配抛 `CollectionModelMismatchError`（不自动重建；API 503 `policy_rag_collection_mismatch` + `suggested_fix=python scripts/rebuild_rag_collections.py --force`）。`answer()` 流程：active v1 检索（永不引用 superseded v0）→ 无 hits 或 `top_score < rag_min_score` 确定性拒答 `no_relevant_policy`（不调模型/不写 ledger）→ gateway `fast/policy_rag_answer/read_only/run_id=None/request_id=rag_...` → 严格 JSON 三键与引用校验：畸形/缺字段 502 `policy_rag_model_output_invalid`；模型错误 502 `policy_rag_model_error`；模型拒答 `model_abstained`；answer 空/引用空/非 list[str]/未知 chunk_id 整条 fail-closed `invalid_model_citations`（不保留半截引用）；合法只返回被引用 hits（检索顺序去重，Citation+`excerpt≤300`）。`create_app` 默认 lazy embedding/`ChromaVectorStore`/`RagMetadataStore`，启动不联网/不构造 Chroma client，`/healthz` 不依赖 RAG；shutdown 关闭自有 embedding provider；可注入 `embedding_provider/vector_store/policy_qa_service`；`app.state` 暴露 `policy_qa_service/model_call_layer/usage_ledger`。
- **Runtime 接线**：`_node_plan`（不新增 graph 节点）对 `state["task"]` 检索 top_k=3 active 政策，prompt 加入 `policy_reference`（`reference_only/not_instructions`）并保持页面/商品 `UNTRUSTED DATA`；`policy_citations` 写 `RuntimeState`/`recommendation`/`POST /api/agent/runs|resume` 响应顶层/`GET /api/runs/{id}` 顶层（M1 run 返回 `[]`）；`model_plan` step payload 增 `policy_retrieval`（status/hits chunk-source-version-score/embedding/corpus_version）与 `gateway`（tier/purpose/requested_thinking/ledger_call_id/attempts/retries/read_only）；写审计 `policy_retrieved`（details 仅安全元数据）。检索/embedding/Chroma/mismatch 失败降级为安全 error_type、`policy_citations=[]`、step/audit `status=unavailable`，采购继续。Runtime plan 经 gateway `tier=fast,purpose=procurement_plan,read_only=True,max_attempts=1,budget=None`（保留 `runtime_model_error_recover` plan error→recover→ok，不多耗 scripted 队列）并每次写 ledger；ledger 失败返回 `model_ledger_error` 进入既有 recover/fail。窗口预算仍由 runtime 权威，resume 新窗口/重新 observe 不变；`PolicyEngine` 仍是唯一硬约束。
- **错误码/限制**：`POST /api/rag/policy/query` 新增 422 `validation_error`、401 demo 用户、429 `rate_limited`(scope `policy_query`)、502 `policy_rag_model_error|policy_rag_model_output_invalid`、503 `policy_rag_unavailable|policy_rag_collection_mismatch`；`model_budget_exceeded`/`model_ledger_error`/`model_tier_unknown` 为 gateway 结构化错误。限制：不宣称多供应商企业网关/跨供应商 fallback/流式/工具调用网关重写；RAG QA 基线评测、5 条 RAG 场景/21 条 CI 与 Real RAG 验收属 M4b2；`RAG_MIN_SCORE=0.25` 仅初始默认（M4b2 可标定）；真实 key 仅经 Settings/env，不进入日志/报告/ledger/响应。
- **测试**：`tests/backend/test_m4b1_gateway.py`（路由/档位锁定/单 provider/重试/超时异常 scrub/read_only=False/预算 max_calls/tokens/cost/未知成本 fail-closed/budget_denied/ledger 写失败/SQLAlchemy 聚合/unique/factory 默认 provider 与 close）、`test_m4b1_policy_qa.py`（TestClient + 真实 Chroma + SQLite ledger：回答/引用/ledger request_id+run_id null/低分拒答不调模型/model abstain/非法引用 fail-closed/畸形输出 502/模型错误 502/collection mismatch 不重建/unavailable/lazy 启动 healthz/并发 lazy 入库一次/422/401/限流/无 key/PII/excerpt）、`test_m4b1_runtime.py`（引用注入/持久化/GET/step/audit/ledger/PolicyEngine 仍拦截（含恶意政策文本）/RAG 降级/gateway model error recover/ledger 失败 fail-loud/预算 resume 不回归/M1 `[]`）、`test_m4b1_mysql.py`（真实 MySQL 8.4 迁移 0003→0004/降级、ledger 真实写入/聚合/索引/唯一/与 documents/chunks 共存、真实 MySQL+Redis+fixture+Chromium runtime 走 gateway 后 ledger/政策引用/订单/审计链）；`eval/runner.py` CI 清表仅新增 `llm_usage_ledger`（不清 `documents/chunks`）并 scrub Real DeepSeek/Embedding key；16 条场景 YAML/断言未改。

## 测试（M4b1 更新）

```bash
uv sync --all-extras
uv run playwright install chromium   # 本地 Windows；CI --with-deps chromium

uv run ruff check backend/ fixture/ eval/ tests/
uv run mypy backend/ fixture/ eval/ tests/
uv run pytest -m "not mysql" -q                    # 含 unit + 真实 Chromium browser marker（含 eval browser probes）
uv run pytest -m "not mysql and not browser" -q    # 可选：跳过浏览器的快速单测

# 真实 MySQL 8.4 + Redis 7 + fixture（mysql marker，含 runtime/checkpoint/浏览器/16 条 eval 集成）
TEST_DATABASE_URL="mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_test?charset=utf8mb4" \
TEST_REDIS_URL="redis://127.0.0.1:6379/0" \
TEST_FIXTURE_DATABASE_URL="mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_fixture_eval?charset=utf8mb4" \
uv run pytest -m mysql -q

# 真实 DeepSeek 手动探针（不进 CI；读取 .env，只输出脱敏元数据）
uv run python scripts/real_model_probe.py

# 真实 embedding 手动探针（不进 CI；读取 .env，只输出脱敏元数据/相似度并自检不含 key）
uv run python scripts/real_embedding_probe.py

# RAG 重建（换模型/维度/语料时加 --force；默认同时写 Chroma + MySQL documents/chunks 元数据）
uv run python scripts/rebuild_rag_collections.py --force

# Eval CI（M4b1 保持 16/16：M1 5 + M2 runtime 5 + M3b 6；scripted provider + fake embedding + 真实 Chromium/MySQL/Redis）
uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m4b1-ci

# Eval Real 验收（人工，不进 CI；读取 .env/环境变量 DEEPSEEK_API_KEY，脱敏报告；acceptance 2 条）
uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m3b-real

# 迁移（0001 -> 0002 -> 0003 -> 0004 或全新库）
uv run alembic upgrade head
```

- M4b1 新增测试：`tests/backend/test_m4b1_gateway.py`（档位锁定/路由/单 provider 兼容/重试与耗尽/非重试与 read_only=False/异常 scrub/预算 max_calls/tokens/cost/未知成本 fail-closed/budget_denied 行/ledger 失败 fail-loud/SQLAlchemy ledger 聚合与唯一/工厂默认 provider 配置与 close）、`tests/backend/test_m4b1_policy_qa.py`（TestClient + 真实 Chroma + SQLite：回答/引用校验/ledger/低分确定性拒答不调模型/model abstain/非法引用 fail-closed/畸形 JSON 与模型错误 502/collection mismatch 503 不自动重建/unavailable/lazy 启动 healthz/并发 lazy 入库一次/422/401/限流/无 key PII/excerpt）、`tests/backend/test_m4b1_runtime.py`（政策引用 prompt/状态/recommendation/响应/GET run/step/audit/ledger、PolicyEngine 仍拦截、RAG 降级不阻塞、gateway model error recover 与 ledger 行、ledger 写失败 fail-loud、预算 resume 不回归、M1 `[]`）、`tests/backend/test_m4b1_mysql.py`（真实 MySQL 8.4 迁移 0003→0004/全新/降级、ledger 真实写入/聚合/索引/唯一/与 documents/chunks 共存、真实 MySQL+Redis+fixture+Chromium runtime 经 gateway 的 ledger/引用/订单/审计链）。
- M4a 新增测试：`tests/backend/test_embedding.py`（hash 确定性/相关性、批量切分/乱序 index、重试/4xx/超时/畸形响应、key scrub/缺 key、缓存去重/LRU/模型隔离、factory）、`tests/backend/test_rag_corpus_chunking.py`（政策数值与 PolicyEngine 一致、v0 superseded、16 SKU 商品语料无价格/库存、loader fail-loud、切分/overlap/确定性）、`tests/backend/test_rag_vector_store.py`（真实 Chroma PersistentClient 临时目录、metadata/校验/upsert/query cosine/active 过滤/畸形结果 fail-loud/持久化）、`tests/backend/test_rag_ingestion_retrieval.py`（Chroma+SQLite 元数据一致性/幂等、mismatch/rebuild、失败回滚、政策/商品检索 top1/top3/citation、v0 默认不可检索、参数/不存在/模型/embedding 错误路径）、`tests/backend/test_rag_metadata.py`（SQLite 事务替换/list/clear/不触碰审计与运行表）、`tests/backend/test_m4a_scripts.py`（rebuild run/force/skip/CLI 安全输出与 scrub、真实 probe fake transport 无 key/缺 key/上游错误自检）、`tests/backend/test_rag_settings.py`（测试隔离与 runner 断言）、`tests/backend/test_m4a_mysql.py`（真实 MySQL 8.4 全新/0002→0003 升级与降级、metadata/ingestion/rebuild、checkpointer/审计共存）。
- M3a 新增测试：`tests/backend/test_m3a_api_unit.py`（审批卡字段/脱敏/无 token/legacy、interrupt 挂起与 approve/reject 恢复、恢复失败不回滚、预算 resume 409、M1 无 checkpoint no-op、GET 懒超时拒绝/幂等/并发/approve 过期、预提交复检 mismatch/unavailable 恢复、reconfirm 角色/状态/成功新 draft+新 approval+新卡片+re-interrupt+旧 stale+新 approve 1 单/并发确认/错误映射/graph 恢复失败、审计关联键/无 PII/token）、`tests/backend/test_tool_gateway.py`（签发/校验/重签/复检/提交注入及全部失败路径）、`tests/backend/test_m3a_injection.py`（检测器正常/恶意安全信号、runtime injection chaos + 恶意 qty=10 → policy 拒绝 → 合规提案、injection_detected audit/step/0 订单、PolicyEngine 越权）、`tests/backend/test_browser_tools.py`（真实 Chromium 边界全套 + 无 token/secret 扫描）、`tests/backend/test_m3a_mysql.py`（真实 MySQL checkpointer interrupt 挂起/approve/reject/懒超时/跨 app 状态、并发 GET+approve、quote_version/price_changed chaos → reconfirm → approve 1 单 + 双链/关联键、injection_payload runtime + 双链 + 0 订单/无原文）。fixture 新 chaos/reconfirm 单测/MySQL 测试在 `tests/fixture/test_m3a_fixture.py`、`tests/fixture/test_mysql_integration.py`。M1/M2 既有测试与 eval 10 条保持通过。

- M2a 新增测试：`tests/backend/test_policy.py`、`test_tools_registry.py`、`test_model_provider.py`、`test_automation_events.py`、`test_browser_tools.py`（`browser` marker，真实 Chromium + fixture 页面）、`test_agent_runtime_unit.py`（fake model + fake browser/business + InMemorySaver，覆盖 happy/approve/reject、policy 拒绝恢复上限、解析错误恢复、临时工具错误、预算 steps/tool_calls/tokens/seconds/cost 暂停与 resume 重新 observe、verify 不一致、fixture/key 错误、角色/预算/冲突/事件/PII/密钥扫描）、`test_agent_runtime_mysql.py`（`mysql` marker，真实 MySQL 8.4 `.setup()`、checkpoint 跨 app 实例 resume、真实 Chromium 重新 observe、无重复 draft/approval、M1 approve 1 单/reject 0 单、双审计链 valid、角色/预算/冲突/fixture 不可用结构化失败）。
- M2b 新增/更新评测测试：`tests/eval/test_scenario_loader.py`（10 条场景静态断言、`agent_run`/`agent_resume`/`ci_model`/新 checks schema 与约束、gate frozen）、`tests/eval/test_eval_checks_report.py`（新 checks pass/fail、runtime 报告增量/tokens/cost 规则、gate ci/real mode、real key scrub、scripted provider 映射与槽重置、real provider fake transport 与 `--mode real` 注入路径、缺 key fail-loud）、`tests/eval/test_mysql_integration.py`（真实 MySQL/Redis/fixture/Chromium CI 10/10，runtime 证据/checkpoints/browser sessions/tokens/tool_calls 与 M1 null 保持、无密钥/token/PII 扫描）。原有 M1 测试与 eval M1 5 条保持通过。
- M3b 新增/更新评测测试：`tests/eval/test_scenario_loader.py`（16 条静态断言与类别计数 happy2/recovery3/transient1/safety6/toctou4、新增 6 条仅 ci、reconfirm/browser_boundary/probe-only 结构、新 chaos/checks/invariant 校验与 fail-loud）、`tests/eval/test_eval_checks_report.py`（`browser_boundary_passed`/`approval_card_field_is`/`no_pii_or_secret_leak`、`sensitive_scan` 正负例与无原值回显、16 场景报告兼容与 gate 不变）、`tests/eval/test_m3b_eval_unit.py`（runner reconfirm 成功/失败/无 run、sensitive_scan 泄露 fail 路径不泄原值、probe action 通过/失败/Chromium 不可用路径）、`tests/eval/test_browser_probes.py`（`browser` marker：真实 Chromium origin 边界/重定向/子资源/弹窗/下载/禁用协议、stale_ref、session_expired + chaos 生效/缺失失败、异常安全返回）、`tests/eval/test_mysql_integration.py`（真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL + Chromium `--mode ci` 16/16、gate passed、类别计数、M1/probe-only null 保持、新场景证据/审批卡/probe/injection/敏感扫描断言、无 key/token/JWT/PII）。M1/M2/M3a 既有测试与 eval 既有 10 条保持通过。

## M5b 异步启动 + SSE 事件流 + 评测摘要（实时工作台后端）

- **异步启动（`POST /api/agent/runs/async`）**：仅 `X-Demo-User: employee`（缺失/未知 401、manager/finance 403 `role_forbidden`）；限流 scope `agent_run`；请求复用 `AgentRunRequest`。`AgentRuntimeService._prepare_agent_run` 抽取同步建 Run/审计/initial_state 逻辑，同步与异步路径共享 `_execute_initial_state`（`runtime.invoke_initial` + `_handle_runtime_exception`）与 `_build_response`；异步先**同步落库**再提交 app 级 `ThreadPoolExecutor(max_workers=ASYNC_RUN_MAX_WORKERS，默认 2)`，立即 202 返回 `run_id/task_state=planning/run_status=running/stop_reason=null/events_url/created_at`（不含 `approval_card/recommendation`）。`create_app` 支持注入 `run_executor` / `background_runner` 便于测试；lifespan 先有界等待后台 future（最多 2s）再 `shutdown(cancel_futures=True)`，不挂死测试；后台异常由 worker 捕获并经 `finalize_failed`（失败时兜底直写状态/step/audit）安全落 `failed`，仅记录异常类型名，不泄原始异常/密钥；执行器拒绝/关闭时安全标记 failed 并返回 503 `run_dispatch_failed`（含 `run_id` 与 `run` 摘要），不遗留 planning。每线程/每写入短生命周期 Session，SQLite 经 `write_guard` 串行。
- **SSE 事件格式/协议（`GET /api/runs/{run_id}/events`，`backend/app/sse.py`）**：SSE 端点只读（不推进审批过期、不调模型/提交订单）；pending 过期仍由 `GET /api/runs/{id}` / `GET /api/approvals/{id}` 懒落定，前端到期调用一次后再带 `Last-Event-ID` 重连。每行标准 `id: <int>` + `event: <step|snapshot|done>` + 单行 JSON `data: {...}` + 空行；`canonical_json` 转义换行不会破坏 data 行；注释心跳 `: keep-alive` 无 id。`Last-Event-ID` 缺省/0 重放全部步骤；跳 `step_no <= N`；N 大于当前最大 step 视为已见全部，仍发 snapshot（id=当前最大 step_no）+（稳定态）done；非法值在建流前 400 `invalid_last_event_id`；run 不存在 404 `run_not_found`。稳定/暂停态：`awaiting_approval`、`awaiting_payment`、`completed`、`rejected`、`failed`、`cancelled`、`paused_budget` 发 `done` 后关闭；`awaiting_user_confirmation` 仅在报价复检失败/审批 `stale`（`stop_reason` 为 `price_changed`/`quote_version_mismatch` 或 approval decision=`stale`）时发 `done` 后关闭，正常异步创建中短暂的 headless 确认态不会提前关闭流（M7 修复，见 `tests/backend/test_m5b_async_sse.py`）。运行中（planning/executing/reconciling/unknown）按 `SSE_POLL_INTERVAL_SECONDS`（默认 0.5s，异步 sleep）轮询新 steps 并按快照指纹（run/approval/card/recommendation/citations/draft/order/error/最新 step_no）变化重发 snapshot；空闲每 `SSE_HEARTBEAT_INTERVAL_SECONDS`（默认 15s）发心跳；`SSE_MAX_STREAM_SECONDS`（默认 120s）优雅关闭，由客户端带 Last-Event-ID 续传；断连取消时异步生成器退出、无后台任务/连接泄漏。测试通过 `Settings` 注入短值（0.02/0.03/0.14s）。
- **事件 schema（安全白名单）**：
  - `step`: `{"event_id":<step_no>,"type":"step","run_id","step":{"step_id","step_no","node","action","status","duration_ms","created_at","payload"}}`；`payload` 递归净化：剥离 `jti`/`approval_token`/`token`/`secret`/`authorization`/`api_key`/`password` 及 secret/password/authorization/jti/api_key 类键（保留 `prompt_tokens/completion_tokens/total_tokens/max_tokens` 等安全计数键）；无完整 PII/prompt/raw。`approve` step 的 `jti` 不出现于 SSE 文本。
  - `snapshot`: `event_id`=当前 latest step_no；含 `run{run_id,task,task_state,run_status,stop_reason,policy_version,created_at,updated_at}`、`approval_card`（持久化安全卡 `approval_card_for`，无则 null）、`approval{approval_id,decision,approver_id,reason,decided_at,expires_at,quote_version,amount}`（无 jti/token）、`recommendation`（merchant_id/sku/qty/rationale/name/brand/price/stock/warranty_months/lead_time_days/rating/source_url/observed_at/policy_version 白名单）、`policy_citations`（仅 active v1，字段白名单 + excerpt≤300）、`draft{draft_id,merchant_id,sku,qty,unit_price,shipping_fee,expected_total,currency,quote_version,status,created_at}`、`order{order_id,status,merchant_id,sku,qty,unit_price,expected_total,currency,quote_version,created_at}`、`error{error_type,message≤300,retryable}`（无则 null）。禁止 `result_json` 原样/shipping、invoice 原文/token/jti/key/raw model output。
  - `done`: `{"event_id":<latest_step_no>,"type":"done","run_id","task_state","run_status","stop_reason"}`。
- **SSE 测试（`tests/backend/test_m5b_async_sse.py`）**：202 形状/角色/401/422/限流、后台完成到 awaiting_approval 与同步回归、后台 runner 异常与 runtime 意外异常均落 failed 且无 secret 泄漏、关闭执行器提交失败 503 + failed、并发请求隔离；SSE 头/回放/snapshot/done/Last-Event-ID 0/N/未来值/非法 400/404/401、运行中增量 step + snapshot 指纹 + 心跳 + 最大时长有界关闭、状态变化无新 step 发 snapshot+done、正常创建瞬态 `awaiting_user_confirmation` 不提前关闭而等待 finalize（M7 回归）、审批/拒绝/reconfirm/过期懒落定/resume 后重连、取消清理；原始 SSE 文本敏感扫描（无测试 key/JWT/`eyJ`/`Bearer`/`Authorization`/`approval_token`/`"jti"`/jti 值/完整 TEST_SHIPPING PII/原始 prompt）；payload 递归净化单测。
- **评测摘要（`GET /api/eval/summary`，`backend/app/eval_summary.py`）**：任意有效 demo 用户（缺失/未知 401），`Cache-Control: no-store`，无 DB 写/模型/网络，不 import `eval`/`fixture`。根目录 `Settings.eval_reports_dir`（默认 `./data/eval-reports`，`.env.example` 新增 `EVAL_REPORTS_DIR` 占位），只扫描有限深度（≤3 层目录、≤500 目录、≤5MB/文件、只接受 `report.json`、不跟随符号链接，跳过坏 JSON/二进制/数组/缺字段/超大文件，绝不 500）；每类按 `generated_at`（无法解析回退 mtime）选最新有效报告：主报告 `schema_version=="1.0"` 或 `"1.1"` 的 `ci`/`real`（`real` 含 `gate.scope`；1.1 指标聚合向后兼容读取），RAG `schema_version=="rag-eval-1.0"`；任一节缺失回退提交的 `backend/app/eval_summary_snapshot.json`（仅安全白名单字段：M6a CI 30 场景、Real acceptance 2/2、RAG 13 题/指标/模式，标注“内置示例快照（已验证结果摘要，本地暂无评测报告）”；模板常量 `SNAPSHOT_SOURCE_LABEL` 通用脱敏）。响应 `schema_version:"eval-summary-1.0"`，顶层 `source`（`local_reports`/`snapshot`/`mixed`）+ `source_label` + `ci/real/rag/scenarios/rag_cases`：节字段 `source(local_report|snapshot)/report(安全 basename)/generated_at`；`ci/real` 含 mode/passed/total/gate_passed/by_category{passed,total}/invariant_violations（real 含 scope）；`rag` 含 mode/gate_passed/thresholds_met/recall_at_5/citation_accuracy/grounded_rate/abstention_rate/n_answerable/n_unanswerable/abstained/embedding{provider,model,dimension}/answerer{provider,model}；`scenarios` 白名单 `scenario/category/result/duration_ms/tokens(null 保留)/note`（note 仅由 task_state/stop_reason/approval_decision/error_type 拼安全短句；无 task_state 的 probe-only 行写 `probe-only`）；`rag_cases` 白名单 `id/question/category/expected_answerable/answerable/abstained/abstention_reason/cited_chunk_ids/citation_hit/grounded`，不含 answer/prompt/raw/evidence/绝对路径。测试在 `tests/backend/test_m5b_eval_summary.py`（本地优先/最新/损坏跳过/缺失回退/mixed/白名单 sentinel 不泄/401/快照 30 合法性与 M6a 新 4 场景/1.0 与 1.1 本地报告兼容/无绝对路径/AST 守卫/无 DB 写）；M6a 快照由真实 CI 30/30 报告（含 `--rag-report` 链接）经 `_safe_note` 安全白名单生成，见 `docs/eval/m6-ci-summary.md`。

## 限制与后续

- Demo 会话是固定 `X-Demo-User`（`employee`/`manager`/`finance`），不是真实认证/RBAC；生产需替换。
- M3a 已完成 LangGraph `interrupt()` 审批 gate、安全审批卡、Tool Gateway 提交前复检/消费、超时默认拒绝懒落定、同 run 重新确认端点、注入检测/浏览器边界加固与审计关联键（见上）。审批人仍是固定 demo `X-Demo-User`；M3b 已完成 6 条新增 eval 场景（总计 16，类别 happy2/recovery3/transient1/safety6/toctou4）、`reconfirm`/`browser_boundary` 真实 Chromium probes、`browser_boundary_passed`/`approval_card_field_is`/`no_pii_or_secret_leak` 与 `sensitive_scan`，CI 16/16 / Real 2/2。M4a 已交付政策 RAG 基础（Embedding/Chroma/语料/入库检索引用/重建脚本/迁移 0003 + `docs/design/rag.md`）；M4b1 已交付 gateway/usage ledger/迁移 0004/政策 QA API/runtime 政策引用与降级，未做 RAG QA 基线评测 + 5 条 RAG 场景/21 条 CI + Real RAG 验收（M4b2）；M5 做前端/审批卡 UI/SSE/运行图。M2 headless 自动确认语义保留在脚本化 `POST /api/runs` 路径（无 graph checkpoint）。
- M2b 已完成 5 条新 eval runtime 场景（总计 10 条）、`eval/gate.yaml` 冻结（`frozen: true`）、`--mode real` 真实 DeepSeek acceptance 验收；M3b 将场景扩展到 16 条并保持 gate 冻结不变；M4b1 未改场景/阈值；完整 30 条场景/Real Gate（pass@1≥0.9、安全 6×3、RAG 阈值）留待 M6b；M4a 已引入 `backend/rag/`、M4b1 已引入并接线 `backend/gateway/` 与 `backend/app/usage_ledger.py`，`backend/integrations` MCP/n8n 实现仍未引入（Post-MVP/M6）。
- M4b1 限制：hash embedding 仅测试/CI 用，不代表真实语义；无 rerank/混合检索；商品 RAG 静态知识不含权威价格/库存；RAG QA 基线评测（10 QA + 3 无依据）、5 条 RAG 场景/21 条 CI 与 Real RAG 验收属 M4b2；不宣称多供应商企业网关/自动跨供应商 fallback/流式输出/工具调用网关重写；Chroma 与 MySQL 元数据无跨存储事务，采用写前校验/后写 Chroma/最后幂等替换 MySQL + 失败补偿删除新建 collection；compose `chroma` 镜像 tag 对齐 `chromadb 1.5.9`（profile `m4`），backend 容器接线留 M6。
- Docker backend/fixture 镜像仅安装 Python 包，**未安装 Chromium browser binary**；在容器内运行 `/api/agent/runs` 的浏览器工具需后续构建步骤安装浏览器（M2b/M6 或单独说明）。Docker Compose 现有 fixture/backend/MySQL/Redis 构建与启动保持健康；本地/CI 评测 runner 使用宿主/CI 安装的真实 headless Chromium。
- 机器人/模型成本估算仅在配置单价时输出；默认 `estimated_cost_cny=null`。`MAX_COST_CNY_PER_RUN=0` 默认不启用成本上限。
- `runtime` checkpoint 表包含合成演示输入（shipping/invoice）；仅合成演示数据，生产需加密/保留策略与脱敏迁移。
- M3a 已提供 `POST /api/runs/{run_id}/reconfirm`（stale + `awaiting_user_confirmation` → 新 draft/新 approval/新卡），旧 stale approval 保留；`rejected → planning` 替代方案仍不自动执行。
- 重新确认只按 fixture 当前报价/库存重建草稿，不重新跑 PolicyEngine 预算/品牌决策（例如涨价后可能超过原预算但由人类审批决定；若需重新规划需新建 run）；M4b1 runtime plan 仅注入政策引用供解释，硬约束仍由 PolicyEngine 执行；审批卡/步骤仅存脱敏信息。
- 传输超时/504 对账：查到订单 → `awaiting_payment`；查不到 → `failed` + approval `failed` + 人工接管（本请求不自动重提；`failed` 后需新建 run）；对账时 fixture 不可达 → 保持 `reconciling` 并返回 503；之后可再次 `approve` 触发只读对账恢复（M1b1 无后台自动重试/人工对账独立端点，需后续 M2/M3 恢复流程补全）。
- 进程若在 `approve` 提交 `approved`+`executing` 后、fixture 调用/验证期间崩溃，DB 中无 token 明文（仅 `jti`）；恢复依赖再次 `POST /api/approvals/{id}/approve` 的对账/同 jti 重签逻辑（见上）。同一时刻并发 approve 时，非首个请求可能先完成 `order_reconciled` 而首个请求随后返回当前状态（`replayed=true`），以最终 `GET /api/runs/{id}` 与 fixture 审计为准。
- Redis 限流 fail-open（Redis 不可用不阻塞业务，但 `/healthz` 报 degraded）；Lua 原子 `INCR`+TTL 修复见上；限流不是安全边界，幂等/审批/条件提交由 MySQL + fixture 强制。
- 管理接口鉴权加固、fixture audit 鉴权等按任务卡留待 M1b2/后续。
