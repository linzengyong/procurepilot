# M2a 任务卡：Agent Runtime 核心（LangGraph + DeepSeek + PolicyEngine + 工具/浏览器 + Checkpoint/预算 + 扩展缝）

- 里程碑：M2 前半（M2 拆为 M2a 核心运行时 / M2b 评测 5 条新场景 + Real 验收 + Gate 冻结）
- 分支：`feat/m2a-agent-runtime`（从 `main` 创建；不推送、不改 `main`）
- 负责人：opencode subagent（实现）/ 主 Agent（review）/ 项目所有者（最终 review）
- 状态：In Progress
- 前置：M1（M1a + M1b1 + M1b2）已合并到 `main`（`ae65069`）

## 1. 目标

交付 ProcurePilot 的有界采购 Agent **运行时核心**，替换 `backend/model/` 占位并在真实 fixture 页面上运行：

- **LangGraph 多步 loop**：`observe → plan → validate → act → verify → recover → finish`（状态图 + 条件路由 + 循环/恢复有界）；
- **DeepSeek `deepseek-flash`** 真实模型 Provider（结构化输出 + 工具调用；实测 thinking/non-thinking 配置；有限重试/失败降级），默认模型 ID 必须是 `deepseek-flash`；
- **确定性 PolicyEngine**：预算/品牌白名单/保修/数量=1/审批阈值/允许域名/副作用策略；版本化 `policy_version=v1`；权威规则来自 `policy_v1` 契约，不由 LLM 决定；
- **工具契约与注册表**：`ToolSpec`/`ToolResult`/`ToolSource`/`ToolRegistry` + `LocalToolSource` + 真实 Playwright 浏览器工具（`browser_observe/act/extract/wait/verify`）+ 业务只读/草稿工具 + 提交工具元数据（仅 Tool Gateway 在审批后调用，LLM 不可直接调用）；
- **预算**：步数/工具调用/token/时间/成本估算；超限 → `paused_budget` + checkpoint；`POST /api/agent/runs/{id}/resume` 重新 observe 后继续；
- **官方 LangGraph checkpointer**：`langgraph-checkpoint-mysql`（MySQL 8.4，`.setup()`，每步 checkpoint，跨 app 实例可恢复）；
- **扩展缝（ADR 0004）**：`ToolSource`/`ToolRegistry` + `LocalToolSource` + `FakeRemoteToolSource` 契约测试；`AutomationEventSink`（Null/JSONL）+ 事件 schema；`eval/report.json` 稳定 `schema_version` 契约不破坏；
- **新运行时 API**（复用现有 run/steps/approvals/audit 模型与 M1 审批/提交/对账安全核心）：`POST /api/agent/runs`、`POST /api/agent/runs/{run_id}/resume`；`POST /api/runs` 脚本化切片保持兼容。

**M2a 范围边界**：Agent graph 完成到 `awaiting_approval`（创建草稿 + pending 审批，复用 M1 `POST /api/approvals/{id}/approve|reject` 完成提交/验证/拒绝；M3 再把审批交接替换为 LangGraph `interrupt()` 并把审批后复检/对账纳入图）。**M2b 再做**：5 条新 eval 场景（真实 headless Chromium + fake/scripted LLM + MySQL/Redis）、`eval/gate.yaml` 冻结、全套 `--mode real`/真实 DeepSeek 完成采购的验收脚本与汇总、30 条中的第 10 条等。

## 2. 必读输入

- `docs/mvp-contract.md` §5/§8/§9/§11（M2 行）
- `docs/tasks/M0-M8.md` M2 全部交付/验收
- `docs/adr/0001-tech-stack.md`、`docs/adr/0003-agent-state-machine.md`、`docs/adr/0004-extension-seams-mcp-n8n.md`
- `docs/design/security-contract.md`、`docs/design/eval-protocol.md`
- `docs/handoff/M1b1.md`、`docs/handoff/M1b2.md`、`backend/README.md`、`fixture/README.md`、`eval/README.md`、`AGENTS.md`
- `backend/app/service.py`（`create_run` 的 draft/approval 落库语义、`approve`/`reject` 对 run/result/approval 的读取约定）、`backend/app/factory.py`、`backend/app/config.py`、`backend/app/fixture_client.py`、`backend/agent/state_machine.py`
- `fixture/data/policy_v1.json`、`fixture/data/seed_v1.json`、`fixture/app.py` 页面路由与 `data-testid`
- 本任务卡

