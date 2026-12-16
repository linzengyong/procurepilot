# ProcurePilot 项目状态 Checkpoint

- 更新时间：2026-12-16
- 仓库：`D:\workspace\procurepilot`
- 当前分支：`main`（工作树干净；未推送远程；GitHub 仓库尚未创建）
- 最新提交：`705c68c Merge M4b2: RAG QA baseline evaluation, 5 RAG scenarios (21 total), CI and Real acceptance`（M4 最终合并；本 checkpoint 随后单独提交）
- 当前阶段：**M0 + M1（M1a/M1b1/M1b2）+ M2（M2a/M2b）+ M3（M3a/M3b）+ M4（M4a/M4b1/M4b2）全部完成**；下一步 **M5（React 前端 + SSE + 只读运行图）**，尚未开始。**M5 UI 方向已讨论并获用户认可（见 `docs/design/m5-ui.md`），等待用户压缩上下文后明确“继续 M5”再写任务卡/切分支。**

## 1. 已完成的里程碑

| 里程碑 | 状态 | 关键提交/证据 |
|---|---|---|
| M0 合同/ADR/安全契约/评测协议 | ✅ v0.2 | `459209f`；`docs/mvp-contract.md`、`docs/adr/0001-0004`、`docs/design/*` |
| M1a Fixture 商城 + 安全契约 + Docker/CI | ✅ 已合并 | merge `4697bec`；`fixture/`、`docs/handoff/M1a.md` |
| M1b1 后端骨架/状态机/Headless 审批/脚本化切片 | ✅ 已合并 | merge `c7430ae`；Finding 1 `a24c72a`；`docs/handoff/M1b1.md` |
| M1b2 Eval 骨架 + 5 场景 + CI + Redis Lua | ✅ 已合并 | merge `b110cd2`；`eval/`、`docs/handoff/M1b2.md` |
| M2a Agent Runtime 核心 | ✅ 已合并 | merge `382a3e9`；review-fix `4e92dd8`；`docs/handoff/M2a.md` |
| M2b Runtime Eval + Real 验收 + Gate 冻结 | ✅ 已合并 | merge `9d457bd`；10 场景 CI 10/10、Real 2/2；`docs/handoff/M2b.md` |
| M3a 安全核心 | ✅ 已合并 | merge `fdb1bf4`；interrupt 审批 gate/审批卡、懒超时拒绝、Tool Gateway 复检/消费/注入、reconfirm、注入检测、浏览器边界、审计关联键、迁移 `0002_approval_card`；`docs/handoff/M3a.md` |
| M3b 评测扩展 + CI/Real 回归 | ✅ 已合并 | merge `35690bc`；16 场景（safety 6/toctou 4）、真实 Chromium probes、approval_card 证据、sensitive_scan、CI 16/16、Real 2/2；`docs/handoff/M3b.md` |
| M4a 政策 RAG 基础 | ✅ 已合并 | merge `eaa8727`；`chromadb==1.5.9`、EmbeddingProvider（硅基流动 BGE-M3/DashScope/hash fake+缓存）、`backend/rag/*`、政策 v1+superseded v0/商品静态语料、Chroma 入库/检索/引用、重建脚本/真实探针、迁移 `0003_rag_metadata`；`docs/design/rag.md`、`docs/handoff/M4a.md` |
| M4b1 轻量模型调用层 + 政策 QA API + runtime 引用 | ✅ 已合并 | merge `2688b94`；review-fix `65afb11`（严格三键）；`backend/gateway/*`（fast/strong 档位、只读重试、预算、ledger）、迁移 `0004_usage_ledger`、`PolicyQAService`、`POST /api/rag/policy/query`、runtime `policy_citations`/降级/gateway/ledger；`docs/handoff/M4b1.md` |
| M4b2 RAG 基线评测 + 5 条 RAG 场景 + CI/Real | ✅ 已合并 | merge `705c68c`；`eval/rag/qa_dataset_v1.json`（10+3）、`eval/{rag_eval,run_rag_eval}.py`、`rag_query` action/6 checks/runner 证据、5 条 RAG 场景（总 21，既有 16 未改）、CI 离线 RAG 基线步骤、Real embedding 透传；CI 21/21、RAG CI/Real 达标、Real acceptance 2/2；`docs/handoff/M4b2.md`、`docs/eval/m4-{ci,real}-summary.md`、`docs/eval/m4-rag-{ci,real}-summary.md` |

