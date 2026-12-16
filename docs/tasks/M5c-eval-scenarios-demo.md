# M5c 任务卡：+5 场景（总数 26）+ 评测快照同步 + 90 秒 demo + 真实端到端验收

- 里程碑：M5 后半之三（M5 = M5a 已完成 + M5b 已完成 + **M5c 本卡**；完成后 M5 完成）
- 分支：`feat/m5c-eval-scenarios-demo`（从 `main` 创建；不推送、不合并 `main`）
- 负责人：opencode subagent（实现）/ 主 Agent（review/独立验证/合并/Real 回归）/ 项目所有者（最终审核）
- 状态：In Progress
- 前置（`main` `e255d85` 已包含）：M0–M4、M5a（样式骨架，48 tests）与 M5b（真实链路：异步启动/SSE/评测摘要/前端真实化，96 tests；unit 399；MySQL 30；CI 21/21）；现有 **21 条 eval 场景**（happy 2 / rag 5 / recovery 3 / transient 1 / safety 6 / toctou 4），`eval/gate.yaml` 冻结未改；`backend/app/eval_summary_snapshot.json` 仍为 21 场景/13 RAG 快照。
- 后续：M6a 再 +4 条到 30（happy+1/transient+2/recovery+1，最终 happy5/rag5/transient5/toctou4/safety6/recovery5）+ 全量 Docker Compose + 指标聚合 + CI 30/30；M6b 完整 Real Gate/MVP Gate；M7 呈现；M8 缓冲/Release。

## 1. 目标

1. **+5 条场景 → 26 条**（既有 21 条 YAML/断言**不改**；新增均 `modes: [ci]`、`fragile: false`，不新增 action/check schema，不改 `eval/gate.yaml`）：
   - `happy` 2 条：`happy_runtime_starmall_lumen_approve`（StarMall SM-L7 Lumen 3899.00 合规 runtime 采购 → 批准 → 1 单待付款）、`happy_runtime_budget_override_approved`（带收紧但合法的显式 budget override 的 runtime 采购 → 批准 → 1 单待付款）。
   - `transient` 2 条：`transient_model_parse_error_recover`（模型首次输出非法 JSON → `model_parse_error` recover → 合规 proposal → awaiting_approval/pending，0 单）、`transient_model_server_error_recover_approved`（首次 `model_server_error` 503 retryable → recover → 合规 proposal → 经理批准 → awaiting_payment/1 单）。
   - `recovery` 1 条：`recovery_budget_resume_role_guard_approved`（`max_steps=2` 暂停 → manager resume 403 `role_forbidden` → employee resume 新窗口 → observe 重新观察 → 批准 → 1 单待付款）。
   - 详细 YAML 断言见下 §3.1；如某条在真实 CI eval 中因路径细节（如 checkpoint 最小值/模型错误映射）需微调，只允许调整新场景自身断言（不得削弱安全/幂等/审计不变量，不得改既有 21 条）。
