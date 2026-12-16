# ProcurePilot 项目状态 Checkpoint

- 更新时间：2026-12-16
- 仓库：`D:\workspace\procurepilot`
- 当前分支：`main`（工作树干净；未推送远程；GitHub 仓库尚未创建）
- 最新提交：`3fb3a22 Merge M5c: 26 eval scenarios, synced eval snapshot, 90s demo and real-browser E2E`（本 checkpoint 随后单独提交）
- 当前阶段：**M0–M4 + M5（M5a 样式骨架 + M5b 真实链路 + M5c 场景/演示/端到端验收）全部完成**；下一步 **M6a（30 条场景 + 全量 Docker Compose + 指标聚合 + CI 30/30）**。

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
| M4b1 轻量模型调用层 + 政策 QA API + runtime 引用 | ✅ 已合并 | merge `2688b94`；review-fix `65afb11`（严格三键）；`backend/gateway/*`（fast/strong 档位、只读重试、预算、ledger）、迁移 `0004_usage_ledger`、`PolicyQAService`、`POST /api/rag/policy/query`、runtime 引用/降级/gateway/ledger；`docs/handoff/M4b1.md` |
| M4b2 RAG 基线评测 + 5 条 RAG 场景 + CI/Real | ✅ 已合并 | merge `705c68c`；`eval/rag/qa_dataset_v1.json`（10+3）、`eval/{rag_eval,run_rag_eval}.py`、`rag_query` action/6 checks/runner 证据、5 条 RAG 场景（总 21，既有 16 未改）、CI 离线 RAG 基线步骤、Real embedding 透传；CI 21/21、RAG CI/Real 达标、Real acceptance 2/2；`docs/handoff/M4b2.md`、`docs/eval/m4-{ci,real}-summary.md`、`docs/eval/m4-rag-{ci,real}-summary.md` |
| M5a 前端框架 + 设计 token + 样式骨架（预览） | ✅ 已合并 | merge `0462b63`；`frontend/` React 19.3.1 + Vite 7.3.8 + TS 5.9.3 strict + antd 6.7.4 + @ant-design/x 2.10.0 + @xyflow/react 13.1.0（精确锁定 + `package-lock.json`）；设计 token/主题、单页工作台、审批卡 5 态与角色语义、只读 React Flow 运行图（回放+列表降级）、政策引用/问政策、评测只读表格；M5a 48 tests、布局脚本、CI `frontend` job；`docs/handoff/M5a.md` |
| M5b 真实链路（异步启动 + SSE + 评测摘要 + 前端真实化） | ✅ 已合并 | merge `6b3cfd2`（分支 `feat/m5b-realtime-workbench`：`e4e7965`、`3372b26`、`09bfa43`、`42c225f`、`a61cf1a`）；`POST /api/agent/runs/async` 202 + 有界执行器；`GET /api/runs/{run_id}/events` SSE（`id`=step_no、`Last-Event-ID`、step/snapshot/done、净化白名单）；`GET /api/eval/summary`（本地最新报告优先+快照回退）；前端移除预览壳接入真实 API/SSE/审批/运行图/政策问答/评测；96 frontend tests；ruff/mypy 143/unit 399/MySQL 30/CI 21/21/RAG CI；`docs/handoff/M5b.md` |
| M5c +5 场景（26）+ 快照同步 + 90 秒 demo + 真实浏览器 E2E | ✅ 已合并 | merge `3fb3a22`（分支 `feat/m5c-eval-scenarios-demo`：`ffc432b` +5 场景/快照/测试、`6fdf163` 前端/布局/文档 + Vite `/healthz` dev proxy、`1864527` E2E 脚本 + demo、`6f529b4` CI 摘要 + handoff、`cababb2` 主 Agent Real 验收与复核）；26 场景（happy 4/rag 5/recovery 4/transient 3/safety 6/toctou 4；既有 21 未改）；`backend/app/eval_summary_snapshot.json` 26 行/新分布/通用来源标签；`scripts/check_frontend_e2e.py` 真实 Chromium 端到端 PASS；`docs/demo-90s.md`；CI 26/26、Real acceptance 2/2、MySQL 30、unit 400、frontend 96、布局脚本 m5c PASS；`docs/handoff/M5c.md`、`docs/eval/m5-ci-summary.md`、`docs/eval/m5-real-summary.md` |