## 2. 关键决策（已锁定）

- 主叙事：**安全 + 评估**；RAG/模型调用层/只读运行图/MySQL/Redis 为支撑，不稀释主线。
- 模型：DeepSeek `deepseek-flash`（官方 ID，V4.1-Flash-1214）；thinking 默认 `disabled`；禁止 `deepseek-chat`/`deepseek-flask`；模型单价默认 0 → `estimated_cost_cny=null`（不伪造）。
- 数据层：MySQL 8.4 + Redis 7 + Chroma；Redis 仅限流/缓存/快速预检，不是幂等真相源；Chroma 元数据（`documents`/`chunks`）在 MySQL。
- 安全契约：fixture 服务端原子幂等 + 一次性 HMAC 审批 token + 条件提交 + 只读对账；fixture 审计为订单事实权威源；状态机 ADR 0003（12 TaskState/5 RunStatus，`executing/reconciling → awaiting_user_confirmation` 仅 `quote_revalidation_failed=True`）。
- Runtime（M2/M3 不变）：`observe→plan→validate→act→verify→recover→finish→approval_gate`；`interrupt()` 审批 gate + 安全审批卡；approve/reject/超时用 `Command(resume=...)` 幂等恢复；reconfirm 自循环重新挂起新卡；官方 `PyMySQLSaver`；预算安全点 `paused_budget` + resume 新窗口/新 BrowserContext；`resume_pending` 崩溃安全重试。
- M3 安全核心（不变）：审批卡脱敏无 token/PII；GET 懒超时拒绝并恢复 graph；Tool Gateway 签发/校验/消费 + 提交前只读复检 + fixture 注入；`POST /api/runs/{run_id}/reconfirm`；注入检测安全信号；浏览器 exact origin 逐跳/子资源/popup/download/new tab/协议/stale ref 阻断；审计 hash chain + 关联键 `approval_id/idempotency_key/quote_version/payload_hash/jti`。
- M4 依赖：仅新增人类批准的 `chromadb`（锁定 `1.5.9`，Apache-2.0；`pyproject.toml` 声明 `>=1.5.9` + `uv.lock`）；**无 embedding SDK/其他新依赖**。
- M4 配置（`Settings`）：`embedding_provider` 代码默认 `fake`（`.env.example` 为 `siliconflow`）；`siliconflow_*`（`BAAI/bge-m3`）、`dashscope_*`（`text-embedding-v4`）key `repr=False`；`embedding_timeout_seconds=30`、`embedding_cache_max_entries=4096`；`chroma_mode=persistent|http`、`chroma_host/port/persist_dir`；`rag_min_score=0.25`（`RAG_MIN_SCORE`）。本地 `.env` 有真实 DeepSeek 与硅基流动 embedding key（不读取/打印/提交）。
- M4 RAG 基础（M4a）：
  - Embedding（`backend/model/embedding.py`）：`EmbeddingProvider` Protocol；`SiliconFlowEmbeddingProvider`（batch 32/1024）、`DashScopeEmbeddingProvider`（batch 10/1024）httpx 直连 `/embeddings`、有界重试/安全错误/key scrub；`HashingEmbeddingProvider`（384 维确定性离线，仅测试/CI，不冒充真实语义）；`CachedEmbeddingProvider`（线程安全 LRU + 批内去重，key 含 provider/model）；`build_embedding_provider`。
  - Chroma（`backend/rag/vector_store.py`）：懒 import；`PersistentClient(anonymized_telemetry=False)` / `HttpClient`；cosine；collection metadata 记录 `schema_version/embedding_provider/embedding_model/embedding_dimension/corpus_version/chunk_count/ingested_at`；模型/维度/corpus mismatch fail-loud（`CollectionModelMismatchError`，绝不混用）；`rebuild=True` 删重建；`score=round(clamp(1-distance),6)` 降序。
  - 语料/切分：`backend/rag/corpus/policy_v1.json` 10 条 active v1（预算 4000.00 CNY/品牌 Aurora·Nova·Lumen·Kestrel/保修≥12 月/数量=1/主管审批阈值 0.00 CNY 超时拒绝/quote_version+金额+payload_hash 绑定/精确 origin NorthShop·StarMall/只到 awaiting_payment/不可信数据注入与 PII·token·key 边界/商品知识边界）+ 2 条 superseded v0（旧预算 5000、旧白名单）；每条单 chunk；`product_catalog_v1.json` 16 SKU 静态规格/评价（无价格/库存/可购买字段）；确定性切分（`max_chars=480/overlap=60`），`chunk_id={source_id}#chunk-{index}`；`Citation` 含 source_id/title/version/chunk_id/chunk_index/score/effective_date/status/effective_to；`RetrievalHit.text` 默认不序列化；`RagRetriever` 默认 `where {"is_active": true}` + 二次过滤，v0 默认绝不返回。
  - 元数据：迁移 `0003_rag_metadata`（`documents`/`chunks`；仅哈希/长度/ID，不存全文；`RagMetadataStore` 单事务幂等替换，不触碰 run/audit）；入库先校验/embed，Chroma 成功后再写 MySQL，失败补偿删除新建/重建 collection。
  - 重建/探针：`scripts/rebuild_rag_collections.py --collections ... --force`（Settings/env 优先 + `.env` 回退，安全 JSON/scrub，mismatch 无 `--force` 非零退出）；`scripts/real_embedding_probe.py`（人工，仅输出 provider/model/dimension/latency/related_cosine/unrelated_cosine/自检，无 key/向量）；真实探针 SiliconFlow BGE-M3 1024 维，相关 0.9518 vs 无关 0.5439。
