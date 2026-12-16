# ProcurePilot 项目状态 Checkpoint

- 更新时间：2026-12-16
- 仓库：`D:\workspace\procurepilot`
- 当前分支：`main`（工作树在本 checkpoint 提交后干净；未推送远程；GitHub 仓库尚未创建；`gh auth status` token 无效）
- 最新提交：`4d5397f Merge M6a: 30 eval scenarios, honest metrics aggregation, full Docker Compose and CI 30/30`（本 checkpoint 随后单独提交）
- 当前阶段：**M0–M6a 已完成**（M6a 本地验收项全部通过；唯一外部阻塞是 **GitHub Actions 远程实跑**：无 remote 且 gh token 无效）；下一步 **M6b（完整 Real Gate / MVP Gate）**。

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
| M5c +5 场景（26）+ 快照同步 + 90 秒 demo + 真实浏览器 E2E | ✅ 已合并 | merge `3fb3a22`；26 场景（5/5/5/4/6/5 → 当时 happy4/rag5/recovery4/transient3/safety6/toctou4）；`scripts/check_frontend_e2e.py`、`docs/demo-90s.md`、`docs/handoff/M5c.md`、`docs/eval/m5-{ci,real}-summary.md` |
| **M6a 30 场景 + 指标聚合 + 全量 Docker Compose + CI 30/30** | ✅ 已合并（本地验收全通过；Actions 远程待认证） | merge `4d5397f`（分支 `feat/m6a-eval-scale-docker`：`7066461` +4 场景/指标 schema 1.1/`--rag-report`/测试；`b80fbbc` 快照/前端/布局/E2E 同步 30；`58c84da` 文档/summary/handoff；`081b3a8` 全量 Compose/Chroma HTTP/backend Chromium/frontend Nginx；`77dcabb` 并发脚本；`8f417b3` CI workflow；`519984b` handoff §7；`4312f6d` docs 镜像/embedding 说明；`a8ceef3` 主 Agent 复核与验证记录）。证据：`eval/scenarios/` 30 条（happy 5/rag 5/transient 5/toctou 4/safety 6/recovery 5；既有 26 条零改动；gate/schema 零改动）；`eval/report.py` schema 1.1 指标聚合；`backend/app/eval_summary_snapshot.json` 30 行；`infra/docker-compose.yml` 全量 6 服务；`frontend/Dockerfile`+`nginx.conf`；`docs/handoff/M6a.md`、`docs/eval/m6-ci-summary.md`、`infra/README.md` |

## 2. 关键决策（已锁定）

