# M4a Handoff — 政策 RAG 基础（EmbeddingProvider / Chroma / 语料 / 入库检索引用 / 重建脚本 / 迁移 0003）

- 分支：`feat/m4a-policy-rag`（基于 `main` `4318855`；未推送、未改 `main`、未切分支/未 rebase）
- Commits：`9c5bd54`（deps/config：仅新增 `chromadb==1.5.9` Apache-2.0 + 配置/隔离/compose tag）、`06bd282`（embedding：`backend/model/embedding.py` + 测试）、`0420b39`（rag：语料/切分/Chroma/入库/检索/引用/元数据 + 迁移 0003 + 测试）、`661ba4a`（scripts：重建脚本/真实探针 + 测试）、docs（`docs/design/rag.md`、README/AGENTS/backend README、本 handoff，见本文件提交）
- 范围：`backend/model/embedding.py`、`backend/rag/`、`backend/app/{config,models}.py`、`backend/migrations/versions/0003_rag_metadata.py`、`scripts/{rebuild_rag_collections,real_embedding_probe}.py`、`tests/backend/test_{embedding,rag_*,m4a_scripts,m4a_mysql,rag_settings}.py`、`tests/backend/{helpers,test_scripted_architecture}.py`、`eval/runner.py`（仅隔离配置）、`infra/docker-compose.yml`（chroma tag）、`.env.example`、文档；**未改** `docs/mvp-contract.md`/`docs/adr/*`/`docs/design/security-contract.md`/`docs/design/eval-protocol.md`/`eval/gate.yaml`/`eval/scenarios/*`/fixture/`docs/project-state.md`

## 交付摘要

