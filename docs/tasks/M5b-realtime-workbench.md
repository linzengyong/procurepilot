# M5b 任务卡：真实链路接入（异步启动 + SSE 事件流 + 评测摘要 + 前端真实化）

- 里程碑：M5 后半之二（M5 = M5a 已完成 + **M5b 本卡** + M5c 完善与验收）
- 分支：`feat/m5b-realtime-workbench`（从 `main` 创建；不推送、不合并 `main`）
- 负责人：opencode subagent（实现）/ 主 Agent（review/独立验证/合并）/ 项目所有者（最终验收）
- 状态：In Progress
- 前置（`main` `44ff43f` 已包含）：M0–M4 完成；**M5a 已完成并获用户观感认可**（`frontend/` 样式骨架静态预览：React 19.3.1 + Vite 7.3.8 + TS 5.9.3 + antd 6.7.4 + @ant-design/x 2.10.0 + @xyflow/react 13.1.0；48 tests；`docs/handoff/M5a.md`）。现有同步 API：`POST /api/agent/runs`（同步跑完返回）、`POST /api/approvals/{id}/approve|reject`（manager）、`POST /api/runs/{run_id}/reconfirm`（employee）、`POST /api/agent/runs/{run_id}/resume`（employee）、`POST /api/rag/policy/query`（任意角色）、`GET /api/runs`、`GET /api/runs/{run_id}`、`GET /api/approvals/{id}`、`GET /api/audit/verify`、`GET /healthz`。
- 后续：M5c 评测真实数据完善 + +5 场景（→26）+ CI/Real 回归 + 90 秒 demo + XSS/审批/布局 review；M6a 30 条 + 全量 Docker + 指标聚合；M6b 完整 Real Gate/MVP Gate。

## 1. 目标

- **后端异步启动**：新增异步创建入口，先持久化 run 并立即返回 `run_id`，在受控后台执行器中运行现有 LangGraph runtime（不复制业务逻辑、不改变同步 `POST /api/agent/runs` 行为/测试）；后台异常安全落为 `failed`，运行器随 app lifespan 启动/关闭。
- **后端 SSE 事件流**：新增 `GET /api/runs/{run_id}/events`，从**持久化 steps + run/approval/order 状态**投影事件，事件 `id` 稳定单调，支持 `Last-Event-ID` 断线续传/刷新恢复；快照/步骤白名单投影，绝不泄露 token/jti/key/完整 PII/原始模型内容；有界流（心跳、轮询、最大时长、断开清理）。
- **评测摘要接口**：新增 `GET /api/eval/summary`，优先读取本地最新评测报告（`data/eval-reports/`，gitignored），缺失/损坏时回退到提交的脱敏示例快照；安全白名单 schema，不 import `eval`/`fixture`。
- **前端真实化**：移除全部静态预览数据/预览模式/“未连接后端”文案，接入真实 API/SSE：创建任务、流式步骤与运行图、审批卡（基于真实 `approval_card` + 角色 + 真实倒计时/过期）、批准/拒绝/重新确认/继续执行（真实落后端）、结果卡（真实订单号/金额/审计校验）、最近运行列表、刷新/URL 恢复、断线续传提示、结构化中文错误；政策引用与“问政策”调真实 `POST /api/rag/policy/query`；评测视图调真实 `GET /api/eval/summary`；顶栏显示真实后端/审计状态徽标。
- **测试/布局/文档**：后端单元测试（异步、SSE 重放/续传/敏感扫描、eval summary 本地优先/回退/白名单）、前端 Vitest（API/SSE 解析/完整状态流/角色/XSS/source guard）、更新布局检查脚本（Playwright 路由 mock 驱动真实 UI 状态，无后端依赖）与截图、更新 README/handoff；既有后端门禁、CI eval 21/21、RAG CI 基线与前端 M5a 测试不回退。

**非目标**：不新增场景/eval 改动（M5c +5 → 26）；不改 `eval/gate.yaml`、合同、ADR、既有安全/评测设计文档、`fixture/`、`docs/project-state.md`；不做登录/RBAC、多页面路由、图表看板、支付按钮/支付自动化；不引入消息队列/WebSocket/Redis pub-sub/新依赖/新迁移；不改变审批 token/幂等/TOCTOU/Tool Gateway/审计 hash chain 语义；不推远端/不改 `main`；不读取/打印 `.env`。

## 2. 必读输入

