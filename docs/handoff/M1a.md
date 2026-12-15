# M1a Handoff — Fixture 商城核心 + 安全契约 + 工程骨架

- 分支：`feat/m1a-fixture-core`（从 `main` 创建，未推送）
- 范围：仅 fixture / 测试 / infra / CI / 文档；未改合同、ADR、安全契约、评测协议、AGENTS.md；未实现 backend agent、RAG、React、MCP/n8n

## 交付摘要

- `fixture/` FastAPI + SQLAlchemy 2 + Jinja2 双店面（NorthShop / StarMall）：搜索、详情、结算、订单状态；稳定 `data-testid`；无前端构建链。
- 安全契约：MySQL/SQLite 原子幂等 `UNIQUE(merchant_id,idempotency_key)`；HMAC-SHA256 一次性审批令牌（`fixture_used_tokens` 事务内消费）；`quote_version`/`expected_total` 条件提交；append-only hash chain 审计（MySQL `SELECT ... FOR UPDATE` 行锁 + 锁定读，SQLite 进程内写锁）；7 类确定性 chaos；只读对账 API。
- 数据：`seed_v1.json`（2×8=16 SKU；3 款政策合规候选含涨价目标 `NS-L5`；缺货/延迟目标 `NS-F8`）、`policy_v1.json`。
- 工程：pyproject 依赖 + `uv.lock`、`fixture/Dockerfile`、`.dockerignore`、`infra/docker-compose.yml`、`.env.example`、`.github/workflows/ci.yml`、`.pre-commit-config.yaml`、`.secrets.baseline`、`fixture/README.md`。

## 文件清单（新增/修改）

- 代码：`fixture/{config,canonical,errors,security,models,db,catalog,chaos,audit,schemas,service,app,main}.py`、`fixture/data/*.json`、`fixture/templates/*.html`、`fixture/static/app.{css,js}`
- 测试：`tests/fixture/{conftest,helpers,test_security_contract,test_security_unit,test_mysql_integration}.py`
- 工程/文档：`pyproject.toml`、`uv.lock`、`fixture/Dockerfile`、`.dockerignore`、`fixture/README.md`、`infra/docker-compose.yml`、`infra/README.md`、`.env.example`、`.github/workflows/ci.yml`、`.pre-commit-config.yaml`、`.secrets.baseline`、`.gitignore`（放行 `fixture/data`）

## 运行的命令与真实结果

- `uv sync --all-extras`：成功（56 packages；本地 Windows 需 `UV_LINK_MODE=copy` 规避硬链接权限错误）
- `uv run ruff check backend/ fixture/ tests/`：`All checks passed!`
- `uv run mypy fixture/ tests/`：`Success: no issues found in 21 source files`
- `uv run pytest -q`：`34 passed, 3 skipped`（review-fix 后；3 个为 `@pytest.mark.mysql`，因 `TEST_DATABASE_URL` 未设置 skipped）
- `uv run pytest -m "not mysql" -q`：`34 passed, 3 deselected`
- `uv run pytest -m mysql -q`：`3 skipped, 34 deselected`（**仍未运行 MySQL 集成测试**：Docker daemon 不可用，`docker info` 连接 `desktop-linux` 失败；本机无 mysqld/MySQL 服务）
- `uv run detect-secrets-hook --baseline .secrets.baseline <git ls-files>`：exit 0（基线仅 3 个占位符/字母表误报，均 `is_secret=false`）
- `docker compose -f infra/docker-compose.yml config --quiet`：exit 0；配置确认 `FIXTURE_DEV_MODE: "false"`
- 真实 uvicorn + SQLite smoke：`/healthz`、`/northshop?q=Lumen`、`/static/app.css`、`/openapi.json`、draft→token→order→订单页、`/api/audit/verify` 全部通过
- `uv build --wheel` 后检查 wheel：包含 `fixture/data`、`fixture/templates`、`fixture/static`
- Dockerfile 构建上下文模拟（仅复制 Dockerfile 声明文件到临时目录）：`uv build --wheel` 与 `uv sync --frozen --no-dev --no-editable` 成功，安装后的包可加载 `fixture/data`/`templates`
- **仍未运行**：`docker build -f fixture/Dockerfile .`、`docker compose up`（Docker daemon 不可用），仅做静态检查与上下文模拟；需主 Agent 在有 Docker 环境复核

## 关键实现决策 / 与契约的偏差（未修改契约文件）

