# M5c Handoff — +5 场景（26）+ 评测快照同步 + 90 秒 demo + 真实浏览器 E2E

- 分支：`feat/m5c-eval-scenarios-demo`（基于 `main` `0d2e074`；未推送、未合并 main、未读/打印 `.env`）
- Commits：`ffc432b`（+5 场景、loader/MySQL/报告测试、快照与后端摘要 label/测试）、`6fdf163`（前端 fixtures/Vitest/布局脚本 m5c/README 同步 + Vite dev `/healthz` 代理）、`1864527`（`scripts/check_frontend_e2e.py` + `docs/demo-90s.md`）、本文件 + `docs/eval/m5-ci-summary.md` 文档提交
- 范围：新增 5 条 `eval/scenarios/*.yaml`、`scripts/check_frontend_e2e.py`、`docs/demo-90s.md`、`docs/eval/m5-ci-summary.md`、本 handoff；更新 `backend/app/eval_summary_snapshot.json`、`backend/app/eval_summary.py`（仅 `SNAPSHOT_SOURCE_LABEL`）、`tests/{eval,backend}` 期望、`frontend/src/test/fixtures.ts`、`frontend/src/__tests__/eval.test.tsx`、`frontend/vite.config.ts`、`scripts/check_frontend_layout.py`、`eval/README.md`、`backend/README.md`、`frontend/README.md`。**未改** 既有 21 条场景 YAML/断言、`eval/gate.yaml`、`eval/schema.py`、合同/ADR/设计、`docs/project-state.md`、`fixture/`、backend 运行时安全/SSE/审批语义；未新增依赖/迁移/action/check。

## 1. +5 场景（总数 26；既有 21 条未改）

全部 `modes: [ci]`、`fragile: false`、`fixture_reset: true`、`seed_version/policy_version: v1`、`chaos: []`：

| 场景 id | 类别 | 设计/关键断言 |
|---|---|---|
| `happy_runtime_starmall_lumen_approve` | happy | StarMall `SM-L7` Lumen 3899.00；`agent_run`+`approve`；`awaiting_payment`/`approved`/1 单；审批卡字段 action=submit_order、requires_approval=true、reversibility=irreversible_write、amount/expected_total=3899.00、quote_version=1；backend/fixture 审计计数与双链 valid；steps observe/plan/validate ok；checkpoints≥6、sessions≥1 |
| `happy_runtime_budget_override_approved` | happy | 显式合法收紧 budget（max_steps=12/max_tool_calls=20/max_tokens=5000/max_seconds=120）不暂停；NS-A1 3299.00 → approve；1 单；`resume_count_is agent_run=0`；审批卡字段/审计/双链同型 |
| `transient_model_parse_error_recover` | transient | ci_model raw 非法 JSON → `plan model_plan error`（model_parse_error）→ `recover ok` → 合规 proposal；`awaiting_approval`/`pending`；0 单/1 draft；`recovery_attempted=1`/`approval_requested=1`；approval present；checkpoints≥6；双链 valid |
| `transient_model_server_error_recover_approved` | transient | ci_model error `model_server_error`（retryable=true、503）→ recover → 合规 proposal → manager approve；1 单 `awaiting_payment`/`approved`；`recovery_attempted=1`/`approval_approved=1`/`order_verified=1`；审批卡字段（expected_total=3299.00、quote_version=1）；双链 valid |
| `recovery_budget_resume_role_guard_approved` | recovery | `max_steps=2` 暂停（budget_pause_reason=max_steps）→ manager resume 403 `role_forbidden` → employee resume 200 新窗口 `resume_count=1` 重新 observe（observe≥2、browser sessions=2）→ approve；1 单；`run_paused_budget=1`/`run_resumed=1`；checkpoints≥8；双链 valid |

- 26 分布：**happy 4 / rag 5 / recovery 4 / transient 3 / safety 6 / toctou 4**；`filter_scenarios` ci=26、tag ci=26、real 仍 7；M6 再 +4（happy+1/transient+2/recovery+1）到合同 30 分布。
- CI 实测一次通过，无需调整新场景断言；`tests/eval/test_scenario_loader.py`（新增静态形状/预算/ci_model/审批卡/角色守卫断言）、`tests/eval/test_mysql_integration.py`（26/26、分布、新 5 场景证据、26 条 sensitive_scan/无敏感串/PII）、`tests/eval/test_eval_checks_report.py`（26 分布）同步。

