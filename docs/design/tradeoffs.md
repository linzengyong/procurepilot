# 设计取舍（Design Tradeoffs）

> 本文回答“为什么这样做、为什么不那样做”。它既是对 `docs/post-mvp.md` 的展开，也是面试/评审中“边界与取舍”问题的统一口径。范围基准仍是 `docs/mvp-contract.md`；功能冻结后只修 bug/文档/性能，新能力进入 Post-MVP。

## 1. 范围与非目标

| 不做的事 | 为什么不做 | 替代/边界 | 什么情况下再做（Post-MVP） |
|---|---|---|---|
| **真实淘宝/京东自动下单** | 真实站点登录/验证码/反爬/条款与稳定性不可控；评测无法确定性复现；错误下单风险高 | 双平台 fixture 商城（NorthShop / StarMall）作为确定性环境与订单事实源；浏览器真实 Chromium 跑边界/注入/会话 probe | 有正式授权 API/测试沙箱后再接真实适配器；浏览器仍受 exact-origin 边界约束 |
| **支付自动化** | 支付是法律/资金高风险不可逆动作；超出采购 Agent 职责 | 订单只停在 `awaiting_payment`，交接给员工/财务人工付款；界面无支付按钮 | 不在本项目范围；如需扩展，必须独立风控/审计/审批体系 |
| **拖拽式工作流画布 / 通用 YAML 工作流引擎** | 目标是采购这一条有明确成功判据的流程；画布/通用引擎会稀释“安全 + 评估”主线并显著膨胀 UI/解释成本 | 显式 LangGraph 状态机 + 固定节点（Observe/Plan/Validate/Act/Verify/Finish/Approval Gate/Recover） | 面向多流程编排时再抽象；当前只读运行图回放已足够解释 |
| **多 Agent 编排** | 多 Agent 会引入通信/权限/责任边界复杂性；核心风险在不可逆操作边界，不在 Agent 数量 | 单 Agent loop + 确定性 PolicyEngine + 审批 gate + Tool Gateway；安全不变量不依赖 Agent 间协商 | 有明确分工/隔离与评测方法后作为独立课题 |
| **GraphRAG / 完整 RAG 平台** | 政策语料只有 10 条 active v1 + 2 条 superseded v0，规模不需要 GraphRAG/知识库管理 UI | Chroma 向量检索 + 元数据（版本/状态）+ 严格三键 JSON + 未知引用 fail-closed + 无依据拒答 | 语料规模/关系查询需求出现后评估；知识管理平台另做 |
| **K8s / 多实例 / 多租户 / RBAC** | MVP 是本地可复现单机系统；多租户需要全链路隔离/配额/审计模型，过早引入会拖慢核心 | 单进程 FastAPI + 有界 `ThreadPoolExecutor(2)` + MySQL/Redis/Chroma；Compose 6 服务仅 `127.0.0.1`；`X-Demo-User` 固定演示角色 | 需要对外多用户服务时先做真实认证/租户隔离/分布式队列/浏览器池（见 post-mvp） |
| **MCP / n8n 实现** | 非主线；n8n 是 fair-code 外部工具且应是 advisory；MCP 需稳定工具契约后再适配 | 仅预留扩展缝：`ToolSource`/`ToolRegistry`（Local + FakeRemote 契约测试）、`AutomationEventSink`（Null/JSONL）、`eval/report.json` 契约；不装 `mcp` 包、不打包 n8n | Post-MVP 实现 `MCPToolSource`/外部 n8n advisory 门禁，不改 Agent/Policy/审批 |
| **Java/Go 多语言服务** | 单人项目栈越少越好；Python 已覆盖 FastAPI/LangGraph/Playwright/评测，前端 TS | 单 Python 后端/fixture/eval + React 前端 | 出现明确性能/团队边界需求再拆服务 |
| **自部署 Langfuse / OTel** | 观测平台会引入额外基础设施与依赖；当前 usage ledger + 审计哈希链 + 报告足够验收 | 轻量 usage ledger + 结构化审计 + JSON/Markdown 报告；预留 Tracer 端口 | Post-MVP 接 OTel/Langfuse |
| **真实站点适配 / 多轮指代 / 复杂表单** | MVP 先保证不可逆边界与可评估性 | 显式示例任务 + 单轮采购流程 | Post-MVP 能力清单，按评测补充 |

