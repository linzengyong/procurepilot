# M1b1 任务卡：后端骨架 + 状态机 + Headless 审批 + 脚本化垂直切片

- 里程碑：M1b1（W2 前半，M1b 拆为 M1b1/M1b2）
- 分支：`feat/m1b1-backend-core`（从 `main` 创建；不推送、不改 `main`）
- 负责人：opencode subagent（实现）/ 主 Agent（review）/ 项目所有者（最终 review）
- 状态：In Progress
- 后续：M1b2（eval 场景骨架 + 5 条初始场景 + CI/Compose 全量整合）在 M1b1 合并后另派

## 1. 目标

在 M1a fixture 安全契约之上，交付 ProcurePilot 的**后端最小核心**：

- FastAPI 后端骨架 + MySQL 8.4 + Redis；
- ADR 0003 的 `TaskState`/`RunStatus` 状态机；
- 与 fixture 完全兼容的 HMAC 审批 token 签发 + headless 审批 stub（demo 用户会话）；
- 脚本化（无 LLM）采购 Agent 垂直切片：创建草稿 → 等待审批 → 经理批准/拒绝 → 提交 fixture → 验证订单/对账 → 落库与审计；
- 单元 + MySQL 集成 + 端到端测试；Alembic 迁移；Docker Compose backend/redis；CI 更新。

**不接真实 DeepSeek、不做 RAG、不做 React、不做 Playwright、不做 eval 5 条场景**（M1b2/M2 再做）。

## 2. 必读输入

- `docs/mvp-contract.md` v0.2
- `docs/adr/0003-agent-state-machine.md`（核心）
- `docs/design/security-contract.md`
- `docs/adr/0004-extension-seams-mcp-n8n.md`（边界：M1b 不实现 MCP/n8n）
- `fixture/README.md`（审批令牌格式、API、错误码、金额字符串）
- `fixture/security.py`、`fixture/service.py`（只读参考，**backend 生产代码不得 import fixture**）
- `AGENTS.md`
- `docs/handoff/M1a.md`（M1a 已验证事实与限制）

## 3. 范围（必须交付）

### 3.1 后端包与配置

包布局（遵守 AGENTS.md）：

- `backend/app/`：FastAPI 组合根、路由、配置、DB、Redis、FixtureClient、demo session 依赖
- `backend/agent/`：状态机、脚本化 agent、审批/工具网关逻辑（可放 `approval.py`/`scripted.py`）
- `backend/model/`：仅放占位（M2 才接真实模型）；不要提前实现 LLM
- 不要创建 `backend/rag/`、`gateway/` 的实质代码（M4）；目录可暂缺

配置（pydantic-settings，读环境变量）：

- `APP_ENV`、`APP_HOST`、`APP_PORT`、`APP_LOG_LEVEL`
- `DATABASE_URL`（MySQL 8.4：`mysql+pymysql://...`）或复用 `MYSQL_*` 拼装；文档写清
- `REDIS_URL`（默认 `redis://localhost:6379/0`）
- `FIXTURE_BASE_URL`（默认 `http://localhost:8100`）
- `FIXTURE_ADMIN_TOKEN`（调用 fixture 审计/管理接口时需要时使用）
- `APPROVAL_SIGNING_SECRET`（**必须显式配置，非空；与 fixture 的 `FIXTURE_APPROVAL_SECRET` 同值**）
- `APPROVAL_TIMEOUT_SECONDS`（默认 600）
- `MAX_STEPS` / `MAX_TOKENS_PER_RUN` / `MAX_SECONDS_PER_RUN`（M1b 可只读入状态，不强制预算）

**不要**在配置里给 `APPROVAL_SIGNING_SECRET` 真实默认值；为空时启动失败（fail-closed）。

### 3.2 MySQL 8.4 + Alembic

- 根目录 `alembic.ini` + `backend/migrations/env.py` + 初始迁移（`backend/migrations/versions/0001_...`）。
- 表（表名与字段自定，但需覆盖语义；不要与 fixture `fixture_*` 表冲突）：
  - `runs`：`run_id` PK、`task`、`task_state`、`run_status`、`stop_reason`、`policy_version`、`seed_version`、`budget_json`、`result_json`、`created_at`、`updated_at`
  - `steps`：`step_id` PK、`run_id`、`step_no`、`node`、`action`、`status`、`payload_json`、`duration_ms`、`created_at`；`UNIQUE(run_id, step_no)`
  - `approvals`：`approval_id` PK、`run_id`、`action`、`payload_hash`、`quote_version`、`amount_cents`、`approver_id`、`decision`（`pending`/`approved`/`rejected`/`stale`）、`jti`、`reason`、`expires_at`、`decided_at`、`created_at`
  - `audit_events`：`id` PK、`run_id`、`event_type`、`actor`、`payload_hash`、`details_json`、`prev_hash`、`hash`、`created_at`；append-only hash chain（同 M1a 思路；MySQL 行锁/锁表串行）
  - `audit_lock`（或等价锁行）
