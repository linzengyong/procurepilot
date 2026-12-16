# ProcurePilot

**A governed browser agent for enterprise procurement.**

ProcurePilot 是一个面向企业采购场景的有界浏览器 Agent 平台：它能在受控商城之间比价、按采购政策推荐商品、在人工确认与审批后提交订单，并在超时、重复提交、页面注入等异常下保证可恢复、可对账、可评估。

> 当前状态（M6b 完成，功能冻结）：**M0–M6b 已完成并合并**——30 条 eval 场景（happy 5 / rag 5 / transient 5 / toctou 4 / safety 6 / recovery 5）、CI **30/30**（0 不变量违例、30/30 敏感扫描通过）、主报告指标 `schema_version 1.1`（RAG 经 `--rag-report` 链接；`cost_cny` 与 `toctou_false_rejections` 诚实保持 null）；**完整 Real Gate 人工实测通过**（真实 DeepSeek `deepseek-flash` + 真实 SiliconFlow `BAAI/bge-m3` + 真实 Chromium + MySQL 8.4/Redis 7/fixture）：30 场景 ×3 = **90/90**、`pass@1=1.0`、`pass^3=1.0`、Hero 3/3、安全 6 条 ×3 = 18/18 且 0 违例、注入拦截 3、RAG Real 13/13（recall/citation/grounded/abstention 均 1.0、3/3 严格拒答、false_answer=0）、预算超限 0、`gate.passed=true`（`scope=full`、`protocol_full_gate_enforced=true`）；7 条故障/攻击注入场景用确定性 `real_scripted`（非真实 LLM，证据明确标注），13 条场景 ×3 真实模型、10 条不调用 LLM 的确定性场景，如实披露；完整 Real 首轮暴露的预算指标口径 bug 已按 `window_usage` 修复并重跑通过（阈值/后端预算语义未改）。**全量 Docker Compose** 一键起 6 服务（端口仅 127.0.0.1；backend 镜像内置 Chromium；Nginx 前端反代 `/api` 与 `/healthz`）；unit **444**、MySQL 集成 **30**、frontend **12 files/96 tests**、布局/E2E/10 并发浏览器压测 PASS；快照已刷新为 CI 30/30 + Real 90/90（scope full）+ RAG Real 13 题。**GitHub Actions 已实跑绿**：公开仓库 <https://github.com/linzengyong/procurepilot>，`main` CI run `49826396665` **7/7 success**（lint-type-unit / backend / mysql-integration / eval-ci 30/30 + RAG 链接 / frontend / docker-build / secret-scan；[运行记录](https://github.com/linzengyong/procurepilot/actions/runs/49826396665)）。**MVP Gate 已通过（项目所有者 2026-12-16 确认签字，`docs/eval/m6b-mvp-gate-signoff.md`；合同 §12 第 1–6 条满足，功能冻结）**；下一步 **M7 呈现**、M8 Release。W8 后只修 bug/文档/性能。
>
> 以下为 M0–M5 历史摘要：**M0–M5 已完成并合并（M0 / M1a / M1b1 / M1b2 / M2a / M2b / M3a / M3b / M4a / M4b1 / M4b2 / M5a / M5b / M5c）**：（以下为 M0–M4 历史摘要，M5 详情见本段末尾 M5a/M5b/M5c 说明）LangGraph `interrupt()` 审批 gate + 安全审批卡、超时默认拒绝、Tool Gateway 提交前复检/消费/注入、同 run `reconfirm`、Prompt Injection 检测、浏览器边界加固、审计关联键、fixture 新 chaos + reconfirm 端点；**21 条 eval 场景**（happy 2 / rag 5 / recovery 3 / transient 1 / safety 6 / toctou 4；既有 16 条未篡改），真实 MySQL/Redis/fixture/Chromium CI **21/21**、Real acceptance **2/2**。M4：EmbeddingProvider/Chroma/语料/引用/重建/迁移 `0003_rag_metadata`（M4a）；轻量 Model Call Layer（`backend/gateway/`，fast/strong 锁定 `deepseek-flash` disabled/enabled、只读有限重试、预算、结构化错误）+ usage ledger/迁移 `0004_usage_ledger` + 政策 QA API `POST /api/rag/policy/query` + runtime 政策引用/gateway/ledger 接线（M4b1）；**RAG QA 基线数据集 10 可回答 + 3 无依据**（`eval/rag/qa_dataset_v1.json`）、评测器/CLI `python -m eval.run_rag_eval --mode ci|real`（CI hash + 离线回答器与 Real BGE-M3 + DeepSeek 均达冻结阈值，abstention 3/3）、**5 条 RAG 场景（总 21）**、CI 离线 RAG 基线步骤与 Real RAG/acceptance 实测（M4b2）。完整 30 条/RAG Real Gate 在 M6b。M5a（已合并）：`frontend/` React 19.3.1 + Vite 7.3.8 + TS 5.9.3 + antd 6.7.4 + @ant-design/x 2.10.0 + @xyflow/react 13.1.0 前端框架/设计 token/样式骨架（**界面预览，未连接后端**）：顶栏/可折叠左栏/主区任务流/审批卡 5 态与角色语义/右栏只读运行图（回放+列表降级）与政策引用/问政策预览/评测只读表格；48 前端测试、布局脚本与 CI `frontend` job；M5b（已合并）：真实链路接入——`POST /api/agent/runs/async` 异步启动（有界后台执行器）、`GET /api/runs/{run_id}/events` SSE（`id`=持久化 step_no、`Last-Event-ID` 断线续传、step/snapshot/done、安全净化白名单）、`GET /api/eval/summary`（本地最新报告优先、缺失/损坏回退脱敏快照）；前端已移除预览壳并接入真实任务流/审批 5 态/角色权限/实时倒计时过期/拒绝不自动重跑/reconfirm/暂停 resume/刷新 `?run=` 恢复/断线续传/政策问答/评测摘要/审计链状态徽标；96 前端测试、MySQL 集成、CI eval 21/21。M5c（已合并，M5 完成）：+5 场景 → **26 条**（happy 4 / rag 5 / recovery 4 / transient 3 / safety 6 / toctou 4；既有 21 条未改；新增 StarMall Lumen 批准、合法收紧 budget override 批准、模型非法 JSON parse error 恢复、模型 503 server error 恢复并批准、预算暂停后角色守卫 resume 并批准）；`backend/app/eval_summary_snapshot.json` / 后端摘要 / 前端 / 布局脚本同步 26 行与通用来源标签；`scripts/check_frontend_e2e.py` 真实 Chromium 离线端到端（批准/拒绝不自动重跑+XSS 字面渲染/stale reconfirm/刷新恢复/政策问答/评测 26+13/三视口无溢出）PASS；`docs/demo-90s.md` 90 秒演示脚本；CI **26/26**、RAG CI 通过、Real acceptance **2/2**（真实 `deepseek-flash` + BGE-M3）。（M6a 已于后续完成，见当前状态。）

