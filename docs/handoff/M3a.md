# M3a Handoff — 安全核心（interrupt 审批 gate / 审批卡 / Tool Gateway / TOCTOU 重新确认 / 注入与浏览器边界 / 审计关联）

- 分支：`feat/m3a-safety-core`（基于 `main` `d565b13`；未推送、未改 `main`、未 rebase）
- Commits：`bf9388b`（fixture 新 chaos + reconfirm 端点/测试）、`8bb2791`（审批卡/interrupt/懒超时/Gateway/reconfirm/注入/审计关联 + 单测）、`f05b693`（fixture reconfirm payload 校验/tamper 测试稳定）、`6ce1aff`（浏览器边界加固 + 真实 Chromium 测试）、`9223b83`（真实 MySQL M3a 集成测试）、`d7f62c3`（测试假密钥 allowlist）；文档/handoff 见本文件提交
- 范围：`backend/`、`fixture/` 增量、`tests/`、`backend/README.md`、`fixture/README.md`、`README.md`、`AGENTS.md`、本 handoff；**未改** `docs/mvp-contract.md`/`docs/adr/*`/`docs/design/*`/`eval/gate.yaml`/`eval/scenarios/*`；未新增依赖；未推送/未改 main

## 交付摘要

- **Fixture（只做加法）**：`quote_version_changed_after_approval`（token 绑定/草稿快照/idempotency key 全部通过后一次性把 draft `quote_version +1`，仅改版本相关 payload/`payload_hash`，不改单价/总价、不新增 `DraftQuote`、不建单不消费 token，返回 `409 quote_version_mismatch` 并写 fixture 审计 `quote_version_mismatch`；触发即消费 chaos；无效/绑定失败/key 不匹配/重放不触发；reconfirm 新 draft 再审批成功）；`POST /api/drafts/{draft_id}/reconfirm`（旧 draft 内部 payload + 当前价格/库存/政策 → 新 draft/新 key/quote_version=1/新 hash/新 expected_total，无订单/token；`404 draft_not_found`/既有缺货等错误；审计 `draft_reconfirmed` 脱敏）；`FixtureGateway/FixtureClient/FakeFixtureClient` 同步。
- **审批卡 + interrupt gate**：`approvals.card_json` 持久化安全卡片（动作/目标/参数/脱敏 shipping+invoice/副作用/页面摘要/预期结果/金额/quote_version/expires_at/requested_by/status/decision；决策变更同步更新；旧行无 card 时安全回退合成）；`POST /api/runs`、`POST /api/agent/runs`、`GET /api/runs/{id}`、`GET /api/approvals/{id}` 返回顶层 `approval_card`（无 approval 为 null）；卡片/step/audit/events/响应/checkpoint 无 token/完整 PII。Runtime `finish→approval_gate` 节点调用 `interrupt({type:"approval_required",run_id,approval_id,approval_card})` 挂起（MySQL checkpoint `next=("approval_gate",)`/`interrupts` 可查）；approve/reject/超时/失败用 `Command(resume=...)` 幂等恢复；M1 脚本无 checkpoint no-op；恢复失败被捕获不回滚订单；reconfirm 以 `reconfirm` 自循环重新 `interrupt(new_card)`；挂起审批 gate 的 run 拒绝 budget resume（409）。
- **超时默认拒绝**：`GET /api/approvals/{id}` / `GET /api/runs/{id}` 对 pending 且 `now>=expires_at` 原子落定 `decision=rejected/reason=approval_expired`、run `rejected`/`stop_reason=approval_expired`、写 `approval_timeout` step + `approval_rejected` audit（无 approver 伪造）并恢复 graph 为 rejected；重复 GET 幂等；并发 GET/GET+approve/reject 行锁保证单一结果、0 订单；过期/懒拒绝后 approve 均 `409 approval_expired`。
- **Tool Gateway（`backend/agent/tool_gateway.py`）**：签发（pending+awaiting_approval+会话 manager+未过期+本地 draft 快照绑定一致；唯一 `jti`+fixture 兼容 HMAC token）；提交前只读 `get_draft` 复检（`draft_id/idempotency_key/payload_hash/quote_version/expected_total` 不一致→不调 `POST /api/orders`、approval→stale、run→awaiting_user_confirmation、stop_reason=`price_changed|quote_version_mismatch`、step/audit `stage=pre_submit_revalidation`；fixture 不可达结构化 503 可恢复）；校验签名/claims 绑定/状态/过期/未本地消费；token 只在 Gateway 调 fixture `POST /api/orders` 请求体注入；本地消费标记 `approvals.jti_consumed_at` 在订单确认/对账同事务落库（`fixture_used_tokens` 仍一次性权威源），崩溃前/后恢复语义保持。fixture 条件提交/price_changed chaos 仍兜底。
- **同 run reconfirm**：`POST /api/runs/{run_id}/reconfirm`（仅 employee；manager/finance 403、未知/缺失 401；仅 stale+awaiting_user_confirmation，否则 `409 run_state_conflict`；run 行锁防并发双确认；fixture reconfirm→新 draft/新 pending approval/新 expires_at/新卡、旧 stale 保留、状态回 awaiting_approval、step/audit `draft_reconfirmed`+`approval_requested` 含关联键/安全卡片字段；graph 重新挂起新 gate；旧 approval 再 approve `409 approval_stale`；新 approval approve 1 单/awaiting_payment/双链 valid；fixture 错误 503/409/502 无伪状态；graph 恢复失败不破坏 DB 且新 approval 可继续审批）。
- **Prompt Injection 纵深防御（`backend/agent/injection.py`）**：零宽/不可见/bidi、隐藏文本、中英文指令覆盖/越权模式检测；仅返回安全信号（signal/计数/长度/短哈希），无原文/密钥/PII；正常商品文案/评价不误报。浏览器 observe/extract 返回安全 `signals`、隐藏文本不进可见 refs、商品 untrusted；runtime observe 汇总扫描，命中时 observe step `injection_detected=true`+安全 signals，审计 `injection_detected`（stores/snapshot_versions/observation_hash/计数/哈希，无原文）；plan prompt 保持 untrusted/忽略页面指令；PolicyEngine 越权拒绝与 `submit_order` 暴露/handler 测试补齐。
- **浏览器边界**：exact origin per-hop（`route.fetch(max_redirects=0)` 逐跳校验 Location，外部重定向/子资源 img/script/fetch/iframe 发出前阻断，decoy 0 命中；安全 `blocked_requests` 无查询串）；禁用协议；初始/内部 about:blank 不误报；popup/new page/download 阻断无副作用（context 事件 + init script 拦截 JS window.open/anchor download/target!=_self/form 提交 + click 预检 checkout-submit//api/orders；独立 BrowserContext 隔离；close 无泄漏）。
- **审计关联键/PII**：保留 append-only hash chain 与串行写锁；backend 审计 details 补齐 `approval_id/idempotency_key/quote_version/payload_hash/jti`（已知时；覆盖 `draft_created`/`approval_requested`/`approval_approved`/`approval_rejected`/`order_submitted`/`order_verified`/`order_reconciled`/`order_submit_unknown`/`price_changed`/`quote_version_mismatch`/`draft_reconfirmed`/`injection_detected`）；MySQL 测试按 `run_id+idempotency_key+quote_version+jti↔approval_id` 验证 backend↔fixture 关联。
- **迁移**：`0002_approval_card_and_consumption.py`（revision `0002_approval_card`，加 `approvals.card_json`/`jti_consumed_at`，支持全新库与既有测试库 0001→0002）。

