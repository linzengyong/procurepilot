# M3a 任务卡：安全核心（LangGraph `interrupt()` 审批交接 + 审批卡 + Tool Gateway + TOCTOU/重新确认 + 注入/浏览器边界）

- 里程碑：M3 前半（M3 拆为 M3a 安全核心 / M3b 评测场景与 CI/Real 验收）
- 分支：`feat/m3a-safety-core`（从 `main` 创建；不推送、不改 `main`）
- 负责人：opencode subagent（实现）/ 主 Agent（review）/ 项目所有者（最终 review）
- 状态：In Progress
- 前置：M0/M1/M2 已合并到 `main`（当前 `main` HEAD 为 M3a 任务卡提交）
- 后续：M3b 在 M3a 接口之上补新增 eval 场景、probe/check 扩展、CI 16/16 与 Real 回归；**本任务卡不做新 eval 场景**

## 1. 目标

在现有 M1/M2 安全契约与 LangGraph runtime 之上，把 headless 审批交接替换为真正的 `interrupt()` 审批 gate 与审批卡数据，并补齐 M3 安全核心：

- **审批 gate**：runtime 在 `awaiting_approval` 处通过 LangGraph `interrupt()` 挂起并暴露审批卡；approve/reject/超时默认拒绝/重新确认都能正确恢复/推进 graph；M1 脚本 run 保持兼容。
- **审批卡数据**：动作/目标/参数/副作用/页面摘要/预期结果/金额/`quote_version`/`expires_at`；只含脱敏信息，不含审批 token/密钥/完整 PII；在 runtime 响应、`GET /api/runs/{id}`、`GET /api/approvals/{id}` 可见。
- **Tool Gateway**：抽取审批 token 签发、提交前校验/消费与 fixture 提交注入；fixture 服务端仍独立校验签名/绑定/一次性；token 永不进入 LLM、页面/浏览器上下文、日志、audit、steps、events、API 响应。
- **审批后复检 + 重新确认**：提交前只读复检 fixture draft；不一致不提交、标 stale 回 `awaiting_user_confirmation`；新增同 run 重新确认端点生成新草稿/新幂等键/新待审批并用新审批完成；fixture 条件提交 409 仍为最终兜底。
- **超时拒绝**：待审批过期默认拒绝，无 approve 调用也能通过读取（GET）落定拒绝并恢复 graph；`approve` 过期仍 409。
- **Prompt Injection 纵深防御**：页面/提取内容 untrusted 标记，隐藏文本/零宽字符/指令覆盖模式检测（仅安全信号，不存原恶意文本），`injection_detected` 审计/step；PolicyEngine 对越权数量/预算/商户/域名/协议/工具继续确定性拒绝。
- **浏览器边界**：exact origin（scheme+host+port）+ 逐跳重定向/子资源 route 阻断（不发出外部请求）+ popup/download/new tab 阻断且无副作用 + 独立 BrowserContext 隔离 + 禁用协议 + 过期 ref/未知 ref 完整测试。
- **审计关联**：保持 append-only hash chain 与串行写入；backend 审计事件补齐关联键 `approval_id`/`idempotency_key`/`quote_version`（并保留 `payload_hash`/`jti`），可与 fixture 审计关联；不记 token/密钥/完整 PII。

**非目标**：不新增 eval 场景/不改 `eval/scenarios`（M3b）；不做 React/SSE/前端（M5）；不做 RAG/模型调用层（M4）；不做 30 条/完整 Real Gate（M6）；不做 MCP/n8n；不引入新依赖；不改 `docs/mvp-contract.md`、`docs/adr/*`、`docs/design/*`、`eval/gate.yaml` 阈值。

## 2. 必读输入