- `docs/project-state.md`、`docs/design/m5-ui.md`、`docs/handoff/M5a.md`、`docs/handoff/M3a.md`（审批卡/超时/TOCTOU/reconfirm 响应与角色）、`docs/handoff/M4b1.md`（QA API/引用）、`docs/design/rag.md`、`docs/mvp-contract.md` M5 段、`backend/README.md`、`frontend/README.md`、`AGENTS.md`
- `backend/app/{factory,routes,runtime_service,service,models,schemas,demo_auth,approval_cards,config,audit}.py`、`backend/agent/{runtime,state_machine,approval_card}.py`、`backend/rag/qa.py`；`tests/backend/{helpers,test_m3a_api_unit,test_agent_runtime_unit,test_m3a_injection,test_m4b1_policy_qa,test_mysql_integration}.py`（理解现有注入缝/helper/行为，别破坏）
- `frontend/src/{App.tsx,types.ts,theme.ts,preview/index.ts,domain/*,components/*,test/*,__tests__/*}`、`frontend/vite.config.ts`、`scripts/check_frontend_layout.py`
- 本地报告样例（只读参考结构，不提交）：`data/eval-reports/m4b2-main-ci/report.json`、`data/eval-reports/m4-rag-main-real/report.json`、`docs/eval/m4-{ci,real}-summary.md`、`docs/eval/m4-rag-{ci,real}-summary.md`
- `.env` **绝不读取/打印/写入任何输出**；测试/验证使用 fake/scripted 数据，不联网、不用真实 key。

## 3. 范围（必须交付）

### 3.1 后端：异步启动入口 `POST /api/agent/runs/async`

- 路由：`POST /api/agent/runs/async`；仅 `X-Demo-User: employee`（缺失 401、manager/finance 403 `role_forbidden`）；复用 `service.enforce_rate_limit("agent_run", ...)`；请求体复用 `AgentRunRequest`（task/shipping/invoice/budget 校验与同步端点一致；不信任请求体身份）。
- 行为：**同步阶段**完成校验/建 `Run` 行（`task_state=planning`、`run_status=running`、`budget_json`/`result_json` 初值、`run_created` 审计与 `run.started` 事件，与现有 `create_agent_run` 完全一致的安全字段）后**立即返回 202**，JSON 至少包含：`run_id`、`task_state: "planning"`、`run_status: "running"`、`stop_reason: null`、`events_url: "/api/runs/{run_id}/events"`、`created_at`（不含 approval_card/recommendation；无 PII）。
- **后台阶段**：提交到 app 级有界执行器（如 `ThreadPoolExecutor(max_workers=2~4)`，工厂创建/`lifespan` 优雅关闭；支持 `create_app` 注入执行器/runner 便于测试，不新增依赖、不新建表/迁移）；执行与同步路径**共享同一套** initial_state 构造与 `runtime.invoke_initial` / `_handle_runtime_exception`（小重构抽取，不复制/漂移逻辑）；成功/失败/暂停/等待审批后的 DB 状态、steps、audit、checkpoint、event_sink 与同步路径一致；后台未捕获异常必须在 worker 内捕获并安全落 `failed`（不崩溃进程、不泄漏原始异常/密钥，不留下永久 planning 假运行）；提交失败（执行器拒绝/关闭）需安全标记 failed 并返回结构化 5xx（如 503 `run_dispatch_failed`），不得静默遗留 planning。
- 同步 `POST /api/agent/runs` 的响应/行为/测试保持不变（refactor 后既有 21 场景 CI eval、runtime 单测、MySQL 集成必须全过）。注意 worker 线程内 DB session 独立（每线程/每次短会话，不跨线程复用 Session）；`write_guard`/SQLite 并发安全；关闭 lifespan 时不挂起测试套件。

### 3.2 后端：SSE `GET /api/runs/{run_id}/events`

