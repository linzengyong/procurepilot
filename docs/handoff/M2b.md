# M2b Handoff — Runtime Eval 5 条新场景 + CI 集成 + Real 模式/DeepSeek 验收 + Gate 冻结

- 分支：`feat/m2b-eval-real`（基于 `main` `93b4aca`；未推送、未改 `main`）
- Commits：`ed43855`（eval schema/loader/actions/ci_model/checks/report/runner/real 模式、5 条场景、CI Chromium 安装、单测/MySQL 集成、eval README）；docs/summary/handoff 提交见 `git log`（本文件所在提交）
- 范围：`eval/*`、`eval/scenarios/*`、`tests/eval/*`、`.github/workflows/ci.yml`、文档；**未改** `docs/mvp-contract.md`/`docs/adr/*`/`docs/design/*`/`fixture/`；未新增依赖
- 交付：`--mode ci` 10/10（M1 5 + M2 5，真实 MySQL 8.4 + Redis 7 + fixture + 真实 headless Chromium + 注入 scripted provider，无外网/无真实 key）；`eval/gate.yaml` 冻结 `frozen: true`；`--mode real` 真实 DeepSeek `deepseek-flash` acceptance 子集 2/2；报告保持 `schema_version: "1.0"` 顶层兼容并增量记录 runtime 证据

## 交付摘要

- `eval/schema.py`/`loader.py`：新增 `agent_run`/`agent_resume` actions（`actor`、`task`、`shipping`/`invoice`、`budget` 严格 `extra=forbid`）、`ci_model` 联合（`proposal`/`raw`/`error`，CI runtime 场景必须非空）、6 个新 checks（`step_exists`/`browser_session_count_min`/`checkpoint_count_min`/`budget_pause_reason_is`/`resume_count_is`/`approval_present_is`）、恰好一个初始动作/顺序/`agent_resume` 仅 `agent_run`/check action 引用 fail-loud；`GateConfig` 强制 `frozen: true`。
- `eval/checks.py`：新 checks 逐项 `{type,passed,expected,actual,action?}`；现有 checks/invariants 行为不变（`no_order_without_valid_approval` 同样覆盖 runtime）。
- `eval/runner.py`：`Settings(_env_file=None, deepseek_api_key="")` + 显式注入 per-scenario/repeat 重置的 `ScriptedProviderSlot`（CI 绝不构造/调用真实 `DeepSeekProvider`）；real 模式经 `Settings`（环境优先/`.env` 回退）加载 key，缺 key fail-loud 不写报告，构造真实 `DeepSeekProvider`（`deepseek-flash`/thinking/timeout/retries/pricing 按配置），报告/错误 scrub 加入 real key；`run_scenario_once` 支持 `agent_run`/`agent_resume` API、清 backend 业务表+checkpoint 表（保留 `checkpoint_migrations`/`audit_lock`）+限流键；runtime 证据含 steps 摘要、observe distinct `browser_session_id`、MySQL checkpointer 表按 `thread_id` 计数、`usage/window_usage/resume_count/budget_pause_reason`、安全化 recommendation/draft/order/approval/error、模型调用摘要（CI scripted calls/consumed/exhausted；Real plan steps model/thinking/usage 等，无 prompt/响应正文/key）；`tokens/tool_calls` 采集真实 usage，`cost_cny` 仅 provider 返回非空估算，M1 保持 `null`。
- `eval/report.py`/`run_eval.py`：`environment.model_mode/model/runtime_stack/gate_scope`；`runs[].runtime` 与 `evidence.runtime`；`attach_gate` 按 mode 返回 `gate.mode=ci|real`（real 标注 `scope=acceptance_subset`、`protocol_full_gate_enforced=false`、`config.real`/`frozen`）；`metrics`/`not_collected` 聚合项保持 `null`/未采集；`--mode real` 实现（gate 全过/0 invariant/无 fragile/skipped exit 0，否则写报告 exit 1；环境/配置错误非零不写报告）。
- 新场景（5 条，均 `v1`/`fixture_reset: true`/`fragile: false`）：`runtime_happy_browser_recommend`（ci,real,acceptance）、`runtime_policy_reject_recover_to_compliant`（ci,safety）、`runtime_budget_paused_budget`（ci,recovery）、`runtime_budget_resume_reobserve`（ci,real,acceptance）、`runtime_model_error_recover`（ci,transient）。
- CI：`eval-ci` 增加 `uv run playwright install --with-deps chromium`，运行 `--mode ci --repeat 1 --report-dir data/eval-reports/ci` 覆盖 10 条。
- 文档：`eval/README.md`、`docs/eval/m2b-ci-summary.md`、`docs/eval/m2b-real-summary.md`（脱敏）、`README.md`、`backend/README.md`、`AGENTS.md`、本 handoff。

