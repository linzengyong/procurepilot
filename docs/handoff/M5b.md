# M5b Handoff — 真实链路接入（异步启动 + SSE + 评测摘要 + 前端真实化）

- 分支：`feat/m5b-realtime-workbench`（基于 `main` `4142e6c`；未推送、未合并 main、未改 main）
- Commits：`e4e7965`（后端异步启动/SSE/评测摘要/快照/测试）、`3372b26`（前端真实化 + 12 files/96 tests）、`09bfa43`（MySQL 集成用例 + mocked 布局脚本）、本文件与 README 提交
- 范围：新增 `backend/app/{sse,eval_summary}.py`、`backend/app/eval_summary_snapshot.json`、`frontend/src/api/*`、`frontend/src/domain/{policy,eval,runState,runView,sampleTasks}.ts`、`tests/backend/test_m5b_{async_sse,eval_summary}.py`、前端 12 个测试文件（96 tests）；修改 `backend/app/{config,factory,routes,runtime_service}.py`、`.env.example`、`frontend/src/*`（删除 `src/preview/index.ts`）、`scripts/check_frontend_layout.py`、`backend/README.md`、`frontend/README.md`。**未改** `docs/project-state.md`、合同/ADR/设计文档、`eval/`（含 gate/场景）、`fixture/`；未新增依赖/迁移；未读取/打印 `.env`。

## 后端 API/SSE 契约与边界

- **`POST /api/agent/runs/async`**（employee）：校验/限流同同步端点；同步建 Run（`planning/running`）+ `run_created` 审计 + `run.started` 后立即 **202** `{run_id,task_state:"planning",run_status:"running",stop_reason:null,events_url:"/api/runs/{run_id}/events",created_at}`（无卡片/推荐/PII）。后台 app 级 `ThreadPoolExecutor(max_workers=ASYNC_RUN_MAX_WORKERS=2)` 跑共享逻辑（`_prepare_agent_run`/`_execute_initial_state`/`_build_response`，与同步 `POST /api/agent/runs` 完全同源）；`create_app` 可注入 `run_executor`/`background_runner`；lifespan 有界等待 2s 后 `shutdown(cancel_futures=True)`；后台异常 worker 捕获并安全落 `failed`（仅异常类型名，不泄密钥）；提交失败安全标 failed 并返 503 `run_dispatch_failed`（含 `run_id`/run 摘要），不遗留 planning。每线程短 Session + `write_guard`。
- **`GET /api/runs/{run_id}/events`**（任意角色）：只读；缺失/未知角色 401、非法 `Last-Event-ID` 400 `invalid_last_event_id`、run 不存在流前 404 `run_not_found`；头 `text/event-stream; charset=utf-8`、`Cache-Control: no-cache, no-transform`、`X-Accel-Buffering: no`。事件 `id` = 持久化 `steps.step_no`（无 step 为 0）；重连跳过 `step_no<=last` 重放新 steps + 必发当前 snapshot；未来值视为已见全部；稳定/暂停态（awaiting_approval/awaiting_user_confirmation/awaiting_payment/completed/rejected/failed/cancelled/paused_budget）发 snapshot→done 后关闭；运行中（planning/executing/reconciling/unknown）异步 sleep 轮询新 steps + 按快照指纹（run/卡片/审批/推荐/引用/草稿/订单/错误/最新 step_no）变化重发 snapshot；空闲 `: keep-alive`（默认 15s，无 id）；最大流时长 120s 优雅关闭；poll 0.5s；`Settings` 可注入短值；取消/断连退出无泄漏。`step.payload` 递归剥离 `jti/approval_token/token/secret/authorization/api_key/password` 等（保留 token 计数字段）；snapshot 白名单 `run/approval_card/approval(无 jti)/recommendation/policy_citations(active v1, excerpt≤300)/draft/order/error(≤300)`；不返回 result_json 原样/shipping invoice 原文/key/prompt/raw。
- **`GET /api/eval/summary`**（任意角色，`Cache-Control: no-store`）：不 import `eval`/`fixture`、无 DB 写/模型/网络。扫描 `Settings.eval_reports_dir`（默认 `./data/eval-reports`，`.env.example` 新增 `EVAL_REPORTS_DIR`）有限深度 `report.json`（≤3 层/≤500 目录/≤5MB；坏 JSON/二进制/数组/缺字段跳过不 500），按 `generated_at`（回退 mtime）每类选最新有效：主报告 `schema_version=="1.0"` ci/real（real 带 scope），RAG `rag-eval-1.0`；任一节缺失回退提交的脱敏快照 `backend/app/eval_summary_snapshot.json`（M4 CI 21 场景 + Real acceptance 2/2 + RAG 13 题/指标；无 key/PII/prompt/answer/raw/evidence）。响应 `schema_version:"eval-summary-1.0"`、`source(local_reports|snapshot|mixed)`/`source_label`/`ci`/`real`/`rag`/`scenarios`/`rag_cases` 白名单（报告仅安全 basename，无绝对路径；note 仅 task_state/stop_reason/approval_decision/error_type 拼接；tokens null 保留）。

