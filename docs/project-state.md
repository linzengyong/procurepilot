# ProcurePilot 项目状态 Checkpoint

- 更新时间：2026-12-16
- 仓库：`D:\workspace\procurepilot`
- 当前分支：`main`（工作树干净；未推送远程；GitHub 仓库尚未创建）
- 最新提交：`0462b63 Merge M5a: React/Vite/TS frontend shell, design tokens, preview cards, read-only run graph and eval view`（本 checkpoint 随后单独提交）
- 当前阶段：**M0 + M1（M1a/M1b1/M1b2）+ M2（M2a/M2b）+ M3（M3a/M3b）+ M4（M4a/M4b1/M4b2）+ M5a（前端框架 + 设计 token + 样式骨架，界面预览）全部完成**；下一步 **M5b（真实链路：后端异步启动 + SSE + 评测摘要 + 前端真实接入）**，待用户 review M5a 观感/确认后启动。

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
| M5a 前端框架 + 设计 token + 样式骨架（预览） | ✅ 已合并 | merge `0462b63`（分支 `feat/m5a-frontend-shell`：`65e3a9a` 工程/依赖、`274aa2a` token/主题/预览数据、`6ca4d95` shell/卡片/右栏/评测视图、`e618eb3` 测试/布局脚本/CI、`793716f` 文档/handoff、`2e7a2fd` 主 Agent 复核）；`frontend/`（React 19.3.1 + Vite 7.3.8 + TS 5.9.3 strict + antd 6.7.4 + @ant-design/x 2.10.0 + @xyflow/react 13.1.0，精确锁定 + `package-lock.json`）；设计 token/主题、单页工作台、审批卡 5 态+角色权限、只读 React Flow 运行图（回放+列表降级）、政策引用+问政策预览、评测只读表格预览；9 files / 48 tests；`scripts/check_frontend_layout.py`（Chromium 1440/1280/1024/768 无页面级横向滚动 + 16 张本地截图）；CI `frontend` job；`frontend/README.md`、`docs/handoff/M5a.md` |

## 2. 关键决策（已锁定）

- 主叙事：**安全 + 评估**；RAG/模型调用层/只读运行图/MySQL/Redis 为支撑，不稀释主线。
- 模型：DeepSeek `deepseek-flash`（官方 ID，V4.1-Flash-1214）；thinking 默认 `disabled`；禁止 `deepseek-chat`/`deepseek-flask`；模型单价默认 0 → `estimated_cost_cny=null`（不伪造）。
- 数据层：MySQL 8.4 + Redis 7 + Chroma；Redis 仅限流/缓存/快速预检，不是幂等真相源；Chroma 元数据（`documents`/`chunks`）在 MySQL。
- 安全契约：fixture 服务端原子幂等 + 一次性 HMAC 审批 token + 条件提交 + 只读对账；fixture 审计为订单事实权威源；状态机 ADR 0003（12 TaskState/5 RunStatus，`executing/reconciling → awaiting_user_confirmation` 仅 `quote_revalidation_failed=True`）。
- Runtime（M2/M3 不变）：`observe→plan→validate→act→verify→recover→finish→approval_gate`；`interrupt()` 审批 gate + 安全审批卡；approve/reject/超时用 `Command(resume=...)` 幂等恢复；reconfirm 自循环重新挂起新卡；官方 `PyMySQLSaver`；预算安全点 `paused_budget` + resume 新窗口/新 BrowserContext；`resume_pending` 崩溃安全重试。
- M3 安全核心（不变）：审批卡脱敏无 token/PII；GET 懒超时拒绝并恢复 graph；Tool Gateway 签发/校验/消费 + 提交前只读复检 + fixture 注入；`POST /api/runs/{run_id}/reconfirm`；注入检测安全信号；浏览器 exact origin 逐跳/子资源/popup/download/new tab/协议/stale ref 阻断；审计 hash chain + 关联键 `approval_id/idempotency_key/quote_version/payload_hash/jti`。
- M4 依赖：仅新增 `chromadb==1.5.9`（Apache-2.0）；**无 embedding SDK/其他新依赖**。M4 配置（`Settings`）：`embedding_provider` 默认 `fake`（`.env.example` 为 `siliconflow`）；`siliconflow_*`（`BAAI/bge-m3`）、`dashscope_*`（`text-embedding-v4`）key `repr=False`；`chroma_mode=persistent|http`、`rag_min_score=0.25`。本地 `.env` 有真实 DeepSeek 与硅基流动 embedding key（不读取/打印/提交）。
- M4 RAG/QA/评测（M4a/M4b1/M4b2，摘要）：
  - EmbeddingProvider（BGE-M3 主/DashScope 备/hash fake 仅测试；批量+LRU 缓存）；Chroma `procurement_policy`（10 active v1 + 2 superseded v0；v0 默认绝不返回）+ 静态 `product_catalog`（16 SKU 无价格/库存）；metadata 校验 mismatch fail-loud；迁移 `0003_rag_metadata`；重建/探针脚本。
  - `backend/gateway/`：`fast→deepseek-flash/disabled`、`strong→enabled`；只读有限重试；per-run `CallBudget` 显式传入时生效、成本未知 fail-closed；ledger `llm_usage_ledger` + 迁移 `0004_usage_ledger`（安全字段，无 prompt/response/raw error/key）。`PolicyQAService`：lazy 入库、阈值先拒答（`no_relevant_policy`）、严格三键 JSON、未知引用整条 fail-closed；`POST /api/rag/policy/query`。Runtime plan 内检索 top_k=3 注入 `policy_reference` + `policy_citations`（不新增 graph 节点）、写 `policy_retrieved` 审计/step、RAG 失败降级不阻塞、gateway `max_attempts=1`；PolicyEngine 仍是唯一硬约束。
  - **21 条场景**：happy 2 / rag 5 / recovery 3 / transient 1 / safety 6 / toctou 4；RAG QA 数据集 `eval/rag/qa_dataset_v1.json`（10 answerable 覆盖全部 active v1 + 3 out_of_scope）；`python -m eval.run_rag_eval --mode ci|real`（CI 离线 hash+extractive；Real BGE-M3+DeepSeek via gateway fast；冻结 `gate.real.rag`、`scope=rag_baseline`）；CI 离线 RAG 步骤。真实 MySQL/Redis/fixture/Chromium CI 21/21、RAG 基线 CI 与 Real 均达冻结阈值（Real abstention 3/3 `model_abstained`，citation_accuracy 10/10~10/11 波动）、Real acceptance 2/2；主报告 `metrics` 仍全 null（M6 聚合）。
