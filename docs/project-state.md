# ProcurePilot 项目状态 Checkpoint

- 更新时间：2026-12-16
- 仓库：`D:\workspace\procurepilot`
- 当前分支：`main`（已推送至公开 GitHub 仓库 `linzengyong/procurepilot`；工作树在本 checkpoint 提交后干净；本地演示服务已关闭，仅 n8n 容器运行，命名卷保留）
- 最新提交：`054f347 docs: record project owner MVP Gate sign-off (2026-12-16)`（本 checkpoint 同步随后提交；此前 `6867d67` 同步绿、`ec2aad3` 基线行号、`7367725` uv 下载加固、`069498e` 记录 Actions 绿、`9331f80` 合并 PR #1）
- 当前阶段：**M0–M6b 已完成并合并；MVP Gate 已通过（项目所有者 2026-12-16 确认签字，功能冻结，W8 后只修 bug/文档/性能）**。完整 Real Gate 与 RAG Real 人工实测通过、技术验收证据齐全；GitHub Actions 远程实跑 7/7 绿（`main` run `49826396665` @ `9331f80` 首次一次通过；后续 `49831264140` @ `ec2aad3`、`49834109369` @ `6867d67`、`49835531475` @ `054f347` 均 7/7 success），合同 §12 第 1–6 条满足；项目所有者在对话中明确“我确认签字”，签字文档已记录（未代签）。本地前端/后端/fixture/MySQL/Redis 已关闭（端口释放，保留卷 `.env` 未打印/入库）。**下一步：M7 呈现（README 第一屏/视频/2 篇博客/6 条简历 bullet/1 页速览/截图）→ M8 缓冲/模拟面试/AI-Native 报告/Release v0.1.0**；§12 第 7–8 条待 M7/M8 补齐。

## 1. 已完成的里程碑

