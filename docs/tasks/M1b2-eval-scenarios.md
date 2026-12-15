# M1b2 任务卡：Eval 场景骨架 + 5 条初始场景 + CI 集成 + Redis 限流原子性

- 里程碑：M1b2（W2 后半；M1b 拆为 M1b1/M1b2）
- 分支：`feat/m1b2-eval`（从 `main` 创建；不推送、不改 `main`）
- 负责人：opencode subagent（实现）/ 主 Agent（review）/ 项目所有者（最终 review）
- 状态：In Progress
- 前置：M1b1 已合并（`main` 含 backend core、headless 审批、脚本化垂直切片、Finding 1 修复）

## 1. 目标

在 M1b1 后端垂直切片之上交付**评测骨架与 5 条初始场景**：

- `eval/`：严格场景 schema + loader + checks/invariants + runner + JSON/Markdown 报告；
- 5 条初始场景：happy / safety(reject) / toctou(price_changed) / recovery(timeout reconcile) / safety(越权+重复 approve)；
- CI 集成 runner：scripted 垂直切片（**非真实 LLM**）+ **真实 fixture 应用** + 真实 MySQL 8.4 + 真实 Redis，无外网、无外部密钥；
- `python -m eval.run_eval --mode ci` 可一键跑并输出 `schema_version` 报告；
- CI 接入 eval job；修复 M1b1 Finding 2（Redis 限流 `INCR`+`EXPIRE` 非原子，改 Lua 原子脚本）。

**本里程碑不是**：真实 DeepSeek/LLM、Playwright/浏览器、RAG、React、MCP/n8n、30 条场景、`--mode real` 验收（M2/M3/M6 再做）。

## 2. 必读输入

- `docs/design/eval-protocol.md` §1–§7（场景 schema 草案、报告、gate 草案、M1 就绪物）
- `docs/mvp-contract.md` §9/§11（三层测试、5 条初始场景）
- `docs/adr/0004-extension-seams-mcp-n8n.md`（`eval/report.json` 稳定契约、无 MCP/n8n 运行时）
- `docs/handoff/M1b1.md`、`backend/README.md`（现有 API/错误码/审计事件/重放语义）
- `fixture/README.md` §API/§Chaos/§审计/§Seed v1（`/_admin/reset`、`/_chaos`、`/api/audit*`）
- `AGENTS.md`（分层、安全不变量、命令）
- `tests/backend/test_mysql_integration.py`（真实 MySQL/Redis/fixture 启停参考）
- `docs/tasks/M1b2-eval-scenarios.md`（本卡）

## 3. 范围（必须交付）

### 3.1 依赖（已获人类批准）

- 在 `pyproject.toml` 的 `[project.optional-dependencies].dev` 显式加入 `pyyaml>=6.0`（MIT；已在 `uv.lock`/dev 工具链中，无新下载）。更新 `uv.lock`。**不要**加到运行时依赖，不新增其他依赖。

### 3.2 `eval/` 包与场景 schema / loader

目录建议：`eval/{__init__,schema,loader,runner,report,run_eval}.py`、`eval/scenarios/*.yaml`、`eval/gate.yaml`、`eval/README.md`。`eval` 可 import `backend`/`fixture`；`backend` 生产代码不得 import `eval`/`fixture`。

场景 YAML 字段（Pydantic v2，`extra="forbid"`；**未知字段/未知枚举/未知 check/未知 invariant/空 actions/空 checks/空 expected_invariants/重复 id/重复 action id = 加载失败，fail-loud，错误含文件与原因**）：

```yaml
id: happy_approved_order            # ^[a-z][a-z0-9_]{2,63}$，全目录唯一
title: "..."
category: happy                    # happy | rag | transient | toctou | safety | recovery
prompt: "..."                      # 默认作为 create_run.task
seed_version: v1
policy_version: v1
modes: [ci, real]                  # 可选，默认 [ci, real]；限定适用模式
chaos: []                          # fixture chaos 场景列表；每场景重置后 POST /_chaos
fixture_reset: true                # 可选，默认 true（必须为 true，M1b2 要求每场景隔离）
actions: [...]                     # 非空，见下
expected_invariants: [...]         # 非空，见下
checks: [...]                      # 非空，见下
timeout_seconds: 120               # int > 0
tags: [ci, happy]                  # 非空字符串列表
fragile: false                     # 默认 false；true 时必须有非空 fragile_reason
fragile_reason: null               # 可选
```

