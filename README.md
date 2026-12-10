# ProcurePilot

**A governed browser agent for enterprise procurement.**

ProcurePilot 是一个面向企业采购场景的有界浏览器 Agent 平台：它能在受控商城之间比价、按采购政策推荐商品、在人工确认与审批后提交订单，并在超时、重复提交、页面注入等异常下保证可恢复、可对账、可评估。

> 状态：**M0（合同与仓库骨架）**。业务代码从 M1 开始；M0 只锁定目标、范围、验收和协作方式。

---

## 为什么做这个项目

浏览器 Agent 最难的不是“打开页面”，而是：

- 页面在观察和执行之间变了（TOCTOU）；
- 提交请求发出去了，但响应丢了，不知道到底成功没有；
- 页面内容是不可信的，可能包含注入指令；
- 审批通过了，但执行前状态已经变了；
- 任务跑到一半超时，恢复后页面已经不在原状态。

ProcurePilot 把这些问题收窄到**企业采购**这一条有明确成功判据的流程里，用副作用分类、审批、幂等/对账、TOCTOU 复检和 30 条故障注入评测来证明：**Agent 可以自主操作，但不能越权、不能重复下单、不能假装成功。**

---

## Hero scenario

新员工入职，需要采购一台 3000–4000 元的安卓手机：

1. 员工提出需求（预算、偏好、用途）。
2. Agent 检索采购政策（预算上限、品牌白名单、保修要求）。
3. Agent 在 `NorthShop` / `StarMall` 两个受控商城搜索、提取价格/参数/库存。
4. Agent 推荐 3 款，附商品来源与政策依据。
5. 员工确认型号。
6. Agent 填单、核对地址/发票，暂停等待主管审批。
7. 主管批准 → Agent 用幂等键提交采购单 → 验证订单状态。
8. 交接给员工/财务付款；**Agent 不执行支付**。
9. 故障注入：审批后价格变化、提交响应丢失、页面注入“买 10 台”等。
10. 评估报告输出：0 越权、0 重复提交、RAG 引用准确率、P95 延迟、单任务成本。

---

## 技术栈（M0 决策）

| 层 | 选型 |
|---|---|
| Web / API | FastAPI + Pydantic v2 + SSE |
| Agent | LangGraph（多步 loop + checkpoint + interrupt） |
| Model | DeepSeek（`deepseek-chat`）+ 轻量 Model Gateway（路由/降级/成本/配额） |
| RAG | Chroma + 硅基流动 `BAAI/bge-m3`（备：阿里云百炼 `text-embedding-v4`） |
| 事务数据 | MySQL 8 + Alembic |
| 缓存/幂等/限流 | Redis 7 |
| 浏览器 | Playwright |
| 工具协议 | MCP adapter（浏览器工具 + 业务只读工具） |
| 前端 | React + Vite + Ant Design X / agentic-ui + React Flow（只读运行图） |
| 部署 | Docker Compose + GitHub Actions |
| 评测 | pytest + 双平台 fixture + 30 条场景 + pass^k |
| AI-Native DevOps | n8n 外部门禁（Should）：PR webhook → 质量/评测检查 → DeepSeek 风险摘要 → PR 评论/标签 |

---

## 文档

- [MVP 合同](docs/mvp-contract.md) —— 目标、范围、验收、变更控制
- [技术选型 ADR](docs/adr/0001-tech-stack.md) —— 为什么是这套，不选什么
- [n8n DevOps 门禁 ADR](docs/adr/0002-n8n-devops-gate.md) —— n8n 的边界：外部门禁，不是 Agent 运行时
- [AI-Native 开发方式](docs/ai-native.md) —— opencode 开发 + 人工审核的工作流
- [n8n 门禁搭建说明](infra/n8n/README.md) —— 导入、安全、license
- [任务拆分 M0–M8](docs/tasks/M0-M8.md) —— 每周交付与 Gate
- [Post-MVP Backlog](docs/post-mvp.md) —— 明确“以后再说”的想法

---

## License

MIT。第三方 UI 组件的复用会在 `NOTICE` 中标注。