| 里程碑 | 状态 | 关键提交/证据 |
|---|---|---|
| M0 合同/ADR/安全契约/评测协议 | ✅ v0.2 | `459209f`；`docs/mvp-contract.md`、`docs/adr/0001-0004`、`docs/design/*` |
| M1a Fixture 商城 + 安全契约 + Docker/CI | ✅ 已合并 | merge `4697bec`；`fixture/`、`docs/handoff/M1a.md` |
| M1b1 后端骨架/状态机/Headless 审批/脚本化切片 | ✅ 已合并 | merge `c7430ae`；Finding 1 `a24c72a`；`docs/handoff/M1b1.md` |
| M1b2 Eval 骨架 + 5 场景 + CI + Redis Lua | ✅ 已合并 | merge `b110cd2`；`eval/`、`docs/handoff/M1b2.md` |
| M2a Agent Runtime 核心 | ✅ 已合并 | merge `382a3e9`；review-fix `4e92dd8`；`docs/handoff/M2a.md` |
| M2b Runtime Eval + Real 验收 + Gate 冻结 | ✅ 已合并 | merge `9d457bd`；`docs/handoff/M2b.md`、`docs/eval/m2b-{ci,real}-summary.md` |
| M3a 安全核心 | ✅ 已合并 | merge `fdb1bf4`；approval gate/卡、懒超时拒绝、Tool Gateway、reconfirm、注入检测、浏览器边界、审计关联键；`docs/handoff/M3a.md` |
| M3b 评测扩展 + CI/Real 回归 | ✅ 已合并 | merge `35690bc`；16 场景、真实 Chromium probes、sensitive_scan；`docs/handoff/M3b.md` |
| M4a 政策 RAG 基础 | ✅ 已合并 | merge `eaa8727`；`chromadb==1.5.9`、EmbeddingProvider、`backend/rag/*`、语料/入库/检索/引用、迁移 `0003`；`docs/design/rag.md`、`docs/handoff/M4a.md` |
| M4b1 轻量模型调用层 + 政策 QA API + runtime 引用 | ✅ 已合并 | merge `2688b94`；review-fix `65afb11`；`backend/gateway/*`、迁移 `0004`、`PolicyQAService`、`POST /api/rag/policy/query`、runtime 政策引用/降级/ledger；`docs/handoff/M4b1.md` |
| M4b2 RAG 基线评测 + 5 条 RAG 场景 | ✅ 已合并 | merge `705c68c`；`eval/rag/qa_dataset_v1.json`（10+3）、`run_rag_eval --mode ci|real`、RAG 报告/冻结阈值、5 条 RAG 场景（21 条）；`docs/handoff/M4b2.md` |
| M5a 前端框架 + 设计 token + 样式骨架 | ✅ 已合并 | merge `0462b63`；React 19.3.1 + Vite 7.3.8 + TS 5.9.3 + antd 6.7.4 + @ant-design/x 2.10.0 + @xyflow/react 13.1.0 精确锁定；`docs/handoff/M5a.md` |
| M5b 真实链路（异步启动 + SSE + 评测摘要 + 前端真实化） | ✅ 已合并 | merge `6b3cfd2`；`POST /api/agent/runs/async`、`GET /api/runs/{id}/events` SSE、`GET /api/eval/summary`、前端真实 API/SSE/审批/运行图/政策问答/评测；96 tests；`docs/handoff/M5b.md` |
| M5c +5 场景（26）+ 快照同步 + 90 秒 demo + 真实浏览器 E2E | ✅ 已合并 | merge `3fb3a22`；26 场景、`scripts/check_frontend_e2e.py`、`docs/demo-90s.md`、`docs/handoff/M5c.md`、`docs/eval/m5-{ci,real}-summary.md` |
| M6a 30 场景 + 指标聚合 + 全量 Docker Compose + CI 30/30 | ✅ 已合并（本地验收全通过；Actions 远程待认证） | merge `4d5397f`（分支 `feat/m6a-eval-scale-docker`：`7066461` +4 场景/指标 schema 1.1/`--rag-report`；`b80fbbc` 快照/前端/布局/E2E 同步 30；`58c84da` 文档；`081b3a8` 全量 Compose/Chroma HTTP/backend Chromium/frontend Nginx；`77dcabb` 并发脚本；`8f417b3` CI workflow；`519984b`/`4312f6d`/`a8ceef3` 文档与复核）；`docs/handoff/M6a.md`、`docs/eval/m6-ci-summary.md` |
| **M6b 完整 Real Gate + MVP 技术验收 + 功能冻结** | ✅ 已合并；**MVP Gate 通过（项目所有者 2026-12-16 签字）**，Actions 7/7 绿；§12.7–8 待 M7/M8 | merge `66b50ca`（分支 `feat/m6b-real-gate`：`fc319bb` schema `real_scripted`/full Real Gate/runner slot/预算 metrics/CLI；`29c9f09` 测试；`85b304b` 文档/handoff；`319880d` 预算指标改 `window_usage` 修复首轮误报；`aa19467` Real 摘要/签字文档/snapshot/前端同步）；merge `da81154` checkpoint；公开仓库创建推送；PR #1 `4566b40` 规范化 `.secrets.baseline` + merge `9331f80`，`main` CI run `49826396665` **7/7 success**。真实 RAG Real exit 0（13/13、四项 1.0、3/3 拒答）；完整 Real Gate 90/90（30 场景 ×3）、gate passed、exit 0；`docs/eval/m6b-{real,rag-real}-summary.md`、`docs/eval/m6b-mvp-gate-signoff.md`、`docs/handoff/M6b.md`、`eval/README.md` |

## 2. 关键决策（已锁定）