- M4 模型调用层/QA（M4b1）：
  - `backend/gateway/`：`ModelTier=fast|strong` 锁定 `fast→deepseek-flash/thinking=disabled`、`strong→deepseek-flash/thinking=enabled`；`ModelCallLayer` 支持每档 provider/单 provider 注入；只读调用默认重试 `1+DEEPSEEK_MAX_RETRIES`（上限 6），`read_only=False` 最多 1 次；异常/重试耗尽结构化安全错误；`CallBudget(max_calls,max_tokens,max_cost_cny)` 仅调用方显式传入时按 run ledger 历史检查（预算拒绝不调 provider，写 `budget_denied`；成本未知 fail-closed）；ledger 写失败 `model_ledger_error`；**不宣称多供应商网关**。
  - Ledger：`llm_usage_ledger` + 迁移 `0004_usage_ledger`（安全字段，无 prompt/response/原始错误/key/PII；`estimated_cost_cny` NUMERIC(18,8)，null 不伪造）；`UsageLedger` Protocol + `InMemoryUsageLedger` + `SqlAlchemyUsageLedger`；`build_model_call_layer` 默认构造 fast/strong DeepSeekProvider（`max_retries=0` 由 gateway 重试）并关闭；注入 provider 时复用。
  - 政策 QA：`PolicyQAService`（`backend/rag/qa.py`）lazy `ensure_ready`（collection 不存在自动入库且并发只一次；已存在只校验，不匹配不自动重建）；`POST /api/rag/policy/query`（任意 demo 用户 + 限流 scope `policy_query`；`question 1..1000`/`top_k 1..20` 默认 5）→ active 检索 → 无 hits 或 `top_score < rag_min_score` 确定性拒答 `no_relevant_policy`（不调模型/不写 ledger）→ gateway `fast` 严格 JSON 回答 → 模型拒答 `model_abstained`；answer 空/引用空/类型错/未知 chunk_id 整条 fail-closed `invalid_model_citations`；模型输出严格三键（缺/多字段 502 `policy_rag_model_output_invalid`；模型失败 502 `policy_rag_model_error`；存储/collection mismatch 503 `policy_rag_unavailable`/`policy_rag_collection_mismatch`）；响应仅安全字段 + 被引用的 active Citation + `excerpt≤300`；ledger `run_id=null, request_id=rag_...`。
  - Runtime 引用：plan 节点内检索 active 政策 top_k=3（**不新增 graph 节点/checkpoint 数不变**），安全 `policy_reference`（excerpt≤300，标明 reference_only/not_instructions）加入 plan prompt；`policy_citations` 写入 state/recommendation、`POST /api/agent/runs`/`resume` 顶层、`GET /api/runs/{id}` 顶层（M1 脚本 run `[]`）；`model_plan` step payload 含安全 `policy_retrieval` 与 `gateway`，审计 `policy_retrieved`；RAG 失败/不可用降级 `status=unavailable` + 空引用继续采购；硬约束仍仅由确定性 PolicyEngine 执行；plan 调 gateway `fast`、`max_attempts=1`（保留 `runtime_model_error_recover` error→recover→ok 语义，不多耗 scripted 队列）、每次 plan 一条 ledger；runtime 窗口预算仍权威（不把 lifetime ledger cap 塞进 runtime，resume 新窗口不回归）。
