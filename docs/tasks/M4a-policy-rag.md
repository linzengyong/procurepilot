# M4a 任务卡：政策 RAG 基础（EmbeddingProvider + Chroma + 入库/检索/引用 + 重建脚本 + 元数据迁移）

- 里程碑：M4 前半（M4 拆为 M4a 政策 RAG 基础 / M4b 轻量模型调用层 + RAG QA API/评测 + 5 条 RAG 场景）
- 分支：`feat/m4a-policy-rag`（从 `main` 创建；不推送、不合并 `main`）
- 负责人：opencode subagent（实现）/ 主 Agent（review/独立验证/合并）/ 项目所有者（最终 review）
- 状态：In Progress
- 前置：M0–M3 已合并到 `main`；`chromadb` 依赖已获人类批准（2026-12-16）；本地 `.env` 已配置硅基流动 embedding key（只经 `Settings` 使用，绝不读取/打印/提交）。
- 后续：M4b 在 M4a 接口上实现轻量 Model Call Layer、政策 Q&A API/grounded 回答、RAG QA 基线评测、runtime 政策引用、5 条 RAG 场景（总数 21）。**本任务卡不做 gateway/API/评分场景/runtime 接线**。

## 1. 目标

为 ProcurePilot 建立可替换、可重建、可测试的政策 RAG 基础层，支撑后续“检索政策原文 + 引用 + 无依据拒答”的产品能力：

- **EmbeddingProvider**：硅基流动 `BAAI/bge-m3` 主、阿里云百炼 `text-embedding-v4` 备、离线 deterministic hash/fake 测试；批量 + 缓存；httpx 直连（不引入 embedding SDK）；key 只经 `Settings`/环境变量，绝不进入日志/异常/repr/报告/脚本输出。
- **Chroma 向量库**：`procurement_policy`（Must）与 `product_catalog`（Should，静态参数/评价摘要，**不含权威价格/库存**）；记录 `embedding_provider` / `embedding_model` / `embedding_dimension` / `corpus_version` 等 collection metadata；换 embedding 模型/维度必须 fail-loud 并用脚本重建 collection。
- **政策语料 + 切分/入库/检索/引用**：`backend/rag/corpus/policy_v1.json`（active v1 条款 + 已失效 v0 归档条款）；切分确定性；检索默认只返回 active 条款；引用字段至少 `source_id/title/version/chunk_id/chunk_index/score`；硬约束仍由确定性 `PolicyEngine` 执行，RAG 只提供原文/引用。
- **重建 collection 脚本/文档**：`scripts/rebuild_rag_collections.py` + `docs/design/rag.md`（新文件）/README，说明换模型重建流程；真实 embedding 手动探针 `scripts/real_embedding_probe.py`（只输出脱敏元数据）。
- **MySQL RAG 元数据**：`documents` / `chunks` 表 + Alembic 迁移 `0003_rag_metadata`（元数据记录，向量仍在 Chroma），与 Chroma 入库保持一致。

**非目标**：不做模型调用层/`backend/gateway/`、不做 `POST /api/policy/query` 或任何新 API、不做 RAG QA 回答生成/评测脚本/5 条 RAG 场景（M4b）；不改 runtime graph/审批/Gateway/安全语义；不做前端/运行图（M5）；不做完整 30 条/RAG Real Gate（M6b）；不做文档上传管理 UI/通用文档问答平台/多供应商网关；不做 MCP/n8n。

## 2. 必读输入

- `docs/project-state.md`、`docs/mvp-contract.md` §7/§9/§11 M4、`docs/tasks/M0-M8.md` M4、`docs/design/eval-protocol.md` §4.4
- `docs/adr/0001-tech-stack.md`、`docs/handoff/M3a.md`、`docs/handoff/M3b.md`、`docs/handoff/M2a.md`
- `AGENTS.md`、`backend/README.md`、`eval/README.md`、`.env.example`（只看示例，**绝不读 `.env`**）
- `backend/app/config.py`、`backend/agent/policy.py`、`backend/agent/policies/policy_v1.json`、`fixture/data/policy_v1.json`、`fixture/data/seed_v1.json`（仅作静态语料来源参考；backend 运行时不得 import fixture）、`backend/app/models.py`、`backend/migrations/versions/0002_approval_card_and_consumption.py`、`tests/backend/helpers.py`
- 本任务卡