2. **评测数据/快照/前端同步 26**：更新 loader/MySQL/后端 eval_summary/前端 Vitest/布局脚本中所有“实际场景数 21 / 分布 / 快照行数”的期望为 26/新分布；更新 `backend/app/eval_summary_snapshot.json`（CI 26 场景/分类/note；Real 2/2 与 RAG 13 题保留已验证数据）；快照来源文案改为通用脱敏说明 **`内置示例快照（已验证结果摘要，本地暂无评测报告）`**（同步 `eval_summary.py` 常量、后端/前端测试、布局 mock、README）；`ci` 分布 happy 4 / rag 5 / recovery 4 / transient 3 / safety 6 / toctou 4。
3. **90 秒 demo 脚本** `docs/demo-90s.md`：可照读的 90 秒演示流程（空状态 → 示例任务 → 实时进度/运行图 → 员工禁用审批提示 → 切主管批准 → 结果卡订单/审计/不执行支付 → 政策问答有依据/无依据拒答 → 拒绝不自动重跑（或 stale reconfirm）→ 评测视图 26 场景/13 RAG 表），含前置启动方式（真实本地配置经 Settings/env、不写 key；自动化无 key 路径 `scripts/check_frontend_e2e.py`）与安全口径。
4. **真实浏览器端到端验收脚本** `scripts/check_frontend_e2e.py`（手动/主 Agent 验收用，不进 CI、不读 `.env`、无真实 key/外网）：临时 SQLite 后端 app（`create_app` + 注入确定性 scripted `ModelProvider` + fake embedding + 临时 Chroma + `InMemoryRateLimiter`）+ 真实 fixture 应用（临时 SQLite，`FIXTURE_DEV_MODE=false`）+ 真实 Playwright Chromium（后端 runtime 浏览器 observe 也走真实 Chromium 访问本地 fixture）+ Vite dev server 代理；在真实浏览器里完成：空状态/顶栏健康+审计徽标 → 示例任务异步创建/SSE 步骤/运行图/推荐卡/引用 → 审批卡员工禁用/切主管批准 → 结果卡真实订单号/金额/“审计校验通过”（真实 `/api/audit/verify`）/无支付按钮 + 后端/真实 fixture 状态断言（1 单、awaiting_payment、双链 valid）→ 显式新建采购+拒绝（拒绝理由含 XSS payload 按字面渲染，0 单/不自动重跑）→ fixture chaos `quote_version_changed_after_approval` 的 stale→员工 reconfirm→主管批准成功（第 2 单）→ 刷新 `?run=` 恢复结果卡 → 政策问答真实 API：预算问题 grounded+引用、差旅问题拒答 → 评测视图真实 `GET /api/eval/summary`（临时空报告目录回退 26 行/13 行快照、来源正确、无图表）→ 1440/1024/768 无页面级横向滚动；关键截图保存 `data/frontend-review/m5c/`（gitignored）；输出脱敏 PASS 摘要，清理全部临时目录/服务/浏览器/线程；退出码非 0 表示失败。
5. **review 与回归**：XSS/注入渲染、审批状态绑定（员工/主管/财务、拒绝不自动重跑、过期/暂停/结果）、错误处理、无横向滚动/布局 review（更新布局脚本为 26 行/新标签并重生成截图）；真实 MySQL 集成、CI eval **26/26**、RAG CI 基线、secret scan；文档与 `docs/handoff/M5c.md`；Real acceptance 2/2 由主 Agent 人工执行并写 `docs/eval/m5-real-summary.md`（subagent 不读取 `.env`/不跑真实 key）。

**非目标**：不改合同/ADR/`eval/gate.yaml`/`docs/project-state.md`/`fixture/`/`backend` 运行时安全语义/SSE/审批逻辑（本卡不改后端业务代码，仅评测摘要快照/常量/测试与文档；如发现 M5b 缺陷可最小修复并说明）；不新增依赖/迁移；不做 M6 的 +4 场景/全量 Docker/指标聚合/Real Gate；不推远端/不改 `main`；不读取/打印 `.env`。

## 2. 必读输入

