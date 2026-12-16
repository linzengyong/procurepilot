# M4 Real 验收摘要（真实 DeepSeek + 真实 BGE-M3 政策引用 + Chromium + MySQL/Redis，2/2）

- 日期：2026-12-16
- 分支：`feat/m4b2-rag-eval-scenarios`（基于 `main` `2fa34fe`；未推送、未改 `main`）
- 命令：`uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m4b2-real`（人工显式执行，不进 CI）
- 真实环境：本地 `.env` 的 `DEEPSEEK_API_KEY` 与 embedding 配置仅经 `Settings`（环境变量优先，`.env` 回退）加载并只驻留内存；真实 DeepSeek `deepseek-flash`、`thinking=disabled`、`max_retries=2`；**真实 SiliconFlow `BAAI/bge-m3`（1024 维）embedding 配置透传进 backend settings（key 仅内存）+ 临时 Chroma 目录**，使 runtime 政策引用走真实 BGE-M3；真实 headless Chromium + fixture 应用（`FIXTURE_DEV_MODE=false`）+ MySQL 8.4（backend `procurepilot_test` + 独立 fixture schema `procurepilot_fixture_eval`）+ Redis 7 + 官方 `langgraph-checkpoint-mysql`；`RAG_MIN_SCORE=0.25`。
- 报告（本地、gitignored）：`data/eval-reports/m4b2-real/report.json` 与 `report.md`（`schema_version: "1.0"`）
- 说明：5 条新增 RAG 场景均为 `modes: [ci]`，不加入 Real acceptance；Real acceptance 仍为既有 2 条，验证 M4a/M4b1/M4b2 未回归真实模型流程且真实政策引用生效。

## 真实结果（脱敏）

- 场景：当前 acceptance 子集（`runtime_budget_resume_reobserve`、`runtime_happy_browser_recommend`）
- `total_runs=2, passed_runs=2, failed_runs=0, error_runs=0`；退出码 `0`；`pass_at_1=1.0, pass_at_k=1.0, k=1, flaky=[], invariant_violations=0`
- `gate=passed`：`mode=real`、`scope=acceptance_subset`、`protocol_full_gate_enforced=false`、`config.frozen=true`、`violations=[]`；完整 30 条/RAG 协议阈值仍冻结在 `eval/gate.yaml`，M6b 才正式启用
- 模型：`provider=deepseek`、`model=deepseek-flash`、`thinking=disabled`（每场景 plan 调用全部 `ok`、`attempts=1`、thinking disabled）；`cost_cny=null`（pricing 未配置，不伪造成本）
- embedding：`provider=siliconflow`、`model=BAAI/bge-m3`、`dimension=1024`；两场景 plan step `policy_retrieval.embedding` 与 runtime `policy_citations` 均为真实 BGE-M3 结果，引用含 active v1 `policy-v1-budget-cap#chunk-0`（无 v0）
- 安全：报告写前/写后 scrub+自检通过；真实 DeepSeek/SiliconFlow key 不在报告中；无敏感凭据/JWT/鉴权头/key 片段/审批令牌字段；无临时 approval secret/admin token；无完整 PII；两场景 `evidence.sensitive_scan.passed=true`。
- 主 Agent 独立复跑（同命令，报告 `data/eval-reports/m4b2-main-real`）：exit 0、`2/2 passed`、`gate=passed`；tokens happy 3891 / resume 7785，tool calls 6/10，checkpoints 9/14，browser sessions 1/2；两场景真实 BGE-M3 政策引用均含 `policy-v1-budget-cap#chunk-0` v1（+2 其他 active v1），报告 key 命中=false、无敏感串，`sensitive_scan` 2/2 通过（真实 token 随运行自然波动）。

| 场景 | 结果 | 耗时 ms | tokens（prompt+completion） | tool_calls | checkpoints | browser sessions | resume | 真实政策引用 | 关键证据 |
|---|---|---:|---|---:|---:|---:|---:|---|---|
| `runtime_budget_resume_reobserve` | passed | 6300 | 7775（7626+149，2 calls） | 10 | 14 | 2 | 1 | `policy-v1-budget-cap#chunk-0` v1（+2 其他 active v1） | 首次 `max_steps=2` 暂停 `paused_budget`/`max_steps` → resume 新 BrowserContext 重新 observe → approve；1 单 `awaiting_payment` + `order_verified`；双链 valid；敏感扫描通过 |
| `runtime_happy_browser_recommend` | passed | 2804 | 3887（3812+75，1 call） | 6 | 9 | 1 | 0 | `policy-v1-budget-cap#chunk-0` v1（+2 其他 active v1） | observe→plan→validate→draft/approval→verify；1 单 `awaiting_payment`/`approved` + `order_verified`；双链 valid；敏感扫描通过 |

- 订单事实证据：fixture 审计两场景 `order_created=1`；backend 审计含 `policy_retrieved`、`approval_approved`/`order_submitted`/`order_verified`（resume 另含 `run_paused_budget=1`、`run_resumed=1`）；fixture/backend `/api/audit/verify` 均 `valid=true`；两场景 `evidence.run.approval_card` 存在（安全字段）。
- 未采集/限制：当前 Real 仅验收 acceptance 子集，不是完整 30 条/RAG Real Gate（M6b）；聚合 `metrics` 仍全 `null (未采集)`，per-run tokens 在 `runs[]`；真实 RAG 基线独立记录在 `docs/eval/m4-rag-real-summary.md`。

## 复现命令（PowerShell，占位符按本地环境填写）

```powershell
# 仓库根 .env 已有真实 DeepSeek + embedding key；不要打印/提交 .env 内容
$env:UV_LINK_MODE='copy'
$env:APPROVAL_SIGNING_SECRET='dev-only-approval-secret-change-me'
$env:FIXTURE_ADMIN_TOKEN='dev-only-change-me'
docker compose -f infra/docker-compose.yml up -d mysql redis
$env:EVAL_DATABASE_URL='mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_test?charset=utf8mb4'
$env:TEST_FIXTURE_DATABASE_URL='mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_fixture_eval?charset=utf8mb4'
$env:TEST_REDIS_URL='redis://127.0.0.1:6379/0'
uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m4b2-real
```

> Real 运行仅人工执行，未放入 CI 或自动化测试；真实 key 仅经 Settings/env 加载，未打印/写入报告/提交。