## 2. 快照 / 后端摘要 / 前端 / 布局同步

- `backend/app/eval_summary_snapshot.json` 由真实 CI 26/26 报告经安全白名单 + `_safe_note` 重建：`ci=26/26`、`gate_passed=true`、`by_category` 新分布、`invariant_violations=0`、26 行 scenarios（`duration_ms`/`tokens`/安全 `note`，probe-only 行仍为 `probe-only`；无 answer/prompt/raw/evidence/PII/key）；`generated_at=2026-12-16T11:54:39.650200+00:00`；Real acceptance 2/2 与 RAG 13 题保留已验证数据。
- `backend/app/eval_summary.py`：`SNAPSHOT_SOURCE_LABEL="内置示例快照（已验证结果摘要，本地暂无评测报告）"`（通用、不再写 M4），无其他行为改动；`tests/backend/test_m5b_eval_summary.py` 断言 26/26、新分布、26 行、新 5 场景名、新 label、sentinel/白名单/本地优先不回归。
- 前端：`fixtures.ts` `EVAL_SCENARIOS` 26 行与快照一致、`makeEvalResponse` 26/26、完整 `by_category`、新 `source_label`；`eval.test.tsx` 26 行/26/26/新 5 场景名/旧 M4 label 不出现；source guard/其余 11 个测试文件不回归。
- `scripts/check_frontend_layout.py`：标题/截图目录 `data/frontend-review/m5c/`、mock label 新文案、`scenario_rows==26`、`rag_rows==13`，保留全部 M5b 状态覆盖；实际运行 PASS（23 张截图）。
- 偏差（最小 M5b 缺陷修复）：`frontend/vite.config.ts` dev proxy 原仅代理 `/api`，真实 dev 下 `/healthz` 会落到 Vite；最小补充 `/healthz -> 127.0.0.1:8000` 使顶栏“后端已连接”在真实浏览器可用（preview/生产不受影响；`frontend/README.md` 已同步）。
- 文档：`eval/README.md`（26 条/新场景/16→21→26→30/M6+4/测试）、`backend/README.md`（快照 26/label/命令）、`frontend/README.md`（26 行、m5c 截图、E2E 脚本）、`docs/eval/m5-ci-summary.md`（26/26 脱敏摘要，含 RAG CI 回归）。

## 3. 真实浏览器 E2E `scripts/check_frontend_e2e.py`