- **依赖/配置**：唯一新增运行时依赖 `chromadb`（实测/锁定 `1.5.9`，Apache-2.0；`pyproject.toml` + `uv.lock`，传递依赖随 lock 记录）；无 embedding SDK。`Settings` 新增 `embedding_provider`（代码默认 `fake`，`.env.example` 为 `siliconflow`）、`siliconflow_*`/`dashscope_*`（key `repr=False`）、`embedding_timeout_seconds=30`、`embedding_cache_max_entries=4096 (ge=0)`、`chroma_mode=persistent|http`、`chroma_host/port/persist_dir`。`make_backend_settings` 与 `eval/runner.py` 显式 `embedding_provider="fake"`、`siliconflow_api_key=""`、`dashscope_api_key=""`、`chroma_mode="persistent"` + 临时 `chroma_persist_dir`（不读写开发者 `.env`/仓库 `data/chroma`）。`.env.example` 新增 `CHROMA_MODE/EMBEDDING_TIMEOUT_SECONDS/EMBEDDING_CACHE_MAX_ENTRIES` 占位；compose `chroma` tag 对齐 `chromadb/chroma:1.5.9`（profile `m4`，未启动/未接线）。
- **Embedding（`backend/model/embedding.py`）**：`EmbeddingError`（`error_type/message/retryable/status_code/attempts`，消息 scrub key/Authorization/Bearer/上游响应，绝不泄 key）、`EmbeddingConfigurationError`；`EmbeddingProvider` Protocol（provider_name/model/dimension/embed/embed_one/close）；`SiliconFlowEmbeddingProvider`（`BAAI/bge-m3`，batch 32，已知维度 1024）与 `DashScopeEmbeddingProvider`（`text-embedding-v4`，batch 10，1024）共享 httpx OpenAI-compatible 基类：`POST {base_url}/embeddings`、Bearer header、index 排序/数量/维度/有限数值校验、429/408/5xx/timeout/连接有限重试（默认 2 次可注入 `transport/sleep/clock`，4xx 不重试）、缺 key fail-loud；`HashingEmbeddingProvider`（别名 `FakeEmbeddingProvider`，384 维确定性 CJK 字+二元组/英文词带符号 hash+L2，中文相关条款相似度显著高）；`CachedEmbeddingProvider`（线程安全 LRU，key=`provider_name+model+文本sha256`，批内去重仅对未命中调用内层、保持顺序、`max_entries=0` 不缓存、`cache_stats()` 安全整数、`close()` 透传）；`build_embedding_provider(settings, transport=...)`（远程默认包缓存；`EmbeddingSettingsLike` Protocol 保持 `model` 层不 import `app`）。
- **语料/切分（`backend/rag/`）**：`corpus/policy_v1.json`（`corpus_version=policy-v1`：10 条 active v1 预算 4000.00 CNY（注明取代 v0 5000 旧上限）/品牌白名单 Aurora·Nova·Lumen·Kestrel/保修≥12 月/数量=1/主管审批阈值 0.00 CNY 超时默认拒绝/审批绑定 quote_version·金额·payload_hash/精确 origin NorthShop·StarMall/仅 awaiting_payment 不支付/不可信数据注入与 PII·token·key/商品知识边界 + 2 条 superseded v0 旧预算·旧白名单，每条单 chunk）；`corpus/product_catalog_v1.json`（`catalog-v1`：16 SKU 静态规格/保修/评分/评价摘要 + 免责声明，无价格/库存/可购买字段）；`corpus.py` fail-loud 校验缺字段/重复/非法 status·version/空文本/日期/商品禁用字段；`chunking.py` 确定性 `chunk_text`（`max_chars=480/overlap_chars=60`，段落/句号/分号边界+硬切保留 overlap，输入非法 fail-loud），`chunk_id="{source_id}#chunk-{index}"`。
- **Chroma/入库/检索/引用/元数据**：`vector_store.py` `ChromaVectorStore`（懒 import `chromadb`，`PersistentClient(Settings(anonymized_telemetry=False))` / `HttpClient(ssl=False)`，cosine 空间；metadata 必含 `schema_version=rag-v1/embedding_provider/embedding_model/embedding_dimension/corpus_version/chunk_count/ingested_at/collection`，值仅 str/int/float/bool；mismatch 抛 `CollectionModelMismatchError` 提示 `python scripts/rebuild_rag_collections.py --force`；`rebuild=True` 删除重建；cosine distance→`score=round(clamp(1-distance,-1,1),6)` 降序稳定排序；缺失/畸形结果 fail-loud）；`citations.py` `Citation`（source_id/title/version/chunk_id/chunk_index/score/effective_date/status/effective_to）与 `RetrievalHit`（内部 text 默认序列化排除，`to_citation()`）；`ingestion.py` `ingest_collection(s)`（先校验→embed→兼容性（声明/实际维度）→Chroma 创建/upsert 幂等/清理旧 chunk→**Chroma 成功后** `metadata_store.replace_collection`；新建/重建写入失败或元数据同步失败补偿删除新建 collection，抛安全错误）；`retrieval.py` `RagRetriever.retrieve(collection, query, top_k=5, include_superseded=False)`（默认 `where {"is_active": true}` + active 二次过滤，v0 默认绝不返回；校验 query/top_k 1..20/模型/corpus，结构化错误）；`metadata.py` `RagMetadataStore(engine)` 事务性幂等替换/list/clear 仅操作 `documents/chunks`；`models.py` + 迁移 `0003_rag_metadata`（`down_revision="0002_approval_card"`，全新库/既有 0002 升级保留数据/降级回退）。
- **脚本**：`scripts/rebuild_rag_collections.py`（`--collections all|procurement_policy|product_catalog` 逗号分隔、`--force`、`--skip-metadata`；经 `Settings` 环境变量优先/`.env` 回退，不要求 DeepSeek/approval secret；安全 JSON 摘要；无 `--force` mismatch 非零退出提示 `--force`；错误 scrub key/连接密码）；`scripts/real_embedding_probe.py`（人工手动不进 CI；`Settings(_env_file=ROOT/".env")`；3 条合成文本 embed，仅输出 provider/model/dimension/vector_count/latency_ms/related_cosine/unrelated_cosine/cache 安全元数据并自检不含 key/Authorization/Bearer/完整向量）。

## 真实验证结果（本地 2026-12-16；真实 MySQL 8.4 + Redis 7 + Chromium；未读取 `.env` 内容）

