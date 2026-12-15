# M2a Handoff — Agent Runtime 核心（LangGraph + DeepSeek + PolicyEngine + 浏览器/工具 + Checkpoint/预算 + 扩展缝）

- 分支：`feat/m2a-agent-runtime`（基于 `main` `9f16a5f`；未推送、未改 `main`）
- Commits：`13d14f1`（runtime 核心实现）、`f065db3`（单元/浏览器/MySQL 测试）、`aa40149`（CI/env/README/AGENTS）、`fa7ab77`（M2a handoff）、`4e92dd8`（review-fix：resume 崩溃安全重试 + run.completed）；本 handoff 更新为后续 docs 提交（HEAD 见 `git log`）
- 范围：backend agent/model/integrations/app/runtime_service + 新测试 + scripts/real_model_probe.py + CI/env/文档；**未改**合同/ADR/设计/fixture/`.env`；M2b（5 条新 eval 场景、Real 验收、gate 冻结）未做
- 新增依赖（仅批准项）：`langgraph 1.3.3`、`langgraph-checkpoint-mysql 3.0.0`、`playwright 1.66.0`、`langchain-core 1.9.5`（MIT/官方生态；无 openai/anthropic/mcp/chromadb/n8n 包）

## 交付摘要

- 配置（`backend/app/config.py`）：`deepseek_api_key`（repr 隐藏）、`deepseek_base_url=https://api.deepseek.com`、`deepseek_model=deepseek-flash`（仅允许官方 ID）、`deepseek_thinking=disabled`、timeout/max_retries、可配 token 单价、`max_tool_calls_per_run=60`、`max_cost_cny_per_run=0`（0=未启用成本上限）、`automation_event_sink=null|jsonl`/log；`settings.deepseek_api_key` 不参与 repr/日志/异常/报告。
- 模型层（`backend/model/provider.py`、`fake.py`）：`ModelProvider` + `DeepSeekProvider`（httpx 直连 `/chat/completions`，工具 schema/tool_calls、JSON Output、usage、有限重试仅 timeout/connection/429/5xx、4xx 不重试、缺 key 结构化 `model_not_configured`、估算成本仅配价时输出）；离线 `ScriptedModelProvider`。
- 确定性 PolicyEngine（`backend/agent/policy.py` + `policies/policy_v1.json` 与 fixture policy v1 完全一致测试）：Decimal 金额/预算/白名单/保修/库存/qty=1/商户/未知工具/exact origin URL/副作用审批策略映射；`reversible_write` 需运行时策略上下文；`submit_order`（irreversible）在 agent 阶段一律拒绝，LLM 工具列表不暴露且本地 handler 不执行提交。
- 扩展缝（`backend/integrations/`）：`ToolSpec/ToolResult/ToolSource/ToolRegistry/LocalToolSource`（含 FakeRemote 契约测试、重名/非法 source 拒绝）、业务工具 `get_draft/get_order/create_draft/submit_order(metadata only)`、`ToolExecutor` Policy 边界；`AutomationEvent/NullEventSink/JsonlEventSink`（schema 禁密钥/token/PII、JSONL 失败不影响业务）。
- 浏览器工具（`backend/agent/browser.py`）：独立 BrowserContext、exact origin route 拦截、snapshot refs（跨快照 `stale_ref`/未知 `invalid_ref`）、observe/act/extract/wait/verify、阻止 `checkout-submit`/`/api/orders` 点击、popup/download/new page、禁用协议/外部 href；extract 缺失字段 fail-loud；wait 上限 5000ms；Playwright 固定专用线程、结束必 close。
- LangGraph Runtime（`backend/agent/runtime.py`、`budget.py`、`checkpoint.py`、`app/runtime_service.py`）：`observe→plan→validate→act→verify→recover→finish`，条件边绑定预算/恢复上限（`MAX_RECOVERY_ATTEMPTS=2`）；每步 checkpoint；`POST /api/agent/runs`、`POST /api/agent/runs/{run_id}/resume`；预算 steps/tool_calls/tokens/seconds/cost 安全点暂停 `paused_budget`；resume 仅 `paused_budget`，从 MySQL checkpoint 恢复、先新 BrowserContext 重新 observe、保留累计 usage/重置窗口、不重复 draft/approval；生成的 pending approval 直接复用 M1 `approve/reject`（1 单/0 单、双审计链）。
- 官方 MySQL saver：`langgraph-checkpoint-mysql` 同步 `PyMySQLSaver`，`create_app` 对同库执行幂等 `.setup()`（`checkpoint_migrations/checkpoints/checkpoint_blobs/checkpoint_writes`），`durability="sync"`，`thread_id=run_id`；SQLite 单测才用 `InMemorySaver`。
- 真实 DeepSeek 探针：`scripts/real_model_probe.py`（只打印脱敏元数据；不打印 key/Authorization/响应正文）。