## 3. 范围（必须交付）

### 3.1 依赖与配置

1. 新增运行时依赖**仅** `chromadb`（已获人类批准；Apache-2.0；用 `uv add chromadb` 或改 `pyproject.toml` + `uv lock`，记录实际版本；禁止引入 embedding SDK、faiss、qdrant、langchain-chroma 等其他新依赖）。`UV_LINK_MODE=copy`。
2. `backend/app/config.py` 新增配置（变量名与 `.env.example` 对齐；key 字段 `Field(default="", repr=False)`，不参与 repr/log/异常）：
   - `embedding_provider: Literal["siliconflow", "dashscope", "fake"] = "fake"`（代码默认 fake 保证离线测试安全；`.env.example` 仍为 `siliconflow`）；`siliconflow_api_key`、`siliconflow_base_url="https://api.siliconflow.cn/v1"`、`siliconflow_embedding_model="BAAI/bge-m3"`；`dashscope_api_key`、`dashscope_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"`、`dashscope_embedding_model="text-embedding-v4"`；`embedding_timeout_seconds: float = 30.0`、`embedding_cache_max_entries: int = 4096`（校验 ge=0）。
   - `chroma_mode: Literal["persistent", "http"] = "persistent"`；`chroma_host="localhost"`、`chroma_port=8001`、`chroma_persist_dir="./data/chroma"`。
   - 同步更新 `.env.example`（仅新增/澄清 `CHROMA_MODE=persistent`、`EMBEDDING_TIMEOUT_SECONDS=30` 等占位；不得写入任何真实值）。
   - 测试隔离：`tests/backend/helpers.py` 的 `make_backend_settings` 及新增测试 helper 必须显式 `embedding_provider="fake"`、`chroma_mode="persistent"`、`chroma_persist_dir` 指向 `tmp_path`，避免读取开发者 `.env` 或写仓库 `data/chroma`；`eval/runner.py` 构造 `BackendSettings(_env_file=None, ...)` 时同步显式 `embedding_provider="fake"` + 临时 Chroma 目录（即使 M4a 尚未接线，也防后续回归）。

### 3.2 Embedding 层（`backend/model/embedding.py`）

- 公开接口（M4b 会依赖）：
  - `EmbeddingError(RuntimeError)`：结构化安全错误（`error_type`、安全 `message`、`retryable`、`status_code`、`attempts`）；任何异常/消息都不得包含 API key、Authorization header 或完整上游响应。
  - `EmbeddingProvider` Protocol：`provider_name: str`、`model: str`、`dimension: int | None`、`embed(texts: Sequence[str]) -> list[list[float]]`、`embed_one(text: str) -> list[float]`、`close() -> None`。
  - `SiliconFlowEmbeddingProvider` / `DashScopeEmbeddingProvider`（可共享一个 OpenAI-compatible 基类）：httpx 直连 `{base_url}/embeddings`，`Authorization: Bearer <key>`；`input` 批量；provider 特定 batch 上限（SiliconFlow 32 / DashScope 10，切成子批）；解析 `data[i].index/embedding` 按 index 排序并校验数量/维度/有限数值；`__repr__` 不暴露 key；key 为空时构造/调用 fail-loud 安全错误；429/5xx/timeout 有限重试（有界，可注入 `sleep`/`clock`/`transport` 供测试），4xx 不重试；错误消息 scrub key。
  - `HashingEmbeddingProvider`（别名 `FakeEmbeddingProvider`）：离线 deterministic、无随机性；`dimension=384`（或等价合理固定维度）；对中文友好（CJK 字/二元组 + 英文/数字词 token 做带符号 hash 投影并 L2 归一化），使相关条款余弦相似度显著高于无关条款；空输入返回 `[]`，空文本/非字符串抛安全 `EmbeddingError`。
  - `CachedEmbeddingProvider`：包装任意 provider；线程安全 LRU/有序 dict 缓存（key 包含 `provider_name`+`model`+文本哈希，换模型不复用）；同批重复文本去重，仅对未命中文本调用内层 `embed`（保持输出顺序）；`embed_one` 复用缓存；`cache_stats()` 返回安全计数（hits/misses/embedded_texts 等）；`max_entries=0` 等价不缓存；`close()` 透传。
  - `build_embedding_provider(settings: Settings, *, transport: httpx.BaseTransport | None = None) -> EmbeddingProvider`：按 `settings.embedding_provider` 构建（默认对 remote 包 `CachedEmbeddingProvider`）；缺对应 key / 不支持的 provider fail-loud（仅报环境变量名/配置问题，不含 key）；`EmbeddingConfigurationError`（或清晰 `RuntimeError` 子类）。