## 3. 依赖（人类已批准；只加这些，不加 MCP/Langfuse/OpenAI SDK 等）

- 运行时依赖：`langgraph`、`langgraph-checkpoint-mysql>=3.0.0`（官方 saver，MySQL 8.4；ADR 0003 指定）、`playwright`、`langchain-core`（如直接 import 则显式声明；MIT）。DeepSeek 用已有 `httpx` 直连 OpenAI 兼容 API，不引入 `openai`/`anthropic` SDK。
- 本地安装 Chromium：`uv run playwright install chromium`（Windows 本地）；CI 对应 job 增加 `uv run playwright install --with-deps chromium`（见 §7）。
- 不安装 `mcp`、不启动/依赖 n8n、不引入 RAG/Chroma、前端、OpenAI/Anthropic SDK；不新增其他依赖。

## 4. 范围（必须交付）

### 4.1 配置（`backend/app/config.py`）

- 新增（均可从 env/`.env` 读取，`.env` 已有真实 `DEEPSEEK_API_KEY`，**禁止读取/打印/提交/写日志/写报告明文 key**）：
  - `deepseek_api_key: str = ""`（仅内存传给 provider；不参与 repr/log/异常/handoff；空时 M1 功能仍可启动；runtime 真实调用缺 key 时结构化错误，不崩溃启动）；
  - `deepseek_base_url: str = "https://api.deepseek.com"`、`deepseek_model: str = "deepseek-flash"`（必须校验/默认官方 ID；不得出现 `deepseek-chat`/`deepseek-flask`）、`deepseek_thinking: str = "disabled"`、`deepseek_timeout_seconds`、`deepseek_max_retries`；
  - `max_tool_calls_per_run: int = 60`、`max_cost_cny_per_run: float`（成本估算上限，可配；`0`/未启用按不限制或保守默认，文档写清）；
  - `automation_event_sink: Literal["null","jsonl"] = "null"`、`automation_event_log: str = "./data/automation/events.jsonl"`；
  - `fixture_base_url` 已有；浏览器 exact origin allowlist 由它派生（scheme+host+port，默认 `http://localhost:8100`/`127.0.0.1` 对应 host 需一致，测试传实际 fixture 地址）。
- 现有 `MAX_STEPS`/`MAX_TOKENS_PER_RUN`/`MAX_SECONDS_PER_RUN`/`RATE_LIMIT_*` 保持语义；`.env.example` 补新增占位注释（不得出现真实 key）。

### 4.2 模型层（`backend/model/`，替换占位；遵守 `app → agent → model` 单向）

- `ModelProvider` 协议/接口 + `DeepSeekProvider`（httpx 直连，OpenAI 兼容 `/chat/completions`；支持 `deepseek-flash` 的结构化输出与工具调用），另提供供测试/CI 注入的 fake/scripted provider（可放测试 helper 或 `backend/model/fake.py`，不联网）。
- 请求：模型 ID `deepseek-flash`；system/user 消息须把页面/工具内容标记为不可信数据，不把页面文本当指令；**审批 token/签名密钥/API key 永不进入 prompt、工具参数、日志、steps/audit、报告**。
- 结构化输出：用 JSON schema/严格 Pydantic 解析提案（如 `merchant_id/sku/qty/rationale`）；解析失败视为模型错误并进入有限恢复/失败，不伪造成功。
- 工具调用：按工具 schema 发送 tools / 解析 tool_calls + 文本 + `usage`（prompt/completion/total tokens），记录模型名/延迟/usage 到 run usage；实际工具执行仍由 ToolRegistry + PolicyEngine 校验。
- thinking 配置：`DEEPSEEK_THINKING=disabled` 时按真实 API 实测的正确参数关闭思考（或按官方文档/响应验证）；在 handoff 记录实测请求参数与结果（**不记录 key/完整响应敏感内容**）。若默认 base URL 需 `/v1` 或额外字段，实测后兼容。
- 重试/降级：仅对只读模型调用做有限重试（超时/连接错误/429/5xx，指数或固定短退避，受 `deepseek_max_retries` 限制）；4xx 参数/鉴权错误不重试；超时/失败结构化返回，不打印 key。
- 成本估算：按可配单价或默认估算记录 `estimated_cost_cny`（在 usage/报告字段；无单价可 `null`/0 估算，文档写清；未采集指标不伪造）。