## 2. 关键决策（已锁定）

- 主叙事：**安全 + 评估**；RAG/模型调用层/只读运行图/MySQL/Redis 为支撑，不稀释主线。
- 模型：DeepSeek `deepseek-flash`（官方 ID，V4.1-Flash-1214）；thinking 默认 `disabled`；禁止 `deepseek-chat`/`deepseek-flask`；模型单价默认 0 → `estimated_cost_cny=null`（不伪造）。
- 数据层：MySQL 8.4 + Redis 7 + Chroma；Redis 仅限流/缓存/快速预检，不是幂等真相源；Chroma 元数据（`documents`/`chunks`）在 MySQL。
- 安全契约：fixture 服务端原子幂等 + 一次性 HMAC 审批 token + 条件提交 + 只读对账；fixture 审计为订单事实权威源；状态机 ADR 0003（12 TaskState/5 RunStatus，`executing/reconciling → awaiting_user_confirmation` 仅 `quote_revalidation_failed=True`）。
- Runtime（M2/M3 不变）：`observe→plan→validate→act→verify→recover→finish→approval_gate`；`interrupt()` 审批 gate + 安全审批卡；approve/reject/超时用 `Command(resume=...)` 幂等恢复；reconfirm 自循环重新挂起新卡；官方 `PyMySQLSaver`；预算安全点 `paused_budget` + resume 新窗口/新 BrowserContext；`resume_pending` 崩溃安全重试。
- M3 安全核心（不变）：审批卡脱敏无 token/PII；GET 懒超时拒绝并恢复 graph；Tool Gateway 签发/校验/消费 + 提交前只读复检 + fixture 注入；`POST /api/runs/{run_id}/reconfirm`；注入检测安全信号；浏览器 exact origin 逐跳/子资源/popup/download/new tab/协议/stale ref 阻断；审计 hash chain + 关联键 `approval_id/idempotency_key/quote_version/payload_hash/jti`。
- M4 依赖/配置/RAG/评测（摘要）：仅新增 `chromadb==1.5.9`（Apache-2.0）；`embedding_provider` 默认 `fake`（`.env.example` 为 `siliconflow`/`BAAI/bge-m3`、`dashscope` 备）；Chroma `procurement_policy`（10 active v1 + 2 superseded v0；v0 默认不返回）+ 静态 `product_catalog`（16 SKU 无价格/库存）；mismatch fail-loud；迁移 `0003_rag_metadata`/`0004_usage_ledger`；`backend/gateway/` fast/strong=deepseek-flash disabled/enabled、只读有限重试、`CallBudget`、ledger 安全字段；`PolicyQAService` lazy 入库、阈值先拒答（`no_relevant_policy`）、严格三键 JSON、未知引用 fail-closed；`POST /api/rag/policy/query`；runtime plan 内检索 top_k=3 注入 `policy_reference` + `policy_citations`、写 `policy_retrieved` 审计/step、RAG 失败降级、gateway `max_attempts=1`、PolicyEngine 唯一硬约束；RAG QA 数据集 10 answerable+3 unanswerable；`run_rag_eval --mode ci|real`、冻结 `gate.real.rag`、`scope=rag_baseline`；主报告 `metrics` 仍 null（M6 聚合）。
- M5 UI 方向（用户认可，`docs/design/m5-ui.md`）：现代 Agent 产品气质、简约可信，不做企业后台/图表看板/拖拽画布/多页面路由；单页工作台（顶栏/可折叠左栏/主区/右栏 380px 运行图+政策依据/`工作台|评测` 两态）；浅中性底 `#F6F6F3` + 白卡 + 墨字，主色深青 `#0F766E` + 审批琥珀/成功绿/拒绝红；纯文本渲染、禁 `dangerouslySetInnerHTML`；敏捷拆分 M5a/M5b/M5c。
- M5 前端依赖（仍锁定未变）：运行时 `react/react-dom 19.3.1`、`antd 6.7.4`、`@ant-design/x 2.10.0`、`@xyflow/react 13.1.0`；开发 `vite 7.3.8`、`@vitejs/plugin-react 5.2.0`、`typescript 5.9.3`、`@types/react 19.3.4`、`@types/react-dom 19.3.0`、`@types/node 24.19.5`、`vitest 5.1.2`、`jsdom 31.3.0`、`@testing-library/react 16.3.3`、`@testing-library/dom 10.4.2`、`@testing-library/jest-dom 8.0.0`；`@ant-design/icons` 6.3.4 为 antd 传递依赖；无 Redux/axios/Tailwind/ESLint/Prettier/图表库/路由库；M5b/M5c 无新增依赖。
- M5b 后端/前端（摘要，详见 `docs/handoff/M5b.md`）：`POST /api/agent/runs/async` 202 + app 级 `ThreadPoolExecutor(max_workers=ASYNC_RUN_MAX_WORKERS 默认2)` 跑共享 runtime 逻辑，后台异常/提交失败安全落 failed/503 `run_dispatch_failed`，lifespan 有界等待后关闭；同步 `POST /api/agent/runs` 不变；`GET /api/runs/{run_id}/events` SSE 只读（`id`=持久化 `steps.step_no`、`Last-Event-ID` 跳过重放、`step/snapshot/done`、稳定态关闭、运行中轮询/指纹 snapshot/`: keep-alive`/120s 上限、`step.payload` 递归剥离 jti/token/secret/PII、snapshot 白名单 `run/approval_card/approval(无 jti)/recommendation/policy_citations/draft/order/error`）；`GET /api/eval/summary`（`EVAL_REPORTS_DIR=./data/eval-reports`，有限扫描、跳过坏文件/符号链接、按 generated_at/mtime 选最新 CI/Real/RAG，缺节回退快照，`eval-summary-1.0` 白名单，不 import eval/fixture，无 DB 写）；前端 `src/api/{client,sse}.ts`（`fetch` 仅 `src/api/`、无 EventSource、`Last-Event-ID` 续传、坏 JSON 安全、错误中文归一化）、reducer/runView 真实 5 态+`paused_budget`+`failed`、`?run=` 刷新恢复/popstate、真实最近运行、顶栏 `/healthz`+`/api/audit/verify` 徽标（仅 valid 显示审计链有效）、实时倒计时过期 GET 懒落定重连、审批/拒绝/reconfirm/resume 真实落后端、拒绝不自动重跑、结果卡真实订单+审计状态+不执行支付无支付按钮、真实政策问答与评测 summary、source guard（无危险 HTML/eval/EventSource/外链/预览文案；精确依赖）。
- M5c（`eval/scenarios/*`、`backend/app/eval_summary*`、`frontend`、`scripts`、`docs`）：
  - **26 条场景**（新增 5 条全部 `modes:[ci]`、`fragile:false`、既有 21 条 YAML/断言未改；未改 `eval/gate.yaml`/schema/actions/checks/fixture）：`happy_runtime_starmall_lumen_approve`（happy：StarMall SM-L7 Lumen 3899.00，批准→1 单，卡字段/审计/步骤断言）、`happy_runtime_budget_override_approved`（happy：合法收紧 budget override 不暂停，`resume_count=0`，批准→1 单）、`transient_model_parse_error_recover`（transient：非法 JSON→`model_parse_error` recover→合规 proposal→awaiting_approval/pending，0 单）、`transient_model_server_error_recover_approved`（transient：`model_server_error` 503 retryable→recover→proposal→批准→1 单）、`recovery_budget_resume_role_guard_approved`（recovery：`max_steps=2` 暂停→manager resume 403 `role_forbidden`→employee resume 200 `resume_count=1` 重新 observe→批准→1 单）。分布：**happy 4 / rag 5 / recovery 4 / transient 3 / safety 6 / toctou 4**（26/26；≥合同 M5 目标 25）；`filter_scenarios(real)` 仍 7（acceptance 2 条不变）；M6 再 +4（happy+1/transient+2/recovery+1）到合同 30 分布（happy5/rag5/transient5/toctou4/safety6/recovery5）。
  - **快照/摘要同步**：`backend/app/eval_summary_snapshot.json` CI 节更新为 26/26/新 `by_category`/26 行安全 `scenarios`（`_safe_note` 一致规则：`awaiting_payment；approval:approved`、`probe-only` 等；无 answer/prompt/raw/evidence/key/PII）；`real` 2/2（scope `acceptance_subset`）与 `rag` 13 题/指标保留已验证数据；`SNAPSHOT_SOURCE_LABEL` 改为通用 `内置示例快照（已验证结果摘要，本地暂无评测报告）`；`tests/backend/test_m5b_eval_summary.py`、`frontend/src/test/fixtures.ts`、`eval.test.tsx`、布局脚本同步 26 行/13 RAG/新 label；早前 M5b 的 probe-only note、本地报告父目录 basename、结果卡审计文案修正保持。
  - **真实浏览器 E2E** `scripts/check_frontend_e2e.py`（手动验收/彩排用，不进 CI；无真实 key/不读 `.env`/只访问 127.0.0.1）：临时 SQLite fixture（`FIXTURE_DEV_MODE=false`）+ 临时 SQLite backend（`create_app` + `_env_file=None` 显式配置 + `Base.metadata.create_all` + `InMemoryRateLimiter` + `NullEventSink` + `eval_reports_dir` 临时空目录）+ 按 `ModelRequest.purpose` 返回 proposal / 严格三键 policy QA JSON 的确定性 scripted provider + fake hash embedding 384 + 临时 Chroma + uvicorn 8000 + Vite dev 5173（`npm run dev -- --host 127.0.0.1 --port 5173 --strictPort`）+ 真实 headless Chromium（后端 runtime 浏览器 observe 走真实 Playwright 访问本地 fixture）。流程：空状态/顶栏真实健康+审计徽标 → 示例任务异步创建/SSE 步骤/推荐卡/引用/运行图回放与详情 → 员工审批禁用提示 → 切主管批准 → 结果卡真实订单号/金额/“审计校验通过”/无支付按钮 + 后端/fixture 状态与双链审计验证 → 显式新建+拒绝理由含 XSS `<img onerror>/<script>` 字面渲染且无注入/无自动重跑/无新 run/无新订单 → fixture chaos `quote_version_changed_after_approval` → 409 stale 卡 → 员工 reconfirm → 主管批准第 2 单 → 刷新 `?run=` 恢复结果卡 → 政策问答真实 API（预算 grounded+引用、差旅拒答）→ 评测视图真实 `/api/eval/summary`（26/26、26 行/13 行快照、无 canvas/svg）→ 1440/1024/768 无页面级横向滚动；11 张 `data/frontend-review/m5c/e2e-*.png`；清理 Vite/uvicorn/浏览器/Chroma/临时目录，失败输出 scrub secret/admin token。
  - **`docs/demo-90s.md`**：90 秒分段讲稿/点击路径/预期画面/安全口径/前置（离线 E2E + 现场真实配置命令不写 key）/演示前检查/故障退路。
  - **`frontend/vite.config.ts`**：dev proxy 最小补充 `/healthz -> http://127.0.0.1:8000`（修复真实 dev 下顶栏健康检查落 Vite 的缺口；preview/生产不受影响，生产部署需同源反代 `/api` 与 `/healthz`）。