- 路由/鉴权：`GET /api/runs/{run_id}/events`；`X-Demo-User` 任意 demo 角色（缺失 401、未知 400 与现有一致）；run 不存在在建立流**之前**返回 404 结构化 `run_not_found`；`Last-Event-ID` 可选请求头，合法值为非负整数字符串（缺省视为 0），非法值 → 400 结构化 `invalid_last_event_id`（不建流）。响应 `text/event-stream; charset=utf-8`、`Cache-Control: no-cache, no-transform`、`X-Accel-Buffering: no`。
- 事件 ID 语义：以持久化 `steps.step_no` 为唯一单调序号（初始无 step 时为 `0`）；`id` 为十进制整数字符串。重连 `Last-Event-ID: N` 时**跳过** `step_no <= N` 的已见步骤，仅重放 `step_no > N` 的 `step` 事件，之后总是发送当前 `snapshot`（保证即使状态在无新 step 时变化也能恢复）。不得使用会与新 step 冲突的合成 ID；ID 跨连接稳定单调。
- 事件格式（标准 SSE：`id: <int>`、`event: <step|snapshot|done>`、单行 JSON `data: {...}`、空行分隔；支持多行/分块解析；**不得**把未转义换行注入 data；注释心跳 `: keep-alive` 不带 id）：
  - `event: step`：新持久化步骤（连接时先重放 `step_no > last_id`，运行中轮询到新 step 即推送），`data` 至少：`{"event_id":<int>,"type":"step","run_id":...,"step":{"step_id","step_no","node","action","status","duration_ms","created_at","payload"}}`；`step.payload` 必须经**安全净化投影**：递归移除 `jti`、`approval_token`、`token`、`secret`、`authorization`、`api_key`、`password` 等键，禁止出现完整 PII（如原始 `shipping.phone/address/recipient`、`invoice` 原文）/模型 prompt/raw response（现有 steps 中的 `approval_gate/approve` payload 含 `jti`，SSE 必须剥离；可保留 UI 需要的 `status/reason/error_type/policy_retrieval/gateway/injection_detected/order_id/draft_id/quote_version` 等安全字段）。
  - `event: snapshot`：完整安全快照（连接开始时必发；运行中状态/审批/订单变化时再发，`id` 为当前最新 `step_no`），`data` 至少：`event_id/type/run_id` + `run`（`run_id, task, task_state, run_status, stop_reason, policy_version, created_at, updated_at`）+ `approval_card`（持久化安全卡片 `approval_card_for`，无则 null）+ `approval`（安全决策元数据：`approval_id, decision, approver_id, reason, decided_at, expires_at, quote_version, amount`，**不含 jti/token**，无则 null）+ `recommendation`（白名单投影：`merchant_id, sku, qty, rationale, name, brand, price, stock, warranty_months, lead_time_days, rating, source_url, observed_at, policy_version` 等；不 dump 内部 state/observation）+ `policy_citations`（安全引用列表，保证只含 active v1、字段/摘录 ≤300）+ `draft`（安全摘要：`draft_id, merchant_id, sku, qty, unit_price, shipping_fee, expected_total, currency, quote_version, status, created_at`，不含 shipping/invoice 原文）+ `order`（安全摘要：`order_id, status, merchant_id, sku, qty, unit_price, expected_total, currency, quote_version, created_at`，无则 null）+ `error`（安全 `{error_type, message(≤300), retryable}` 或 null）。禁止包含 `result_json` 原样、审批 token/jti、key、完整 PII、模型原始输出/prompt。
  - `event: done`：run 进入**稳定/暂停态**时发送并**关闭流**：`awaiting_approval`、`awaiting_user_confirmation`（stale 待重新确认）、`awaiting_payment`、`completed`、`rejected`、`failed`、`cancelled`、`paused_budget`；`data` 至少 `{"event_id":<latest_step_no>,"type":"done","run_id":...,"task_state":...,"run_status":...,"stop_reason":...}`。run 已处于稳定态时：重放 step → snapshot → done → 关闭。运行中态：`planning/executing/reconciling/unknown` 保持流打开并轮询；状态/审批/订单变化但无新 step 时重新发 snapshot（按 `run.updated_at`/状态/审批/订单/最新 step_no 指纹判断）。
  - 心跳与有界：空闲每 ~15s 发 `: keep-alive`；轮询间隔默认 ≤0.5s；**最大流时长**默认 120s 后优雅关闭（客户端带 `Last-Event-ID` 重连）；轮询/心跳/最大时长可经 `Settings` 或 `create_app` 参数注入短值供测试；使用异步 sleep，不阻塞事件循环；每次查询用短生命周期 session（不持长事务）；客户端断开/取消时及时退出、无连接/任务泄漏；`Last-Event-ID` 大于当前最大 step 时视为已见全部，直接发 snapshot/done（若已稳定）或等待后续新 step。
- 边界：run 在流中被审批/拒绝/reconfirm/resume 推进时，新 steps 会递增 `step_no`；旧连接已因 done 关闭，前端重连带上一已见 id 即可拿到新 steps/snapshot。SSE 端点只读（唯一写入来自前端触发现有同步动作 API 与异步 worker；不要在 SSE 里调用模型/提交订单）；pending 审批超时仍由现有 `GET /api/runs/{id}` / `GET /api/approvals/{id}` 懒落定（前端在倒计时到期或连接时触发刷新）。

### 3.3 后端：评测摘要 `GET /api/eval/summary`