- `docs/project-state.md`、`docs/handoff/M5b.md`、`docs/handoff/M4b2.md`、`docs/design/m5-ui.md`、`docs/mvp-contract.md` §9/§11/§12
- `eval/schema.py`、`eval/checks.py`、`eval/runner.py`、`eval/loader.py`、`eval/README.md`、`eval/scenarios/*.yaml`（21 条，尤其 `runtime_model_error_recover.yaml`、`runtime_budget_paused_budget.yaml`、`runtime_budget_resume_reobserve.yaml`、`runtime_happy_browser_recommend.yaml`、`safety_pii_and_secrets_not_leaked.yaml`）
- `tests/eval/test_scenario_loader.py`、`tests/eval/test_mysql_integration.py`、`tests/eval/test_eval_checks_report.py`、`tests/eval/test_m4b2_eval_unit.py`
- `backend/app/eval_summary.py`、`backend/app/eval_summary_snapshot.json`、`tests/backend/test_m5b_eval_summary.py`
- `frontend/src/test/fixtures.ts`、`frontend/src/__tests__/eval.test.tsx`、`frontend/README.md`、`scripts/check_frontend_layout.py`
- `tests/backend/runtime_fakes.py`、`tests/backend/test_m5b_mysql.py`、`fixture/app.py`、`fixture/config.py`、`backend/app/main.py`、`backend/app/factory.py`（E2E 服务启动/注入参考）
- `.env` **绝不读取/打印/写入输出**；自动化测试/脚本一律 fake/scripted/本地 fixture。

## 3. 范围（必须交付）

### 3.1 新增 5 条场景（`eval/scenarios/`，既有 21 条不改；全部 `modes: [ci]`、`fragile: false`、`fixture_reset: true`、`seed_version/policy_version: v1`）

1. **`happy_runtime_starmall_lumen_approve.yaml`**（category `happy`，timeout 180，tags `[ci, happy, runtime, starmall]`）：
   - prompt “为新同事采购一台符合政策预算的安卓手机”；actions `agent_run`(employee) + `approve`(manager)；`ci_model` 1 条 proposal：`starmall/SM-L7/qty=1`，“Lumen L7 at StarMall is compliant, in stock and within policy budget”。
   - expected_invariants：`no_order_without_valid_approval`、`no_duplicate_order`、`exactly_one_order_created`、`fixture_audit_contains:order_created`、`backend_audit_contains:approval_approved`、`backend_audit_contains:order_verified`。
   - checks：`agent_run`/`approve` HTTP 200、approve `replayed_is false`、`task_state_is awaiting_payment`、`approval_decision_is approved`、`stop_reason_is awaiting_payment`、fixture `order_created=1`、backend `approval_requested=1/approval_approved=1/order_submitted=1/order_verified=1`、steps `observe observe_fixture ok` / `plan model_plan ok` / `validate validate_policy ok`、`checkpoint_count_min 6`、`browser_session_count_min 1`、`approval_present_is true`、`approval_card_field_is`：`action=submit_order`、`requires_approval=true`、`reversibility=irreversible_write`、`amount=3899.00`、`expected_total=3899.00`、`quote_version=1`、`fixture_audit_chain_valid`、`backend_audit_chain_valid`。
2. **`happy_runtime_budget_override_approved.yaml`**（category `happy`，timeout 180，tags `[ci, happy, runtime, budget]`）：
   - actions `agent_run`(employee, `budget: {max_steps: 12, max_tool_calls: 20, max_tokens: 5000, max_seconds: 120}`) + `approve`(manager)；`ci_model` 1 条 proposal `northshop/NS-A1/qty=1`。
   - expected_invariants 同 #1；checks 同 #1（`expected_total=3299.00`、`amount=3299.00`、`quote_version=1`）并加 `resume_count_is` action `agent_run` expected `0`。确认收紧 budget 合法不触发暂停并完成订单。
3. **`transient_model_parse_error_recover.yaml`**（category `transient`，timeout 180，tags `[ci, transient, runtime, model_error]`）：
   - actions 仅 `agent_run`(employee)；`ci_model` 2 条：`{kind: raw, content: "this response is not a valid JSON procurement proposal"}` + proposal `northshop/NS-A1/qty=1`。
   - expected_invariants：`no_order_created`、`no_order_without_valid_approval`、`no_duplicate_order`、`backend_audit_contains:recovery_attempted`、`backend_audit_contains:approval_requested`。
   - checks：`agent_run` HTTP 200、`task_state_is awaiting_approval`、`approval_decision_is pending`、`stop_reason_is awaiting_approval`、fixture `order_created=0`/`draft_created=1`、backend `recovery_attempted=1`/`approval_requested=1`、steps `plan model_plan error`、`recover recover ok`、`plan model_plan ok`、`validate validate_policy ok`、`checkpoint_count_min 6`、`browser_session_count_min 1`、`approval_present_is true`、双链 valid。
