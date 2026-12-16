# M5 Real 验收摘要（真实 DeepSeek `deepseek-flash` + 真实 BGE-M3，acceptance 2/2）

- 日期：2026-12-16
- 分支：`feat/m5c-eval-scenarios-demo`（基于 `main` `0d2e074`；主 Agent 人工执行，未推送、未改 `main`）
- 命令：`uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m5c-main-real`
- 真实环境：MySQL 8.4（Compose `infra-mysql-1`，backend `procurepilot_test`）+ 独立 fixture MySQL schema `procurepilot_fixture_eval` + Redis 7；fixture 真实 `uvicorn` 线程应用（`FIXTURE_DEV_MODE=false`）；backend 真实 `TestClient` + `FixtureClient` HTTP + `RedisRateLimiter` + 官方 `langgraph-checkpoint-mysql` + 真实 headless Chromium；真实 `DeepSeekProvider`（`deepseek-flash`、thinking `disabled`，经 gateway `fast` 调用，`pricing_configured=false` → `cost_cny=null` 不伪造成本）+ 真实 SiliconFlow `BAAI/bge-m3`（1024 维，临时 Chroma `PersistentClient`）；`RAG_MIN_SCORE=0.25`；key 仅经 `Settings`/环境变量加载，不打印/不落报告/不提交。
- 场景：acceptance 子集（`runtime_happy_browser_recommend`、`runtime_budget_resume_reobserve`）；完整 30 条/RAG Real Gate 在 M6b。
- 报告（本地、gitignored）：`data/eval-reports/m5c-main-real/report.json` 与 `report.md`（`schema_version: "1.0"`）。
- 安全：报告写前/写后 scrub+自检通过；真实 DeepSeek/SiliconFlow/DashScope key 不在 JSON/Markdown 中；无 `Bearer`/`Authorization`/`eyJ`/`sk-`/`approval_token`；无完整合成 PII/临时审批 secret/admin token；两场景 `evidence.sensitive_scan.passed=true`。

## 真实结果（脱敏）

- `total_runs=2, passed_runs=2, failed_runs=0, error_runs=0`；退出码 `0`
- `pass_at_1=1.0, pass_at_k=1.0, k=1, flaky=[], invariant_violations=0`
- `gate=passed`：`mode=real`、`scope=acceptance_subset`、`protocol_full_gate_enforced=false`、`config.frozen=true`、`violations=[]`
- 模型：`provider=deepseek`、`model=deepseek-flash`、`thinking=disabled`（每场景 plan 调用 `tier=fast`、`attempts=1`、`retries=0`、`read_only=true`）；embedding：`provider=siliconflow`、`model=BAAI/bge-m3`、`dimension=1024`
- 政策引用：两场景真实 BGE-M3 引用均为 3 条 active v1（含 `policy-v1-budget-cap#chunk-0`、`policy-v1-approval#chunk-0`、`policy-v1-quote-binding#chunk-0`，无 v0）

| 场景 | 结果 | 耗时 ms | tokens | tool_calls | checkpoints | browser sessions | resume | 真实政策引用 | 关键证据 |
|---|---|---:|---:|---:|---:|---:|---:|---|---|
| `runtime_budget_resume_reobserve` | passed | 6945 | 7788 | 10 | 14 | 2 | 1 | `policy-v1-budget-cap#chunk-0` v1 +2 active v1 | 首次 `max_steps=2` 暂停 `paused_budget`/`max_steps` → resume 新 BrowserContext 重新 observe → approve；1 单 `awaiting_payment` + `order_verified`；双链 valid；敏感扫描通过 |
| `runtime_happy_browser_recommend` | passed | 2828 | 3895 | 6 | 9 | 1 | 0 | `policy-v1-budget-cap#chunk-0` v1 +2 active v1 | observe→plan→validate→approve；1 单 `awaiting_payment`/`approved` + `order_verified`；双链 valid；敏感扫描通过 |

- 说明：真实模型 token/耗时随运行自然波动（M4 同场景 happy 3887–3891 tokens、resume 7775–7785 tokens；本次 3895/7788），均通过 gate；主报告 `metrics` 聚合仍为 `null`（未采集，M6 聚合），RAG 指标在独立 RAG 报告；`eval/gate.yaml` 冻结未改。
- 未运行：完整 30 条 Real Gate、安全 6×3、RAG Real 重跑（M5c 未改 RAG 语料/评测器；RAG CI 回归已通过）；GitHub Actions 远程流水线（仓库未推送）；全量 Docker Compose（M6a）。