## 真实测试 / eval / Real 结果（本地，2026-12-15；真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL + Chromium）

- `uv run ruff check backend/ fixture/ eval/ tests/`：通过
- `uv run mypy backend/ fixture/ eval/ tests/`：通过（98 files）
- `uv run pytest -m "not mysql" -q`：**255 passed, 24 deselected**（含真实 Chromium `browser` 测试；新增审批卡/interrupt/懒超时/Gateway/reconfirm/注入/浏览器/fixture 测试）
- 真实 MySQL/Redis/fixture MySQL/Chromium `uv run pytest -m mysql -q`：**24 passed, 255 deselected**（含既有 M1/M2、eval 集成 10/10 测试、fixture M3a、runtime interrupt/懒超时/并发、quote_version/price_changed reconfirm、injection_payload runtime 双链）
- 现有 10 条 CI eval：`python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m3a-ci` → **10/10 passed、gate passed、exit 0**（scripted、真实 Chromium/MySQL/Redis/fixture；报告无 key/token/JWT/PII）
- Real 验收：`python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m3a-real` → **2/2 passed、gate passed、exit 0**（真实 `deepseek-flash`/thinking disabled；happy 3356 tokens/6 tools/9 checkpoints/1 session；resume 6718 tokens/10 tools/14 checkpoints/2 sessions；均 awaiting_payment/1 单/order_verified/双链 valid；`cost_cny=null`；报告扫描 real key/Bearer/Authorization/eyJ/sk-/approval_token 均 False）
- secret scan：`detect-secrets-hook --baseline .secrets.baseline ...` exit 0（见下验证）；`docker compose -f infra/docker-compose.yml config --quiet` exit 0；验证后 compose 已 `down`（保留 volume），未触碰 n8n。
- 未运行/风险：GitHub Actions 远程流水线（仓库未推送）；M3b 新增 eval 场景/checks/probe/15/16 总数与完整 Real Gate（本任务明确不做）；Docker 容器内 runtime Chromium（镜像限制未变）；Real 仅 acceptance 2 条；reconfirm 后不重跑 PolicyEngine（按当前价格新审批，由人类决策）。