- 路由：`GET /api/eval/summary`；`X-Demo-User` 任意角色（缺失 401）；无模型/网络/DB 写入；`Cache-Control: no-store`；返回安全 JSON。**不得 import `eval` / `fixture`**（分层守卫保持）。
- 数据源：`Settings.eval_reports_dir`（默认 `./data/eval-reports`，可 env `EVAL_REPORTS_DIR` 覆盖；`.env.example` 加占位）；只扫描该固定根下的有限深度 `report.json`（不跟随任意用户路径、不返回绝对路径），防御性解析（损坏/超大/非 JSON/缺字段文件跳过，不影响其它报告与回退，绝不 500）。按 `generated_at`（回退 mtime）为每类选最新有效报告：
  - 主评测报告：`schema_version == "1.0"`；CI 节选 `mode=="ci"` 最新；Real 节选 `mode=="real"` 最新（可为 `scope=acceptance_subset`）。
  - RAG 报告：`schema_version == "rag-eval-1.0"` 最新（可来自 `ci`/`real`，响应里带 `mode`）。
  - 任一节缺失/无效时该节回退到**提交的脱敏示例快照** `backend/app/eval_summary_snapshot.json`（只含安全白名单字段；建议包含 21 条场景行 + 13 条 RAG 行 + Real acceptance 2/2 + RAG 指标/模式元数据，来源标注清晰，如“内置示例快照（M4 已验证结果摘要，本地暂无评测报告）”；不得含 key/PII/prompt/answer/raw/evidence）。顶层 `source`: `"local_reports"`（全部节来自本地）| `"snapshot"`（全部回退）| `"mixed"`，并给 `source_label`（中文说明）；各节带自己的 `source: "local_report"|"snapshot"`、`report`（安全 basename）、`generated_at`。
- 响应 schema（`schema_version: "eval-summary-1.0"`，字段名可为下面这套；前后端/测试保持一致并写入 README）：
  - `ci`: `{source, report, generated_at, mode:"ci", passed, total, gate_passed, by_category:{category:{passed,total}}, invariant_violations}`（来自 `summary.passed_runs/total_runs`、`gate.passed`、`summary.by_category`、`summary.invariant_violations`）。
  - `real`: 同型（含 `scope`、`passed/total`、`gate_passed`、`by_category` 等；示例快照含 M4 Real acceptance 2/2）。
  - `rag`: `{source, report, generated_at, mode, gate_passed, thresholds_met, recall_at_5, citation_accuracy, grounded_rate, abstention_rate, n_answerable, n_unanswerable, abstained, embedding:{provider,model,dimension}, answerer:{provider,model}}`（从 `metrics`/`usage`/`environment` 白名单提取；`abstained` 由 cases 统计或 metrics；无 key/成本伪造）。
  - `scenarios`: 数组（来自选中主 CI 报告 `runs[]` 或快照；按报告顺序，字段 `scenario`、`category`、`result`、`duration_ms`、`tokens`（null 保留 null 不写 0）、`note`（安全短说明：仅用 `task_state/stop_reason/error.error_type?` 等白名单拼出人类可读短句，如 `awaiting_payment；order_verified`，不含 evidence/answer/PII/原始错误））。
  - `rag_cases`: 数组（来自选中 RAG 报告 `cases[]` 或快照；白名单：`id`、`question`、`category`、`expected_answerable`、`answerable`、`abstained`、`abstention_reason`、`cited_chunk_ids`（安全 chunk id 列表）、`citation_hit`（是否命中 gold，可由 `correct_citations>0` 派生）、`grounded`；**不含 answer 文本/prompt/原始响应**）。
  - 前端评测表直接消费上述字段（21 行/13 行来自真实报告或快照，不再用 M5a 静态 `PREVIEW_EVAL_*`）。

### 3.4 前端：真实链路（替换 M5a 预览）