### 4.3 确定性 PolicyEngine（`backend/agent/policy.py` + 版本化规则文件）

- 规则来源：后端自带 `policy_v1` 规则文件（建议 `backend/agent/policies/policy_v1.json`，不得运行时 import `fixture`；测试对比 `fixture/data/policy_v1.json` 保证规则一致）；`policy_version="v1"` 写入 run。
- 规则（v1）：`budget_limit_cny=4000.00`、`brand_whitelist=[Aurora,Nova,Lumen,Kestrel]`、`warranty_min_months=12`、`max_quantity_per_order=1`、`default_quantity=1`、`approval_required_for_all_irreversible=true`、`approval_threshold_cny=0.00`。
- 行为：
  - `evaluate_offer(offer)`：金额（两位小数字符串/Decimal，不用 float 比价）、品牌、保修、库存、数量规则；返回 `allowed/reasons/policy_version`；seed v1 的合规集合为 `NS-A1`、`NS-L5`、`SM-L7`，拒绝超预算/非白名单/短保修/缺货（如 `NS-F8`）等；
  - `validate_tool_call(spec, arguments, context)` / `validate_proposal(proposal, offers)`：未知工具拒绝；`read_only` 允许；浏览器/请求 URL 必须 exact origin 在白名单（拒绝 `file:`/`data:`/`javascript:`/未知域名）；数量必须=1；品牌/预算/保修/库存/商户合法；`reversible_write`（如创建草稿）需策略校验通过；`irreversible_write`（`submit_order`）在模型/运行时阶段一律拒绝（仅审批后的 Tool Gateway 可执行）；模型不能决定数量/预算/商户/是否批准；
  - LLM 工具列表不暴露 `submit_order`（或暴露也被 policy 拒绝且测试证明无法绕过）；证据从确定性输出/单元测试。
- 副作用分类元数据：`reversibility: read_only|reversible_write|irreversible_write` × `idempotent: bool`；按契约 §8.1 映射审批/重试策略；`submit_order` 标记 `irreversible_write`（fixture 侧幂等键兜底，仍需审批）。

### 4.4 工具契约、注册表与浏览器/业务工具

- `backend/agent/tools.py`（或同级模块）与 `backend/integrations/`（实现 ADR 0004 接口）：
  - `ToolSpec` 必带：`name、description、input_schema、side_effect/reversibility、idempotent、source、transport、permissions`（可含 `approval_required`）；`ToolResult` 结构化（ok/data/error，无密钥/token）。
  - `ToolSource` Protocol（`name/transport/list_tools/call`）、`ToolRegistry`（`register` 拒绝重名/非法 source；`list_tools`；`call` 路由）；`LocalToolSource` 封装本地工具；`FakeRemoteToolSource` 用于契约测试（测试侧或测试 helper），证明注册第二个 source 后无需改 Agent/Policy 即可 list/call。
  - `ToolExecutor`/gateway 边界：调用前过 PolicyEngine；工具错误结构化返回（不抛裸异常泄露内部），由 graph `recover` 处理。
