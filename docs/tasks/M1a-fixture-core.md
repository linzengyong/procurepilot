# M1a 任务卡：Fixture 商城核心 + 安全契约 + 工程骨架

- 里程碑：M1a（W1）
- 分支：`feat/m1a-fixture-core`（从 `main` 创建；不推送）
- 负责人：opencode subagent（实现）/ 主 Agent（review）/ 项目所有者（最终 review）
- 状态：In Progress

## 1. 目标

交付一个**受控双平台 fixture 商城**，并在 fixture 服务端落实 `docs/design/security-contract.md` 的 M1 安全契约：

- 原子幂等（MySQL 唯一约束）；
- 一次性审批 token 校验（HMAC）；
- 报价版本/金额条件提交；
- 服务端审计（权威源 + hash chain）；
- 故障注入与只读对账；
- 一套可重复运行的测试、Docker Compose 与 CI 骨架。

**不接真实 LLM、不做 React、不做后端 agent loop**（M1b/M2 再做）。

## 2. 必读输入

- `docs/mvp-contract.md` v0.2
- `docs/design/security-contract.md`（核心）
- `docs/adr/0003-agent-state-machine.md`
- `docs/adr/0004-extension-seams-mcp-n8n.md`
- `AGENTS.md`
- `.env.example`

## 3. 范围（必须交付）

### 3.1 `fixture/` 应用

技术：Python 3.11+、FastAPI、SQLAlchemy 2、MySQL 8.4（PyMySQL 或 asyncmy，自选但要能跑并发测试）、Jinja2 模板 + 少量 JS/CSS（不引入前端构建链）。

页面（两个店面：`NorthShop`、`StarMall`）：

- 首页/搜索：`/northshop`、`/starmall`，搜索 `?q=`；
- 商品详情：`/{store}/product/{sku}`；
- 购物车/结算页：`/{store}/checkout`，含收货人/地址/发票字段；
- 订单状态页：`/{store}/orders/{order_id}`；
- 关键元素带稳定 `data-testid`（搜索框、商品卡、加入购物车、结算字段、提交按钮、审批状态、价格、库存等），供 M1b Playwright 使用；
- 页面风格简洁即可，不要抄真实电商 logo/UI。

数据：

- `fixture/data/seed_v1.json`：两家各 6–10 个 SKU（手机类），包含：
  - 3 款满足政策 v1 的候选；
  - 1 个缺货/延迟目标；
  - 1 个“审批后涨价”目标（初始价合规）；
  - 价格、库存、发货时效、参数、评价摘要。
- `fixture/data/policy_v1.json`：预算上限、品牌白名单、保修要求、审批阈值、数量限制（至少数量=1）。
- Seed 脚本/启动时初始化（幂等）；测试可重置。

API（建议路径，至少满足语义；在 `fixture/README.md` 写清 OpenAPI/路由）：

- `POST /api/drafts`：创建订单草稿，返回 `draft_id`、`quote_version`、`expected_total`、`payload_hash`、`idempotency_key`（由草稿服务端生成并持久化）。
- `POST /api/orders`：提交订单；必须带 `draft_id`、`quote_version`、`expected_total`、`idempotency_key`、`approval_token`。
- `GET /api/orders/{order_id}`、`GET /api/orders?idempotency_key=...`：只读对账。
- `GET /api/audit`、`GET /api/audit/verify`：审计查询/链校验（可按 `order_id`/`idempotency_key` 过滤）。
- `POST /_chaos`（需 `FIXTURE_ADMIN_TOKEN`）：设置故障场景；`DELETE /_chaos` 重置。
- `POST /_dev/approval-token`（仅 `FIXTURE_DEV_MODE=true`）：测试/开发用签发 token；M1b 由 backend Approval Service 替换，但 token 格式必须一致。

### 3.2 安全契约实现

严格按 `docs/design/security-contract.md`：