## 2. 安全与状态机

### 2.1 确定性 PolicyEngine 是唯一硬约束，而不是把规则写进 prompt
- **取舍**：模型可以提出任何方案，但预算上限、数量=1、品牌白名单、保修≥12 个月等由服务端 PolicyEngine 硬校验；RAG 只提供政策原文与引用，不修改规则。
- **代价**：策略规则需要代码化维护；新政策需更新语料/策略版本。
- **收益**：安全不变量不依赖 LLM 服从度；Prompt Injection 最多影响“提案”，不能直接越过 PolicyEngine/审批/网关。

### 2.2 LangGraph `interrupt()` 审批 gate + 持久化 checkpoint
- **取舍**：相比手写循环，LangGraph 提供可持久化的中断/恢复与 checkpoint；官方 `langgraph-checkpoint-mysql` 在 MySQL 8.4 可用。
- **代价**：框架耦合、同步 saver 适配（PyMySQLSaver 而非未批准的 aiomysql）；异步 API 需要单进程执行器包装。
- **收益**：审批暂停/恢复、跨 app resume、预算窗口恢复有明确状态与测试；SSE 可重放状态。

### 2.3 一次性 HMAC 审批 token + Tool Gateway 复检 + fixture 服务端复核
- **取舍**：审批绑定 `run_id / payload_hash / quote_version / amount / expires_at`，token 原文不落库/不返回/不写日志；fixture 作为事实源再做服务端校验与条件提交。
- **代价**：签名/校验/重放逻辑更复杂，必须覆盖过期、错误绑定、重复 approve、并发 approve、崩溃重放等失败路径。
- **收益**：员工不能自批、审批不能复用旧版本、工具调用绕过 LLM 仍无法越过服务端；审计可关联到 `approval_id/idempotency_key/quote_version`。

### 2.4 未知结果绝不自动重提，只读对账
- **取舍**：`unknown` 状态下宁可暂停/人工介入，也不“热心地”自动重试；先通过同幂等键只读对账确认事实，再按结果推进。
- **代价**：恢复链路更多状态与边界测试；某些场景需要人工再次触发（例如 approve 重放触发只读恢复）。
- **收益**：`unknown_auto_resubmits=0`、`duplicate_orders=0`（Real 90/90）；fixture 原子幂等表 + MySQL 唯一约束是幂等真相，Redis 仅限流/缓存/预检。

### 2.5 固定演示身份 `X-Demo-User` 而非 RBAC
- **取舍**：用请求头区分员工/主管/财务，审批人取自会话上下文而非请求体；不做用户表/RBAC/多租户。
- **代价**：不是生产认证，请求头可被伪造；只能用于本地演示/评测。
- **收益**：集中验证角色语义（员工不能自批、财务只读、manager resume 权限等），不被认证基础设施分散；生产替换真实认证是明确边界。

### 2.6 双审计哈希链（backend + fixture）
- **取舍**：fixture 服务端审计是订单事实权威源；backend 审计关联 run/approval/idempotency；两边均可 `/api/audit/verify`。
- **代价**：双写与关联键需要一致性测试；跨服务不是分布式事务。
- **收益**：订单事实不靠 Agent 叙述；90/90 Real 双链 valid；故障路径可追溯。

### 2.7 M7 修复：SSE 瞬态 `awaiting_user_confirmation` 稳定判定
- **背景**：异步创建中 `planning → awaiting_user_confirmation` 是 headless 确认暂态，`verify/finish` 后才进入 `awaiting_approval`；真实慢调用下窗口可达数秒。
- **取舍**：后端仅当 `stop_reason` 为 `price_changed`/`quote_version_mismatch` 或审批 `stale` 时把 `awaiting_user_confirmation` 视为稳定并结束 SSE；前端瞬态不映射为 stale。
- **收益**：不提前关流、不误报“报价已变更”，也未改状态机/安全语义/API 字段。

## 3. 数据、模型与 RAG