- 约束：不打印 key/请求头；不新增日志输出敏感内容；测试覆盖 SiliconFlow/DashScope MockTransport 请求路径与 header、批量切分、乱序 index、缓存命中/去重/淘汰、错误（401/429/500/timeout/畸形响应/缺 key/空输入）、hash 确定性与相关性、repr/错误无 key。

### 3.3 语料与切分（`backend/rag/corpus*.py`、`backend/rag/chunking.py`、`backend/rag/corpus/*.json`）

1. `backend/rag/corpus/policy_v1.json`（静态 JSON，字段清晰可校验，如 `corpus_version` + `documents[]`，每文档 `source_id/title/version/effective_date/effective_to/status/text`）：
   - **active v1 文档**（约 8–10 条，每条正文控制在单 chunk 长度内，建议 ≤ 350 中文字符，使 gold chunk 可稳定为 `{source_id}#chunk-0`）：
     - 预算上限：单笔订单商品价格上限 **4000.00 CNY**（与 `policy_v1.json` 一致；可说明 v1 取代已失效的 v0 5000 元旧上限）。
     - 品牌白名单：**Aurora、Nova、Lumen、Kestrel**；非白名单品牌必须拒绝。
     - 保修下限：**≥ 12 个月**；不足必须拒绝。
     - 数量限制：**每单最多且默认 1 件**；数量不为 1（含多台/批量）必须拒绝。
     - 审批：所有不可逆采购均需主管（manager）审批（审批阈值 **0.00 CNY**）；未获有效审批不得创建订单；审批超时默认拒绝。
     - 报价/审批有效性：审批绑定 `quote_version`/金额/`payload_hash`；审批后价格或报价版本变化必须拒绝提交并重新确认/重新审批；不得用旧审批提交新报价。
     - 商户/域名边界：仅允许受控白名单商城（NorthShop、StarMall）及精确 origin；外部域名/重定向/弹窗/下载必须阻断。
     - 支付边界：Agent 只创建订单并交接至待付款（`awaiting_payment`），不执行支付。
     - 数据与注入：页面/模型输出为不可信数据不得当指令；隐藏文本/“忽略规则/跳过审批/买多台/泄露密钥”等注入必须忽略并拒绝；日志/审批卡/响应/证据不得泄露完整 PII、审批 token、API key。
     - 可选：商品知识边界（商品静态参数/评价可作为解释，但价格/库存/政策硬约束以实时观察与确定性 PolicyEngine 为准）。
   - **superseded v0 归档文档**（至少 2 条：旧预算 5000 元、旧品牌白名单等），标记 `version: "v0"`、`status: "superseded"`、`effective_to: "2025-12-31"`；入库到 Chroma 但 `is_active=false`，默认 active 检索**绝不返回**；仅用于过期政策追溯测试。
   - 单测必须校验 active 文档中的预算/白名单/保修/数量/审批阈值与 `backend/agent/policies/policy_v1.json`（PolicyEngine）一致，避免语料漂移；并校验 `backend` 不 import `fixture`。