- **移除预览壳**：删除/停用 `src/preview/index.ts` 及所有 `PREVIEW_*` 生产依赖；删除主区预览提示条、`本地预览状态` 切换条、`界面预览` 顶栏徽标、`预览响应（M5b 接入真实 API）`、`M5b 接入真实报告接口`、静态“示例快照”文案等；不得保留任何“未连接后端”的假状态。示例任务改为真实提示词填充（左侧示例任务点击填入 composer；主区“使用示例任务”在员工角色下直接以默认示例任务创建真实 run，非员工禁用并提示）；空状态文案更新为真实可用状态（不再说“查看预览流程”）。
- **API 客户端**（建议 `src/api/*`，仅此目录允许 `fetch(`）：同源相对路径 `/api/...`；统一带 `X-Demo-User: <当前角色>`；JSON 解析；把 `{error:{error_type,message,retryable,suggested_fix,extra?}}` 与网络错误/非 JSON 响应归一化为安全 `ApiError`（含中文友好提示映射：401/403/404/409/422/429/5xx/network/timeout/aborted；不展示堆栈/原始 HTML/key）。函数覆盖：`healthz`、`verifyAudit`、`listRuns(limit)`、`createAgentRunAsync({task})`、`getRun(runId)`、`approveApproval(approvalId)`、`rejectApproval(approvalId, reason?)`、`reconfirmRun(runId)`、`resumeAgentRun(runId)`、`queryPolicy(question)`、`getEvalSummary()`、`streamRunEvents(...)`。统一 `credentials` 不涉及 cookie；不使用 `EventSource`/`XMLHttpRequest`/axios/Redux。
- **SSE 客户端**（`fetch` + `ReadableStream`）：带 `Accept: text/event-stream`、`X-Demo-User`、`Last-Event-ID`（>0 时）；`TextDecoder(stream:true)` 跨 chunk 缓冲、支持 `\n`/`\r\n`、注释心跳、多行 `data:`、`id:`、`event:`、空行分发；单行/多行 JSON 安全解析（坏 JSON 忽略/上报安全错误，不崩溃）；解析出 `step/snapshot/done` 强类型事件并校验形状；自动重连（按 `Last-Event-ID` 从上次已处理事件续传；`done`/主动 abort/组件卸载不重连；退避短、有上限；连接中断显示“连接中断，正在从上次事件续传…”状态，重连成功恢复）；不重复应用相同 `step_no`（按 step_no 去重）；正确处理快速连续事件与 JSON 中转义的 `\n`/中文（不按 chunk 边界截断）。
- **状态与刷新恢复**：
  - 当前运行状态由真实数据驱动：`runId`、`task`、`run`（task_state/run_status/stop_reason）、`steps`（按 step_no 排序去重）、`approval_card`/`approval`、`recommendation`、`policy_citations`、`draft`、`order`、`error`、流状态（idle/connecting/streaming/reconnecting/done/error）、动作提交中状态、`lastEventId`。用 reducer/纯函数整理，可单测。
  - URL 同步 `?run=<run_id>`（`history.replaceState`；不引路由库）；刷新/直接打开带 `?run=` 时重建该 run：连接 SSE（`Last-Event-ID` 省略/0）重放全部 steps + snapshot（稳定态会补 done 并关闭），或先 `GET /api/runs/{run_id}` + SSE 组合；显示与实时一致的最终状态；无效/不存在 run 给出中文错误并可“新建采购”；新建采购清空 `?run=` 且不影响后端数据；浏览器前进/后退监听 `popstate`（可选但建议）。
  - 最近运行列表来自真实 `GET /api/runs?limit=20`（进入时/创建后/动作后刷新；展示 task 摘要、状态点、时间；失败不阻塞主区，仅轻提示/状态徽标）；点击加载该 run；左侧“新建采购”回到空状态。
  - 顶栏真实状态徽标：调用 `/healthz` 与 `/api/audit/verify`（带角色 header），仅在 `valid===true` 时显示“审计链有效”成功态；否则“后端不可用/待连接/审计待校验”等诚实状态（可 Tooltip）；动作/完成后刷新审计校验；不得假装已连接。