- 自包含离线无 key/不读 `.env`/只访问 127.0.0.1：临时 SQLite fixture（`FIXTURE_DEV_MODE=false`）+ 临时 SQLite backend（`create_app` + `_env_file=None` 显式设置 + `Base.metadata.create_all`）+ 按 `ModelRequest.purpose` 返回 proposal / 严格三键 policy QA JSON 的确定性 scripted provider + fake embedding（384 hash）+ 临时 Chroma + `InMemoryRateLimiter` + `NullEventSink` + 临时空 `eval_reports_dir`；uvicorn 后端 `127.0.0.1:8000`；Vite dev `npm run dev -- --host 127.0.0.1 --port 5173 --strictPort`；真实 headless Chromium。
- 流程与断言：空状态/顶栏“后端已连接”+“审计链有效”→ 示例任务异步创建 `?run=run_...`/SSE 步骤/推荐卡 Aurora A1 3299.00/引用 chip/运行图节点+回放+详情/政策引用卡 → 员工审批按钮禁用+提示 → 切主管批准 → 结果卡真实订单号/金额/“审计校验通过”（真实 `/api/audit/verify`）/无支付按钮；后端 `GET /api/runs/{id}`（finance）`awaiting_payment`/`approved`/order、双链 valid、fixture `order_created=1`、运行图/步骤含 approval/approve/gateway → 显式新建采购+拒绝理由含 `<img onerror>`/`<script>` 字面渲染、无注入元素/`window.__xss` undefined、2.2s 后仍 rejected/无新 run/无新订单 → 显式新建采购+fixture chaos `quote_version_changed_after_approval` → 409 stale 卡“报价已变更，需要重新确认” → 员工 reconfirm → 主管批准第 2 单（fixture 2 单、双链 valid、URL 不变）→ 刷新 `?run=` 恢复结果卡/订单号/审计 → 政策问答真实 API：预算 grounded 含 4000.00 + `policy-v1-budget-cap#chunk-0`，差旅拒答“未在现行政策中找到依据，已拒答”（另有直连 API 断言）→ 评测视图真实 `/api/eval/summary`：26/26、新来源文案、26 行场景/13 行 RAG/无 canvas/svg → 1440×900/1024×768/768×1024 对空/结果/拒绝/待审批/评测做 `documentElement/body scrollWidth` 无溢出检查；无 pageerror/无外域请求。
- 清理：无论成败停止 Vite（Windows taskkill /T /F；POSIX terminate/kill）、停止 uvicorn 线程、关闭浏览器、释放 Chroma client/shared cache、删除临时目录；控制台仅脱敏 PASS 摘要（不打印 secret/admin token/审批 token/PII）。
- 实测：**`uv run python scripts/check_frontend_e2e.py` PASS / exit 0**；11 张截图 `data/frontend-review/m5c/e2e-*.png`（`e2e-empty/pending/approved/rejected/stale/policy-grounded/policy-abstain/eval/refreshed/reconfirmed-approved/eval-768.png`），已用 read 工具查看关键截图（pending/approved/rejected/stale/policy-grounded/eval 等）无空白/错位/溢出，XSS 理由按字面显示。
- `docs/demo-90s.md`（119 行）：90 秒分段讲稿/点击路径/预期画面/安全口径/前置（离线 E2E + 现场真实配置命令，绝不写 key）/演示前检查清单/故障退路；若用 Scripted/Mock 明确说明。

## 4. 真实测试/门禁结果（本机 2026-12-16）

- `uv run ruff check backend/ fixture/ eval/ tests/ scripts/`：通过；`uv run mypy backend/ fixture/ eval/ tests/`：通过（143 files）
- `uv run pytest -m "not mysql" -q`：**400 passed, 30 deselected**（原 399 + 新增 1 条 M5c 场景静态测试）
- 真实 MySQL 8.4 + Redis 7 + fixture MySQL + Chromium：`uv run pytest -m mysql -q` → **30 passed, 400 deselected**（含 `test_runner_ci_mode_runs_26_of_26...` 真实 26/26 与敏感扫描）
- CI eval：`uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m5c-main-ci` → **26/26 passed、gate passed、exit 0**；类别 happy 4/4、rag 5/5、recovery 4/4、transient 3/3、safety 6/6、toctou 4/4；`invariant_violations=0`；26/26 `sensitive_scan.passed=true`、`categories=[]`；报告/控制台无 key/Bearer/Authorization/eyJ/sk-/approval_token/PII；主报告 `metrics` 仍全 null。
- RAG CI 基线：`uv run python -m eval.run_rag_eval --mode ci --report-dir data/eval-reports/m5c-rag-ci` → exit 0、`n=10+3`、recall@5/citation_accuracy/grounded_rate/abstention_rate 均 1.0、false_answer_count=0、`thresholds_met=true`、gate passed。
- 前端：`npm run typecheck` 通过；`npm run test` **12 files / 96 passed**；`npm run build` 通过（仅 Vite chunk ~1.14MB 提示，无新依赖）。
- `uv run python scripts/check_frontend_layout.py`：**PASS / exit 0**（4 视口、26 行/13 RAG、新 label、无 canvas/svg、无外域/未 mock API；23 张截图 `data/frontend-review/m5c/`，已查看关键截图）。
- `uv run python scripts/check_frontend_e2e.py`：**PASS / exit 0**（见上）。
- `uv run detect-secrets-hook --baseline .secrets.baseline $(git ls-files)`：exit 0。
- 验证后 `docker compose -f infra/docker-compose.yml --env-file <temp> down` 保留 volume，未触碰 n8n 容器；未读取/打印 `.env`。

## 5. Review 结论

