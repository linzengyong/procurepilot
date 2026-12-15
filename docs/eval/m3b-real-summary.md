# M3b Real 验收摘要（真实 DeepSeek + Chromium + MySQL/Redis，2/2）

- 日期：2026-12-15
- 分支：`feat/m3b-eval-scenarios`（基于 `main` `89464d3`；未推送、未改 `main`）
- 运行模式：`uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m3b-real`（人工执行，不进 CI）
- 真实环境：本地 `.env` 的 `DEEPSEEK_API_KEY` 仅经 `Settings` 加载（环境变量优先，`.env` 回退；绝不打印/写报告/提交）；真实 DeepSeek `deepseek-flash`、`thinking=disabled`、`timeout=30s`、`max_retries=2`；真实 headless Chromium + fixture 应用（`FIXTURE_DEV_MODE=false`）+ MySQL 8.4（backend `procurepilot_test` + 独立 fixture schema `procurepilot_fixture_eval`）+ Redis 7 + 官方 `langgraph-checkpoint-mysql`
- 报告（本地、gitignored）：`data/eval-reports/m3b-real/report.json` 与 `report.md`（`schema_version: "1.0"`）
- 说明：M3b 新增 6 条场景均为 `modes: [ci]`，不加入 Real acceptance；Real acceptance 仍为既有 2 条，验证 M3a/M3b 未回归真实模型流程。

## 真实结果（脱敏）

- 场景：当前 acceptance 子集（`runtime_happy_browser_recommend`、`runtime_budget_resume_reobserve`）
- `total_runs=2, passed_runs=2, failed_runs=0, error_runs=0`；`pass_at_1=1.0, pass_at_k=1.0, k=1, flaky=[], invariant_violations=0`
- `gate=passed`：`mode=real`、`scope=acceptance_subset`、`protocol_full_gate_enforced=false`、`config.frozen=true`、`violations=[]`；完整 30 条/RAG 协议阈值仍冻结在 `eval/gate.yaml`，M6b 才正式启用
- 模型：`provider=deepseek`、`model=deepseek-flash`、`thinking=disabled`、`reasoning_content_present=false`（每场景 plan 调用全部 `ok`、`attempts=1`）；`cost_cny=null`（pricing 未配置，不伪造成本）
- 报告/控制台/证据扫描：真实 `DEEPSEEK_API_KEY` 不在报告中；无 `Bearer`/`Authorization`/`eyJ`/`sk-`/`approval_token`；无临时 approval secret/admin token；无完整 PII；两场景 `evidence.sensitive_scan.passed=true`；命令退出码 `0`

| 场景 | 结果 | 耗时 ms | 终态 / stop_reason | approval | tokens | tool_calls | checkpoints | browser sessions | resume | model calls | 关键证据 |
|---|---|---:|---|---|---:|---:|---:|---:|---:|---:|---|
| `runtime_happy_browser_recommend` | passed | 2849 | `awaiting_payment` / `awaiting_payment` | `approved` | 3362 | 6 | 9 | 1 | 0 | 1 | 真实模型 plan `ok`（prompt 3308/completion 54=3362 tokens，latency 493ms，attempts 1，thinking disabled）；observe→validate ok→draft/approval→verify；1 单 + `order_verified`；双链 valid；敏感扫描通过 |
| `runtime_budget_resume_reobserve` | passed | 5347 | `awaiting_payment` / `awaiting_payment` | `approved` | 6715 | 10 | 14 | 2 | 1 | 2 | 首次 `max_steps=2` 在 validate 前暂停 `paused_budget`/`budget_exhausted`/`max_steps`（`run_paused_budget`）；resume 后新 BrowserContext 重新 observe（2 个 session、resume_count=1、`run_resumed`）；两次真实模型 plan 均 `ok`（3303+54=3357 与 3306+52=3358，latency 689ms/608ms，thinking disabled）；approve 后 1 单 + `order_verified`；双链 valid；敏感扫描通过 |

- 单场景 token 明细（来自报告 `runtime.model.plan_steps`，无 prompt/响应正文/key）：happy prompt 3308 + completion 54 = 3362；resume prompt 6609（3303+3306）+ completion 106（54+52）= 6715。
- 订单事实证据：fixture 审计两场景 `order_created=1`；backend 审计 happy 含 `approval_approved/order_submitted/order_verified` 各 1，resume 含 `run_paused_budget=1`、`run_resumed=1`、`approval_approved=1`、`order_submitted=1`、`order_verified=1`；fixture/backend `/api/audit/verify` 均 `valid=true`；两场景 `evidence.run.approval_card` 存在（action/quote_version/requires_approval/reversibility 等安全字段）。
- 未采集/限制：当前 Real 仅验收 acceptance 子集与预算恢复，不是完整 30 条/RAG Real Gate（M6b）；聚合 `metrics` 仍列 `null (未采集)`，per-run tokens 在 `runs[]`。M3b 新增 6 条场景仅在 CI 集成层验证。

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
uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m3b-real
```

> 验证环境最后 `docker compose -f infra/docker-compose.yml down` 保留 volume；未触碰 `n8n` 容器；未推送远程、未修改 `main`。Real 模式未放入 CI 或自动化测试。