### 3.1 MySQL 8.4 + Redis 7 + Chroma 1.5.9（而非 Postgres+pgvector 全栈）
- **为什么**：关系事务/唯一约束（审批、幂等、审计、checkpoint）用 MySQL 8.4 + Alembic；向量检索用 Chroma（BGE-M3 1024 维）；Redis 只做限流/缓存/快速预检。
- **代价**：Chroma ↔ MySQL 非跨存储事务；fresh Chroma 首次检索 lazy ingest；向量库与关系库需分别备份/一致性检查。
- **收益**：不选型膨胀；Redis 不被误用为幂等真相源；后续可迁移 Postgres+pgvector（post-mvp）。

### 3.2 模型统一 DeepSeek `deepseek-flash`（thinking disabled）
- **为什么**：官方模型 ID 统一；经轻量 `CallBudget`/usage ledger 调用层，`fast/strong` 均锁定 `deepseek-flash`；结构化输出/工具调用探针验证。
- **代价**：单模型供应商；成本单价默认未配置 → `cost_cny=null`，不做成本优化/路由 A/B。
- **收益**：简单可控；真实探针与评测可重复；不伪造成本。

### 3.3 政策 RAG：Chroma + BGE-M3 + active/superseded 元数据 + 严格拒答
- **为什么**：政策问答必须可引用、可拒答、不能引用失效 v0；只用 active v1。
- **取舍**：CI 用 hash embedding（无 key/离线），Real 用真实 BGE-M3；未知引用/额外字段 fail-closed；`RAG_MIN_SCORE=0.25`；无依据阈值拒答优先于“尽量回答”。
- **代价**：语料更新需重建 collection（记录 model/dimension，不匹配 fail-loud）；没有知识库管理 UI。
- **收益**：Real 13/13：recall@5/citation/grounded/abstention 均 1.0，3/3 `model_abstained`，false_answer=0。

### 3.4 评测：CI 用 scripted + fake embedding，Real 人工执行
- **为什么**：CI 要无外网、无密钥、可重复、定位回归；真实模型能力/延迟/成本放人工 Real Gate。
- **代价**：两条路径要维护；CI 通过不能替代 Real；模型输出/耗时/token 自然波动。
- **收益**：CI 30/30 稳定门禁；Real 90/90 提供真实证据；报告严格区分环境与模型来源。

### 3.5 `real_scripted`：确定性故障/攻击注入，不冒充真实 LLM
- **为什么**：模型 429/503/非法 JSON、Prompt Injection 对抗提案等不应依赖真实模型随机复现；安全不变量不应依赖模型服从度。
- **取舍**：7 条场景（transient/safety）在 full Real 用 `ci_model` 注入，schema 强制非空 `ci_model` + reason；证据明确写 `provider="scripted_injection"` / `real_scripted_injection=true`；其余 13 条×3 走真实模型，10 条×3 不调用 LLM。
- **代价**：90/90 不能宣传为 90 次真实 LLM 调用；对外必须主动披露 39/21/30 拆分。
- **收益**：故障与安全测试可重复，同时真实模型路径保持真实。

### 3.6 冻结阈值与 `null` 诚实口径
- **取舍**：`eval/gate.yaml` `frozen: true`，改阈值需 ADR；`cost_cny=null`（单价未配置）、`toctou_false_rejections=null`（无可靠 oracle）列入 `not_collected`。
- **代价**：报告不那么“漂亮”；部分维度无法量化。
- **收益**：不放宽阈值掩盖失败；首轮 Real 预算指标口径 bug 通过改口径（`window_usage`）修复而非改 backend 语义；结论可审计。

## 4. 前端与交互

### 4.1 单页工作台（工作台｜评测）而非多页面/图表看板
- **取舍**：React 19 + Vite + TS + Ant Design X + React Flow 只读运行图；浅中性底 + 深青主色；评测只读表格无图表。
- **代价**：无多页面路由/权限后台/动画；功能密度受控。
- **收益**：演示/讲解路径集中，5 分钟能看懂；SSE 断线重连与 `?run=` 刷新恢复简单可靠。

### 4.2 纯文本渲染、禁用 `dangerouslySetInnerHTML`
- **取舍**：任务、商品、政策引用、拒绝理由、错误全部纯文本渲染；拒绝理由中的 `<script>`/`<img onerror>` 仅字面展示。
- **代价**：不支持富文本/Markdown 展示；极少数排版受限。
- **收益**：XSS 载荷不执行（E2E 验证 `window.__xss` 未定义、无注入 `img/script`）；审批卡脱敏不展示完整 PII/token。

