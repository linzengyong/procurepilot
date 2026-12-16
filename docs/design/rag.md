# ProcurePilot 政策 RAG 基础设计（M4a）

- 相关：`docs/mvp-contract.md` §7/§9/§11、`docs/adr/0001-tech-stack.md`、`docs/tasks/M4a-policy-rag.md`、`docs/handoff/M4a.md`
- 范围：M4a 只交付 **EmbeddingProvider + Chroma 向量库 + 政策/商品静态语料 + 切分/入库/检索/引用 + 重建脚本/元数据迁移**。**不做**模型调用层（`backend/gateway/`，M4b）、政策 QA API/回答生成/评分场景（M4b）、runtime 接线、前端或文档上传平台。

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

## 9. 已知限制

- hash embedding 仅测试/CI 用，不代表真实语义；RAG 基线评测（10 QA + 3 无依据）在 M4b。
- 无 rerank/混合检索；检索为 cosine 向量 top-k。
- 商品 RAG 仅供参考，不含权威价格/库存；价格/库存/政策硬约束以实时观察、报价和 `PolicyEngine` 为准。
- M4a 未新增 API、未接 runtime/gateway、未改 `eval/gate.yaml` 或场景；compose `chroma` 镜像 tag 对齐 `chromadb 1.5.9`（profile `m4`），backend 容器接线留 M6。
- Chroma 与 MySQL 元数据无跨存储事务；通过“先校验/后写 Chroma/最后幂等替换 MySQL + 失败补偿删除新建 collection”控制不一致风险，失败时 fail-loud。