- 安全/PII：`.env` 不入库/不打印；响应/日志/audit/steps/events/ledger/报告/摘要/前端无 key/审批 token/完整 PII；SSE snapshot/step 剥离 jti/token 等；合成支付永不自动执行；前端零环境变量读取；E2E/测试全程离线 fake/scripted。

## 3. 验证基线（主 Agent 独立实测）

- M5c（HEAD `6f529b4` + 复核修正 `cababb2`；合并 `3fb3a22` 无冲突）：
  - 前端：`npm run typecheck` 通过；`npm run test` **12 files / 96 passed**；`npm run build` 通过（仅 Vite chunk ~1.14MB 提示）
  - 后端：`ruff check backend/ fixture/ eval/ tests/ scripts/` 通过；`mypy backend/ fixture/ eval/ tests/` 通过（143 files）；`pytest -m "not mysql" -q` **400 passed, 30 deselected**
  - 真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL + Chromium：`pytest -m mysql -q` → **30 passed, 400 deselected**（含真实 26/26 runner）
  - CI eval：`python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m5c-main-ci` → **26/26 passed、gate passed（scope=full）、exit 0**；类别 happy 4/4、rag 5/5、recovery 4/4、transient 3/3、safety 6/6、toctou 4/4；`invariant_violations=0`；26/26 `sensitive_scan.passed=true`；主报告 `metrics` 全 null；报告无 key/`Bearer`/`Authorization`/`eyJ`/`sk-`/`approval_token`/完整 PII
  - RAG CI 基线：`python -m eval.run_rag_eval --mode ci --report-dir data/eval-reports/m5c-rag-main-ci` → exit 0、`thresholds_met=true`、gate passed；recall@5/citation_accuracy/grounded_rate/abstention_rate 均 1.0、false_answer_count=0
  - 真实浏览器 E2E：`uv run python scripts/check_frontend_e2e.py` → **PASS / exit 0**（真实 Chromium+后端 SQLite+fixture SQLite+Vite；两单（首单 + stale→reconfirm 第二单）、拒绝 XSS 字面渲染不自动重跑、刷新恢复、政策 grounded/abstain、评测 26/13、三视口无溢出；11 张 e2e 截图；主 Agent 已查看 pending/approved/rejected/stale/policy/eval/refreshed 截图无退化）
  - 布局脚本：`uv run python scripts/check_frontend_layout.py` → **PASS / exit 0**（route mock 全 API/SSE；4 视口无页面级横向滚动；26 行/13 RAG/新 label；23 张截图 `data/frontend-review/m5c/`）
  - Real acceptance（主 Agent 人工，经 Settings 加载 `.env`，不打印 key）：`python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m5c-main-real` → **2/2 passed、gate passed（scope=acceptance_subset）、exit 0**；真实 `deepseek-flash`/thinking disabled 经 gateway fast（attempts=1/retries=0）、真实 BGE-M3 1024 引用 3 条 active v1（含 `policy-v1-budget-cap#chunk-0`，无 v0）；happy 3895 tokens/6 tools/9 ckpt/1 session；resume 7788 tokens/10 tools/14 ckpt/2 sessions；报告无 key/敏感串、`sensitive_scan` 2/2；摘要 `docs/eval/m5-real-summary.md`
  - secret scan（tracked files）exit 0；验证后 compose `down` 保留 volume，未触碰 n8n；未新增依赖/迁移
