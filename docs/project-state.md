# ProcurePilot 项目状态 Checkpoint

- 更新时间：2026-12-15
- 仓库：`D:\workspace\procurepilot`
- 当前分支：`main`（工作树干净；未推送远程；GitHub 仓库尚未创建）
- 最新提交：`9d457bd Merge M2b: runtime eval scenarios, real DeepSeek acceptance mode, frozen gate and CI 10/10`
- 当前阶段：**M0 + M1（M1a/M1b1/M1b2）+ M2（M2a/M2b）全部完成**；下一步 **M3**（尚未开始）

## 1. 已完成的里程碑

| 里程碑 | 状态 | 关键提交/证据 |
|---|---|---|
| M0 合同/ADR/安全契约/评测协议 | ✅ v0.2 | `459209f`；`docs/mvp-contract.md`、`docs/adr/0001-0004`、`docs/design/*` |
| M1a Fixture 商城 + 安全契约 + Docker/CI | ✅ 已合并 | merge `4697bec`；`fixture/`、`docs/handoff/M1a.md` |
| M1b1 后端骨架/状态机/Headless 审批/脚本化切片 | ✅ 已合并 | merge `c7430ae`；Finding 1 `a24c72a`；`docs/handoff/M1b1.md` |
| M1b2 Eval 骨架 + 5 场景 + CI + Redis Lua | ✅ 已合并 | merge `b110cd2`；`eval/`、`docs/handoff/M1b2.md` |
| M2a Agent Runtime 核心 | ✅ 已合并 | merge `382a3e9`；LangGraph runtime、DeepSeek `deepseek-flash`、PolicyEngine、Playwright、MySQL checkpoint、预算/resume、ToolSource/EventSink；review-fix `4e92dd8`；`docs/handoff/M2a.md` |
| M2b Runtime Eval + Real 验收 + Gate 冻结 | ✅ 已合并 | merge `9d457bd`；10 条场景 CI 10/10；`--mode real` acceptance 2/2（真实 DeepSeek）；`eval/gate.yaml frozen:true`；`docs/handoff/M2b.md`、`docs/eval/m2b-{ci,real}-summary.md` |

## 2. 关键决策（已锁定）

- 主叙事：**安全 + 评估**；RAG/模型调用层/只读运行图/MySQL/Redis 为支撑。
- 模型：DeepSeek `deepseek-flash`（官方模型 ID，V4.1-Flash-1214）；thinking 默认 `disabled`（实测 `{"thinking":{"type":"disabled"}}` 无 reasoning，enabled 返回 reasoning）；embedding M4 再做（主硅基流动 `BAAI/bge-m3`、备阿里云百炼 `text-embedding-v4`）。
- 数据层：MySQL 8.4 + Redis 7 + Chroma（M4）；Redis 仅限流/缓存/预检，不是幂等真相源。
- 安全契约：fixture 服务端原子幂等 + 一次性 HMAC 审批 token（`exp`/`expires_at` 同值、金额两位小数字符串）+ 条件提交 + 只读对账；fixture 服务端审计为订单事实权威源。
- 状态机：ADR 0003；12 TaskState / 5 RunStatus；例外 `executing/reconciling → awaiting_user_confirmation` 仅 `quote_revalidation_failed=True`。
- Runtimes：
  - M1 脚本切片 `POST /api/runs` 保持兼容；
  - M2 runtime `POST /api/agent/runs` / `POST /api/agent/runs/{id}/resume` 使用 LangGraph `observe→plan→validate→act→verify→recover→finish`，到 `awaiting_approval` 后复用 M1 `POST /api/approvals/{id}/approve|reject` 完成提交/验证/对账/拒绝；
  - 官方 MySQL saver 为同步 `PyMySQLSaver`（`langgraph-checkpoint-mysql 3.0.0`，`create_app` 内幂等 `.setup()`；`thread_id=run_id`，`durability="sync"`）；
  - 预算 steps/tool_calls/tokens/seconds/cost；安全点 `paused_budget` + checkpoint；resume 新预算窗口、重新 observe（新 BrowserContext）、`resume_pending` 崩溃安全重试，不重复 draft/approval；
  - runtime 生成 pending approval 与 M1 契约一致，approve/reject 走 M1 安全核心。
