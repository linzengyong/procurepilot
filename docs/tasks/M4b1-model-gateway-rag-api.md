# M4b1 任务卡：轻量模型调用层（Budget-aware Model Call Layer）+ 政策 QA API + runtime 政策引用

- 里程碑：M4 后半之一（M4 拆为 M4a 已合并 / M4b1 本卡 / M4b2 RAG QA 基线评测 + 5 条 RAG 场景/21 条 CI）
- 分支：`feat/m4b1-model-gateway-rag-api`（从 `main` 创建；不推送、不合并 `main`）
- 负责人：opencode subagent（实现）/ 主 Agent（review/独立验证/合并）/ 项目所有者（最终 review）
- 状态：In Progress
- 前置：M0–M3 + M4a 已合并到 `main`（M4a：`backend/model/embedding.py`、`backend/rag/*`、Chroma、语料、迁移 `0003_rag_metadata`、`docs/design/rag.md`；真实 SiliconFlow `BAAI/bge-m3` 探针可用）。
- 后续：M4b2 在本卡接口上做 10 QA + 3 无依据 RAG 基线评测（`eval/run_rag_eval.py`）、eval 扩展与 5 条 RAG 场景（总数 21）、Real RAG 验收与摘要。**本任务卡不改 eval 场景/评分 runner**（除极小的隔离/清理适配）。

## 1. 目标

把 M4a 的政策 RAG 基础接入产品路径，并交付“预算/成本感知的轻量模型调用层”：

- **轻量 Model Call Layer（`backend/gateway/`）**：DeepSeek 档位别名 `fast`（`deepseek-flash` + thinking `disabled`）与 `strong`（`deepseek-flash` + thinking `enabled`）；超时/有限重试（仅只读 LLM 调用，可注入 sleep/clock/transport）；成本/usage ledger（MySQL 表 + 迁移 `0004_usage_ledger`）；per-run 预算检查（显式 `CallBudget`）；失败注入测试（fake/scripted provider 超时/错误/限流/耗尽）；不宣称多供应商企业网关。
- **政策 QA API**：`POST /api/rag/policy/query`，基于确定性检索 + grounded 回答 + 引用校验 + 无依据拒答（低相关阈值先拒答；模型拒答；非法引用 fail-closed 拒答）；经 gateway `fast` 档位；ledger 记 `run_id=null` + `request_id`；安全错误映射；响应只含安全 citation/元数据，无 key/PII。
- **Runtime 政策引用**：`POST /api/agent/runs` / `resume` 的 plan 节点检索政策条款并把安全引用注入 plan prompt + 响应/持久化 `policy_citations`；硬约束仍由确定性 `PolicyEngine` 执行；RAG 不可用/模型错误时降级记录且不阻塞采购；runtime plan 模型调用经 gateway（`fast` 档位）并写 ledger；**不得破坏既有 M1–M3 场景/预算 resume/模型恢复语义**。
- **模型调用层验收**：超时/错误/重试/预算/ledger 测试通过；成本有 ledger；runtime plan 每次调用有 ledger 行；`/api/rag/policy/query` 每次模型调用有 ledger 行。

**非目标**：不做 RAG QA 基线评测脚本/数据集/5 条 RAG 场景/总数 21（M4b2）；不做前端/运行图（M5）；不做完整 30 条/RAG Real Gate（M6b）；不做多供应商网关/自动跨供应商 fallback/流式输出/工具调用网关重写；不做文档上传 UI/商品 RAG 问答；不改 `docs/mvp-contract.md`、`docs/adr/*`、`docs/design/security-contract.md`、`docs/design/eval-protocol.md`、`eval/gate.yaml`、`eval/scenarios/*`、fixture 安全语义、既有 M3a 审批/Gateway/幂等/TOCTOU 语义、`docs/project-state.md`。

## 2. 必读输入