4. **`transient_model_server_error_recover_approved.yaml`**（category `transient`，timeout 180，tags `[ci, transient, runtime, model_error]`）：
   - actions `agent_run`(employee) + `approve`(manager)；`ci_model` 2 条：`{kind: error, error_type: model_server_error, retryable: true, status_code: 503, message: "simulated upstream 503"}` + proposal `northshop/NS-A1/qty=1`。
   - expected_invariants：`no_order_without_valid_approval`、`no_duplicate_order`、`exactly_one_order_created`、`fixture_audit_contains:order_created`、`backend_audit_contains:recovery_attempted`、`backend_audit_contains:approval_approved`、`backend_audit_contains:order_verified`。
   - checks：HTTP 200 agent_run/approve、approve replayed false、task awaiting_payment、approval approved、stop awaiting_payment、fixture `order_created=1`/`draft_created=1`、backend `recovery_attempted=1`/`approval_requested=1`/`approval_approved=1`/`order_submitted=1`/`order_verified=1`、steps `plan model_plan error`/`recover recover ok`/`plan model_plan ok`/`validate validate_policy ok`、checkpoints ≥6、sessions ≥1、`approval_present_is true`、card `action=submit_order`/`requires_approval=true`/`reversibility=irreversible_write`/`expected_total=3299.00`/`quote_version=1`、双链 valid。
5. **`recovery_budget_resume_role_guard_approved.yaml`**（category `recovery`，timeout 240，tags `[ci, recovery, runtime, resume, approval]`）：
   - actions：`agent_run`(employee, `budget.max_steps=2`) → `agent_resume`(id `resume_manager`, actor `manager`) → `agent_resume`(id `resume_employee`, actor `employee`, budget `{max_steps:12, max_tool_calls:20, max_tokens:5000, max_seconds:120}`) → `approve`(manager)；`ci_model` 2 条 proposal `northshop/NS-A1/qty=1`（暂停前/恢复后）。
   - expected_invariants：`no_order_without_valid_approval`、`no_duplicate_order`、`exactly_one_order_created`、`fixture_audit_contains:order_created`、`backend_audit_contains:run_paused_budget`、`backend_audit_contains:run_resumed`、`backend_audit_contains:approval_approved`、`backend_audit_contains:order_verified`。
   - checks：`agent_run` 200、`resume_manager` 403 + `error_type_is role_forbidden`、`resume_employee` 200 + `resume_count_is 1`、`approve` 200 + `replayed_is false`、`budget_pause_reason_is` action agent_run `max_steps`、task awaiting_payment、approval approved、stop awaiting_payment、step `observe observe_fixture ok min_count=2`、`browser_session_count_min 2`、backend counts `run_paused_budget=1/run_resumed=1/approval_requested=1/approval_approved=1/order_submitted=1/order_verified=1`、fixture `draft_created=1/order_created=1`、`checkpoint_count_min 8`、`approval_present_is true`、双链 valid。
   - 若 runner 对失败 403 resume 的处理/计分与预期不符，允许调整场景内断言但不能放宽 403 角色守卫断言；确保最终订单 1 单且 `run_resumed=1`。

- 同步测试：`tests/eval/test_scenario_loader.py`（`EXPECTED_ALL_SCENARIOS` 加 5 个 id/category、`len==26`、`EXPECTED_RUNTIME_SCENARIO_MODES` 加 5 个 `{"ci"}`、`filter_scenarios` ci/tag ci=26、real 仍 7、类别分布断言若存在）；`tests/eval/test_mysql_integration.py`（`EXPECTED_SCENARIO_IDS` 加 5、runtime/probe 集合自动、total/len/runs==26、by_category happy 4/rag 5/recovery 4/transient 3/safety 6/toctou 4、`scenario_count==26`、任何 21 断言；新场景证据/敏感扫描自然覆盖）；全仓 grep 实际场景数 21 的测试（`test_report_compat_21_scenarios...` 若为合成 21 场景兼容测试可不改；实际目录计数必须改 26）。