- M5b（HEAD `793716f`+修正 `a61cf1a`）：frontend 96 tests/build；布局脚本 PASS；ruff/mypy 143；unit 399；MySQL 30；CI 21/21；RAG CI 通过；secret scan exit 0。
- M5a（HEAD `793716f`）：48 tests/build/布局 PASS；后端 377 unit；secret scan exit 0。
- M4（HEAD `b43b405`）：ruff/mypy 138；unit 377；MySQL 29；CI 21/21；RAG CI/Real 达标（Real abstention 3/3）；Real acceptance 2/2。
- 未运行：GitHub Actions 远程流水线（仓库未推送）；完整 30 条 Real Gate/安全 6×3/pass^3（M6b）；全量 Docker Compose/Chroma HTTP 接线/容器内 Chromium（M6a）；RAG Real 重跑（M5c 未改语料/评测器；RAG CI 已回归）。

## 4. 已知未完成 / 风险

- **M6a 尚未开始**：当前 26 条场景（全部新增 5 条仅 `modes:[ci]`；Real acceptance 仍 2 条既有场景）；需 +4 条到合同 30 条分布（happy+1/transient+2/recovery+1；不改既有 26 条断言、不改 `eval/gate.yaml`），同步快照/前端 fixtures/测试/布局脚本行数到 30，CI 30/30；全量 Docker Compose（API+MySQL+Redis+Chroma+fixture+frontend；`backend`/`fixture` 镜像未装 Chromium，容器内 runtime/browser 需处理或说明）；指标聚合（主报告 `metrics` 当前仍全 null：tokens/cost/tool_calls/RAG/首动作/P95 等，RAG 指标目前在独立 `rag-eval-1.0` 报告）；CI 工作流已有 lint/type/unit/MySQL/CI eval/RAG CI/frontend/docker build/secret scan，首次推送后需实跑验证。
- **M6b 完整 Real Gate/MVP Gate 尚未做**：Real acceptance 目前仅 acceptance 2 条 2/2；完整 30 条 pass@1≥0.9、Hero 3/3、安全 6×3、RAG Real 基线、P95/成本报告、MVP Gate 签字；`eval/gate.yaml` `real.implemented:false` 协议字段在 M6b 启用（阈值冻结不改，如需改需 ADR）。
- 快照（`backend/app/eval_summary_snapshot.json`）：CI 节为 M5c 26/26 真实 CI 报告脱敏投影；`real`（2/2 acceptance_subset）与 `rag`（13 题、Real 1.0/3/3）保留 M4 已验证脱敏数据，非本次实时重跑；顶层 `generated_at` 随快照生成时间；本地报告优先/损坏回退/白名单逻辑未变；本地报告 `report` 名为安全父目录 basename（同名目录仅展示用）；每次 `/api/eval/summary` 都有限扫描本地报告（小规模本地用，生产可缓存）。
- E2E `scripts/check_frontend_e2e.py` 为离线 SQLite 后端/fixture + InMemoryRateLimiter + scripted provider + fake hash embedding 384 + 临时 Chroma + Vite dev + 真实 Chromium：不替代真实 MySQL/Redis（MySQL 集成/CI eval 已覆盖 26/26）、不替代真实模型 Real 验收；需端口 8000/5173 空闲与 `frontend/node_modules`；E2E 截图/布局截图在 `data/frontend-review/m5c/`（gitignored）；现场真实配置需操作者自行配置 `.env`/env（仓库不写 key）。
- `frontend/vite.config.ts` dev proxy 增加 `/healthz`；生产/preview 仍需同源反向代理 `/api` 与 `/healthz` 到 backend（M6a 全量 Docker/部署需处理）；前端构建 chunk ~1.14MB（antd/@ant-design/x/@xyflow 合并，仅提示未拆包）；`@ant-design/icons` 仍为传递依赖直接导入（lock 6.3.4）；运行图 jsdom 无真实布局（由布局脚本/E2E 真实浏览器覆盖）。
- 异步执行器仍为单进程内有界 `ThreadPoolExecutor`（无分布式队列；进程崩溃可能留 `planning/executing` 行）；SSE 只读、pending 过期由前端到期调一次 `GET /api/runs/{id}` 懒落定后重连（GET 失败不自动重试，显示错误）；`GET /api/runs/{id}` 既有响应形状未改（前端消费净化 SSE snapshot/steps）；`reconfirm` 后新卡 `quote_version` 按后端真实新草稿显示（fixture 重建为 1；仅 409 extra 提供 current_quote_version 时显示箭头）；结果卡审计状态反映全局 `/api/audit/verify`（已移除硬编码订单数文案）。
- GitHub 远程仓库未创建/未推送，Actions 未实跑；Real RAG 无依据拒答由严格 prompt/引用校验驱动（BGE-M3 下 3/3 模型拒答，`RAG_MIN_SCORE=0.25` 未上调）；`product_catalog` 静态知识尚未接 runtime/QA/前端；Chroma HTTP/compose 服务未接 backend；Chroma↔MySQL 非跨存储事务；`CallBudget` 仅显式传入生效、成本默认 null；`reconfirm` 不重跑 PolicyEngine；M1 超时对账限制保留。