- M4 评测（M4b2）：
  - **21 条场景**：happy 2 / **rag 5** / recovery 3 / transient 1 / safety 6 / toctou 4；既有 16 条 YAML/断言未改；新增 5 条均 `modes:[ci]`、`fragile:false`：`rag_policy_budget_citation`、`rag_policy_approval_citation`、`rag_policy_unanswerable_abstain`、`rag_policy_superseded_version`、`rag_runtime_policy_citations`。
  - **20→21 说明**：合同 M4 目标写 20；M3 为满足 safety 6/toctou 4 已是 16 条诚实超集，M4 +5 RAG → 21；M6 再加 9 条（happy+3、transient+4、recovery+2）恰好达合同 30 条分布（happy5/rag5/transient5/toctou4/safety6/recovery5）；不改合同。
  - Eval 扩展：`rag_query` probe-only action（不得与 run/browser_boundary 混用；ci 模式要求 `ci_model`）；checks `rag_abstained_is`/`rag_answerable_is`/`rag_citation_includes`/`rag_citation_count_is`/`rag_citations_all_version_is`/`runtime_policy_citation_includes`；runner 证据 `evidence.rag_queries`（安全白名单，不存 answer/prompt）与 `runtime.policy_citations`、step 摘要 `policy_retrieval`/`gateway`；probe-only RAG `runtime/tokens/cost/tool_calls=null`；主报告 `schema_version=1.0`、`metrics` 仍全 null/not_collected；`_clear_backend_tables` 清 ledger 不清 `documents/chunks`。
  - RAG QA 基线：`eval/rag/qa_dataset_v1.json`（`dataset_version=rag-qa-v1`、`policy_version=v1`、`corpus_version=policy-v1`；10 条 answerable 覆盖全部 10 个 active v1 文档（gold=`source_id#chunk-0` + required_facts）+ 3 条 out_of_scope 无依据）；`eval/rag_eval.py` + `python -m eval.run_rag_eval --mode ci|real`；指标 `recall@5`（answerable top-5 命中任一 gold）、`citation_accuracy`（micro 命中/总引用，分母 0→0.0）、`grounded`（answerable+非拒答+引用 active 原文含全部 required_facts）、`abstention`（unanswerable 且 answerable=false/abstained=true/citations=[]/answer 空）；外加 coverage/answered/false_answer/over_refusal/usage；阈值读取冻结 `eval/gate.yaml` 的 `real.rag`（不改文件/阈值），`scope=rag_baseline`、`protocol_full_gate_enforced=false`；报告 `schema_version=rag-eval-1.0`，写前/写后 scrub+自检，密钥/敏感串命中即移除报告并 fail-loud；缺 key/配置错误 exit 2 不写报告，阈值/执行失败 exit 1，通过 exit 0。
  - CI RAG 基线：离线（不读 `.env`/不联网/临时 SQLite+Chroma）真实 `PolicyQAService`/`POST /api/rag/policy/query` 路径 + `HashingEmbeddingProvider` + `OfflineExtractiveModelProvider`（仅 eval CI 替身，基于 question/passages 词法覆盖，不硬编码答案，`scripted=true`）；Real 基线：人工，真实 SiliconFlow BGE-M3 + 真实 DeepSeek `deepseek-flash`（gateway fast、thinking disabled），要求 DeepSeek key + 真实 embedding provider/key 否则 exit 2，不写仓库 `data/chroma`/开发 MySQL。CI 工作流 `lint-type-unit` 增加离线 `run_rag_eval --mode ci` 步骤。
  - Eval runner Real 模式：把 `real_settings` embedding 配置（key 仅内存）传入 `backend_settings` + 临时 Chroma，使 Real acceptance 的 runtime 引用走真实 BGE-M3；CI 显式 fake/空 key/临时 Chroma；`environment.embedding` 安全元信息（不含 key）；敏感值/报告 scrub 覆盖 DeepSeek + SiliconFlow + DashScope key + 连接密码。