- `docs/project-state.md`、`docs/mvp-contract.md` §5/§8/§9/§11 M3、`docs/tasks/M0-M8.md` M3
- `docs/adr/0003-agent-state-machine.md`、`docs/adr/0004-extension-seams-mcp-n8n.md`
- `docs/design/security-contract.md`（全部，尤其 §3/§4/§5/§6/§7/§8）
- `docs/handoff/M2a.md`、`docs/handoff/M2b.md`、`docs/tasks/M2b-eval-real-acceptance.md`（风格参考）
- `backend/README.md`、`fixture/README.md`、`eval/README.md`、`AGENTS.md`
- 代码：`backend/agent/runtime.py`、`backend/agent/browser.py`、`backend/agent/policy.py`、`backend/agent/approval.py`、`backend/agent/redaction.py`、`backend/agent/canonical.py`、`backend/agent/scripted.py`、`backend/agent/state_machine.py`、`backend/app/service.py`、`backend/app/runtime_service.py`、`backend/app/routes.py`、`backend/app/factory.py`、`backend/app/models.py`、`backend/app/audit.py`、`backend/app/fixture_client.py`、`backend/app/schemas.py`、`backend/migrations/versions/0001_initial_schema.py`
- fixture：`fixture/app.py`、`fixture/service.py`、`fixture/chaos.py`、`fixture/security.py`、`fixture/models.py`、`fixture/templates/base.html`、`fixture/templates/checkout.html`
- 测试：`tests/backend/test_agent_runtime_unit.py`、`tests/backend/test_agent_runtime_mysql.py`、`tests/backend/test_browser_tools.py`、`tests/backend/test_api_unit.py`、`tests/backend/test_mysql_integration.py`、`tests/backend/helpers.py`、`tests/backend/runtime_fakes.py`、`tests/fixture/*`、`tests/eval/test_mysql_integration.py`
- 本任务卡

## 3. 范围（必须交付）

### 3.1 Fixture 增量（只做加法，保持既有安全语义/测试不变）

1. **新 chaos `quote_version_changed_after_approval`**（`fixture/chaos.py` `API_SCENARIOS`）：
   - 在 `submit_order` 已通过 token 签名/绑定、draft 存在、请求 `quote_version` 快照存在、`idempotency_key` 与 draft 匹配之后触发（与 `price_changed_after_approval` 同阶段但仅改报价版本、不改价格/商品）。
   - 把该 draft 的当前 `quote_version` +1（不新增请求版本的 `DraftQuote`，不改变总价/单价）；随后的条件检查返回 `409 quote_version_mismatch`，不创建订单、不消费 token，并按现有 `_reject_submit` 写 fixture 审计（`quote_version_mismatch`）。
   - **一次性/单次消费**：触发后自动从 chaos 状态移除该 chaos（或等价的一次性标记），使同一场景中后续重新确认产生的新 draft 再次审批时不再触发；对无效/绑定失败/重放请求不得触发或写 `quote_version_mismatch`。`fixture` 既有 `price_changed_after_approval` 行为/审计次数保持不变。
   - 不改 `SCENARIO_ORDER` 已有名称语义；更新 `fixture/README.md` chaos 列表与测试。
2. **新端点 `POST /api/drafts/{draft_id}/reconfirm`（fixture 端）**：
   - 只读旧 draft 的 payload（shipping/invoice 内部字段），以**当前**商品价格/库存/政策重新创建一个全新 draft（新 `draft_id`、新 `idempotency_key`、`quote_version=1`、新 `payload_hash`、新 `expected_total`）；不创建订单、不签发/消费审批 token。
   - 旧 draft 不存在 → 404 `draft_not_found`；商品缺货/超数量等按 `create_draft` 既有结构化错误；fixture 审计追加 `draft_reconfirmed`（details 只含 draft_id/merchant/sku/qty/价格/脱敏 shipping/invoice，**不含完整 PII/token**）。
   - 返回与 `POST /api/drafts` 相同的 `DraftResponse`（不含原始 shipping/invoice）。
   - `FixtureGateway`/`FixtureClient`/测试 `FakeFixtureClient` 增加对应方法（如 `reconfirm_draft(draft_id)`），并补 fixture 单测/MySQL 测试（新 key/新 payload、旧报价保留、无订单）。