- `alembic upgrade head` 必须能在 MySQL 8.4 上执行；测试覆盖迁移（或至少集成测试初始化用 Alembic）。
- **不要**让 backend 与 fixture 共用同一个测试 schema；测试用独立测试库。

### 3.3 Redis

- 真实 Redis 客户端（`redis` 包，同步或异步自选；与 FastAPI/DB 风格一致）。
- 最少用途：`POST /api/runs` 与审批动作的简单限流（Redis `INCR`+过期，阈值可配置且测试时宽松）；可选缓存 fixture 健康检查结果。
- `GET /healthz` 返回 `{status, database, redis, fixture}`（fixture 不可达时 healthz 返回 503 或 `degraded`，文档写清；不要假装 ok）。
- 测试：Redis 不可用时 unit 用 fake/in-memory 实现；集成测试可用真实 Redis（CI service/Docker）或明确记录未运行项。

### 3.4 状态机（ADR 0003）

- `TaskState`：`planning`、`awaiting_user_confirmation`、`awaiting_approval`、`executing`、`unknown`、`reconciling`、`awaiting_payment`、`completed`、`rejected`、`failed`、`paused_budget`、`cancelled`
- `RunStatus`：`running`、`paused`、`completed`、`failed`、`cancelled`
- 迁移表/校验函数：非法迁移抛结构化错误；单元测试覆盖：
  - `unknown` 不能直接回 `executing`；
  - `rejected` 不能到 `awaiting_payment`/`completed`；
  - `awaiting_approval` → `executing` 仅审批通过；
  - `awaiting_payment` → `completed` 仅外部确认/验证；
  - 终态不可再迁移（除 ADR 允许的 `rejected → planning` 例外，M1 可先不支持自动替代）。
- 明确 `TaskState` → `RunStatus` 映射；在 `backend/README.md` 或代码 docstring 写清。
- 脚本化 Agent 的失败/拒绝/涨价/超时路径必须走状态机，不得直接写字段绕过。

### 3.5 审批 token 与 Headless 审批

**token 格式必须与 fixture 完全兼容**（见 `fixture/README.md` §审批令牌格式）：

- `base64url(canonical_json(claims)) + "." + base64url(hmac_sha256(secret, payload_b64))`
- claims：`jti`、`run_id`、`action=submit_order`、`payload_hash`、`quote_version`、`amount`（两位小数字符串，如 `"3499.00"`）、`approver_id`、`exp`（unix 秒）；同时写 `expires_at` 与 `exp` 同值以兼容 fixture。
- 一次性：backend 生成 `jti` 并写 `approvals`；审批通过后签发 token，**不落库明文 token**；fixture 服务端消费 jti。backend 在审批记录里保存 jti/decision/decided_at。
- **Demo 会话身份（MVP 无真实 auth/RBAC）**：
  - 请求头 `X-Demo-User` 取值 `employee` / `manager` / `finance`；映射固定用户/角色。
  - 缺失/未知 → 401 `demo_user_required`/`unknown_demo_user`。
  - 创建 run 需要 `employee`；审批/拒绝需要 `manager`；其他角色 → 403 `role_forbidden`。
  - 审批人 `approver_id` 取自会话（如 `manager`），**不信任请求体**。