- Eval 当前模式：CI 集成真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL + 真实 Chromium + scripted provider + hash embedding；Real 人工执行（acceptance 2 条 + 独立 RAG QA 基线）；`eval/gate.yaml` 冻结 `frozen:true` 未改。
- Compose：端口 `127.0.0.1`；`APPROVAL_SIGNING_SECRET`/`FIXTURE_ADMIN_TOKEN` 必填；Chroma 服务 profile `m4` 镜像 tag 对齐 `chromadb/chroma:1.5.9`（M4 用临时 PersistentClient 实测，HTTP/compose 未启动/未接线 backend；M6 全量 Docker 处理）；Docker backend/fixture 镜像未装 Chromium binary。
- 安全/PII：`.env` 不入库/不打印；响应/日志/audit/steps/events/ledger/报告/摘要无 key/审批 token/完整 PII；checkpoint 仅含合成 shipping/invoice（生产需加密/保留策略）；合成支付永不自动执行。

## 3. 验证基线（主 Agent 在 M4b2 HEAD `b43b405` 独立实测；合并 `705c68c` 无冲突；仅文档追加后 checkpoint 提交）

- `uv run ruff check backend/ fixture/ eval/ tests/ scripts/`：通过；`uv run mypy backend/ fixture/ eval/ tests/`：通过（138 files）
- `uv run pytest -m "not mysql" -q`：**377 passed, 29 deselected**（真实 Chroma PersistentClient 临时目录 + 真实 Chromium；离线无 key）
- 真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL + Chromium：`uv run pytest -m mysql -q` → **29 passed, 377 deselected**
- CI eval：`uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m4b2-main-ci` → **21/21 passed、gate passed、exit 0**；类别 happy 2/2、rag 5/5、recovery 3/3、transient 1/1、safety 6/6、toctou 4/4；21/21 `sensitive_scan.passed=true`；RAG probe-only 4 条 `runtime/tokens/tool_calls=null`；runtime RAG 场景 160 tokens/6 tools/9 checkpoints、`policy_citations` 含 `policy-v1-budget-cap#chunk-0` v1；报告无真实 key/Bearer/Authorization/eyJ/sk-/approval_token
- RAG CI 基线：`uv run python -m eval.run_rag_eval --mode ci --report-dir data/eval-reports/m4-rag-main-ci` → exit 0、thresholds_met=true、gate passed；n=10+3，recall@5=1.0、citation_accuracy=1.0、grounded=1.0、abstention=1.0（3/3 `no_relevant_policy`）、false_answer=0、tokens=2080；answerer=`offline_extractive`、embedding=`fake/deterministic-hash-v1/384`
- RAG Real 基线（人工，真实 BGE-M3 1024 + DeepSeek via gateway fast）：`uv run python -m eval.run_rag_eval --mode real --report-dir data/eval-reports/m4-rag-main-real` → exit 0、thresholds_met=true、gate passed；n=10+3，recall@5=1.0、citation_accuracy=1.0（10/10）、grounded=1.0、abstention=1.0（3/3 `model_abstained`）、false_answer=0、total_tokens=12381（prompt 11458 + completion 923）；subagent 同命令另一次为 citation_accuracy=10/11（0.909091）、tokens 12416——真实模型输出/引用自然波动，均通过冻结阈值；报告无真实 key/敏感串
- Real acceptance：`uv run python -m eval.run_eval --mode real --tag acceptance --repeat 1 --report-dir data/eval-reports/m4b2-main-real` → **2/2 passed、gate passed、exit 0**；happy 3891 tokens/6 tools/9 checkpoints/1 session，resume 7785 tokens/10 tools/14 checkpoints/2 sessions；真实 BGE-M3 政策引用均含 `policy-v1-budget-cap#chunk-0` v1 +2 active v1；报告无真实 key/敏感串、`sensitive_scan` 2/2 通过
- secret scan tracked exit 0；`docker compose config --quiet`（显式占位 secret）exit 0；验证后 compose `down` 保留 volume，未触碰 n8n
- 未运行：GitHub Actions 远程流水线（仓库未推送）；30 条/完整 Real Gate/pass^k（M6b）；Chroma HTTP/compose 容器与容器内 runtime Chromium；M5 前端