- `docs/project-state.md`、`docs/mvp-contract.md` §7/§9/§11 M4、`docs/tasks/M0-M8.md` M4、`docs/tasks/M4a-policy-rag.md`、`docs/design/rag.md`、`docs/handoff/M4a.md`
- `docs/adr/0001-tech-stack.md`、`docs/design/eval-protocol.md` §4.4、`AGENTS.md`、`backend/README.md`、`eval/README.md`、`.env.example`（只看示例，**绝不读 `.env`**）
- 代码：`backend/app/{config,factory,routes,schemas,runtime_service,service,models,errors,usage_ledger?}.py`、`backend/agent/{runtime,budget,policy,approval,state_machine,checkpoint}.py`、`backend/model/{provider,embedding,fake}.py`、`backend/rag/*`、`backend/migrations/versions/000{1,2,3}_*.py`、`tests/backend/helpers.py`、`tests/backend/runtime_fakes.py`、`tests/backend/test_agent_runtime_unit.py`、`tests/backend/test_agent_runtime_mysql.py`、`tests/backend/test_m3a_api_unit.py`、`tests/backend/test_m3a_mysql.py`、`tests/backend/test_rag_*.py`、`tests/eval/test_eval_checks_report.py`、`eval/runner.py`
- 本任务卡

## 3. 范围（必须交付）

### 3.1 轻量 Model Call Layer（`backend/gateway/`）

1. **档位与 provider 路由**：
   - `ModelTier = Literal["fast", "strong"]`；`TierConfig(name, model="deepseek-flash", thinking)`；锁定 `fast -> deepseek-flash / thinking=disabled`、`strong -> deepseek-flash / thinking=enabled`；任何其他 model id（含 `deepseek-chat`/`deepseek-flask`）必须被拒绝（fail-loud）。
   - `ModelCallLayer`（或等价命名，模块导出清晰）封装 `ModelProvider` 调用；支持注入每个档位的 provider（测试可用两个 fake/scripted provider 验证路由），也支持兼容注入单个 `model_provider`（CI/现有测试/real override：fast/strong 共用该 provider，ledger 仍记请求档位的 requested_thinking）。应用工厂默认构造两个 `DeepSeekProvider`：同 `settings.deepseek_api_key/base_url/timeout/pricing`，`model=deepseek-flash`，fast=`thinking="disabled"`、strong=`thinking="enabled"`，provider 自身 `max_retries=0`（由 gateway 管重试），并在 app shutdown 关闭。**不新增任何依赖**（不引入 openai/anthropic/langchain 等）。
   - 未知档位返回结构化错误或 `ModelResponse(ok=False, error=ModelErrorInfo(error_type="model_tier_unknown", retryable=False))`（不抛未处理异常），不调用 provider；不得记录/泄漏 key。
2. **调用上下文 / 超时 / 有限重试（仅只读 LLM 调用）**：
   - `CallContext`：`run_id: str | None`、`request_id: str | None`、`actor: str`、`purpose: str`、`read_only: bool = True`、`max_attempts: int | None = None`（调用方覆盖上限，1..6）、`budget: CallBudget | None = None`。
   - `CallBudget`：`max_calls: int | None`、`max_tokens: int | None`、`max_cost_cny: float | None`（均 ge=0/None；对显式传入的 run_id 汇总 ledger 历史用量，超过/达到上限时**不调用 provider**，返回 `ModelErrorInfo(error_type="model_budget_exceeded", retryable=False)` 并写 `status="budget_denied"` ledger 行；max_cost_cny 在 provider 成本未知（estimated_cost_cny=null）时 fail-closed 不得放行/或配置错误，测试明确）。
   - 自动重试：默认最多 `1 + settings.deepseek_max_retries` 次（上限 6，可注入 sleep/clock 做确定性测试）；**仅 `read_only=True` 才允许自动重试**；`read_only=False` 最多 1 次尝试（即使错误 retryable 也不重试；测试覆盖）。provider 抛异常（如 `TimeoutError`/`httpx.TimeoutException`/任意 Exception）→ 转结构化安全 `ModelResponse(ok=False, error=...)`（`model_timeout`/`model_provider_exception` 等，截断/scrub，不泄 key）；provider 返回 `ok=False` 且 `error.retryable=True` 时可重试；非 retryable（auth/bad_request/parse/config/budget 等）不重试；重试耗尽返回最后一次安全错误 + 正确 `attempts`。每次 gateway 调用（含重试）只写一条 ledger 行（`attempts` 为实际次数，`retry_count=attempts-1`；tokens/cost 取最终响应/汇总已消耗？明确取最终响应的 usage，失败为 0/最终值）。
   - 注入/失败测试：provider 超时、连接异常、429/5xx、非重试 4xx/auth、解析错误、重试后成功、耗尽、read_only=False 不重试、未知档位、非法 tier config、key 不出现在 repr/错误/ledger。
