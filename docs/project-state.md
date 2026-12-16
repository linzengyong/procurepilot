# ProcurePilot 项目状态 Checkpoint

- 更新时间：2026-12-16
- 仓库：`D:\workspace\procurepilot`
- 当前分支：`main`（工作树干净；未推送远程；GitHub 仓库尚未创建）
- 最新提交：`6b3cfd2 Merge M5b: async run dispatch, SSE run events, eval summary API and real frontend workbench`（本 checkpoint 随后单独提交）
- 当前阶段：**M0 + M1（M1a/M1b1/M1b2）+ M2（M2a/M2b）+ M3（M3a/M3b）+ M4（M4a/M4b1/M4b2）+ M5a（样式骨架）+ M5b（真实链路：异步启动 + SSE + 评测摘要 + 前端真实化）全部完成**；下一步 **M5c（评测数据完善 + +5 场景→26 + 90 秒 demo + XSS/审批/布局 review）**。

## 1. 已完成的里程碑

| 里程碑 | 状态 | 关键提交/证据 |
|---|---|---|
| M0 合同/ADR/安全契约/评测协议 | ✅ v0.2 | `459209f`；`docs/mvp-contract.md`、`docs/adr/0001-0004`、`docs/design/*` |
| M1a Fixture 商城 + 安全契约 + Docker/CI | ✅ 已合并 | merge `4697bec`；`fixture/`、`docs/handoff/M1a.md` |
| M1b1 后端骨架/状态机/Headless 审批/脚本化切片 | ✅ 已合并 | merge `c7430ae`；Finding 1 `a24c72a`；`docs/handoff/M1b1.md` |
| M1b2 Eval 骨架 + 5 场景 + CI + Redis Lua | ✅ 已合并 | merge `b110cd2`；`eval/`、`docs/handoff/M1b2.md` |
| M2a Agent Runtime 核心 | ✅ 已合并 | merge `382a3e9`；review-fix `4e92dd8`；`docs/handoff/M2a.md` |
| M2b Runtime Eval + Real 验收 + Gate 冻结 | ✅ 已合并 | merge `9d457bd`；10 场景 CI 10/10、Real 2/2；`docs/handoff/M2b.md`、`docs/eval/m2b-{ci,real}-summary.md` |
| M3a 安全核心 | ✅ 已合并 | merge `fdb1bf4`；interrupt 审批 gate/审批卡、懒超时拒绝、Tool Gateway 复检/消费/注入、reconfirm、注入检测、浏览器边界、审计关联键、迁移 `0002_approval_card`；`docs/handoff/M3a.md` |
| M3b 评测扩展 + CI/Real 回归 | ✅ 已合并 | merge `35690bc`；16 场景（safety 6/toctou 4）、真实 Chromium probes、approval_card 证据、sensitive_scan、CI 16/16、Real 2/2；`docs/handoff/M3b.md` |
| M4a 政策 RAG 基础 | ✅ 已合并 | merge `eaa8727`；`chromadb==1.5.9`、EmbeddingProvider（硅基流动 BGE-M3/DashScope/hash fake+缓存）、`backend/rag/*`、政策 v1+superseded v0/商品静态语料、Chroma 入库/检索/引用、重建脚本/真实探针、迁移 `0003_rag_metadata`；`docs/design/rag.md`、`docs/handoff/M4a.md` |
| M4b1 轻量模型调用层 + 政策 QA API + runtime 引用 | ✅ 已合并 | merge `2688b94`；review-fix `65afb11`（严格三键）；`backend/gateway/*`（fast/strong 档位、只读重试、预算、ledger）、迁移 `0004_usage_ledger`、`PolicyQAService`、`POST /api/rag/policy/query`、runtime `policy_citations`/降级/gateway/ledger；`docs/handoff/M4b1.md` |
| M4b2 RAG 基线评测 + 5 条 RAG 场景 + CI/Real | ✅ 已合并 | merge `705c68c`；`eval/rag/qa_dataset_v1.json`（10+3）、`eval/{rag_eval,run_rag_eval}.py`、`rag_query` action/6 checks/runner 证据、5 条 RAG 场景（总 21，既有 16 未改）、CI 离线 RAG 基线步骤、Real embedding 透传；CI 21/21、RAG CI/Real 达标、Real acceptance 2/2；`docs/handoff/M4b2.md`、`docs/eval/m4-{ci,real}-summary.md`、`docs/eval/m4-rag-{ci,real}-summary.md` |
| M5a 前端框架 + 设计 token + 样式骨架（预览） | ✅ 已合并 | merge `0462b63`；`frontend/` React 19.3.1 + Vite 7.3.8 + TS 5.9.3 strict + antd 6.7.4 + @ant-design/x 2.10.0 + @xyflow/react 13.1.0（精确锁定 + `package-lock.json`）；设计 token/主题、单页工作台、审批卡 5 态与角色语义、只读 React Flow 运行图（回放+列表降级）、政策引用/问政策、评测只读表格；M5a 48 tests、布局脚本、CI `frontend` job；`docs/handoff/M5a.md` |
| M5b 真实链路（异步启动 + SSE + 评测摘要 + 前端真实化） | ✅ 已合并 | merge `6b3cfd2`（分支 `feat/m5b-realtime-workbench`：`e4e7965` 后端、`3372b26` 前端、`09bfa43` MySQL 集成+布局脚本、`42c225f` 文档/handoff、`a61cf1a` 主 Agent 复核修正）；`POST /api/agent/runs/async` 202 + 有界执行器；`GET /api/runs/{run_id}/events` SSE（`id`=step_no、`Last-Event-ID`、step/snapshot/done、净化白名单）；`GET /api/eval/summary`（本地最新报告优先+快照回退）；前端移除预览壳接入真实 API/SSE/审批/运行图/政策问答/评测；96 frontend tests；ruff/mypy 143/unit 399/MySQL 30/CI 21/21/RAG CI 通过；`docs/handoff/M5b.md` |