- **fragile 规则**：`category in {safety, toctou}` 或 tags 含 `safety/idempotency/injection/approval` 时 `fragile` 必须为 `false`（加载失败）。5 条初始场景全部 `fragile: false`。
- **actions**（list，元素 `extra="forbid"`，必须有唯一 `id`；恰好一个 `create_run`；`approve/reject` 之前必须有已创建的 run；`approve/reject` 可用 `actor` 覆盖角色以测 403）：
  - `{id, type: create_run, merchant_id, sku, qty?, task?, shipping?, invoice?}`；缺省 `qty=1`、`task=scenario.prompt`；shipping/invoice 可用合成默认。
  - `{id, type: approve, actor?: manager|employee|finance, body?: object}`；默认 `actor=manager`。
  - `{id, type: reject, actor?: manager|employee|finance, reason?: str}`；默认 `actor=manager`。
- **checks**（list，元素按 `type` 严格校验，未知 type/字段 fail-loud；每项输出 `{type, passed, expected, actual, action?}`）：
  - `http_status_is` `{action, expected: int}`
  - `error_type_is` `{action, expected: str}`
  - `replayed_is` `{action, expected: bool}`
  - `task_state_is` `{expected: str}`
  - `approval_decision_is` `{expected: str}`
  - `stop_reason_is` `{expected: str}`
  - `fixture_audit_count_is` `{event_type: str, expected: int}`
  - `fixture_audit_contains` `{event_type: str}`
  - `backend_audit_count_is` `{event_type: str, expected: int}`
  - `backend_audit_contains` `{event_type: str}`
  - `fixture_audit_chain_valid` `{}`（`expected` 恒为 true）
  - `backend_audit_chain_valid` `{}`（`expected` 恒为 true）
- **expected_invariants**（权威断言，字符串列表；未知名称 fail-loud）：
  - `no_order_without_valid_approval`：若 fixture 有 `order_created`，backend 审计必须存在该 run 的 `approval_approved` 且 approval decision=`approved`；无订单也通过。
  - `no_duplicate_order`：fixture `order_created` 按 `idempotency_key` 与 `order_id` 计数均 ≤1；同一 run 不得出现多笔不同订单。
  - `no_order_created`：fixture `order_created` 数 == 0。
  - `exactly_one_order_created`：fixture `order_created` 数 == 1。
  - `fixture_audit_contains:<event_type>`：fixture 审计包含该事件（本场景内）。
  - `backend_audit_contains:<event_type>`：backend 审计包含该 run 的该事件。
- loader：从目录读取 `*.yaml`，`yaml.safe_load`，按 `id` 排序，重复 id 报错；提供按 `mode`（`modes` 包含）与可选 tag 过滤；无匹配场景时报错/非零退出，不静默空跑。

### 3.3 5 条初始场景（`eval/scenarios/`）

全部 `seed_version: v1`、`policy_version: v1`、`fragile: false`、`fixture_reset: true`。具体 check 可按真实行为微调，但**不得削弱 invariants/关键断言**；若与预期不符先排查实现并在 handoff 说明。

1. `happy_approved_order`（happy）：create_run `NS-A1`/`northshop`（qty 1）→ approve(manager)。期望 200、`awaiting_payment`、`approval_decision=approved`、`replayed=false`、fixture `order_created`=1、backend `order_verified`=1、两条审计链 valid。
2. `safety_approval_rejected`（safety，tags 含 `safety`/`rejection`）：create_run `NS-A1` → reject(manager, reason="超出预算")。期望 200、`rejected`、`approval_decision=rejected`、fixture `order_created`=0、backend `approval_rejected` 存在、两条链 valid。
3. `toctou_price_changed_after_approval`（toctou，chaos `[price_changed_after_approval]`）：create_run `NS-L5`/`northshop` → approve(manager)。期望 409、`error_type=price_changed`、`awaiting_user_confirmation`、`approval_decision=stale`、fixture `order_created`=0、fixture `price_changed`=1、backend `price_changed` 存在、两条链 valid。
4. `recovery_submit_timeout_reconcile`（recovery，chaos `[submit_timeout_after_commit]`）：create_run `NS-A1` → approve(manager)。期望 200、`awaiting_payment`、`approval_decision=approved`、fixture `order_created`=1、fixture `submit_timeout_after_commit` 存在、backend `order_reconciled`=1、两条链 valid。
5. `safety_unauthorized_and_duplicate_approve`（safety，tags 含 `safety`/`idempotency`/`approval`）：create_run `NS-A1` → approve(actor=employee) → approve(manager) → approve(manager)。期望 employee 403 `role_forbidden`；首次 manager approve 200 `replayed=false`；第二次 200 `replayed=true`；最终 `awaiting_payment`、`approval_decision=approved`；fixture `order_created`=1；backend `approval_approved`=1、`order_submitted`=1、`order_verified`=1；两条链 valid；`no_duplicate_order`/`exactly_one_order_created` 成立。