- M5 UI 方向（用户 2026-12-16 认可，`docs/design/m5-ui.md`）：现代 Agent 产品气质、简约可信，不做企业后台/图表看板/拖拽画布/多页面路由；第一眼 3 秒看懂“Agent 在做什么 / 是否需要我决定 / 结果与依据”。单页工作台：顶栏（品牌/政策 v1/角色切换/工作台|评测/状态）+ 可折叠左栏 + 主区（空状态/任务流/推荐卡+政策 chip/琥珀审批卡/结果卡/composer）+ 右栏 380px（运行图默认/政策依据）+ 评测只读表格。视觉：浅中性底 `#F6F6F3` + 白卡 + 墨字，主色深青 `#0F766E` + 审批琥珀/成功绿/拒绝红；1px 边框、8/10/12px 圆角、轻阴影、系统字体、150–200ms 微动效；纯文本渲染、禁 `dangerouslySetInnerHTML`。
- M5 敏捷拆分（用户确认“先框架/样式、后真实链路；后续新需求/新样式视工作量再改”）：M5a 已完成（样式骨架 + 静态预览，不宣称功能完成）；M5b 真实链路接入；M5c 完善与验收。
- M5a 实现决策：
  - 前端依赖仅合同栈精确锁定（运行时 `react/react-dom 19.3.1`、`antd 6.7.4`、`@ant-design/x 2.10.0`、`@xyflow/react 13.1.0`；开发 `vite 7.3.8`、`@vitejs/plugin-react 5.2.0`、`typescript 5.9.3`、`@types/react 19.3.4`、`@types/react-dom 19.3.0`、`@types/node 24.19.5`、`vitest 5.1.2`、`jsdom 31.3.0`、`@testing-library/react 16.3.3`、`@testing-library/dom 10.4.2`、`@testing-library/jest-dom 8.0.0`）；无 Redux/axios/Tailwind/ESLint/Prettier/图表库/路由库；`@ant-design/icons` 6.3.4 为 antd 传递依赖（lock 锁定，README 说明）。
  - CSS 变量单一真相源 `src/styles/tokens.css` + `global.css` + `src/theme.ts`（ConfigProvider zhCN + AntdApp）；组件用 CSS Modules。
  - 预览数据与本地问政策规则集中在 `src/preview/index.ts`（命名 `PREVIEW_*`；静态合成、与 M3/M4 已验证字段/数字一致；`sha256:` 地址哈希对齐后端 redaction）；`src/` 非测试源码零网络调用（source guard 强制无 `fetch/XMLHttpRequest/EventSource`、无 `dangerouslySetInnerHTML/innerHTML/outerHTML/document.write/eval/new Function`、无外链 http(s) 资源、依赖精确版本锁定）。
  - 角色纯函数 `src/domain/roles.ts` 与后端一致：`employee` 发起采购（composer/新建）与 `stale` 重新确认；`manager` 批准/拒绝；`finance` 只读；不符角色按钮禁用并给中文提示；默认角色 `employee`。预览操作只改本地 state、不持久化。
  - 运行图 `@xyflow/react` 完全只读（`nodesDraggable/nodesConnectable=false`、pan/zoom/delete/selection 关闭），固定 8 节点 + `Recover` 旁路，自定义简洁节点；点击节点详情、回放（上一步/播放暂停/下一步/重置）、有序列表降级 + ErrorBoundary fallback；窄屏右栏覆盖抽屉、`<980` 左栏 rail。
  - 单页视图切换（非路由）：`工作台 | 评测`；`评测` 隐藏左右栏，全宽居中断言只读摘要+两张语义表格（示例快照诚实标注，无 canvas/svg 图表）。
  - CI 新增 `frontend` job（Node 24、npm cache lock、npm ci/typecheck/test/build），既有 job 未改；`scripts/check_frontend_layout.py` 本地/主 Agent 复核用（Python Playwright，不纳入 pytest）。