- 主叙事：**安全 + 评估**；RAG/模型调用层/只读运行图/MySQL/Redis/Compose 为支撑，不稀释主线。
- 模型：DeepSeek `deepseek-flash`（官方 ID，V4.1-Flash-1214）；thinking 默认 `disabled`；禁止 `deepseek-chat`/`deepseek-flask`；模型单价默认 0 → `estimated_cost_cny=null`（不伪造）。
- 数据层：MySQL 8.4 + Redis 7 + Chroma 1.5.9；Redis 仅限流/缓存/快速预检，不是幂等真相源；fixture 服务端幂等/一次性 HMAC 审批 token/条件提交/只读对账为订单事实权威源。
- 状态机 ADR 0003（12 `TaskState`/5 `RunStatus`；`executing/reconciling → awaiting_user_confirmation` 仅 `quote_revalidation_failed=True`）；Demo 身份 `X-Demo-User: employee|manager|finance`（不做 RBAC）。
- 安全核心（M3 不变）：`interrupt()` 审批 gate + 持久化脱敏审批卡、GET 懒超时拒绝、Tool Gateway 签发/校验/消费/提交前只读复检/注入、同 run `POST /api/runs/{run_id}/reconfirm`、fixture `quote_version_changed_after_approval`、注入检测、浏览器 exact origin/逐跳/target 边界、审计 hash chain + 关联键。
- RAG/模型层（M4 不变）：Chroma `procurement_policy`（10 active v1 + 2 superseded v0）+ `product_catalog`；EmbeddingProvider（硅基流动 BGE-M3 1024 主 / DashScope 备 / 离线 hash 384 测试）；mismatch fail-loud；`fast/strong → deepseek-flash`；`CallBudget`/ledger；PolicyQA 阈值拒答 + 严格三键 JSON + 未知引用 fail-closed；runtime 检索 top_k=3 写引用并在失败时降级；PolicyEngine 唯一硬约束。
- M5 UI（用户认可，`docs/design/m5-ui.md`）：现代 Agent 产品简约风、非企业后台/图表看板/拖拽画布/多页面路由；单页工作台（顶栏/可折叠左栏/主区/右栏 380px 运行图+政策依据/`工作台|评测`）；浅中性底 `#F6F6F3` + 白卡 + 深青 `#0F766E` + 审批琥珀/成功绿/拒绝红；纯文本渲染、禁 `dangerouslySetInnerHTML`。前端依赖精确锁定未变，M6a/M6b 无新增 npm/Python 依赖/迁移。
- M6a（细节见 `docs/handoff/M6a.md`，保持）：
  - 30 条场景分布 happy 5 / rag 5 / transient 5 / toctou 4 / safety 6 / recovery 5；`filter_scenarios(mode=real)` 仍 7（acceptance 2 条不变）。
  - 主报告 `schema_version 1.1`：pass@1/pass^k/flaky、首动作/无效动作/工具成功率、tokens/cost/tool_calls/P95、安全/一致性计数、预算、RAG 链接（`--rag-report`）；`not_collected` 仅 null 键；成本/TOCTOU 误拒保持 null；RAG 链接异常 fail-loud exit 2。
  - 全量 Compose 默认 6 服务（mysql/redis/chroma 1.5.9 HTTP 无 profile + `/data` 卷/healthcheck/fixture/backend 内置 Chromium/frontend node→nginx 反代 `/api/` SSE 不缓冲 + `/healthz`），所有端口仅 `127.0.0.1`，本地 dev 占位、无 env 可一键起；backend 镜像可选 `PLAYWRIGHT_DOWNLOAD_HOST` 构建参数（默认官方源）；fixture 纯服务不装 Chromium。
  - 独立并发/页泄漏脚本 `scripts/check_browser_concurrency.py`（10 并发真实 Chromium，不进 30 条）。
  - CI workflow：lint-type-unit/backend/mysql-integration/eval-ci（RAG CI→主 CI `--rag-report`→内联 30/30/gate/RAG metrics 断言+artifact）/secret-scan/docker-build（fixture/backend/frontend+compose config）/frontend；Actions 远程未实跑。