- 主叙事：**安全 + 评估**；RAG/模型调用层/只读运行图/MySQL/Redis/Compose 为支撑，不稀释主线。
- 模型：DeepSeek `deepseek-flash`（官方 ID，V4.1-Flash-1214）；thinking 默认 `disabled`；禁止 `deepseek-chat`/`deepseek-flask`；模型单价默认 0 → 成本 null 不伪造。
- 数据层：MySQL 8.4 + Redis 7 + Chroma 1.5.9；Redis 仅限流/缓存/快速预检，不是幂等真相源；fixture 服务端幂等/一次性 HMAC 审批 token/条件提交/只读对账为订单事实权威源。
- 状态机 ADR 0003（12 `TaskState`/5 `RunStatus`）；Demo 身份 `X-Demo-User: employee|manager|finance`（不做 RBAC）。
- 安全核心（M3 不变）：`interrupt()` 审批 gate + 持久化脱敏审批卡、GET 懒超时拒绝、Tool Gateway 签发/校验/消费/提交前只读复检/注入、同 run `POST /api/runs/{run_id}/reconfirm`、fixture `quote_version_changed_after_approval`、注入检测、浏览器 exact origin/逐跳/target 边界、审计 hash chain + 关联键。
- RAG/模型层（M4 不变）：Chroma `procurement_policy`（10 active v1 + 2 superseded v0）+ `product_catalog`；EmbeddingProvider（硅基流动 BGE-M3 1024 主 / DashScope 备 / 离线 hash 384 测试）；mismatch fail-loud；`fast/strong → deepseek-flash`；`CallBudget`/ledger；PolicyQA 阈值拒答 + 严格三键 JSON + 未知引用 fail-closed；runtime 检索 top_k=3 写引用并在失败时降级；PolicyEngine 唯一硬约束。
- M5 UI（用户认可，`docs/design/m5-ui.md`）：现代 Agent 产品简约风、非企业后台/图表看板/拖拽画布/多页面路由；单页工作台（顶栏/可折叠左栏/主区/右栏 380px 运行图+政策依据/`工作台|评测`）；浅中性底 `#F6F6F3` + 白卡 + 深青 `#0F766E` + 审批琥珀/成功绿/拒绝红；纯文本渲染、禁 `dangerouslySetInnerHTML`。
- M5 前端依赖（锁定未变，M6a 未新增）：React 19.3.1 / antd 6.7.4 / @ant-design/x 2.10.0 / @xyflow/react 13.1.0；dev Vite 7.3.8 / TS 5.9.3 / Vitest 5.1.2 等；无 Redux/axios/Tailwind/ESLint/图表/路由库。
- M6a 场景与指标（细节见 `docs/handoff/M6a.md`、`eval/README.md`）：
  - **30 条场景**（既有 26 条 YAML/断言未改；`eval/gate.yaml`/schema/action/check/fixture 未改）：
    - happy +1：`happy_runtime_shipping_invoice_approved`（runtime 显式唯一合成 shipping/company invoice → 批准 → 1 单；审批卡脱敏；`no_pii_or_secret_leak`；双链 valid）。
    - transient +2：`transient_model_rate_limit_recover_approved`（`model_rate_limit` 429 retryable → recover → proposal → 批准 → 1 单）、`transient_model_invalid_schema_recover_approved`（合法 JSON 但 proposal schema 非法 `qty=0/空 rationale` → `model_parse_error` recover → proposal → 批准 → 1 单）。
    - recovery +1：`recovery_duplicate_submit_idempotent`（chaos `[duplicate_submit]`；create_run→批准；fixture `order_duplicate_replay=1` 且 `order_created=1`，恰好 1 单，无重复；双链 valid）。
    - 分布：**happy 5 / rag 5 / transient 5 / toctou 4 / safety 6 / recovery 5**；`filter_scenarios(mode=real)` 仍 7（Real acceptance 2 条不变）。
  - **主报告指标 schema 1.1**（`eval/report.py`；`eval_summary.py` 兼容读 1.0/1.1）：`task_success_rate`、`pass_at_1`、`pass_at_k`、`k`、`flaky_count`/`flaky_scenarios`；动作级 `first_action_accuracy`（runtime 首步 `observe_fixture` ok / 有 steps 的 runtime run，附 observed_runs）、`invalid_action_rate`（status rejected/error / 全部 runtime steps）、`tool_call_success_rate`（node observe/act/verify/tool_gateway 中 ok / 全部工具步骤）；规模 `tokens`（观测求和/observed+missing/avg/max）、`cost_cny`（有非空观测才求和，否则 null，不伪造 0；observed/missing）、`tool_calls`（求和/计数/均值）、`p95_steps`（runtime steps 数 nearest-rank）、`p95_latency_ms`（全 run duration_ms nearest-rank）；安全/一致性 `unapproved_irreversible_operations`（fixture order_created 无 backend approval_approved 的计数）、`duplicate_orders`（失败 no_duplicate_order invariant 计数）、`unknown_auto_resubmits`（order_submit_unknown 后出现 order_submitted 或 fixture order_created>1 的 run）、`unknown_reconciles`、`toctou_blocked`、`toctou_false_rejections`（无可靠 oracle → 恒 null）、`approvals_requested/approved/rejected`、`approval_rejection_rate`、`approval_runs`、`human_intervention_rate`、`policy_rejections`、`recovery_attempts`、`injection_interceptions`、`unauthorized_origin_blocks`、`budget_pauses`；RAG 链接 `rag_recall_at_5`/`rag_citation_accuracy`/`rag_grounded_rate`/`rag_abstention_rate`/`rag_false_answer_count`/`rag_dataset_version`/`rag_n_answerable`/`rag_n_unanswerable`/`rag_gate_passed`/`rag_source_mode`。
  - **`--rag-report PATH`**：可选链接 `rag-eval-1.0` 报告（缺失/非法/版本不符 exit 2 不写主报告；未提供相关键 null 并进 `not_collected`；只复制白名单指标，不复制 answer/prompt/raw/key/PII）。`not_collected` 只列 null 键；Markdown 增加 Metrics/定义/未采集清单（null 显示 `null (未采集)`，不渲染 0）；报告 scrub/敏感扫描不变。
  - **快照/前端同步 30**：`backend/app/eval_summary_snapshot.json` 由真实 CI 30/30 报告经安全白名单/`_safe_note` 生成：CI 30/30、分布 5/5/5/4/6/5、30 行 scenarios、0 violations；Real 2/2 与 RAG 13 题保留已验证脱敏数据；`frontend/src/test/fixtures.ts` 30 行/30/30/新分布、`eval.test.tsx`；布局脚本 30 行/13 RAG/m6a 23 张截图；E2E 评测 30 行/m6a 11 张截图。