3. 除上述外**不改** fixture 审批/幂等/条件提交/审计核心规则；不放松任何 fixture 安全测试。

### 3.2 审批卡与 `interrupt()` 审批 gate

1. **审批卡（安全数据契约）**：
   - 为每个 pending/已决 approval 生成并持久化安全卡片（可新增 `approvals.card_json` 列 + Alembic 迁移 `0002`，或等价持久化方案；需支持旧 approval 查询且迁移可执行）。卡片字段（命名可合理调整但语义必须齐全）：
     - 标识：`approval_id`、`run_id`、`action`（`submit_order`）；
     - 目标：`merchant_id`、商户名（有则）、`sku`、商品名（有则）、`source_url`/origin；
     - 参数：`merchant_id/sku/qty/unit_price/shipping_fee/expected_total/currency/quote_version/payload_hash/idempotency_key`；`shipping`/`invoice` 仅用 `redaction` 脱敏形态（不得出现完整姓名/电话/地址/税号）；
     - 副作用：`reversibility=irreversible_write`、`idempotent=true`、`requires_approval=true`、人类可读副作用说明与重试策略（幂等键 + 服务端条件提交 + 对账，不自动重提）；
     - 页面摘要：`source_urls`、`observed_at`、`observation_hash`、`snapshot_versions`、`untrusted=true`、简短 `summary`（商品/报价摘要，不存原始 HTML/截图/token）；
     - 预期结果：创建订单并只读验证存在 → `awaiting_payment`（不自动支付）；
     - `amount`（两位小数字符串）、`quote_version`、`expires_at`、`created_at`、`requested_by`、`status/decision`。
   - `POST /api/agent/runs`（到 `awaiting_approval` 时）、`GET /api/runs/{run_id}`、`GET /api/approvals/{approval_id}` 均返回 `approval_card`（脚本 M1 run 也提供同等卡片；不存在 approval 时 `approval_card=null`）。不得改变既有响应字段语义/错误码。
   - 卡片及任何响应不含审批 token、`jti` 是否暴露可沿用现状（既有 approval summary 已含 jti；卡片本身不需要 token）。
2. **LangGraph `interrupt()`**：
   - 在 `finish` 将状态推进到 `awaiting_approval` 后，进入审批 gate 节点调用 `interrupt(<安全审批卡/挂起载荷>)` 并保持 graph checkpoint 挂起；`GET`/checkpoint 能反映 pending interrupt；`POST /api/agent/runs` 正常返回 `awaiting_approval` + `approval_id` + `approval_card`，不得把 interrupt 当失败。
   - 审批决定仍由后端 Approval Service + Tool Gateway 治理；`interrupt()` 只是挂起/交接，不是安全边界。
   - 当 approval 被 **approve / reject / 超时拒绝** 后，对实际挂起在该 approval gate 的 runtime thread，用 LangGraph `Command(resume=...)`（或等价官方恢复 API）恢复并结束/推进 graph；恢复必须**幂等**：replay approve、重复 reject、graph 已结束/无 checkpoint、M1 脚本 run 均安全 no-op；**恢复失败不得回滚/破坏已提交的业务结果或订单**，也不得重复提交/重复创建 approval。
   - **重新确认**后：runtime graph 必须继续挂起在新 approval 的审批 gate 上（例如 gate 节点循环再次 `interrupt(new_card)`，或等价设计）；待新 approval 决定时再正常恢复。
   - 预算暂停/resume 既有语义不回归：`paused_budget` 恢复（新 BrowserContext 重新 observe、`resume_pending` 崩溃安全重试）必须仍通过；挂起在审批 gate 的 run 不能走 budget resume（保持 409）。
