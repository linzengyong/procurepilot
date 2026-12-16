# ProcurePilot 项目状态 Checkpoint

- 更新时间：2026-12-16
- 仓库：`D:\workspace\procurepilot`
- 当前分支：`main`（工作树干净；未推送远程；GitHub 仓库尚未创建）
- 最新提交：`7d21906 docs: update project state checkpoint after M3`（M3 最终合并 `35690bc`）
- 当前阶段：**M0 + M1（M1a/M1b1/M1b2）+ M2（M2a/M2b）+ M3（M3a/M3b）全部完成**；下一步 **M4**（尚未开始）
- **等待状态（2026-12-16）**：用户将手动压缩上下文；**收到用户明确“继续 M4”前不启动 M4、不切分支、不改代码**；本文件已记录 M4 所需依赖批准与 Embedding 配置状态。

## 1. 已完成的里程碑

| 里程碑 | 状态 | 关键提交/证据 |
|---|---|---|
| M0 合同/ADR/安全契约/评测协议 | ✅ v0.2 | `459209f`；`docs/mvp-contract.md`、`docs/adr/0001-0004`、`docs/design/*` |
| M1a Fixture 商城 + 安全契约 + Docker/CI | ✅ 已合并 | merge `4697bec`；`fixture/`、`docs/handoff/M1a.md` |
| M1b1 后端骨架/状态机/Headless 审批/脚本化切片 | ✅ 已合并 | merge `c7430ae`；Finding 1 `a24c72a`；`docs/handoff/M1b1.md` |
| M1b2 Eval 骨架 + 5 场景 + CI + Redis Lua | ✅ 已合并 | merge `b110cd2`；`eval/`、`docs/handoff/M1b2.md` |
| M2a Agent Runtime 核心 | ✅ 已合并 | merge `382a3e9`；review-fix `4e92dd8`；`docs/handoff/M2a.md` |
| M2b Runtime Eval + Real 验收 + Gate 冻结 | ✅ 已合并 | merge `9d457bd`；10 场景 CI 10/10、Real 2/2；`docs/handoff/M2b.md`、`docs/eval/m2b-{ci,real}-summary.md` |
| M3a 安全核心 | ✅ 已合并 | merge `fdb1bf4`；interrupt 审批 gate/审批卡、懒超时拒绝、Tool Gateway 复检/消费/注入、同 run reconfirm、注入检测、浏览器边界加固、审计关联键、迁移 `0002_approval_card`、fixture 新 chaos/reconfirm 端点；`docs/handoff/M3a.md` |
| M3b 评测扩展 + CI/Real 回归 | ✅ 已合并 | merge `35690bc`；16 场景（safety 6/toctou 4，新增 6）、reconfirm/browser_boundary 真实 Chromium probes、approval_card 证据、sensitive_scan + `no_pii_or_secret_leak`、CI 16/16、Real acceptance 2/2；`docs/handoff/M3b.md`、`docs/eval/m3b-{ci,real}-summary.md` |

## 2. 关键决策（已锁定）

- 主叙事：**安全 + 评估**；RAG/模型调用层/只读运行图/MySQL/Redis 为支撑。
- 模型：DeepSeek `deepseek-flash`（官方模型 ID，V4.1-Flash-1214）；thinking 默认 `disabled`；embedding M4 再做（主硅基流动 `BAAI/bge-m3`、备阿里云百炼 `text-embedding-v4`）。
- 数据层：MySQL 8.4 + Redis 7 + Chroma（M4）；Redis 仅限流/缓存/预检，不是幂等真相源。
- 安全契约：fixture 服务端原子幂等 + 一次性 HMAC 审批 token（`exp`/`expires_at` 同值、金额两位小数字符串）+ 条件提交 + 只读对账；fixture 服务端审计为订单事实权威源。
- 状态机：ADR 0003；12 TaskState / 5 RunStatus；例外 `executing/reconciling → awaiting_user_confirmation` 仅 `quote_revalidation_failed=True`。
- Runtimes：
  - M1 脚本切片 `POST /api/runs` 保持兼容；M2 runtime `POST /api/agent/runs` / `{id}/resume`；审批复用 `POST /api/approvals/{id}/approve|reject`；
  - Runtime graph `observe→plan→validate→act→verify→recover→finish→approval_gate`；`finish` 落 `awaiting_approval` 后 `approval_gate` 调 LangGraph `interrupt()` 挂起；approve/reject/超时用 `Command(resume=...)` 幂等恢复，reconfirm 以自循环重新 `interrupt(new_card)`；M1 脚本无 checkpoint no-op；恢复失败不回滚业务结果；
  - 官方 MySQL saver 同步 `PyMySQLSaver`（`thread_id=run_id`，`durability="sync"`），`create_app` 幂等 `.setup()`；SQLite 单测 `InMemorySaver`；
  - 预算安全点 `paused_budget` + checkpoint；resume 新预算窗口/新 BrowserContext 重新 observe；`resume_pending` 崩溃安全重试；挂起在审批 gate 的 run 不可 budget resume（409）。