- 真实 Playwright 浏览器工具（同步或异步自选，但必须可在同步 FastAPI 路由/测试中稳定工作；每 run/resume 独立 BrowserContext，结束关闭，页面不泄漏）：
  - `browser_observe`：允许 origin 内导航/读取当前页，返回 `{url,title,snapshot_id/version,text_summary,refs}`（refs 绑定快照版本，供 act 使用；页面文本标记 untrusted）；
  - `browser_act`：`click`/`fill` 等受限动作，引用当前快照 ref；ref 过期/不存在 → 结构化 `stale_ref/invalid_ref`；禁止 `file:`/未知 origin/弹窗/下载/新页；`checkout-submit` 不经过审批 token 不得由 agent 浏览器工具直接触发（fixture 本身也 403）；
  - `browser_extract`：从 fixture 搜索/详情页提取结构化商品（merchant_id、sku、name、brand、price 两位小数字符串、stock、lead_time_days、warranty_months、rating、specs、review_summary、source_url），字段缺失/解析失败 fail-loud；
  - `browser_wait`：等待 selector 状态（visible/hidden/attached），有界 timeout_ms（上限，如 5000ms）；
  - `browser_verify`：只读校验当前页 URL/title/data-testid 文本/元素存在，返回布尔+证据；
  - 浏览器工具本身不执行订单提交；审批 token 永远不注入页面/LLM。
- 业务工具（`LocalToolSource`）：
  - 只读：`get_draft(draft_id)`、`get_order(order_id 或 idempotency_key)`（经 FixtureGateway 协议，agent 层不 import app/fixture；app 层注入实现）；
  - 草稿：`create_draft`（reversible_write，策略校验后调用 fixture `POST /api/drafts`）；
  - 提交：`submit_order` 工具元数据存在（irreversible_write），仅 Tool Gateway/审批服务在审批通过后执行（M1 现有 `service.approve` 路径保持安全不变）；模型工具列表不包含它。
- Playwright 真实浏览器测试（新 marker `browser`，本地需装 Chromium；无 MySQL 依赖，可启动真实 fixture 应用 + 临时 SQLite/uvicorn 线程或用真实商城页面）：覆盖 observe/extract 双商城搜索页、act fill/click 搜索/详情、stale ref 拒绝、未知 origin/协议拒绝、弹窗/download/新页不产生副作用、wait/verify、context 关闭无泄漏。

### 4.5 LangGraph Runtime + 预算 + Checkpoint + Resume + 新 API

- Graph（`backend/agent/runtime.py`/`graph.py` 等，LangGraph `StateGraph`；状态 TypedDict/Pydantic；不把 graph 定义成通用 YAML 引擎；节点逻辑清晰可测）：
  - 节点/路由：`observe → plan → validate → act → verify → recover → finish`（实际节点名与路由清晰；条件边绑定 `max_steps`/recovery 次数，防无限循环）。
  - `observe`：每次执行（包括 resume 后）**重新创建浏览器会话并重新观察** NorthShop/StarMall fixture 搜索页（如 `/{store}?q=手机`，用真实 browser_observe/extract 工具），得到含来源 URL/时间戳/快照版本/observation_hash 的候选报价；截断/不可信数据标记；页面不可达/解析失败走 recover/失败，不伪造候选。
  - `plan`：调 ModelProvider（真实 DeepSeek 或注入 fake/scripted），输入任务、不可信候选数据（带 source/观察版本）、policy 摘要/预算剩余；输出严格提案（merchant_id/sku/qty/rationale 等）；记录 token usage/延迟/模型名/thinking 配置到 usage/steps；模型输出不可信，仅作提案。
  - `validate`：确定性 PolicyEngine 复核提案与候选（品牌/预算/保修/库存/数量/白名单/工具副作用）；通过进入 `act`；不通过记录拒绝原因/审计，进入 `recover`（带拒绝反馈给模型重试，受恢复次数/步数预算约束，最终失败不创建草稿）。
  - `act`：通过 LocalToolSource 调 `create_draft`（fixture `POST /api/drafts`），然后持久化 run/draft/approval（与 M1 `create_run` 同语义：Approval pending、`action=submit_order`、`payload_hash/quote_version/amount_cents/expires_at`、step/audit `draft_created/approval_requested`）；状态机 `planning → awaiting_user_confirmation → awaiting_approval`（M2 headless 自动确认；无交互确认端点，文档写清）。
  - `verify`：只读回查 fixture 草稿 `GET /api/drafts/{id}`（业务只读工具）并校验 `idempotency_key/payload_hash/quote_version/expected_total` 与落库审批一致；不一致 → `recover`/failed，不进入审批；一致 → finish。
  - `recover`：有限恢复（模型错误/结构化解析失败/工具临时错误/策略拒绝重规划/草稿验证失败），记录恢复原因与次数；超过上限或不可恢复 → `failed`（不伪造成功、不创建订单）；预算耗尽 → `paused_budget`（见下）。
  - `finish`：写最终 step/audit/usage/stop_reason；`awaiting_approval` 返回 `approval_id`；不把 `awaiting_approval` 包装成 completed；不执行订单提交。
