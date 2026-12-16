# Frontend（M5b/M5c/M6a 真实链路 · 实时工作台）

React 19.3.1 + Vite 7.3.8 + TypeScript 5.9.3（strict）+ Ant Design 6.7.4 / Ant Design X 2.10.0 + React Flow（`@xyflow/react` 13.1.0）单页工作台。

> **当前状态：M5b/M5c/M6a 已接入真实后端 API 与 SSE。** 已移除 M5a 全部静态预览数据、预览模式与“界面预览/未连接后端/预览响应/M5b 接入”文案；创建任务、步骤流、审批卡、结果卡、审计状态、最近运行、刷新恢复、政策问答与评测摘要（30 场景/13 RAG，M6a 快照已同步 CI 30/30）均来自同源 `/api/...`。Vite dev proxy 同时代理 `/api` 与 `/healthz` 到 `127.0.0.1:8000`。

## 1. 技术栈与精确依赖

运行时依赖（`package.json` 精确锁定，无 `^`/`~`；M5b 未新增任何依赖）：

| 包 | 版本 | 许可证 | 用途 |
|---|---|---|---|
| `react` | `19.3.1` | MIT | UI |
| `react-dom` | `19.3.1` | MIT | DOM 渲染 |
| `antd` | `6.7.4` | MIT | 基础组件、ConfigProvider 主题、locale `zh_CN` |
| `@ant-design/x` | `2.10.0` | MIT | 对话组件（`Bubble` 用户请求气泡、`Sender` composer） |
| `@xyflow/react` | `13.1.0` | MIT | 只读运行图（固定节点、回放、列表降级） |

开发依赖（精确锁定）：`vite 7.3.8`、`@vitejs/plugin-react 5.2.0`、`typescript 5.9.3`、`@types/react 19.3.4`、`@types/react-dom 19.3.0`、`@types/node 24.19.5`、`vitest 5.1.2`、`jsdom 31.3.0`、`@testing-library/react 16.3.3`、`@testing-library/dom 10.4.2`、`@testing-library/jest-dom 8.0.0`。未安装表外直接依赖（无 ESLint/Prettier/Tailwind/Redux/axios/EventSource 封装/图表库/路由库/字体包）；图标仍从 `@ant-design/icons`（antd 传递依赖 6.3.4，lock 锁定）导入；运行时零外网资源。

## 2. 目录结构

```
frontend/
├── index.html / package.json / package-lock.json / vite.config.ts / tsconfig.json
└── src/
    ├── main.tsx / App.tsx / App.module.css   # 单页状态编排：真实 API/SSE、恢复、角色、评测
    ├── types.ts                              # API raw / SSE 事件 / UI 视图类型（snake_case + 白名单）
    ├── theme.ts / styles/{tokens,global}.css # 设计 token / 主题（M5a 样式体系保留）
    ├── api/
    │   ├── client.ts                         # 同源 fetch JSON 客户端、ApiError 中文归一化、全部 API 函数
    │   ├── sse.ts                            # fetch + ReadableStream SSE 解析/重连（无 EventSource）
    │   └── index.ts
    ├── domain/
    │   ├── roles.ts                          # 发起/审批/重新确认/继续执行角色纯函数与中文提示
    │   ├── sampleTasks.ts                    # 示例任务提示词 + 政策示例问题（仅提示词，非预览数据）
    │   ├── policy.ts                         # snapshot/QA citations 白名单映射 + snake_case→UI
    │   ├── eval.ts                           # GET /api/eval/summary 白名单映射
    │   ├── runState.ts                       # reducer：step_no 去重排序、snapshot/done、动作状态
    │   ├── runView.ts                        # 真实 snapshot/steps → 审批卡/推荐/进展/运行图视图
    │   └── graph.ts                          # 固定 8 节点元数据、回放节点解析（支持同节点多步骤）
    ├── lib/cx.ts
    ├── components/
    │   ├── TopBar.tsx                        # 品牌/政策 v1/角色/视图 + 真实后端 & 审计状态徽标
    │   ├── LeftSidebar.tsx                   # 新建采购/示例任务填充 composer/真实最近运行 20 条
    │   ├── Workbench.tsx                     # 空状态/任务流/进展/推荐/审批卡/结果/预算暂停/失败/composer
    │   ├── RecommendationCard.tsx            # 真实 recommendation + draft/card + active v1 引用 chip
    │   ├── ApprovalCard.tsx                  # 5 态真实卡片 + 实时倒计时 + 结果卡真实审计状态
    │   ├── RightPanel.tsx                    # 右栏 运行图 | 政策依据（窄屏抽屉）
    │   ├── RunGraph.tsx                      # 只读 React Flow 运行图 + 回放 + 列表降级
    │   ├── PolicyPanel.tsx                   # 真实 snapshot 引用 + 问政策 POST API（loading/error/retry）
    │   ├── EvalView.tsx                      # 真实 GET /api/eval/summary 摘要 + 30/13 表（无图表）
    │   └── PolicyChip.tsx
    ├── test/{setup.ts,utils.tsx,fixtures.ts,mockApi.ts}  # Vitest 夹具 + 路由 mock
    └── __tests__/                            # 12 个测试文件（96 tests）
```