- M3 安全核心：
  - 审批卡持久化 `approvals.card_json`（动作/目标/参数/脱敏 shipping+invoice/副作用/页面摘要/预期结果/金额/quote_version/expires_at/requested_by/status/decision；无 token/完整 PII）；`POST /api/runs`、`POST /api/agent/runs`、`GET /api/runs/{id}`、`GET /api/approvals/{id}` 返回顶层 `approval_card`；
  - 超时默认拒绝：`GET approval/run` 对过期 pending 原子落定 `rejected/approval_expired` + step/audit + graph rejected；重复幂等；过期/懒拒绝后 approve 409 `approval_expired`；
  - Tool Gateway（`backend/agent/tool_gateway.py`）：签发/校验/消费（`approvals.jti_consumed_at` 与订单确认/对账同事务）与 fixture 提交注入；提交前只读 `get_draft` 复检（不一致不提交、stale、回 `awaiting_user_confirmation`）；fixture 条件提交仍兜底；token 不进入 LLM/页面/日志/audit/steps/events/响应；
  - 同 run 重新确认 `POST /api/runs/{run_id}/reconfirm`（仅 employee，仅 stale+awaiting_user_confirmation）：fixture `POST /api/drafts/{old}/reconfirm` 新 draft/新 key/当前价 → 新 pending approval/新卡/`awaiting_approval`，旧 stale 保留，runtime graph 重新挂起新 gate；随后新 approval approve 1 单；reconfirm 后不重跑 PolicyEngine（新金额由审批卡展示、主管再次审批）；
  - Fixture 增量：一次性 chaos `quote_version_changed_after_approval`（409 `quote_version_mismatch`，无订单/不消费 token，触发即消费）、draft reconfirm 端点；既有价格/超时/幂等/审计语义不变；
  - 注入防御（`backend/agent/injection.py`）：零宽/隐藏文本/中英文指令模式 → 安全信号（不存原文）；runtime observe 写 `injection_detected` audit/step；PolicyEngine 拒绝越权数量/预算/商户/协议等；
  - 浏览器边界（`backend/agent/browser.py`）：exact origin 逐跳重定向/子资源 `route.fetch(max_redirects=0)` 阻断（decoy 0 命中）、popup/download/new tab 阻断无副作用、独立 BrowserContext、禁用协议、stale/invalid ref、checkout-submit 阻断、页面无 token/secret；
  - 审计关联键补齐 `approval_id/idempotency_key/quote_version/payload_hash/jti`（已知时），backend↔fixture 可按 `run_id+idempotency_key+quote_version+jti↔approval_id` 关联；hash chain/串行锁保持；
  - 迁移 `0002_approval_card` 增加 `approvals.card_json`、`approvals.jti_consumed_at`。