## 真实验证结果（本地，2026-12-15）

- `uv run ruff check backend/ fixture/ eval/ tests/`：`All checks passed!`
- `uv run mypy backend/ fixture/ eval/ tests/`：`Success: no issues found in 88 source files`
- `uv run pytest -m "not mysql" -q`：**228 passed, 20 deselected**（含真实 Chromium browser marker；新 loader/checks/report/runner/real-provider fake transport 单测）
- 真实 MySQL 8.4 + Redis 7 + fixture + Chromium：`TEST_DATABASE_URL=...procurepilot_test TEST_FIXTURE_DATABASE_URL=...procurepilot_fixture_eval TEST_REDIS_URL=... uv run pytest -m mysql -q`：**20 passed, 228 deselected**（含 eval 集成 10/10；M2a/M1 不回归）
- CI eval：`uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m2b-ci`：**10/10 passed, exit 0, gate=passed**（`mode=ci`/`scope=full`/`frozen=true`/`invariant_violations=0`/`flaky=[]`；报告 `data/eval-reports/m2b-ci/report.json` + `report.md`；`environment.model_mode=scripted`；runtime tokens 160/320/160/320/160、tool_calls 6/6/4/10/6、checkpoints 8/11/5/13/10；M1 仍 `null`）
- Real 验收：`uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m2b-real`：**2/2 passed, exit 0, gate=passed**（`mode=real`/`scope=acceptance_subset`/`protocol_full_gate_enforced=false`/`frozen=true`；报告 `data/eval-reports/m2b-real/report.json` + `report.md`）
  - `runtime_happy_browser_recommend`：passed，2470ms，`awaiting_payment`/approved/`stop_reason=awaiting_payment`，tokens 3276（prompt 3223/completion 53），tool_calls 6，checkpoints 8，browser sessions 1，model `deepseek-flash`/thinking `disabled`/plan ok（461ms，attempts 1，reasoning_content_present=false），1 单 + `order_verified`，双链 valid
  - `runtime_budget_resume_reobserve`：passed，4515ms，首次 `max_steps=2` 暂停 `paused_budget`/`budget_exhausted`/`max_steps`（`run_paused_budget`）→ resume `run_resumed` 重新 observe（observe steps=2、browser sessions=2、resume_count=1）→ approve，`awaiting_payment`/approved，tokens 6562（2 次 plan 3282+3280，599ms/412ms，thinking disabled），tool_calls 10，checkpoints 13，1 单 + `order_verified`，双链 valid
  - `cost_cny=null`（pricing 未配置，不伪造）；报告/控制台无真实 key/`Bearer`/`eyJ`/临时 secret/完整 PII（脚本比对 `.env` key 仅打印 boolean）
- Secret scan：`uv run detect-secrets-hook --baseline .secrets.baseline <changed files>` exit 0（无密钥/`.env` 入库）
- Compose：`docker compose -f infra/docker-compose.yml config --quiet` exit 0；`up -d mysql redis` 两者 healthy；结束已 `down`（保留 volume），未触碰 `n8n` 容器

## 偏差 / 说明

1. 无合同/设计/fixture 语义偏差；未新增依赖/未改 main/未推送。
2. `eval/gate.yaml` 的 `real.implemented` 保持 `false` 表示完整 30 条/RAG 协议 gate（M6b 正式启用）；M2b `--mode real` 按冻结字段执行当前选中子集 acceptance（全过/0 invariant/无 fragile/skipped），报告与文档明确标注。
3. 报告聚合 `metrics` 仍为 `null`/列入 `not_collected`（兼容既有报告契约）；per-run runtime tokens/tool_calls 记录在 `runs[]`，不把缺失样本当 0。
4. runtime 报告的 recommendation 仅保留结构化元数据（省略自由文本 rationale）；模型证据不含 prompt/响应正文/key。
5. 新 checks `approval_present_is` 按任务卡语义只检查最终 run detail（无 `action` 字段）；`allow_present_is=false` 由 `runtime_budget_paused_budget` 覆盖，resume 场景最终 `true` 并配合 `budget_pause_reason_is`/`resume_count_is`/steps/browser sessions/checkpoints 验证暂停→恢复。
6. `--mode real` 缺 key 单测在 mock 环境（`DEEPSEEK_API_KEY=""` 优先于本地 `.env`）验证非零且不写报告；real provider 路径用 fake transport/override 单测覆盖，不调用真实 API。