## 真实运行命令与结果（本地，2026-12-15）

- `uv run ruff check backend/ fixture/ eval/ tests/`：`All checks passed!`
- `uv run mypy backend/ fixture/ eval/ tests/`：`Success: no issues found in 88 source files`
- `uv run pytest -m "not mysql" -q`：**217 passed, 20 deselected**（review-fix 后；含真实 Chromium 5 个 `browser` 测试、runtime 单测/崩溃 resume/事件顺序）
- `TEST_DATABASE_URL=...procurepilot_test TEST_REDIS_URL=... TEST_FIXTURE_DATABASE_URL=...procurepilot_fixture_eval uv run pytest -m mysql -q`：**20 passed, 217 deselected**（真实 MySQL 8.4 + Redis 7 + fixture + Chromium；含 `.setup()` 幂等/建表、runtime happy→M1 approve 1 单、reject 0 单、预算 paused→销毁重建 app→resume 重新 observe 无重复 draft/approval、崩溃后 pending 重试跨 app resume、双审计链 valid、无密钥/token/PII 扫描）
- `uv run python -m eval.run_eval --mode ci --repeat 1`（真实 MySQL/Redis/fixture，**顺序执行**）：**5/5 passed、gate passed、exit 0**（`schema_version: 1.0` 未改）
- `uv run python scripts/real_model_probe.py`：真实 `deepseek-flash` 成功——structured JSON `proposal_valid=true`、`reasoning_content_present=false`（请求 `thinking={"type":"disabled"}` + `response_format={"type":"json_object"}` + tools + `tool_choice="none"`，约 439ms，prompt 205/completion 38/total 243 tokens）；tool_call `get_draft` `arguments_valid=true`（约 384ms，prompt 321/completion 40/total 361）；对照 `thinking={"type":"enabled"}` 返回 `reasoning_content_present=true`；输出无 key
- Secret scan：`uv run detect-secrets-hook --baseline .secrets.baseline ...` exit 0（仅 baseline CI 行号更新；无真实 key/`.env` 入库）
- Compose：`docker compose -f infra/docker-compose.yml config --quiet` exit 0；`build backend fixture` 成功；`up -d mysql redis fixture backend` 全部 healthy，`/healthz` 全 ok；容器 M1 API smoke `awaiting_approval→awaiting_payment`；已 `down`（保留 volume），未触碰 n8n
- 本地 Chromium：直连 Playwright Azure CDN 超时，使用 `PLAYWRIGHT_DOWNLOAD_HOST=https://npmmirror.com/mirrors/playwright uv run playwright install chromium` 安装成功；CI 使用 `uv run playwright install --with-deps chromium`

## 关键决策 / 偏差