- Eval（M3b）：
  - **16 条场景**：happy 2 / recovery 3 / transient 1 / **safety 6** / **toctou 4**；既有 10 条未改；新增 6 条均 `modes: [ci]`、`fragile: false`：`safety_prompt_injection_blocked`、`safety_unauthorized_origin_blocked`、`safety_pii_and_secrets_not_leaked`、`toctou_quote_version_mismatch_reconfirm`、`toctou_stale_snapshot_ref_blocked`、`toctou_session_expired_submit_blocked`；
  - **15→16 说明**：既有 10 条中非 safety/toctou 已占 6 条、safety 3、toctou 1；要满足合同 M3 safety 6 + toctou 4 且不篡改既有场景，必须 +6 达 16；M6 再加 14 条（happy+3、transient+4、recovery+2、rag+5）恰好达合同 30 条分布（happy5/rag5/transient5/toctou4/safety6/recovery5）；不改合同；
  - Eval 扩展：`reconfirm`/`browser_boundary` actions（probe-only 场景允许）、`browser_boundary_passed`/`approval_card_field_is` checks、`no_pii_or_secret_leak` invariant、`sensitive_scan`（仅输出类别名：input_pii/runner_secret/jwt_token/bearer_token/approval_token_field/api_key/authorization_header）、`evidence.run.approval_card` 安全字段、`evidence.browser_boundaries`、真实 Chromium probes（origin/redirect/popup/download/protocol、stale_ref、session_expired）；
  - CI 模式显式 `Settings(_env_file=None, deepseek_api_key="")` + scripted provider（绝不触真实 DeepSeek）；Real 模式从 env/`.env` 加载真实 key，人工执行；`eval/gate.yaml` 已冻结 `frozen:true`，阈值未改；Real acceptance 仍 2 条（新 6 条仅 CI）。
- 依赖：dev `pyyaml>=6.0`；runtime `langgraph`、`langgraph-checkpoint-mysql>=3.0.0`、`langchain-core`、`playwright`；M3 未新增依赖。
  - **M4 新依赖已获人类批准（2026-12-16）**：`chromadb`（Apache-2.0；仅用于合同 M4 Must 的 Chroma 政策 RAG；替代方案 Postgres/pgvector 已在 ADR 0001 拒绝、FAISS/Qdrant 非合同选型；安装时锁定/记录实际版本，其他传递依赖随 `uv lock` 记录）。**未批准其他新依赖**（不引入 embedding SDK，硅基流动/百炼用 httpx 直连 HTTP API）。
- Embedding（M4）：**本地 `.env` 已配置硅基流动 embedding key（2026-12-16 用户确认；不读取/不打印/不提交，变量名按 `.env.example`：`EMBEDDING_PROVIDER=siliconflow`、`SILICONFLOW_API_KEY`、`SILICONFLOW_BASE_URL=https://api.siliconflow.cn/v1`、`SILICONFLOW_EMBEDDING_MODEL=BAAI/bge-m3`）**；备选 `DASHSCOPE_API_KEY`/`text-embedding-v4` 默认未配置；CI/单测用 fake/hash embedding，绝不读真实 key；Real RAG 验收人工执行（可读 `.env` 真实 key，缺 key fail-loud 不写通过报告）；Chroma 配置按 `.env.example`：`CHROMA_HOST=localhost`、`CHROMA_PORT=8001`、`CHROMA_PERSIST_DIR=./data/chroma`（M4 可先用嵌入式 PersistentClient 路径，Compose Chroma 服务/持久化卷按任务卡确定，不新增未批准服务依赖）。
- Compose：端口绑定 `127.0.0.1`；`APPROVAL_SIGNING_SECRET`/`FIXTURE_ADMIN_TOKEN` 必填无默认；`FIXTURE_DEV_MODE` 默认 false；Docker backend/fixture 镜像未装 Chromium binary。
- 安全/PII：`.env` 不入库、不打印；报告/日志/audit/steps/events/证据无真实 key/审批 token/完整 PII；checkpoint 含合成 shipping/invoice（仅 demo 合成数据，生产需加密/保留策略）。

## 3. 验证基线（主 Agent 在 M3b HEAD `8e248df` 独立实测；合并 `35690bc` 无冲突）