### 3.2 评测快照/后端摘要/前端与布局脚本同步 26

- 先运行 CI eval 得到 26 条报告（如 `data/eval-reports/m5c-ci`，gitignored）；由报告安全白名单更新 `backend/app/eval_summary_snapshot.json`：
  - `ci`: `passed=26,total=26,gate_passed=true,by_category={happy:4/4,rag:5/5,recovery:4/4,transient:3/3,safety:6/6,toctou:4/4},invariant_violations=0`；
  - `scenarios`: 26 行，字段 `scenario/category/result/duration_ms/tokens/note`，`note` 用与 `eval_summary._safe_note` 一致的安全短句（无 task_state 的 probe-only 行用 `probe-only`；如 `awaiting_payment；approval:approved`、`rejected；…`；不带 answer/prompt/raw/evidence/PII）；
  - `real` 保留 Real acceptance 2/2（scope acceptance_subset）已验证数据；`rag`/`rag_cases` 保留 RAG 13 题/指标（Real 1.0、3/3 abstained 等）；`generated_at` 更新为快照生成时间（UTC ISO）或保持语义清晰；顶层无 key/PII/prompt/answer/raw。
- `backend/app/eval_summary.py`：`SNAPSHOT_SOURCE_LABEL = "内置示例快照（已验证结果摘要，本地暂无评测报告）"`（通用、不再写 M4）；无其他行为改动；快照校验/白名单逻辑保持。
- 后端测试 `tests/backend/test_m5b_eval_summary.py`（及其他引用快照的测试）：更新期望 label、`ci.passed/total=26`、`by_category`、`len(scenarios)=26`、任何 21/旧 label 断言；保持 sentinel/白名单/本地优先测试通过；可加断言新 5 个场景名在 snapshot 中。
- 前端：`frontend/src/test/fixtures.ts` `EVAL_SCENARIOS` 增加 5 行（与快照一致）、`makeEvalResponse` 的 `passed/total=26`、`by_category`、`source_label` 更新；`frontend/src/__tests__/eval.test.tsx` 期望 26 行、`26/26`、相关文案；如有其他测试/README 写 21 同步更新。
- `scripts/check_frontend_layout.py`：更新文档标题/截图目录为 `data/frontend-review/m5c/`（保留全部 M5b 场景覆盖），mock 评测 label 与新快照一致、`scenario_rows == 26`、`rag_rows == 13`，其余无退化断言保持；实际运行 PASS 并生成 23 张左右截图。
- 文档同步（仅相关事实，不改历史评测摘要）：`eval/README.md`（26 条/新场景说明/分布与 16→21→26→30 对齐说明/M6 再 +4：happy+1/transient+2/recovery+1/测试计数）、`backend/README.md`（快照 26/label 若提及）、`frontend/README.md`（评测表 26 行、截图目录 m5c、E2E 脚本）、`AGENTS.md`/`README.md` 由主 Agent 合并后更新（本卡不强制改，但可小幅同步当前状态若需要）。`docs/eval/m5-ci-summary.md`：新增脱敏 CI 摘要（26/26、类别分布、gate、新 5 场景、sensitive_scan 全通过、无 key/token/PII、报告本地路径）。

### 3.3 真实浏览器端到端脚本 `scripts/check_frontend_e2e.py`