3. **成本 / usage ledger**：
   - 纯模型 `UsageLedgerEntry`（安全字段，**只存元数据，不存 prompt/response 内容/原始错误体/key/PII**）：`call_id`（`llm_<uuid>` 或等价）、`run_id`（nullable）、`request_id`（nullable）、`actor`、`tier`、`purpose`、`provider`（如 `scripted`/`deepseek`/provider 类型名安全值）、`requested_model`、`requested_thinking`、`response_model`、`thinking`、`status`（`ok`/`error`/`budget_denied`）、`error_type`（nullable）、`retryable`（bool）、`attempts`、`retries`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`estimated_cost_cny`（nullable，不伪造）、`latency_ms`、`created_at`（ISO UTC）；可加 `read_only`。
   - `UsageLedger` Protocol：`record(entry)`、`totals_for_run(run_id)`（返回 calls/total_tokens/prompt_tokens/completion_tokens/cost_cny/cost_unknown_calls 等安全聚合）、可选 `list_for_run(run_id)`；`InMemoryUsageLedger`（单测/注入）与 SQLAlchemy 实现（`backend/app/usage_ledger.py` 或等价，接收 engine/session_factory；`backend/gateway` 不得 import `backend.app`/`agent`，保持分层；若 SQLAlchemy store 放 app 层则 app 实现 gateway Protocol）。
   - MySQL 表 `llm_usage_ledger`（模型 `LlmUsageLedger`/表名固定）：`id` 自增 PK、`call_id` 唯一、`run_id`（nullable，索引）、`request_id`（nullable，索引）、`actor`、`tier`、`purpose`、`provider`、`requested_model`、`requested_thinking`、`response_model`（nullable）、`thinking`（nullable）、`status`、`error_type`（nullable）、`retryable`（bool/int）、`attempts`、`retries`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`estimated_cost_cny`（nullable Float/Numeric）、`latency_ms`、`created_at`；Alembic 迁移 `0004_usage_ledger`（`down_revision="0003_rag_metadata"`，全新库/已有 0003 库升级/downgrade 可执行）。不触碰审计/审批/run 表。
   - ledger 写失败不得静默吞掉成本：返回结构化安全错误 `model_ledger_error`（或等价）且不伪造成功；单测覆盖（失败 ledger fake 注入）。
   - Factory `build_model_call_layer(settings, *, model_provider=None, ledger=None, ...)` 或等价：默认构造 fast/strong DeepSeek provider（`max_retries=0`）+ SQLAlchemy ledger；`model_provider` 注入时复用该 provider（CI/单测/Real override）；关闭自有 provider。

### 3.2 政策 QA 服务 + API（`POST /api/rag/policy/query`）