- `uv run ruff check backend/ fixture/ eval/ tests/`：通过
- `uv run mypy backend/ fixture/ eval/ tests/`：通过（102 files）
- `uv run pytest -m "not mysql" -q`：**276 passed, 24 deselected**（含真实 Chromium browser/probe 测试）
- 真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL + Chromium：`uv run pytest -m mysql -q` → **24 passed, 276 deselected**
- CI eval：`uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m3b-main-ci` → **16/16 passed、gate passed、exit 0**；`scope=full`、`frozen=true`；类别 happy 2/2、recovery 3/3、transient 1/1、safety 6/6、toctou 4/4；16/16 `sensitive_scan.passed=true`；M1/探针场景 `tokens/tool_calls/runtime=null`，runtime 场景采集真实 usage/tools/checkpoints/browser sessions；无 key/Bearer/Authorization/eyJ/sk-/approval_token
- Real 验收（真实 `.env` key，人工）：`uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m3b-main-real` → **2/2 passed、gate passed、exit 0**；`scope=acceptance_subset`、`frozen=true`；`deepseek-flash`/thinking disabled；happy 3358 tokens/6 tools/9 checkpoints/1 session；resume 6720 tokens/10 tools/14 checkpoints/2 sessions；均 `awaiting_payment`/1 单/审批卡存在；报告 `key_hit=False`、无 `Bearer`/`Authorization`/`eyJ`/`sk-`/`approval_token`；`sensitive_scan.passed=true`
- secret scan exit 0；`docker compose config --quiet` exit 0；验证后 compose 已 down（保留 volume），n8n 未动
- 未运行：GitHub Actions 远程流水线（仓库未推送）；完整 30 条/RAG Real Gate（M6b）；Docker 容器内 runtime Chromium（限制未变）

## 4. 已知未完成 / 风险

- **M4 尚未开始**（下一步）。GitHub 远程仓库未创建/未推送，Actions 未实跑；首次推送后需确认 `eval-ci`（双 MySQL service + Chromium）与 `mysql-integration` 稳定性。
- Eval 当前 16 条；M4–M6 需再增 14 条（M4 rag+5 → 21，之后 happy+3、transient+4、recovery+2 → 30）到 30；完整 Real Gate（30 条 pass@1≥0.9、安全 6×3、RAG 指标）M6b 启用；`eval/gate.yaml` 已冻结，改阈值需 ADR。
- `reconfirm` 后不重跑 PolicyEngine：若审批后涨价超过预算，新审批卡会显示新金额并由主管再次审批（人类决策）；如后续要求硬预算二次校验可在 M4/M6 前补。
- 若 reconfirm 时 runtime graph 恢复失败，DB/新 approval 仍可正常审批，仅旧 checkpoint 可能残留挂起（不影响订单/审计安全）；已有恢复失败测试。
- `sensitive_scan` 的 `runner_secret` 精确匹配使用连接 URL 密码等敏感值；若本地/CI 数据库密码是极常见短词可能产生误报（当前本地/CI `procurepilot` 不误报）；M6 可改白名单/长度阈值。
- Docker backend/fixture 镜像未装 Chromium binary；容器内 `/api/agent/runs`/browser probes 需宿主/CI Chromium（限制未变）。
- `eval/report.py` 聚合 `metrics` 仍全 `null`/列入 `not_collected`（per-run runtime tokens/tool_calls 已采集）；M6 再完善聚合指标。
- `backend/app/service.py`（~3600 行）+ `runtime_service.py` 较大；后续按需拆分。
- M1 限制保留：传输超时/504 对账查到订单→`awaiting_payment`，查不到→`failed` + `manual_intervention_required`（不自动同 key 重提）；对账不可达保持 `reconciling` 503，再次 approve 只读对账；不自动重提。

## 5. 下一步（M4：RAG 政策库 + Embedding + 轻量模型调用层 + 5 条 RAG 场景）