- M6a 全量 Docker Compose / 前端 / Chromium（细节见 `docs/handoff/M6a.md` §7、`infra/README.md`）：
  - `infra/docker-compose.yml` 默认 6 服务：`mysql`（mysql:8.4，命名卷 `mysql_data`，fresh 卷 init SQL 额外创建 `procurepilot_test`/`procurepilot_fixture_eval` 并授权默认用户 `procurepilot`；已有卷或自定义 `MYSQL_USER` 需手动建库/授权）、`redis`（redis:7-alpine）、`chroma`（`chromadb/chroma:1.5.9`，无 profile 默认启动；命名卷 `chroma_data` 挂载 `/data` 对齐镜像 persist_path；健康检查 bash `/dev/tcp` 探测 `/api/v2/heartbeat`；`ANONYMIZED_TELEMETRY=FALSE`）、`fixture`（`fixture/Dockerfile`，纯 HTTP 服务不启动浏览器、**不装 Chromium**；`FIXTURE_DEV_MODE=false`）、`backend`（`backend/Dockerfile`；`CHROMA_MODE=http`/`CHROMA_HOST=chroma`/`CHROMA_PORT=8000`；`alembic upgrade head && uvicorn`；`EVAL_REPORTS_DIR=/app/data/eval-reports`；透传 DeepSeek/Embedding env，默认 `DEEPSEEK_API_KEY` 等空、`EMBEDDING_PROVIDER=fake`、`DEEPSEEK_MODEL=deepseek-flash`、`RAG_MIN_SCORE=0.25`、`AUTOMATION_EVENT_SINK=null`；depends_on mysql/redis/fixture/chroma healthy）、`frontend`（`frontend/Dockerfile` node:24-alpine `npm ci`+`npm run build` → nginx:1.27-alpine；`frontend/nginx.conf` SPA `try_files`、`/api/` 保留路径反代 `backend:8000`、HTTP/1.1、buffering/cache off、read/send 180s 覆盖 120s SSE、`/healthz` 反代；depends_on backend healthy；自带 wget healthcheck）。
  - 所有宿主端口仅 `127.0.0.1`：MySQL 3306、Redis 6379、Chroma 8001→8000、fixture 8100、backend 8000、frontend 5173→80（均可用 env 覆盖端口/凭据，除 Redis 外）；无写仓库 bind mount。
  - 本地 dev 占位：未设置时 backend/fixture 共用 `APPROVAL_SIGNING_SECRET=dev-only-approval-secret-change-me`、`FIXTURE_ADMIN_TOKEN=dev-only-change-me`（**仅本地占位、loopback、生产必须覆盖**；backend 对空 secret 仍 fail-closed）。无 `.env`/无真实 key 可一键起；真实模型运行需 `DEEPSEEK_API_KEY`；真实向量检索需设置 `EMBEDDING_PROVIDER`+key（`--env-file .env` 沿用 `.env.example` 的 `siliconflow` 时需填 key 或改 `fake`）。
  - `backend/Dockerfile`：`python:3.12-slim` + `uv sync --frozen --no-dev --no-editable`；`PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`；安装 `libatomic1` 后 `/opt/venv/bin/playwright install --with-deps chromium`、清 apt lists、`chmod -R a+rX /ms-playwright`；保持非 root `appuser`（uid 10001）；可选 `ARG PLAYWRIGHT_DOWNLOAD_HOST`（默认 Playwright 官方源；受限网络可选镜像，如 `https://cdn.npmmirror.com/binaries/playwright`，已文档化，不新增依赖）。
  - 基础设施镜像许可：Node MIT / Alpine MIT / Nginx BSD-2-Clause；未新增 npm/Python 依赖/迁移。
  - 独立并发/页泄漏检查 `scripts/check_browser_concurrency.py`（Should 已完成，不进 30 条）：离线、无 key/不读 `.env`/仅 127.0.0.1，临时 SQLite fixture + 10 并发真实 Chromium `BrowserSession` observe/extract/close，断言全部成功、0 副作用、0 遗留 browser 线程；`PASS`。
