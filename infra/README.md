# Infra — 全量 Docker Compose（M6a）

一键启动 API + MySQL 8.4 + Redis 7 + Chroma + fixture + 前端容器（所有发布端口仅绑定 `127.0.0.1`）：

```bash
docker compose -f infra/docker-compose.yml up -d --build
docker compose -f infra/docker-compose.yml ps
# 结束并保留命名卷（mysql_data / chroma_data）
docker compose -f infra/docker-compose.yml down
```

- 干净环境（无 `.env`、无真实 key）即可启动：compose 为本地开发内置占位（`APPROVAL_SIGNING_SECRET=dev-only-approval-secret-change-me`、`FIXTURE_ADMIN_TOKEN=dev-only-change-me`），backend 与 fixture 共享同一审批签名占位；**仅为本地占位，非生产默认值，生产/共享环境必须覆盖**；backend 代码在 `APPROVAL_SIGNING_SECRET` 为空时仍 fail-closed。`FIXTURE_DEV_MODE=false`。
- 可选真实 DeepSeek/Embedding key：通过 shell 环境变量或未入库的 env 文件注入（Compose 默认读取 `infra/.env`；若使用仓库根 `.env` 请显式 `--env-file .env`，例如 `docker compose --env-file .env -f infra/docker-compose.yml up -d --build`），**绝不提交真实 key**。
- 离线默认：compose 中 `EMBEDDING_PROVIDER=${EMBEDDING_PROVIDER:-fake}`、`DEEPSEEK_API_KEY` 及 provider key 缺省为空、`AUTOMATION_EVENT_SINK=null`。因此容器健康检查、静态页面、审计/摘要与前端代理可离线工作；真实模型运行需提供 `DEEPSEEK_API_KEY`，真实向量检索需设置 `EMBEDDING_PROVIDER`（`siliconflow`/`dashscope`）与对应 key。换 embedding 模型后需重建 Chroma collection（`scripts/rebuild_rag_collections.py`）。若使用 `--env-file .env` 且沿用 `.env.example` 的 `EMBEDDING_PROVIDER=siliconflow`，需同时提供对应 key，或显式设为 `fake` 以离线演示。
- `.env.example` 仅含占位符与 compose 说明（`FRONTEND_PORT`、`CHROMA_PORT`、可选的 `PLAYWRIGHT_DOWNLOAD_HOST` 等），可复制为未入库的 `.env` 后按需修改。
- backend 镜像首次构建会安装 Playwright Chromium；网络受限时可用可选构建参数镜像加速（默认仍用 Playwright 官方源，不新增依赖）：`PLAYWRIGHT_DOWNLOAD_HOST=https://cdn.npmmirror.com/binaries/playwright docker compose -f infra/docker-compose.yml up -d --build`。

## 服务与端口（均 `127.0.0.1`）

| 服务 | 镜像/构建 | 宿主端口 | 说明 |
|---|---|---|---|
| `mysql` | `mysql:8.4` | `${MYSQL_PORT:-3306}` | 命名卷 `mysql_data`；healthcheck；首次初始化执行 `infra/mysql/init/01-test-databases.sql` 额外创建 `procurepilot_test` / `procurepilot_fixture_eval` 并授权默认用户 `procurepilot`（仅 fresh volume 生效，已有卷或自定义 `MYSQL_USER` 时需手动建库/授权） |
| `redis` | `redis:7-alpine` | `6379` | 限流 + 健康检查；非幂等真相源 |
| `chroma` | `chromadb/chroma:1.5.9` | `${CHROMA_PORT:-8001}` → 容器 `8000` | 默认启动（无 profile）；命名卷 `chroma_data` 挂载 `/data`（镜像 persist_path）；健康检查 `GET /api/v2/heartbeat` |
| `fixture` | `fixture/Dockerfile` | `8100` | 独立商城 fixture（`FIXTURE_DEV_MODE=false`）；纯 HTTP 服务、不启动浏览器，**镜像不安装 Chromium** |
| `backend` | `backend/Dockerfile` | `8000` | 启动时自动 `alembic upgrade head` 后运行 uvicorn；`CHROMA_MODE=http`、`CHROMA_HOST=chroma`、`CHROMA_PORT=8000`；`EVAL_REPORTS_DIR=/app/data/eval-reports`；镜像内置 Playwright Chromium（`PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`，`--with-deps chromium`，非 root `appuser` 可读可执行） |
| `frontend` | `frontend/Dockerfile`（node:24-alpine 构建 → nginx:1.27-alpine） | `${FRONTEND_PORT:-5173}` → 容器 `80` | 静态 SPA + 同源反代 `/api/`（保留路径、关闭 buffering/cache、读/写超时 180s 覆盖 120s SSE）与 `/healthz` → `backend:8000`；健康检查经 `/healthz` |

- 访问：前端 <http://127.0.0.1:5173>、后端 <http://127.0.0.1:8000/healthz>、fixture <http://127.0.0.1:8100/healthz>、Chroma <http://127.0.0.1:8001/api/v2/heartbeat>；后端与 fixture 审计验证 `GET /api/audit/verify`（`X-Demo-User: finance`）。
- 前端运行时镜像仅使用基础设施镜像：Node（MIT）、Alpine（MIT）、Nginx（BSD-2-Clause）；未新增 npm/Python 依赖；backend/fixture 仍为 `python:3.12-slim` + `uv sync --frozen --no-dev`。
- 数据持久化：`mysql_data` 与 `chroma_data` 命名卷；compose 不向仓库目录写 bind mount。`down` 保留卷，`down -v` 才会清空数据。
- 仅 backend 镜像安装 Chromium（运行时 browser observe 在 backend 容器内执行）；fixture 是纯服务器不启动浏览器。
- 测试库：fresh MySQL 卷自动创建 `procurepilot_test` / `procurepilot_fixture_eval`；本地跑 MySQL 集成测试时对 `127.0.0.1:3306` 使用 `procurepilot/procurepilot`（`?charset=utf8mb4`），`TEST_REDIS_URL=redis://127.0.0.1:6379/0`；测试结束清理测试表。
- 验证 compose 配置（无需 env）：`docker compose -f infra/docker-compose.yml config --quiet`。
- n8n 为 Post-MVP 外部可选组件，**不在本 compose 范围内**，本仓库脚本/冒烟不触碰 n8n 容器。
- 本地非容器开发仍可用 `docker compose -f infra/docker-compose.yml up -d mysql redis` 只起依赖，再按仓库根 README/`AGENTS.md` 运行后端/前端。
