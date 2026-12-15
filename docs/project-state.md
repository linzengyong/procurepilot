# ProcurePilot 项目状态 Checkpoint

- 更新时间：2026-12-15
- 仓库：`D:\workspace\procurepilot`
- 当前分支：`main`（工作树干净；未推送远程；GitHub 仓库尚未创建）
- 最新提交：`c7430ae Merge M1b1: backend core, state machine, headless approval, scripted vertical slice`
- 当前阶段：**M1b1 已合并**；下一步 **M1b2**（尚未开始）

## 1. 已完成的里程碑

| 里程碑 | 状态 | 关键提交/证据 |
|---|---|---|
| M0 合同/ADR/AI-Native/安全契约/评测协议 | ✅ v0.2 | `459209f`；`docs/mvp-contract.md`、`docs/adr/0001-0004`、`docs/design/security-contract.md`、`docs/design/eval-protocol.md` |
| M1a Fixture 商城核心 + 安全契约 + Docker/CI | ✅ 已合并 | merge `4697bec`；`fixture/`、`docs/handoff/M1a.md` |
| M1b1 后端骨架 + 状态机 + Headless 审批 + 脚本化垂直切片 | ✅ 已合并 | merge `c7430ae`；`backend/`、`backend/migrations/`、`docs/handoff/M1b1.md` |
| M1b1 Finding 1 修复（审批失败/重放恢复语义） | ✅ 已复核 | `a24c72a`；失败 `decision=failed`；`approved` 重放先只读对账，404 且未过期则同 jti 重签提交一次 |

## 2. 关键决策（已锁定）

- 主叙事：**安全 + 评估**；RAG/模型调用层/只读运行图/MySQL/Redis 为支撑。
- 模型：DeepSeek `deepseek-flash`（官方模型 ID，V4.1-Flash-1214）；embedding 主硅基流动 `BAAI/bge-m3`、备阿里云百炼 `text-embedding-v4`。
- 数据层：MySQL 8.4 + Redis 7 + Chroma（M4 引入）；Redis 只做限流/缓存/快速预检，**不是幂等真相源**。
- 幂等/审批：fixture MySQL 原子幂等 + 一次性 HMAC 审批 token（`exp`/`expires_at` 同值、金额两位小数字符串）+ 条件提交 + 只读对账；fixture 服务端审计为订单事实权威源。
- 状态机：ADR 0003；12 TaskState / 5 RunStatus；例外：`executing/reconciling → awaiting_user_confirmation` 仅 `quote_revalidation_failed=True` 允许。
- Demo 会话：`X-Demo-User: employee | manager | finance`（固定用户；审批人取自会话；不做租户/RBAC）。
- MCP/n8n：**MVP 不实现**，只预留 `ToolSource`/`ToolRegistry` 与 `AutomationEventSink` + `eval/report.json` 契约（ADR 0004）；n8n 为 Post-MVP/Optional/advisory，不进 Agent 运行时。
- 其他明确不做：真实淘宝/京东自动下单、支付自动化、拖拽画布/通用 YAML 工作流引擎、多 Agent、GraphRAG、K8s、自部署 Langfuse。
- Compose：端口绑定 `127.0.0.1`；`APPROVAL_SIGNING_SECRET` 与 `FIXTURE_ADMIN_TOKEN` 必填（无默认）；`FIXTURE_DEV_MODE` 默认 false。

## 3. 验证基线（最近一次主 Agent 实测）

- `uv run ruff check backend/ fixture/ tests/`：通过
- `uv run mypy backend/ fixture/ tests/`：通过（56 files）
- `uv run pytest -m "not mysql" -q`：**122 passed, 14 deselected**
- `TEST_DATABASE_URL=...procurepilot_test TEST_REDIS_URL=redis://127.0.0.1:6379/0 uv run pytest -m mysql -q`：**14 passed**
- `docker compose up -d --build`（提供 `APPROVAL_SIGNING_SECRET`/`FIXTURE_ADMIN_TOKEN`）：mysql/redis/fixture/backend healthy；`/healthz` 全 ok；E2E smoke 通过（创建→审批→awaiting_payment，审计 valid，重复 approve 不增单）
- 容器已 `docker compose down`（保留 volume）；n8n 容器未动。
- 未运行：GitHub Actions 远程流水线（仓库未推送）。

## 4. 已知未完成/风险

- **M1b2**：eval 场景 schema/loader/runner + 5 条初始场景 + CI/Compose 全量整合（下一步）。
- Finding 2（低）：`backend/app/redis_client.py` 固定窗口 `INCR`+`EXPIRE` 非原子；Redis 在两条命令间故障可能产生无 TTL 限流键 → 建议改 Lua/原子脚本（M1b2 或后续）。
- M1a 低风险项：fixture `/api/audit*` 无鉴权（本地 synthetic fixture 可接受；公网暴露需收紧）。
- 审批恢复目前通过再次 `POST /api/approvals/{id}/approve` 触发只读对账；无独立人工对账 API/自动后台重试（M2/M3）。
- 涨价后无“重新确认→新审批”端点（M1b1 非目标；M1b2/M3）。
- `backend/service.py` 较大（~2600 行），M2 引入真实 loop 时需按节点/用例拆分，避免继续膨胀。
- GitHub 远程仓库未创建、未推送、未跑 Actions。

## 5. 下一步（压缩后从这里继续）

1. 在 `main` 新建 M1b2 任务卡（`docs/tasks/M1b2-eval-scenarios.md`）并派发 subagent：
   - `eval/` 场景 schema + loader + runner（复用 fixture 审计/后端 API 证据）；
   - 5 条初始场景（happy/reject/price_changed/timeout reconcile/重复 approve 或注入），CI 集成模式（fake/scripted LLM + 真实 fixture 应用 + MySQL/Redis，无外网/无密钥）；
   - 可选顺手修 Redis 原子限流；
   - CI 接入 eval、README/报告；
   - 分支 `feat/m1b2-eval`，handoff `docs/handoff/M1b2.md`。
2. M1b2 合并后：M2 真实 DeepSeek 多步 loop + Playwright 工具（替换 `backend/model/` 占位）。
3. 之后按合同：M3 安全/审批 UI、M4 RAG/模型调用层、M5 React、M6 30 条评测/CI、M7 呈现、M8 缓冲。

## 6. 压缩后恢复阅读清单

1. 本文件 `docs/project-state.md`
2. `docs/mvp-contract.md` v0.2（范围/验收/砍单阶梯）
3. `docs/tasks/M1b1-backend-core.md` + `docs/handoff/M1b1.md`（已完成 M1b1 细节）
4. `docs/adr/0003-agent-state-machine.md`、`docs/design/security-contract.md`、`docs/design/eval-protocol.md`
5. `AGENTS.md`（仓库约定/安全不变量/命令）

> 协作模式：主 Agent 负责编排/review/合并；每个里程碑派发 subagent 实现并写 `docs/handoff/<M>.md`；主 Agent 独立跑测试后合并。Subagent 继承主会话模型与 variant。