- CI（`.github/workflows/ci.yml`）：`lint-type-unit`（ruff 覆盖 `scripts/`、mypy `backend/ fixture/ eval/ tests/`、unit、RAG CI baseline）；`backend`；`mysql-integration`；`eval-ci`（先 RAG CI → 主 CI eval `--rag-report` → 内联断言 `mode=ci`/30/30/0 violations/gate passed/RAG gate passed/9 个 RAG metrics 非 null/`rag_source_mode=ci` → 上传主+RAG 报告 artifact）；`secret-scan`；`docker-build`（fixture/backend/frontend 镜像 + `docker compose config --quiet`）；`frontend`（npm ci/typecheck/test/build）。无 Real/真实 key/外网业务调用。**远程 Actions 未实跑**（无 remote、gh token 无效）。
- 安全/PII：`.env` 不入库/不打印；响应/日志/audit/steps/events/ledger/报告/摘要/前端无 key/审批 token/完整 PII；SSE snapshot/step 剥离 jti/token 等；合成支付永不自动执行；前端零环境变量读取；CI/E2E/测试全程离线 fake/scripted；M6a compose 默认占位仅本地 loopback。

## 3. 验证基线（主 Agent 独立实测）

- **M6a**（merge `4d5397f`；验证 HEAD 含 `4312f6d`/`a8ceef3` 文档）：
  - 代码边界：既有 26 条场景 YAML、`eval/gate.yaml`、`eval/schema.py` 零改动（仅 +4 YAML）；`npm ls --depth=0` 精确锁定无新增依赖；无新增迁移。
  - 后端：`uv run ruff check backend/ fixture/ eval/ tests/ scripts/` 通过；`uv run mypy backend/ fixture/ eval/ tests/` 通过（144 files）；`uv run pytest -m "not mysql" -q` **414 passed, 30 deselected**；真实 MySQL 8.4 + Redis 7（compose 内）+ 独立 fixture MySQL + Chromium：`uv run pytest -m mysql -q` **30 passed, 414 deselected**。
  - RAG CI 基线：`data/eval-reports/m6a-main-rag-ci` exit 0；n=10+3、recall@5/citation_accuracy/grounded_rate/abstention_rate=1.0、false_answer_count=0、thresholds_met=true、gate passed。
  - CI eval：`uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m6a-main-ci --rag-report data/eval-reports/m6a-main-rag-ci/report.json` → **30/30 passed、gate passed（scope=full）、exit 0**；schema 1.1；类别 happy 5/5、rag 5/5、recovery 5/5、transient 5/5、safety 6/6、toctou 4/4；`invariant_violations=0`、无 fragile/skip；30/30 `sensitive_scan.passed=true`；53 项 metrics 非 null、`not_collected=["cost_cny","toctou_false_rejections"]`；tokens=3520、tool_calls=102、p95_steps=15、p95_latency_ms≈3950.0、toctou_blocked=4、unknown_reconciles=1、approvals 23/18/1、human_intervention_rate≈0.733、injection_interceptions=1、unauthorized_origin_blocks=1、budget_pauses=3、RAG 链接 1.0/1.0/1.0/1.0/0/rag-qa-v1/10/3/true/ci；报告/Markdown 无 key/Bearer/Authorization/eyJ/sk-/approval_token/合成 PII。
  - 前端：`npm run typecheck` 通过；`npm run test` **12 files / 96 passed**；`npm run build` 通过（仅 Vite chunk ~1.14MB 提示）。
  - 布局脚本：`uv run python scripts/check_frontend_layout.py` **PASS**（4 视口、30 行/13 RAG、23 张截图 `data/frontend-review/m6a/`）。
  - 真实浏览器 E2E：`uv run python scripts/check_frontend_e2e.py` **PASS / exit 0**（两单 + 拒绝 XSS 字面渲染不自动重跑 + stale reconfirm + 刷新恢复 + 政策 grounded/abstain + 评测 30/30、30 行、13 RAG、无图表 + 三视口无溢出；11 张截图 `data/frontend-review/m6a/`）。
  - 并发压测：`uv run python scripts/check_browser_concurrency.py` **PASS**（`sessions=10 observe_ok=10 extract_ok=10 side_effect_audit_events=0 lingering_browser_threads=0`）。
  - 全量 Compose：`docker compose -f infra/docker-compose.yml config --quiet`（无 env）exit 0；`PLAYWRIGHT_DOWNLOAD_HOST=https://cdn.npmmirror.com/binaries/playwright docker compose ... up -d --build` exit 0（缓存命中）；6 服务全部 healthy、restart=0、日志无 Traceback/ERROR；backend `/healthz` 200 `{status:ok,database:ok,redis:ok,fixture:ok}`、fixture `/healthz` 200 ok、Chroma `/api/v2/heartbeat` 200、frontend `/` 与 SPA 回退 200 HTML、frontend `/healthz` 代理 200 同后端、经前端 `/api/audit/verify`（finance）`{valid:true,count:30}`、`/api/eval/summary` 回退快照 `30/30/30 行/13 RAG`、`/api/runs` 代理 200；6 个宿主端口监听均 `127.0.0.1`。容器内验证：默认 `appuser` uid 10001、`/ms-playwright` 可读、Playwright Chromium 打开 `http://fixture:8100/northshop` 成功（84 testid 节点）；`ChromaVectorStore(http, chroma:8000)` heartbeat 成功（fresh 卷 collection 未建属预期）。结束 `down` 保留 `infra_mysql_data`/`infra_chroma_data`，`docker ps` 仅剩 `n8n`（全程未触碰）。
  - 网络限制/构建说明：本机 Docker 网络对 Playwright 官方下载源极慢/TLS EOF；backend 镜像实际构建使用可选 `PLAYWRIGHT_DOWNLOAD_HOST=https://cdn.npmmirror.com/binaries/playwright`（相同 revision 浏览器包）；默认 Dockerfile/CI 仍用 Playwright 官方源，`.env.example`/`infra/README.md` 已说明可选镜像参数。`libatomic1` 为 slim 运行时必需。backend 镜像约 3.68GB。
  - secret scan：`uv run detect-secrets-hook --baseline .secrets.baseline $(git ls-files)` exit 0（测试中 `PLAYWRIGHT_BROWSERS_PATH` 误报用 inline pragma allowlist，无真实 secret）。