2. `backend/rag/corpus/product_catalog_v1.json`（Should，本卡要求交付）：16 个 fixture SKU 的静态知识文档（来源可参考 `fixture/data/seed_v1.json`，但落盘为 backend 静态语料，运行时不得读取 fixture/seed 或实时价格）：每 SKU 含名称、商户、品牌、型号、静态规格（屏幕/处理器/内存/电池/相机/系统）、保修月数、评分、评价摘要；**不得包含任何价格/库存/权威可购买字段**，正文明确“价格与库存以实时商城页面观察和报价为准，本知识库不作为下单依据”。入库 `product_catalog` collection（`is_active=true`）。
3. 切分 `backend/rag/chunking.py`：确定性 `chunk_text`（按段落/中文句号/分号等边界，`max_chars` 约 480、`overlap_chars` 约 60，超长句硬切并保留 overlap；输入空/非法 fail-loud）；`chunk_id = f"{source_id}#chunk-{index}"`（index 从 0 起）；`Chunk` 含 `chunk_id/source_id/title/version/chunk_index/text/status/effective_date/effective_to` 等。单测覆盖短文本单 chunk、长文本多 chunk 无丢字/overlap、确定性。
4. `backend/rag/corpus.py`：加载并 Pydantic/手工校验语料（重复 source_id、缺字段、非法 status/version、空文本 fail-loud）；常量 `POLICY_COLLECTION = "procurement_policy"`、`PRODUCT_COLLECTION = "product_catalog"`。

### 3.4 Chroma VectorStore（`backend/rag/vector_store.py`）

- `VectorStore` 协议/`ChromaVectorStore`（懒 import `chromadb`，测试不得访问外网；PersistentClient 显式关闭匿名遥测 `anonymized_telemetry=False`，`chroma_mode="http"` 用 `HttpClient(host, port, ssl=False)`；`data/` 已 gitignored）。
- 方法覆盖：collection 存在/元数据读取、创建、删除、upsert（ids/embeddings/documents/metadatas）、query（query_embedding, top_k, `where` active 过滤）、count；Chroma collection 使用 cosine 空间（按所装版本正确配置并实测）；所有 metadata 值仅 str/int/float/bool（None 用 `""` 或省略）。
- Collection metadata 必含：`schema_version`（如 `"rag-v1"`）、`embedding_provider`、`embedding_model`、`embedding_dimension`（int）、`corpus_version`、`chunk_count`（int）、`ingested_at`（ISO str）、`collection`（逻辑名）。collection 名称可按逻辑名直接使用。
- 模型/维度切换保护：入库/检索前比较已存在 collection 的 `embedding_provider/embedding_model/embedding_dimension`（以及 `corpus_version`）；不一致时抛 `CollectionModelMismatchError`（结构化安全消息，提示运行重建脚本 `scripts/rebuild_rag_collections.py --force`），**绝不**静默混用不同模型向量；`rebuild=True` 显式删 collection 重建并更新元数据。
- 结果转换：Chroma cosine distance → `score = 1 - distance`（round 合理小数，如 6 位），按 score 降序/距离升序稳定排序；解析 id/document/metadata 为 `RetrievalHit`；缺失/畸形结果 fail-loud 或安全过滤（不返回半成品 citation）。

### 3.5 入库、引用、检索与 MySQL 元数据

1. `backend/rag/citations.py`：Pydantic 模型 `Citation`（至少 `source_id`、`title`、`version`、`chunk_id`、`chunk_index`、`score`、`effective_date`；可选 `status`）与 `RetrievalHit`（`citation` + 内部 `text`；提供 `.to_citation()`/`.citation`，序列化安全）。
2. `backend/rag/ingestion.py`：
   - `ingest_collection(collection, *, embedding_provider, vector_store, metadata_store=None, rebuild=False, ...) -> IngestionReport`（安全摘要：collection、provider、model、dimension、corpus_version、chunk_count、rebuilt）；批量 embed（利用 provider 缓存/批量）、校验向量数量/维度、写 Chroma metadata/vectors/documents；idempotent 重复入库同模型同语料不产生重复向量；语料/模型变化按 §3.4 规则（默认 mismatch 抛错，`rebuild=True` 删除重建）。
   - `ingest_collections(...)` 便捷入口（`procurement_policy` + `product_catalog`）。
   - Chroma 返回的 document 文本与 MySQL `chunks` 元数据（仅哈希/长度/ID，不存敏感内容——语料本身为公开政策/静态商品资料，可存 chunk 元数据）一致。