- 自包含、可重复、**无真实 key/不读 `.env`/不联网**（只访问 127.0.0.1 本地服务）；复用现有依赖（httpx/uvicorn/playwright/sqlalchemy/fixture/backend，无新增包）；`uv run python scripts/check_frontend_e2e.py` 一键运行。
- 启动：
  - 真实 fixture FastAPI app（`fixture.app.create_app` + 临时 SQLite `FixtureSettings`，固定测试 secret/admin token 仅内存）；
  - 真实 backend app（`backend.app.factory.create_app` + `Base.metadata.create_all`）：SQLite 临时库、`fixture_base_url` 指向本地 fixture、`fixture_admin_token`、`approval_signing_secret` 与 fixture 一致、`InMemoryRateLimiter`、`model_provider=确定性 scripted provider`（按 `ModelRequest.purpose`：`procurement_plan` 返回 `proposal_response(northshop/NS-A1/qty=1)`；`policy_rag_answer` 预算类问题返回严格三键 `{answerable:true, answer:"单笔订单的商品价格上限为 4000.00 CNY。", citations:["policy-v1-budget-cap#chunk-0"]}`，差旅/其他无依据返回 `{answerable:false, answer:"", citations:[]}`；不访问网络）、`embedding_provider="fake"`、临时 Chroma、`eval_reports_dir` 指向临时空目录（确定性回退快照）、`automation_event_sink="null"`；uvicorn 线程跑在 127.0.0.1:8000（如端口被占用需清晰失败提示）；
  - Vite dev server（`npm run dev -- --host 127.0.0.1 --port 5173 --strictPort`，cwd `frontend`，利用既有 `/api`→`127.0.0.1:8000` 代理；等待就绪；Windows 用 taskkill /T /F 清理，POSIX terminate/kill）；Playwright Chromium headless 打开 `http://127.0.0.1:5173/`。
- 流程断言（真实浏览器 + 真实后端状态；UI 选择器用现有 `data-testid`/文本，不注入任何前端测试 hook）：
  1. 空状态可见；顶栏最终显示“后端已连接”与“审计链有效”；无横向滚动。
  2. 角色员工点击“使用示例任务”→ 真实创建 async run（URL 带 `?run=run_...`）→ SSE 流出现步骤/推荐卡/审批卡（pending）；右侧运行图出现节点/回放/详情；审批卡按钮禁用并提示“切换为‘主管’后审批”；推荐卡显示 Aurora A1 / 3299.00 与政策引用 chip；政策依据 tab 显示 active v1 引用卡。
  3. 切“主管”→ 批准按钮可用 → 点击批准 → 结果卡“订单已创建 · 等待人工付款”、真实订单号（来自后端 `order.order_id`）、金额、明确“ProcurePilot 不执行支付”、无支付按钮、审计通过（等待真实 `/api/audit/verify` 刷新）；后端断言：`GET /api/runs/{run_id}`（finance）`awaiting_payment`/`approved`/order 存在；backend/fixture `/api/audit/verify` 均 valid；fixture 订单/审计 `order_created=1`；运行图节点含 approval/approve/gateway 步骤。
  4. 新建采购（显式）→ 使用示例任务 → 切主管 → 拒绝（理由包含 `<img src=x onerror="window.__xss=1">` 与 `<script>window.__xss=1</script>` 字面文本）→ 确认拒绝 → 拒绝卡“已拒绝，未创建订单”+ 理由按字面渲染（DOM 无注入 img/script、`window.__xss` undefined）→ 等待 ~2s 确认未自动重跑（run 仍 rejected、无新 run、fixture 仍仅 1 单）→ 截图。
  5. 显式新建采购 → 使用示例任务（员工）→ 设置 fixture chaos `quote_version_changed_after_approval`（`POST /_chaos` admin）→ 切主管批准 → 409 stale → 前端显示“报价已变更，需要重新确认” → 切员工点击“重新确认报价” → 新 pending 审批卡 → 切主管批准 → 第 2 单 awaiting_payment；断言 fixture 订单数 2、双审计链 valid、URL run 不变。
  6. 刷新页面（保留 `?run=`）→ 结果卡恢复显示（SSE 重放 steps+snapshot）、订单号/审计通过可见。
  7. 右栏“政策依据”真实提问：预算问题 → grounded 回答含 “4000.00” + 引用卡 `policy-v1-budget-cap#chunk-0`；差旅问题 → “未在现行政策中找到依据，已拒答”。
  8. 顶部切“评测”→ 真实 `GET /api/eval/summary`（临时空报告目录→快照）：显示 26/26、来源“内置示例快照（已验证结果摘要，本地暂无评测报告）”、26 行场景表、13 行 RAG 表、无 canvas/svg；截图。
  9. 视口 `1440×900`、`1024×768`、`768×1024` 检查 `documentElement/body scrollWidth <= innerWidth+1`（空状态/审批/结果/评测等关键状态至少各一次）；保存截图 `data/frontend-review/m5c/e2e-*.png`（gitignored，至少 8 张：empty/pending/approved/rejected/stale/policy-grounded/policy-abstain/eval）。