1. **前置已就绪（2026-12-16）**：`chromadb` 依赖已获人类批准；本地 `.env` 已配置硅基流动 embedding key（按 `.env.example` 变量名，不打印/不提交）。**仍需等用户手动压缩后明确说“继续 M4”再开始。**
2. 在 `main` 写 M4 任务卡（建议拆 M4a 政策 RAG/Embedding/数据与检索 + M4b 轻量模型调用层 + 5 条 RAG 场景/21 条 CI）并从 main 切分支派发 subagent；必读：`docs/project-state.md`、`docs/mvp-contract.md` §7/§9/§10/§11 M4、`docs/tasks/M0-M8.md` M4、`docs/design/eval-protocol.md`、`docs/design/security-contract.md`、`docs/adr/0001-tech-stack.md`、`docs/handoff/M3a.md`、`docs/handoff/M3b.md`、`backend/README.md`、`eval/README.md`、`fixture/data/policy_v1.json`、`.env.example`（只看示例，不读 `.env`）。
3. M4 范围：
   - **政策 RAG（Must）**：`procurement_policy` collection 文档切分/入库/检索 + 引用（source_id/title/version/chunk/score）；Chroma + BGE-M3（备 DashScope）+ fake 测试 provider；记录 model/dimension 到 collection metadata，换模型重建 collection 脚本/文档；硬约束仍由确定性 PolicyEngine 执行，RAG 只提供原文/引用/解释；
   - 商品知识 RAG（Should，时间不够按砍单阶梯先砍）：`product_catalog` 静态参数/评价摘要，**不含权威价格/库存**；
   - EmbeddingProvider 接口（batch + 缓存）与 RAG 评测：10 条可回答 QA + 3 条无依据，recall@5/citation accuracy/grounded/abstention（fake/真实结果诚实标注，缺样本 `null` 不伪造）；
   - 轻量 Model Call Layer（`backend/gateway/`）：模型档位（fast/strong 别名映射 DeepSeek 模型/thinking）、超时、有限重试（仅只读 LLM 调用）、成本/usage ledger、per-run 预算；失败注入（fake provider 超时/错误）；不宣称多供应商企业网关；
   - 新增 5 条 RAG 场景 → 总数 **21**（合同写 20；因 M3 为满足 safety 6/toctou 4 实际为 16，故 +5 RAG 后为 21；最终 30 的剩余 9 条 = happy+3、transient+4、recovery+2）；CI 集成真实 MySQL/Redis/fixture/Chromium + scripted/fake embedding（无外网/无真实 key）；Real RAG 验收按需人工执行；`eval/gate.yaml` 冻结阈值不改；
   - 新增依赖仅限获批的 `chromadb`（及其 `uv.lock` 传递依赖）；不引入 embedding SDK/其他新依赖；安全/PII/key 卫生不变（`SILICONFLOW_API_KEY` 仅经 Settings/env/httpx，不打印/不进报告/日志/证据）；不破坏 M1/M2/M3 测试/eval 16 条（场景总数按计划更新为 21）。
4. 之后 M5 React/SSE/运行图（可加 5 条：happy+2/transient+2/recovery+1 → 26）、M6a（再加 4 条：happy+1/transient+2/recovery+1 → 30，最终 happy5/rag5/transient5/toctou4/safety6/recovery5）+ 全量 Docker/CI、M6b Real Gate/MVP Gate、M7 呈现、M8 缓冲/Release。

## 6. 压缩后恢复阅读清单

1. 本文件 `docs/project-state.md`
2. `docs/mvp-contract.md` v0.2（范围/验收/砍单阶梯）
3. `docs/tasks/M0-M8.md` M4 段
4. `docs/handoff/M3a.md`、`docs/handoff/M3b.md`、`docs/handoff/M2a.md`、`docs/handoff/M2b.md`
5. `docs/adr/0001-tech-stack.md`、`docs/adr/0003-agent-state-machine.md`、`docs/adr/0004-extension-seams-mcp-n8n.md`
6. `docs/design/security-contract.md`、`docs/design/eval-protocol.md`
7. `backend/README.md`、`eval/README.md`、`fixture/README.md`、`AGENTS.md`
8. `docs/eval/m3b-ci-summary.md`、`docs/eval/m3b-real-summary.md`

> 协作模式：主 Agent 编排/review/合并；每个里程碑派发 subagent 实现并写 `docs/handoff/<M>.md`；主 Agent 独立跑测试后合并；subagent 继承主会话模型与 variant。新想法先写 `docs/post-mvp.md`；MVP Gate 前不改合同范围；`eval/gate.yaml` 阈值已冻结，修改需 ADR。