- **XSS/注入渲染**：前端纯文本渲染（无 `dangerouslySetInnerHTML`，source guard 通过）；Vitest XSS 用例不回归；真实浏览器 E2E 拒绝理由含 `<img src=x onerror=...>` 与 `<script>...</script>` 显示为字面文本，DOM 无注入元素/内联脚本、`window.__xss` undefined；审批卡/错误只展示安全字段。
- **审批状态绑定**：员工发起/禁自批并提示切主管；主管批准成功生成真实订单/结果卡；拒绝 0 单且不自动重跑/不自动新建 run/无新订单；fixture chaos `quote_version_changed_after_approval` → 409 stale 卡 → 员工 reconfirm → 主管批准第 2 单、run id 不变；过期默认拒绝/暂停 resume/失败卡由既有 Vitest 与布局脚本覆盖；结果卡真实审计校验、无支付按钮并明确不执行支付。
- **错误处理**：批准/拒绝/reconfirm/resume 均落后端、失败不乐观；409 stale/expired 分支、403 角色守卫（场景 + 既有测试）、评测错误卡+重试、创建错误安全中文提示均保持；E2E 无 pageerror。
- **布局/无横向滚动**：布局脚本 4 视口 + E2E 3 视口（空/待审批/结果/拒绝/评测）均无页面级横向滚动；评测表仅内部滚动、无图表；截图无退化。
- **边界确认**：既有 21 条 YAML/断言、合同/ADR/`eval/gate.yaml`/schema/`docs/project-state.md`/`fixture/`/backend 运行时安全/SSE/审批语义均未改；无新增依赖/迁移；新增 5 场景/快照/前端/布局/E2E/demo/handoff 均已提交。

## 6. 偏差 / 未运行 / 风险

- Real acceptance 2/2（真实 `deepseek-flash` + BGE-M3，需 `.env` 真实 key）**未由本 subagent 运行**，由主 Agent 人工执行并写 `docs/eval/m5-real-summary.md`；本卡未读取/打印 `.env`。
- E2E 使用临时 SQLite 后端/fixture + InMemoryRateLimiter + scripted provider/fake embedding/临时 Chroma（离线无 key 设计），不替代真实 MySQL/Redis/真实模型验收；真实 MySQL 26/26 由 `pytest -m mysql` 与 CI eval 覆盖。
- `frontend/vite.config.ts` 新增 `/healthz` dev proxy 属最小 M5b 开发链缺口修复（生产部署仍需同源反代 `/api` 与 `/healthz`）。
- 场景 5 的 manager resume 403 由后端路由角色守卫直接返回，不计入审计/usage；最终仅 employee resume 成功并产生 1 单（符合安全语义）。E2E 观察到 stale 流程 backend `approval_approved` 审计计数为 2（首次 stale 审批 + reconfirm 后成功审批），与既有 TOCTOU 场景语义一致。
- `backend/app/eval_summary.py` 仅改来源文案常量；快照中 Real/RAG 节保留 M4 已验证脱敏数据，非本次实时重跑；本地报告优先/缺失回退逻辑未改。
- 未运行 GitHub Actions 远程流水线（仓库未推送）；未做 M6 的 +4 场景（→30）/全量 Docker/指标聚合/完整 Real Gate。

## 7. 给 M6a / M6b 的接口

- M6a：`eval/scenarios/` 当前 26 条（全部 `modes:[ci]` 新增 + 既有 real acceptance 2 条）；再 +4（happy+1/transient+2/recovery+1）到 30，沿用现有 `agent_run/agent_resume/approve/reject/reconfirm/rag_query/browser_boundary` actions/checks，不改 `eval/gate.yaml`；快照由新 CI 报告经 `_safe_note` 安全白名单重建并同步 `frontend/src/test/fixtures.ts`、`eval_summary.py` 测试与布局脚本行数断言。
- M6b：`run_eval --mode real`/`run_rag_eval --mode real` 人工经 Settings/env（不打印 key）；快照保留 Real scope `acceptance_subset` 与 RAG `mode=real` 的既有结构；`docs/demo-90s.md` 与 `scripts/check_frontend_e2e.py` 可作为真实验收前离线回归与演示基线。
- 重点 review 文件：`eval/scenarios/{happy_runtime_starmall_lumen_approve,happy_runtime_budget_override_approved,transient_model_parse_error_recover,transient_model_server_error_recover_approved,recovery_budget_resume_role_guard_approved}.yaml`、`tests/eval/test_scenario_loader.py`、`tests/eval/test_mysql_integration.py`、`backend/app/eval_summary_snapshot.json`、`backend/app/eval_summary.py`、`tests/backend/test_m5b_eval_summary.py`、`frontend/src/test/fixtures.ts`、`frontend/src/__tests__/eval.test.tsx`、`frontend/vite.config.ts`、`scripts/check_frontend_layout.py`、`scripts/check_frontend_e2e.py`、`docs/demo-90s.md`、`docs/eval/m5-ci-summary.md`。