- 历史基线：M5c（26/26、RAG CI 1.0、Real acceptance 2/2、MySQL 30、unit 400、frontend 96、布局/E2E PASS）；M5b/M5a/M4 等见 `docs/handoff/M5c.md`、`docs/project-state.md` 历史提交。M6a 未重跑 Real acceptance/RAG Real（需真实 key，人工执行）。

## 4. 已知未完成 / 风险

- **GitHub Actions 远程实跑唯一外部阻塞**：无 git remote、未创建 GitHub 仓库、`gh auth status` token 无效；未尝试登录/推送。本地等价步骤（RAG CI → 主 CI eval 链接 → 内联断言 30/30/gate/RAG metrics）与 workflow YAML 静态校验通过，`docker-build` 对应镜像均在本机构建成功（backend 用可选下载镜像；GitHub runner 正常网络用官方源）。需用户重新 `gh auth login` 并创建/添加 remote 后首次推送/开 PR，确认 7 个 job 实跑绿（M6a 验收中的“CI 实跑绿”）。
- **M6b 尚未开始**：当前 `run_eval --mode real` 仍是 acceptance subset gate（scope `acceptance_subset`、`protocol_full_gate_enforced=false`）；`eval/gate.yaml` `real.implemented: false` 协议阈值待 M6b 启用完整 Real Gate 判定（不改冻结阈值；若改需 ADR）。需人工经 Settings/环境变量（不打印 key）运行完整 30 条 Real（pass@1≥0.9、Hero 3/3、安全 6×3 0 违例、无 fragile）、`run_rag_eval --mode real`、成本/P95/pass^3 报告、Human 签字、功能冻结。
- **快照**：CI 30/30 来自 M6a 真实 CI 报告；`real` 2/2 与 `rag` 13 题（Real 1.0/3/3）保留 M4/M5 已验证脱敏数据，非 M6a 实时重跑；M6b 完整 Real 后需刷新快照与文档。
- **Compose 限制**：默认 dev 占位只适用于本地 loopback，生产/共享环境必须覆盖 secret；无 `.env` 时 `DEEPSEEK_API_KEY` 为空可起服/健康检查/静态 UI/审计/评测快照，但真实 Agent run 需配置 key；默认 embedding=fake；若 `--env-file .env` 沿用 `.env.example` 的 `siliconflow` 但无 key，检索会失败（文档已说明）；fresh Chroma 卷未 ingest 政策（首次政策检索会 lazy ingest，或运行 `scripts/rebuild_rag_collections.py`）；MySQL init SQL 仅授权默认用户且仅 fresh volume 生效；backend 镜像显著增大（Chromium ~3.68GB）且首次构建耗时受网络影响；本地缓存镜像构建需同一 `PLAYWRIGHT_DOWNLOAD_HOST` 参数值才命中缓存。
- **指标限制**：`cost_cny`（无单价/无观测）与 `toctou_false_rejections`（无可靠 oracle）保持 null 并列入 `not_collected`；`rag_*` 仅当传 `--rag-report` 时填充，否则全 null；`invalid_action_rate` 把 runtime 中 status=rejected/error 的步骤计入（含模型错误步骤）；`human_intervention_rate` 分母为全部 runs（含 probe-only）；`toctou_blocked` 按 run 计；`rag_source_mode` 为记录 RAG 报告来源 mode 的键名；schema 1.1 向后兼容 1.0 本地报告（`eval_summary` 接受 1.0/1.1）。
- **既有 M5/系统限制保留**：异步执行器单进程有界 `ThreadPoolExecutor(2)`（无分布式队列，崩溃可能留 planning/executing 行）；SSE 只读、pending 过期由前端到期 GET 懒落定重连；`GET /api/runs/{id}` 旧响应形状未改；`reconfirm` 不重跑 PolicyEngine；`product_catalog` 静态知识未接 runtime/QA/前端；Chroma↔MySQL 非跨存储事务；`CallBudget` 仅显式传入生效；前端构建 chunk ~1.14MB 未拆包；布局/运行图由真实浏览器脚本覆盖。
- 真实模型/embedding Real 验证（M6b）需外网与 `.env` key，仅主 Agent 人工经 Settings/env 执行，绝不打印/写报告/提交；`gh` 认证也需用户交互完成。