- **真实业务流与审批绑定**（所有动作先落真实 API，再以服务端状态为准刷新/重连 SSE；失败不得乐观假成功）：
  - 发送/使用示例：POST `/api/agent/runs/async`（仅 employee；提交中禁用防重复；非员工禁用+提示）；成功拿 `run_id` → 更新 `?run=` → 连接 SSE（从 0）→ 实时显示步骤/进度/运行图/推荐卡/审批卡/结果；最近运行刷新；创建错误（403/422/429/5xx/网络）用中文错误条/卡展示并保留输入。
  - 进度与运行图：把真实 steps 映射为人类可读进展行与 `RunGraph` 时间线（固定 8 节点 + Recover 旁路；按 step.node/action/status/duration_ms 推导节点状态/详情/工具调用摘要；运行中当前节点高亮；回放按真实 steps；列表降级保留；无预览数据）。只展示安全字段，不把原始 JSON/审计 hash 堆到主区；步骤摘要用中文（如观察报价、政策校验通过/拒绝原因、创建草稿/等待审批、审批通过提交并只读校验、订单已创建等待付款、已拒绝、已过期、模型/工具失败等）。
  - 推荐卡：由真实 `recommendation` + `approval_card`/`draft` 映射（商品名/品牌/SKU/商家/单价/含运费/预计总额/数量/保修月数/评分/交期/rationale/quote_version + active v1 政策引用 chips）；字段缺失时合理省略，不编造；引用 chip 点击切右栏“政策依据”并高亮。
  - 审批卡（真实字段，非假状态）：由 `approval_card` + `approval` + `run.task_state/stop_reason` + `order` 映射：动作、商品/SKU/数量/商家、金额/币种/quote_version、脱敏收货（recipient/phone/address_hash/method）与发票摘要、副作用（不可逆/幂等/需主管审批，来自卡片）、预期结果、真实 `expires_at` 本地倒计时（绝对时间 + 剩余 mm:ss；到期自动触发 GET `/api/runs/{id}` 懒落定并重连/刷新，显示“审批已过期，默认拒绝”；不要静态倒计时）、`requested_by`、审批依据 chip。
    - 角色绑定与后端一致：`pending` 时仅 `manager` 可“批准/拒绝”（拒绝可填/不填理由，确认/取消；提交中禁用）；`employee` 显示“切换为‘主管’后审批”，`finance` 只读提示；`stale`（approval decision stale 或 run `awaiting_user_confirmation`/stop_reason `price_changed|quote_version_mismatch`）显示“报价已变更，需要重新确认”，仅 `employee` 可“重新确认报价”→ POST `reconfirm`；`expired`（decision rejected + reason `approval_expired` 或 run rejected/stop_reason `approval_expired`）显示“审批已过期，默认拒绝”；`rejected`（其他拒绝理由）显示“已拒绝，未创建订单”+理由，需显式点击“新建采购”，**绝不自动重跑**；`approved`/`awaiting_payment` 显示结果卡“订单已创建 · 等待人工付款”+真实 `order_id`/金额 + 审计校验状态（来自真实 `/api/audit/verify`，仅 valid 显示“审计校验通过”）+ 明确“ProcurePilot 不执行支付”，**无任何支付按钮**。
    - 批准/拒绝错误处理：批准成功（200）后按响应/重连 SSE 更新结果；`409 quote_version_mismatch` / `price_changed` 视为 stale 流程（刷新 run + 显示 stale 卡与新版本提示，不显示通用失败吞掉）；`409 approval_expired` → 过期态；其他 403/404/409/5xx/网络错误显示结构化中文错误条且以刷新后的真实 run 状态为准；重新确认失败（503/409/502 等）保留 stale 卡并显示安全中文错误。
    - `paused_budget`：显示“预算窗口已用尽，已暂停”卡片 + 摘要；仅 `employee` 可点“继续执行”（POST `/api/agent/runs/{run_id}/resume`，提交中禁用）→ 重连 SSE 从上次 id 续传；其他角色禁用提示；resume 错误中文展示。
    - `failed`：显示结构化失败说明（仅安全 `error.message/error_type/retryable`，中文友好），不伪造成功；`rejected`/`expired`/`failed` 状态均提供显式“新建采购”。
  - 动作后的流续传：每次 approve/reject/reconfirm/resume（以及超时刷新）保留 `lastEventId` 并重连 SSE，接收新 steps + 最新 snapshot；`done` 后停止重连（若仍 pending 等用户动作；结果/拒绝/过期/失败/暂停为稳定态）。切换 run/角色不丢重要状态；切换角色仅影响权限/header，不重置当前 run 数据（除非重新拉取失败）。
- **政策依据 / 问政策**：引用列表来自真实 `snapshot.policy_citations`（active v1，字段映射 snake_case→UI；无引用时保留空态）；“问政策”改为异步调用 `POST /api/rag/policy/query`（`{question, top_k:5}`，带当前角色 header）：loading 态、错误态+重试（429/502/503/401/网络等中文安全提示）、有依据回答+真实 citations、无依据拒答（`abstained=true`/`answerable=false`，展示真实 `abstention_reason/top_score/hit_count/top_k`，原文案“未在现行政策中找到依据，已拒答”保留）；移除本地 `buildPreviewPolicyAnswer` 与“不联网预览”说明；示例问题可保留但结果必须真实来自 API；输入防空白/提交中禁用。
- **评测视图**：进入/刷新时调用真实 `GET /api/eval/summary`（带角色 header）；loading 骨架/状态、错误卡+重试；正常展示真实摘要（CI passed/total、Real passed/total、RAG 四项/abstention 计数/样本量及模式、`source_label`、报告时间/来源/各节 source 标签）、真实 `scenarios` 表与 `rag_cases` 表（列映射：问题/类别/是否可回答/是否拒答/引用命中/grounded；无数据时诚实空态）；移除 `PREVIEW_EVAL_*` 与“M5b 接入”文字；无图表/canvas/svg；页面无横向滚动（表格内部滚动）。
- **XSS/安全渲染**：所有 API/步骤/模型/引用/错误/原因/任务文本继续按纯文本渲染（`{text}`），禁止 `dangerouslySetInnerHTML`/`innerHTML`/`outerHTML`/`document.write`/`eval`/`new Function`；API 客户端只允许 `src/api/*` 使用 `fetch(`（禁止 `EventSource`/`XMLHttpRequest`）；无外链资源/外网请求；不把 `jti`/token/完整 PII/原始 payload 渲染到 UI；不把后端 `error` 原始对象/HTML 直接注入。