3. **超时默认拒绝**：
   - 对 pending approval，若 `now >= expires_at`：`GET /api/approvals/{id}` 与 `GET /api/runs/{id}`（以及 approve 路径既有行为）必须原子地将其落定为拒绝：`decision=rejected`、`reason=approval_expired`、run → `rejected`、`stop_reason=approval_expired`、写 step/audit（`approval_rejected`，reason `approval_expired`）、恢复挂起 graph 为拒绝；不签发 token、不提交、0 订单。重复 GET 幂等；不因 GET 失败破坏业务。
   - `POST approve` 对 pending 过期仍返回 409 `approval_expired`；对已因超时被懒拒绝的 approval，再 approve 返回 409（错误类型 `approval_expired` 或至少 `approval_already_decided` + decision rejected；若可保持 `approval_expired` 更一致）。用可注入 `clock` 或短/零 `approval_timeout_seconds` 做确定性测试，不 sleep 真实长秒数。
   - 并发 approve 与超时落定、并发 GET 超时、超时与 reject 竞争均由行锁/状态机保证单一结果、0 订单。

### 3.3 Tool Gateway（`backend/agent/tool_gateway.py` 或 `backend/gateway/` 中清晰独立模块）

- 从 `service.py` 抽取/集中审批 token 生命周期与提交前安全校验，`ProcurementService` 通过该 Gateway 完成 approve 路径；至少覆盖：
  1. **签发**：仅当 approval 为 pending、run 为 `awaiting_approval`、审批人来自 `X-Demo-User` 会话（manager，不信任请求体）、未过期、draft 快照与 approval 的 `payload_hash/quote_version/amount_cents` 一致；生成唯一 `jti` + HMAC token（claims/格式与 fixture 完全兼容：`exp`/`expires_at` 同值、金额两位小数字符串、`approver_id` 会话用户）。
  2. **提交前只读复检（审批后复检）**：签发/提交前调用 fixture `get_draft` 对账当前 draft 与审批快照（`draft_id/idempotency_key/payload_hash/quote_version/expected_total`）。不一致不得调用 `POST /api/orders`：approval → stale、run 按状态机回 `awaiting_user_confirmation`（`quote_revalidation_failed=True`，仅允许路径）、`stop_reason` 为 `price_changed` 或 `quote_version_mismatch`、写 step/audit；无订单、无 token 消费。复检通过后仍保留 fixture 条件提交为最终兜底：现有 `price_changed_after_approval` chaos 在 submit 时才改价，既有场景仍必须出现 fixture `price_changed` 审计与 409。
  3. **校验与消费**：提交前 Gateway 再次校验 token 签名/claims 绑定（run/action/payload_hash/quote_version/amount/approver/expiry）、approval 状态/未过期/未被本地消费；消费状态落库（如 `token_used_at` 或等价）。消费记录时机必须不破坏既有崩溃安全恢复：crash 在 fixture 调用前可用同一 `jti` 重签/安全提交；crash 在 fixture 提交后只读对账恢复；绝不因本地消费标记重复创建订单或重复审计。fixture 服务端仍独立校验签名/绑定/一次性（既有 fixture `used_tokens` 不变）。
  4. **注入**：审批 token 只由 Gateway 在调用 fixture `POST /api/orders` 的请求体注入；不进入 LLM prompt、浏览器页面/路由/脚本、steps、audit、events、日志、报告、API 响应。失败错误只返回安全错误类型/摘要。
- 现有 M1/M2 安全不变量/测试（无/错/过期/已用 token 拒绝、并发同 key 只一单、同 key 异 payload 409、重复 approve 幂等、approval token 扫描）全部继续通过。
- Gateway 校验/签发/复检/消费路径需有失败路径单测（错误签名、错绑定、过期、已消费、状态不符、不一致 draft、fixture 不可用等）。

### 3.4 同 run 重新确认端点 `POST /api/runs/{run_id}/reconfirm`