1. **同步官方 saver**：`AIOMySQLSaver` 依赖未批准的 `aiomysql`，故使用官方包内 `PyMySQLSaver`（异步 ADR 优先项的同步等价实现，适配同步 FastAPI/测试）；真实 MySQL 8.4 `.setup()`/checkpoint/跨 app resume 已验证。
2. **审批前校验顺序**：`act` 创建草稿/持久化 pending Approval 并 `planning→awaiting_user_confirmation`（M2 headless 自动确认）；`verify` 只读回查一致后由 `finish` 完成 `awaiting_user_confirmation→awaiting_approval`；verify 不一致进入 recover/failed、不进入 `awaiting_approval`，pending approval 标记 `failed`（不修改 M1 状态机表）。
3. **LLM 结构化提案**：plan 请求携带安全工具 schema（无 `submit_order`）+ `response_format=json_object` + `tool_choice="none"`，真实 DeepSeek 探针已验证该组合可用；模型输出仅作提案，统一经 PolicyEngine 复核。
4. **Runtime API 错误/终态**：图执行终态（`awaiting_approval`/`paused_budget`/`failed`）统一 HTTP 200 + 明确 `task_state`（failed 带结构化 `error`，绝不伪装 completed）；角色/未知用户/预算超上限/resume 状态冲突等请求级错误用 401/403/422/409 结构化错误。
5. **预算语义**：`usage` 累计、`window_usage` 当前窗口；resume 重置窗口保留累计；默认 `MAX_COST_CNY_PER_RUN=0` 不设成本上限、`estimated_cost_cny=null`（配价后计算）；`act` 前预留 act+verify+finish 步数/工具调用，保证不会创建草稿/审批后再暂停。
6. **Checkpoint/PII**：checkpoint state 含恢复所需的合成 shipping/invoice 输入（仅合成 demo 数据；docs 标注生产需加密/保留策略）；steps/audit/logs/events/reports/response 无原始 PII/密钥/审批 token；checkpoint 不含 token/API key。
7. **测试环境兼容**：批准依赖经 langsmith 传递引入 `httpx2`，Starlette TestClient 返回其 Response，`eval/runner.py` 仅做类型注解 `_response_json(response: Any)` 调整（不改报告行为）；`test_settings_client.py` 用 `_env_file=None` 隔离开发者 `.env`。
8. **Docker 限制**：backend/fixture 镜像仅安装 Python 包，**未安装 Chromium binary**；容器内 `/api/agent/runs` 浏览器 observe 需后续 M2b/M6 安装浏览器（M1 API/healthz 正常）。

## Review-fix（主 Agent Finding 1/2）

- Commit：`4e92dd8` `fix(runtime): make budget resume crash-safe and emit run.completed`
- Finding 1（resume 崩溃安全）：`resume_agent_run()` 行锁内将 `result_json["resume_pending"]=true` 与 `paused_budget→planning`/预算窗口/resume step+audit 同事务 commit 后才调用 `invoke_resume`；正常完成由 `finalize_awaiting_approval`/`finalize_failed`/`mark_paused_budget` 及成功返回后兜底清理 pending。若 DB 切换后图执行前/期间遇 `BaseException`（`SystemExit`/`KeyboardInterrupt`/kill），DB 为 `planning + resume_pending + 无 draft/approval`、checkpoint 仍 paused；再次 resume 仅在 `planning && resume_pending && checkpoint 存在 && 无 draft/approval` 时走重试路径：保持 planning 不重复非法迁移，更新预算/窗口/step/audit（`resume_retry=true`/`state_transition_skipped=true`）后重新 `invoke_resume`（新 BrowserContext 重新 observe、不重复 draft/approval、`awaiting_approval`、审计链 valid）；`planning` 无 pending → 409 `run_state_conflict`；pending 但已有 draft/approval → 409 `run_state_conflict`（`reason=resume_pending_side_effects`）拒绝。
- Finding 2（`run.completed`）：approve 成功且结果 `task_state in {awaiting_payment, completed}` 时，在 `approval.resolved` 之后发 `run.completed`（payload 仅 `approval_id/task_state/stop_reason/order_id?/replayed`）；approve 失败/异常与 reject 路径不发。正常事件顺序更新为 `run.started → approval.required → approval.resolved → run.completed`。
- Review-fix 验证（本地真实运行）：ruff `All checks passed!`；mypy `88 files` 通过；`pytest -m "not mysql" -q` **217 passed, 20 deselected**；真实 MySQL 8.4/Redis/fixture/Chromium `pytest -m mysql -q` **20 passed, 217 deselected**；新增单测/MySQL 集成覆盖 DB 已 commit 窗口（monkeypatch `invoke_resume` 抛 `SystemExit`）后重新 resume、planning 无 pending 409、pending 已有 draft/approval 409 不重复、事件 4 顺序及无 `run.completed` 路径。未重跑真实 DeepSeek 探针（本次未改模型层）；GitHub Actions 仍未远程实跑；compose 已 down 保留 volume。

## 未完成 / 给 M2b 的接口