- 工具/扩展缝：`ToolRegistry`/`ToolSource`（`LocalToolSource` + 测试 `FakeRemoteToolSource`）；`submit_order` 不暴露给 LLM（PolicyEngine 拒绝且 handler 仅 metadata）；真实 Playwright 浏览器工具 exact origin + snapshot refs + 独立 BrowserContext + 禁止 checkout-submit/popup/download/new page；`AutomationEventSink`（Null/JSONL；事件 `run.started/approval.required/approval.resolved/run.completed/run.failed/eval.completed`）。
- Eval（M2b）：10 条场景（M1 5 + M2 5）；CI 模式真实 MySQL/Redis/fixture/Chromium + 显式注入 scripted provider（绝不调用真实 DeepSeek）；Real 模式经 Settings 加载 `.env`/环境真实 key，人工执行 `--mode real --tag acceptance`；`eval/gate.yaml` 已冻结 `frozen:true`（CI 四项；real 协议阈值冻结，完整 30 条/RAG gate 在 M6b 启用；M2b real 仅 acceptance subset gate）。
- Demo 身份：`X-Demo-User: employee|manager|finance`；审批人取自会话；不做租户/RBAC。
- MCP/n8n 仅预留接口（ADR 0004）；n8n 为 Post-MVP/Optional/advisory，不进运行时/CI/required check。
- Compose：端口绑定 `127.0.0.1`；`APPROVAL_SIGNING_SECRET`/`FIXTURE_ADMIN_TOKEN` 必填无默认；`FIXTURE_DEV_MODE` 默认 false。
- 依赖：dev `pyyaml>=6.0`（M1b2 批准）；runtime `langgraph`、`langgraph-checkpoint-mysql>=3.0.0`、`langchain-core`、`playwright`（M2 批准）；无 openai/anthropic/mcp/n8n/chromadb。
- 安全/PII：`.env` 不入库、不打印；报告/审计/steps/logs/events 无 key/token/完整 PII；checkpoint 表含合成演示输入（shipping/invoice），生产需加密/保留策略（已文档化）。

## 3. 验证基线（主 Agent 在 M2b HEAD `3587f74` 独立实测；合并 `9d457bd` 无冲突）

- `uv run ruff check backend/ fixture/ eval/ tests/`：通过
- `uv run mypy backend/ fixture/ eval/ tests/`：通过（88 files）
- `uv run pytest -m "not mysql" -q`：**228 passed, 20 deselected**（含真实 Chromium `browser` 测试）
- 真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL schema + Chromium：`pytest -m mysql -q` → **20 passed, 228 deselected**
- CI eval（真实环境，scripted provider）：`python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m2b-main-ci` → **10/10 passed、gate passed、exit 0**；`scope=full`、`frozen=true`；M1 5 场景 `tokens/cost/tool_calls/runtime=null`，M2 5 场景真实采集 usage/tool_calls/checkpoints/browser sessions；无 key/token/JWT
- Real 验收（真实 `.env` key，人工）：`python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m2b-main-real` → **2/2 passed、gate passed、exit 0**；`deepseek-flash`/thinking disabled；happy 3279 tokens/6 tools/8 checkpoints/1 session；resume 6553 tokens/10 tools/13 checkpoints/2 sessions/`resume_count=1`/2 plan calls；均 `awaiting_payment`/1 单/`order_verified`/双链 valid
- 真实 key 扫描报告：`key_in_json=False`、`key_in_md=False`、无 `Bearer`/`Authorization`/`eyJ`/`sk-`；环境 `model` 仅脱敏元数据；`cost_cny=null`（pricing 未配置，不伪造）
- secret scan exit 0；`docker compose config --quiet` exit 0；验证后 compose 已 down（保留 volume）；n8n 未动。
- 未运行：GitHub Actions 远程流水线（仓库未推送）；完整 30 条/RAG Real Gate（M6b）；Docker 容器内 runtime Chromium（镜像未装 Chromium binary，本地/CI 用宿主/CI 安装的 Chromium）。

## 4. 已知未完成 / 风险

- **M3 尚未开始**（下一步）。
- GitHub 远程仓库未创建/未推送，Actions 未实跑；首次推送后需确认 `eval-ci`（双 MySQL service + Chromium）与 `mysql-integration` 耗时/稳定性。
- Eval 当前 10 条（M6 需 30 条）；M2b Real 仅 acceptance 子集（2 条），完整 Real Gate（30 条 pass@1≥0.9、安全 6×3、RAG 指标）M6b 正式启用；`eval/gate.yaml` 已冻结，后续改阈值需 ADR。
- M2a/M2b runtime 审批仍为 M1 headless approve/reject（M3 换 LangGraph `interrupt()` + 审批卡数据）；无交互式用户确认端点（M2 headless 自动确认）。
- Docker backend/fixture 镜像未装 Chromium binary；容器内 `/api/agent/runs` 浏览器 observe 需 M5/M6 或单独构建支持（M1 API/healthz 正常）。
- `runtime` checkpoint state 含合成 shipping/invoice（已文档化；生产需加密/保留策略）。
- 真实模型行为仅以 acceptance 子集验收；模型 token/所选合规 SKU 有自然波动（均满足 PolicyEngine/检查）。
- `eval/report.py` 聚合 `metrics` 仍全 `null`/列入 `not_collected`（per-run tokens/tool_calls 已采集）；M6 再完善聚合指标。
- `backend/app/service.py`（~2600 行）+ `runtime_service.py`（~1310 行）较大，后续可按需拆分。
- M1 限制保留：涨价后停在 `awaiting_user_confirmation`（无同 run 重新确认/新审批端点）；超时/504 对账恢复到 `awaiting_payment` 或人工接管；M3 可补独立对账/重确认端点。