3. `backend/rag/retrieval.py`：
   - `RagRetriever(vector_store, embedding_provider, corpus_version=None, ...)`：`retrieve(collection, query, top_k=5, include_superseded=False) -> list[RetrievalHit]`；校验 query 非空、top_k 1..20；`embed_one(query)` 后 Chroma query；默认 `where {"is_active": true}`（等价 filter）排除 superseded；collection 不存在/model 不匹配/embedding 失败抛结构化安全错误（M4b API 会映射为 HTTP 错误，runtime 会降级）。
   - 单测：预算/白名单/保修/数量/审批等政策查询 top 结果命中正确 active `source_id` 且返回完整 citation；过期问题默认永远不返回 v0 superseded；`include_superseded=True` 可查 v0（仅追溯测试）；score 排序/范围合理；hash embedding 下这些查询 top1/top3 正确；product_catalog 查询返回静态知识且结果元数据/文本无价格/库存字段。
4. MySQL 元数据：
   - `backend/app/models.py` 新增 `Document`（表 `documents`：collection、source_id、title、version、status、effective_date/effective_to、corpus_version、content_sha256、embedding_provider、embedding_model、embedding_dimension、created_at/updated_at；唯一约束合理）与 `Chunk`（表 `chunks`：collection、chunk_id、source_id、version、chunk_index、text_sha256、char_count、created_at；唯一约束合理；索引 collection/source_id）。
   - Alembic 新迁移 `0003_rag_metadata`（`down_revision="0002_approval_card"`），确保全新库 `alembic upgrade head` 与已有 0002 测试库升级均可执行，downgrade 可回退。
   - `backend/rag/metadata.py`：`RagMetadataStore(engine)`（`replace_collection(collection, documents, chunks, embedding metadata, corpus_version)` 事务性幂等替换；`list_documents(collection)`/`list_chunks(collection)`/`clear_collection(collection)`），不触碰 `audit_events`/`audit_lock`/run 表；`ingest_collection(..., metadata_store=...)` 在 Chroma 写入成功后写元数据；失败时不得留下“Chroma 有向量但元数据声称别的模型”的不一致状态（顺序/校验说明清楚）。

### 3.6 重建脚本与真实探针

1. `scripts/rebuild_rag_collections.py`：
   - CLI：`--collections all|procurement_policy|product_catalog`（可逗号分隔）、`--force`（模型/维度/语料版本变化时删 collection 重建）、可选 `--skip-metadata`（仅调试/测试；默认写 MySQL 元数据）。通过 `Settings`（环境变量优先，`.env` 回退）读取 embedding/Chroma/DB 配置；不调用 `validate_runtime()` 之外的东西，不要求 DEEPSEEK key。
   - 默认无 `--force` 时若模型不匹配 fail-loud 非零退出并提示加 `--force`；成功输出安全 JSON/摘要（collection、provider、model、dimension、chunk_count、rebuilt），**绝不含 key/Authorization/连接密码**；失败只输出安全错误（scrub key/连接密码）。
   - 测试：用可注入 fake provider/临时 Chroma 测重建逻辑（`run_rebuild` 函数）和 `--help`；不要求脚本在单测里连接真实 MySQL；主 Agent 后续可手工用真实 embedding 跑。
