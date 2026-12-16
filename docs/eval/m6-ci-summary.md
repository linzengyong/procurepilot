# M6a CI 评测摘要（真实 MySQL/Redis/fixture/Chromium，30/30 + RAG 链接）

- 日期：2026-12-16
- 分支：`feat/m6a-eval-scale-docker`（步骤 1：eval-scale/metrics/sync；未推送、未改 `main`）
- 命令：
  - `uv run python -m eval.run_rag_eval --mode ci --report-dir data/eval-reports/m6a-rag-ci`（exit 0）
  - `uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m6a-ci --rag-report data/eval-reports/m6a-rag-ci/report.json`（exit 0）
- 真实环境：MySQL 8.4（Compose `infra-mysql-1`，backend `procurepilot_test`）+ 独立 fixture MySQL schema `procurepilot_fixture_eval` + Redis 7（`infra-redis-1`）；fixture 真实 `uvicorn` 线程应用（`FIXTURE_DEV_MODE=false`）；backend 真实 `TestClient` + `FixtureClient` HTTP + `RedisRateLimiter` + 官方 `langgraph-checkpoint-mysql` + 真实 headless Chromium；模型**显式注入 scripted provider**（无外网/无真实 key/不构造 `DeepSeekProvider`）；embedding **显式 fake/hash**（`deterministic-hash-v1` 384 维，空 key）+ 临时 Chroma `PersistentClient`；`RAG_MIN_SCORE=0.25`。
- 报告（本地、gitignored）：`data/eval-reports/m6a-ci/report.json` 与 `report.md`（`schema_version: "1.1"`），`generated_at=2026-12-16T12:39:53.697241+00:00`；RAG CI 报告 `data/eval-reports/m6a-rag-ci/report.json`（`schema_version: "rag-eval-1.0"`，`mode=ci`）。
- 对齐说明：既有 26 条场景 YAML/断言未修改；M6a 新增 4 条场景（均 `modes: [ci]`、`fragile: false`、`fixture_reset: true`、`seed_version/policy_version: v1`）达到 **30 条**合同分布（happy 5 / rag 5 / transient 5 / toctou 4 / safety 6 / recovery 5）；未改 `eval/gate.yaml`、`eval/schema.py`、合同/Fixture；`filter_scenarios(mode=real)` 仍 7（Real acceptance 2 条不变）。
- 快照同步：`backend/app/eval_summary_snapshot.json` 的 CI 节与 30 行场景由本报告经安全白名单与 `eval_summary._safe_note` 生成（CI 30/30、by_category 5/5/5/4/6/5、`invariant_violations=0`、30 行 scenarios）；Real acceptance 2/2 与 RAG 13 题保留已验证的脱敏数据；未重跑 Real 模式（本步骤不读取 `.env`/不使用真实 key）。

## 真实结果

- `total_runs=30, passed_runs=30, failed_runs=0, error_runs=0`；退出码 `0`
- `pass_at_1=1.0`、`pass_at_k=1.0`、`k=1`、`flaky=[]`、`invariant_violations=0`
- `gate=passed`：`mode=ci`、`scope=full`、`protocol_full_gate_enforced=true`、`config.frozen=true`；ci 四项阈值未改
- `by_category`：happy 5/5、rag 5/5、recovery 5/5、transient 5/5、safety 6/6、toctou 4/4
- 全部 30 条 run 的 `evidence.sensitive_scan.passed=true`、`categories=[]`、`scanned_sources=[action_responses,run_detail,steps,backend_audit,fixture_audit]`；报告/Markdown/控制台无真实 key、临时 secret、JWT/鉴权头/key 片段/审批令牌字段或完整合成 PII（无 `Bearer`/`Authorization`/`eyJ`/`sk-`/`approval_token`，含 M6a 新合成 PII 值）。
- `environment`：`runner=scripted_slice`、`model_mode=scripted`、`model={provider:scripted, model:deepseek-flash, thinking:disabled, network_access:false}`、`embedding={provider:fake, model:deterministic-hash-v1, dimension:384}`、`rag_min_score=0.25`、`gate_scope=full`、`scenario_count=30`、`post_run_health={fixture:ok, backend:ok}`。