## 3. 脚本

```bash
cd frontend
npm ci                # 按 package-lock.json 安装
npm run dev           # Vite dev（5173；/api 代理 127.0.0.1:8000）
npm run typecheck     # tsc --noEmit
npm run test          # vitest run（jsdom）
npm run test:watch
npm run build         # tsc --noEmit && vite build -> dist/
npm run preview       # Vite preview（4173）
```

布局检查（仓库根目录，复用 Python Playwright + Chromium，不新增依赖、不依赖真实后端/DB/外网）：

```bash
uv run python scripts/check_frontend_layout.py
```

脚本先 `npm run build` 并启动 `npm run preview -- --host 127.0.0.1 --port 4173 --strictPort`，通过 Playwright `page.route` mock `**/api/**` 与 `**/healthz`（JSON + `text/event-stream`），覆盖空/运行中/待审批/已通过/报价变更/已拒绝/过期/暂停预算/创建错误/运行错误/政策 grounded+abstain/评测本地+回退（30 场景/13 RAG、来源标签通用脱敏），在 `1440×900`、`1280×800`、`1024×768`、`768×1024` 检查无页面级横向滚动、关键元素可见、评测无 canvas/svg、无外域请求、无未 mock API；截图保存至 gitignored `data/frontend-review/m6a/`（23 张 review 截图）。

真实浏览器端到端验收（仓库根目录，离线无 key、不读 `.env`、不联网，只访问 127.0.0.1；临时 SQLite 后端/fixture + scripted provider + fake embedding + 临时 Chroma + Vite dev + Chromium）：

```bash
uv run python scripts/check_frontend_e2e.py
```

覆盖空状态/顶栏健康+审计徽标 → 示例任务 SSE/运行图/推荐/引用 → 员工禁用审批→主管批准→真实结果卡/订单/审计/无支付按钮 → 拒绝理由含 XSS payload 字面渲染且不自动重跑 → fixture chaos `quote_version_changed_after_approval` stale→员工 reconfirm→主管批准第 2 单 → 刷新 `?run=` 恢复 → 政策问答 grounded/拒答 → 评测快照 30 行/13 行/无图表 → 1440/1024/768 无横向溢出；截图在 `data/frontend-review/m6a/e2e-*.png`（gitignored），结束时清理临时目录/服务/浏览器/线程。

## 4. API 客户端与错误模型（`src/api/client.ts`）

- 仅 `src/api/*` 允许使用 `fetch(`（source guard 强制）；统一同源相对路径、`credentials: 'omit'`、`Accept: application/json`、JSON body 时 `Content-Type: application/json`、统一 `X-Demo-User: <当前角色>`。
- 导出函数：`healthz(role?)`、`verifyAudit(role)`、`listRuns(role, limit=20)`、`createAgentRunAsync(role, {task})`、`getRun(role, runId)`、`approveApproval(role, approvalId)`、`rejectApproval(role, approvalId, reason?)`、`reconfirmRun(role, runId)`、`resumeAgentRun(role, runId)`、`queryPolicy(role, question, topK=5)`、`getEvalSummary(role)`、`streamRunEvents(...)`。
- `ApiError` 归一化：解析 `{error:{error_type,message,retryable,suggested_fix,extra}}`，仅保留安全标量 extra（如 `current_quote_version`/`current_expected_total`/`run_id` 等）；401/403/404/409/422/429/5xx/network/timeout/aborted 映射中文友好提示；非 JSON/HTML/堆栈/原始错误体不进入 UI；`ApiError` 含 `status/errorType/retryable/suggestedFix/extra/message`。

## 5. SSE 客户端与断线续传（`src/api/sse.ts`）

