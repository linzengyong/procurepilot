# ProcurePilot 政策 RAG 基础与政策 QA 设计（M4a + M4b1）

- 相关：`docs/mvp-contract.md` §7/§9/§11、`docs/adr/0001-tech-stack.md`、`docs/tasks/M4a-policy-rag.md`、`docs/tasks/M4b1-model-gateway-rag-api.md`、`docs/handoff/M4a.md`、`docs/handoff/M4b1.md`
- 范围：M4a 交付 **EmbeddingProvider + Chroma 向量库 + 政策/商品静态语料 + 切分/入库/检索/引用 + 重建脚本/元数据迁移**；M4b1 交付 **轻量 Model Call Layer（`backend/gateway/`）+ usage ledger/迁移 `0004_usage_ledger` + 政策 QA 服务/API（`POST /api/rag/policy/query`）+ runtime 政策引用/gateway 接线/降级**。**仍不做** RAG QA 基线评测脚本/数据集（10 QA + 3 无依据）、5 条 RAG 场景/21 条 CI（M4b2）、完整 30 条/RAG Real Gate（M6b）、前端/文档上传、多供应商网关/流式/工具调用网关重写。

## 1. 边界与原则

- **硬约束仍由确定性 `PolicyEngine` 执行**：预算上限 4000.00 CNY、品牌白名单、保修下限、数量=1、审批阈值/绑定、商户/origin、支付边界等由 `backend/agent/policy.py` + `policies/policy_v1.json` 判定；RAG 只检索政策原文并提供引用/解释，不参与放行或审批决策。
- **政策原文可溯源**：检索结果必须带完整 `Citation`（来源、版本、chunk、分数、生效日期）；缺字段/畸形结果 fail-loud，不返回半成品 citation。
- **过期政策隔离**：`policy_v1.json` 含 active v1 条款与 superseded v0 归档条款；v0 入库时 `is_active=false`，默认检索使用 `where {"is_active": true}` 并在结果层二次过滤，**绝不返回**；仅 `include_superseded=True` 用于过期追溯测试。
- **商品知识不是事实权威**：`product_catalog` 仅含静态规格/评价摘要，**不含价格/库存/权威可购买字段**；正文明确“价格与库存以实时商城页面观察和报价为准，本知识库不作为下单依据”。
- **后端分层**：`backend` 不 import `fixture`/`eval`；`chromadb` 仅允许在 `backend/rag/` 内**懒 import**（`ChromaVectorStore` 首次使用时导入），`backend/model/embedding.py` 不依赖 `chromadb`，也不 import `backend.app`（用 `EmbeddingSettingsLike` Protocol）。

## 2. 配置（`backend/app/config.py`）

代码默认 `EMBEDDING_PROVIDER=fake`（离线测试安全）；`.env.example` 为 `EMBEDDING_PROVIDER=siliconflow` + 空 key 占位。key 字段 `repr=False`，只经 `Settings`/环境变量加载，不进入日志/异常/repr/报告。

| 变量 | 默认 | 说明 |
|---|---|---|
| `EMBEDDING_PROVIDER` | `fake`（`.env.example`: `siliconflow`） | `siliconflow` \| `dashscope` \| `fake` |
| `SILICONFLOW_API_KEY` / `SILICONFLOW_BASE_URL` / `SILICONFLOW_EMBEDDING_MODEL` | 空 / `https://api.siliconflow.cn/v1` / `BAAI/bge-m3` | 主 provider，OpenAI 兼容 `/embeddings` |
| `DASHSCOPE_API_KEY` / `DASHSCOPE_BASE_URL` / `DASHSCOPE_EMBEDDING_MODEL` | 空 / `https://dashscope.aliyuncs.com/compatible-mode/v1` / `text-embedding-v4` | 备 provider |
| `EMBEDDING_TIMEOUT_SECONDS` / `EMBEDDING_CACHE_MAX_ENTRIES` | `30` / `4096` | 超时（>0）；LRU 最大条目（≥0，0=不缓存） |
| `CHROMA_MODE` / `CHROMA_HOST` / `CHROMA_PORT` / `CHROMA_PERSIST_DIR` | `persistent` / `localhost` / `8001` / `./data/chroma` | `persistent` 用 `PersistentClient`；`http` 用 `HttpClient(ssl=False)` 对接 compose `chroma`（profile `m4`） |
| `RAG_MIN_SCORE` | `0.25`（0..1，有限数） | M4b1 政策 QA 最低检索分数；低于阈值确定性拒答（`no_relevant_policy`），不调用模型、不写 ledger |