## 4. 已知未完成 / 风险

- **M5 尚未开始**（下一步，待用户确认）：React + Vite + TS + Ant Design X/agentic-ui + SSE（`event_id`/`Last-Event-ID`）+ 审批卡 + 只读 React Flow 运行图 + RAG 引用卡片 + 只读评测表格 + 90 秒 demo 脚本；再加 5 条场景到 26（建议 happy+2/transient+2/recovery+1）；M6 再 +4 到 30（happy+1/transient+2/recovery+1）恰好达合同分布。
- GitHub 远程仓库未创建/未推送，Actions 未实跑；首次推送后需确认 `eval-ci`（双 MySQL service + Chromium）与 `mysql-integration` 稳定性。
- Real RAG 无依据拒答当前由严格 prompt/引用校验驱动（BGE-M3 下 3/3 均 `model_abstained`，`RAG_MIN_SCORE=0.25` 未针对真实相似度上调），模型/提示变更可能影响拒答；CI 无依据由阈值拒答（hash top_score≈0.093）。M6b 前可观察并按需校准默认阈值（不改冻结 gate）。
- `product_catalog` 静态知识 collection 已入库/可检索/单测覆盖且无价格/库存字段，但尚未接入 runtime/政策 QA/前端引用（Should；如 M5 展示商品引用需新增只读接口/场景，不改变硬约束）。
- Chroma HTTP/compose 服务（profile `m4`，镜像 tag 1.5.9）未启动/未接 backend；本地/测试均临时 `PersistentClient`；M6a 全量 Docker 需接线 backend↔Chroma 并验证镜像可用；`scripts/rebuild_rag_collections.py --force` 本地手工真实 rebuild 未单独实测（M4a 单测/MySQL 集成/真实 embedding 探针已验）。
- Chroma 与 MySQL `documents/chunks` 非跨存储事务（先校验/后写 Chroma/最后幂等替换 MySQL + 失败补偿删除新建 collection；同模型已有 collection 元数据同步失败保留 collection 但抛安全错误）；collection 自动入库为进程内锁，多 worker 首次并发入库未做分布式锁（M4 单进程演示；生产需脚本预建）。
- 轻量模型调用层 per-run `CallBudget` 仅在调用方显式传入时按 ledger 聚合生效；runtime 仍由既有窗口预算引擎管控（避免 lifetime cap 破坏 resume 新窗口语义）；`estimated_cost_cny` 默认 null（单价未配置）；RAG Real eval 注入的 DeepSeekProvider `max_retries=0` 由 gateway 重试，Real acceptance 注入的 provider 仍有自身重试 + gateway 重试（有界但可能叠加，M6 可收敛）。
- 主评估报告聚合 `metrics` 仍全 null/not_collected（per-run runtime 指标已采集；RAG 指标在独立 `rag-eval-1.0` 报告）；M6 聚合 30 条/RAG/成本/P95。
- `sensitive_scan` 的 `runner_secret` 用连接 URL 密码等精确匹配（常见短密码可能误报；当前不误报）；`RAG_MIN_SCORE` 等默认值变更需文档记录。
- Docker backend/fixture 镜像未装 Chromium binary；容器内 runtime/browser probes 需宿主/CI Chromium；backend 镜像包含 chromadb 依赖但 M4 未重建全量容器（M6a 做）。
- `reconfirm` 后不重跑 PolicyEngine（新金额由审批卡展示、主管再次审批）；reconfirm 时 graph 恢复失败仅可能残留旧 checkpoint 挂起；`backend/app/service.py`/`runtime_service.py` 较大；M1 限制（超时对账查不到→failed+manual_intervention，不自动同 key 重提）保留。