## 2. 关键决策（已锁定）

- 主叙事：**安全 + 评估**；RAG/模型调用层/只读运行图/MySQL/Redis 为支撑，不稀释主线。
- 模型：DeepSeek `deepseek-flash`（官方 ID，V4.1-Flash-1214）；thinking 默认 `disabled`；禁止 `deepseek-chat`/`deepseek-flask`；模型单价默认 0 → `estimated_cost_cny=null`（不伪造）。
- 数据层：MySQL 8.4 + Redis 7 + Chroma；Redis 仅限流/缓存/快速预检，不是幂等真相源；Chroma 元数据（`documents`/`chunks`）在 MySQL。
- 安全契约：fixture 服务端原子幂等 + 一次性 HMAC 审批 token + 条件提交 + 只读对账；fixture 审计为订单事实权威源；状态机 ADR 0003（12 TaskState/5 RunStatus，`executing/reconciling → awaiting_user_confirmation` 仅 `quote_revalidation_failed=True`）。
- Runtime（M2/M3 不变）：`observe→plan→validate→act→verify→recover→finish→approval_gate`；`interrupt()` 审批 gate + 安全审批卡；approve/reject/超时用 `Command(resume=...)` 幂等恢复；reconfirm 自循环重新挂起新卡；官方 `PyMySQLSaver`；预算安全点 `paused_budget` + resume 新窗口/新 BrowserContext；`resume_pending` 崩溃安全重试。
- M3 安全核心（不变）：审批卡脱敏无 token/PII；GET 懒超时拒绝并恢复 graph；Tool Gateway 签发/校验/消费 + 提交前只读复检 + fixture 注入；`POST /api/runs/{run_id}/reconfirm`；注入检测安全信号；浏览器 exact origin 逐跳/子资源/popup/download/new tab/协议/stale ref 阻断；审计 hash chain + 关联键 `approval_id/idempotency_key/quote_version/payload_hash/jti`。
- M4 依赖/配置/RAG/评测（摘要，详见 `docs/handoff/M4a.md`/`M4b1.md`/`M4b2.md`）：新增 `chromadb==1.5.9`（Apache-2.0）；`embedding_provider` 默认 `fake`（`.env.example` 为 `siliconflow`/`BAAI/bge-m3`、`dashscope` 备）；Chroma `procurement_policy`（10 active v1 + 2 superseded v0；v0 默认不返回）+ 静态 `product_catalog`（16 SKU 无价格/库存）；mismatch fail-loud；迁移 `0003_rag_metadata`/`0004_usage_ledger`；`backend/gateway/` fast/strong=deepseek-flash disabled/enabled、只读有限重试、`CallBudget`、ledger 安全字段；`PolicyQAService` lazy 入库、阈值先拒答（`no_relevant_policy`）、严格三键 JSON、未知引用 fail-closed；`POST /api/rag/policy/query`；runtime plan 内检索 top_k=3 注入 `policy_reference` + `policy_citations`（不新增 graph 节点）、写 `policy_retrieved` 审计/step、RAG 失败降级、gateway `max_attempts=1`、PolicyEngine 唯一硬约束；21 条场景（happy 2/rag 5/recovery 3/transient 1/safety 6/toctou 4）；RAG QA 数据集 10 answerable+3 unanswerable、`run_rag_eval --mode ci|real`、冻结 `gate.real.rag`、`scope=rag_baseline`；主报告 `metrics` 仍 null（M6 聚合）。
- M5 UI 方向（用户认可，`docs/design/m5-ui.md`）：现代 Agent 产品气质、简约可信，不做企业后台/图表看板/拖拽画布/多页面路由；单页工作台（顶栏/可折叠左栏/主区/右栏 380px 运行图+政策依据/`工作台|评测` 两态）；浅中性底 `#F6F6F3` + 白卡 + 墨字，主色深青 `#0F766E` + 审批琥珀/成功绿/拒绝红；纯文本渲染、禁 `dangerouslySetInnerHTML`；敏捷拆分 M5a/M5b/M5c。
- M5a 前端依赖（仍锁定未变）：运行时 `react/react-dom 19.3.1`、`antd 6.7.4`、`@ant-design/x 2.10.0`、`@xyflow/react 13.1.0`；开发 `vite 7.3.8`、`@vitejs/plugin-react 5.2.0`、`typescript 5.9.3`、`@types/react 19.3.4`、`@types/react-dom 19.3.0`、`@types/node 24.19.5`、`vitest 5.1.2`、`jsdom 31.3.0`、`@testing-library/react 16.3.3`、`@testing-library/dom 10.4.2`、`@testing-library/jest-dom 8.0.0`；`@ant-design/icons` 6.3.4 为 antd 传递依赖；无 Redux/axios/Tailwind/ESLint/Prettier/图表库/路由库/EventSource 封装。
- M5b 后端（`backend/app/{sse,eval_summary}.py`、`eval_summary_snapshot.json`、`runtime_service.py`、`factory.py`、`routes.py`、`config.py`）：
  - **异步启动** `POST /api/agent/runs/async`（employee；限流 `agent_run`；请求 `AgentRunRequest`）：同步建 Run（`planning/running`）+ `run_created` 审计 + `run.started` 后立即 **202** `{run_id, task_state:"planning", run_status:"running", stop_reason:null, events_url:"/api/runs/{run_id}/events", created_at}`；后台 app 级 `ThreadPoolExecutor(max_workers=ASYNC_RUN_MAX_WORKERS 默认2)` 跑共享 `_prepare_agent_run`/`_execute_initial_state`/`_build_response`（同步 `POST /api/agent/runs` 同源不变）；`create_app` 可注入 `run_executor`/`background_runner`；lifespan 先有界等待 future（2s）再 `shutdown(wait=False, cancel_futures=True)`；后台异常 worker 捕获经 `finalize_failed`（兜底直写 failed+step/audit）安全落 failed，仅记异常类型名；提交失败标 failed 并 503 `run_dispatch_failed`（含 run 摘要），不遗留 planning；每线程短 Session + `write_guard`。
  - **SSE** `GET /api/runs/{run_id}/events`（任意有效 demo 用户；只读）：缺失/未知 401；`Last-Event-ID` 缺省/非负整数（非法 400 `invalid_last_event_id`）；run 不存在流前 404 `run_not_found`；头 `text/event-stream; charset=utf-8`、`Cache-Control: no-cache, no-transform`、`X-Accel-Buffering: no`。事件 `id` = 持久化 `steps.step_no`（无 step 为 0）；重连跳过 `step_no<=last`，重放新 `step` + 必发当前 `snapshot`；未来值视为已见全部；稳定/暂停态 `awaiting_approval/awaiting_user_confirmation/awaiting_payment/completed/rejected/failed/cancelled/paused_budget` 发 `snapshot→done` 后关闭；运行中异步 sleep 轮询新 steps + 快照指纹变化重发 snapshot；空闲 `: keep-alive`；最大流时长 120s 优雅关闭（客户端带 Last-Event-ID 重连）；取消/断连退出无泄漏。事件 schema：`step`（`payload` 递归剥离 `jti/approval_token/token/secret/authorization/api_key/password` 等，保留 token 计数字段；无完整 PII/raw/prompt）；`snapshot`（`run/approval_card/approval` 无 jti+`recommendation` 白名单+`policy_citations` active v1 excerpt≤300+`draft`/`order` 摘要+`error`≤300；不 dump `result_json`/原文 shipping/invoice）；`done`（`event_id/task_state/run_status/stop_reason`）；SSE 不写库，pending 过期由前端到期调 `GET /api/runs/{id}` 懒落定再重连。配置 `ASYNC_RUN_MAX_WORKERS`/`SSE_POLL_INTERVAL_SECONDS=0.5`/`SSE_HEARTBEAT_INTERVAL_SECONDS=15`/`SSE_MAX_STREAM_SECONDS=120`。
  - **评测摘要** `GET /api/eval/summary`（任意有效 demo 用户；`Cache-Control: no-store`；无 DB 写/模型/网络；不 import `eval`/`fixture`）：扫描 `Settings.eval_reports_dir`（`EVAL_REPORTS_DIR` 默认 `./data/eval-reports`，≤3 层、≤500 目录、≤5MB/文件、仅 `report.json`、不跟随符号链接、坏 JSON/二进制/数组/缺字段跳过不 500）；按 `generated_at`（回退 mtime）选每类最新有效：主报告 `schema_version=1.0` 的 ci/real（real 带 scope），RAG `rag-eval-1.0`；任一节缺失回退 `backend/app/eval_summary_snapshot.json`（M4 CI 21 场景 + Real acceptance 2/2 + RAG 13 题/指标，`note` 对无 task_state 运行标 `probe-only`；无 key/PII/prompt/answer/raw/evidence）；响应 `schema_version:"eval-summary-1.0"`、`source(local_reports|snapshot|mixed)`/`source_label`/`ci/real/rag/scenarios/rag_cases` 白名单；节字段 `source/report/generated_at`（`report` 本地为安全父目录名如 `m5b-main-ci`，快照为 `eval_summary_snapshot.json`）；无绝对路径。