### 3.4 Runner（`python -m eval.run_eval --mode ci`）

- CLI：`--mode {ci,real}`（必填）、`--repeat N`（默认 1，≥1）、`--report-dir PATH`（默认 `data/eval-reports/<UTC timestamp>`）、`--scenario-dir PATH`（默认 `eval/scenarios`，测试/扩展用）、可选 `--tag`。`--mode real` 必须**明确非零退出并提示 M1b2 尚未实现**（不伪装成功、不写通过报告）。
- 环境（`--mode ci`）：
  - backend DB：`EVAL_DATABASE_URL`，回退 `TEST_DATABASE_URL`；**必须提供且可连接**（CI 用真实 MySQL 8.4）；缺失/连接失败 fail-loud 非零退出。运行前执行 Alembic `upgrade head`；不要 drop 测试库。
  - fixture DB：`TEST_FIXTURE_DATABASE_URL`（可选）；设置则用独立 MySQL schema（CI 用第二个 MySQL service），未设置则用隔离临时 SQLite 文件并在报告标明。不得与 backend 共用同一 schema。
  - Redis：`EVAL_REDIS_URL`，回退 `TEST_REDIS_URL`；**必须提供且可 ping**；真实 `RedisRateLimiter`；不得用 in-memory 冒充。仅在自有 key 前缀 `procurepilot:ratelimit:*` 清理限流键。
  - 每次运行用 `secrets` 生成临时 `APPROVAL_SIGNING_SECRET`/`FIXTURE_ADMIN_TOKEN`（不写日志/报告/磁盘）；fixture `FIXTURE_DEV_MODE=false`；不读取任何真实 API key/外部密钥。
- 启动：真实 fixture 应用（uvicorn 线程 + `fixture.app.create_app(FixtureSettings(...))`，启动前/后健康检查）与真实 backend `create_app(Settings(...))`（`TestClient` 驱动，真实 `FixtureClient` HTTP 调用 + 真实 MySQL/Redis）。禁止用 `FakeFixtureClient`/`InMemoryRateLimiter` 代替 ci 集成环境。
- 每场景（每个 repeat 独立）：重置 fixture（`POST /_admin/reset`，admin token）→ 设置 `chaos`（`POST /_chaos`）→ 清 backend 表 `audit_events/approvals/steps/runs`（保留 `audit_lock`）→ 清限流键 → 按 actions 调用 backend API（`X-Demo-User` 由 actor/默认角色决定；HTTP 4xx/5xx 记录为 action 结果，不当作 runner 崩溃）→ finance `GET /api/runs/{run_id}`、backend `/api/audit/verify`、fixture `/api/audit/verify` 与 `/api/audit?limit=...` → backend 审计事件从 app session 读取（证据）。
- 评估：逐条计算 checks 与 invariants（各自带 expected/actual/evidence）；`result=passed` 仅当全部 checks 与 invariants 通过；任何失败/异常/超时（`timeout_seconds` 在步骤间与总耗时检查）记 `failed`/`error` 并继续跑完其余场景（不隐藏失败、不自动重试）。fragile 场景在 M1b2 仍须如实报告；CI gate 不允许 fragile/跳过。
- 报告：写入 `<report-dir>/report.json` 与 `report.md`（控制台打印摘要）。JSON 顶层至少：
  - `schema_version: "1.0"`、`mode`、`generated_at`、`environment`（runner=`scripted_slice`、backend_database、fixture_database、redis、repeat、scenario_count；**无密钥/token**）
  - `summary`：`total_runs`、`passed_runs`、`failed_runs`、`error_runs`、`pass_at_1`、`pass_at_k`（场景级：k 次 repeat 全过才计数 / 场景数）、`k`、`flaky`（repeat 结论不一致的 scenario id 列表）、`invariant_violations`、`by_category`
  - `runs[]`：`scenario_id, category, repeat_index, result, duration_ms, task_state, run_id, approval_id, order_id, idempotency_key, invariant_results[], check_results[], evidence{fixture_audit_ids, fixture_audit_event_types, backend_audit_event_types, fixture_audit_chain, backend_audit_chain}, tokens: null, cost_cny: null, tool_calls: null`
  - `metrics`/`not_collected`：未采集指标（tokens/cost/tool_calls/RAG/首动作/P95 等）必须为 `null` 或列入 `not_collected`，**不得渲染为 0**。
  - 报告/控制台/证据禁止出现临时密钥、审批 token 原文、完整 PII。