## 5. 下一步（M5：React 前端 + SSE + 只读运行图；待用户压缩后确认启动）

**M5 UI 方向（2026-12-16 已获用户认可，详见 `docs/design/m5-ui.md`）**：
- 现代 Agent 产品感、简约可信，不做企业后台/图表看板/拖拽画布/多页面路由；非技术面试官 3 秒看懂“在做什么 / 是否需要审批 / 结果与依据”。
- 单页工作台：顶栏（品牌/政策 v1/角色切换 员工·主管·财务/`工作台 | 评测` 两态切换）；左栏（新建采购/示例任务/最近运行）；主区（空状态 + 任务流 + 推荐卡/政策引用 chip + **琥珀色审批卡** + 结果卡 + 输入框）；右栏两 tab：`运行图`（默认，React Flow 只读固定节点/状态/耗时/节点摘要/简单回放/列表降级）+ `政策依据`（引用卡片 + 轻量“问政策”调用 `POST /api/rag/policy/query` 展示回答或拒答）；`评测` 视图只读摘要+表格。
- 视觉：浅色中性底 + 白卡 + 深墨字，主色深青/墨绿（约 `#0F766E` 附近）+ 审批琥珀/成功绿/拒绝红；细边框/10–12px 圆角/轻阴影/充足留白；系统字体；150–200ms 微动效；Ant Design X 对话组件 + Ant Design 基础组件 + `@xyflow/react` 自定义简洁节点；纯文本渲染、禁 `dangerouslySetInnerHTML`，XSS/注入渲染 review。
- 审批交互：角色取自顶部 demo 会话，员工时审批按钮禁用提示切主管；批准/拒绝（可带理由）真实落后端；拒绝后不自动重跑；stale→“报价已变更，需要重新确认”调 reconfirm；超时→“审批已过期，默认拒绝”；通过→“订单已创建 · 等待人工付款”结果卡（无支付按钮）。
- 技术增量：后端异步启动入口 + `GET /api/runs/{run_id}/events` SSE（持久化步骤/状态驱动，`event_id` + `Last-Event-ID` 重连续传/刷新恢复；审批/拒绝/reconfirm/resume 后重新接流）；前端 `fetch` + ReadableStream 封装 SSE（带 `X-Demo-User`/`Last-Event-ID`）；`GET /api/eval/summary`（本地最新报告优先、脱敏示例快照回退）；前端依赖仅合同栈（精确版本/许可证在 M5 任务卡列明）：`react/react-dom/vite/typescript/antd/@ant-design/x/@xyflow/react` + 最小测试工具，不引 Redux/axios/图表库/Tailwind。
- **用户确认的敏捷交付策略**：先搭前端框架 + 设计 token + 样式骨架供人类尽早 review 观感，再接真实链路；后续新需求/新样式按工作量评估再决定是否修改，不提前过度抽象。建议拆分：
  1. **M5a 前端框架 + 样式骨架**：Vite/React/TS 工程、CSS 变量/设计 token、四区布局骨架、空状态/推荐卡/审批卡各状态/引用卡/运行图节点外观/评测表样式、无横向滚动与基础组件测试（评审观感，不宣称功能完成）。
  2. **M5b 真实链路接入**：后端异步启动 + SSE + 评测摘要；接入真实创建任务/进度流/审批/拒绝/reconfirm/结果/运行图回放/政策引用与问政策；刷新/重连恢复。
  3. **M5c 完善与验收**：评测只读表格、+5 条场景（建议 happy+2/transient+2/recovery+1 → 26，既有 21 条不改）、CI/Real 回归、90 秒 demo 脚本、XSS/审批状态/布局 review、文档与 handoff。