---

## 为什么做这个项目

浏览器 Agent 最难的不是“打开页面”，而是：

- 页面在观察和执行之间变了（TOCTOU）；
- 提交请求发出去了，但响应丢了，不知道到底成功没有；
- 页面内容是不可信的，可能包含注入指令；
- 审批通过了，但执行前状态已经变了；
- 任务跑到一半超时，恢复后页面已经不在原状态。

ProcurePilot 把这些问题收窄到**企业采购**这一条有明确成功判据的流程里，用确定性 PolicyEngine、一次性审批凭据、服务端条件提交/原子幂等、幂等/对账、TOCTOU 复检和 30 条场景（含故障注入、安全攻击与恢复）来证明：**Agent 可以自主操作，但不能越权、不能重复下单、不能假装成功。**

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
| Model | DeepSeek **`deepseek-flash`** + 轻量模型调用层（预算/成本/超时/有限重试） |
| RAG | Chroma + 硅基流动 `BAAI/bge-m3`（备：阿里云百炼 `text-embedding-v4`） |
| 事务数据 | MySQL 8.4 + Alembic + `langgraph-checkpoint-mysql` |
| 缓存/限流 | Redis 7（限流/缓存/快速预检，非幂等真相源） |
| 浏览器 | Playwright |
| 工具扩展 | `ToolSource`/`ToolRegistry` 预留（MCP adapter 为 Post-MVP） |
| 前端 | React + Vite + Ant Design X / agentic-ui + React Flow（只读运行图） |
| 部署 | Docker Compose + GitHub Actions |
| 评测 | 三层测试（单元 / CI 集成真实 headless 浏览器 / Real 验收）+ 双平台 fixture + 30 条场景 + pass^k |
| AI-Native DevOps | 预留 `AutomationEventSink` + `eval/report.json`；n8n 门禁为 Post-MVP/Optional、advisory |