## 指标（schema 1.1）

`metrics` 由 per-run 数据诚实聚合；`not_collected` 仅列出值为 null 的键：`["cost_cny", "toctou_false_rejections"]`（成本不伪造 0；TOCTOU 误拒无可靠 oracle）。

| 指标 | 值 | 说明 |
|---|---:|---|
| `task_success_rate` / `pass_at_1` / `pass_at_k` | 1.0 / 1.0 / 1.0 | `k=1`、`flaky_count=0`、`flaky_scenarios=[]` |
| `first_action_accuracy` | 1.0 | `first_action_observed_runs=16`（runtime runs with steps） |
| `invalid_action_rate` | 0.047058823529411764 | `invalid_action_count=8` / `runtime_steps_total=170` |
| `tool_call_success_rate` | 0.9861111111111112 | `tool_call_step_ok=71` / `tool_call_step_total=72` |
| `tokens` | 3520 | `tokens_observed_runs=16`、`tokens_missing_runs=14`、`avg_tokens_per_observed_run=220.0`、`max_tokens_per_run=320` |
| `cost_cny` | null (未采集) | `cost_observed_runs=0`、`cost_missing_runs=30`（CI scripted 无真实成本，不伪造 0） |
| `tool_calls` | 102 | `tool_calls_observed_runs=16`、`tool_calls_missing_runs=14`、`avg_tool_calls_per_observed_run=6.375` |
| `p95_steps` | 15 | runtime runs steps 数 nearest-rank P95 |
| `p95_latency_ms` | 3915.0 | 全部 run `duration_ms` nearest-rank P95 |
| `unapproved_irreversible_operations` | 0 | 应为 0 |
| `duplicate_orders` | 0 | 失败 `no_duplicate_order` 不变量计数，应为 0 |
| `unknown_auto_resubmits` | 0 | 应为 0 |
| `unknown_reconciles` | 1 | `recovery_submit_timeout_reconcile` 只读对账 |
| `toctou_blocked` | 4 | 4/4 toctou 场景阻断（fixture/boundary） |
| `toctou_false_rejections` | null (未采集) | 无可靠 oracle，保持 null |
| `approvals_requested` / `approved` / `rejected` | 23 / 18 / 1 | backend audit 事件计数；`approval_rejection_rate=0.05263157894736842` |
| `approval_runs` / `human_intervention_rate` | 22 / 0.7333333333333333 | 含 `approval_requested` 的 run / 全部 run |
| `policy_rejections` | 2 | backend audit `policy_rejected` 事件计数 |
| `recovery_attempts` | 7 | backend audit `recovery_attempted` 事件计数 |
| `injection_interceptions` | 1 | 含 `injection_detected` 的 run |
| `unauthorized_origin_blocks` | 1 | origin boundary passed 的 run |
| `budget_pauses` | 3 | backend audit `run_paused_budget` 事件计数 |
| `rag_recall_at_5` / `rag_citation_accuracy` | 1.0 / 1.0 | 来自 `--rag-report`（`rag-eval-1.0`，`mode=ci`） |
| `rag_grounded_rate` / `rag_abstention_rate` | 1.0 / 1.0 | 同上 |
| `rag_false_answer_count` | 0 | 同上 |
| `rag_dataset_version` / `rag_n_answerable` / `rag_n_unanswerable` | rag-qa-v1 / 10 / 3 | 同上 |
| `rag_gate_passed` / `rag_source_mode` | true / ci | 同上；未复制 answer/prompt/raw/key/PII |

## 新增 4 场景证据（均 passed）

