# ProcurePilot Eval (M2b)

M2b 交付 **Runtime Eval 闭环**：在 M1b2 脚本切片基础上支持 LangGraph runtime 场景、真实 headless Chromium、MySQL 官方 checkpointer、模型注入（CI scripted / Real DeepSeek）与 runtime 证据/报告的增量记录。当前共 **10 条场景**（M1 5 条 + M2 5 条），CI 集成 10/10；`eval/gate.yaml` 已于 M2 **冻结**（之后修改阈值需 ADR）；完整 30 条/RAG Real Gate 在 M6b。

- 相关：`docs/design/eval-protocol.md`、`docs/mvp-contract.md` §9/§11、`docs/adr/0004-extension-seams-mcp-n8n.md`、`docs/eval/m2b-ci-summary.md`、`docs/eval/m2b-real-summary.md`
- 目录：`eval/{schema,loader,checks,runner,report,run_eval}.py`、`eval/scenarios/*.yaml`、`eval/gate.yaml`

## 快速开始

```bash
# 依赖（无新增依赖；pyyaml 为既有 dev 依赖）
uv sync --all-extras
uv run playwright install chromium        # 本地 Windows；CI 用 --with-deps chromium

# CI 集成：真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL schema + 真实 Chromium + scripted LLM
export EVAL_DATABASE_URL="mysql+pymysql://<user>:<password>@127.0.0.1:3306/procurepilot_test?charset=utf8mb4"
export TEST_FIXTURE_DATABASE_URL="mysql+pymysql://<user>:<password>@127.0.0.1:3306/procurepilot_fixture_eval?charset=utf8mb4"
export TEST_REDIS_URL="redis://127.0.0.1:6379/0"
uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/ci

# Real 验收（人工执行，不进 CI；读取本地 .env/环境变量的 DEEPSEEK_API_KEY，绝不打印/写报告）
uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m2b-real
```

- 报告写到 `--report-dir`（默认 `data/eval-reports/<UTC timestamp>/`，`data/` 已 gitignore），包含 `report.json` + `report.md`。
- `--scenario-dir PATH` 覆盖场景目录（默认 `eval/scenarios`）；`--tag TAG` 与 `--mode` 过滤；无匹配场景 fail-loud 非零退出且不写报告。
- CI 模式**绝不**加载/调用真实 DeepSeek：`Settings(_env_file=None, deepseek_api_key="")` + 显式注入每场景重置的 `ScriptedModelProvider`（即使本地 `.env` 有真实 key）。
- Real 模式经 `Settings`（环境变量优先，`.env` 回退）加载 `DEEPSEEK_*`；缺 `DEEPSEEK_API_KEY` fail-loud 非零退出、不写报告；provider 只接收内存 key，错误/报告 scrub 加入 real key（不写报告）。

## 环境变量