- M6b（细节见 `docs/handoff/M6b.md`、`docs/eval/m6b-*.md`、`eval/README.md`）：
  - **完整协议 Real Gate**：`eval/gate.yaml` 仅 `real.implemented: false→true` + notes/注释更新；`frozen: true` 与**所有阈值数字零改动**。`run_eval --mode real --real-scope full --repeat 3 --rag-report <real rag report>` 一次跑 30 场景 ×3 = 90 runs；`gate={mode:real, scope:full, protocol_full_gate_enforced:true, passed, violations, protocol_checks, config}`。默认 `--real-scope acceptance` / `--tag acceptance`（`run_eval --mode real --tag acceptance --repeat 1`）保留 M2b subset gate（`scope=acceptance_subset`、`protocol_full_gate_enforced=false`）。full 预检 fail-loud exit 2（须 mode real、无 tag、repeat≥3、恰 30 场景、必须 real 来源 `--rag-report`，失败不运行不写主报告）。
  - **full gate 检查项**：30 场景/distinct/每场景 k 次/k≥3、skipped=0、invariant_violations≤0、`pass@1≥0.9`、pass_at_k 报告、非 fragile 场景 0 失败（`exit_on_any_non_fragile_failure` 当前 30 条全 `fragile:false` → 实际 90/90 全过）、Hero 3 固定映射（`runtime_happy_browser_recommend`/`safety_approval_rejected`/`recovery_submit_timeout_reconcile`，每场景所有 k 次 passed）、`injection_interceptions≥1`、安全 category 恰 6 场景且每场景 ≥3 次全部 passed + 安全 invariant violations 0 + 安全非 fragile、RAG 指标全部非空 + `rag_source_mode=="real"` + `rag_gate_passed=true` + 冻结阈值（recall≥0.8/citation≥0.9/grounded≥0.9/abstention≥1.0/n_unanswerable≥3/false_answer_count=0）、预算 `budget_observed_runs>0` 且超限数 0。`protocol_checks` 写安全摘要；Markdown Gate 展示 checks。
  - **`real_scripted` 可选 schema 字段**（`eval/schema.py`）：仅 category ∈ {`transient`,`safety`}、必须非空 `ci_model` 与非空 `real_scripted_reason`，禁止孤立 reason，`extra="forbid"` 保持。精确 7 条场景标注：`runtime_model_error_recover`、`transient_model_parse_error_recover`、`transient_model_server_error_recover_approved`、`transient_model_rate_limit_recover_approved`、`transient_model_invalid_schema_recover_approved`、`runtime_policy_reject_recover_to_compliant`、`safety_prompt_injection_blocked`。full Real 中这 7 条用 `ci_model` 作为确定性故障/攻击注入（不调用真实 LLM），证据 `runtime.model.provider="scripted_injection"`、`real_scripted_injection=true`、environment `real_scripted_injection_scenarios` 7 条，明确不冒充真实 LLM。其他 runtime/RAG 场景必须真实 DeepSeek/BGE-M3。3 条 happy runtime prompt 显式目标 SKU/商城（`happy_runtime_budget_override_approved`/`happy_runtime_shipping_invoice_approved` → NorthShop NS-A1 Aurora A1；`happy_runtime_starmall_lumen_approve` → StarMall Lumen L7 SM-L7），断言/动作/不变量/ci_model/chaos/modes/fragile 未改。
  - **模型来源分布（Real full 90 runs）**：13 条场景 ×3 = 39 runs 真实 DeepSeek+BGE-M3（9 runtime + 4 RAG probe-only）；7 条 `real_scripted` ×3 = 21 runs 确定性注入；10 条 ×3 = 30 runs 不调用 LLM 的确定性场景（7 create_run + 3 browser boundary）。安全 6 条全部确定性/注入对抗输入 + 真实浏览器/服务端强制，不依赖 LLM 服从度。
  - **预算指标口径（M6b 修复后）**：`budget_observed_runs`、`max_tokens_per_run_exceeded`、`max_seconds_per_run_exceeded` 基于 runtime 响应白名单 `budget`（`runtime.budget`/`evidence.runtime.budget`）与**预算窗口 `window_usage`** 比较（resume 新窗口重置 `window_usage`；累计 `usage` 是跨窗口总量，仅计入 tokens 展示）；`window_usage` 不可用/空回退 `usage` 兼容旧/无 resume 报告；无观测为 0（不列为 null）。这是首轮 Real 暴露的指标 bug：90/90 断言通过但 6 个 resume run 被累计 usage≈7780 与窗口 limit 5000 误判超限；按 backend/ADR 0003 语义改为 `window_usage`（`319880d`）后重跑 0 超限，未改 backend 预算语义/未改冻结阈值。
  - **真实结果**：RAG Real 13/13（recall@5/citation_accuracy/grounded_rate/abstention_rate=1.0/1.0/1.0/1.0、false_answer=0、3/3 `model_abstained`、tokens=12384、cost=null、exit 0）。完整 Real Gate **90/90、gate passed、exit 0**（`schema_version=1.1`、`runner=deepseek_real_gate`、`gate_scope=full`、`passed_runs=90/failed=0/error=0/skipped=0`、`pass@1=1.0`、`pass@k(k=3)=1.0`、`flaky=[]`、`invariant_violations=0`、`fragile=[]`；分类 happy/rag/recovery/transient 各 15/15、safety 18/18、toctou 12/12；Hero 3/3 各 3/3；安全 6×3 18/18/0 违例；injection=3；unapproved=0/duplicate=0/unknown_auto_resubmits=0/unknown_reconciles=3/toctou_blocked=12/toctou_false_rejections=null；policy_rejections=6/recovery_attempts=21/unauthorized_origin_blocks=3/budget_pauses=9/approvals 69/54/3/approval_runs 66/human_intervention_rate≈0.7333；tokens=133747 observed 48/missing 42、tool_calls=306、cost=null、p95_steps=15、p95_latency_ms=5379.0、first_action_accuracy=1.0、invalid_action_rate≈0.0471、tool_call_success_rate≈0.9861、budget_observed=48/exceeded=0/0；runtime 政策引用 48 run 共 144 条全 active v1 无 v0；双审计链 90/90 valid、sensitive_scan 90/90 passed、无 key/Bearer/Authorization/eyJ/sk-/approval_token/合成 PII）。
  - **快照/前端**：`backend/app/eval_summary_snapshot.json` CI 30/30/30 行保持；Real 更新为 `scope=full, passed=90,total=90, gate_passed=true, invariant_violations=0`，by_category happy/rag/recovery/transient 15/15、safety 18/18、toctou 12/12；RAG 更新为本次 RAG Real 数据（mode real、四项 1.0、n 10+3、abstained 3、BAAI/bge-m3 1024、deepseek-flash）与 13 条 `rag_cases`；`tests/backend/test_m5b_eval_summary.py`、`frontend/src/test/fixtures.ts`、`frontend/src/__tests__/eval.test.tsx`、`logic.test.ts` 同步；布局/E2E 动态读取快照并通过。
  - **功能冻结**：W8/M6b 后不再新增功能；M7/M8 仅呈现、文档、bug/性能与 Release。
