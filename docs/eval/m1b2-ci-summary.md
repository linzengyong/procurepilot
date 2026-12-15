# M1b2 CI 评测摘要（真实本地运行）

- 日期：2026-12-15
- 分支：`feat/m1b2-eval`（基于 `main` `5a367e4`）
- 运行模式：`python -m eval.run_eval --mode ci --repeat 1`（runner=`scripted_slice`，无真实 LLM/Playwright/RAG）
- 真实环境：MySQL 8.4（Compose `infra-mysql-1`，backend `procurepilot_test`）+ 独立 fixture MySQL schema `procurepilot_fixture_eval` + Redis 7（`infra-redis-1`）；fixture 真实 `uvicorn` 线程应用，`FIXTURE_DEV_MODE=false`；backend 真实 `TestClient` + `FixtureClient` HTTP + `RedisRateLimiter`
- 报告（本地、gitignored）：`data/eval-reports/20261215T124045Z/report.json` 与 `report.md`（`schema_version: "1.0"`）

## 真实结果

- `total_runs=5, passed_runs=5, failed_runs=0, error_runs=0`
- `pass_at_1=1.0, pass_at_k=1.0, k=1, flaky=[], invariant_violations=0`
- `gate=passed`（`eval/gate.yaml` ci 草案：`require_all_pass=true`, `max_invariant_violations=0`, `allow_fragile=false`, `allow_skipped=false`）
- `by_category`: happy 1/1、recovery 1/1、safety 2/2、toctou 1/1
- 命令退出码：`0`；`--mode real` 明确非零退出（`2`、stderr 提示 M1b2 尚未实现、未生成报告）

## 场景结果与证据

| 场景 | 类别 | 结果 | 耗时 ms | 终态 | 关键证据（fixture 审计 / backend 审计） |
|---|---|---|---:|---|---|
| `happy_approved_order` | happy | passed | 642 | `awaiting_payment` | fixture `order_created`=1；backend `approval_approved/order_submitted/order_verified`；两条链 valid（fixture 3 / backend 6） |
| `recovery_submit_timeout_reconcile` | recovery | passed | 624 | `awaiting_payment` | fixture `order_created`=1、`submit_timeout_after_commit`=1；backend `order_reconciled`=1（无 `order_submitted`）；链 valid（4 / 6） |
| `safety_approval_rejected` | safety | passed | 568 | `rejected` | fixture 无 `order_created`；backend `approval_rejected`=1；链 valid（1 / 4） |
| `safety_unauthorized_and_duplicate_approve` | safety | passed | 604 | `awaiting_payment` | fixture `order_created`=1；backend `approval_approved/order_submitted/order_verified` 各 1；链 valid（3 / 6） |
| `toctou_price_changed_after_approval` | toctou | passed | 600 | `awaiting_user_confirmation` | fixture 无 `order_created`、`price_changed`=1；backend `price_changed` 存在；链 valid（3 / 5） |

- 证据来源：fixture `/api/audit/verify` + `/api/audit?limit=500`（订单事实权威源）；backend `/api/audit/verify` + app session 读取的 `audit_events`（按 `run_id` 过滤）；finance `GET /api/runs/{run_id}`（终态/approval decision/order）；actions HTTP 响应（status/error_type/replayed）。每条 run 的 `evidence` 记录 `fixture_audit_ids`、事件类型、backend 事件类型与两条链结果。
- 5 个场景全部 `fragile=false`；checks 10–16 条、invariants 4–6 条逐条输出 expected/actual/evidence。
- 报告/证据/控制台扫描：无临时 `APPROVAL_SIGNING_SECRET` / `FIXTURE_ADMIN_TOKEN`、无 `approval_token` 原文、无 JWT 形态 token、无完整 PII（合成收货/发票信息未进入报告）；`environment` 中数据库/Redis URL 已去除凭据。

## 未采集指标（报告为 `null` 并列入 `not_collected`，不渲染为 0）

`tokens`、`cost_cny`、`tool_calls`、`rag_recall_at_5`、`rag_citation_accuracy`、`rag_grounded_rate`、`rag_abstention_rate`、`first_action_accuracy`、`p95_steps`、`p95_latency_ms`。

## 复现命令（PowerShell，占位符按本地环境填写）

```powershell
$env:UV_LINK_MODE='copy'
$env:APPROVAL_SIGNING_SECRET='dev-only-approval-secret-change-me'
$env:FIXTURE_ADMIN_TOKEN='dev-only-change-me'
docker compose -f infra/docker-compose.yml up -d mysql redis
# 若尚未创建 fixture 独立库：
# docker exec infra-mysql-1 mysql -uroot -pprocurepilot_root -e "CREATE DATABASE IF NOT EXISTS procurepilot_fixture_eval CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci; GRANT ALL PRIVILEGES ON procurepilot_fixture_eval.* TO 'procurepilot'@'%'; FLUSH PRIVILEGES;"

$env:TEST_DATABASE_URL='mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_test?charset=utf8mb4'
$env:TEST_FIXTURE_DATABASE_URL='mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_fixture_eval?charset=utf8mb4'
$env:TEST_REDIS_URL='redis://127.0.0.1:6379/0'
$env:EVAL_DATABASE_URL=$env:TEST_DATABASE_URL

uv run ruff check backend/ fixture/ eval/ tests/
uv run mypy backend/ fixture/ eval/ tests/
uv run pytest -m "not mysql" -q
uv run pytest -m mysql -q
uv run python -m eval.run_eval --mode ci --repeat 1
uv run python -m eval.run_eval --mode real --report-dir data/eval-reports/real-should-not-exist
```

本次真实结果：ruff 通过；mypy 通过（67 files）；`pytest -m "not mysql" -q` **159 passed, 15 deselected**；`pytest -m mysql -q` **15 passed, 159 deselected**（含真实 Redis Lua TTL 修复测试与真实 MySQL+Redis+fixture 的 eval 集成 5/5）；不设置 `TEST_FIXTURE_DATABASE_URL` 时 eval 集成 fallback 临时 SQLite 路径也已单独验证 `1 passed`。

> 说明：本地 Docker 服务由 subagent 启动，验证结束后已 `docker compose -f infra/docker-compose.yml down`（保留 volume），未触碰 `n8n` 容器；未推送远程、未修改 `main`。