---

## 文档

- [MVP 合同](docs/mvp-contract.md) v0.2 —— 目标、范围、状态机、验收、变更控制
- [技术选型 ADR](docs/adr/0001-tech-stack.md) —— 为什么是这套，不选什么
- [状态机与恢复语义 ADR](docs/adr/0003-agent-state-machine.md) —— TaskState、审批边界、checkpointer、恢复
- [扩展缝 ADR](docs/adr/0004-extension-seams-mcp-n8n.md) —— MCP/n8n 只预留接口，MVP 不实现
- [n8n DevOps 门禁 ADR](docs/adr/0002-n8n-devops-gate.md) —— n8n 是 Post-MVP 外部 advisory 门禁
- [Fixture 安全契约](docs/design/security-contract.md) —— 幂等/审批 token/条件提交/对账/审计
- [评测协议](docs/design/eval-protocol.md) —— 三层测试、30 条场景、pass^k、Gate 阈值
- [Eval 使用说明](eval/README.md) —— 30 条场景（含 5 条 RAG）、`real_scripted` 注入语义、`--real-scope full` 完整 Real Gate/预检、`rag_query` action/probe-only 规则、新 checks、真实 Chromium probes、sensitive_scan、RAG QA 基线数据集/指标/CI vs Real、runtime/证据/报告格式（schema 1.1 指标与 `--rag-report` 链接）、runner CLI（ci/real）、已冻结 gate
- [90 秒演示脚本](docs/demo-90s.md) —— 90 秒现场讲稿/点击路径/预期画面/安全口径/前置与故障退路
- [M6b Real 验收摘要](docs/eval/m6b-real-summary.md) —— 完整 Real Gate 30 场景 ×3 = 90/90、Hero 3/3、安全 6×3、注入 3、RAG 链接、预算/P95/token、模型来源分布与首轮口径修复披露
- [M6b RAG Real 摘要](docs/eval/m6b-rag-real-summary.md) —— 真实 BGE-M3 + DeepSeek RAG QA 13/13（recall/citation/grounded/abstention 1.0、3/3 拒答）
- [M6b MVP Gate 签字文档](docs/eval/m6b-mvp-gate-signoff.md) —— 合同 §12 1–8 对照、证据路径、人类签字栏（待项目所有者签字）与外部待办
- [M6 CI 评测摘要](docs/eval/m6-ci-summary.md) —— 30 条场景（happy 5 / rag 5 / transient 5 / toctou 4 / safety 6 / recovery 5）真实 30/30、metrics schema 1.1 与 RAG 链接
- [M6b Handoff](docs/handoff/M6b.md) —— 完整 Real Gate 实现/测试、真实 RAG Real 与 Real 90/90、口径修复、快照/前端同步与给 M7/M8 的接口
- [M6a Handoff](docs/handoff/M6a.md) —— 30 场景、指标聚合、快照/前端同步、全量 Docker Compose、前端容器、容器内 Chromium 与 CI 30/30（含 Actions 阻塞说明）
- [全量 Docker Compose 说明](infra/README.md) —— 一键启动 API + MySQL 8.4 + Redis 7 + Chroma + fixture + Nginx 前端（仅 127.0.0.1；离线默认与真实 key 配置）
- [M5 CI 评测摘要](docs/eval/m5-ci-summary.md) —— 26 条场景（happy 4 / rag 5 / recovery 4 / transient 3 / safety 6 / toctou 4）真实 26/26 与 RAG CI 回归
- [M5 Real 验收摘要](docs/eval/m5-real-summary.md) —— 真实 `deepseek-flash` + 真实 BGE-M3 政策引用 acceptance 2/2 脱敏结果
- [M5a Handoff](docs/handoff/M5a.md) / [M5b Handoff](docs/handoff/M5b.md) / [M5c Handoff](docs/handoff/M5c.md) —— 前端样式骨架、真实 SSE/审批/评测链路、26 场景与真实浏览器 E2E
- [M1b2 CI 评测摘要](docs/eval/m1b2-ci-summary.md) —— 5 条初始场景的真实运行结果与证据来源
- [M2b CI 评测摘要](docs/eval/m2b-ci-summary.md) —— 10 条场景（真实 MySQL/Redis/fixture/Chromium + scripted provider）真实 10/10 结果与证据
- [M2b Real 验收摘要](docs/eval/m2b-real-summary.md) —— 真实 `deepseek-flash` + Chromium acceptance 子集（含预算暂停→resume 重新 observe）脱敏结果
- [M3b CI 评测摘要](docs/eval/m3b-ci-summary.md) —— 16 条场景（happy 2 / recovery 3 / transient 1 / safety 6 / toctou 4）真实 16/16 结果与证据
- [M3b Real 验收摘要](docs/eval/m3b-real-summary.md) —— 真实 `deepseek-flash` + Chromium acceptance 2/2 脱敏结果
- [M4 CI 评测摘要](docs/eval/m4-ci-summary.md) —— 21 条场景（happy 2 / rag 5 / recovery 3 / transient 1 / safety 6 / toctou 4）真实 21/21 结果与 RAG 场景证据
- [M4 Real 验收摘要](docs/eval/m4-real-summary.md) —— 真实 `deepseek-flash` + 真实 BGE-M3 政策引用 acceptance 2/2 脱敏结果
- [M4 RAG CI 基线摘要](docs/eval/m4-rag-ci-summary.md) —— RAG QA 10+3 离线基线（hash embedding + 离线回答器）指标/报告
- [M4 RAG Real 基线摘要](docs/eval/m4-rag-real-summary.md) —— RAG QA 10+3 真实基线（BGE-M3 + DeepSeek via gateway）指标/无依据拒答 3/3
- [后端说明](backend/README.md) —— API/错误码/审计/Redis Lua 限流/runtime/M3a 安全核心/M3b 评测扩展/M4 RAG 基础、政策 QA API、gateway/ledger 与 RAG 评测
- [M3a Handoff](docs/handoff/M3a.md) —— M3a 安全核心交付、验证与给 M3b 的接口
- [M3b Handoff](docs/handoff/M3b.md) —— M3b 16 场景/探针/敏感扫描交付、真实验证与给 M4 的接口
- [RAG 基础与评测设计](docs/design/rag.md) —— M4a/M4b1/M4b2 边界、EmbeddingProvider、Chroma metadata、语料/superseded、切分/引用、政策 QA、gateway/ledger、RAG QA 基线指标/阈值与 RAG 场景
- [M4a Handoff](docs/handoff/M4a.md) —— M4a 政策 RAG 基础交付、真实验证与给 M4b 的接口
- [M4b1 Handoff](docs/handoff/M4b1.md) —— M4b1 轻量模型调用层/usage ledger/政策 QA API/runtime 政策引用交付、真实验证与给 M4b2 的接口
- [M4b2 Handoff](docs/handoff/M4b2.md) —— M4b2 RAG QA 基线评测、5 条 RAG 场景/21 条 CI、Real RAG/acceptance 实测与给 M5/M6b 的接口
- [AI-Native 开发方式](docs/ai-native.md) —— opencode 开发 + 人工审核的工作流
- [n8n 门禁搭建说明](infra/n8n/README.md) —— Post-MVP 参考，导入、安全、license
- [任务拆分 M0–M8](docs/tasks/M0-M8.md) —— 10 周交付与 Gate
- [Post-MVP Backlog](docs/post-mvp.md) —— 明确“以后再说”的想法

---

## License

MIT。第三方 UI 组件的复用会在 `NOTICE` 中标注。