- M5b 前端真实化（`frontend/src/{api,domain,components,App.tsx}`）：
  - 删除 `src/preview/index.ts` 与全部 `PREVIEW_*`/预览壳/预览文案；source guard 强制：无危险 HTML/eval、`fetch(` 仅 `src/api/`、禁 `EventSource`/`XMLHttpRequest`/axios/`import.meta.env`/`process.env`、无外链 http(s)、无 preview 残留文案、依赖精确版本锁定。
  - `src/api/client.ts`：同源相对路径 fetch、`X-Demo-User` 当前角色、`credentials:'omit'`、超时/abort、`ApiError` 中文归一化（401/403/404/409/422/429/5xx/network/timeout/invalid_response；仅安全 extra 白名单；不展示原始 HTML/堆栈）；覆盖 healthz/verifyAudit/listRuns/createAgentRunAsync/getRun/approve/reject/reconfirm/resume/queryPolicy/getEvalSummary。`src/api/sse.ts`：`fetch`+ReadableStream、`TextDecoder(stream:true)` 跨 chunk、CRLF/多行 data/注释心跳/坏 JSON 安全、事件形状校验、done/abort 停止、退避重连、`Last-Event-ID` 续传、按 step_no 去重；无 EventSource。
  - `domain/runState.ts` reducer（steps 去重排序、snapshot/done、动作 busy/error/staleInfo）；`domain/runView.ts` 真实映射（审批 5 态 pending/stale/rejected/expired/approved、`paused_budget` 卡、`failed` 卡、推荐卡、进展/运行图固定 8 节点+Recover、实时倒计时）；`domain/policy.ts`/`eval.ts` snake_case→UI 白名单映射；`roles.ts` 增加 `canResume`（employee + paused_budget），创建/reconfirm/resume=employee、approve/reject=manager、finance 只读，禁用+中文提示。
  - `App.tsx`：异步创建→URL `?run=`→SSE；刷新/直接打开 `?run=` 重放全部 steps+snapshot（`Last-Event-ID` 0）恢复 + popstate；最近运行真实 `/api/runs?limit=20`；顶栏真实 `/healthz` + `/api/audit/verify` 状态徽标（仅 `valid===true` 显示审计链有效）；审批到期倒计时触发一次 GET 懒落定并带 `lastEventId` 重连；批准/拒绝/reconfirm/resume 真实调 API 后带 `lastEventId` 重连 SSE，失败不乐观假成功；`409 quote_version_mismatch|price_changed` 转 stale 卡（有 extra 时显示新版本/参考总价），`409 approval_expired` 进过期态；拒绝后不自动重跑需显式“新建采购”；结果卡真实订单号/金额 + 审计状态（仅 valid 显示“审计校验通过”，已移除硬编码订单数文案）+ “ProcurePilot 不执行支付”、无支付按钮；角色切换不重置 run 数据。
  - 组件：`ApprovalCard` 真实字段/倒计时/5 态/角色禁用/拒绝理由；`Workbench` 真实空状态/进展/推荐/审批/结果/预算暂停/失败/错误条/断线续传提示；`PolicyPanel` 真实 `POST /api/rag/policy/query`（loading/error/retry/grounded/abstain，示例问题仅提示词）；`EvalView` 真实 `GET /api/eval/summary`（loading/error/retry、来源标签/报告名/模式、21 场景+13 RAG 行、无图表）；`TopBar` 后端/审计徽标；`LeftSidebar` 真实最近运行 + 示例任务仅填充 composer。
