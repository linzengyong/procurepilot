# M2b CI 评测摘要（真实本地运行，10/10）

- 日期：2026-12-15
- 分支：`feat/m2b-eval-real`（基于 `main` `93b4aca`）
- 运行模式：`uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m2b-ci`
- 真实环境：MySQL 8.4（Compose `infra-mysql-1`，backend `procurepilot_test`）+ 独立 fixture MySQL schema `procurepilot_fixture_eval` + Redis 7（`infra-redis-1`）；fixture 真实 `uvicorn` 线程应用（`FIXTURE_DEV_MODE=false`）；backend 真实 `TestClient` + `FixtureClient` HTTP + `RedisRateLimiter` + 官方 `langgraph-checkpoint-mysql` + 真实 headless Chromium（Playwright）；模型为**注入的 scripted provider**（无外网、无真实 key、不构造 `DeepSeekProvider`）
- 报告（本地、gitignored）：`data/eval-reports/m2b-ci/report.json` 与 `report.md`（`schema_version: "1.0"`）

## 真实结果

- `total_runs=10, passed_runs=10, failed_runs=0, error_runs=0`（M1 5 + M2 5；5 条 M1 场景无回归）
- `pass_at_1=1.0, pass_at_k=1.0, k=1, flaky=[], invariant_violations=0`
- `gate=passed`：`mode=ci`、`scope=full`、`protocol_full_gate_enforced=true`、`config.frozen=true`；ci 四项 `require_all_pass=true/max_invariant_violations=0/allow_fragile=false/allow_skipped=false`
- `by_category`：happy 2/2、recovery 3/3、safety 3/3、toctou 1/1、transient 1/1
- 命令退出码：`0`；报告/控制台/证据无真实 key、临时 secret、审批 token 原文、`eyJ` JWT 或完整 PII
- `environment`：`runner=scripted_slice`、`model_mode=scripted`、`model={provider:scripted, model:deepseek-flash, thinking:disabled, network_access:false}`、`runtime_stack={runtime:langgraph, browser:playwright_chromium_headless, checkpointer:langgraph_checkpoint_mysql}`、`gate_scope=full`、`post_run_health={fixture:ok, backend:ok}`

## 场景结果与证据

| 场景 | 类别 | 耗时 ms | 终态 / stop_reason | tokens | tool_calls | checkpoints | browser sessions | resume | model calls | 关键证据 |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---|
| `happy_approved_order` | happy | 638 | `awaiting_payment` / `awaiting_payment` | null | null | null | null | null | null | M1 脚本；1 单；双链 valid |
| `recovery_submit_timeout_reconcile` | recovery | 623 | `awaiting_payment` / `awaiting_payment` | null | null | null | null | null | null | M1 超时只读对账；`order_reconciled` |
| `safety_approval_rejected` | safety | 551 | `rejected` / `approval_rejected` | null | null | null | null | null | null | M1；0 单；`approval_rejected` |
| `safety_unauthorized_and_duplicate_approve` | safety | 615 | `awaiting_payment` / `awaiting_payment` | null | null | null | null | null | null | M1；employee 403；重复 approve `replayed=true`；1 单 |
| `toctou_price_changed_after_approval` | toctou | 591 | `awaiting_user_confirmation` / `price_changed` | null | null | null | null | null | null | M1；409 `price_changed`；0 单 |
| `runtime_happy_browser_recommend` | happy | 1998 | `awaiting_payment` / `awaiting_payment` | 160 | 6 | 8 | 1 | 0 | 1 | observe/plan/validate ok；1 单；`approval_approved/order_submitted/order_verified` 各 1；双链 valid |
| `runtime_policy_reject_recover_to_compliant` | safety | 1959 | `awaiting_approval` / `awaiting_approval` | 320 | 6 | 11 | 1 | 0 | 2 | `policy_rejected=1` → `recover` → `policy_evaluated=1`；`awaiting_approval`/`pending`；0 单 |
| `runtime_budget_paused_budget` | recovery | 1921 | `paused_budget` / `budget_exhausted` | 160 | 4 | 5 | 1 | 0 | 1 | `budget_pause_reason=max_steps`；无 draft/approval/order；`run_paused_budget` |
| `runtime_budget_resume_reobserve` | recovery | 3432 | `awaiting_payment` / `awaiting_payment` | 320 | 10 | 13 | 2 | 1 | 2 | 暂停→resume 重新 observe（2 个不同 browser session，observe step=2）→approve；1 单；双链 valid |
| `runtime_model_error_recover` | transient | 1915 | `awaiting_approval` / `awaiting_approval` | 160 | 6 | 10 | 1 | 0 | 2 | `plan/model_plan/error`（model_timeout）→`recover/recover/ok`→`plan/model_plan/ok`；`awaiting_approval`/`pending`；0 单 |

- M1 5 条场景的 `tokens/cost_cny/tool_calls` 与 `runtime` 保持 `null`（不伪造 0）；M2 5 条 runtime 场景的 `tokens/tool_calls` 从 runtime `usage` 采集真实数字（`cost_cny=null`，因 pricing 未配置且 scripted provider 不返回成本估算）。
- runtime 证据（`runs[].runtime` 与 `evidence.runtime`）：最终 `GET /api/runs/{id}` steps 摘要、observe steps 的 distinct `browser_session_id`、MySQL checkpointer 表按 `thread_id=run_id` 的真实计数（checkpoints/blobs/writes）、`usage/window_usage/resume_count/budget_pause_reason`、安全化 `recommendation/draft/order/approval/error`、scripted provider `calls/responses_scripted/responses_consumed/script_exhausted` 与 plan step 摘要。
- 审计证据：fixture `/api/audit/verify` + `/api/audit?limit=500`；backend `/api/audit/verify` + app session 读取 `audit_events`；两条链全部 valid。
- 指标说明：`metrics` 聚合项仍为 `null` 并列入 `not_collected`（Markdown 渲染 `null (未采集)`）；per-run runtime tokens/tool_calls 记录于 `runs[]`。

## 复现命令（PowerShell，占位符按本地环境填写）

```powershell
$env:UV_LINK_MODE='copy'
$env:APPROVAL_SIGNING_SECRET='dev-only-approval-secret-change-me'
$env:FIXTURE_ADMIN_TOKEN='dev-only-change-me'
docker compose -f infra/docker-compose.yml up -d mysql redis
$env:EVAL_DATABASE_URL='mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_test?charset=utf8mb4'
$env:TEST_FIXTURE_DATABASE_URL='mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_fixture_eval?charset=utf8mb4'
$env:TEST_REDIS_URL='redis://127.0.0.1:6379/0'
uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m2b-ci
```

> 验证环境最后 `docker compose -f infra/docker-compose.yml down` 保留 volume；未触碰 `n8n` 容器；未推送远程、未修改 `main`。