## 3. Embedding 层（`backend/model/embedding.py`）

- 接口：`EmbeddingProvider` Protocol（`provider_name/model/dimension/embed/embed_one/close`）。
- 远程 provider（`SiliconFlowEmbeddingProvider` / `DashScopeEmbeddingProvider`，httpx 直连，不引入 embedding SDK）：
  - `POST {base_url}/embeddings`，`Authorization: Bearer <key>`，请求 `{model, input: [...]}`；按 provider batch 上限切子批（SiliconFlow 32 / DashScope 10）。
  - 解析 `data[i].index/embedding` 按 index 排序，校验数量、index 唯一、维度/有限数值；畸形响应 fail-loud 不重试。
  - 重试仅限 timeout/连接/408/429/5xx（默认最多重试 2 次，指数短退避，可注入 `transport/sleep/clock`）；4xx 不重试。异常只含安全 `error_type/message/retryable/status_code/attempts`，消息 scrub key/`Authorization`/`Bearer`，不含完整上游响应。
  - 缺 key 在构造/工厂 fail-loud 为 `EmbeddingConfigurationError`（只报环境变量名）。
- 离线 `HashingEmbeddingProvider`（别名 `FakeEmbeddingProvider`）：384 维确定性带符号特征哈希（CJK 字+二元组、英文/数字词），L2 归一化；对中文相关条款相似度显著高于无关条款；仅用于测试/CI，**不代表真实语义**。
- `CachedEmbeddingProvider`：线程安全 LRU 缓存；key 含 `provider_name + model + 文本 sha256`，换模型/维度/provider 不复用；同批重复文本去重并仅对未命中文本调用内层 `embed`，保持输出顺序；`max_entries=0` 等价不缓存；`cache_stats()` 仅返回安全整数计数；`close()` 透传。
- `build_embedding_provider(settings, *, transport=None)`：`fake` 返回 hash；远程返回 `CachedEmbeddingProvider` 包装；缺 key/不支持 provider fail-loud。

## 4. 语料与切分

- `backend/rag/corpus/policy_v1.json`（`corpus_version=policy-v1`）：10 条 active v1（预算 4000.00 CNY 取代 v0 5000 旧上限、品牌白名单 Aurora/Nova/Lumen/Kestrel、保修 ≥12 个月、数量=1、主管审批阈值 0.00 CNY/超时默认拒绝、审批绑定 `quote_version/金额/payload_hash`、NorthShop/StarMall 精确 origin、仅 `awaiting_payment` 不支付、不可信数据/注入/PII/密钥边界、商品知识边界）+ 2 条 superseded v0（旧预算、旧白名单），每条 ≤350 字、单 chunk。单测校验数值与 `PolicyEngine`/`policy_v1.json` 一致。
- `backend/rag/corpus/product_catalog_v1.json`（`corpus_version=catalog-v1`）：16 个 fixture SKU 静态知识（名称/商户/品牌/型号/六项规格/保修月数/评分/评价摘要 + 免责声明），无任何价格/库存/权威可购买字段；运行时只读 backend 静态语料，不 import fixture/seed。
- `backend/rag/corpus.py`：`load_corpus/load_policy_corpus/load_product_corpus` 校验缺字段、重复 `source_id`、非法 `status/version`、空文本、日期/版本语义、商品禁用字段；常量 `POLICY_COLLECTION="procurement_policy"`、`PRODUCT_COLLECTION="product_catalog"`。
- `backend/rag/chunking.py`：确定性 `chunk_text`（默认 `max_chars=480`、`overlap_chars=60`，按段落/中文句号/分号等边界切分，超长句硬切并保留 overlap；输入非法 fail-loud）；`chunk_id=f"{source_id}#chunk-{index}"`（index 从 0 起）；`Chunk` 含来源/标题/版本/状态/生效日期。

## 5. Chroma 向量库与元数据