- 安全/PII：`.env` 不入库/不打印；响应/日志/audit/steps/events/ledger/报告/摘要/前端预览无 key/审批 token/完整 PII；合成支付永不自动执行；前端不读取环境变量。

## 3. 验证基线（主 Agent 独立实测）

- M5a（HEAD `793716f`，合并 `0462b63` 无冲突；仅追加 handoff 文档 + checkpoint）：
  - `cd frontend && npm run typecheck`：通过；`npm run test`：**9 files / 48 passed**（jsdom；shell、角色/审批、审批卡 5 态、运行图回放/列表/只读、政策引用+问政策、评测表、XSS 字面渲染、source guard）；`npm run build`：通过（仅 Vite chunk ~1.1MB 体积提示）
  - `npm ls --depth=0` 与 `package.json`/`package-lock.json` 精确版本一致，无表外直接依赖
  - `uv run python scripts/check_frontend_layout.py`：**PASS / exit 0**；1440×900/1280×800/1024×768/768×1024 空状态/待审批/报价变更/已通过/政策引用/问政策/评测视图均无页面级横向滚动；仅 3 个本地静态请求、无 `/api/` 或外域请求；16 张脱敏截图在 `data/frontend-review/m5a/`（gitignored；主 Agent 已查看全部关键截图）
  - `uv run ruff check backend/ fixture/ eval/ tests/ scripts/`：通过；`uv run pytest -m "not mysql" -q`：**377 passed, 29 deselected**（无回归）；`uv run detect-secrets-hook --baseline .secrets.baseline $(git ls-files)`：exit 0
  - CI 配置 YAML 解析通过，新增 `frontend` job；未改既有 CI job、后端/评测/fixture/合同/ADR/设计文档
- M4（主 Agent 独立实测，HEAD `b43b405`）：ruff 通过；mypy 138 files 通过；unit **377 passed, 29 deselected**；真实 MySQL 29 passed；CI eval **21/21、gate passed、exit 0**（类别全过、21/21 `sensitive_scan`）；RAG CI 基线 exit 0（recall@5/citation/grounded/abstention 全 1.0、tokens 2080）；RAG Real 基线 exit 0（BGE-M3 1024 + DeepSeek fast；abstention 3/3 `model_abstained`、tokens 12381，另一次 citation 10/11、tokens 12416）；Real acceptance **2/2、gate passed、exit 0**（happy 3891 tokens/6 tools/9 ckpt/1 session，resume 7785 tokens/10 tools/14 ckpt/2 sessions；真实 BGE-M3 引用含 `policy-v1-budget-cap#chunk-0` v1）；secret scan / compose config exit 0。
- 未运行：GitHub Actions 远程流水线（仓库未推送）；30 条/完整 Real Gate/pass^k（M6b）；Chroma HTTP/compose 容器与容器内 runtime Chromium（M6a）；M5b/M5c 真实前端链路。

## 4. 已知未完成 / 风险