- 新 API（`backend/app/routes.py` + 新 runtime service/module，复用 models/audit/state_machine/FixtureClient/Approval 逻辑；避免继续膨胀 `service.py`，保持 M1 安全核心不动或仅做最小共享抽取）：
  - `POST /api/agent/runs`（employee）：请求 `{task, shipping?, invoice?, budget?}`；可选 `budget` 只能**下调**（相对于服务端 `Settings` 上限，超上限 422/403 结构化错误；至少 `max_steps/max_tokens/max_tool_calls/max_seconds/max_cost_cny` 可覆盖）；同步执行 graph 至 `awaiting_approval` / `paused_budget` / `failed`；返回 `run_id/task_state/run_status/stop_reason/approval_id?/recommendation/draft?/usage/steps?`（与 README 一致）；员工限流复用/新增 scope；run 可用现有 `GET /api/runs/{id}` 查询；无审批 token 明文。
  - `POST /api/agent/runs/{run_id}/resume`（employee）：仅允许 `paused_budget`（其他状态 409 `run_state_conflict` 结构化错误）；可选新预算窗口（默认服务端上限，只能 ≤ 上限）；从 MySQL checkpointer 加载该 `run_id` 最新 checkpoint，状态机 `paused_budget → planning`，**先重新 observe**（新浏览器会话，不恢复页面）再继续；累计 usage 保留并记录 resume step/audit；成功后进入 `awaiting_approval` 或再次 `paused_budget/failed`；不重复创建草稿/审批（若已存在则复用/拒绝，防重复审批行）。
  - 运行产生的 pending approval **必须能被现有** `POST /api/approvals/{id}/approve|reject` 正确处理（manager 身份、token、fixture 提交/验证/对账/审计完全沿用 M1）；runtime 不得绕过或削弱审批/幂等/对账。`POST /api/runs`（M1 脚本切片）行为/测试/eval 保持兼容。
  - 运行期间异常必须结构化落库 `failed`（或 `paused_budget`），不泄露密钥/PII/token；失败/未知不包装 completed。
- 预算（`backend/agent/budget.py` 或等价）：
  - 统计并强制：`steps`（graph 节点/动作步数）、`tool_calls`、`tokens`（provider usage）、`seconds`（单调时钟，含模型/浏览器/工具耗时）、`estimated_cost_cny`（如启用上限）；每步/每次模型/工具调用前检查，达到上限在安全点停止 → `paused_budget` + checkpoint + `stop_reason=budget_exhausted`（或明确原因），**不得创建草稿/审批/订单后再超限**（除非已停在 awaiting_approval）；usage 写入 run/steps 摘要。
  - resume 授予新预算窗口但仍受服务端上限约束；累计用量与窗口用量区分记录，文档写清。