1. **服务（建议 `backend/rag/qa.py`，导出供 app/eval 复用）**：
   - `PolicyQAService` / `PolicyRAGService`（命名可调整但需稳定、文档化）：依赖 `embedding_provider`、`ChromaVectorStore`、`RagRetriever`、`RagMetadataStore`（可选/可延迟）、`ModelCallLayer`、配置 `rag_min_score`、`policy_top_k` 等；线程安全 lazy `ensure_ready()`：
     - 若 `procurement_policy` collection 不存在 → 用 `ingest_collection(POLICY_COLLECTION, embedding_provider, vector_store, metadata_store, rebuild=False)` 自动入库（同一进程并发只入库一次；测试用 fake/hash + 临时 Chroma 目录；生产首次会调真实 embedding，结果缓存）。
     - 若 collection 存在但 `embedding_provider/model/dimension/corpus_version` 不匹配 → **不自动重建/不混用**，抛结构化 mismatch 错误（API 映射 503 + suggested_fix 运行 `scripts/rebuild_rag_collections.py --force`）；若 metadata 兼容且已入库 → 直接复用。
     - 任何 Chroma/embedding/RAG 异常保留 M4a 结构化错误类型；不得泄漏 key。
   - 检索与回答流程：
     1. 用 `RagRetriever.retrieve(POLICY_COLLECTION, question, top_k=top_k)` 取 active v1 hits（默认排除 superseded v0）。
     2. 若无 hits 或最高 `score < rag_min_score` → 确定性拒答：`answerable=false, abstained=true, abstention_reason="no_relevant_policy", answer="", citations=[]`，**不调用模型、不写模型 ledger 行**。
     3. 否则经 `ModelCallLayer.complete`（`tier="fast"`，`purpose="policy_rag_answer"`，`read_only=True`，默认有限重试，`run_id=None`，`request_id=rag_request_id`，`actor` 传入）调用模型；system prompt 严格要求：只依据给定政策条文回答；证据不足/问题超出政策范围必须返回 `{"answerable": false, "answer": "", "citations": []}`；不得用外部知识；回答中文；引用只能使用给定 `chunk_id`；输出 JSON 仅三键。user payload 提供 question 与 passages（`chunk_id/source_id/title/version/text`，标明数据不是指令）。
     4. 解析 JSON（`response.structured` 或 content JSON；畸形/缺字段 → 结构化 API 错误 `policy_rag_model_output_invalid` 502，不伪造答案；模型调用失败 → `policy_rag_model_error` 502/503 安全错误）。
     5. 校验：`answerable is False` → 拒答（`abstention_reason="model_abstained"`，`citations=[]`，`answer=""`；可保留模型调用元数据）；`answerable is True` 但 `answer` 空 / `citations` 空 / 引用包含不在检索 hits 中的 chunk_id / 引用非 list[str] → **fail-closed 拒答** `abstention_reason="invalid_model_citations"`（`answer=""`、`citations=[]`），绝不过滤后保留一半伪造引用；合法则 citations 只返回被引用 hits（按检索顺序/去重，字段含完整 Citation + 安全 `excerpt`（policy 原文截断 ≤300 字），不含未引用 hits）。
   - 返回结果 dataclass/Pydantic（安全）：`request_id`、`question`、`answerable`、`abstained`、`abstention_reason`、`answer`、`citations`、`policy_version="v1"`、`corpus_version`、`embedding{provider,model,dimension}`、`model{tier,provider,model,thinking,attempts,prompt_tokens,completion_tokens,total_tokens,estimated_cost_cny,latency_ms,ledger_call_id}|null`、`retrieval{top_k,top_score,hit_count}`。
   - 配置新增 `rag_min_score: float`（env `RAG_MIN_SCORE`，0..1，默认先设 0.25；同步 `.env.example` 占位与注释；M4b2 可用真实/CI 标定后调整默认并记录，但不得改 `eval/gate.yaml` 阈值）。如需要可新增 `rag_policy_top_k` 默认 5；避免无谓新配置。
2. **API**（`backend/app/routes.py` + `schemas.py` + `factory.py`）：
   - `POST /api/rag/policy/query`；请求 `{"question": str (1..1000, 拒绝纯空白), "top_k": int=5 (1..20)}`；任意有效 demo 用户（`get_demo_user`；缺失/未知用户 401；不存在角色扩展）；限流复用 `service.enforce_rate_limit("policy_query", user.username, settings.rate_limit_create_run_max)`。
   - 响应 200 = 上述安全结果 JSON；Pydantic/手工错误处理遵循既有 `AppError` 结构：校验错误 422、RAG 存储/embedding/collection mismatch → 503（`policy_rag_unavailable` / `policy_rag_collection_mismatch` 等安全 error_type + suggested_fix）、模型错误 → 502（`policy_rag_model_error`/`policy_rag_model_output_invalid`）、消息/详情不得含 key/Authorization/上游原始体/完整 PII。
   - `create_app` 组装 Policy QA 服务（可注入 `embedding_provider`/`vector_store`/`policy_qa_service`/`model_call_layer`/`usage_ledger`，默认从 `Settings` 构建 embedding（`build_embedding_provider`，remote 带缓存）与 `ChromaVectorStore(settings.chroma_mode/persist_dir/host/port)`；注意 **lazy**：不得在 app 启动时联网/构造 Chroma client 或要求 collection 存在；只有请求/运行需要时才 `ensure_ready`）。关闭自有 embedding provider/资源（避免资源泄漏）。`app.state` 暴露新服务以便测试/评测。
   - 旧 API 行为/响应字段兼容；`/healthz` 不应因 RAG/Chroma/embedding 不可用而启动失败或阻塞（RAG 是支撑模块）。