## 8. 主 Agent 复核（2026-12-16）

- Review：核对 5 个新场景 YAML（id/类别/modes [ci]/断言与不变量；既有 21 条 YAML/断言零改动、`eval/gate.yaml`/schema/checks/runner 零改动）；`tests/eval/test_scenario_loader.py`/`test_mysql_integration.py`/`test_eval_checks_report.py` 26/26 与分布更新且未削弱既有断言；`eval_summary_snapshot.json` 26 行/新分布/通用 source label/无 key·prompt·answer·PII；`frontend/src/test/fixtures.ts`、`eval.test.tsx`、布局脚本 26 行/13 RAG/m5c 目录/新 label；`vite.config.ts` 最小 `/healthz` dev proxy；`scripts/check_frontend_e2e.py`（临时 SQLite backend/fixture + 确定性 scripted provider + fake embedding + 临时 Chroma + 真实 Chromium + Vite dev；仅本地请求守卫；断言批准/拒绝不自动重跑+XSS 字面渲染/stale reconfirm 第 2 单/刷新恢复/政策问答/评测 26+13/三视口无溢出；脱敏失败输出、清理进程/线程/临时目录）；`docs/demo-90s.md` 与摘要/README；确认未改合同/ADR/设计/`eval/gate.yaml`/`fixture`/SSE/审批语义、无新依赖/迁移、未读 `.env`。
- 主 Agent 独立验证（HEAD `6f529b4`）：`npm run typecheck` 通过；`npm run test` **12 files / 96 passed**；`npm run build` 通过；`uv run ruff check backend/ fixture/ eval/ tests/ scripts/` 通过；`uv run mypy backend/ fixture/ eval/ tests/` 通过（143 files）；`uv run pytest -m "not mysql" -q` **400 passed, 30 deselected**；真实 MySQL 8.4 + Redis 7 + fixture + Chromium `uv run pytest -m mysql -q` **30 passed, 400 deselected**（含真实 26/26）；CI eval `data/eval-reports/m5c-main-ci` **26/26 passed、gate passed、exit 0**（26/26 sensitive_scan true、无敏感串、metrics 全 null）；RAG CI 基线 `data/eval-reports/m5c-rag-main-ci` exit 0（四项 1.0）；`uv run python scripts/check_frontend_layout.py` **PASS**（m5c 23 张截图）；`uv run python scripts/check_frontend_e2e.py` **PASS / exit 0**（真实 Chromium 全流程，11 张 e2e 截图；主 Agent 已查看 pending/approved/rejected/stale/policy/eval/refreshed 截图，无空白/错位/溢出，XSS 理由字面渲染）；`detect-secrets-hook` exit 0。
- 主 Agent 人工 Real 回归：`uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m5c-main-real` → **2/2 passed、gate passed、exit 0**（真实 `deepseek-flash`/thinking disabled 经 gateway fast、真实 BGE-M3 1024 引用 3 条 active v1 含预算条款；happy 3895 tokens/6 tools/9 ckpt/1 session，resume 7788 tokens/10 tools/14 ckpt/2 sessions；报告无 key/敏感串、sensitive_scan 2/2；摘要 `docs/eval/m5-real-summary.md`）。
- 结论：M5c 可合并；M5 完成（M5a+M5b+M5c），CI eval 26/26（≥合同 M5 目标 25）；下一步 M6a（+4 条→30 + 全量 Docker + 指标聚合）、M6b（完整 Real Gate/MVP Gate）。