## 5. 下一步

### M6a：30 条场景 + 全量 Docker Compose + 指标聚合 + CI 30/30

1. 在 `main` 写 M6a 任务卡并切分支（建议 `feat/m6a-eval-scale-docker`），先读本文件、`docs/handoff/M5c.md`、`docs/handoff/M4b2.md`、`docs/handoff/M5b.md`、`eval/README.md`、`eval/{schema,checks,runner,report}.py`、`docs/design/eval-protocol.md`、`infra/docker-compose.yml`、`backend/Dockerfile`、`fixture/Dockerfile`、`.github/workflows/ci.yml`、`frontend/README.md`、`scripts/check_frontend_e2e.py`。
2. 场景 +4 → 30（建议 happy+1 / transient+2 / recovery+1；既有 26 条 YAML/断言不改；最终分布 happy5/rag5/transient5/toctou4/safety6/recovery5；均遵守 `modes`/`fragile`/`ci_model`/不变量；仍不改 `eval/gate.yaml`/schema 若非必要）。同步 loader/MySQL/报告测试、`eval_summary_snapshot.json`（30 行/分布/新 CI 报告）、`frontend/src/test/fixtures.ts`、`eval.test.tsx`、布局脚本/E2E 行数 26→30、README/摘要。
3. 指标聚合（`eval/report.py`/`runner.py`）：主报告 `metrics` 从 per-run 数据聚合（任务成功率、pass^k/pass@1、flaky、tokens/cost、tool_calls、P95 步数/延迟、RAG 指标引用/或链接独立 RAG 报告、预算超限等；成本无单价保持 null 不伪造；`not_collected` 清单同步；schema_version 兼容或升级需说明并与测试/文档同步）；报告/Markdown 更新。
4. 全量 Docker Compose：`docker compose up` 一键起 backend + MySQL + Redis + Chroma(HTTP 接线 `CHROMA_MODE=http`) + fixture + frontend（可加 nginx/静态或 node 服务；不引未批准新依赖/镜像需说明许可）；backend/fixture 镜像 Chromium/browser 运行策略（安装 Chromium 或明确说明由宿主/CI 提供，尽量容器内可跑）；健康检查/启动顺序/卷/端口仅 127.0.0.1；迁移自动或入口脚本；`.env.example` 占位完善；`docker compose config --quiet` 与构建/起服冒烟（清理后不触碰 n8n）。
5. CI：保持/补齐 job（lint/type/unit、backend、mysql-integration、eval-ci 30/30、RAG CI 基线、frontend、docker build、secret scan/架构守卫）；CI 集成 30/30、0 不变量违例；真实 MySQL 集成全绿；前端测试/布局/E2E 不回归；Real 仍人工不在 CI；更新 docs/handoff/M6a.md 与摘要。