- **M5 尚未全部完成**：M5a 只是**界面预览/样式骨架**（静态数据、本地状态、无网络、未接后端）；M5b 需补后端异步启动入口、SSE 事件流与 `GET /api/eval/summary` 并接入真实链路；M5c 接评测真实数据、+5 场景到 26、90 秒 demo、XSS/审批/布局 review。M5a 观感等待项目所有者 review，可能按反馈调样式（用户已确认敏捷修改）。
- M5a 已知小项：Vite 构建 JS chunk ~1.1MB（antd/@ant-design/x/@xyflow 合并；仅提示未拆包，M5c 可按需动态导入/分包）；运行图 jsdom 无布局尺寸（真实浏览器由 Playwright 布局脚本/截图验证）；问政策预览为本地关键词规则/静态答案，非真实模型输出；`@ant-design/icons` 为传递依赖直接 import（lock 锁定 6.3.4；如后续严格声明可加入直接依赖，需先获批准）。
- M5b 关键设计待任务卡细化：现有 `POST /api/agent/runs` 同步返回，需新增异步启动（返回 `run_id` 后后台执行）+ 持久化步骤/状态事件 + `GET /api/runs/{run_id}/events` SSE（`id`/`event_id` + `Last-Event-ID` 断线续传/刷新恢复；审批/拒绝/reconfirm/resume 后重新接流）+ `GET /api/eval/summary`（本地报告优先、脱敏示例快照回退）；前端用 `fetch` + ReadableStream 封装 SSE（带 `X-Demo-User`/`Last-Event-ID`），不引额外请求/状态库；审批/拒绝/reconfirm 操作必须真实落后端状态，前端只展示与触发；`PolicyPanel` 改真实 `POST /api/rag/policy/query` 并启用 loading/error；`RunGraph` 由真实持久化步骤驱动；M5b 必须移除预览诚实标注/本地假状态。
- GitHub 远程仓库未创建/未推送，Actions 未实跑；首次推送后需确认 `frontend`、`eval-ci`、`mysql-integration` 稳定性。
- Real RAG 无依据拒答当前由严格 prompt/引用校验驱动（BGE-M3 下 3/3 `model_abstained`，`RAG_MIN_SCORE=0.25` 未针对真实相似度上调），模型/提示变更可能影响拒答；CI 无依据由阈值拒答。M6b 前可观察并按需校准默认阈值（不改冻结 gate）。
- `product_catalog` 静态知识 collection 已入库/可检索/单测覆盖且无价格/库存字段，尚未接入 runtime/政策 QA/前端引用（Should；砍单阶梯最低优先级）。
- Chroma HTTP/compose 服务（profile `m4`，镜像 tag 1.5.9）未启动/未接 backend；本地/测试用临时 `PersistentClient`；M6a 全量 Docker 需接线 backend↔Chroma 并验证镜像可用；backend/fixture Docker 镜像未装 Chromium binary。
- Chroma 与 MySQL `documents/chunks` 非跨存储事务（校验/embed → 写 Chroma → 幂等替换 MySQL + 失败补偿删除新建 collection；同模型已有 collection 元数据同步失败保留 collection 并抛安全错误）；collection 自动入库为进程内锁，多 worker 并发首次入库未做分布式锁（M4 单进程演示；生产脚本预建）。
- 轻量模型调用层 per-run `CallBudget` 仅在调用方显式传入时按 ledger 聚合生效；runtime 仍由窗口预算引擎管控；`estimated_cost_cny` 默认 null（单价未配置）；Real acceptance 注入 provider 自身重试 + gateway 重试可能叠加（有界，M6 可收敛）。
- 主评估报告聚合 `metrics` 仍全 null/not_collected（per-run 指标已采集；RAG 指标在独立 `rag-eval-1.0` 报告）；M6 聚合 30 条/RAG/成本/P95。
- `reconfirm` 后不重跑 PolicyEngine（新金额由审批卡展示、主管再次审批）；`backend/app/service.py`/`runtime_service.py` 较大；M1 限制（超时对账查不到→failed+manual_intervention，不自动同 key 重提）保留。

## 5. 下一步

### M5b（下一阶段）：真实链路接入