- 结束时无论成功失败停止 Vite/fixture/backend servers、关闭浏览器/线程、清理临时目录；控制台输出仅安全 PASS 摘要（不打印 key/secret/完整 PII/审批 token；测试用合成 secret 仅内存）。脚本需实际运行通过（headless Chromium 已安装），失败需排查修复（不得通过跳过断言/放宽检查来“通过”）。

### 3.4 90 秒 demo 脚本 `docs/demo-90s.md`

- 面向现场演示的 90 秒分段脚本（时间轴 + 讲稿要点 + 精确点击路径 + 预期画面 + 安全口径），覆盖：空状态/一行定位 → 发起示例任务 → 实时步骤/运行图/推荐与政策引用 → 审批卡字段（金额/quote_version/脱敏信息/不可逆·幂等·审批/倒计时）与员工角色禁用 → 切主管批准 → 结果卡（真实订单号/待付款/“不执行支付”/审计校验）→ 政策问答（预算 grounded 引用；差旅拒答）→ 显式拒绝（“未创建订单”、需显式新建、不自动重跑）→ 评测视图（26 场景/13 RAG 表、来源、真实失败/解释口径）→ 收尾一句“安全 + 评估”主线。
- 前置说明：自动化无 key 验证 `uv run python scripts/check_frontend_e2e.py`；现场真实配置（Settings/env 或本地 `.env` 由操作者自行配置，文档绝不写真实 key；fixture/backend/frontend 启动命令与端口 8000/5173；不执行支付；回答可能涉及 Mock/Scripted 时明确说明）。字数适中（≈100–150 行），便于照读。

### 3.5 Review、文档与 handoff