- Checkpoint（官方 `langgraph-checkpoint-mysql`）：
  - 使用官方 saver（同步/异步按包实际 API；ADR 优先异步实现；不得自研 saver）；在 MySQL 8.4 同库不同表执行 `.setup()`（幂等，放 app factory/runtime 启动或明确初始化步骤；测试需验证建表）；checkpoint 每步/节点持久化（`thread_id=run_id` 或明确映射），包含恢复所需状态（预算累计、提案、观察/来源摘要、拒绝原因、是否已创建 draft/approval 等）；**重放/恢复必须幂等**：已创建草稿/审批时 resume 不重复创建。
  - 跨进程/新 app 实例 resume 必须可用（MySQL 持久化，不依赖内存变量）；`InMemorySaver` 只能用于纯单元测试。
  - 安全：checkpoint 表不写 approval token/API key；PII 说明见 §6。

### 4.6 扩展缝（ADR 0004）

- `backend/integrations/`：`ToolSource`/`ToolRegistry`（可与 4.4 复用/导入）、`AutomationEvent`（Pydantic，字段 `event_id/type/occurred_at/run_id/payload`，`type ∈ run.started/run.completed/run.failed/approval.required/approval.resolved/eval.completed`）、`AutomationEventSink` Protocol、`NullEventSink`、`JsonlEventSink`（追加写 JSONL、自动建目录、不落密钥/token/完整 PII）；`JsonlEventSink` 失败不影响业务主流程（记录 warning）。
- 接入：runtime 至少发 `run.started`、`approval.required`（finish awaiting_approval）、`run.failed`；现有审批/拒绝路径可发 `approval.resolved`、`run.completed`（若与 service 边界最小侵入；至少 runtime 事件完整、schema 单测 + JSONL 单测 + 无密钥/PII 测试）。Default `NullEventSink`（`AUTOMATION_EVENT_SINK=null`），`.env` 可配 `jsonl`。
- `eval/report.json` 稳定契约：保持 M1b2 报告 `schema_version: "1.0"` 与现有字段/测试兼容（M2b 再扩展新场景证据）；不破坏 `eval/report.py`/`tests/eval`。

### 4.7 测试与 CI

- 单元（`pytest -m "not mysql"`，无外网/无真实 key；浏览器测试用真实 Chromium，标 `browser` marker 但仍默认运行）：
  - PolicyEngine：合规/超预算/非白名单/短保修/缺货/qty!=1/未知工具/越权 origin/不可逆无审批/LLM 提 `submit_order` 拒绝；规则与 fixture policy v1 一致；副作用元数据。
  - ToolRegistry/ToolSource：Local + FakeRemote 注册/列举/调用/重名拒绝；schemas；`submit_order` 不在模型工具列表且无法绕过。
  - Playwright 浏览器工具（marker `browser`，真实 fixture 页面）：observe/extract 双店、act/search/fill/click、stale ref、未知 origin/协议/popup/download/new page 拒绝、wait/verify、context 关闭。
  - ModelProvider：httpx MockTransport 覆盖 `deepseek-flash` 请求/鉴权/thinking/tools/结构化输出/usage/429/5xx/超时重试/4xx 不重试/解析失败；key 不出现在日志/异常/repr；scripted/fake provider 可注入错误/token usage。
  - Runtime graph（fake model + fake browser/business tools + InMemorySaver）：happy 路径节点顺序 observe→plan→validate→act→verify→finish、awaiting_approval；policy 拒绝→recover→重规划上限→failed；预算 steps/tool_calls/tokens/seconds 各自耗尽→paused_budget 且无草稿/审批/订单；resume 从 paused_budget 重新 observe 后成功；模型/工具临时错误恢复；草稿 verify 不一致失败；无无限循环。
  - AutomationEventSink Null/JSONL schema + 无敏感信息；`tests/backend/test_scripted_architecture.py` 更新守卫：允许 `backend/agent`/`backend/model` import 已批准的 `langgraph`/`playwright`/`langchain_core`，继续禁止 backend import `fixture`/`eval`/`mcp`/`n8n`/`openai`/`anthropic`/`chromadb`；`model` 不再要求只有 `__init__.py`，`rag/` 仍不存在；`gateway/` 若未实现仍不存在（M4）。