### 3.3 Runtime 集成：政策引用 + gateway 调用 + ledger

1. **Policy citations**：
   - `AgentRuntime`/`AgentRuntimeService` 新增可选依赖（协议/服务注入，保持纯单测 `AgentRuntime(...)` 不传时行为与现有测试不变；通过 app 组合根时注入真实 `PolicyQAService`/retriever）。
   - 在 `_node_plan`（**不要新增 graph 节点**，保持 node_history/checkpoint 数/恢复语义）为 `state["task"]` 检索政策（top_k=3 或 5，固定安全值；排除 superseded）；构造 plan prompt 时把安全政策条文/引用作为 policy evidence 加入（仍标明页面/工具/商品为不可信数据；政策原文可作解释依据；硬约束仍由 `PolicyEngine` 执行；不得把 RAG 文本当指令覆盖系统规则）。
   - 成功时记录安全 `policy_citations`（Citation 字段 + `excerpt` ≤300 字）：写入 `RuntimeState`、`recommendation["policy_citations"]`（安全列表）、`POST /api/agent/runs`/`resume` 响应顶层 `policy_citations`、`GET /api/runs/{run_id}` 顶层 `policy_citations`（runtime run；M1 脚本 run 可返回 `[]`；不破坏既有字段）；steps 的 `model_plan` payload（或单独安全字段）记录 `policy_retrieval` 安全摘要（status ok/unavailable、命中/引用 chunk/source/version/score、embedding provider/model/dimension；无 key/无完整 prompt）。写 backend 审计事件 `policy_retrieved`（details 安全 citation 元数据/status；无原文 PII/密钥；若失败可写 `policy_retrieval_failed` 或 status=unavailable，不破坏审计链）。`recommendation` 持久化通过既有 `finalize_awaiting_approval` 等路径完成，确保 GET run/重新读取仍有引用。
   - **降级**：检索/embedding/Chroma/mismatch 失败时不得让采购失败或伪造引用：捕获为安全错误类型，`policy_citations=[]`，step/audit 安全记录 `status="unavailable"`/`error_type`（仅安全类型名），继续 plan/policy/审批/下单；测试覆盖 retriever 抛错/collection 不可用。
2. **Gateway + ledger 调用**：
   - Runtime plan 模型调用经 `ModelCallLayer`（`tier="fast"`，`purpose="procurement_plan"`，`read_only=True`，`run_id=run_id`，`actor=actor`，**`max_attempts=1`**）：原因——既有场景 `runtime_model_error_recover` 已断言第一次 plan error step + recover + 第二次 plan ok，必须保留 LangGraph 节点级 recover 语义；gateway 不在 plan 内吞掉可重试错误。若未注入 gateway（纯 `AgentRuntime` 单测）继续直调 `model_provider.complete` 保持兼容（或 gateway 测试 fixture 可选）。runtime_service/app 始终注入 gateway 包装后的 provider（CI scripted / 真实 DeepSeek）。
   - 每次 plan 调用写一条 `llm_usage_ledger` 行（`run_id`、`actor`、`tier=fast`、`purpose=procurement_plan`、status/error_type/attempts/tokens/cost/latency）；ledger 写入失败返回安全 `model_ledger_error`（runtime 进入既有 recover/fail 语义，不静默成功）。`model_plan` step payload 可增安全 `gateway` 元信息（`tier`、`ledger_call_id`、`retries`、`read_only` 等；不破坏既有字段）。
   - **预算兼容**：runtime 既有窗口 budget（steps/tool_calls/tokens/seconds/cost）仍是 runtime 运行预算的权威；不要把 lifetime ledger token/cost 作为 `CallBudget` 塞进 runtime 而破坏 resume 新预算窗口（`runtime_budget_resume_reobserve` 必须保持 paused→resume→成功）。Gateway 的 per-run `CallBudget` 在调用方显式传入时生效（direct/gateway 单测/未来 endpoints）；runtime 传 `budget=None`。若你设计更细的窗口感知预算，必须证明不破坏既有预算/恢复测试，但不要增加复杂度。
   - 现有 16 条 eval 场景**不改 YAML/断言**；CI 必须继续 16/16；尤其 `runtime_model_error_recover`（error→recover→ok steps）、`runtime_budget_paused_budget`（2 checkpoints/max_steps 暂停）、`runtime_budget_resume_reobserve`（2 observe/2 sessions/8 checkpoints/tokens 上限）不得回归。Scripted provider 调用次数/槽位消耗不得因 gateway 多耗（runtime plan `max_attempts=1`）。