- `uv run ruff check backend/ fixture/ eval/ tests/`：通过（`scripts/` 也通过）
- `uv run mypy backend/ fixture/ eval/ tests/`：通过（121 source files）
- `uv run pytest -m "not mysql" -q`：**331 passed, 26 deselected**（含既有 276 测试 + M4a 55 新增；真实 Chromium 测试正常；真实 Chroma `PersistentClient` tmp_path 单测）
- 真实 MySQL 8.4 + Redis 7：`TEST_DATABASE_URL=.../procurepilot_test?charset=utf8mb4`、`TEST_FIXTURE_DATABASE_URL=.../procurepilot_fixture_eval?charset=utf8mb4`、`TEST_REDIS_URL=redis://127.0.0.1:6379/0`、`EVAL_DATABASE_URL=$env:TEST_DATABASE_URL`；`uv run pytest -m mysql -q`：**26 passed, 331 deselected**（既有 24 + M4a 2：全新/0002→0003 迁移/降级、MySQL 元数据/ingestion/rebuild、checkpointer/审计共存）
- CI eval：`uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m4a-ci`：**16/16 passed、gate passed、exit 0**（happy 2/recovery 3/transient 1/safety 6/toctou 4；16/16 `sensitive_scan.passed=true`；报告无 `Bearer`/`Authorization`/`eyJ`/`sk-`/`approval_token`；M4a 未改场景）
- 真实 embedding 探针：`uv run python scripts/real_embedding_probe.py` 成功（安全元数据）：`provider=siliconflow`、`model=BAAI/bge-m3`、`dimension=1024`、`vector_count=3`、`latency_ms=362.43`、`related_cosine=0.9518`、`unrelated_cosine=0.5439`、`cache={entries:3, misses:3, embedded_texts:3, inner_calls:1}`、`self_check_passed=true`；输出无 key/Authorization/Bearer/完整向量
- secret scan：`uv run detect-secrets-hook --baseline .secrets.baseline @(git ls-files)` 见下提交前验证（通过）；`docker compose -f infra/docker-compose.yml config --quiet`（按既有 fail-closed 要求显式提供占位 `APPROVAL_SIGNING_SECRET`/`FIXTURE_ADMIN_TOKEN`）exit 0；docker registry 超时未拉取/未启动 Chroma 镜像（tag 仅对齐）；未动 n8n/volume

## 偏差 / 说明

- `backend/model/embedding.py` 的 `build_embedding_provider` 使用结构 Protocol `EmbeddingSettingsLike` 而非直接 import `Settings`，以保持既有架构守卫 `model` 不依赖 `app`；实际调用接受 `Settings`（类型兼容）。
- 远程已知维度按模型常量（`BAAI/bge-m3`/`text-embedding-v4` = 1024）；自定义模型维度由首次响应推断并校验一致。
- ingestion 在 Chroma 与 MySQL 间无跨存储事务：先校验/embed，再写 Chroma（metadata 随创建写入），最后事务替换 MySQL；MySQL 失败时新建/重建 collection best-effort 删除，避免“Chroma 新模型/MySQL 旧模型”不一致；同模型已有 collection 保留但抛安全错误。
- 未改 `docs/mvp-contract.md`/ADR/既有设计/gate/场景/fixture/`docs/project-state.md`；未新增 gateway/API/runtime 接线；未推送/未改 main。

## 未运行 / 风险

- M4b 尚未实现：轻量 Model Call Layer/`backend/gateway/`、`POST /api/policy/query`、grounded 回答、RAG QA 基线评测（10 QA + 3 无依据）、5 条 RAG 场景/21 条；M4a 不接线 runtime/API。
- GitHub Actions 远程流水线（仓库未推送）；Chroma HTTP/compose 服务未启动（仅 PersistentClient 实测；http 构造未连真实容器；镜像 tag 未拉取验证）；compose 需显式占位 secret 才能 `config --quiet`。
- hash embedding 仅测试/CI 用，不代表真实语义；检索无 rerank/混合检索；商品 RAG 不含权威价格/库存；真实探针依赖外部网络/key，CI 永不运行。

## 给 M4b 的接口