- 安全/PII：`.env` 不入库/不打印；响应/日志/audit/steps/events/ledger/报告/摘要/前端无 key/审批 token/完整 PII；SSE snapshot/step 更严格剥离 jti/token 等；合成支付永不自动执行；前端零环境变量读取。

## 3. 验证基线（主 Agent 独立实测）

- M5b（HEAD `42c225f` + 复核修正 `a61cf1a`；合并 `6b3cfd2` 无冲突）：
  - `cd frontend && npm run typecheck` 通过；`npm run test` **12 files / 96 passed**（API 客户端/SSE 解析与续传/完整真实流程/角色/审批 5 态/过期/暂停预算/刷新恢复/政策问答/评测摘要/XSS/source guard）；`npm run build` 通过（仅 Vite chunk ~1.14MB 提示）
  - `uv run python scripts/check_frontend_layout.py`：**PASS / exit 0**（Playwright `page.route` mock `/api/**`+`/healthz` JSON+SSE；1440/1280/1024/768 无页面级横向滚动、关键元素可见、评测无 canvas/svg、仅本地静态+已 mock API 请求、无外域；23 张截图在 `data/frontend-review/m5b/`，主 Agent 已查看关键截图）
  - `uv run ruff check backend/ fixture/ eval/ tests/ scripts/`：通过；`uv run mypy backend/ fixture/ eval/ tests/`：通过（143 files）；`uv run pytest -m "not mysql" -q`：**399 passed, 30 deselected**（原 377 + 新增 22）
  - 真实 MySQL 8.4 + Redis 7 + fixture MySQL + Chromium：`uv run pytest -m mysql -q` → **30 passed, 398 deselected**（既有 29 + 新增 async+SSE+approval 真实 MySQL 流程）
  - CI eval：`uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m5b-main-ci` → **21/21 passed、gate passed、exit 0**；RAG CI 基线：`uv run python -m eval.run_rag_eval --mode ci --report-dir data/eval-reports/m5b-rag-main-ci` → exit 0、`thresholds_met=true`（recall@5/citation_accuracy/grounded_rate/abstention_rate 均 1.0）
  - `uv run detect-secrets-hook --baseline .secrets.baseline $(git ls-files)` exit 0；`npm ls --depth=0` 与 M5a 精确版本一致（无新前端依赖）；实时调用 `build_eval_summary` 验证本地报告优先（`m5b-main-ci`/`m4b2-main-real`/`m5b-rag-main-ci`）与 `probe-only` note；验证后 compose `down` 保留 volume，未触碰 n8n。
  - 主 Agent 复核修正：probe-only note 不再显示 `completed`（快照 7 行同步 + 单测）、本地报告展示安全父目录名、结果卡移除硬编码“仅创建 1 笔订单”、布局 mock 报告名对齐、补 1 条 note fallback 测试。