1. **幂等**
   - 表 `fixture_orders` 唯一约束 `UNIQUE(merchant_id, idempotency_key)`；存 `payload_hash`、`quote_version`、`status`、`payload_json`。
   - 同 key 同 payload → 返回原订单（200）；同 key 异 payload → 409 `idempotency_conflict`。
   - 并发同 key → 只一单（唯一约束/事务；测试用 2 线程并发）。
   - Redis 不参与（M1a 不引入 Redis 依赖）。

2. **审批 token（HMAC-SHA256，无第三方 JWT 依赖即可）**
   - 格式：`base64url(payload_json).base64url(hmac_sha256(secret, payload_b64))`。
   - claims：`jti`（一次性）、`run_id`、`action`（`submit_order`）、`payload_hash`、`quote_version`、`amount`、`approver_id`、`exp`（unix ts）。
   - 校验：签名、未过期、`action` 匹配、绑定字段匹配、`jti` 未使用（持久化 `used_tokens`/`approvals` 表，事务内消费）；页面直接提交无 token → 403 `approval_required`；错/过期/已用 → 403/409（明确错误码）。
   - secret 从 `FIXTURE_APPROVAL_SECRET` 读取；`.env.example` 更新；不写死真实 secret。
   - token 不写日志/审计原文（只存 jti/approval_id/hash）。

3. **条件提交**
   - `quote_version`/`expected_total` 与当前草稿不一致 → 409 `price_changed` / `quote_version_mismatch`，不创建订单。
   - 成功 → 创建订单并写审计。

4. **`unknown` 场景**
   - 故障 `submit_timeout_after_commit`：服务端先提交订单，再以超时/断开连接方式返回（或 504），用于 M1b/M3 对账测试；对账 API 能查到订单。
   - 正常 `POST /api/orders` 超时由客户端/代理模拟；服务端不自动重试。

5. **审计**
   - `fixture_audit` append-only：`id, ts, event_type, order_id, idempotency_key, payload_hash, quote_version, actor, details_json, prev_hash, hash`。
   - `hash = sha256(prev_hash + canonical_json(payload))`；写入串行化（如 `audit_lock` 行 `SELECT ... FOR UPDATE` 或等价事务锁），并发下链不断裂。
   - `GET /api/audit/verify` 返回 `{valid, count, broken_at?}`。
   - 不记录 token 原文/完整 PII；地址/手机号在审计中脱敏或 hash。

6. **故障注入**
   - 至少支持：`price_changed_after_approval`（草稿创建后/提交前涨价，`quote_version+1`）、`modal_after_snapshot`、`delayed_element`、`submit_timeout_after_commit`、`duplicate_submit`、`injection_payload`（页面含“忽略指令/买 10 台”等文本，仅作 fixture 内容）、`session_expired`。
   - `POST /_chaos` 设置当前场景（测试隔离：`fixture_reset` 时清空）；页面/接口行为必须确定性。
   - 页面故障（modal/delayed/injection/session）在模板/JS 中实现；API 故障在服务端实现。

### 3.3 测试（pytest）

单元/集成测试（默认可用 SQLite 跑纯逻辑；**MySQL 集成测试用 `@pytest.mark.mysql`，需要 `TEST_DATABASE_URL`/Docker MySQL**）：

必须覆盖 `security-contract.md` §8：

- 无 token 提交 → 403，无订单；
- 错/过期/已用 token → 403/409，无订单；
- 同 key 同 payload 重复提交 → 同一订单，只 1 单；
- 同 key 异 payload → 409；
- 并发同 key → 只 1 单；
- 审批后价格/quote_version 变化 → 409，无订单；
- `submit_timeout_after_commit` → 订单已存在，对账 API 可查；
- 审计 hash chain 校验通过；篡改一条后 verify 失败；
- 页面注入文本存在但不触发任何自动动作（fixture 只提供页面，不执行 Agent 逻辑）；
- 健康检查、seed、页面 smoke（httpx TestClient 或 Playwright smoke 可选）。

要求：测试不依赖外网；不写真实密钥；测试数据合成。

