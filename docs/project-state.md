# ProcurePilot 项目状态 Checkpoint

- 更新时间：2026-12-15
- 仓库：`D:\workspace\procurepilot`
- 当前分支：`main`（工作树干净；未推送远程；GitHub 仓库尚未创建）
- 最新提交：`b110cd2 Merge M1b2: eval scenarios, CI runner, gate draft and Redis Lua rate limiting`
- 当前阶段：**M1（M1a + M1b1 + M1b2）全部完成**；下一步 **M2**（尚未开始）

## 1. 已完成的里程碑

| 里程碑 | 状态 | 关键提交/证据 |
|---|---|---|
| M0 合同/ADR/安全契约/评测协议 | ✅ v0.2 | `459209f`；`docs/mvp-contract.md`、`docs/adr/0001-0004`、`docs/design/security-contract.md`、`docs/design/eval-protocol.md` |
| M1a Fixture 商城核心 + 安全契约 + Docker/CI | ✅ 已合并 | merge `4697bec`；`fixture/`、`docs/handoff/M1a.md` |
| M1b1 后端骨架 + 状态机 + Headless 审批 + 脚本化切片 | ✅ 已合并 | merge `c7430ae`；Finding 1 修复 `a24c72a`；`backend/`、`docs/handoff/M1b1.md` |
| M1b2 Eval 场景骨架 + 5 条初始场景 + CI + Redis Lua | ✅ 已合并 | merge `b110cd2`；`eval/`、`tests/eval/`、`docs/handoff/M1b2.md`、`docs/eval/m1b2-ci-summary.md` |
| M1b2 review Finding（per-run 报告字段） | ✅ 已修复 | `3583898`：`runs[]` 补 `mode/seed_version/policy_version/stop_reason/approval_decision` |

## 2. 关键决策（已锁定）

- 主叙事：**安全 + 评估**；RAG/模型调用层/只读运行图/MySQL/Redis 为支撑。
- 模型：DeepSeek `deepseek-flash`（官方模型 ID，V4.1-Flash-1214）；embedding 主硅基流动 `BAAI/bge-m3`、备阿里云百炼 `text-embedding-v4`；测试用 fake/hash。
- 数据层：MySQL 8.4 + Redis 7 + Chroma（M4 引入）；Redis 只做限流/缓存/快速预检，**不是幂等真相源**。
- 安全契约：fixture 服务端 MySQL 原子幂等 + 一次性 HMAC 审批 token（`exp`/`expires_at` 同值、金额两位小数字符串）+ 条件提交 + 只读对账；fixture 服务端审计为订单事实权威源。
- 状态机：ADR 0003；12 TaskState / 5 RunStatus；例外 `executing/reconciling → awaiting_user_confirmation` 仅 `quote_revalidation_failed=True`。
- Demo 身份：`X-Demo-User: employee | manager | finance`；审批人取自会话；不做租户/RBAC。
- MCP/n8n 仅预留接口（ADR 0004）：`ToolSource`/`ToolRegistry`、`AutomationEventSink` + `eval` 报告契约；n8n 为 Post-MVP/Optional/advisory，不进 Agent 运行时、不是 required check。
- Compose：端口绑定 `127.0.0.1`；`APPROVAL_SIGNING_SECRET` / `FIXTURE_ADMIN_TOKEN` 必填无默认；`FIXTURE_DEV_MODE` 默认 false。
- Eval（M1b2 已落地）：`eval/` 严格 Pydantic schema/loader；`python -m eval.run_eval --mode ci`；5 条初始场景；报告 `schema_version: "1.0"`（JSON + Markdown）；`eval/gate.yaml` 草案（`frozen: false`，M2 冻结）。`--mode real` 未实现（明确 exit 2）；当前 runner 是 **scripted 垂直切片**，还没有真实 LLM/Playwright。
- 依赖：`pyyaml>=6.0` 经人类批准仅加入 dev 依赖（MIT，原已在 lock 中）。

## 3. 验证基线（主 Agent 在 `b110cd2` 前 HEAD `57f59e1` 实测；合并无代码冲突）

- `uv run ruff check backend/ fixture/ eval/ tests/`：通过
- `uv run mypy backend/ fixture/ eval/ tests/`：通过（67 files）
- `uv run pytest -m "not mysql" -q`：**160 passed, 15 deselected**
- 真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL schema：`uv run pytest -m mysql -q` → **15 passed, 160 deselected**
- 真实环境 `python -m eval.run_eval --mode ci --repeat 1`：**5/5 passed、exit 0、gate passed、invariant_violations=0**；`--repeat 2`：10/10、pass_at_k=1.0、k=2、flaky=[]；`--mode real` exit 2 且不写报告
- 报告核验：每条 run 含 `mode/seed_version/policy_version/stop_reason/approval_decision`；`metrics` 10 项全 `null` 并在 `not_collected`；报告/Markdown 无 `approval_token`/`eyJ`/原始 DB 凭据/合成 PII
- `detect-secrets-hook --baseline .secrets.baseline <tracked>`：exit 0；`docker compose config --quiet`：exit 0
- `docker compose up -d --build`：mysql/redis/fixture/backend 全 healthy；`/healthz` 全 ok；API smoke（创建→批准→awaiting_payment、审计 valid）；Redis 限流键带 TTL（Lua 原子修复生效）
- 验证后 compose 已 down（保留 volume）；n8n 容器未动；工作树干净。
- 未运行：GitHub Actions 远程流水线（仓库未推送）。