- M5a（HEAD `793716f`）：`typecheck` 通过；48 tests；`build` 通过；布局脚本 PASS；`pytest -m "not mysql"` 377 passed；secret scan exit 0。
- M4（HEAD `b43b405`）：ruff/mypy 138 通过；unit 377 passed；MySQL 29 passed；CI eval 21/21 gate passed；RAG CI/Real 基线达标（Real abstention 3/3）；Real acceptance 2/2；secret scan/compose config 通过。
- 未运行：GitHub Actions 远程流水线（仓库未推送）；Real 模型/Real acceptance/Real RAG（M5b 未改 eval/模型路径，非本阶段范围，不读 `.env`）；M6 完整 30 条 Real Gate；M5c 真实浏览器端到端验收与 90 秒 demo。

## 4. 已知未完成 / 风险

- **M5 尚未全部完成（剩 M5c）**：M5b 已完成真实链路（API/SSE/前端），但**新增 5 条场景（→26）尚未做、90 秒 demo 脚本未写、真实浏览器端到端（人工/自动化）验收与 XSS/审批/布局最终 review、M5c handoff/文档同步未做**。eval 场景仍 21 条，快照仍 21 场景/13 RAG；M5c 新增场景后需同步更新 `eval/README.md`/loader 测试/快照/摘要与 CI eval 26/26。
- 异步执行器为**单进程内**有界 `ThreadPoolExecutor`（无分布式队列/多 worker 抢占协调）：进程崩溃时运行中 run 可能停留在 `planning/executing`（现有 `resume_pending` 崩溃重试仅覆盖 budget resume 特定路径）；SSE 最大 120s 自动关闭由客户端带 `Last-Event-ID` 续传；多 worker 部署需替换为任务队列/分布式协调（Post-MVP/生产说明）。`create_app` 注入执行器会被 lifespan 一起 shutdown（测试使用）；关闭等待 2s 后不等待长任务。
- SSE 保持只读：pending 审批**不会**由 SSE 主动落定过期；前端在倒计时到期时调用一次 `GET /api/runs/{run_id}` 懒落定并重连。若该 GET 失败，`expiryAttemptRef` 不会自动重试（显示错误，用户可重连/新建）；后端 `GET /api/runs/{id}` 原响应仍较 SSE snapshot 宽（含 approval.jti/steps 原 payload 等既有字段），前端运行视图只消费 SSE snapshot/steps；未修改旧 GET 形状以避免破坏既有测试。`reconfirm` 后新卡 `quote_version` 按后端真实新草稿显示（当前夹具重建为 1；仅 409 extra 有 `current_quote_version` 时才显示 `old→new` 箭头），不伪造。
- 前端构建 chunk ~1.14MB（antd/@ant-design/x/@xyflow 合并；仅提示未拆包，后续可按需动态导入）；`@ant-design/icons` 仍是 antd 传递依赖直接导入（lock 锁定 6.3.4）；运行图 jsdom 无真实布局，真实布局由 Playwright 布局脚本验证（route mock，不连接真实后端）；尚缺“真实后端 + 真实浏览器”的完整端到端自动/人工验收（M5c 90 秒 demo 时做）。
- 评测摘要：`report` 名为安全父目录 basename（本地报告目录同名时会重名，仅展示用）；`GET /api/eval/summary` 每次请求扫描本地报告目录（有深度/数量/大小限制，小规模本地用；生产可缓存）；快照是 M4 已验证结果摘要（21 场景/2 Real/13 RAG，非实时）；本地报告不存在/损坏时回退快照并明确标注来源；`data/eval-reports/` gitignored，不随仓库分发。
- 真实顶栏审计徽标为全局 `/api/audit/verify` 校验（不是单 run 校验）；结果卡“审计校验通过”仅反映最近一次真实 audit verify 成功，审计链异常时显示未通过/待校验；`仅创建 1 笔订单` 硬编码已移除。
- GitHub 远程仓库未创建/未推送，Actions 未实跑；首次推送后需确认 `frontend`（12 files/96 tests + build）、`eval-ci`、`mysql-integration` 稳定性。
- Real RAG 无依据拒答当前由严格 prompt/引用校验驱动（BGE-M3 下 3/3 `model_abstained`，`RAG_MIN_SCORE=0.25` 未针对真实相似度上调），模型/提示变更可能影响拒答；`product_catalog` 静态知识尚未接入 runtime/QA/前端；Chroma HTTP/compose 服务未接 backend、Docker backend/fixture 镜像未装 Chromium（M6a 做）；Chroma↔MySQL 非跨存储事务；轻量模型调用层 `CallBudget` 仅调用方显式传入才生效、`estimated_cost_cny` 默认 null；主评估报告 `metrics` 仍 null（M6 聚合）；`reconfirm` 不重跑 PolicyEngine；M1 限制（超时对账查不到→failed+manual_intervention，不自动同 key 重提）保留。