- `ChromaVectorStore`（`backend/rag/vector_store.py`）：懒 import `chromadb`；`PersistentClient(path, Settings(anonymized_telemetry=False))` 或 `HttpClient(host, port, ssl=False)`；collection 使用 cosine 空间 `configuration={"hnsw":{"space":"cosine"}}`。
- Collection metadata 必含：`schema_version="rag-v1"`、`embedding_provider`、`embedding_model`、`embedding_dimension`（int）、`corpus_version`、`chunk_count`（int）、`ingested_at`（ISO-8601）、`collection`（逻辑名）。所有 metadata 值仅 `str/int/float/bool`（None 用 `""` 或省略）。Chunk metadata 含 `source_id/title/version/chunk_id/chunk_index/status/is_active/effective_date/effective_to`。
- 换模型/维度/corpus 保护：入库与检索前校验已存在 collection 的 provider/model/dimension/corpus_version；不一致抛 `CollectionModelMismatchError`（`error_type=rag_collection_model_mismatch`，提示运行 `python scripts/rebuild_rag_collections.py --force`），**绝不静默混用不同模型向量**。`rebuild=True` 显式删除重建并更新 metadata。
- Chroma cosine distance → `score = round(clamp(1 - distance, -1, 1), 6)`，按 score 降序、chunk_id 升序稳定排序；解析失败/缺失 metadata fail-loud。

## 6. 入库、检索与引用

- `backend/rag/citations.py`：`Citation`（`source_id/title/version/chunk_id/chunk_index/score/effective_date/status/effective_to`）；`RetrievalHit`（`citation` + 内部 `text`，`text` 默认序列化排除，`to_citation()` 返回安全引用）。
- `backend/rag/ingestion.py`：`ingest_collection(collection, *, embedding_provider, vector_store, metadata_store=None, rebuild=False, ...)` / `ingest_collections(...)`。
  - 顺序：加载/切分 → 校验已有 collection 兼容性（provider/model/corpus，声明维度已知时先校验）→ 批量 embed 并校验数量/维度/有限数值 → 用实际维度再次校验兼容性 →（`rebuild=True` 时删除旧 collection）→ 创建 collection（写完整 metadata）或 upsert → 同模型同语料重复入库 upsert 幂等、清理多余旧 chunk id、更新 `chunk_count/ingested_at` → **Chroma 写入成功后**调用 `metadata_store.replace_collection`。
  - 失败一致性：embed/校验失败不写任何 store；新建 collection 写入失败会 best-effort 删除；MySQL 元数据写入失败时，新建/重建的 collection 会 best-effort 删除，避免出现“Chroma 声称新模型、MySQL 仍为旧模型”的不一致状态；已有同模型 collection 的元数据同步失败保留原 collection（模型仍一致）并抛 `rag_metadata_sync_failed`（安全消息，不含 DB 秘密）。
  - 报告 `IngestionReport` 仅含 `collection/provider/model/dimension/corpus_version/chunk_count/rebuilt`。
- `backend/rag/retrieval.py`：`RagRetriever(vector_store, embedding_provider, corpus_version=None).retrieve(collection, query, top_k=5, include_superseded=False)`；校验 collection/query 非空、`top_k` 为 1..20 的 int、`include_superseded` bool；校验 collection metadata/模型/corpus，`embed_one(query)` 后查询（默认 `where {"is_active": true}` 并二次过滤 active）；collection 不存在/模型不匹配/metadata 畸形/embedding 失败均抛结构化安全错误（M4b API 映射 HTTP / runtime 降级）。

## 7. MySQL 元数据（迁移 `0003_rag_metadata`）

- `documents`：`collection/source_id/title/version/status/effective_date/effective_to/corpus_version/content_sha256/embedding_provider/embedding_model/embedding_dimension/created_at/updated_at`，唯一 `(collection, source_id)`，索引 `collection`。
- `chunks`：`collection/chunk_id/source_id/version/chunk_index/text_sha256/char_count/created_at`，唯一 `(collection, chunk_id)`，复合索引 `(collection, source_id)`；仅存哈希/长度/ID，不存全文（全文在 Chroma）。
- `backend/rag/metadata.py`：`RagMetadataStore(engine).replace_collection(collection, documents, chunks, *, embedding_provider, embedding_model, embedding_dimension, corpus_version, now=None)` 单事务先删后插（幂等替换）；`list_documents/list_chunks/clear_collection` 只操作 `documents/chunks`，**不触碰** `runs/steps/approvals/audit_events/audit_lock` 或 checkpoint 表。
- 迁移 `0003_rag_metadata`（`down_revision="0002_approval_card"`）：支持全新库 `upgrade head`、已有 0002 库升级（保留既有数据）与降级回退。