1. **令牌过期字段冲突**：`security-contract.md` §3 写 `expires_at`，任务卡写 `exp`（unix 秒）。dev 签发同时写两者（同值）；校验接受任一，同时存在必须相等。已在 `fixture/README.md` 记录，建议 owner 统一文档。
2. **金额序列化**：API 响应金额统一两位小数字符串（如 `"3499.00"`），请求接受 number 或 string；README 已说明，避免浮点误差。
3. **涨价故障触发点**：`price_changed_after_approval` 仅在 token 已绑定到该草稿快照（`payload_hash` 匹配）且 `idempotency_key` 与草稿一致、且无既有订单回放/冲突后，才在条件提交前触发：商品价改为 `chaos_price`（4499 > 预算 4000），草稿 `quote_version+1`、`payload_hash/expected_total` 更新并写 `price_changed` 审计，返回 `409 price_changed`；错误/未绑定 token、key 不匹配、幂等回放/冲突均不改价。新草稿按新价重新审批后可成功。`DELETE /_chaos` 只清场景，恢复种子价/清数据用 `/_admin/reset`。
4. **重复提交故障**：`duplicate_submit` 为服务端模拟幂等重放 + `order_duplicate_replay` 审计（页面 JS 不持有 token，无法模拟带 token 双提交）。
5. **幂等重放与 token**：同 key 同 payload 重复/并发返回原单 200（含同一已用 token 重放；若新 token 未用则消费并绑定原单）；已用 token 用于**另一个**订单 → `409 approval_token_used`。`approval_token` 缺失/空 → `403 approval_required`。
6. **审计细节**：hash 覆盖 `{ts,event_type,order_id,idempotency_key,payload_hash,quote_version,actor,details}`（不含自增 id）；首行 `prev_hash="0"*64`；`broken_at` 为审计行 id；不记录 token 原文/完整 PII（地址/税号哈希、手机/姓名脱敏）。尾部截断不在威胁模型内（README 已注明）。
7. **额外端点**：`GET /api/drafts/{id}`、`GET/DELETE /_chaos`、`GET /_chaos`、`POST /_admin/reset`、`POST /_admin/seed`、`GET /healthz`（README 已列全）。
8. **依赖**：新增 fastapi/uvicorn/jinja2/sqlalchemy/pymysql/cryptography（MySQL 8.4 `caching_sha2_password` 需要）/pydantic/pydantic-settings/httpx；dev 增 detect-secrets。未安装 mcp/n8n。
9. Compose profile 占位：`redis`（`m1b`，redis:7-alpine）、`chroma`（`m4`，`chromadb/chroma:0.5.23`，M4 时再确认 tag）。

## Review-fix 记录（主 Agent 第一轮 review）

1. **Dockerfile/上下文**：Dockerfile 补 COPY `README.md`、`LICENSE`（`pyproject.toml` 的 `readme` 字段与构建元数据所需）；新增根 `.dockerignore`（排除 `.venv/.git/.github/data/docs/tests/frontend/eval/node_modules/__pycache__/*.sqlite` 等，保留 `fixture/`、`backend/`、`pyproject.toml`、`uv.lock`、`README.md`、`LICENSE` 及 `fixture/data`）。已做上下文模拟验证，仍**未实跑 `docker build`**（daemon 不可用）。
2. **Dev mode 默认收紧**：`infra/docker-compose.yml` 与 `.env.example` 的 `FIXTURE_DEV_MODE` 默认改为 `false` 并注明仅本地 M1a 手工 demo 可临时设 `true`、M1b 用 backend Approval Service；`fixture/README.md` 启动说明同步；测试中显式 `dev_mode=True` 不变。
3. **涨价时序修复**：`submit_order` 将 `_maybe_apply_price_change` 移到 token 绑定该草稿快照（`payload_hash`）+ `idempotency_key` 与草稿匹配之后；既有订单回放/冲突、key 不匹配、错误绑定均不改价不写 `price_changed`；触发后重读 draft 再做条件提交校验。新增测试 `test_price_changed_chaos_requires_token_bound_to_draft_before_price_mutation` 覆盖错误 payload_hash（403、草稿价/版本不变、无 `price_changed` 审计）与错误 key（409、同样不改价），并验证有效 token 仍触发 409。

## 主 Agent 复核结果（2026-12-15）

- Docker daemon 恢复后，主 Agent 实跑：
  - `docker compose -f infra/docker-compose.yml up -d --build`：成功；`infra-mysql-1`（mysql:8.4，healthy）+ `infra-fixture-1`（healthy，8100）。
  - Fixture 容器 smoke：`/healthz` 200；`/northshop?q=Lumen` 200 含 Lumen；无 token `POST /api/orders` → 403。
  - 独立测试库 `procurepilot_test` 上 `TEST_DATABASE_URL=... uv run pytest -m mysql -q`：首次失败为测试 helper 的 admin token 与 MySQL 测试 settings 不一致（401 admin_unauthorized）；修复 `set_chaos` 支持 headers 后 **3 passed**。
  - 带 MySQL 全量：`TEST_DATABASE_URL=... uv run pytest -q` → **37 passed**。
- 其余复核：`ruff` / `mypy` 通过；secret scan exit 0；`docker compose config --quiet` exit 0。
- 结论：M1a 可合并（等待项目所有者最终 review）；容器在验证后已停止。

## 未完成 / 风险 / 下一步

- GitHub Actions 尚未在远程实际运行（仓库未推送）；CI 配置静态检查/本地等价命令已通过。
- MySQL 集成测试已在 MySQL 8.4 容器实跑通过；后续 CI 需确认 GitHub Actions service 环境一致。
- Docker 镜像构建已通过 compose 实跑；后续如改依赖/文件需重新验证。
- SQLite 仅单进程/测试；生产式运行用 MySQL。M1b 需把 `fixture` 路由/错误码/令牌 claims 与 README 对齐（尤其 `exp`/`expires_at` 与金额字符串）。

## 需要主 Agent 重点 review 的文件

- 安全关键：`fixture/security.py`、`fixture/service.py`、`fixture/audit.py`、`fixture/models.py`、`fixture/app.py`
- 测试：`tests/fixture/test_security_contract.py`、`tests/fixture/test_mysql_integration.py`
- 工程：`fixture/Dockerfile`、`infra/docker-compose.yml`、`.github/workflows/ci.yml`、`.secrets.baseline`、`fixture/README.md`