- 未做（M2b）：5 条新 eval 场景（真实浏览器+fake/scripted LLM+MySQL/Redis）、`eval/gate.yaml` 冻结、`--mode real` 与真实 DeepSeek 完整采购验收、第 10 条场景；未推送远程，GitHub Actions 未实跑。
- 可复用接口：`backend.app.factory.create_app(..., model_provider=..., browser_session_factory=..., event_sink=..., checkpointer=...)`；`ScriptedModelProvider`；`POST /api/agent/runs`/`/resume` 响应含 `steps`（node/action/status/payload：`observation_hash`、`browser_session_id`、`observation_completed`/`policy_evaluated`/`policy_rejected`/`draft_created`/`approval_requested`/`draft_verified`/`run_paused_budget`/`run_resumed`/`run_awaiting_approval` 审计）与 `usage/window_usage/recommendation/draft/error`。
- 风险：真实 DeepSeek 仅做 provider 探针（未在 CI/自动测试中跑完整 runtime 真实模型采购）；容器内缺 Chromium；审批仍为 M1 headless（M3 换 interrupt/审批卡）。

## 主 Agent 复核（2026-12-15）

- Review Finding 1/2 修复 commit `4e92dd8` 已复核：`resume_pending` 同事务持久化 + planning 崩溃重试路径（无 pending/已有 draft/approval 均 409）、`run.completed` 仅在成功 approve 后发送且 payload 仅安全字段；代码与新增单测/MySQL 集成测试确认。
- 主 Agent 独立运行（HEAD `c1e41eb`）：
  - `ruff check backend/ fixture/ eval/ tests/`：通过
  - `mypy backend/ fixture/ eval/ tests/`：通过（88 files）
  - `pytest -m "not mysql" -q`：**217 passed, 20 deselected**（含真实 Chromium `browser` 测试）
  - 真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL schema + Chromium：`pytest -m mysql -q` → **20 passed, 217 deselected**
  - `python -m eval.run_eval --mode ci --repeat 1`（真实 MySQL/Redis/fixture）：**5/5 passed、gate passed、exit 0**
  - `scripts/real_model_probe.py`：exit 0；`deepseek-flash` structured `proposal_valid=true`（378ms/244 tokens，`thinking.type=disabled`、`reasoning_content_present=false`）、tool_call `get_draft` `arguments_valid=true`（361 tokens）、`thinking=enabled` 对照 `reasoning_content_present=true`；输出无 key/Bearer
  - secret scan exit 0；`docker compose config --quiet` exit 0；`docker compose up -d --build` 四服务 healthy，`/healthz` 全 ok，M1 API smoke（创建→approve→`awaiting_payment`）通过；已 `down`（保留 volume），未动 n8n
- 额外修复（主 Agent 验证时发现的既有 flaky 测试）：`tests/fixture/test_security_unit.py` 篡改签名用 `sig_part[:-1] + "A"`，当原签名末位恰为 `A` 时 token 未变导致偶发失败；改为确定性切换末位字符（commit `c1e41eb`），仅测试改动。
- 未运行：GitHub Actions 远程流水线（未推送）；真实 DeepSeek 完整 runtime 采购留 M2b Real 验收。
- 结论：M2a 可合并。

## 主 Agent 重点 review 文件

- 安全/运行时：`backend/agent/runtime.py`、`backend/agent/policy.py`、`backend/agent/browser.py`、`backend/agent/checkpoint.py`、`backend/app/runtime_service.py`、`backend/app/factory.py`、`backend/app/routes.py`、`backend/model/provider.py`
- 扩展缝：`backend/integrations/tools.py`、`backend/integrations/events.py`、`backend/agent/tools.py`、`backend/agent/budget.py`
- 测试：`tests/backend/test_agent_runtime_unit.py`、`tests/backend/test_agent_runtime_mysql.py`、`tests/backend/test_browser_tools.py`、`tests/backend/test_policy.py`、`tests/backend/test_model_provider.py`、`tests/backend/test_tools_registry.py`、`tests/backend/test_automation_events.py`
- 文档/CI/脚本：`scripts/real_model_probe.py`、`.github/workflows/ci.yml`、`backend/README.md`、`.env.example`