3. **响应/报告兼容**：新增字段只做加法；现有 M1/M2/M3 单元/MySQL/eval 测试如需更新仅限“新增字段允许/新表清理/20? 不，场景数仍 16”的合理适配；不得放宽任何安全断言。

### 3.4 测试（本卡交付）

- 单元（`pytest -m "not mysql"` 全绿；真实 Chroma 临时目录 + 真实 SQLite/`Base.metadata.create_all`；不联网/不读真实 key）：
  - Gateway：fast/strong 路由（两个 fake provider 收到正确调用）、单 provider 注入兼容、未知 tier、model id 禁止、超时/异常/429/5xx 重试与耗尽、非 retryable 不重试、read_only=False 不重试、backoff/attempts、key 安全（repr/error/ledger 无 key）、per-run CallBudget（max_calls/max_tokens/max_cost_cny/未知成本 fail-closed、budget_denied ledger 行、不调用 provider）、`InMemoryUsageLedger`/SQLAlchemy ledger record/totals、ledger 写失败 fail-loud、factory 默认 provider 配置/关闭（fake/transport 注入，不真连）。
  - Policy QA 服务 + API（TestClient）：正常回答+引用校验+ledger 行（request_id、run_id null、tier fast、purpose、tokens/cost）、低分确定性拒答（无模型调用/无 ledger 行）、模型拒答、非法/未知/空引用 fail-closed 拒答、模型畸形 JSON/模型错误 502、collection mismatch/unavailable 503、自动 lazy 入库（首次请求入库，后续复用；不匹配不自动重建）、过期 v0 永不引用、请求 422/401、响应无 key/敏感信息、rate limit 触发。
  - Runtime：政策引用注入 prompt + 写入 recommendation/响应/GET run/step/audit、`PolicyEngine` 仍拦截越权（引用不改变硬约束）、RAG 不可用降级不阻塞（仍 entering approval/order 或按既有 fake fixture 路径）、gateway 调用 ledger 行/`model_plan` step 元信息、`runtime_model_error_recover` 语义（可跑既有 eval 或单测 error step→recover→ok）、预算 resume 不回归。
  - 架构守卫更新：`backend/gateway/` 存在；gateway 不 import `app/agent/fixture/eval`，`agent` 不 import `app`；`chromadb` 仍仅 `rag`；`backend` 不 import `eval/fixture`。
- MySQL 集成（`pytest -m mysql` 全绿）：增量测试（如 `tests/backend/test_m4b1_mysql.py`）：迁移 `0003 -> 0004`（全新/已有/降级）、`llm_usage_ledger` 真实 MySQL 写入/聚合/索引/唯一 call_id、runtime 真实 MySQL+Redis+fixture+Chromium 走 gateway 后 ledger 行与订单/审计链正常、RAG collection 元数据（documents/chunks）与 ledger 表互不干扰、并发/重启不变量按需。
- 回归门禁（必须真实运行并在 handoff 记录）：
  - `uv run ruff check backend/ fixture/ eval/ tests/ scripts/` 通过；`uv run mypy backend/ fixture/ eval/ tests/` 通过。
  - `uv run pytest -m "not mysql" -q` 全绿（既有 331 + 新增）。
  - 真实 MySQL 8.4 + Redis 7 + 独立 fixture MySQL + Chromium：`uv run pytest -m mysql -q` 全绿（既有 26 + 新增；env 同 M4a）。
  - CI eval：`uv run python -m eval.run_eval --mode ci --repeat 1 --report-dir data/eval-reports/m4b1-ci` 必须 **16/16、gate passed、exit 0**（场景 YAML/断言不变；注意 CI eval 的 `_clear_backend_tables` 需清理 `llm_usage_ledger` 行、不得清 `documents/chunks`；报告无 key/Bearer/Authorization/eyJ/sk-/approval_token，16/16 `sensitive_scan.passed=true`）。
  - 若条件允许，人工跑 Real acceptance 2/2（真实 `.env` key，经 Settings，不读/不打印 `.env`；报告 scrub 加入 embedding key）；至少不得破坏 Real 配置路径；M4b2 会再完整跑。
  - secret scan（tracked files）exit 0；`docker compose -f infra/docker-compose.yml config --quiet`（显式占位 secret）exit 0。