- Headless 审批 API：
  - `POST /api/runs`（employee）：请求含 `task` + `merchant_id` + `sku` + `qty` + `shipping` + `invoice`（或提供合理默认，但测试要能指定 sku/shipping）；脚本化 agent 调 fixture `POST /api/drafts`，落库 run/steps/approval，返回 `run_id`、`task_state=awaiting_approval`、`approval_id`、草稿摘要。
  - `POST /api/approvals/{approval_id}/approve`（manager）：检查 pending + 未过期；签发 token；Tool Gateway 调用 fixture `POST /api/orders`；处理结果：
    - 200：调 fixture 对账 `GET /api/orders/{id}` 或 `GET /api/orders?idempotency_key=...` 验证 → `awaiting_payment`；记录 `order_id`/订单摘要；`stop_reason=awaiting_payment`；返回 run 摘要。
    - 409 `price_changed`/`quote_version_mismatch`：approval 标记 `stale`；run → `awaiting_user_confirmation`（或 ADR 允许的状态并文档化）；不创建订单；返回结构化错误/状态（HTTP 409 或 200+状态，文档明确）。
    - 403/409 token 类：不创建订单；approval 保持/标记失败；run → `failed`；返回结构化错误。
    - 504 `submit_timeout_after_commit`：不要重复提交；调只读对账 `GET /api/orders?idempotency_key=...`；查到 → `awaiting_payment`；查不到 → `failed`/人工接管（记录 `unknown`→`reconciling` 步骤）；**绝不自动重提**。
    - fixture 不可达/超时：run 保持 `executing` 或 `unknown`？按 ADR 语义处理并文档化；不得伪造成功；返回 502/503 结构化错误。
  - `POST /api/approvals/{approval_id}/reject`（manager，可选 `reason`）：approval `rejected`；run → `rejected`；不签发 token、不调 fixture；返回 run。
  - `GET /api/runs/{run_id}`：返回 run、steps、approval 摘要（不含 token 明文）、订单摘要。
  - 可选 `GET /api/runs`、`GET /api/approvals/{id}`。
- 审批窗口过期：approve 时 `expires_at` 已过 → 409 `approval_expired`，不签发 token。
- 幂等：重复 approve 已 approved 的审批 → 不重复下单；返回当前 run/错误（文档明确）；重复 reject 同理。

### 3.6 审计（backend）

- 每次 run 生命周期写 `audit_events`，至少：`run_created`、`draft_created`、`approval_requested`、`approval_approved`/`approval_rejected`、`order_submitted`、`order_verified`/`order_reconciled`、`price_changed`、`run_failed`。
- hash chain：`hash = sha256(prev_hash + canonical_json(payload))`；首行 `prev_hash="0"*64`；MySQL 串行写入（锁行/锁表）；`verify_audit_chain()` 可在测试/内部调用。
- 不记录 token 原文/密钥/完整 PII（shipping/invoice 脱敏或 hash，参考 fixture；可复用 `fixture/canonical.py` 的脱敏思路但不要 import fixture）。
- 审计事件与 fixture 审计通过 `run_id`/`approval_id`/`idempotency_key` 可关联（fixture 订单响应含 idempotency_key/order_id）。

### 3.7 测试（pytest）

- 单元：
  - 状态机迁移合法/非法/终态；
  - token 签发与 fixture `verify_token` 兼容（测试可 import `fixture.security` 做契约验证；**生产代码不得 import fixture**）；
  - 脱敏/审计 hash chain/篡改检测；
  - demo session 权限（employee/manager/未知名/角色不足）。
- 集成（`@pytest.mark.mysql`，`TEST_DATABASE_URL` + `TEST_REDIS_URL` 可选）：
  - Alembic 迁移/表存在；
  - 真实 MySQL + 真实 Redis（若可用）+ 真实 fixture 应用（进程内 ASGI/线程或 HTTP 均可）端到端：
    - happy path：employee 创建 run → manager approve → 订单 verified → `awaiting_payment`；fixture 审计只有 1 单；backend 审计链 valid；run/steps/approval 状态正确。
    - reject：manager reject → run `rejected`，fixture 0 单。
    - price_changed chaos：approve → 409 → approval stale/run 待确认，0 单；fixture 审计无 order_created。
    - submit_timeout_after_commit chaos：approve → 504 → 对账查到订单 → `awaiting_payment`，0 重复单。
    - 重复 approve：不重复下单。
    - 角色错误：employee 调 approve → 403；未知 demo user → 401。
  - 无外网/真实密钥。
- 不要求 Playwright/真实 LLM/RAG/React。

### 3.8 Docker Compose / CI / 文档