## 前端真实化与恢复摘要

- **移除 M5a 预览**：删除 `src/preview/index.ts` 与全部 `PREVIEW_*`/本地问政策规则/预览提示条/状态切换条/“界面预览/未连接后端/预览响应/M5b 接入”等文案；示例任务仅作提示词填充（空状态按钮仅员工可直接以默认示例任务创建真实 run）。
- **API/SSE 客户端**：`src/api/client.ts`（唯一允许 `fetch(` 的目录；同源相对路径、`X-Demo-User`、`credentials:'omit'`、ApiError 归一化中文映射、不泄 HTML/堆栈/原始响应；函数覆盖 healthz/verifyAudit/listRuns/createAgentRunAsync/getRun/approve/reject/reconfirm/resume/queryPolicy/getEvalSummary）；`src/api/sse.ts`（fetch+ReadableStream、TextDecoder(stream:true)、CRLF/多行 data/注释/坏 JSON 忽略/形状校验、Last-Event-ID 续传、done/abort 停止、短退避上限重连、`step_no` reducer 去重；无 EventSource/XMLHttpRequest）。
- **状态流**：`domain/runState.ts` reducer（steps 按 step_no 去重排序、snapshot/done、动作 busy/error/staleInfo）；`domain/runView.ts` 映射真实卡 5 态（pending/stale/rejected/expired/approved）、paused_budget/failed 独立卡、推荐、进展与运行图（固定 8 节点+Recover；tool_gateway/scripted/resume 映射；同节点多步骤取回放最新；新增 paused 状态）；审批卡实时 `expires_at` 倒计时，到期调一次 `GET /api/runs/{id}` 懒落定再带 `lastEventId` 重连 SSE；`?run=` replaceState 刷新恢复 + popstate；最近运行真实 `GET /api/runs?limit=20`；顶栏真实 `/healthz` + `/api/audit/verify` 徽标（仅 `valid===true` 显示“审计链有效”）；批准/拒绝/reconfirm/resume 全部真实落后端再带 `lastEventId` 重连，失败不乐观；`409 price_changed|quote_version_mismatch` 进 stale 卡（显示新版本提示），`409 approval_expired` 进过期态；拒绝后不自动重跑；结果卡真实订单号/金额 + 审计状态 + 明确不执行支付、无支付按钮；政策引用来自 snapshot `policy_citations`，问政策真实 `POST /api/rag/policy/query`（loading/error/retry/grounded/abstain，snake_case→UI）；评测真实 `GET /api/eval/summary`（loading/error/retry、21 场景/13 RAG 行、来源标签、无图表）；全程纯文本安全渲染。
- **角色**：employee 发起/示例任务/reconfirm/resume；manager approve/reject；finance 只读；禁用+中文提示；切换角色不重置当前 run 数据。

## 测试 / 构建 / 布局 / 回归结果（本地，2026-12-16）