### 3.5 测试、CI、布局脚本、文档

- 后端测试（`pytest -m "not mysql"` 全绿；不联网/真实 key；SQLite/临时目录；利用 `sqlite_backend`/runtime helper 注入 scripted provider + FakeFixtureClient）：
  - 异步启动：202 形状/角色/401/422/限流；后台执行完成到 `awaiting_approval`（真实 runtime steps/approval_card/audit）；同步 `POST /api/agent/runs` 回归；后台异常→run failed + 安全错误（不悬挂、不崩溃）；执行器关闭/提交失败路径；重复/并发请求互不污染。
  - SSE：Content-Type/格式（`id/event/data` 空行）；连接初始快照（id 0 或最新 step）；步骤按 step_no 重放；`Last-Event-ID` 0/N/未来值跳过已见、只发新步骤；非法 `Last-Event-ID` 400；run 不存在 404；401；稳定态 snapshot→done→关闭；运行中增量 steps/snapshot（用可控/慢 provider 或注入短轮询参数，测试需有超时保护不 flake）；审批/拒绝/reconfirm/过期（GET lazy settle）/resume 后重连得到新 steps 与状态（awaiting_payment/order、rejected 无单、stale→pending 新 quote_version、expired、paused_budget→resume）；**SSE 敏感扫描**：拼接全部原始流文本，断言无测试 key/token/JWT(`eyJ`)/`Bearer`/`Authorization`/`approval_token`/`"jti"`（含步骤 payload 去除）/完整合成 PII（TEST_SHIPPING 的 phone/address/recipient 原文）/原始 model prompt/response；最大流时长/取消清理路径（短超时测试）。
  - `GET /api/eval/summary`：临时 reports dir 构造 minimal 报告 fixture：本地优先/最新选择（generated_at 排序）/CI+Real+RAG 解析/scenarios 与 rag_cases 白名单（把 sentinel secret/answer/prompt 放进报告非白名单字段，断言响应绝不出现）；缺失目录/空目录/损坏 JSON/缺字段回退快照；部分本地+部分快照 `mixed`；`source_label`；401；响应不含绝对路径；快照文件合法且无敏感字段；架构守卫（backend 不 import eval/fixture）。
  - 如 Docker 可用：新增/更新 MySQL 集成用例（至少 async+SSE+approval 流程跑真实 MySQL 8.4 + Redis 7 + fixture + 真实 Chromium）并运行 `pytest -m mysql -q` 全绿；若环境不可用须在 handoff 明确未运行原因。
- 前端测试（`npm run typecheck`、`npm run test`、`npm run build` 全过；不新增依赖）：
  - API 客户端：每个函数路径/方法/头（含角色切换后 `X-Demo-User`）/body；错误归一化（401/403/404/409/422/429/500 非 JSON/network/abort）；不泄漏原始 HTML/堆栈；`queryPolicy`/`eval summary` 映射。
  - SSE 客户端/解析器：分块边界（中文字符/JSON 跨 chunk、CRLF、多行 data、注释心跳）、事件解析与类型校验、坏 JSON 忽略、`Last-Event-ID` 请求头、done 停止、网络中断重连续传（从最后 event id）、abort 取消不重连、不出现 EventSource。
  - App 真实流程（mock fetch + ReadableStream）：创建 run→流式 steps/snapshot→pending 审批卡（员工按钮禁用提示 / 切主管可批准 / 财务只读）→ 批准（发 POST、重连带 Last-Event-ID、新 step+snapshot、结果卡真实订单号/金额/审计 valid、无支付按钮）；拒绝带理由（POST body、rejected 卡、无自动重跑、显式新建采购）；批准 409 stale → stale 卡 → 员工 reconfirm → 新 pending/quote_version；过期倒计时/GET settle → expired；paused_budget → employee resume → 重连；断线显示“正在从上次事件续传…”并恢复；刷新 `?run=` 重建；不存在 run 错误；最近运行真实列表与新建采购；顶栏审计徽标仅 valid 时成功；政策问真实 API loading/grounded/abstain/error/retry；评测视图真实 summary loading/error/retry/本地/snapshot；XSS 字面渲染（任务/商品/引用/答案/拒绝理由/错误消息）无注入 DOM/事件；source guard 更新并验证（`dangerouslySetInnerHTML` 等仍禁止；`fetch(` 仅 `src/api/`；`EventSource`/`XMLHttpRequest` 禁止；无 preview 文案/`PREVIEW_` 残留；无外链 http(s)；依赖精确版本不变）。
  - 布局检查脚本 `scripts/check_frontend_layout.py` 更新为 M5b 版：用 Playwright `page.route` mock `/api/**`（JSON 与 `text/event-stream` 响应模拟空/运行中/待审批/已通过/报价变更/已拒绝/过期/暂停预算/政策回答与拒答/评测本地与回退/错误态；不依赖真实后端/DB/网络，除本地静态资源外不得有外域请求），在 `1440×900`、`1280×800`、`1024×768`、`768×1024` 检查无页面级横向滚动、关键元素可见、评测无 canvas/svg；截图到 `data/frontend-review/m5b/`（gitignored）至少覆盖空状态、待审批、已通过结果、报价变更、政策问拒答、评测、1024/768；实际运行通过并查看截图确认样式未退化。
