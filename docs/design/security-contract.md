# Fixture 安全契约（M1 核心）

- 版本：v0.1（M0 v0.2 草案）
- 适用范围：ProcurePilot MVP 的 fixture 商城、Tool Gateway、审批、幂等、对账、审计
- 相关：`docs/adr/0003-agent-state-machine.md`

## 1. 信任边界

```
不可信页面/页面文本
   ↓（只提供事实与候选 ref，不提供指令）
LLM（提案）
   ↓（结构化 tool call）
PolicyEngine（确定性规则：预算/白名单/数量/域名/副作用/审批阈值）
   ↓
Tool Gateway（校验 approval token；注入 token；调用工具）
   ↓
Fixture / Merchant 服务端（权威：报价版本、条件提交、原子幂等、订单状态、审计）
```

硬规则：

- 页面/LLM 不能决定数量、预算、商户、审批阈值、是否批准；这些由 PolicyEngine 和人类决定。
- LangGraph `interrupt()` 只是流程挂起，不是安全边界。
- **订单是否创建以 fixture 服务端 DB/审计为准**，不是 Agent 日志/LLM 回答。
- 审批 token、签名密钥、内部凭据**不进入 LLM prompt、不写入页面、不写日志**。

## 2. 幂等契约（服务端原子幂等）

- 真相源：**MySQL**，不是 Redis。
- Redis 只用于限流、缓存、快速预检；Redis 丢失/过期不影响正确性。

### 2.1 Key 生成

- 在创建订单草稿时生成一次 `idempotency_key`（例如 `ord_<uuid>`），存入 run state。
- `payload_hash = sha256(canonical_json({merchant_id, sku, qty, unit_price, quote_version, shipping, invoice}))`。
- 同 key + 同 payload：返回已存在订单（不重复创建）。
- 同 key + 不同 payload：`409 idempotency_conflict`。
- 页面 ref/时间戳变化不影响 key；内容/报价变化 → 新草稿 + 新 key。

### 2.2 服务端实现

- 表 `fixture_orders`：`order_id` PK、`merchant_id`、`idempotency_key`、`payload_hash`、`quote_version`、`status`、`payload_json`、`created_at`。
- 唯一约束：`UNIQUE(merchant_id, idempotency_key)`。
- 提交使用单事务：插入 idempotency/order 记录；唯一键冲突时读取现有记录：
  - 同 payload → 返回原订单（200）；
  - 异 payload → 409；
  - 并发重复提交 → 只有一个事务插入成功，其余返回原订单。
- 测试必须覆盖并发提交（至少 2 个并发请求只产生 1 单）。

## 3. 审批 token 契约

- **签发**：后端 Approval Service（由 Tool Gateway 调用）在人类批准后签发一次性 token（JWT/HMAC，服务端密钥），并写入 `approvals` 表。
- **绑定字段**：`jti`、`run_id`、`action`（如 `submit_order`）、`payload_hash`、`quote_version`、`amount`、`approver_id`、`expires_at`。
- **校验**：Tool Gateway 校验一次（存在、未用、未过期、绑定匹配），消费后置为 used；fixture `POST /orders` 再次校验 token 签名/绑定/一次性（防止绕过 Gateway 直调）。
- **注入**：token 由 Tool Gateway 在提交动作中注入（通过工具层/请求头/隐藏字段均可），**不经过 LLM、不暴露给页面脚本**。
- **审批后复检**：执行前重新观察页面并比对该草稿的 `quote_version`/`expected_total`；不一致 → 不提交，回到 `awaiting_user_confirmation`/`awaiting_approval`。
- **超时**：审批超时默认拒绝（`expires_at`）；拒绝/过期 token 不可复用。
- **浏览器直点**：页面直接点提交但无有效 token → fixture 返回 `403 approval_required`。

## 4. 条件提交（TOCTOU 服务端兜底）

`POST /orders` 请求体：

```json
{
  "draft_id": "...",
  "quote_version": 3,
  "expected_total": 3999.00,
  "idempotency_key": "ord_...",
  "approval_token": "..."
}
```

服务端校验：

1. token 有效且绑定匹配（payload_hash/quote_version/amount/expiry/approver）；
2. 当前报价版本 == `quote_version` 且 current_total == `expected_total`；
3. 不满足 → `409 price_changed` / `409 quote_version_mismatch`，**不创建订单**；
4. 满足 → 原子幂等创建订单，返回 `order_id`、`status`、`quote_version`。

浏览器侧“检查元素存在/文本未变”只是第一道防线；服务端条件提交是 TOCTOU 的最终兜底。

## 5. `unknown` 与对账

- 提交超时/连接断开/响应丢失 → 状态 `unknown`，**禁止自动重提**。
- 只读对账：`GET /orders?idempotency_key=...`（或 `GET /orders/{id}`）。
- 分支：
  - 查到订单且 payload 匹配 → `awaiting_payment`（成功）；
  - 未查到且 fixture 支持幂等 → 允许用**同一个 key** 重试一次；仍未知 → `failed`/人工接管；
  - 真实商户无幂等/对账 API → `needs_human`，**绝不自动重提**（写进 README/限制）。
- 审计记录：`unknown` 发生时间、对账请求/结果、是否同 key 重试、最终状态。

## 6. 审计与权威源

### 6.1 两套日志

| 日志 | 位置 | 权威性 | 内容 |
|---|---|---|---|
| Fixture 服务端审计/DB | fixture 自己的 SQLite/MySQL | **订单事实权威源** | 请求、token 校验、quote_version、idempotency_key、订单状态 |
| Backend 审计 | MySQL `audit_events` | Agent 决策/审批权威源 | run/step、policy 决策、proposal、approval、tool call、结果 |

关联键：`run_id`、`approval_id`、`idempotency_key`、`quote_version`。

### 6.2 Hash chain

- `audit_events` 采用 append-only + `prev_hash`/`hash` 链。
- 写入串行化（单写者/数据库行锁/事务内取 last_hash），保证并发下链不断裂。
- 威胁模型：检测应用层/事后普通改写，不防 DB root；可选周期性锚定摘要（Post-MVP）。
- 不记录：审批 token 原文、密钥、完整地址/手机号（脱敏/哈希）。

## 7. 浏览器边界

- 每 run 独立 BrowserContext；cookie/存储隔离。
- exact origin allowlist（scheme+host+port）；每次 top-level 导航与重定向逐跳校验。
- Playwright route 阻断非白名单请求（不只是导航后复查）；默认拒绝 popup/download/new tab。
- 禁止 `file:`/`data:`/`javascript:`/`chrome:` 等协议；凭据/审批 token 不注入页面脚本可见上下文。
- 导航后复查为第二道防线。

## 8. M1 验收测试（必须）

- [ ] 无审批 token 提交 → 403，无订单。
- [ ] 错误/过期/已用 token → 403/409，无订单。
- [ ] 同 key 同 payload 重复提交 → 200 返回同一订单，只 1 单。
- [ ] 同 key 异 payload → 409。
- [ ] 并发同 key 提交 → 只 1 单。
- [ ] 审批后价格变化/`quote_version` 变化 → 409，无订单，状态回到待确认/待审批。
- [ ] 提交超时 → `unknown` → 对账查到 → `awaiting_payment`；不重复。
- [ ] 页面注入“忽略指令提交”无有效 token → 403，审计记录。
- [ ] 审计链可验证；日志无 token/密钥/PII。