### 4.3 只读运行图与 SSE（而非 WebSocket/可编辑画布）
- **取舍**：SSE 单向事件流足够（事件 id=`step_no`，`Last-Event-ID` 续传），无需 WebSocket 双向通信；运行图只读回放+列表降级。
- **代价**：SSE 只读、pending 过期需前端到期 GET 懒落定后重连；长连接受 `SSE_MAX_STREAM_SECONDS` 限制由客户端续传。
- **收益**：协议简单、可回放、易脱敏白名单；无拖拽画布复杂度。

## 5. 部署、工程与评审

### 5.1 单进程 `ThreadPoolExecutor(2)` 而非分布式队列
- **为什么**：本地/Compose 单实例演示与评测足够；降低基础设施门槛。
- **代价**：无水平扩展；崩溃可能留 `planning/executing` 行；无独立 worker 重试。
- **收益**：有界并发、测试可注入 `background_runner`、启动简单；生产可替换 Celery/Arq/Redis Streams（post-mvp）。

### 5.2 Docker Compose 6 服务仅 loopback；backend 镜像内置 Chromium
- **取舍**：mysql/redis/chroma/fixture/backend/frontend 默认一键起，端口仅 `127.0.0.1`；backend 镜像内置 Chromium（~3.68GB），fixture 不装浏览器。
- **代价**：镜像较大；受限网络需 `PLAYWRIGHT_DOWNLOAD_HOST` 构建参数；无 K8s/多副本。
- **收益**：浏览器与后端版本一致；本地/CI 可复现；无真实外网依赖即可看静态页/健康/审计/评测快照。

### 5.3 30 条 fixture 场景与三层测试（单元/CI 集成/Real）
- **取舍**：场景数固定 30（happy 5/rag 5/transient 5/toctou 4/safety 6/recovery 5），安全 6 条不依赖 LLM 服从；pass^k 与场景级明细同时报告。
- **代价**：不是海量真实流量分布；跨模型/真实站点泛化未测；新增场景需维护 fixture/断言。
- **收益**：覆盖主要故障/攻击/恢复路径；CI 30/30、Real 90/90 可复现；10 并发浏览器脚本独立于 golden 30 条。

### 5.4 新增依赖严格批准 vs 工程速度
- **取舍**：M6a/M6b/M7 无新增 Python/npm 依赖与迁移（M7 录制脚本仅用现有 Playwright/httpx/stdlib；Vite/React 依赖精确锁定）。
- **代价**：某些现成库（视频/GIF 转码、覆盖率工具、图表库）不用，功能有限。
- **收益**：供应链面小、lock 可复现、CI 快；Playwright 精简 ffmpeg 只做 VP9/WebM 压制，不额外加系统依赖。

### 5.5 公开仓库 README 面向开源用户，内部材料降权
- **取舍**：README 首屏讲问题/核心设计/架构/结果/快速开始/限制；简历 bullet、1 页速览、签字/内部 checkpoint 等不放在首页（保留在 docs 中供追溯）。
- **代价**：内部流程材料需单独导航；历史提交仍保留旧 README 文案。
- **收益**：开源访客 5 分钟理解项目价值与边界，不被个人/内部流程语境干扰。

## 6. 已知限制与后续演进

- 异步执行器单进程；无分布式队列/水平扩展；崩溃恢复依赖状态查询/重放而非 worker 重试。
- Chroma ↔ MySQL 非跨存储事务；vector collection 换 embedding 需重建；fresh Chroma lazy ingest。
- `product_catalog` 静态知识未接 runtime/QA/前端；`CallBudget` 仅显式传入生效；前端构建 chunk ~1.14 MB 未拆包。
- E2E 曾一次 stale→reconfirm 时序抖动（复跑通过，M7 未复现）；若复现只做最小稳定等待修复。
- 测试覆盖率、PR 周期、review 评论数等 AI-Native 指标未在 Day 1 完整采集，详见 `docs/ai-native.md` §3.2（未采集不估算）。
- 演进方向与优先级见 `docs/post-mvp.md`；任何阈值调整需 ADR，新功能不进 v0.1.x 冻结范围。