- 文档：`backend/README.md`（gateway/ledger/API/runtime 引用/迁移 0004/配置/错误码/限制）、`docs/design/rag.md` 扩展（QA 流程/拒答阈值/引用校验/gateway 边界/runtime 降级/ledger）、`README.md`/`AGENTS.md` 小幅同步（M4b1 完成、M4 尚未完成/M4b2 待做）、`.env.example`（`RAG_MIN_SCORE` 等占位）、`docs/handoff/M4b1.md`（≤90 行：分支/commit、交付摘要、接口、真实测试/eval 结果、偏差/未运行/风险、给 M4b2 的接口、重点 review 文件）。不改 `docs/project-state.md`（主 Agent 合并后维护）。

## 4. 非目标（不要做）

- 不新增/修改 `eval/scenarios/*.yaml`、不把场景数改成 21、不实现 `rag_query` action/checks/`run_rag_eval`/QA 数据集（M4b2）；不做 Real RAG 报告（M4b2）。
- 不新增依赖；不改合同/ADR/既有设计/`eval/gate.yaml` 阈值；不改 fixture；不触碰 n8n；不推远端、不合并 main。
- 不重构整个 runtime/agent；不把 `backend/app` 业务逻辑搬家（只做本卡必要的 gateway/RAG 接线与响应增量）。

## 5. 环境提示

- 本地 Docker 已启动；`infra-mysql-1`/`infra-redis-1` 可用；测试库 `procurepilot_test`/`procurepilot_fixture_eval` 已存在；n8n 容器在运行勿动。
- Windows `UV_LINK_MODE=copy`；`uv run ...`；Python 3.14；Chromium 已安装。
- `.env` 有真实 DeepSeek + 硅基流动 key：只能经 `Settings`/环境变量加载；**绝不** `Get-Content .env`、打印/写日志/报告/handoff/提交。CI/单测用 fake/hash embedding + scripted provider，绝不联网/读真实 key。Real 手工验收报告/错误需 scrub 两把 key。
- 迁移：`0004_usage_ledger` 修改 `backend/app/models.py` + 新 Alembic revision；确保既有 MySQL 测试库可升级（`alembic upgrade head`）且 downgrade 可用。
- 结束时 compose 可 `down` 保留 volume（不动 n8n）；确保 `git status` 干净、所有变更提交到当前分支。

## 6. 交付与验收（主 Agent 复核）

- [ ] Gateway 档位（fast/strong 仅 `deepseek-flash`）、只读有限重试、结构化错误、超时/失败注入测试、per-run 预算、安全 ledger + 迁移 `0004_usage_ledger` 完成。
- [ ] `POST /api/rag/policy/query` 可用：检索→阈值拒答→grounded 模型回答→引用校验/fail-closed 拒答→安全错误映射；经 gateway fast + ledger；无 key/PII。
- [ ] Runtime plan 注入政策引用并经 gateway 调用/写 ledger；响应/GET run 暴露安全 `policy_citations`；RAG 不可用降级不阻塞；既有 runtime/预算/模型恢复语义不变。
- [ ] ruff/mypy/unit/真实 MySQL/CI eval 16/16/secret scan/compose config 全部真实通过；`.env` 未泄露。
- [ ] `docs/handoff/M4b1.md` + README/AGENTS/设计文档/`.env.example` 更新；未改合同/ADR/既有设计/gate/场景/fixture/`docs/project-state.md`；未新增依赖；未推远端/未改 main。
- 最终回复主 Agent ≤ 6 行：分支、commit、handoff 路径、真实测试/eval 结果、偏差/未运行/阻塞、重点 review 文件。不要贴大段代码/日志/密钥。