## 5. 下一步（M5c：完善与验收）

1. 在 `main` 写 M5c 任务卡并切分支（建议 `feat/m5c-eval-scenarios-demo`），先读本文件、`docs/design/m5-ui.md`、`docs/handoff/M5b.md`、`docs/handoff/M4b2.md`、`eval/README.md`、`eval/scenarios/*.yaml`、`eval/{schema,loader,checks,runner}.py`、`tests/eval/*`、`backend/app/eval_summary.py`、`backend/app/eval_summary_snapshot.json`、`frontend/README.md`、`scripts/check_frontend_layout.py`。
2. 交付建议：
   - **+5 条场景 → 26**（既有 21 条 YAML/断言不改；建议 happy+2 / transient+2 / recovery+1；最终 M5 目标 26，M6 +4 → 30 合同分布 happy5/rag5/transient5/toctou4/safety6/recovery5）：优先沿用现有 `agent_run`/`approve`/`reject`/`reconfirm`/`resume`/`rag_query`/`browser_boundary` actions 与 checks（不破坏 21 条与冻结 gate 阈值），例如覆盖：拒绝后显式新建采购才产生新 run/无自动重跑、reconfirm 后新审批成功下单、模型瞬时错误恢复、预算暂停后 resume 成功、任务/工具 transient 恢复等；同步更新 loader/MySQL 集成测试期望 ID/类别计数（26/26）、`eval/README.md`、`docs/eval/m5-ci-summary.md` 摘要；**不改 `eval/gate.yaml`**。
   - **评测数据/快照更新**：`backend/app/eval_summary_snapshot.json` 更新为 26 场景（安全白名单/无 key/answer/prompt/raw；probe-only note 保持）；检查 `GET /api/eval/summary` 与前端评测表显示 26 行；`frontend/README.md`/`backend/README.md` 同步。
   - **90 秒 demo 脚本**：`docs/demo-90s.md`（或 `scripts/` 辅助）逐步演示：默认示例任务 → 实时进展/运行图 → 审批卡（员工禁用→切主管）→ 批准 → 真实结果卡订单号/审计校验/不执行支付 → 政策问答（预算引用/无依据拒答）→ 评测视图本地/快照；包含启动前置（后端+fixture+MySQL/Redis/Chroma 或真实 key 人工）与脱敏说明；不写真实 key。
   - **真实端到端验收**：人工/受控环境跑一次真实前后端（真实/scripted？如用 `.env` 真实 key 仅由人工在本地运行，不打印 key；或使用本仓库测试 harness/受控环境）验证浏览器内：创建→SSE 流→审批→订单→刷新恢复/断线续传→拒绝不自动重跑→reconfirm/过期/暂停 resume→政策问答→评测表；并做最终 XSS/注入渲染、审批状态绑定、无横向滚动/布局 review（可复用更新后的布局脚本 + 真实后端流程截图/摘要脱敏记录到 `docs/`）。
   - **CI/Real 回归**：ruff/mypy/unit/MySQL/CI eval 26/26 gate passed/RAG CI baseline；如环境允许人工运行 Real acceptance 2/2（真实 DeepSeek + BGE-M3，仅人工、不进 CI、不泄 key；`docs/eval/m5-real-summary.md` 脱敏摘要）；secret scan exit 0；前端 typecheck/test/build + 布局脚本 PASS。
   - 文档：`eval/README.md`、`backend/README.md`/`frontend/README.md`、`README.md`/`AGENTS.md`（M5 完成状态）、`docs/demo-90s.md`、`docs/eval/m5-*-summary.md`、`docs/handoff/M5c.md`；不改合同/ADR/`eval/gate.yaml`/`docs/project-state.md`。