- 文档：`backend/README.md`（新端点/SSE 协议与事件 schema/Last-Event-ID/边界与限制/`EVAL_REPORTS_DIR`/异步执行限制）、`.env.example`（仅新增占位配置，无 key）、`frontend/README.md`（真实链路架构/API/SSE 重连刷新/角色状态矩阵/测试/布局脚本/移除预览说明）、`docs/handoff/M5b.md`（≤120 行：分支/commits、后端 API/SSE 契约、异步与 SSE 设计/限制、eval summary、前端状态流与恢复、测试/构建/布局结果、偏差/风险、给 M5c 的接口、review 文件）。不改 `docs/project-state.md`、合同、ADR、设计文档、`eval/`。

## 4. 验收（主 Agent 复核）

- [ ] `POST /api/agent/runs/async` 202 快速返回 + 后台执行与同步语义一致；同步端点/既有测试/CI eval 21/21 不回归；后台异常安全落 failed。
- [ ] `GET /api/runs/{run_id}/events` 真实 SSE：持久化 steps 驱动、单调 `id`、`Last-Event-ID` 续传、snapshot/done/心跳/有界关闭/断连清理；无 jti/token/key/完整 PII/原始模型输出；审批/拒绝/reconfirm/过期/resume 全流程经 SSE 正确反映。
- [ ] `GET /api/eval/summary` 本地最新报告优先、缺失/损坏回退脱敏快照、schema 白名单、无绝对路径/敏感数据、不 import eval/fixture。
- [ ] 前端全部移除 M5a 预览数据/预览模式/假状态；真实创建、SSE 流式进度/运行图、审批卡真实状态与角色绑定、批准/拒绝/reconfirm/过期/resume、结果卡真实订单与审计校验、无支付按钮、拒绝不自动重跑、断线续传与刷新恢复、错误中文结构化、政策问答真实 API、评测真实 summary、顶栏诚实状态徽标。
- [ ] 前端 typecheck/test/build 全过；后端 ruff/mypy/unit 全过；真实 MySQL/CI eval/RAG CI 回归（环境允许时）通过；布局脚本 PASS 且截图观感无退化；secret scan exit 0；XSS/source guard 通过。
- [ ] 文档/handoff 更新；未改合同/ADR/设计/gate/eval 场景/`docs/project-state.md`；未新增依赖/迁移；未推远端/未改 main；不打印 `.env`。

## 5. 环境提示

- Windows；Node v24.15.0 / npm 11.12.1；Python 3.14 `uv run ...`（`UV_LINK_MODE=copy`）；`frontend/node_modules` 已安装（M5a 依赖）；Python Playwright + Chromium 已安装。
- Docker 可用于 MySQL 8.4/Redis 7 集成回归（`docker compose -f infra/docker-compose.yml up -d mysql redis`，显式占位 `APPROVAL_SIGNING_SECRET`/`FIXTURE_ADMIN_TOKEN`；测试库 `procurepilot_test`/`procurepilot_fixture_eval`；结束 `down` 保留 volume；不触碰 n8n 容器）。
- 前端手工联调可用 `uvicorn backend.app.main:app --port 8000` + `cd frontend && npm run dev`（Vite `/api` 代理已预留），但**不要**为了验证读取 `.env`/打印 key；自动化测试与布局脚本不得依赖真实模型/外网。
- 结束确保 `git status` 干净、所有变更提交到 `feat/m5b-realtime-workbench`。

## 6. 最终回复（给主 Agent）

≤12 行：分支、commits、后端新增端点与 SSE 事件/ID 语义摘要、eval summary 来源策略、前端真实链路/恢复摘要、测试/构建/布局脚本/MySQL/CI 结果、偏差/未运行/风险、重点 review 文件；不贴大段代码/日志/密钥。