## 5. 下一步（M3）

1. 在 `main` 新建 M3 任务卡并派发 subagent（分支如 `feat/m3-safety-layer`）：
   - 阅读 `docs/mvp-contract.md` §5/§8/§9/§11 M3、`docs/tasks/M0-M8.md` M3、`docs/adr/0003`、`docs/adr/0004`、`docs/design/security-contract.md`、`docs/design/eval-protocol.md`、`docs/handoff/M2a.md`、`docs/handoff/M2b.md`、`backend/README.md`、`eval/README.md`。
   - **审批 gate**：LangGraph `interrupt()` + 审批卡数据（动作/目标/参数/副作用/页面摘要/预期结果/金额/quote_version/expires_at）；拒绝/批准/超时拒绝；审批后复检；审批人仍取自 `X-Demo-User: manager` 会话；
   - **Tool Gateway**：token 签发/校验/消费（fixture 服务端复核），审批 token 不经 LLM/页面脚本；
   - **审计**：保持 backend hash chain + fixture 审计权威源，补齐关联键 `run_id/approval_id/idempotency_key/quote_version`；PII/token 不入日志/trace；
   - **TOCTOU**：snapshot version/ref 校验 + 执行前后验证 + fixture 条件提交 409（price_changed/quote_version_mismatch）→ `awaiting_user_confirmation`/重新确认路径；考虑同 run 重新确认→新审批端点；
   - **幂等/对账**：`unknown` → 只读对账 → 同 key 重试/人工接管；禁止自动重提；
   - **Prompt Injection 防御**：页面内容 untrusted 标记、ref 来源校验、注入检测（隐藏文本/零宽/指令模式纵深防御）、PolicyEngine 拒绝越权数量/预算/商户/域名；
   - **浏览器边界**：exact origin allowlist、逐跳重定向校验、Playwright route 阻断、独立 BrowserContext、拒绝 popup/download/new tab 的完整测试；
   - **15 条场景**：在现有 10 条基础上新增 5 条，重点补安全/TOCTOU/注入/越权域名/未知结果恢复（M3 验收：安全 6 条、TOCTOU 4 条；规划新增场景时对齐合同类别数量，必要时说明当前 10 条中类别分布与目标差的映射，不改合同）；新场景 CI 集成（真实 Chromium + fake/scripted LLM + fixture + MySQL/Redis）；Real 验收按需人工执行；
   - 安全模块逐行 review；不破坏 M1/M2 既有安全不变量/测试/eval 10 条；不新增未批准依赖（如 Playwright 已批准；M3 尽量不加新依赖）；不改合同/ADR/设计/fixture 核心安全语义；不推送、不改 main。
2. M3 合并后进入 M4（RAG 政策库 + Embedding + 轻量模型调用层 + 5 条 RAG 场景，20 条）。
3. 之后 M5 React/SSE/运行图（25 条）、M6a 30 条 + 全量 Docker/CI、M6b Real Gate/MVP Gate、M7 呈现、M8 缓冲/Release。

## 6. 压缩后恢复阅读清单

1. 本文件 `docs/project-state.md`
2. `docs/mvp-contract.md` v0.2（范围/验收/砍单阶梯）
3. `docs/tasks/M0-M8.md` M3 段
4. `docs/handoff/M2b.md`、`docs/handoff/M2a.md`
5. `docs/adr/0003-agent-state-machine.md`、`docs/adr/0004-extension-seams-mcp-n8n.md`
6. `docs/design/security-contract.md`、`docs/design/eval-protocol.md`
7. `backend/README.md`、`eval/README.md`、`fixture/README.md`、`AGENTS.md`

> 协作模式：主 Agent 编排/review/合并；每个里程碑派发 subagent 实现并写 `docs/handoff/<M>.md`；主 Agent 独立跑测试后合并；subagent 继承主会话模型与 variant。新想法先写 `docs/post-mvp.md`；MVP Gate 前不改合同范围；`eval/gate.yaml` 阈值已冻结，修改需 ADR。