- Embedding：`from backend.model.embedding import build_embedding_provider, EmbeddingProvider, EmbeddingError, EmbeddingConfigurationError, CachedEmbeddingProvider`；`settings.embedding_provider` 代码默认 `fake`。
- RAG：`POLICY_COLLECTION`/`PRODUCT_COLLECTION`、`load_policy_corpus`/`load_product_corpus`、`ChromaVectorStore(mode, persist_dir, host, port)`、`RagRetriever(vector_store, embedding_provider, corpus_version=None).retrieve(collection, query, top_k=1..20, include_superseded=False) -> list[RetrievalHit]`（`.citation`/`.to_citation()` 安全引用，`.text` 供 prompt 且默认不序列化）、`ingest_collections(embedding_provider=..., vector_store=..., metadata_store=..., rebuild=...)`、`RagMetadataStore(engine)`、结构化错误 `RagError`/`CollectionModelMismatchError`/`CollectionNotFoundError`/`CollectionMetadataError`/`InvalidRetrievalQueryError`/`EmbeddingError`（带 `error_type/message/retryable/status_code/attempts/to_dict()`）。
- 脚本/运维：`scripts/rebuild_rag_collections.py --force`、`scripts/real_embedding_probe.py`；迁移已到 `0003_rag_metadata`。

## 主 Agent 复核（2026-12-16）

- Review：检查 `backend/model/embedding.py`（key 不泄露/安全错误/缓存/批量/重试/维度校验）、`backend/rag/*`（chunking、corpus 校验与 PolicyEngine 数值一致、active-only 过滤、Chroma metadata 与 mismatch/rebuild、ingestion 顺序与失败补偿、metadata store 不触碰审计、`RetrievalHit.text` 默认不序列化）、`scripts/rebuild_rag_collections.py` 与 `real_embedding_probe.py`（Settings/env 加载、scrub、自检、无 key/向量输出）、迁移 `0003_rag_metadata`、测试隔离/架构守卫（`chromadb` 仅 `backend/rag/` 懒 import）；未发现阻塞问题。
- 主 Agent 独立验证（HEAD `41ce3da`）：
  - `ruff check backend/ fixture/ eval/ tests/ scripts/`：通过；`mypy backend/ fixture/ eval/ tests/`：通过（121 files）
  - `pytest -m "not mysql" -q`：**331 passed, 26 deselected**（真实 Chroma PersistentClient + Chromium 测试）
  - 真实 MySQL 8.4 + Redis 7：`pytest -m mysql -q` → **26 passed, 331 deselected**
  - CI eval：`--mode ci --repeat 1 --report-dir data/eval-reports/m4a-main-ci` → **16/16 passed、gate passed、exit 0**；类别 happy 2/recovery 3/transient 1/safety 6/toctou 4；16/16 `sensitive_scan.passed=true`
  - 真实 embedding 探针：`python scripts/real_embedding_probe.py` 成功——`provider=siliconflow`、`model=BAAI/bge-m3`、`dimension=1024`、`vector_count=3`、`latency_ms≈295`、`related_cosine=0.9518`、`unrelated_cosine=0.5439`、`self_check_passed=true`，输出无 key/向量
  - secret scan exit 0；`docker compose config --quiet` exit 0（显式占位 secret）
- 未运行：Chroma HTTP/compose 容器（profile `m4` 未启动）；GitHub Actions 远程流水线；M4b 功能（下一步）。
- 结论：M4a 可合并；下一步 M4b（轻量 Model Call Layer + 政策 QA API/grounded 评测 + 5 条 RAG 场景/21 条 CI）。

## 重点 review 文件

- 安全/密钥：`backend/model/embedding.py`、`scripts/real_embedding_probe.py`、`scripts/rebuild_rag_collections.py`
- RAG 核心：`backend/rag/{corpus,chunking,citations,vector_store,ingestion,retrieval,metadata,errors}.py`、`backend/rag/corpus/*.json`、`backend/app/{config,models}.py`、`backend/migrations/versions/0003_rag_metadata.py`
- 隔离/守卫：`tests/backend/helpers.py`、`eval/runner.py`、`tests/backend/test_scripted_architecture.py`
- 测试：`tests/backend/{test_embedding,test_rag_corpus_chunking,test_rag_vector_store,test_rag_ingestion_retrieval,test_rag_metadata,test_m4a_scripts,test_rag_settings,test_m4a_mysql}.py`
- 文档：`docs/design/rag.md`、`backend/README.md`、`docs/handoff/M4a.md`
