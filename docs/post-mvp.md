# Post-MVP Backlog

> 规则：MVP Gate（W8）前，这里只进不出。任何“想加”的功能先写在这里，不直接进开发。

## 明确不做（除非目标变化）

- 拖拽式工作流画布（Dify/n8n 类）
- 通用 YAML 工作流引擎
- 真实淘宝/京东自动下单
- 支付自动化
- 多 Agent 编排
- GraphRAG
- K8s / 多实例 / 多租户 / RBAC
- Java/Go 服务
- 完整 RAG 知识库管理平台
- 移动端 / 国际化

## 已预留接口，Post-MVP 实现

- **MCP adapter**：实现 ADR 0004 的 `MCPToolSource`；消费 `ToolSource`/`ToolRegistry`，不改 Agent/Policy/审批。
- **n8n DevOps 门禁**：外部可选、**advisory**；消费 `AutomationEventSink`/`eval/report.json` 或 GitHub API；评论/标签/风险摘要；不进 required check；不打包 n8n 本体。
- 历史轨迹 RAG：复用 `VectorStore`/Chroma。
- Postgres + pgvector：替换 MySQL + Chroma 的生产方案（ADR 记录）。
- 并发压测（10 并发/页泄漏）：独立脚本，不进 golden 30 条。

## 以后可能做

### 生产化

- Postgres + pgvector 替换 MySQL + Chroma（ADR 记录）
- Milvus/Pinecone/Redis Vector 替换 Chroma
- Langfuse 自部署 + OTel collector
- 多租户 + 行级隔离 + 配额
- 对象存储（截图/审计归档）
- 任务队列（Celery/Arq/Redis Streams）+ 水平扩展
- 浏览器池远程化（CDP/云端浏览器）
- K8s Helm chart

### 能力

- 历史轨迹 RAG（成功路径 few-shot）
- 多轮指代消解（“第二个”“那个便宜的”）
- 复杂表单/多页流程
- 验证码/登录墙的人工接管体验
- 真实供应商 API 适配器
- 移动端/邮件审批
- 成本优化：模型路由 A/B、缓存、批处理

### 评测

- LLM-as-judge（与规则断言交叉验证）
- 跨模型/跨网络稳定性
- 人类评估基线
- 评测数据飞轮：trace → badcase → scenario
- 评测看板（趋势/对比/回归）

### 工程体验

- 一键 demo 视频生成
- 本地 trace 可视化
- Playwright trace 集成
- 依赖漏洞/密钥扫描