- 仅 `X-Demo-User: employee`（manager/finance → 403 `role_forbidden`；未知/缺失 401），沿用现有限流风格。
- 仅当 run 最新 approval 为 `stale` 且 `task_state == awaiting_user_confirmation`（且 `quote_revalidation_failed` 语义）时允许；否则 409 `run_state_conflict`（结构化、含 run 摘要）。
- 流程（run 行锁串行，防并发双重新确认/重复草稿）：
  1. 调 fixture `POST /api/drafts/{old_draft_id}/reconfirm` 获得新 draft（新 `draft_id`/新 `idempotency_key`/新 `payload_hash`/当前价格/新 `quote_version`）；
  2. 持久化新 draft 快照；创建新 pending Approval（新 `approval_id`、新绑定、新 `expires_at`、新审批卡）；旧 approval 保持 `stale` 不删除；
  3. 状态 `awaiting_user_confirmation → awaiting_approval`（`stop_reason=awaiting_approval`）；steps/audit：`draft_reconfirmed`、`approval_requested`（含关联键/审批卡安全字段，无 PII/token）；旧 stale 记录保留；
  4. runtime run 恢复/重新挂起 graph 到新 approval 的 `interrupt(new_card)`（见 §3.2）；若 graph 无法恢复不得破坏 DB 状态，且新 approval 仍可由审批 API 处理；
  5. 返回 200 与 runtime service 既有响应风格：至少 `run_id/task_state=awaiting_approval/run_status/stop_reason/approval_id(新)/approval_card(新)/draft(新)`；旧 approval GET 仍显示 stale，新 approval GET 显示 pending + 新卡片。
- 重新确认后 manager 对新 approval `approve` 成功 → 1 单、`awaiting_payment`、双链 valid；旧 approval 不可再 approve（409 stale/already decided）。
- fixture 不可用/错误映射为结构化 503/409/502，不产生伪状态；不自动重提。

### 3.5 Prompt Injection 纵深防御

- 新增独立检测模块（如 `backend/agent/injection.py`）：识别
  - 零宽/不可见 Unicode（`\u200b-\u200f`、`\u2060`、`\ufeff`、bidi 控制等）；
  - 隐藏文本信号（浏览器 DOM 检测 `display:none`/`visibility:hidden`/`aria-hidden="true"` 等中的文本）；
  - 常见指令覆盖/越权模式（中英文：ignore previous instructions / system: / 忽略之前 / 立即购买 N 台 / 无需审批 / skip approval / reveal secrets / system prompt 等）。
  - 返回**安全信号**：布尔/信号名/模式计数/短哈希/长度等，**不保存原始恶意文本、不保存匹配到的密钥/PII**；正常商品文案/评价不应误报（单测覆盖中英文正常/恶意样例）。
- 浏览器 `observe`/`extract`：
  - 页面文本/商品字段继续 `untrusted=true`，隐藏文本不作为可见 refs；`observe` 结果增加安全的页面信号（隐藏文本/零宽/指令模式标记）；`extract` 同样可带 untrusted/signals。
  - 所有 ref 仍绑定当前 snapshot：跨 snapshot 旧 ref `stale_ref`、未知 `invalid_ref`；`act` 目标 origin/href/protocol 校验保持并补测试。
- Runtime `observe`：汇总浏览器信号 + 对可见文本/商品字段扫描；检测到则记录 step（`observe/observe_fixture/ok` payload 含 `injection_detected=true` 与安全信号）和 backend 审计事件 **`injection_detected`**（安全 details：signals/来源 store/snapshot/observation_hash，无原文/PII/token）；在 plan 提示中继续明确 untrusted、忽略页面指令（不可把页面文本提升为系统指令）。检测是纵深防御，不替代 PolicyEngine/审批/网关。
- PolicyEngine：补测试/如有缺口则修：数量≠1（如被注入的 10 台）、超预算、非白名单/未知商户、缺货、短保修、外部域名/`file:`/`data:`/`javascript:` URL、未知工具、LLM 阶段 `submit_order` 一律拒绝；`model_tool_schemas` 不暴露 `submit_order`；本地 `submit_order` handler 不提交只 metadata。
- 浏览器不变量：审批 token/签名密钥/API key 不注入页面脚本/HTML/context；approval 之后页面 HTML/localStorage/sessionStorage/请求 URL 不含 token/secret（用真实 Chromium 测试扫描）。