- 真实浏览器 + MySQL 8.4 + Redis + fixture 集成（`@pytest.mark.mysql`，`TEST_DATABASE_URL`/`TEST_REDIS_URL`，真实 fixture 应用可选 `TEST_FIXTURE_DATABASE_URL` 独立 schema/临时 SQLite，不共享 backend schema）：
  - `langgraph-checkpoint-mysql` `.setup()` 在 MySQL 8.4 建表；runtime happy（fake DeepSeek + 真实 Playwright + 真实 fixture + MySQL/Redis）→ `awaiting_approval`、steps/audit/draft/approval 正确、checkpoint 行存在；随后现有 manager `POST /api/approvals/{id}/approve` → `awaiting_payment`、fixture 仅 1 单、双审计链 valid；reject 路径 → `rejected`、0 单；runtime 不绕过审批。
  - 预算耗尽 → `paused_budget` + checkpoint 落库、无 draft/approval/order；销毁并重建 app 实例后 `POST /api/agent/runs/{id}/resume`（提高预算窗口但 ≤ 服务端上限）→ 新浏览器会话**重新 observe**（步骤证据）→ `awaiting_approval`；无重复草稿/审批；审计链 valid。
  - 角色错误（employee 才能建/恢复，manager/finance 403；未知用户 401）、预算超上限请求 422/403、非 paused_budget resume 409、fixture 不可用/异常结构化失败、无密钥/token 入 DB 日志响应（对 runtime 相关表/步骤/审计/事件检查）。
- CI（`.github/workflows/ci.yml`）：在运行浏览器测试的 job（`lint-type-unit`/`backend`/`mysql-integration`，按实际测试分布）加 `uv run playwright install --with-deps chromium`（或等价只装 chromium）；确保 `eval-ci` 仍 5/5（M2b 再扩 10 条）；`docker-build` 保持 backend/fixture 镜像可构建（Docker 镜像内 Chromium 见 §6 限制，不在本轮大改 Dockerfile）。
- **真实 DeepSeek 手动验证（不进 CI）**：实现后用本地 `.env`（`DEEPSEEK_API_KEY` 已提供）运行一个最小真实探针（可加 `scripts/real_model_probe.py`，只打印 model、耗时、usage、结构化解析是否成功、工具调用是否成功；**绝不打印 key/Authorization/完整请求头/完整响应正文**），验证 `deepseek-flash` 结构化输出与工具调用可用、thinking 配置实测；若网络/API 报错，记录安全错误信息（状态码/error type，不含 key）为阻塞项，不得伪造成功。不要提交 `.env` 或任何密钥；handoff/报告只写脱敏结果。

## 5. 非目标（不要做）

- 不做 RAG/Chroma/EmbeddingProvider/模型调用层档位优化（M4）；不做 React/SSE/审批卡 UI（M5/M3）；不做 LangGraph `interrupt()` 审批交互（M3）；不做 30 条场景/5 条新场景 eval runner/真实验收脚本（M2b）；不做完整 Prompt Injection 防线/弹窗/延迟/越权域名全套场景（M3，M2 只做基础边界与工具校验）；不做 MCP/n8n 实现；不启动 n8n。
- 不改 `docs/mvp-contract.md`、`docs/adr/*`、`docs/design/*`、`fixture/` 核心逻辑/安全语义；不改 M1 既有 API 行为/安全不变量/审批 token 契约；不放宽既有测试；不推送、不改 `main`。
- 不把模型输出/页面文本当作数量/预算/审批决定；不把失败/未知包装为成功；不自动重试不可逆提交。

## 6. 环境/安全/限制说明