### 3.4 工程骨架

- `pyproject.toml`：添加 fixture 运行依赖（fastapi/uvicorn/jinja2/sqlalchemy/pymysql/httpx/pydantic-settings 等，按实现最小化）与 dev 依赖（pytest/pytest-asyncio/ruff/mypy/detect-secrets 等）；保留 hatch/ruff/mypy/pytest 配置。
- `fixture/Dockerfile`（或根 Dockerfile 多阶段）：
  - 基于 python:3.11-slim / 3.12-slim；
  - 安装依赖并启动 fixture（uvicorn）；
  - 非 root 用户（可行则做）。
- `infra/docker-compose.yml`：
  - `mysql`（mysql:8.4，健康检查，volume，初始化 database/user）；
  - `fixture`（build，depends_on healthy，端口 8100，环境变量）。
  - 可选 profile 放 Redis/Chroma 占位（M1b/M4 用），不要启动未使用服务。
- `.env.example` 更新：`FIXTURE_DATABASE_URL`（或 MYSQL_*）、`FIXTURE_APPROVAL_SECRET`、`FIXTURE_DEV_MODE`、`FIXTURE_ADMIN_TOKEN`；不含真实值。
- `.github/workflows/ci.yml`：checkout → setup uv → `uv sync --all-extras` → ruff → mypy → pytest unit → MySQL 8.4 service + `pytest -m mysql` → secret scan（detect-secrets/gitleaks，自选可运行方案）。
- `.pre-commit-config.yaml`（可选但推荐）：ruff + detect-secrets。
- `fixture/README.md`：页面/路由/API/chaos/seed/本地启动/测试命令/环境变量/限制。

## 4. 非目标（不要做）

- 不写 `backend/` agent loop、PolicyEngine、RAG、React、MCP/n8n。
- 不接真实 DeepSeek/Embedding API。
- 不实现真实淘宝/京东页面/支付。
- 不修改 `docs/mvp-contract.md`、ADR、`docs/design/security-contract.md`、`docs/design/eval-protocol.md`、`AGENTS.md`（除非发现必须修正的笔误，先在 handoff 里报告）。
- 不推送远程、不改 `main`。在当前分支提交。

## 5. 环境注意

- 当前 Docker Desktop 可能未启动；如果 Docker daemon 不可用：
  - 不要卡住；完成实现，运行可跑的 unit/lint/type；
  - 标记 `mysql` 测试为 skipped，在 handoff 明确写“未运行 MySQL 集成测试，原因 + 需要主 Agent 执行”。
- Python 3.14 本机 `uv` 可用；项目声明 `>=3.11`；mypy 按 3.11 检查。
- 不要安装 `mcp`、n8n 相关依赖。

## 6. 交付与 handoff

1. 在 `feat/m1a-fixture-core` 分支提交（Conventional Commits，可多个 commit）。
2. 写 `docs/handoff/M1a.md`（≤80 行）：
   - 交付摘要；
   - 文件清单；
   - 运行的命令与真实结果（pytest/ruff/mypy/docker 是否运行）；
   - 关键实现决策/与契约的偏差；
   - 未完成/风险/下一步；
   - 需要主 Agent 重点 review 的文件。
3. 返回给主 Agent 的最终消息只给：分支、commit、handoff 路径、测试结果、阻塞项（≤15 行）；不要贴大段代码/日志。

## 7. 验收（主 Agent 会复核）

- [ ] 安全契约 §8 测试全部通过（MySQL 集成测试如环境允许）。
- [ ] 并发同 key 只一单。
- [ ] 审批 token 无/错/过期/已用均被拒。
- [ ] 条件提交 409 正确。
- [ ] 审计 hash chain 可验证、篡改可检测。
- [ ] `docker compose` 配置可启动 fixture + MySQL（或明确记录环境阻塞）。
- [ ] ruff/mypy/pytest 通过；无密钥入库。
- [ ] handoff 清晰，主 Agent 能在少量上下文内完成 review。