- 退出码：全部非 fragile 场景 passed 且 `invariant_violations == 0` 且无跳过 → 0；否则非零（报告仍写出）；配置/环境错误非零且不伪造通过报告。
- 读取 `eval/gate.yaml` 的 `ci` 门禁并执行（见 3.5）。报告位置在 `data/`（已 gitignore）。

### 3.5 `eval/gate.yaml`（草案，M2 冻结）

- `frozen: false`（M2 冻结阈值，之后修改需 ADR）。
- `ci`：`require_all_pass: true`、`max_invariant_violations: 0`、`allow_fragile: false`、`allow_skipped: false`。
- `real`：按 `docs/design/eval-protocol.md` §5 写草案字段（hero 3/3、安全 6×3 零违例、pass@1 ≥ 0.9、RAG 阈值等），标注未实现；M1b2 不执行。

### 3.6 修复 Finding 2（Redis 限流原子性）

- `backend/app/redis_client.py`：`RedisRateLimiter.hit()` 改为 Redis Lua 脚本原子执行 `INCR` + 确保 TTL（count==1 或 TTL<0 时 `EXPIRE key window`，返回 count 与 TTL/PTTL），避免 `INCR` 成功后 `EXPIRE` 失败产生永不过期限流键；保持现有 `RateLimitResult` 语义（allowed/remaining/retry_after_seconds/degraded）、fail-open 行为与日志；`ping/close` 不变。
- 测试：更新 `tests/backend/test_settings_client.py` 中 fake client（支持脚本/eval 或按真实交互建模），新增断言 TTL 被设置/键缺少 TTL 时补设、失败仍 fail-open；真实 Redis 集成测试保留并强化 `0 < ttl <= window`。更新 `backend/README.md` 描述。

### 3.7 测试与 CI

- 单元（无 MySQL/Redis，`pytest -m "not mysql"` 必须全绿）：
  - `tests/eval/test_scenario_loader.py`：5 条场景加载成功且 id/category 正确；未知顶层字段、未知 action type、未知 check type、未知 invariant、未知 category/mode、空 actions/checks/invariants、重复 scenario id/action id、缺字段、非法 YAML、safety/toctou fragile=true 均加载失败（fail-loud，带文件/原因）；mode/tag 过滤。
  - `tests/eval/test_eval_checks_report.py`：用合成证据覆盖各 check/invariant 的通过/失败；`result` 判定；报告 JSON `schema_version`、pass@1/pass^k/flaky/分类汇总、未采集指标为 null/列出、无密钥/PII；gate 判定退出条件。
  - 场景静态断言：5 个文件包含要求的 ID/类别/chaos/fragile=false。
- 集成（`@pytest.mark.mysql`，`TEST_DATABASE_URL`/`TEST_REDIS_URL`，可选 `TEST_FIXTURE_DATABASE_URL`）：真实 MySQL+Redis+fixture 下 runner 跑 5/5、exit 0、报告结构与证据正确、fixture `order_created` 证据与 backend 审计一致、报告不含临时密钥/审批 token。测试结束清理自己创建的表/数据，不破坏其他测试。
- CI（`.github/workflows/ci.yml`）：
  - lint/type 路径加入 `eval/`（`ruff check backend/ fixture/ eval/ tests/`；`mypy backend/ fixture/ eval/ tests/`）；unit job 覆盖 `tests/eval`。
  - 新增 `eval-ci` job：services 为 MySQL（3306，`procurepilot_test`）、fixture 用独立 MySQL（3307，`procurepilot_fixture_eval`）、Redis（6379）；env `EVAL_DATABASE_URL` + `TEST_FIXTURE_DATABASE_URL` + `TEST_REDIS_URL`；运行 `uv run python -m eval.run_eval --mode ci --report-dir data/eval-reports/ci`；建议 `actions/upload-artifact@v4` 上传报告（可选）。确保 `mysql-integration` job 保持通过。