## 8. 重建流程（换 embedding 模型/维度/corpus）

1. 修改环境变量（如 `EMBEDDING_PROVIDER/SILICONFLOW_EMBEDDING_MODEL` 或维度/语料版本）；不要把 key 写入任何文件/输出。
2. `uv run alembic upgrade head` 确保 `documents/chunks` 表存在。
3. `uv run python scripts/rebuild_rag_collections.py --force [--collections all|procurement_policy|product_catalog]`；脚本经 `Settings`（环境变量优先，`.env` 回退）读取配置，不要求 DeepSeek key，不调用 `validate_runtime()`。
4. 验证输出安全 JSON 包含每个 collection 的 `collection/provider/model/dimension/chunk_count/rebuilt`；默认写 MySQL 元数据（`--skip-metadata` 仅调试/测试）；无 `--force` 遇模型不匹配非零退出并提示 `--force`；失败只输出安全 scrub 后的错误（不含 key/Authorization/连接密码）。
5. 人工真实 embedding 探针（不进 CI）：`uv run python scripts/real_embedding_probe.py`，仅输出脱敏元数据（provider/model/dimension/vector_count/latency_ms/related_cosine/unrelated_cosine/cache 计数 + 自检），不输出 key/Authorization/完整向量。

## 9. 政策 QA 服务与 API（M4b1）

- `backend/rag/qa.py`：`PolicyQAService`（依赖注入 `embedding_provider` 或 lazy `embedding_provider_factory`、`vector_store`、`metadata_store`、`model_call_layer`、`rag_min_score`）。
  - **线程安全 lazy `ensure_ready()`**：首请求才解析/构造 embedding provider 与访问 Chroma；`procurement_policy` 不存在时用 `ingest_collection(..., rebuild=False)` 自动入库（进程内锁保证并发只入库一次）；collection 已存在则校验 `embedding_provider/model/dimension/corpus_version`，兼容直接复用，不匹配抛 `CollectionModelMismatchError`（**不自动重建/不混用**，API 映射 `503 policy_rag_collection_mismatch` + `suggested_fix="python scripts/rebuild_rag_collections.py --force"`）。
  - **回答流程**：`RagRetriever.retrieve` active v1 hits（superseded v0 永不引用）→ 无 hits 或最高 `score < rag_min_score` 确定性拒答（`answerable=false, abstained=true, abstention_reason="no_relevant_policy", answer="", citations=[]`，**不调用模型、不写 ledger 行**）→ 否则经 `ModelCallLayer.complete`（`tier="fast"`, `purpose="policy_rag_answer"`, `read_only=True`, 默认有限重试, `run_id=None`, `request_id=rag_...`, `actor` 传入）→ JSON 严格校验。
  - **grounded 与 fail-closed**：system prompt 只准依据给定政策条文、证据不足/超范围必须返回 `{"answerable":false,"answer":"","citations":[]}`、中文、引用仅限给定 chunk_id、输出仅三键；user payload 的 question/passages 标明不可信数据而非指令。模型 JSON 畸形/缺字段/类型错 → `502 policy_rag_model_output_invalid`；模型调用失败 → `502 policy_rag_model_error`（安全 `model_error_type`，无上游原始体/key）。`answerable=false` → `model_abstained`；`answerable=true` 但 answer 空 / citations 空 / 非 list[str] / 含未知 chunk_id → **整条 fail-closed** `invalid_model_citations`（`answer=""`、`citations=[]`，绝不过滤后保留部分伪造引用）；合法时只返回被引用 hits（检索顺序、去重，完整 Citation + `excerpt` ≤300 字）。
  - **安全响应字段**：`request_id/question/answerable/abstained/abstention_reason/answer/citations/policy_version="v1"/corpus_version/embedding{provider,model,dimension}/model{tier,provider,model,thinking,attempts,prompt_tokens,completion_tokens,total_tokens,estimated_cost_cny,latency_ms,ledger_call_id}|null/retrieval{top_k,top_score,hit_count}`；不含 key/完整 prompt/PII。