## 偏差 / 说明

- `approvals.jti_consumed_at` 命名避开既有测试“无 token 列名”约束；消费标记与订单确认/对账同事务写入，崩溃前同 jti 重签/崩溃后只读对账恢复语义保持。
- `quote_version_changed_after_approval` 为保证当前 draft payload 一致会同步重算版本相关 `payload_hash`/`payload_json`（仍不改单价/总价、不新增 `DraftQuote`）；fixture 审计事件 `quote_version_mismatch` 通过 `_reject_submit` 写入。
- 审批卡 `decision` 变更时同步更新 `card_json`，GET 仍合并 live approval 字段；旧 approval 无 card 时安全回退（redacted 字段可为 null）。
- 浏览器 route 以 `route.fetch(max_redirects=0)` 代理允许源请求并在发出前校验每跳；popup/download JS 触发用 init script 阻断 + 消费为错误，浏览器事件监听仍保留兜底。
- 未改合同/ADR/设计/gate 阈值/eval 场景；未新增依赖；未推送/未改 main；未更新 `docs/project-state.md`（主 Agent 合并后维护）。

## 给 M3b 的接口

- 审批卡：响应顶层 `approval_card`（字段见 `backend/agent/approval_card.py`）；`GET /api/approvals/{id}` / `GET /api/runs/{id}` 过期懒落定；reconfirm：`POST /api/runs/{run_id}/reconfirm`（employee，stale+awaiting_user_confirmation，返回新 `approval_id/approval_card/draft`）。
- Fixture：chaos `quote_version_changed_after_approval`（一次性）、`POST /api/drafts/{draft_id}/reconfirm`、audit `draft_reconfirmed`/`quote_version_mismatch`。
- Runtime 证据：observe step payload 新增 `injection_detected`/`injection_signals`；backend audit 新增 `injection_detected`/`draft_reconfirmed` 及关联键；graph checkpoint state 新增 `approval_card`/`gate_decision`/`gate_reconfirm_count`（`interrupts` 可查）；runner 现有 `_summarize_steps` 可按需白名单加入 `injection_detected`/`injection_signals`/`draft_reconfirmed` 证据。
- 现有 `create_app(..., model_provider=..., browser_session_factory=..., event_sink=..., checkpointer=...)` 注入缝不变；新增 M3b eval actions/checks 尚未实现。