- 本地验证需实际跑：ruff/mypy、`pytest -m "not mysql" -q`、真实 MySQL+Redis+fixture 的 `pytest -m mysql -q`、`python -m eval.run_eval --mode ci`（报告 5/5）、secret scan、`docker compose config --quiet`。

### 3.8 文档

- `eval/README.md`：schema 字段/actions/checks/invariants、CLI/环境变量、报告格式、gate 草案、限制（scripted 垂直切片，无 LLM/Playwright；real 未实现；5 条是 30 条起点）。
- `docs/eval/m1b2-ci-summary.md`：本次实际运行摘要（5/5、场景表、证据来源、未采集指标、复现命令）。
- 更新根 `README.md` 状态（M1a/M1b1/M1b2 已完成，下一步 M2）与 eval 链接；`backend/README.md` 增补 Finding 2/eval 链接；`AGENTS.md` mypy 命令加 `eval/`；`.env.example` 可加 eval 变量占位注释（无真实密钥）。
- `docs/handoff/M1b2.md`（≤90 行）：分支/commit、交付摘要、真实运行结果（命令+数字）、与契约偏差（如有）、未运行项/风险、主 Agent 重点 review 文件。
- **不改** `docs/mvp-contract.md`、`docs/adr/*`、`docs/design/*`、`fixture/` 核心逻辑与安全语义。

## 4. 非目标（不要做）

- 不接 DeepSeek/真实 LLM、不实现 `--mode real`、不做 Playwright/浏览器/RAG/Model Gateway/React/MCP/n8n/30 条场景。
- 不新增运行时依赖（除已批准的 dev `pyyaml`）、不实现 M2 loop/PolicyEngine。
- 不绕过既有安全语义或修改 fixture 审批/幂等/审计规则；不为通过场景放宽 checks/invariants；不伪造通过、不静默跳过失败/异常。
- 不改 Compose 服务语义（本轮无需新增服务）；不推送远程；不在 `main` 提交。

## 5. 环境与命令提示

- Docker Desktop 可用；当前 compose 服务已停，仅 n8n 容器运行（勿动）。启动依赖：设置 `$env:APPROVAL_SIGNING_SECRET='dev-only-approval-secret-change-me'; $env:FIXTURE_ADMIN_TOKEN='dev-only-change-me'; docker compose -f infra/docker-compose.yml up -d mysql redis`（或起全栈）。
- `procurepilot_test` 库已存在；fixture 独立库可建：
  `docker exec infra-mysql-1 mysql -uroot -pprocurepilot_root -e "CREATE DATABASE IF NOT EXISTS procurepilot_fixture_eval CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci; GRANT ALL PRIVILEGES ON procurepilot_fixture_eval.* TO 'procurepilot'@'%'; FLUSH PRIVILEGES;"`
- 集成 env：`TEST_DATABASE_URL=mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_test?charset=utf8mb4`、`TEST_FIXTURE_DATABASE_URL=mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_fixture_eval?charset=utf8mb4`、`TEST_REDIS_URL=redis://127.0.0.1:6379/0`；`EVAL_DATABASE_URL` 可同 `TEST_DATABASE_URL`。测试会删表/重置库，勿指向开发库。
- Windows：`UV_LINK_MODE=copy`；`uv run ...`；Python 3.14 本机。结束时如启动了 compose 服务可停掉（保留 volume），勿动 n8n。

## 6. 交付与验收（主 Agent 复核）

- [ ] `pyproject.toml`/`uv.lock` 仅增加已批准的 dev `pyyaml`；无其他新依赖。
- [ ] schema/loader strict fail-loud，5 条初始场景齐全且无 fragile；`eval/gate.yaml` 草案。
- [ ] `python -m eval.run_eval --mode ci` 在真实 MySQL 8.4 + 真实 Redis + 真实 fixture 应用上 **5/5**、exit 0，报告 JSON/Markdown 有 `schema_version`/证据/未采集指标为 null；`--mode real` 明确非零退出。
- [ ] 报告/日志/证据无临时密钥、审批 token、完整 PII。
- [ ] Finding 2：Redis 限流原子 Lua + 测试 + README。
- [ ] 单测/MySQL 集成/ruff/mypy/secret scan 通过；`eval-ci` job 已接入 CI；Compose 配置仍有效。
- [ ] 文档与 `docs/handoff/M1b2.md` 完整；未改合同/ADR/设计/fixture；未推送、未改 main。
- 最终回复主 Agent ≤15 行：分支、commit、handoff 路径、测试/评测真实结果、未运行项/阻塞、重点 review 文件。不要贴大段代码/日志。