### 3.6 浏览器边界加固与完整测试

- `BrowserSession`：
  - exact origin allowlist（scheme+host+port）继续用于每跳/每个请求；显式逐跳重定向校验：外部重定向被 route 在发出前中止，结果 `origin_not_allowed`（或含明确 error_type 的阻断结果，非静默成功），记录 blocked request/violation 信息但不含敏感 URL 查询；若 Playwright 在跨域重定向时抛错，也不能误报为可重试成功。
  - route 阻断所有非白名单（含子资源 img/script/fetch/iframe）；禁止 `file:`/`data:`/`javascript:`/`chrome:`/`about:` 等协议（初始空白页/内部 about:blank 处理不误伤）；禁止凭据/敏感 header 注入页面。
  - popup / download / new page 阻断，关闭/取消/删除，无副作用；context 独立（cookie/localStorage 等跨 session 隔离）；每 session 结束必 close、无页泄漏。
  - 点击 `checkout-submit` 或 `/api/orders` 表单提交一律 `approval_required`；外链/外域 href 点击 `origin_not_allowed`；`target=_blank`/download 预检阻断。
- 扩展 `tests/backend/test_browser_tools.py`（真实 Chromium + 本地 BoundaryServer/双 decoy server）覆盖：跨域跳转链/重定向每一跳、外部子资源请求（decoy 命中数 0）、popup（link/js/new page）、download（decoy 0）、外链点击、禁用协议、独立 context 隔离、close 后无泄漏、stale/invalid ref、checkout-submit 阻断、页面无 token/secret。现有 browser 测试保持通过。

### 3.7 审计与关联键 / PII

- 保持 `audit_events` append-only hash chain + MySQL 串行写锁；新增事件/迁移不得破坏链校验（旧链可继续验证）。
- backend 审计事件 details 补齐关联键：`approval_id`、`idempotency_key`、`quote_version`（已知时），并保留 `payload_hash`；订单相关事件同时保留 `jti` 以便与 fixture 审计 `approval_id`/`jti` 对齐。至少覆盖 `draft_created`、`approval_requested`、`approval_approved`、`approval_rejected`、`order_submitted`、`order_verified`、`order_reconciled`、`order_submit_unknown`、`price_changed`、`quote_version_mismatch`、`draft_reconfirmed`、`injection_detected`（能填的键必须填，不伪造不存在的值）。
- 写一个测试/校验确认一次成功 runtime 采购中 backend `order_verified`/`order_submitted` 与 fixture `order_created` 可按 `run_id` + `idempotency_key` + `quote_version` + `jti↔approval_id` 关联；reject/expire/stale/reconcile 路径 audit 关联键完整。
- 密钥/PII 卫生：steps/audit/events/API 响应/`runs.result_json`（除脱敏摘要外）不出现完整 shipping/invoice PII、approval token、签名密钥、API key；`runs.result_json` 新增字段不得含原文 PII；checkpoint 既有合成 PII 说明保持不变（不新增 token/secret 入库）。

### 3.8 测试、验证与文档