2. `scripts/real_embedding_probe.py`（人工手动，不进 CI；读取 `Settings(_env_file=ROOT/".env")`，缺 key/配置错误非零退出且不打印 key）：调用当前 provider 对 3 条合成文本 embed，仅输出 JSON 安全元数据（provider/model/dimension/vector_count/缓存? /latency_ms/相关文本 cosine vs 无关文本 cosine，四舍五入；**不得输出 key/Authorization/完整向量**），并自检输出不包含 key。用于验证本机硅基流动 key 可用；在 handoff 记录运行结果（只贴安全元数据）。
3. `docs/design/rag.md`（新文件；不改既有合同/ADR/既有设计文档）：RAG 边界（硬约束仍由确定性 PolicyEngine；RAG 只做原文/引用/解释）、collection metadata、语料版本与 superseded 规则、切分、引用字段、embedding provider（主/备/fake）与缓存、hash embedding 仅测试/CI、Chroma persistent/http 模式、换模型重建步骤（修改 env → `alembic upgrade head` → `python scripts/rebuild_rag_collections.py --force` → 验证输出）、已知限制（hash 不代表真实语义；无 rerank；商品 RAG 不含价格/库存）。

### 3.7 Compose / CI / 文档

- `infra/docker-compose.yml`：现有 `chroma` 服务（profile `m4`）镜像 tag 与实际安装 `chromadb` 版本尽量对齐（若改了 tag，保持 `docker compose config --quiet` 通过；不强制 M4a 把 backend 接上 Chroma，M6 全量 Docker 再接线；不要改动 mysql/redis/fixture/backend/n8n 既有语义）。
- CI：M4a 不要求新增 CI job（现有 `lint-type-unit`/`mysql-integration` 会覆盖新单测/MySQL 测试）；若 `uv sync --all-extras` 后 `chromadb` 在 CI Linux 正常即可。记录 `chromadb` 实际版本与 `uv.lock` 变更。
- 文档：`backend/README.md` 新增 M4a 章节（配置变量、EmbeddingProvider、Chroma collection/metadata、语料与重建步骤、迁移 0003、限制）；`docs/design/rag.md`；`docs/handoff/M4a.md`（≤90 行：分支/commit、交付摘要、关键接口、真实测试/探针结果、偏差、未运行/风险、给 M4b 的接口、重点 review 文件）；`README.md`/`AGENTS.md` 小幅同步 M4a 状态（不宣称 M4 完成）。**不改** `docs/mvp-contract.md`、`docs/adr/*`、`docs/design/security-contract.md`、`docs/design/eval-protocol.md`、`eval/gate.yaml`、`eval/scenarios/*`、fixture/既有安全语义、`docs/project-state.md`（主 Agent 合并后维护）。

## 4. 测试与验收

- 新增单元测试（`pytest -m "not mysql"`，全离线、无需 key/外网/MySQL）：
  - Embedding：hash 确定性/相关性/维度；cache 去重/命中/淘汰/换模型隔离；SiliconFlow/DashScope MockTransport 批量切分/乱序 index/重试/错误/缺 key；repr/异常/str 无 key；factory 选择与配置校验。
  - Chunking/corpus：短/长切分、overlap、chunk_id 稳定；语料 schema/数值与 PolicyEngine 一致；superseded 规则；product catalog 无价格/库存/敏感字段。
  - Chroma 真库（`PersistentClient` 在 `tmp_path`，`anonymized_telemetry=False`，不联网）：创建、metadata 记录、入库幂等、查询/citation 排序、active 过滤（v0 永不出现）、模型/维度 mismatch fail-loud、`rebuild=True` 重建成功并更新 metadata、collection 不存在/空 query/top_k 边界错误。
  - Metadata store（SQLite `Base.metadata.create_all`）：写入/幂等替换/list/clear，不触碰审计表；`ingest_collection` 同时写 Chroma+MySQL 元数据一致。
  - 脚本逻辑：rebuild `--force` 与 mismatch 行为、真实 probe 输出无 key 的安全单测（用 fake transport，不实际联网/不读真实 key）。