- `fetch` + `ReadableStream` + `TextDecoder(stream:true)`；请求头 `Accept: text/event-stream`、`X-Demo-User`、`Last-Event-ID`（>0 时）；不涉及 cookie、不使用 `EventSource`/`XMLHttpRequest`。
- `SseParser` 增量解析：跨 chunk UTF-8（中文安全）、`\n`/`\r\n`、注释心跳 `: keep-alive`、多行 `data:`、`id:`/`event:`、空行分发；单行/多行 JSON 解析，坏 JSON/未知形状安全忽略并回调 `onProtocolError`（不崩溃）；`parseRunEvent` 对 `step/snapshot/done` 做形状校验。
- `streamRunEvents`：按 `Last-Event-ID` 从最后已处理事件续传（初始 0 省略头）；`done` 立即停止并取消 reader 不重连；主动 abort/组件卸载不重连；网络错误/5xx/429 或服务端最大流时长正常关闭后指数短退避重连（上限 1200ms，可注入测试参数），404/401/403 等非重试错误停止并回调 `onError`；App 用 reducer 按 `step_no` 去重并排序，所以重连重放/重复 step 不会重复应用。

## 6. 应用状态流与恢复（`src/App.tsx` + `domain/runState.ts` + `domain/runView.ts`）

- **新建**：composer / 空状态“使用示例任务”（仅 `employee` 可用；非员工禁用并显示中文提示）→ `POST /api/agent/runs/async`（提交中禁用防重复）→ 202 `run_id` → `history.replaceState` 写入 `?run=<run_id>` → 打开 `GET /api/runs/{id}/events`（从 0）→ 实时应用真实 `steps` 与 `snapshot`，刷新最近运行/审计；失败展示中文错误条并保留输入，无乐观假成功。
- **刷新恢复 / popstate**：启动或 `?run=` 改变时直接连接 SSE（从 0 重放全部 steps + snapshot；稳定态补 done 并关闭）重建完全一致的最终状态；不存在 run 返回 404 → 中文错误态 + “新建采购”（清 `?run=` 且不影响后端数据）。
- **最近运行**：`GET /api/runs?limit=20`（进入/创建/动作完成时刷新；失败只在左栏轻提示，不阻塞主区）；点击加载该 run；左栏示例任务只把提示词填入 composer。
- **审批卡 5 态映射**（`approval_card + approval + run.task_state/stop_reason + order`）：`pending`/`stale`（decision stale 或 `awaiting_user_confirmation`/`price_changed|quote_version_mismatch`）/`expired`（rejected + reason/stop_reason `approval_expired`）/`rejected`（其他拒绝）/`approved`（`awaiting_payment`/`completed`/存在 order）；`paused_budget` 与 `failed` 渲染独立卡片。字段全部来自真实卡/推荐/草稿/订单，脱敏收货/发票仅展示后端 redacted 卡，不展示 jti/token/完整 PII/原始 JSON/payload hash。
- **倒计时与过期**：审批卡按真实 `approval_card.expires_at` 每秒刷新绝对时间与剩余 `mm:ss`；到期自动触发一次 `GET /api/runs/{run_id}` 让后端懒落定为 rejected/`approval_expired`，随后带当前 `lastEventId` 重连 SSE 展示“审批已过期，默认拒绝”，不自动重提。
- **动作绑定**（全部先调真实 API，成功后带 `lastEventId` 重连 SSE；失败不乐观成功、以服务端状态为准）：
  - 批准/拒绝：仅 `manager`（`POST /api/approvals/{id}/approve|reject`，拒绝理由可选）；`409 quote_version_mismatch|price_changed` → 记录新版本提示并重连 SSE 进入 stale 卡（不吞成通用错误）；`409 approval_expired` → 重连进入过期态；其他错误显示安全中文错误条并重连同步真实状态；拒绝后显示“不会自动重跑”，只提供显式“新建采购”。
  - 重新确认：仅 `employee`、仅 stale（`POST /api/runs/{run_id}/reconfirm`）；成功重连得到新 pending 卡/新 draft/新 quote_version；失败保留 stale 卡并显示安全中文错误。
  - 预算暂停：`paused_budget` 卡片“预算窗口已用尽，已暂停”；仅 `employee` 可“继续执行”（`POST /api/agent/runs/{run_id}/resume`，提交中禁用）→ 带 `lastEventId` 重连；其他角色禁用并提示。
  - 结果卡：真实 `order_id`/金额/商户/审批人/时间 + 实时 `GET /api/audit/verify` 状态（仅 `valid===true` 显示“审计校验通过”，否则“审计待校验/审计校验未通过”）+ 明确“ProcurePilot 不执行支付”，**无任何支付按钮**。