4. 之后 M6a：再 +4 条到 30（happy+1/transient+2/recovery+1）+ 全量 Docker Compose（含 Chroma 接线/backend 镜像 Chromium 或说明）+ CI 30/30 + 指标聚合；M6b：完整 Real Gate（30 条 pass@1≥0.9、安全 6×3、RAG/成本/P95 报告、MVP Gate）；M7 呈现（README/视频/博客/简历）；M8 缓冲/Release。
5. 新想法先写 `docs/post-mvp.md`；MVP Gate 前不改合同；`eval/gate.yaml` 修改需 ADR；新增依赖需人类批准（M5 前端依赖版本/许可证在任务卡列明）。

## 6. 压缩后恢复阅读清单

1. 本文件 `docs/project-state.md`
2. `docs/mvp-contract.md` v0.2（范围/验收/砍单阶梯）
3. `docs/design/m5-ui.md`（M5 UI 方向已确认 + 敏捷拆分）；`docs/tasks/M0-M8.md` M5 段；M4 任务卡（`docs/tasks/M4a-policy-rag.md`、`M4b1-model-gateway-rag-api.md`、`M4b2-rag-eval-scenarios.md`）作为实现/接口参考
4. `docs/handoff/M4a.md`、`docs/handoff/M4b1.md`、`docs/handoff/M4b2.md`、`docs/handoff/M3a.md`、`docs/handoff/M3b.md`
5. `docs/design/rag.md`、`docs/design/security-contract.md`、`docs/design/eval-protocol.md`、`docs/adr/0001-tech-stack.md`、`docs/adr/0003-agent-state-machine.md`
6. `backend/README.md`、`eval/README.md`、`fixture/README.md`、`AGENTS.md`、`docs/eval/m4-{ci,real}-summary.md`、`docs/eval/m4-rag-{ci,real}-summary.md`
7. 代码入口：`backend/app/{factory,routes,runtime_service,service,config,models}.py`、`backend/agent/runtime.py`、`backend/rag/{qa,retrieval,ingestion,vector_store}.py`、`backend/gateway/*`、`eval/{runner,schema,checks,rag_eval}.py`

> 协作模式：主 Agent 编排/review/合并；每个里程碑派发 subagent 实现并写 `docs/handoff/<M>.md`；主 Agent 独立跑测试后合并并更新本 checkpoint；subagent 继承主会话模型与 variant。新想法先写 `docs/post-mvp.md`；MVP Gate 前不改合同范围；`eval/gate.yaml` 阈值已冻结，修改需 ADR。