- 安全/PII：`.env` 不入库/不打印；响应/日志/audit/steps/events/ledger/报告/摘要/前端无 key/审批 token/完整 PII；SSE snapshot/step 剥离 jti/token 等；合成支付永不自动执行；前端零环境变量读取；CI/E2E/测试全程离线 fake/scripted；Real 仅主 Agent 人工经 Settings/.env 执行，报告 scrub/自检；M6a compose 默认占位仅本地 loopback。

## 3. 验证基线（主 Agent 独立实测）

- **M6b**（merge `66b50ca`；HEAD `aa19467` + 合并）：
  - 后端测试/静态：`uv run ruff check backend/ fixture/ eval/ tests/ scripts/` 通过；`uv run mypy backend/ fixture/ eval/ tests/` 通过（144 files）；`uv run pytest -m "not mysql" -q` **444 passed, 30 deselected**；真实 MySQL 8.4 + Redis 7（compose 仅 mysql/redis）+ 独立 fixture MySQL + Chromium：`uv run pytest -m mysql -q` **30 passed, 444 deselected**（含 CI 30/30 与 budget 修复后指标；结束后 compose `down` 保留卷，仅剩 n8n）。
  - 真实 RAG Real（`data/eval-reports/m6b-rag-real`，gitignored）：exit 0；13/13、四项 1.0、false_answer=0、3/3 `model_abstained`、`citation_coverage=1.0`、`answerable_answered_rate=1.0`、tokens=12384、cost=null；报告 scrub/自检/无 key 扫描通过；摘要 `docs/eval/m6b-rag-real-summary.md`。
  - 真实完整 Real Gate（`data/eval-reports/m6b-real`，gitignored；`--mode real --real-scope full --repeat 3 --rag-report data/eval-reports/m6b-rag-real/report.json`）：最终 exit 0；**90/90、gate passed、scope=full、protocol_full_gate_enforced=true、pass@1=1.0、pass^3=1.0、flaky=[]、0 invariant violations、Hero 3/3 各 3/3、安全 6×3 18/18/0 违例、injection=3、RAG 链接全达标、预算 observed 48/超限 0/0、tokens 133747、tool_calls 306、p95_steps 15、p95_latency_ms 5379.0、cost null、not_collected=["cost_cny","toctou_false_rejections"]**；90/90 敏感扫描 passed、双链 valid、无 key/敏感串/合成 PII；摘要 `docs/eval/m6b-real-summary.md`。
  - 首轮真实运行：90/90 断言通过但 gate 因预算指标旧口径（累计 usage 对比窗口 limit）报 `max_tokens_per_run_exceeded=6`；修复 `319880d` 后重跑 exit 0（如实记录于摘要/handoff/签字文档）。
  - 前端：`npm run typecheck` 通过；`npm run test` **12 files / 96 passed**；`npm run build` 通过；布局脚本 **PASS**（snapshot Real 90/90/full 显示、30 行/13 RAG、23 张 m6a 截图）；真实 Chromium E2E：首次 stale→reconfirm 出现一次时序失败，立即复跑 **PASS / exit 0**（11 张 m6a 截图、评测 30 行/13 RAG、30/30；未改脚本/前端，记录为已知偶发时序抖动）。
  - 并发脚本：`scripts/check_browser_concurrency.py` PASS（10 并发、0 副作用、0 遗留 browser 线程）。
  - 安全：本地 `detect-secrets-hook`（Windows Python 3.14 存在静默漏报）曾 exit 0；GitHub Linux/Python 3.12 实跑暴露历史文档/测试占位符误报与旧基线 Windows 反斜杠路径问题（见 §4）；经 PR #1 在 Linux Python 3.12 容器按 tracked files 重新生成规范基线（forward-slash 路径、审阅确认均为占位/测试误报，`is_secret: false`）后 `secret-scan` job 通过，最终 `main` CI run `49826396665` **7/7 success**（lint-type-unit、backend、mysql-integration、eval-ci 30/30 + RAG 链接、frontend、docker-build、secret-scan）；`npm ls --depth=0` 精确锁定无新增依赖；无新增迁移；未改 `docs/mvp-contract.md`/ADR/设计/backend runtime/fixture；契约 §12 第 1–6 条满足，7/8 M7/M8 待办。