- `backend/Dockerfile`（python:3.12-slim + uv；COPY pyproject/uv.lock/README/LICENSE/backend；`uv sync --frozen --no-dev --no-editable`；非 root；启动 `uvicorn backend.app.main:app`；端口 8000）。
- 更新 `infra/docker-compose.yml`：
  - 加 `backend` 服务（build backend/Dockerfile；depends_on mysql healthy、redis healthy、fixture healthy；端口 `127.0.0.1:8000:8000`；healthcheck `/healthz`）。
  - `redis` 去掉 `profiles: ["m1b"]`（M1b 默认启动），端口绑定 `127.0.0.1:6379:6379`。
  - `mysql`、`fixture` 端口绑定 `127.0.0.1`。
  - **安全加固（M1a review）**：`FIXTURE_APPROVAL_SECRET` 不再使用默认值：compose 用 `${APPROVAL_SIGNING_SECRET:?set APPROVAL_SIGNING_SECRET in .env}` 同时注入 backend `APPROVAL_SIGNING_SECRET` 与 fixture `FIXTURE_APPROVAL_SECRET`；`FIXTURE_ADMIN_TOKEN` 使用 `${FIXTURE_ADMIN_TOKEN:?set FIXTURE_ADMIN_TOKEN in .env}`（或提供安全默认并文档说明，主 Agent 倾向要求显式）。`.env.example` 增加 `APPROVAL_SIGNING_SECRET=dev-only-approval-secret-change-me` 并注明本地占位符。
  - 不要启动 Chroma（保留 m4 profile）。
- `.env.example` 更新 backend 变量（`DATABASE_URL`/`REDIS_URL`/`APPROVAL_SIGNING_SECRET` 等），仅占位符。
- `.github/workflows/ci.yml`：增加 backend job（ruff/mypy/unit）；`mysql-integration` 增加 Redis service 并运行 backend mysql 集成测试（如可行）；`docker-build` 增加 backend 镜像构建。
- `backend/README.md`：启动、环境变量、API、状态机映射、审批/错误码、测试命令、限制（demo auth、无 LLM、无 eval 场景 M1b2）。
- 更新 `AGENTS.md` 常用命令（uvicorn backend、alembic、pytest markers）如需要（小改；不要改合同/ADR/安全契约）。

## 4. 非目标（不要做）

- 不接 DeepSeek/LLM、不做 Prompt/ReAct 多步 loop（M2）。
- 不实现 Playwright/MCP/n8n/RAG/Model Gateway/React。
- 不实现 eval 5 条场景（M1b2）；不写 `eval/` runner。
- 不修改 `docs/mvp-contract.md`、ADR、`docs/design/*`、`fixture/security.py` 的 token 语义；如发现契约冲突写 handoff。
- 不改 fixture 核心逻辑（除必要的前端/端点安全加固，如需加 audit 鉴权请先评估测试影响；主 Agent 建议将 audit 鉴权留到 M1b2/后续，本任务优先 compose secret/port 加固）。

## 5. 环境注意

- Docker Desktop 可用（M1a 已验证）；MySQL 8.4 与 fixture 镜像已缓存。Redis 镜像可能需要拉取。
- 本机 Python 3.14 + uv；`UV_LINK_MODE=copy`。
- 测试不要连接开发库；用 `procurepilot_test`/独立 schema；测试会 drop/create 表。
- 不要写真实密钥/凭据；`.env` 不入库。

## 6. 交付与 handoff

1. 在 `feat/m1b1-backend-core` 分支提交（Conventional Commits，可多个 commit）。
2. 写 `docs/handoff/M1b1.md`（≤90 行）：
   - 交付摘要/文件清单；
   - 运行命令与真实结果（ruff/mypy/pytest/alembic/docker compose/镜像构建）；
   - 关键决策/与契约偏差；
   - 未完成/风险/下一步；
   - 主 Agent 重点 review 文件。
3. 最终回复主 Agent ≤15 行：分支、commit、handoff 路径、测试结果、未运行项/阻塞、重点 review 文件。不要贴大段代码/日志。

## 7. 验收（主 Agent 复核）

- [ ] `alembic upgrade head` 在 MySQL 8.4 成功。
- [ ] 状态机测试覆盖 ADR 硬不变量。
- [ ] token 与 fixture 兼容（fixture 接受 backend 签发的 token）。
- [ ] 垂直切片 happy/reject/price_changed/timeout_reconcile/重复 approve/角色错误 测试通过。
- [ ] backend 审计 hash chain 可验证；无 token/PII 明文。
- [ ] `docker compose up --build` 起 mysql/redis/fixture/backend 且 health 正常。
- [ ] ruff/mypy/pytest（unit + MySQL integration）通过；secret scan 通过。
- [ ] handoff 清晰，主 Agent 能在少量上下文内 review。