- `cd frontend && npm run typecheck`：通过；`npm run test`：**12 files / 96 passed**；`npm run build`：通过（仅 Vite chunk ~1.14MB 提示）。
- `uv run python scripts/check_frontend_layout.py`：**PASS / exit 0**；Playwright route mock 全部 `/api/**`+`/healthz`（JSON+SSE，无真实后端）：1440×900/1280×800/1024×768/768×1024 无页面级横向滚动、关键元素可见、评测无 canvas/svg、无外域/未 mock API；截图在 `data/frontend-review/m5b/`（已查看关键截图确认无空白/错位/溢出）。
- `uv run ruff check backend/ fixture/ eval/ tests/ scripts/`：通过；`uv run mypy backend/ fixture/ eval/ tests/`：通过（142 files）；`uv run pytest -m "not mysql" -q`：**398 passed, 29 deselected**（原 377 + 新增 21）。
- 真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL + 真实 Chromium：`uv run pytest -m mysql -q` → **30 passed, 398 deselected**（既有 29 + 新增 `tests/backend/test_m5b_mysql.py`：async 202 → 真实 runtime/浏览器完成到 awaiting_approval → SSE 回放/snapshot/done/Last-Event-ID 跳过与未来值/非法 400 → manager approve → 重连新 steps + order/awaiting_payment + jti/PII 原始 SSE 扫描 + 双审计链 valid + fixture 1 单）。
- CI eval：`uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m5b-ci` → **21/21 passed、gate passed、exit 0**；RAG CI 基线：`--mode ci --report-dir data/eval-reports/m5b-rag-ci` → exit 0、thresholds_met=true（recall@5/citation_accuracy/grounded/abstention 均 1.0）。验证后 compose `down` 保留 volume，未触碰 n8n 容器。

## 偏差 / 风险 / 未运行

- SSE snapshot/approval/step 白名单较后端原始 `GET /api/runs/{id}` 更严格（剥离 jti、payload_hash 等），前端不再读取 GET run 的 raw steps；审批过期由 GET 懒落定而非 SSE 写库（任务卡约定）。
- reconfirm 后新卡 quote_version 由后端新 draft 决定（当前夹具重建为 1），前端仅显示真实值不伪造 `old→new`；只有 409 错误 extra 提供 `current_quote_version` 时 stale 卡才显示 `→ N`。
- 前端评测/工作台 /healthz / 审计徽标在 API 失败时显示诚实待校验/不可用；未做真实登录/RBAC、多页面路由、图表看板、支付按钮（非目标）。
- 未运行：GitHub Actions 远程流水线（未推送）；Real 验收/真实模型与 Real RAG 基线（非 M5b 范围，且不读取 `.env`）；未读取/打印 `.env`。

## 给 M5c 的接口

- 后端：`GET /api/eval/summary` 已就绪可直接消费新场景/新报告（本地优先+快照回退，`scenarios`/`rag_cases` 白名单）；`POST /api/agent/runs/async` + SSE `step/snapshot/done` + `Last-Event-ID` 稳定可用；新增场景/评测只改 `eval/` 与快照/README，不需改前端协议。
- 前端：新增场景/表格列在 `src/domain/eval.ts`/`EvalView.tsx` 扩展；新审批/结果状态在 `runView.ts`；样式/布局脚本状态 mock 在 `scripts/check_frontend_layout.py`；测试 API mock 复用 `src/test/{fixtures,mockApi}.ts`。
- 重点 review 文件：`backend/app/{sse,eval_summary,factory,runtime_service,routes}.py`、`backend/app/eval_summary_snapshot.json`、`tests/backend/test_m5b_{async_sse,eval_summary,mysql}.py`、`frontend/src/api/{client,sse}.ts`、`frontend/src/App.tsx`、`frontend/src/domain/{runState,runView,policy,eval}.ts`、`frontend/src/components/{ApprovalCard,Workbench,PolicyPanel,EvalView}.tsx`、`frontend/src/__tests__/{app-flow,api-client,sse,source-guard}.test.ts*`、`scripts/check_frontend_layout.py`。