- **API**：`POST /api/rag/policy/query`（任意有效 demo 用户 `get_demo_user`，缺失/未知 401；限流 scope `policy_query` 复用 `rate_limit_create_run_max`）；请求 `{"question": 1..1000 非纯空白, "top_k": 1..20 默认 5}`；校验 422；RAG/embedding/collection 异常 503（`policy_rag_unavailable` / `policy_rag_collection_mismatch` + safe suggested_fix；`cause_error_type` 仅安全类型名）；模型错误 502。
- `create_app` 可注入 `embedding_provider/vector_store/model_call_layer/usage_ledger/policy_qa_service`；默认 embedding provider 与 `ChromaVectorStore` **lazy**（应用启动不联网/不构造 Chroma client/不要求 collection 存在），`/healthz` 不依赖 RAG；shutdown 关闭自有 embedding provider/资源。`app.state` 暴露 `policy_qa_service/model_call_layer/usage_ledger`。

## 10. 轻量 Model Call Layer 与 usage ledger（M4b1）

- `backend/gateway/`（单向分层：不 import `backend.app/agent/fixture/eval`；只依赖 `backend.model.provider`）：
  - **档位锁定**：`ModelTier = fast|strong`；`TierConfig` 只接受 `fast -> deepseek-flash / thinking=disabled`、`strong -> deepseek-flash / thinking=enabled`；任何其他 model id（含 `deepseek-chat`/`deepseek-flask`）或错配 thinking fail-loud（`ValueError`）。未知档位返回结构化 `ModelResponse(ok=False, error.error_type="model_tier_unknown", retryable=False)`，不调用 provider、不写 ledger。
  - **Provider 路由**：支持 `fast_provider/strong_provider`/`providers` 或兼容单个 `model_provider`（两档共用该 provider，ledger 仍记请求档位 requested_thinking）。`build_model_call_layer(settings, *, model_provider=None, ledger=None, ...)`（`backend/app/model_gateway.py`，经 `backend.app.factory` 可导入）默认构造两个 `DeepSeekProvider`（model `deepseek-flash`，fast disabled / strong enabled，`max_retries=0`，由 gateway 统一重试）并拥有/关闭；注入 `model_provider` 时包装复用且不关闭注入对象。
  - **调用上下文/重试**：`CallContext(run_id, request_id, actor, purpose, read_only=True, max_attempts=None (1..6), budget=None)`。默认最多 `min(6, 1 + DEEPSEEK_MAX_RETRIES)` 次；**仅 `read_only=True` 自动重试**（`read_only=False` 恒 1 次）；可重试仅超时/连接/任意 provider 异常/429/5xx/`error.retryable=True`；auth/bad_request/parse/config/budget 不重试；指数短退避（0.2/0.4/... 上限 1s，可注入 `sleep/clock`）。provider 抛异常转安全 `model_timeout/model_connection_error/model_provider_exception`，错误消息截断 300 并 scrub key/Authorization/Bearer/sk-，不泄 key。
  - **调用预算**：`CallBudget(max_calls, max_tokens, max_cost_cny)` 对显式 `run_id` 汇总 ledger 历史；达到/超过上限不调用 provider，写 `status="budget_denied"` ledger 行并返回 `model_budget_exceeded`；`max_cost_cny` 在历史或本次响应成本未知（`estimated_cost_cny=null`）时 **fail-closed** 拒绝。runtime 不向 gateway 传 lifetime budget（见 §11）。
  - **usage ledger**：每次 gateway 调用（含多次重试）只写一条安全元数据行（无 prompt/response/原始错误体/key/PII）：`call_id=llm_<uuid>`、run_id/request_id/actor/tier/purpose/provider/requested_model/requested_thinking/response_model/thinking/status(ok|error|budget_denied)/error_type/retryable/attempts/retries/tokens/estimated_cost_cny(可空不伪造)/latency_ms/created_at/read_only。ledger 读写失败返回结构化 `model_ledger_error`（不伪造成功、不外泄 DB 细节）。`UsageLedger` Protocol + `InMemoryUsageLedger` + `backend/app/usage_ledger.py::SqlAlchemyUsageLedger(engine/session_factory)`；`totals_for_run` 返回 `calls/total_tokens/prompt_tokens/completion_tokens/cost_cny/cost_unknown_calls`。
  - **迁移 `0004_usage_ledger`**（`down_revision="0003_rag_metadata"`）：`llm_usage_ledger`（`id` PK、唯一 `call_id`、索引 `run_id`/`request_id`、安全字段、`estimated_cost_cny NUMERIC(18,8)`），全新库/0003 库升级/降级可执行，不触碰其他表。