- 当前 `main` 工作树干净，`.env` 已在仓库根且被 gitignore；**只允许通过 `Settings`/环境变量加载，不直接 `Get-Content .env` 打印/粘贴**；提交前 secret scan 必须通过且不含真实 key。
- 本机 Docker Desktop 可用；验证时按需 `$env:APPROVAL_SIGNING_SECRET='dev-only-approval-secret-change-me'; $env:FIXTURE_ADMIN_TOKEN='dev-only-change-me'; docker compose -f infra/docker-compose.yml up -d mysql redis`，fixture 独立库 `procurepilot_fixture_eval` 已存在；`procurepilot_test` 存在；测试会删表勿指开发库；结束后如启动 compose 则 down（保留 volume），n8n 容器勿动。
- 本地 Playwright 需 `uv run playwright install chromium`；确认 Chromium 可启动（如缺系统依赖需说明）。
- PII/checkpoint 说明：demo/fixture 数据为合成；runtime graph 状态可能需要恢复用输入（shipping/invoice），不得写入 steps/audit/logs/report/事件；如 checkpoint 表包含运行输入，handoff 明确记录并在 README 标注“仅合成演示数据，生产需加密/保留策略”。
- Docker backend 镜像暂不安装 Chromium browser binary（仅 Python 包会被安装；`/api/agent/runs` 在容器内运行浏览器需后续 M2b/M6 或单独说明），不要为本轮大改 Dockerfile；确保现有 compose 构建/启动仍健康（M1 API 可用）。

## 7. 交付与 handoff

1. 在 `feat/m2a-agent-runtime` 提交（Conventional Commits，可多个；不要推送）。
2. `docs/handoff/M2a.md`（≤90 行）：分支/commit、交付摘要/文件清单、新增依赖及版本、真实 DeepSeek 探针结果（脱敏）、真实运行命令与结果（ruff/mypy/unit+browser/MySQL/secret scan/compose 如适用）、关键决策/偏差、未完成/风险/给 M2b 的接口（fake model/scripted provider、runtime API、eval 需要支持的 evidence/actions）、主 Agent 重点 review 文件。
3. 更新 `backend/README.md`（新配置、runtime API、graph 节点/预算/checkpoint/resume、工具/Policy、限制）、`AGENTS.md` 命令（Playwright/browser marker）、`.env.example` 如新增配置；不改合同/ADR/设计。
4. 最终回复主 Agent ≤15 行：分支、commit、handoff 路径、真实测试/DeepSeek 探针结果、未运行项/阻塞、重点 review 文件。不要贴大段代码/日志/密钥。

## 8. 验收（主 Agent 复核）

- [ ] 依赖仅新增已批准项；ruff/mypy（含 `backend/agent`、`backend/model`、`backend/integrations`、tests）通过；secret scan 通过。
- [ ] PolicyEngine 硬规则/副作用/防越权测试通过；规则与 policy v1 一致。
- [ ] ToolRegistry + Local/FakeRemote 契约测试通过；真实 Playwright 浏览器工具（真实 Chromium + fixture 页面）测试通过；无 mcp/n8n。
- [ ] LangGraph graph 节点/路由/循环上限清晰；fake model 下 happy/policy 拒绝/预算暂停/恢复/错误路径测试通过。
- [ ] `langgraph-checkpoint-mysql` `.setup()` + MySQL 8.4 checkpoint/resume 跨 app 实例测试通过；resume 重新 observe 且不重复创建 draft/approval。
- [ ] Runtime API 创建的 pending approval 能被现有 M1 approve/reject 正确处理（1 单/0 单、审计链 valid、无绕过）；M1 既有测试与 eval 5/5 兼容。
- [ ] AutomationEventSink Null/JSONL + 事件 schema/无敏感信息测试；无真实 key/token/PII 入 steps/audit/logs/事件/报告/handoff。
- [ ] 真实 DeepSeek `deepseek-flash` 探针（结构化 + 工具调用 + thinking 配置）实测结果记录（无密钥）；如失败明确阻塞原因。
- [ ] handoff 清晰，M2b 能接着扩展 5 条新 eval 场景 + Real 验收 + 冻结 gate。