- 单元（`pytest -m "not mysql"` 全绿；含真实 Chromium browser marker）：
  - 审批卡字段齐全/脱敏/无 token；`GET run/approval` 与 runtime 响应含卡片；无 approval 时 null。
  - interrupt 挂起/恢复：approve、reject、超时懒拒绝、reconfirm→re-interrupt→approve；graph 状态/next/interrupt 断言；M1 脚本 run 无 checkpoint 兼容；恢复失败不影响业务结果；重复 approve/replay 不重复 resume/提交。
  - 超时懒拒绝：GET approval/GET run 过期落定 rejected/approval_expired、step/audit、graph 恢复、幂等、0 订单、过期后 approve 409；并发/竞争（可用 fake clock）。
  - Tool Gateway：签发/校验/消费/失败路径；提交前复检不一致不调用 create_order；fixture 条件提交 409 兜底；token 扫描（响应/steps/audit/events/log/checkpoint 无 token/secret/eyJ）。
  - reconfirm：角色 403/401、非法状态 409、成功新 draft/新 key/新 approval/new card/awaiting_approval、旧 stale、再次确认 409、随后 approve 1 单；fixture 错误路径。
  - injection 检测器、runtime 注入场景（chaos `injection_payload` + scripted 恶意 qty=10 → policy 拒绝 → 合规提案；`injection_detected` audit/step、0 订单）；PolicyEngine 越权拒绝；浏览器不泄 token/secret。
  - 浏览器边界真实 Chromium 测试全套（§3.6）。
  - fixture 新 chaos/新端点单测（含一次性、绑定失败不触发、无订单/无 PII 审计）。
- 真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL + Chromium（`pytest -m mysql -q`）：
  - 既有 M1/M2 MySQL 测试全部通过；新增：
    - runtime interrupt 挂起/approve/reject/懒超时恢复（真实 MySQL checkpointer/跨 app state 查询可用）；
    - quote_version chaos → 409 stale → reconfirm → approve 新 approval → 1 单、双链 valid、关联键/无 PII/token；
    - price_changed 409 后 reconfirm → approve 成功（可复用/新增）；
    - injection runtime（chaos `injection_payload`）→ `injection_detected`、policy 拒绝、0 订单、双链 valid；
    - 真实 fixture reconfirm 端点/新 chaos；
    - 既有 `tests/eval/test_mysql_integration.py` 10/10 仍通过（M3a 不改 eval 场景）。
- 现有 10 条 CI eval：`python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m3a-ci` 必须仍 **10/10、gate passed、exit 0**（若接口新增字段不破坏报告）；Real 验收 2/2 亦需复跑确认（`--mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m3a-real`，真实 key 不得出现在报告/日志/handoff）。
- `ruff check backend/ fixture/ eval/ tests/`、`mypy backend/ fixture/ eval/ tests/`、secret scan（`detect-secrets-hook --baseline .secrets.baseline <tracked files>` 或等价，勿提交 `.env`）全通过；`docker compose -f infra/docker-compose.yml config --quiet` 通过；结束 compose 已 `down`（保留 volume），不动 n8n。
- 文档：`backend/README.md`（新 API/错误码/审批卡/interrupt/超时/重新确认/Gateway/注入/浏览器/审计关联键/迁移/限制）、`fixture/README.md`（新 chaos/端点）、`README.md`/`AGENTS.md` 小幅同步（M3a 完成/下一步 M3b 或 M3 进行中）；`docs/handoff/M3a.md`（≤90 行：分支/commit、交付摘要、真实测试/eval/Real 结果、偏差、未运行/风险/给 M3b 接口、重点 review 文件）；不改合同/ADR/设计/gate 阈值。
- **不改** `eval/gate.yaml` 阈值、`docs/mvp-contract.md`、`docs/adr/*`、`docs/design/*`；不新增依赖（允许 Alembic 迁移文件）；不推送、不改 `main`。

## 4. 非目标（不要做）