- **顶栏诚实徽标**：`/healthz` 正常显示“后端已连接”，失败/降级“后端不可用”，初始“后端待连接”；`/api/audit/verify` 只在 `valid===true` 显示“审计链有效”，否则“审计校验失败/审计待校验”；动作/完成/切角色时刷新审计校验。
- **角色矩阵**（与后端一致，纯函数 `src/domain/roles.ts`，切换角色不重置当前 run 数据，只改权限与请求头）：

| 能力 | 员工 `employee` | 主管 `manager` | 财务 `finance` |
|---|---|---|---|
| 发起采购 / 示例任务 / composer | ✅ | ❌ 禁用 + 中文提示 | ❌ 禁用 + 中文提示 |
| `pending` 批准/拒绝 | ❌ 禁用 + “切换为‘主管’后审批” | ✅ | ❌ 禁用 + “审批由主管完成（财务只读）” |
| `stale` 重新确认报价 | ✅ | ❌ 禁用 + “仅‘员工’可重新确认报价” | ❌ 禁用 + 同左 |
| `paused_budget` 继续执行 | ✅ | ❌ 禁用 + “仅‘员工’可继续执行” | ❌ 禁用 + 同左 |
| 查看任务/审批/运行图/引用/问政策/评测 | ✅ | ✅ | ✅ |

## 7. 运行图、推荐卡与政策问答

- **运行图**：由真实持久化 `steps` 映射为 `GraphTimelineStep[]`（`domain/runView.ts`）：`observe/plan/validate/act/verify/approval_gate/finish/recover` 固定 8 节点 + Recover 旁路；`tool_gateway`（submit/revalidate→approval_gate，verify/reconcile→verify，create_draft/draft_reconfirmed→act）、`scripted_agent`、`resume` 等节点映射到固定节点；同一节点多个持久化步骤时取回放前缀内最新步骤状态（如 approval_gate 从待审批→已完成）；状态包含 `pending/running/done/policy_rejected/awaiting_approval/failed/stale/rejected/expired/paused`；中文安全摘要仅来自白名单字段（报价数、提案 SKU/数量/理由、政策校验、草稿、审批、订单号/状态、预算暂停原因等），不显示 hash/原始 JSON。只读 React Flow（禁止拖拽/连线/选择/pan/zoom）+ 回放控件 + 列表降级保留。
- **推荐卡**：由真实 `recommendation` + `draft` + `approval_card`/`order` 映射（商品名/品牌/SKU/商家/价格/运费/总额/数量/保修月数/评分/交期/理由/quote_version；缺失字段省略不编造）；政策 chip 来自 snapshot `policy_citations`（仅 active v1），点击切换右栏“政策依据”并高亮。
- **政策依据/问政策**：引用卡来自真实 `snapshot.policy_citations`（标题/source_id/chunk_id/v1/active/score/生效日期/≤300 摘录）；问政策调用真实 `POST /api/rag/policy/query`（`{question, top_k:5}` + 当前角色 header），支持 loading（输入与提交禁用、防空白）、错误+重试（429/502/503/401/网络中文安全提示）、有依据回答+真实 citations、无依据拒答（展示真实 `abstention_reason/top_score/hit_count/top_k`，保留“未在现行政策中找到依据，已拒答”）；已移除本地关键词规则/预览回答。

## 8. 评测视图（`EvalView.tsx`）

- 进入评测视图（及角色变化/重试）调用真实 `GET /api/eval/summary`（带 `X-Demo-User`），展示 loading 骨架、错误卡+重试、真实摘要：CI passed/total/gate/invariant_violations、Real passed/total/scope/gate、RAG recall@5/citation_accuracy/grounded/abstention（含 abstained/n_unanswerable 计数、样本量 n_answerable+n_unanswerable、mode、embedding/answerer、thresholds_met）；显示 `source_label`、各节来源标签（本地报告/内置快照）、报告 basename 与时间；真实 `scenarios` 表（30 行来自报告/快照）与 `rag_cases` 表（13 行；列：问题/类别/是否可回答/是否拒答/引用命中/grounded；无数据时诚实空态）。无图表/canvas/svg（评测视图内），表格内部横向滚动，页面无横向滚动；不展示原始 answer/prompt/报告路径。

## 9. 安全渲染与 source guard