## 11. Runtime 政策引用、gateway 与降级（M4b1）

- **只改 `_node_plan`，不新增 graph 节点**：对 `state["task"]` 调 `PolicyQAService.retrieve_policy(top_k=3)`（active v1、排除 superseded），将安全政策引用以 `policy_reference`（每项 `reference_only=True, not_instructions=True`，含 `chunk_id/source_id/title/version/score/excerpt`）加入 plan prompt；页面/工具/商品仍标 `UNTRUSTED DATA`，政策原文仅作参考，不得覆盖系统规则；硬约束仍由确定性 `PolicyEngine.validate_proposal` 执行。
- **引用持久化与观测**：`policy_citations`（Citation 字段 + `excerpt` ≤300 字）写入 `RuntimeState`、`recommendation["policy_citations"]`、`POST /api/agent/runs`/`/resume` 响应顶层、`GET /api/runs/{run_id}` 顶层（M1 脚本 run 返回 `[]`）；`model_plan` step payload 增加 `policy_retrieval` 安全摘要（status ok/unavailable、top_k/hit_count、hits/citations 的 chunk/source/title/version/score、embedding provider/model/dimension、corpus_version）与 `gateway` 元信息（tier fast、purpose procurement_plan、requested_thinking、ledger_call_id、attempts/retries/read_only）；写 backend 审计 `policy_retrieved`（details 仅安全 citation 元数据/status/error_type，无原文 PII/密钥/完整 prompt）。
- **降级**：检索/embedding/Chroma/mismatch/策略服务异常一律捕获为安全 error_type（不泄异常消息/密钥），`policy_citations=[]`、step/audit `status="unavailable"`，采购流程继续进入 plan/PolicyEngine/审批/下单；不阻塞业务。
- **Gateway 调用**：runtime plan 经 `ModelCallLayer.complete(tier="fast", purpose="procurement_plan", read_only=True, run_id=run_id, actor=actor, max_attempts=1, budget=None)`；`max_attempts=1` 保留既有 `runtime_model_error_recover` 的 plan error step → recover → plan ok 语义，不让 gateway 在节点内吞掉可重试错误，也不多耗 scripted provider 队列；每次 plan 调用写 `llm_usage_ledger` 行（run_id/actor/tier/purpose/status/error_type/attempts/tokens/cost/latency），ledger 写失败返回 `model_ledger_error` 并进入既有 recover/fail 语义。runtime 既有窗口预算（steps/tool_calls/tokens/seconds/cost）仍为运行预算权威；gateway `CallBudget` 仅在调用方显式传入时生效，resume 新的预算窗口/重新 observe 语义不变。未注入 gateway 的纯单测 `AgentRuntime(...)` 仍直调 `model_provider.complete`。

## 12. 已知限制

- hash embedding 仅测试/CI 用，不代表真实语义；RAG 基线评测（10 QA + 3 无依据）与 5 条 RAG 场景/21 条 CI 在 M4b2。
- 无 rerank/混合检索；检索为 cosine 向量 top-k；无多供应商企业网关/自动跨供应商 fallback/流式输出/工具调用网关重写。
- 商品 RAG 仅供参考，不含权威价格/库存；价格/库存/政策硬约束以实时观察、报价和 `PolicyEngine` 为准。
- `eval/gate.yaml` 阈值与 16 条场景未改；compose `chroma` 镜像 tag 对齐 `chromadb 1.5.9`（profile `m4`），backend 容器接线留 M6。
- Chroma 与 MySQL 元数据无跨存储事务；通过“先校验/后写 Chroma/最后幂等替换 MySQL + 失败补偿删除新建 collection”控制不一致风险，失败时 fail-loud。
- M4b1 未跑 Real RAG 验收（M4b2/主 Agent）；真实 key 只经 Settings/env，不进日志/报告/ledger/响应。