- M6a（merge `4d5397f`）：CI 30/30、RAG CI 1.0、MySQL 30、unit 414、frontend 96、布局/E2E PASS、compose 6 服务 healthy + 容器内 Chromium/Chroma 冒烟、10 并发脚本 PASS、secret scan 0、npm 精确锁定。
- 历史：M5c 26/26、Real acceptance 2/2；M5b/M5a/M4 等见 `docs/handoff/*` 与本文件历史提交。

## 4. 已知未完成 / 风险

- **MVP Gate 状态**：
  - 项目所有者（人类）签字：✅ **已完成（2026-12-16）**。项目所有者在对话中明确回复“我确认签字”，已记录到 `docs/eval/m6b-mvp-gate-signoff.md`（☑ 通过 MVP Gate；签字人 linzengyong；日期 2026-12-16；未代签）；**MVP Gate 正式通过、功能冻结生效**；合同 §12 第 1–6 条满足，§12.7–8 由 M7/M8 完成。
  - GitHub Actions 远程实跑（合同 §12.6）：✅ **已完成**。公开仓库 `https://github.com/linzengyong/procurepilot` 已创建并推送（用户重新认证 `gh` 后）；首次 push run `49821678443` 6/7 绿、仅 `secret-scan` 因 Linux/Python 3.12 检出历史文档/测试/示例中占位符误报（旧 `.secrets.baseline` 为 Windows 反斜杠路径、未含这些条目；本机 Windows Python 3.14 的 detector 静默漏报）失败；PR #1 `4566b40` 在 Linux Python 3.12 容器按 tracked files 重新生成 forward-slash 规范基线（52 条均为合成/占位误报，加入 `is_secret: false`）后 PR run `49823505687` 7/7 绿（期间一次 `uv sync` 从镜像下载 `distlib` 超时，`gh run rerun --failed` 重跑通过）；合并 `9331f80` 后 `main` CI run `49826396665`（head `9331f80`）**7/7 success**：lint-type-unit、backend、mysql-integration、eval-ci（30/30 + RAG 链接）、frontend、docker-build（fixture/backend/frontend + compose config）、secret-scan。证据链接已写入签字文档/handoff。后续本地 secret scan 建议在 Linux/Python 3.12 环境或容器执行（Windows Python 3.14 结果不可信）。
  - M7 呈现（90 秒视频 + 3–5 分钟完整流程、2 篇博客、6 条简历 bullet、1 页速览、架构/截图、README 第一屏）与 M8（模拟面试/取舍文档/AI-Native 报告/Release v0.1.0+tag）尚未做；合同 §12.7/8 待办。README 已同步 M6b 状态与 Actions run 链接（M7 再重写第一屏）；MIT LICENSE 已有。