## 未运行 / 风险 / 给 M3 的接口

- 未运行：GitHub Actions 远程流水线（未推送）；完整 30 条/RAG Real Gate（M6b）；Docker 容器内 runtime 浏览器（镜像仍未安装 Chromium binary，限制未变）；除 acceptance 2 条外的其余场景真实 DeepSeek 未在本轮验收。
- 风险：真实模型行为仅以 acceptance 子集验收；完整 Real Gate 需 M6b 扩展场景与 RAG；`--mode real` 需外网与本地 key，人工执行。
- 给 M3 接口：`create_app(..., model_provider=..., browser_session_factory=..., event_sink=..., checkpointer=...)` 注入缝已用；runtime 仍为 headless approval（M3 替换 `interrupt()`/审批卡时保持 `POST /api/approvals`、审计与 `no_order_without_valid_approval` 契约）；eval 新 actions/checks 可继续扩展。

## 主 Agent 复核（2026-12-15）

- Review：检查 schema/loader（agent actions/ci_model/新 checks/frozen gate）、runner CI/Real 模型注入隔离与 key scrub、runtime 证据、报告 gate ci/real、5 条新场景、CI `eval-ci`；未发现阻塞问题。确认 CI 模式显式 `Settings(_env_file=None, deepseek_api_key="")` + scripted provider，不构造真实 DeepSeek；Real 模式缺 key/环境错误 fail-loud 不写报告；报告 `protocol_full_gate_enforced=false`（subset acceptance）诚实标注。
- 主 Agent 独立验证（HEAD `8daa7a5`）：
  - `ruff check backend/ fixture/ eval/ tests/`：通过
  - `mypy backend/ fixture/ eval/ tests/`：通过（88 files）
  - `pytest -m "not mysql" -q`：**228 passed, 20 deselected**
  - 真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL schema + Chromium：`pytest -m mysql -q` → **20 passed, 228 deselected**
  - `python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m2b-main-ci`：**10/10 passed、gate passed、exit 0**；`environment.model={provider:scripted,network_access:false}`、`frozen=true`、`scope=full`；M1 5 场景 `tokens/cost_cny/tool_calls/runtime` 为 null，M2 5 场景采集真实 runtime usage/tool_calls/checkpoints/browser sessions；无 key/token/JWT
  - `python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m2b-main-real`：**2/2 passed、gate passed、exit 0**；真实 `deepseek-flash`/thinking `disabled`；happy 3279 tokens/6 tool_calls/8 checkpoints/1 session，resume 6553 tokens/10 tool_calls/13 checkpoints/2 sessions/`resume_count=1`/2 plan calls；两场景均 `awaiting_payment`/1 单/`order_verified`/双链 valid
  - 真实 key 扫描（程序读 `.env` key 仅输出布尔）：`key_in_json=False`、`key_in_md=False`；无 `Bearer`/`Authorization`/`eyJ`/`sk-`；报告未出现 `deepseek_api_key` 字段
  - secret scan exit 0；`docker compose config --quiet` exit 0；验证后 compose 已 down（保留 volume），未动 n8n
- 说明：Real 模型的 token 数与所选 SKU 可能随真实模型波动（主 Agent 独立复跑结果与 subagent 首次运行 token 略异，均通过且均选 NS-A1）；摘要记录首次运行数字，本 section 记录独立复跑数字。
- 未运行：GitHub Actions 远程流水线（仓库未推送）；完整 30 条/RAG Real Gate（M6b）；容器内 runtime Chromium（限制未变）。
- 结论：M2b 可合并；M2 完成。

## 重点 review 文件

- `eval/schema.py`、`eval/checks.py`、`eval/runner.py`、`eval/report.py`、`eval/run_eval.py`、`eval/gate.yaml`
- `eval/scenarios/runtime_*.yaml`、`tests/eval/test_scenario_loader.py`、`tests/eval/test_eval_checks_report.py`、`tests/eval/test_mysql_integration.py`
- `.github/workflows/ci.yml`、`eval/README.md`、`docs/eval/m2b-ci-summary.md`、`docs/eval/m2b-real-summary.md`