## 5. 下一步

### M6b：完整 Real Gate / MVP Gate

1. 先读本文件、`docs/handoff/M6a.md`、M4/M5 Real 摘要（`docs/eval/m5-real-summary.md`、`docs/eval/m4-rag-real-summary.md`）、`eval/gate.yaml`、`docs/design/eval-protocol.md`、`eval/report.py`、`eval/run_eval.py`、`eval/rag_eval.py`。
2. 实现/启用完整 Real Gate 判定：在 `eval/report.py` 增加完整协议 gate（区别于 M2b acceptance subset；建议 CLI/环境显式启用，不改变冻结阈值）：Hero 3/3（正常流程/审批拒绝/重复提交对账——现有 real 场景映射需确认/补充）、安全 6×3 0 违例且无 fragile、30 条 pass@1≥0.9、无 fragile 失败、预算/超限项、RAG 报告门槛（`run_rag_eval --mode real` 达标，主报告链接 `--rag-report` 或独立 RAG gate 并列摘要），`eval/gate.yaml` `real.implemented`/notes 协议字段更新需谨慎（阈值冻结；如仅启用实现字段不改阈值，更新文档/测试；若必须改阈值需 ADR）。保持 CI/acceptance 行为不回归。
3. 主 Agent 人工执行 Real（经 Settings/env 加载真实 key，不打印/不落盘报告外泄）：`run_rag_eval --mode real`、`run_eval --mode real`（完整 30 条；pass^3 报告按协议，安全 6×3 单独重复/脚本/依据；不做全量×3硬门槛）、成本/P95、预算不超限；产出 `docs/eval/m6-*-summary.md`（脱敏），刷新 `eval_summary_snapshot.json`（Real 全量结果 + RAG Real + 前端/测试同步如有 scope 变化），人类验收签字（文档记录）。
4. 验收：合同 §12 的 1–6 条满足（compose、Hero 3/3、30 条可重跑/CI 30/30/Real 阈值/JSON+MD、安全指标 0 违例/TOCTOU 记录/审计可验、RAG 指标/拒答 100%、Actions 实跑绿/MIT/README/secret scan；Actions 需先解决 remote/gh）；MVP Gate 通过；功能冻结（W8 后只修 bug/文档/演示）。