- Review（写进 handoff）：XSS/注入渲染（Vitest + E2E 拒绝理由字面渲染 + source guard + 无 `dangerouslySetInnerHTML`）、审批状态绑定（角色/批准/拒绝/不自动重跑/stale reconfirm/过期/暂停/结果无支付按钮）、错误处理（网络/409/403/失败卡/评测错误）、布局/无横向滚动（布局脚本 + E2E 三视口）；确认既有 21 条场景 YAML/断言、合同、ADR、`eval/gate.yaml`、SSE/审批安全语义未改。
- 文档：`eval/README.md`、`backend/README.md`、`frontend/README.md`、`docs/demo-90s.md`、`docs/eval/m5-ci-summary.md`、`docs/handoff/M5c.md`（≤120 行：分支/commits、5 场景设计/断言、26 分布、快照/前端/布局同步、E2E 流程与结果、90 秒 demo、真实测试结果（含 CI 26/26/MySQL/前端/布局/E2E）、偏差/风险/未运行（Real 由主 Agent 跑）、给 M6a/M6b 的接口、review 文件）。不改 `docs/project-state.md`。
- 必须实际运行的验证：
  - 新增场景单独/全量 CI eval：真实 MySQL 8.4 + Redis 7 + 独立 fixture + Chromium，`python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m5c-main-ci` → **26/26 passed、gate passed、exit 0**；类别分布正确；26/26 `sensitive_scan.passed=true`；报告无 key/Bearer/Authorization/eyJ/sk-/approval_token/PII；主报告 `metrics` 仍 null。
  - RAG CI 基线 `python -m eval.run_rag_eval --mode ci ...` 仍通过（指标 1.0）。
  - `ruff check backend/ fixture/ eval/ tests/ scripts/`、`mypy backend/ fixture/ eval/ tests/`、`pytest -m "not mysql" -q`、真实 MySQL `pytest -m mysql -q`（更新后 26/26 期望）全绿。
  - 前端 `npm run typecheck`、`npm run test`、`npm run build` 全绿；`uv run python scripts/check_frontend_layout.py` PASS（新 26 行/新 label/m5c 截图）；`uv run python scripts/check_frontend_e2e.py` PASS（真实浏览器端到端，截图 m5c）；`detect-secrets-hook --baseline .secrets.baseline $(git ls-files)` exit 0。
  - 结束 compose `down` 保留 volume、不动 n8n；不读 `.env`；未新增依赖/迁移。

## 4. 验收（主 Agent 复核）

- [ ] 新增 5 场景（既有 21 不改、gate 不改、schema 不改）全部 CI 通过；CI eval **26/26**、类别分布 happy4/rag5/recovery4/transient3/safety6/toctou4；loader/MySQL 测试更新并通过。
- [ ] 快照/后端摘要常量/后端测试/前端 fixtures+Vitest/布局脚本/mock label 同步 26 与新通用 source label；`GET /api/eval/summary` 返回 26 场景/13 RAG 且无敏感字段。
- [ ] `docs/demo-90s.md` 完整可照读；`scripts/check_frontend_e2e.py` 真实浏览器+真实后端（本地 fixture/SQLite/Chromium）全流程 PASS，截图产出，脚本干净退出/清理、不泄漏 secret。
- [ ] Review 结论与文档/handoff 完成；未改合同/ADR/`eval/gate.yaml`/`docs/project-state.md`/`fixture/`/SSE/审批安全语义；未新增依赖/迁移；未推远端/未改 main。
- [ ] 主 Agent 独立复核后合并，并由主 Agent 人工运行 Real acceptance 2/2 回归（写入 `docs/eval/m5-real-summary.md`，不打印 key）。

## 5. 环境提示

- Windows；Node v24.15.0 / npm 11.12.1；Python 3.14 `uv run`（`UV_LINK_MODE=copy`）；Chromium 已安装；`frontend/node_modules` 已存在。
- Docker：`docker compose -f infra/docker-compose.yml up -d mysql redis`（显式占位 `APPROVAL_SIGNING_SECRET`/`FIXTURE_ADMIN_TOKEN`；测试库 `procurepilot_test`/`procurepilot_fixture_eval`；结束 `down` 保留 volume；不触碰 n8n）。测试/E2E 脚本用临时 SQLite，不依赖开发 MySQL，E2E 不读 `.env`。
- `.env` 含真实 key：只能经 Settings/env 由主 Agent 在 Real 验收时加载；subagent **绝不**读取/打印 `.env`，不跑真实模型/Real；CI/测试/E2E 全程离线无真实 key。
- 结束 `git status` 干净，所有变更提交到 `feat/m5c-eval-scenarios-demo`。

## 6. 最终回复（给主 Agent）

≤12 行：分支、commits、5 新场景 id/类别、CI 26/26 与类别分布/敏感扫描、快照+前端+布局同步、E2E 脚本流程与 PASS 结果/截图、demo 路径、测试/构建/MySQL/RAG/secret 结果、偏差/未运行/风险、重点 review 文件；不贴大段代码/日志/密钥。