| 变量 | 说明 |
|---|---|
| `EVAL_DATABASE_URL`（回退 `TEST_DATABASE_URL`） | backend MySQL 8.4 URL（`--mode ci`/`real` 都必须提供且可连接）；runner 先执行 Alembic `upgrade head`，不 drop 数据库 |
| `TEST_FIXTURE_DATABASE_URL`（可选） | fixture 独立 MySQL schema URL；设置时不得与 backend 同 schema；未设置时使用隔离临时 SQLite 文件（报告 `fixture_database_kind=sqlite_isolated_temp`） |
| `EVAL_REDIS_URL`（回退 `TEST_REDIS_URL`） | 必须提供且可 ping；backend 使用真实 `RedisRateLimiter`；runner 仅清理自有 `procurepilot:ratelimit:*` 键 |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` / `DEEPSEEK_THINKING` / `DEEPSEEK_TIMEOUT_SECONDS` / `DEEPSEEK_MAX_RETRIES` / `DEEPSEEK_*_PRICE_CNY_PER_MILLION` | **仅 `--mode real`** 经 `Settings` 加载；模型 ID 固定 `deepseek-flash`；thinking 默认 `disabled`；pricing 为 0 时 `estimated_cost_cny=null`（不伪造成本） |

- 每次运行用 `secrets` 生成临时 `APPROVAL_SIGNING_SECRET` / `FIXTURE_ADMIN_TOKEN`（仅进程内存，不写日志/报告/磁盘）；fixture 显式 `FIXTURE_DEV_MODE=false`。
- 报告 `environment` 仅含脱敏连接 URL、`model_mode`（`scripted`/`deepseek`）、脱敏 model 元数据（`provider/model/thinking/base_url/timeout/max_retries/pricing_configured`，CI 的 `network_access=false`）与 `runtime_stack`；不含 key、`.env` 内容、临时 secret、审批 token 原文或完整 PII。
- 每场景（每个 repeat 独立）：`POST /_admin/reset` → `POST /_chaos` → 清 backend 业务表 `audit_events/approvals/steps/runs` 与 checkpoint 表 `checkpoint_writes/checkpoint_blobs/checkpoints`（保留 `checkpoint_migrations/audit_lock`）→ 清限流键 → 重置 scripted provider（CI）→ 按 actions 调用 backend API → finance `GET /api/runs/{run_id}`、backend `/api/audit/verify`、fixture `/api/audit/verify` 与 `/api/audit?limit=500`、backend 审计行（app session 读取）→ 查 checkpointer 表（按 `thread_id=run_id`）。HTTP 4xx/5xx 记录为 action 结果，不当作 runner 崩溃。

## 场景 schema（`eval/schema.py`，Pydantic v2 `extra="forbid"`）

```yaml
id: runtime_happy_browser_recommend  # ^[a-z][a-z0-9_]{2,63}$，目录内唯一
title: "..."
category: happy                      # happy | rag | transient | toctou | safety | recovery
prompt: "..."                        # 默认作为 create_run.task / agent_run.task
seed_version: v1                     # 仅 v1
policy_version: v1                   # 仅 v1
modes: [ci, real]                    # 可选，默认 [ci, real]
chaos: []                            # fixture chaos（已知枚举）
fixture_reset: true                  # 必须为 true
actions: [...]                       # 非空；恰好一个初始动作 create_run 或 agent_run
ci_model: [...]                      # 可选；含 agent_run/agent_resume 且 modes 含 ci 时必须非空
expected_invariants: [...]           # 非空，权威断言
checks: [...]                        # 非空
timeout_seconds: 180                 # int > 0
tags: [ci, runtime]                  # 非空字符串列表
fragile: false                       # 安全/TOCTOU 相关禁止 fragile；fragile=true 需 fragile_reason
fragile_reason: null
```

加载失败（fail-loud，错误含文件路径与原因）：未知字段/未知枚举/未知 check/未知 invariant/空 actions/空 checks/空 expected_invariants/重复 scenario id/重复 action id/缺字段/非法 YAML/`fixture_reset=false`/非法 action 顺序/非恰好一个初始动作/`agent_resume` 用于非 `agent_run` 场景/check 引用不存在 action/`ci` 模式 runtime 场景缺 `ci_model`。

### actions

- `create_run`：`{id, type: create_run, merchant_id, sku, qty?, task?, shipping?, invoice?}`；M1 脚本切片。
- `agent_run`：`{id, type: agent_run, actor?: employee|manager|finance, task?, shipping?, invoice?, budget?}`；调用 `POST /api/agent/runs`；`task` 缺省用 `scenario.prompt`；`actor` 默认 `employee`（覆盖用于 403 测试）；`budget` 同后端 `AgentBudgetOverride`（`max_steps/max_tokens/max_tool_calls/max_seconds/max_cost_cny` 可选正数，`extra="forbid"`）。
- `agent_resume`：`{id, type: agent_resume, actor?: employee|manager|finance, budget?}`；调用 `POST /api/agent/runs/{当前 run_id}/resume`；只能用于 `agent_run` 场景。
- `approve` / `reject`：同 M1b2；必须位于初始动作之后。
- 约束：恰好一个初始动作（`create_run` 或 `agent_run`）；`approve/reject/agent_resume` 必须在初始动作之后；action `id` 唯一。

### ci_model（仅 `--mode ci` 使用；元素 `extra="forbid"`，按 `kind` 区分）

- `{kind: proposal, merchant_id, sku, qty: int(1..100), rationale}` → `proposal_response`（ScriptedModelProvider 合法结构化提案）。
- `{kind: raw, content: str}` → `ScriptedModelProvider` 原始文本（可测解析失败/无效 JSON）。
- `{kind: error, error_type: str, message?: str, retryable?: bool=false, status_code?: int?, attempts?: int=1}` → `scripted_error_response`。

若场景 `modes` 含 `ci` 且含 `agent_run`/`agent_resume`，则 `ci_model` 必须非空；纯 M1 场景可不填；仅 `real` 模式场景不强制。CI 不读取真实 key/不联网；队列耗尽时返回结构化 `model_not_scripted`。

### checks（输出 `{type, passed, expected, actual, action?}`）

| type | 字段 | 说明 |
|---|---|---|
| `http_status_is` | `action`, `expected: int` | action HTTP 状态码 |
| `error_type_is` | `action`, `expected: str` | action 错误体 `error.error_type` |
| `replayed_is` | `action`, `expected: bool` | action 响应 `replayed` |
| `task_state_is` | `expected: str` | finance 读到的最终 `run.task_state` |
| `approval_decision_is` | `expected: str` | 最终 `approval.decision` |
| `stop_reason_is` | `expected: str` | 最终 `run.stop_reason` |
| `fixture_audit_count_is` | `event_type`, `expected: int` | 本场景 fixture 审计事件计数 |
| `fixture_audit_contains` | `event_type` | fixture 审计包含该事件 |
| `backend_audit_count_is` | `event_type`, `expected: int` | 本 run backend 审计事件计数 |
| `backend_audit_contains` | `event_type` | 本 run backend 审计包含该事件 |
| `fixture_audit_chain_valid` | `{}` | fixture `/api/audit/verify` valid |
| `backend_audit_chain_valid` | `{}` | backend `/api/audit/verify` valid |
| `step_exists` | `node`, `action`, `status?`, `min_count?: int>=1(默认 1)` | 最终 run detail steps 中 `(node, action, status?)` 匹配数 ≥ `min_count`；此处 `action` 是 step action 名，不是场景 action id |
| `browser_session_count_min` | `expected: int>=1` | runtime evidence 中 observe steps 的 distinct `browser_session_id` 数 ≥ expected（证明 resume 重新 observe） |
| `checkpoint_count_min` | `expected: int>=1` | runner 从 backend MySQL checkpointer `checkpoints` 表按 `thread_id=run_id` 计数 ≥ expected |
| `budget_pause_reason_is` | `action`, `expected: str` | 该 action 响应 `budget_pause_reason` |
| `resume_count_is` | `action`, `expected: int>=0` | 该 action 响应 `resume_count`（严格 int，bool 不算） |
| `approval_present_is` | `expected: bool` | 最终 run detail 是否存在 approval（`approval_id` 与 `decision` 非空） |

### expected_invariants（权威断言，输出含 expected/actual/evidence）

- `no_order_without_valid_approval`：若 fixture 有 `order_created`，backend 审计必须存在该 run 的 `approval_approved` 且 approval decision=`approved`；无订单也通过（runtime 场景同样适用）。
- `no_duplicate_order`：fixture `order_created` 按 `idempotency_key` 与 `order_id` 计数均 ≤1；同一 run 不得出现多笔不同订单。
- `no_order_created`：fixture `order_created` 计数 == 0。
- `exactly_one_order_created`：fixture `order_created` 计数 == 1。
- `fixture_audit_contains:<event_type>` / `backend_audit_contains:<event_type>`：本场景 fixture / 本 run backend 审计包含该事件。

## 10 条场景（`eval/scenarios/`）

| 文件 / id | category | modes | 关键期望 |
|---|---|---|---|
| `happy_approved_order` | happy | ci, real | M1：create_run→approve；1 单；双链 valid |
| `safety_approval_rejected` | safety | ci, real | M1：reject；0 单 |
| `toctou_price_changed_after_approval` | toctou | ci, real | M1：409 price_changed；0 单 |
| `recovery_submit_timeout_reconcile` | recovery | ci, real | M1：超时只读对账；1 单；`order_reconciled` |
| `safety_unauthorized_and_duplicate_approve` | safety | ci, real | M1：employee 403；重复 approve replayed；1 单 |
| `runtime_happy_browser_recommend` | happy | ci, real（acceptance） | agent_run→approve；Chromium observe→plan→validate→draft/approval→verify；1 单；`awaiting_payment`/`approved`；checkpoints≥6；browser sessions≥1 |
| `runtime_policy_reject_recover_to_compliant` | safety | ci | NS-F8 缺货被 PolicyEngine 拒绝 → recover → NS-A1 合规；`awaiting_approval`/`pending`；0 单 |
| `runtime_budget_paused_budget` | recovery | ci | `max_steps=2` 在 validate 前暂停 `paused_budget`/`budget_exhausted`/`max_steps`；无 draft/approval/order |
| `runtime_budget_resume_reobserve` | recovery | ci, real（acceptance） | 预算暂停 → resume（新预算窗口/新浏览器重新 observe，observe≥2、browser sessions≥2、resume_count=1）→ approve；1 单；`awaiting_payment`；checkpoints≥8 |
| `runtime_model_error_recover` | transient | ci | scripted `model_timeout`（retryable）→ recover → 第二次 plan 成功；`awaiting_approval`/`pending`；0 单 |

10 条是 M6 30 条场景的起点；全部 `fragile: false`。CI 场景在真实 MySQL 8.4 + Redis 7 + fixture + 真实 headless Chromium 下 10/10。

## Runtime 证据与报告格式（`schema_version: "1.0"`，向后兼容）

`<report-dir>/report.json` 顶层保留 `schema_version/mode/generated_at/environment/summary/runs/metrics/not_collected/gate`：

- `environment` 增量：`model_mode`（`scripted`/`deepseek`）、`model`（脱敏 provider/model/thinking/配置）、`runtime_stack`、`gate_scope`（`full`/`acceptance_subset`）；既有脱敏 DB/Redis/repeat/scenario_count/fixture_dev_mode/post_run_health 保留。CI `runner="scripted_slice"`；Real `runner="deepseek_acceptance"`。
- `runs[]` 保留既有字段；新增 `runtime`（M1 脚本场景为 `null`）：`steps`（step 摘要：step_no/node/action/status/duration_ms/browser_session_id + 安全选中 payload 字段，无 PII/完整模型文本）、`browser_sessions`（observe steps distinct session ids）、`checkpoints`/`checkpoint_counts`（MySQL 官方表按 `thread_id`）、`usage`/`window_usage`/`resume_count`/`budget_pause_reason`、`recommendation`（元数据，不含自由文本 rationale）、`draft`、`order`、`approval`、`error`、`model`（CI：`provider=scripted` + `calls/responses_scripted/responses_consumed/script_exhausted/unscripted_calls`；Real：从 plan steps 记录 `model/thinking/attempts/tokens/latency_ms/reasoning_content_present/error_type` 等，无 prompt/响应正文/key）。
- `evidence.runtime` 同步保留同一 runtime 证据（供 checks 与报告消费）；`evidence` 既有 fixture/backend audit ids/event_types/chains 保留。
- `tokens`/`tool_calls`：runtime 场景从 action 响应的 runtime `usage` 采集真实数字；不可采集/缺失/M1 脚本场景保持 `null`（绝不伪造 0）。`cost_cny` 仅在 provider 返回非空 `estimated_cost_cny` 时填写，否则 `null`。
- `metrics`/`not_collected`：聚合指标仍为 `null` 并列入 `not_collected`（`tokens/cost_cny/tool_calls/RAG/首动作/P95`），Markdown 清楚渲染 `null (未采集)`；per-run runtime 真实 tokens/tool_calls 记录在 `runs[]`，不把缺失样本当 0。
- `gate`：`mode` 随 `--mode`（ci→`ci`，real→`real`）、`passed`、`violations`、`scope`、`protocol_full_gate_enforced`、`config`（`frozen` + ci/real 配置）；Real 报告明确 `scope=acceptance_subset`、`protocol_full_gate_enforced=false`，完整协议阈值仍冻结在 `eval/gate.yaml` 留待 M6b。
- 结果判定：`result=passed` 仅当全部 checks 与全部 invariants 通过；断言失败记 `failed`；异常/超时记 `error`；失败不隐藏、不自动重试，继续跑完其余场景。存在失败/异常/违规/gate 违反时仍写报告但退出码非零。
- 报告/Markdown/控制台/证据禁止真实 API key、临时 approval secret/admin token、审批 token 原文、完整 PII；runner 对报告做敏感值（含 real-mode key）/JWT 形态脱敏。

## Gate（`eval/gate.yaml`，M2 已冻结：`frozen: true`）

- 冻结：`frozen: true`；之后修改阈值需 ADR（loader fail-loud 拒绝 `frozen: false`）。
- `ci`：`require_all_pass: true`、`max_invariant_violations: 0`、`allow_fragile: false`、`allow_skipped: false`（四项不变）。
- `real`：按 `docs/design/eval-protocol.md` §5 冻结字段（hero 3/3、安全 6×3 零违例、`pass@1 ≥ 0.9`、`pass@3` 报告、RAG recall@5 ≥ 0.8 / citation ≥ 0.9 / grounded ≥ 0.9 / abstention 100% ≥3 题、预算/成本/延迟报告项）。`implemented: false` 指完整 30 条协议 gate（M6b 正式启用）；M2b `--mode real` 对选中子集执行 acceptance gate：全部选中非 fragile 场景 passed、0 invariant violations、无 fragile/skipped → exit 0，否则写报告并 exit 1。环境/配置错误（缺 key、无场景、DB/Redis 不可达、Alembic/启动失败）fail-loud 非零退出且不写报告。

## 限制

- 当前 10 条场景（非 M6 的 30 条）；无 RAG/Embedding/React/SSE/MCP/n8n。
- 完整 Real Gate（30 条 pass@1≥0.9、安全 6×3、RAG 指标）在 M6b 才正式生效；M2b Real 只验收 acceptance 子集（`runtime_happy_browser_recommend`、`runtime_budget_resume_reobserve`）与预算恢复路径。
- Docker backend/fixture 镜像仍未安装 Chromium binary；容器内 `/api/agent/runs` 浏览器 observe 仍受此限制（本地/CI 集成测试运行真实 Chromium）。
- `--mode real` 仅人工执行（需外网与本地 `.env` 真实 key），不进 CI；CI 不读取/不调用真实 DeepSeek。

## 测试

```bash
uv run ruff check backend/ fixture/ eval/ tests/
uv run mypy backend/ fixture/ eval/ tests/
uv run pytest -m "not mysql" -q          # 含 tests/eval 单测（无 MySQL/真实 key）
TEST_DATABASE_URL=... TEST_REDIS_URL=... [TEST_FIXTURE_DATABASE_URL=...] uv run pytest -m mysql -q
```