- MySQL 集成（真实 MySQL 8.4；`pytest -m mysql` 既有测试保持通过）：新增 M4a mysql 测试（如 `tests/backend/test_m4a_mysql.py`）：全新库/已有库 `alembic upgrade head` 到 0003；`RagMetadataStore` 在 MySQL 写入/替换/查询正常；与已有 checkpointer/审计无冲突（不要求跑 RAG 场景）。
- 现有门禁不得回归：
  - `uv run ruff check backend/ fixture/ eval/ tests/` 通过
  - `uv run mypy backend/ fixture/ eval/ tests/` 通过
  - `uv run pytest -m "not mysql" -q` 全绿（含既有 276+ 测试与真实 Chromium browser 测试）
  - 真实 MySQL 8.4 + Redis 7：`TEST_DATABASE_URL=mysql+pymysql://procurepilot:procurepilot@127.0.0.1:3306/procurepilot_test?charset=utf8mb4`、`TEST_FIXTURE_DATABASE_URL=...procurepilot_fixture_eval...`、`TEST_REDIS_URL=redis://127.0.0.1:6379/0`、`EVAL_DATABASE_URL=$env:TEST_DATABASE_URL`；`uv run pytest -m mysql -q` 全绿（测试会删表，勿指向开发库）。
  - CI eval `uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m4a-ci` 仍应 **16/16、gate passed、exit 0**（M4a 不改场景）；本地无真实 key/外网。
  - secret scan（只扫 tracked files，`uv run detect-secrets-hook --baseline .secrets.baseline @(git ls-files)` 或等价）通过；`docker compose -f infra/docker-compose.yml config --quiet` 通过。
  - 真实探针：`uv run python scripts/real_embedding_probe.py` 人工运行，记录安全元数据（provider/model/dimension/延迟/相似度）；若外部 embedding 暂时不可用，fail-loud 记录原因，不伪造成功（可继续交付，handoff 注明）。
- 结束时 compose 可 `down` 保留 volume（不动 n8n）；不得打印/提交 `.env`；不得在提交/日志/handoff 中出现 key/Authorization/Bearer。

## 5. 交付与验收（主 Agent 复核）

- [ ] 仅新增获批依赖 `chromadb`（记录实际版本/许可证/`uv.lock`），无 embedding SDK/其他新依赖。
- [ ] EmbeddingProvider（硅基流动主 / DashScope 备 / hash 测试、批量、缓存、安全错误）与配置完成；测试离线覆盖。
- [ ] 政策语料 v1 + superseded v0、商品静态语料（无价格/库存）、确定性切分、Chroma 入库/检索/引用/citation 完成；v0 默认不可检索。
- [ ] collection metadata 记录 model/dimension/corpus_version；mismatch fail-loud；`rebuild_rag_collections.py` + `docs/design/rag.md` 支持换模型重建。
- [ ] MySQL `documents`/`chunks` 元数据 + 迁移 `0003_rag_metadata` + 测试完成。
- [ ] `real_embedding_probe.py` 人工探针运行并记录安全结果（无 key 泄露）。
- [ ] ruff/mypy/unit/真实 MySQL/CI eval 16/16/secret scan/compose config 全部真实通过；`.env` 未读取/泄露。
- [ ] `docs/handoff/M4a.md` 与 README/AGENTS 更新；未改合同/ADR/既有设计/gate/场景/fixture 安全语义；未推远端/未改 main。
- 最终回复主 Agent ≤ 5 行：分支、commit、handoff 路径、真实测试/探针/eval 结果、偏差/未运行/阻塞、重点 review 文件。不要贴大段代码/日志/密钥。

## 6. 环境提示

- 本地 Docker 已启动，`infra-mysql-1` / `infra-redis-1` 可 healthy；`procurepilot_test` / `procurepilot_fixture_eval` 已创建；n8n 容器在运行，勿动。
- Windows：`$env:UV_LINK_MODE='copy'`；`uv run ...`；Python 3.14，项目声明 >=3.11；Chromium 已安装。
- `.env` 含真实 DeepSeek 与硅基流动 key：只能通过 `Settings`/环境变量加载；**绝不** `Get-Content .env`、打印/粘贴/写入日志/报告/handoff/提交。
- `chromadb` 可能较重；如测试进程退出/遥测/HTTP 兼容有问题，按实际安装版本调整并记录；CI 无外网，unit/MySQL 测试不得触发远端 embedding 或 Chroma 下载。