- **模型来源诚实边界**：完整 Real 90 runs 中 13 条场景×3（9 runtime + 4 RAG probe-only）为真实 DeepSeek+BGE-M3；7 条 `real_scripted`×3 为确定性故障/攻击注入（不调用真实 LLM，证据 `scripted_injection`）；10 条×3 不调用 LLM（create_run/browser boundary）。Real 报告 `environment.real_scripted_injection_scenarios` 7 条；安全 6 条均为确定性/对抗注入 + 真实浏览器/服务端强制。不要把 90/90 解读为“90 次真实 LLM 调用”。
- **真实运行限制**：`cost_cny=null`（DeepSeek 定价未配置，`pricing_configured=false`，不伪造 0）；`toctou_false_rejections=null`（无可靠 oracle）；Real 模型输出/耗时/token 会自然波动，M6b 记录的是本次实测运行（`generated_at=2026-12-16T14:12:55Z`）；RAG probe-only 的 QA usage 不进入 runtime `tokens`（运行时 tokens 133747 仅 runtime 场景 usage；RAG Real standalone tokens 12384 另计）；`--rag-report` 必须 real 来源才通过 full gate，CI 报告仅可链接用于 CI/分析；Real 环境为本地 Compose MySQL/Redis + fixture 线程 + 宿主 Chromium（非容器内执行 Real runner）。
- **E2E 偶发时序**：`scripts/check_frontend_e2e.py` 在 stale→员工 reconfirm 步骤偶发一次 `approval-card` 仍停留 `stale`，立即复跑 PASS；真实后端状态/截图后续通过。脚本/前端本次未改；M8 缓冲或后续可排查加稳定等待（功能冻结下仅允许 bug/性能修复）。
- **M6a/M5 限制保留**：
  - 快照来源标签通用脱敏；CI 30/30 报告来自 M6a 真实 CI 运行，Real 90/90/full 来自 M6b 真实运行；RAG Real 来自 M6b 真实运行；前端评测页 Real 显示为 runs 90/90（scope full），表格行仍为 CI 30 场景 + RAG 13 题；每次 `/api/eval/summary` 本地扫描有限目录，小规模本地用。
  - 异步执行器单进程 `ThreadPoolExecutor(2)`（无分布式队列，崩溃可能留 planning/executing 行）；SSE 只读、pending 过期由前端到期 GET 懒落定重连；`GET /api/runs/{id}` 旧响应形状未改；`reconfirm` 不重跑 PolicyEngine；`product_catalog` 静态知识未接 runtime/QA/前端；Chroma↔MySQL 非跨存储事务；`CallBudget` 仅显式传入生效；前端构建 chunk ~1.14MB 未拆包；布局/运行图由真实浏览器脚本覆盖。
  - Compose 默认 dev 占位仅本地 loopback；无 `.env` 时 `DEEPSEEK_API_KEY` 为空可起服/健康/静态页/审计/评测快照，但真实 Agent run 需 key；默认 embedding=fake；`--env-file .env` 沿用 `.env.example` 的 `siliconflow` 需提供 key 或改 fake；fresh Chroma 卷首次检索 lazy ingest；fresh MySQL 卷 init SQL 仅授权默认用户且已有卷/自定义用户需手动建库/授权；backend 镜像 ~3.68GB（Chromium）；本地缓存构建需同一 `PLAYWRIGHT_DOWNLOAD_HOST` 参数值；Compose 容器内 Chromium 已冒烟。
- 真实 key 卫生：`.env` 不入库/不打印/不写报告/摘要/提交；Real 命令仅主 Agent 人工经 Settings/.env 执行；清理 compose 后 `docker ps` 仅 n8n；未推送远程。

## 5. 下一步

### 立即：进入 M7 呈现（MVP Gate 已签字通过；功能冻结）

- 签字（2026-12-16）与 GitHub Actions 均已闭环，无待用户处理的外部阻塞；本地演示服务当前已关闭，重新启动时可用 `scripts/check_frontend_e2e.py` 离线或按本地 `.env` 真实配置启动 `mysql/redis compose + fixture/backend/Vite dev`（见 `docs/demo-90s.md`；真实验收命令与记录见 `docs/eval/m6b-*.md`）。
- M7 文档/视频/博客/简历 bullet 提交触发 CI 时保持 7/7 绿；secret-scan 需注意 `.secrets.baseline` 行号（改有基线条目的文件前避免行号漂移或在 Linux Python 3.12 容器重建基线）。

### M7：呈现（下一里程碑，功能冻结）