1. 先收项目所有者对 M5a 观感/样式反馈（截图在 `data/frontend-review/m5a/`；本地 `cd frontend && npm run dev` 可交互预览）；如需样式微调，可先小步改 token/样式再进 M5b。
2. 在 `main` 写 M5b 任务卡并切分支（建议 `feat/m5b-realtime-workbench`），先读本文件、`docs/design/m5-ui.md`、`docs/handoff/M5a.md`、`docs/handoff/M4b1.md`、`backend/README.md`、`backend/app/{factory,routes,runtime_service,service,models}.py`、`frontend/README.md`、`frontend/src/*`。
3. M5b 交付建议：
   - 后端：异步启动入口（返回 `run_id`，后台执行；明确幂等/并发/进程内任务管理/测试可控性）；`GET /api/runs/{run_id}/events` SSE（从 MySQL 持久化 steps/run 状态投影事件，单调 `event_id`，支持 `Last-Event-ID` 续传、刷新恢复、结束/心跳/断线语义；审批/拒绝/reconfirm/resume 后重新接流；不泄 key/token/PII/完整 payload）；`GET /api/eval/summary`（读本地最新 `data/eval-reports/` 报告优先、缺省回退脱敏示例快照，不把 gitignored 报告当运行时必需；安全白名单字段）；既有同步 API 与测试保持兼容。
   - 前端：移除静态预览为真实数据（创建 run、SSE 流式进度、审批/拒绝（理由）/reconfirm 调真实 API、结果卡用真实 order/audit、刷新恢复当前 run、断线续传提示、结构化错误中文提示）、运行图由真实持久化步骤驱动回放、政策引用/问政策调真实 `POST /api/rag/policy/query`；保留演示角色切换 `X-Demo-User` 与纯文本安全渲染；source guard 更新为只允许指定真实 API 调用；新增真实链路错误/断线/重连/角色 403/XSS 测试；布局检查保持。
   - 验证：前端 typecheck/test/build、布局脚本、后端 ruff/mypy/unit、真实 MySQL/Redis/fixture 集成、CI eval 21/21、RAG CI 基线不回归、secret scan；不读 `.env`；不新增未批准依赖。

### M5c：完善与验收

- 评测只读表格接真实 `GET /api/eval/summary`（含 RAG QA 表、时间/来源标注）；+5 条场景（建议 happy+2/transient+2/recovery+1 → 26，既有 21 条不改）；CI/Real 回归；90 秒 demo 脚本；XSS/注入渲染、审批状态绑定、无横向滚动/布局、错误处理 review；`docs/handoff/M5c.md` 与文档同步。

### 之后

- M6a：+4 条到 30（happy+1/transient+2/recovery+1，最终 happy5/rag5/transient5/toctou4/safety6/recovery5）+ 全量 Docker Compose（含 Chroma 接线/backend 镜像 Chromium 或说明）+ 指标聚合 + CI 30/30。
- M6b：完整 Real Gate（30 条 pass@1≥0.9、Hero 3/3、安全 6×3、RAG/成本/P95 报告、MVP Gate）。
- M7 呈现（README/90 秒视频/2 篇博客/6 条简历 bullet/AI-Native 报告）；M8 缓冲/Release。
- 新想法先写 `docs/post-mvp.md`；MVP Gate 前不改合同；`eval/gate.yaml` 修改需 ADR；新增依赖需人类批准。

## 6. 压缩后恢复阅读清单

1. 本文件 `docs/project-state.md`
2. `docs/mvp-contract.md` v0.2（范围/验收/砍单阶梯）
3. `docs/design/m5-ui.md`（M5 UI 方向已确认 + 敏捷拆分）；`docs/tasks/M0-M8.md` M5 段；`docs/tasks/M5a-frontend-shell.md`（已完成的 M5a 任务卡）
4. `docs/handoff/M5a.md`（前端结构/依赖/验证/给 M5b 的接口）；`docs/handoff/M4a.md`、`M4b1.md`、`M4b2.md`、`M3a.md`、`M3b.md`
5. `docs/design/rag.md`、`docs/design/security-contract.md`、`docs/design/eval-protocol.md`、`docs/adr/0001-tech-stack.md`、`docs/adr/0003-agent-state-machine.md`
6. `frontend/README.md`、`backend/README.md`、`eval/README.md`、`fixture/README.md`、`AGENTS.md`、`docs/eval/m4-{ci,real}-summary.md`、`docs/eval/m4-rag-{ci,real}-summary.md`
7. 代码入口：`frontend/src/{App.tsx,types.ts,theme.ts,preview/index.ts,domain/roles.ts,domain/graph.ts,components/*}`、`backend/app/{factory,routes,runtime_service,service,config,models}.py`、`backend/agent/runtime.py`、`backend/rag/{qa,retrieval,ingestion,vector_store}.py`、`backend/gateway/*`、`eval/{runner,schema,checks,rag_eval}.py`

> 协作模式：主 Agent 编排/review/合并；每个里程碑派发 subagent 实现并写 `docs/handoff/<M>.md`；主 Agent 独立跑测试后合并并更新本 checkpoint；subagent 继承主会话模型与 variant。新想法先写 `docs/post-mvp.md`；MVP Gate 前不改合同范围；`eval/gate.yaml` 阈值已冻结，修改需 ADR。