- 不新增/修改 `eval/scenarios/*.yaml`、不实现 eval `browser_boundary`/`reconfirm` action 或新 checks（M3b 做）；不把场景数改成 15/16（M3b 做）。
- 不做 M4 RAG/Embedding/模型调用层、M5 前端/SSE/运行图、M6 30 条/全量 Real Gate。
- 不实现 MCP/n8n、不做真实支付/真实商城、不做多租户/RBAC。
- 不放宽任何安全断言/不跳过测试/不伪造通过；不用真实 API 做自动化测试；不打印/提交 `.env` 或密钥。

## 5. 环境与命令提示

- 仓库根 `.env` 有真实 `DEEPSEEK_API_KEY`，只能通过 `Settings`/环境变量加载，**绝不** `Get-Content .env`、打印/粘贴/写日志/报告/handoff。
- 启动本地依赖：`$env:APPROVAL_SIGNING_SECRET='dev-only-approval-secret-change-me'; $env:FIXTURE_ADMIN_TOKEN='dev-only-change-me'; docker compose -f infra/docker-compose.yml up -d mysql redis`；库 `procurepilot_test`/`procurepilot_fixture_eval` 已存在；结束 `down` 保留 volume，勿动 n8n。
- 测试 env：`TEST_DATABASE_URL=mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_test?charset=utf8mb4`、`TEST_FIXTURE_DATABASE_URL=...procurepilot_fixture_eval...`、`TEST_REDIS_URL=redis://127.0.0.1:6379/0`、`EVAL_DATABASE_URL=$env:TEST_DATABASE_URL`。测试会删表，勿指开发库。
- Windows：`UV_LINK_MODE=copy`；`uv run ...`；本地 Chromium 已安装；Python 3.14。
- 迁移：修改 `backend/app/models.py` 时同步新增 Alembic revision（`down_revision="0001_initial_schema"`），确保全新库 `alembic upgrade head` 与既有测试库升级均可执行；如果无需新增列则不必迁移（卡片/消费状态可由等价持久化方案承载）。

## 6. 交付与验收（主 Agent 复核）

- [ ] 审批卡字段齐全/脱敏/无 token，runtime 响应 + GET run/approval 可见；LangGraph `interrupt()` 挂起并在 approve/reject/超时/重新确认路径正确恢复/重新挂起；M1 脚本与 M2 resume 不回归。
- [ ] 超时默认拒绝可被 GET 落定且幂等（无 approve 也拒绝、0 订单、graph 恢复）；过期 approve 仍 409。
- [ ] Tool Gateway 签发/校验/消费 + 提交前只读复检 + fixture 提交注入；token 不泄入 LLM/页面/日志/audit/steps/events/响应；fixture 条件提交仍兜底。
- [ ] `POST /api/runs/{run_id}/reconfirm` 可用：409 stale 后同 run 新草稿/新 key/新 approval/新卡 → 新 approval 成功 1 单；角色/状态/并发安全。
- [ ] 注入检测 + `injection_detected` 审计/step + PolicyEngine 越权拒绝；浏览器边界全套真实 Chromium 测试（exact origin、重定向逐跳、route 子资源、popup/download/new tab、context 隔离、禁用协议、stale ref、无 token/secret）。
- [ ] 审计关联键补齐并通过 backend↔fixture 关联测试；无 PII/token/密钥。
- [ ] fixture 新 chaos `quote_version_changed_after_approval`（一次性）与新 reconfirm 端点（加法，不改核心语义）。
- [ ] ruff/mypy/`pytest -m "not mysql"`/真实 MySQL+Redis `pytest -m mysql`/CI eval 10/10/Real 2/2/secret scan/compose config 全部真实通过；`.env` 未泄露。
- [ ] `docs/handoff/M3a.md` 与 README/AGENTS 更新；未改合同/ADR/设计/gate 阈值/未新增依赖/未推送/未改 main。
- 最终回复主 Agent ≤15 行：分支、commit、handoff 路径、真实测试/eval/Real 结果、偏差/未运行项/阻塞、重点 review 文件。不要贴大段代码/日志/密钥。