- 所有 API/步骤/模型/引用/错误/任务/原因文本按纯文本 `{text}` 渲染，禁止 `dangerouslySetInnerHTML`/`innerHTML`/`outerHTML`/`document.write`/`eval(`/`new Function`。
- `src/__tests__/source-guard.test.ts`（非测试源码）强制：`fetch(` 仅允许在 `src/api/`；禁止 `XMLHttpRequest`/`EventSource`/`axios`/`import.meta.env`/`process.env`；无 `src/preview` 与任何 `PREVIEW_`/`buildPreviewPolicyAnswer`/“界面预览/未连接后端/预览响应/M5b 接入/本地预览状态/静态预览/示例快照/预览”等残留文案；无外链 `http(s)://` 资源/页面资产；依赖精确版本锁定（与 M5a 完全一致，无新增包）。
- 不把 `jti`/token/完整 PII/原始 payload/服务端原始 HTML 渲染到 UI；错误统一中文安全映射；XSS 测试覆盖任务/商品/引用/答案/拒绝理由/错误消息/运行图列表字面渲染。

## 10. 测试与布局检查

- `npm run typecheck`：通过。
- `npm run test`：**12 files / 96 tests passed**（jsdom）：
  - `api-client.test.ts`：全部 API 函数路径/方法/角色头/body/credentials、错误归一化（401/403/404/409/422/429/500/非 JSON/网络/超时/取消）与 HTML/堆栈不泄漏；
  - `sse.test.ts`：UTF-8 跨 chunk/CRLF/多行 data/心跳/坏 JSON/形状校验、请求头、done 停止、断线重按 Last-Event-ID 续传、404 不重连、abort 不重连；
  - `app-flow.test.tsx`：创建→SSE→审批卡角色→主管批准（POST + Last-Event-ID 重连 + 新 step/snapshot + 真实结果卡/审计/无支付按钮）、创建失败保留输入、拒绝理由不自动重跑、409 stale→重确认、重确认失败保留 stale、过期 GET 懒落定→重连过期、paused_budget→resume、断线续传横幅恢复、`?run=` 刷新与 popstate、不存在 run 错误、最近运行/新建采购、顶栏审计徽标仅 valid、approval_expired、failed 卡、角色切换保值；
  - `policy.test.tsx`：snapshot 引用、chip 高亮、真实问答 loading/grounded/abstain/自定义/角色 header/错误重试；
  - `eval.test.tsx`：真实 summary loading/错误重试/本地与快照来源标签/30 场景行（含 M6a 新增 4 场景）/13 RAG 行/无图表/空态/视图切换保值；
  - `approval-card.test.tsx`、`roles-approval.test.tsx`、`run-graph.test.tsx`、`xss.test.tsx`、`logic.test.ts`、`shell.test.tsx`、`source-guard.test.ts`。
- 布局脚本 `scripts/check_frontend_layout.py`（M6a 版）**PASS / exit 0**：Playwright route mock 全部 `/api/**`+`/healthz`，4 个视口无页面级横向滚动，关键元素可见，评测视图 30 场景/13 RAG 无 canvas/svg，无外域/未 mock 请求；截图在 `data/frontend-review/m6a/`（`workbench-empty/pending/running/stale/rejected/expired/paused-budget/approved/error-1440.png`、`policy-grounded/abstain-1440.png`、`eval-local/fallback-1440.png`、`narrow-1024/768.png` 等 23 张）。
- 真实浏览器端到端脚本 `scripts/check_frontend_e2e.py` **PASS / exit 0**（headless Chromium + 真实本地 SQLite 后端/fixture + Vite dev，离线无 key）：截图 `e2e-empty/pending/approved/rejected/stale/policy-grounded/policy-abstain/eval/refreshed/reconfirmed-approved/eval-768.png` 在 `data/frontend-review/m6a/`。

## 11. 已知限制 / 与 M5a 差异

- 仍为单页无多页面路由、无真实登录/RBAC（固定 `X-Demo-User` 演示角色）；不执行支付、无支付按钮；不做图表/看板/拖拽画布。
- 审批过期依赖后端 `GET` 懒落定，前端倒计时到期调用一次后重连 SSE（后端 SSE 保持只读）；`reconfirm` 后按后端当前报价生成新 draft（`quote_version=1` 语义由后端决定），前端不伪造新版本号。
- Vite 构建 JS chunk 仍约 1.14MB（antd/@ant-design/x/@xyflow 合并提示，未拆包；M5c 可按需动态导入）。
- 真实浏览器跨会话联调可用 `uv run python scripts/check_frontend_e2e.py`（离线无 key：临时 SQLite 后端/fixture + scripted provider + fake embedding + 临时 Chroma + Vite dev + Chromium）；现场真实配置仍需本地起后端+fixture+MySQL/Redis/Chroma（见 `backend/README.md`、`docs/demo-90s.md`）。自动化测试、布局脚本与 E2E 脚本均不读取 `.env`/不联网/不依赖真实模型 key。