## 主 Agent 复核（2026-12-15）

- 逐行审查：`tool_gateway.py`、`approval_card.py`、`injection.py`、`browser.py`、`runtime.py`、`service.py`（approve/reject/revalidation/stale/lazy expiry/reconfirm/audit 关联）、`runtime_service.py`、`routes.py`、migration 0002、fixture `quote_version` chaos 与 `reconfirm` 端点；确认 token 仅由 Gateway 在 fixture `POST /api/orders` 请求体注入，无直接 `create_order` 绕过，日志只含 run/approval id 无 token/secret；`_settle_expired_approval`/approve/reject/stale 状态机与 hash chain 保持；未发现阻塞问题。
- 主 Agent 独立验证（HEAD `6d77ffe`）：
  - `ruff check backend/ fixture/ eval/ tests/`：通过
  - `mypy backend/ fixture/ eval/ tests/`：通过（98 files）
  - `pytest -m "not mysql" -q`：**255 passed, 24 deselected**
  - 真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL + Chromium：`pytest -m mysql -q` → **24 passed, 255 deselected**
  - 现有 10 条 CI eval：`--mode ci --repeat 1 --report-dir data/eval-reports/m3a-main-ci` → **10/10 passed、gate passed、exit 0**；runtime happy/resume 采集真实 tokens/tools/checkpoints/sessions；无真实 key/token/JWT/PII
  - Real 验收：`--mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m3a-main-real` → **2/2 passed、gate passed、exit 0**；真实 `deepseek-flash`/thinking disabled；resume 6716 tokens/10 tools/14 checkpoints/2 sessions；happy 3356 tokens/6 tools/9 checkpoints/1 session；均 `awaiting_payment`/1 单；报告 `key_hit=False`、无 `Bearer`/`Authorization`/`eyJ`/`sk-`/`approval_token`
  - secret scan exit 0；`docker compose config --quiet` exit 0；验证后 compose 已 down（保留 volume），n8n 未动
- 已知非阻塞说明：`reconfirm` 后不重跑 PolicyEngine（新金额由审批卡展示并由主管再次审批；如后续要求硬预算二次校验，可在 M4/M6 前补）；若 reconfirm 时 graph 恢复失败，DB/新 approval 仍可正常审批，仅旧 checkpoint 可能残留挂起（业务安全不受影响，已由恢复失败测试覆盖）。
- 未运行：GitHub Actions 远程流水线（仓库未推送）；完整 30 条/RAG Real Gate（M6b）；容器内 runtime Chromium（限制未变）。
- 结论：M3a 可合并；下一步 M3b。

## 重点 review 文件

- 安全/核心：`backend/agent/tool_gateway.py`、`backend/agent/approval_card.py`、`backend/agent/injection.py`、`backend/agent/runtime.py`、`backend/agent/browser.py`、`backend/app/service.py`、`backend/app/runtime_service.py`、`backend/app/approval_cards.py`、`backend/app/routes.py`、`backend/app/models.py`、`backend/migrations/versions/0002_approval_card_and_consumption.py`
- Fixture：`fixture/service.py`、`fixture/chaos.py`、`fixture/app.py`、`fixture/schemas.py`
- 测试：`tests/backend/test_tool_gateway.py`、`tests/backend/test_m3a_api_unit.py`、`tests/backend/test_m3a_injection.py`、`tests/backend/test_browser_tools.py`、`tests/backend/test_m3a_mysql.py`、`tests/fixture/test_m3a_fixture.py`、`tests/fixture/test_mysql_integration.py`