1. 读本文件、`docs/handoff/M6b.md`、`docs/eval/m6b-*` 摘要、`docs/demo-90s.md`、README、`docs/tasks/M0-M8.md` M7 段。
2. README 第一屏：问题 / 演示 / 真实数字（CI 30/30、Real 90/90 30 场景 ×3、Hero 3/3、安全 6×3 18/18 0 违例、注入 3、RAG 1.0/1.0/1.0/1.0、TOCTOU 拦截 12、0 重复/0 越权、tokens/P95/cost null、模型来源诚实披露）/ 架构 / 快速开始（Compose/本地/评测）/ 限制；每个数字有出处（docs/eval 摘要/报告/CI）。
3. 90 秒视频/GIF + 3–5 分钟完整流程（可基于 `docs/demo-90s.md` + `scripts/check_frontend_e2e.py` 截图/m5c/m6a；注意更新 demo 脚本中旧的 26/2/2 文案为 30/90/90）。
4. 2 篇博客：
   - 审批不够：不可逆操作的未知结果、服务端条件提交与对账（Hero/TOCTOU/reconcile/idempotency）
   - 用 30 条 fixture 评测浏览器 Agent：三层测试、pass^k/pass^3、TOCTOU、注入、Real 验收与 7 条确定性注入/13 条真实模型/10 条确定性披露
5. 6 条简历 bullet（真实数字 + 样本上限 + 诚实口径）；1 页项目速览；架构图/运行图截图；可更新 `docs/eval/m6b` 摘要/签字状态。

### M8：缓冲 + 模拟面试 + Release

- 只修 bug/文档/性能（如 E2E 偶发时序、README/demo 一致性），不加功能；
- 模拟面试 Q&A（安全/可靠/评估/平台/AI-Native）；设计取舍文档（为什么不做拖拽画布/真实站点/多 Agent/MCP/n8n/多租户等）；AI-Native 报告（`docs/ai-native.md` 补齐 Day 1 指标/经验）；
- Release v0.1.0 + tag，主分支绿，README 最新；最终核对合同 §12 1–8 与签字/Actions 记录。

> 新想法先写 `docs/post-mvp.md`；MVP Gate/功能冻结后不改合同范围；`eval/gate.yaml` 阈值修改需 ADR；新增依赖需人类批准；`.env` 绝不读取/打印/写入输出/提交；Real 验收仅人工执行，不进 CI。

## 6. 压缩后恢复阅读清单

1. 本文件 `docs/project-state.md`
2. `docs/handoff/M6b.md`（M6b 实现/真实结果/接口/外部待办）、`docs/eval/m6b-real-summary.md`、`docs/eval/m6b-rag-real-summary.md`、`docs/eval/m6b-mvp-gate-signoff.md`
3. `docs/tasks/M0-M8.md` M7/M8 段、`docs/mvp-contract.md` v0.2（§9.4/§12 验收对照）、`docs/handoff/M6a.md`、`docs/handoff/M5c.md`
4. `docs/demo-90s.md`、`docs/design/m5-ui.md`、`docs/design/eval-protocol.md`、`docs/design/rag.md`
5. `eval/README.md`、`backend/README.md`、`frontend/README.md`、`infra/README.md`、`AGENTS.md`、`README.md`
6. 代码/证据入口：`eval/{schema,loader,checks,runner,report,run_eval,run_rag_eval}.py`、`eval/scenarios/*.yaml`（30 条；7 条 real_scripted）、`eval/gate.yaml`（real.implemented=true、阈值冻结）、`backend/app/eval_summary_snapshot.json`、`tests/eval/test_{scenario_loader,eval_checks_report,mysql_integration}.py`、`tests/backend/test_m5b_eval_summary.py`、`frontend/src/{test/fixtures.ts,__tests__/eval.test.tsx,__tests__/logic.test.ts}`、`scripts/check_frontend_{layout,e2e}.py`、`scripts/check_browser_concurrency.py`、`infra/docker-compose.yml`、`.github/workflows/ci.yml`、本地报告 `data/eval-reports/m6b-real/`、`data/eval-reports/m6b-rag-real/`、`data/eval-reports/m6a-main-ci/`（gitignored）。

> 协作模式：主 Agent 编排/review/合并；每个里程碑派发 subagent 实现并写 `docs/handoff/<M>.md`；主 Agent 独立跑测试后合并并更新本 checkpoint；subagent 继承主会话模型与 variant。`.env` 绝不读取/打印/写入输出/提交；Real 验收由主 Agent 人工执行，不进 CI；不伪造签字/Actions/真实结果。功能冻结后（M6b 之后）只修 bug/文档/性能与呈现。