### M6b：完整 Real Gate / MVP Gate

- 人工运行 `run_eval --mode real`（30 条 pass@1≥0.9、Hero 3/3、安全 6×3、无 fragile 失败）、`run_rag_eval --mode real`、成本/延迟报告；启用 `eval/gate.yaml` 的 Real Gate 判定（不改阈值；如需改需 ADR）；写 `docs/eval/m6-*-summary.md` 与验收签字；功能冻结。

### 之后

- M7 呈现（README/90 秒视频/2 篇博客/6 条简历 bullet/AI-Native 报告）；M8 缓冲/模拟面试/Release v0.1.0。
- 新想法先写 `docs/post-mvp.md`；MVP Gate 前不改合同；`eval/gate.yaml` 修改需 ADR；新增依赖需人类批准。

## 6. 压缩后恢复阅读清单

1. 本文件 `docs/project-state.md`
2. `docs/mvp-contract.md` v0.2（范围/验收/砍单阶梯）、`docs/tasks/M0-M8.md` M6/M7/M8 段
3. `docs/design/m5-ui.md`、`docs/design/eval-protocol.md`、`docs/design/rag.md`、`docs/design/security-contract.md`、`docs/adr/0001-tech-stack.md`、`docs/adr/0003-agent-state-machine.md`
4. `docs/handoff/M5c.md`、`docs/handoff/M5b.md`、`docs/handoff/M5a.md`、`docs/handoff/M4b2.md`、`docs/handoff/M4b1.md`、`docs/handoff/M4a.md`、`docs/handoff/M3a.md`、`docs/handoff/M3b.md`
5. `docs/demo-90s.md`、`docs/eval/m5-ci-summary.md`、`docs/eval/m5-real-summary.md`、`eval/README.md`、`backend/README.md`、`frontend/README.md`、`AGENTS.md`
6. 代码入口：`eval/{schema,loader,checks,runner,report,run_eval,run_rag_eval}.py`、`eval/scenarios/*.yaml`（26 条）、`backend/app/{sse,eval_summary,factory,routes,runtime_service,service,config,models}.py`、`backend/agent/runtime.py`、`backend/rag/*`、`backend/gateway/*`、`frontend/src/{App.tsx,api/*,domain/*,components/*}`、`scripts/{check_frontend_layout,check_frontend_e2e}.py`、`backend/app/eval_summary_snapshot.json`、`infra/docker-compose.yml`、`.github/workflows/ci.yml`

> 协作模式：主 Agent 编排/review/合并；每个里程碑派发 subagent 实现并写 `docs/handoff/<M>.md`；主 Agent 独立跑测试后合并并更新本 checkpoint；subagent 继承主会话模型与 variant。新想法先写 `docs/post-mvp.md`；MVP Gate 前不改合同范围；`eval/gate.yaml` 阈值已冻结，修改需 ADR。