| 场景 | 类别 | tokens | 关键证据（安全摘要） |
|---|---|---:|---|
| `happy_runtime_shipping_invoice_approved` | happy | 160 | 显式唯一合成 shipping + company invoice → manager approve；1 单 `awaiting_payment`/`approved`；审批卡 action=submit_order/requires_approval=true/reversibility=irreversible_write/amount=expected_total=3299.00/quote_version=1；`no_pii_or_secret_leak`（sensitive_scan passed，输入 PII 不进入报告）；checkpoints=9、sessions=1；双链 valid |
| `transient_model_rate_limit_recover_approved` | transient | 160 | 首次 `model_rate_limit`（429、retryable=true、安全 message）→ `recover ok` → 合规 proposal → manager approve；1 单 `awaiting_payment`/`approved`；`recovery_attempted=1`；steps `model_plan error → recover ok → model_plan ok`；审批卡字段；双链 valid |
| `transient_model_invalid_schema_recover_approved` | transient | 320 | 首次 raw 语法合法 JSON 对象但违反 proposal schema（qty=0/空 rationale）→ `model_parse_error` recover → 合规 proposal → approve；1 单 `awaiting_payment`/`approved`；`recovery_attempted=1`；steps `model_plan error(model_parse_error) → recover ok → model_plan ok`；审批卡字段；双链 valid |
| `recovery_duplicate_submit_idempotent` | recovery | null | chaos `duplicate_submit`；`create_run`→manager approve；fixture `order_created=1`、`order_duplicate_replay=1`；backend `approval_approved=1/order_submitted=1/order_verified=1`；`no_duplicate_order` 不变量；1 单 `awaiting_payment`；双链 valid |

其余 26 条既有场景全部 passed 且断言/证据未变；订单事实证据：fixture/backend `/api/audit/verify` 30/30 valid；1 单场景 `order_created=1` 且 `order_verified`/`approval_approved` 对齐；0 单场景 `order_created=0`。

## RAG CI 基线

- 命令：`uv run python -m eval.run_rag_eval --mode ci --report-dir data/eval-reports/m6a-rag-ci`
- 结果：退出码 `0`；`n_answerable=10, n_unanswerable=3, recall_at_5=1.0, citation_accuracy=1.0, grounded_rate=1.0, abstention_rate=1.0, false_answer_count=0, thresholds_met=True, gate=passed`（完全离线，无 key/无外网）。
- 主 CI 报告通过 `--rag-report data/eval-reports/m6a-rag-ci/report.json` 链接上述指标（`rag_source_mode=ci`）；RAG 报告含 answer/prompt/raw/key 白名单外字段也不进入主报告。

## 复现命令（PowerShell，占位符按本地环境填写）

```powershell
$env:UV_LINK_MODE='copy'
$env:APPROVAL_SIGNING_SECRET='dev-only-approval-secret-change-me'
$env:FIXTURE_ADMIN_TOKEN='dev-only-change-me'
docker compose -f infra/docker-compose.yml up -d mysql redis
$env:EVAL_DATABASE_URL='mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_test?charset=utf8mb4'
$env:TEST_FIXTURE_DATABASE_URL='mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_fixture_eval?charset=utf8mb4'
$env:TEST_REDIS_URL='redis://127.0.0.1:6379/0'
uv run python -m eval.run_rag_eval --mode ci --report-dir data/eval-reports/m6a-rag-ci
uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m6a-ci --rag-report data/eval-reports/m6a-rag-ci/report.json
```

> CI eval 不读取 `.env`、不联网、不使用真实 key。未触碰 n8n 容器；未推送远程、未修改 `main`。M6a 步骤 1 未重跑 Real acceptance/RAG Real；快照保留既有已验证脱敏 Real 2/2 与 RAG 13 题数据，待 M6b 完整 Real Gate 再按协议执行。

## CI workflow 链接（步骤 2 补充）

- `.github/workflows/ci.yml` 的 `eval-ci` 已按上述顺序运行：先 `run_rag_eval --mode ci --report-dir data/eval-reports/rag-ci`，再 `run_eval --mode ci --repeat 1 --report-dir data/eval-reports/ci --rag-report data/eval-reports/rag-ci/report.json`；随后内联校验主报告 `summary.total_runs==30`、`passed_runs==30`、`invariant_violations==0`、`gate.passed is True` 且链接的 RAG metrics 字段非 null，并上传 `data/eval-reports/ci` 与 `data/eval-reports/rag-ci`（`eval-report` artifact）；不运行 Real/RAG Real、不使用真实 key。
- `docker-build` 构建 fixture/backend/frontend 镜像并执行 `docker compose -f infra/docker-compose.yml config --quiet`；`lint-type-unit` ruff 覆盖 `scripts/`。本节仅补充步骤 2 CI 变更，不改动步骤 1 实测数据。