## 4. 已知未完成 / 风险

- **M2 尚未开始**（下一步）。
- GitHub 远程仓库未创建/未推送，Actions 未实跑；首次推送后需确认 `eval-ci` job 的双 MySQL service（3306/3307）与 artifact 上传。
- M1b2 中 `eval` 仅覆盖 scripted 切片 + API/审计证据；真实 LLM/Playwright/Chromium、RAG、real 模式、30 条场景在 M2/M3/M4/M6 完成。
- `mysql-integration` job 也收集 `tests/eval/test_mysql_integration.py`（无 `TEST_FIXTURE_DATABASE_URL` 时 fixture 走隔离临时 SQLite），关注耗时。
- 审批恢复仍通过再次 `POST /api/approvals/{id}/approve` 触发只读对账；无独立人工对账 API/后台自动重试（M2/M3）。
- 涨价后停在 `awaiting_user_confirmation`，无同 run 重新确认→新审批端点（M2/M3 评估）。
- `backend/app/service.py` 仍较大（~2900 行），M2 引入真实 loop 时需拆分模块，避免继续膨胀。
- M1a 低风险：fixture `/api/audit*` 无鉴权（本地 synthetic 可接受；公网暴露需收紧）。
- Compose 未包含 eval 服务（按任务卡仅在宿主用 MySQL/Redis + 进程内 fixture 跑）；M6 全量 Docker Compose 再评估。
- Finding 2（Redis 限流原子性）已修复并有单测/真实 Redis TTL 验证，不再是风险项。

## 5. 下一步（M2）

1. 在 `main` 新建 M2 任务卡并派发 subagent（分支如 `feat/m2-agent-runtime`）：
   - 阅读 `docs/mvp-contract.md` §5/§11 M2、`docs/tasks/M0-M8.md` M2、`docs/adr/0001`/`0003`/`0004`、`docs/design/eval-protocol.md`、`docs/design/security-contract.md`、`docs/handoff/M1b1.md`、`docs/handoff/M1b2.md`、`eval/README.md`。
   - LangGraph 多步 loop（observe/plan/validate/act/verify/recover/finish）+ 真实 DeepSeek `deepseek-flash` 接入（替换 `backend/model/` 占位，实测 thinking/tool calling 配置，超时/有限重试）；
   - 确定性 PolicyEngine（预算/品牌白名单/数量=1/审批阈值/允许域名，版本化 policy_version）；
   - 工具契约 + Playwright 浏览器工具（真实 headless Chromium）与业务只读/提交工具；CI 中真实 fixture 页面/浏览器；
   - 预算（步数/token/时间/成本）→ `paused_budget`；每步 checkpoint（`langgraph-checkpoint-mysql` MySQL 8.4，`.setup()`/Alembic）；
   - 扩展缝：`ToolSource`/`ToolRegistry`（Local + FakeRemote 契约测试）、`AutomationEventSink`（Null/JSONL）、`eval/report.json` 稳定 schema；
   - 10 条场景（M1 的 5 + 5 新），CI 集成 fake/scripted LLM + 真实 headless Chromium + 本地 fixture + MySQL/Redis；冻结 `eval/gate.yaml`（M2 冻结阈值）；
   - 真实模型验收（人工，DeepSeek 带 headless 审批人完成一次采购）需用户提供 API key/环境变量，不能入 CI/仓库。
   - 注意拆分 `backend/app/service.py`、保持 `backend` 不 import `fixture`/`eval`、不加未批准依赖（LangGraph/Playwright/checkpointer 等加入依赖前按 AGENTS 规则请人类确认）。
2. M2 合并后进入 M3 安全层/审批 UI 数据/审计/TOCTOU/注入（15 条场景）。
3. 之后按合同：M4 RAG + 轻量模型调用层（20 条）、M5 React（25 条）、M6a 30 条 + CI 集成、M6b Real 验收 + MVP Gate、M7 呈现、M8 缓冲/Release。

## 6. 压缩后恢复阅读清单

1. 本文件 `docs/project-state.md`
2. `docs/mvp-contract.md` v0.2（范围/验收/砍单阶梯）
3. `docs/tasks/M0-M8.md` M2 段
4. `docs/handoff/M1b2.md`、`docs/handoff/M1b1.md`
5. `docs/adr/0001-tech-stack.md`、`docs/adr/0003-agent-state-machine.md`、`docs/adr/0004-extension-seams-mcp-n8n.md`
6. `docs/design/security-contract.md`、`docs/design/eval-protocol.md`
7. `eval/README.md`、`backend/README.md`、`fixture/README.md`、`AGENTS.md`

> 协作模式：主 Agent 负责编排/review/合并；每个里程碑派发 subagent 实现并写 `docs/handoff/<M>.md`；主 Agent 独立跑测试后合并；subagent 继承主会话模型与 variant。每个里程碑合并后做 checkpoint 并手动压缩上下文（建议 60%–70%，自动压缩可用 `buffer: "25%"`, `keep.tokens: 20000`）。