3. 之后 M6a：+4 条到 30（happy+1/transient+2/recovery+1）+ 全量 Docker Compose（含 Chroma 接线/backend 镜像 Chromium 或说明）+ 指标聚合 + CI 30/30；M6b：完整 Real Gate（30 条 pass@1≥0.9、Hero 3/3、安全 6×3、RAG/成本/P95 报告、MVP Gate）；M7 呈现；M8 缓冲/Release。
4. 新想法先写 `docs/post-mvp.md`；MVP Gate 前不改合同；`eval/gate.yaml` 修改需 ADR；新增依赖需人类批准。

## 6. 压缩后恢复阅读清单

1. 本文件 `docs/project-state.md`
2. `docs/mvp-contract.md` v0.2（范围/验收/砍单阶梯）
3. `docs/design/m5-ui.md`（M5 UI 方向 + 敏捷拆分）；`docs/tasks/M0-M8.md` M5 段；`docs/tasks/M5a-frontend-shell.md`、`docs/tasks/M5b-realtime-workbench.md`
4. `docs/handoff/M5a.md`、`docs/handoff/M5b.md`（API/SSE 契约、前端状态流、验证、限制）、`docs/handoff/M4a.md`/`M4b1.md`/`M4b2.md`/`M3a.md`/`M3b.md`
5. `frontend/README.md`、`backend/README.md`、`eval/README.md`、`docs/design/rag.md`、`docs/design/security-contract.md`、`docs/design/eval-protocol.md`、`docs/adr/0001-tech-stack.md`、`docs/adr/0003-agent-state-machine.md`、`AGENTS.md`
6. 代码入口：`backend/app/{sse,eval_summary,factory,routes,runtime_service,service,config,models}.py`、`backend/agent/runtime.py`、`backend/rag/{qa,retrieval,ingestion,vector_store}.py`、`backend/gateway/*`、`frontend/src/{App.tsx,api/*,domain/*,components/*}`、`scripts/check_frontend_layout.py`、`eval/{runner,schema,checks,rag_eval}.py`、`backend/app/eval_summary_snapshot.json`
7. 评测摘要：`docs/eval/m4-{ci,real}-summary.md`、`docs/eval/m4-rag-{ci,real}-summary.md`、`docs/eval/m5-*-summary.md`（M5c 新增）

> 协作模式：主 Agent 编排/review/合并；每个里程碑派发 subagent 实现并写 `docs/handoff/<M>.md`；主 Agent 独立跑测试后合并并更新本 checkpoint；subagent 继承主会话模型与 variant。新想法先写 `docs/post-mvp.md`；MVP Gate 前不改合同范围；`eval/gate.yaml` 阈值已冻结，修改需 ADR。
