# M2b Real 验收摘要（真实 DeepSeek + Chromium + MySQL/Redis，2/2）

- 日期：2026-12-15
- 分支：`feat/m2b-eval-real`（基于 `main` `93b4aca`）
- 运行模式：`uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m2b-real`（人工执行，不进 CI）
- 真实环境：本地 `.env` 的 `DEEPSEEK_API_KEY` 经 `Settings` 加载（环境变量优先，`.env` 回退；不打印/不写报告/不提交）；真实 DeepSeek `deepseek-flash`、`thinking=disabled`、`timeout=30s`、`max_retries=2`；真实 headless Chromium + fixture 应用（`FIXTURE_DEV_MODE=false`）+ MySQL 8.4（backend `procurepilot_test` + 独立 fixture schema `procurepilot_fixture_eval`）+ Redis 7 + 官方 `langgraph-checkpoint-mysql`
- 报告（本地、gitignored）：`data/eval-reports/m2b-real/report.json` 与 `report.md`（`schema_version: "1.0"`）

## 真实结果（脱敏）

- 场景：当前 acceptance 子集（`runtime_happy_browser_recommend`、`runtime_budget_resume_reobserve`）
- `total_runs=2, passed_runs=2, failed_runs=0, error_runs=0`；`pass_at_1=1.0, pass_at_k=1.0, k=1, flaky=[], invariant_violations=0`
- `gate=passed`：`mode=real`、`scope=acceptance_subset`、`protocol_full_gate_enforced=false`、`config.frozen=true`、`violations=[]`；完整 30 条/RAG 协议阈值仍冻结在 `eval/gate.yaml`，M6b 才正式启用
- 模型：`provider=deepseek`、`model=deepseek-flash`、`thinking=disabled`、`reasoning_content_present=false`（3 次 plan 调用全部 `ok`、`attempts=1`）；`cost_cny=null`（pricing 未配置，不伪造成本）
- 报告/控制台/证据扫描：无真实 `DEEPSEEK_API_KEY`、无 `Bearer`/`Authorization`、无临时 approval secret/admin token、无审批 token 原文/`eyJ`、无完整 PII。命令退出码 `0`。

| 场景 | 结果 | 耗时 ms | 终态 / stop_reason | approval | tokens | tool_calls | checkpoints | browser sessions | resume | model calls | 关键证据 |
|---|---|---:|---|---|---:|---:|---:|---:|---:|---:|---|
| `runtime_happy_browser_recommend` | passed | 2470 | `awaiting_payment` / `awaiting_payment` | `approved` | 3276 | 6 | 8 | 1 | 0 | 1 | 真实模型 plan `ok`（prompt 3223/completion 53=3276 tokens，latency 461ms，attempts 1，thinking disabled）；observe→validate ok→draft/approval→verify；审批后 1 单 + `order_verified`；双链 valid |
| `runtime_budget_resume_reobserve` | passed | 4515 | `awaiting_payment` / `awaiting_payment` | `approved` | 6562 | 10 | 13 | 2 | 1 | 2 | 首次 `max_steps=2` 在 validate 前暂停 `paused_budget`/`budget_exhausted`/`max_steps`（`run_paused_budget`）；resume 后新 BrowserContext 重新 observe（observe steps=2、browser sessions=2、resume_count=1、`run_resumed`）；两次真实模型 plan 均 `ok`（3282 + 3280 = 6562 tokens；599ms/412ms；thinking disabled）；approve 后 1 单 + `order_verified`；双链 valid |

- 单场景 token 明细（来自报告 `runtime.model.plan_steps`，无 prompt/响应正文）：happy prompt 3223 + completion 53 = 3276；resume prompt 6459 + completion 103 = 6562。
- 订单事实证据：fixture 审计 `draft_created`/`order_created` 均各 1（每场景）；backend 审计包含 `approval_approved`、`order_submitted`、`order_verified`；resume 场景还包含 `run_paused_budget=1`、`run_resumed=1`；fixture/backend `/api/audit/verify` 均 `valid=true`。
- 未采集/限制：当前 Real 仅验收 acceptance 子集与预算恢复，不是完整 30 条/RAG Real Gate（M6b）；聚合 `metrics` 仍列 `null (未采集)`，per-run tokens 在 `runs[]`。

## 复现命令（PowerShell，占位符按本地环境填写）

```powershell
# 仓库根 .env 已有 DEEPSEEK_API_KEY；不要打印/提交 .env 内容
$env:UV_LINK_MODE='copy'
$env:APPROVAL_SIGNING_SECRET='dev-only-approval-secret-change-me'
$env:FIXTURE_ADMIN_TOKEN='dev-only-change-me'
docker compose -f infra/docker-compose.yml up -d mysql redis
$env:EVAL_DATABASE_URL='mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_test?charset=utf8mb4'
$env:TEST_FIXTURE_DATABASE_URL='mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_fixture_eval?charset=utf8mb4'
$env:TEST_REDIS_URL='redis://127.0.0.1:6379/0'
uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m2b-real
```

> 验证环境最后 `docker compose -f infra/docker-compose.yml down` 保留 volume；未触碰 `n8n` 容器；未推送远程、未修改 `main`。Real 模式未放入 CI 或自动化测试。