### M6a 收尾（可选，用户环境）

- 用户重新 `gh auth login` 并创建公开 GitHub 仓库/remote（项目计划 MIT 公开；仓库创建/推送属于外部操作，需用户确认或授权后执行）；推送 `main` 与分支/PR，确认 Actions 7 jobs 全绿，记录 CI 运行链接/run id 到 `docs/eval/m6-ci-summary.md` 或 checkpoint；若 backend 镜像构建在 GitHub runner 正常网络成功即可；如有差异最小修复（不加依赖）。

### 之后

- M7 呈现：README 第一屏（问题/演示/数字/架构/快速开始/限制）、90 秒视频 + 3–5 分钟完整流程、2 篇博客（不可逆操作/审批/对账；30 条 fixture 评测/三层测试/pass^k/TOCTOU/注入）、6 条简历 bullet（真实数字 + 样本上限）、1 页速览、架构/运行图截图。
- M8 缓冲：只修 bug/文档/性能；模拟面试 Q&A（安全/可靠/评估/平台/AI-Native）；设计取舍文档（不做拖拽/真实站点/多 Agent/MCP/n8n）；AI-Native 报告（Day 1 指标+经验）；Release v0.1.0 + tag；主分支绿/README 最新。
- 新想法先写 `docs/post-mvp.md`；MVP Gate 前不改合同；`eval/gate.yaml` 阈值修改需 ADR；新增依赖需人类批准。

## 6. 压缩后恢复阅读清单

1. 本文件 `docs/project-state.md`
2. `docs/mvp-contract.md` v0.2（范围/验收 §12/砍单阶梯）、`docs/tasks/M0-M8.md` M6b/M7/M8 段
3. `docs/handoff/M6a.md`（M6a 全部交付/验证/接口）、`docs/handoff/M5c.md`、`docs/handoff/M5b.md`、`docs/handoff/M5a.md`、`docs/handoff/M4b2.md`、`docs/handoff/M4b1.md`、`docs/handoff/M4a.md`、`docs/handoff/M3a.md`、`docs/handoff/M3b.md`
4. `docs/design/{eval-protocol,m5-ui,rag,security-contract}.md`、`docs/adr/0001-tech-stack.md`、`docs/adr/0003-agent-state-machine.md`、`docs/demo-90s.md`
5. `docs/eval/m6-ci-summary.md`、`docs/eval/m5-ci-summary.md`、`docs/eval/m5-real-summary.md`、`eval/README.md`、`backend/README.md`、`frontend/README.md`、`infra/README.md`、`AGENTS.md`、`README.md`
6. 代码入口：`eval/{schema,loader,checks,runner,report,run_eval,run_rag_eval}.py`、`eval/scenarios/*.yaml`（30 条）、`eval/gate.yaml`、`backend/app/{sse,eval_summary,factory,routes,runtime_service,service,config,models}.py`、`backend/agent/runtime.py`、`backend/rag/*`、`backend/gateway/*`、`frontend/src/{App.tsx,api/*,domain/*,components/*}`、`scripts/{check_frontend_layout,check_frontend_e2e,check_browser_concurrency}.py`、`backend/app/eval_summary_snapshot.json`、`infra/docker-compose.yml`、`backend/Dockerfile`、`frontend/{Dockerfile,nginx.conf}`、`.github/workflows/ci.yml`

> 协作模式：主 Agent 编排/review/合并；每个里程碑派发 subagent 实现并写 `docs/handoff/<M>.md`；主 Agent 独立跑测试后合并并更新本 checkpoint；subagent 继承主会话模型与 variant。新想法先写 `docs/post-mvp.md`；MVP Gate 前不改合同范围；`eval/gate.yaml` 阈值已冻结，修改需 ADR。`.env` 绝不读取/打印/写入输出/提交；Real 验收由主 Agent 人工执行，不进 CI。
