# ProcurePilot 简历 Bullet（6 条，真实数字 + 样本上限 + 诚实口径）

> 使用原则：所有数字都能在 [`docs/eval/m6b-real-summary.md`](../eval/m6b-real-summary.md)、[`docs/eval/m6b-rag-real-summary.md`](../eval/m6b-rag-real-summary.md)、[`docs/eval/m6-ci-summary.md`](../eval/m6-ci-summary.md)、[`docs/project-state.md`](../project-state.md) 找到出处；**不要把 90/90 说成 90 次真实 LLM 调用，不要把 `cost_cny=null` 说成零成本，不要把 `toctou_false_rejections=null` 说成零误拒**。所有数字都带样本上限。

## 6 条主 Bullet

1. **平台与安全边界**：设计并实现企业采购有界浏览器 Agent 平台 ProcurePilot（FastAPI + LangGraph + React 19 + MySQL 8.4/Redis 7/Chroma 1.5.9）：以确定性 PolicyEngine、一次性 HMAC 审批凭据（绑定 `run_id / payload_hash / quote_version / amount / expires_at`）、Tool Gateway 提交前复检与 fixture 服务端条件提交/原子幂等/只读对账/双审计哈希链约束不可逆下单；订单只交接 `awaiting_payment`，**不执行支付**。

2. **三层评测与真实结果**：构建 30 条采购场景（happy 5 / rag 5 / transient 5 / toctou 4 / safety 6 / recovery 5）的三层评测——**445 条单元测试**、真实 MySQL/Redis/fixture/Chromium 的 CI 集成 **30/30**（0 不变量违例、30/30 敏感扫描通过），以及人工完整 Real Gate **90/90**（30 场景 ×3：`pass@1=1.0`、`pass^3=1.0`、0 flaky、0 不变量违例；Hero 3/3、安全 6×3=18/18）。

3. **安全不变量与诚实样本口径**：在完整 Real Gate 的 **90 runs（30 场景 ×3）**中实现 **0 次未审批不可逆操作、0 次重复订单、0 次 `unknown` 自动重提**，并验证只读对账恢复 **3** 次、TOCTOU 拦截 **12** 次、Prompt Injection 拦截 **3** 次；双审计链 valid 90/90；如实披露 90 runs 中 **39 runs 真实 DeepSeek+BGE-M3、21 runs 确定性故障/攻击注入（`real_scripted`，不调用真实 LLM）、30 runs 不调用 LLM**，不夸大样本。

4. **政策 RAG 与严格拒答**：实现 Chroma 政策库（10 条 active v1 + 2 条 superseded v0）+ SiliconFlow `BAAI/bge-m3` 1024 维检索/引用链路；13 题基线（10 可回答 + 3 无依据）在真实模型下达到 **recall@5=1.0、citation_accuracy=1.0、grounded_rate=1.0、abstention_rate=1.0（3/3 严格拒答）、false_answer=0**，阈值写入冻结 `gate.yaml`；未配置单价时成本诚实保持 `null`（不伪造 0）。

5. **受控浏览器与前端链路**：实现 exact-origin allowlist、逐跳重定向校验、popup/download/非白名单协议阻断、独立 BrowserContext 的有界浏览器策略；前端 React 19 单页工作台（实时 SSE 步骤流、审批卡 5 态、只读运行图回放、政策问答、只读评测表格）**12 files / 97 tests**，纯文本渲染并禁用 `dangerouslySetInnerHTML`；真实 Chromium E2E 覆盖批准/拒绝不自动重跑、XSS 字面渲染、stale→reconfirm 与刷新恢复；Docker Compose 6 服务（仅 `127.0.0.1`）一键启动。

6. **AI-Native 交付与工程门禁**：以 Spec-first + AI-Native 流程交付 MVP——AI 实现 + 自动化门禁 + 人工 review/签字验收，**6 天完成 149 次小步提交（M0–M6b，2026-12-11→12-16）**；GitHub Actions **7/7 success**（lint/type/unit、backend、MySQL 集成、CI 评测 30/30 + RAG 链接、前端、Docker build、secret scan），冻结评测门禁与公开 MIT 仓库（<https://github.com/linzengyong/procurepilot>）。

## 30 秒口头版 / 简历摘要

> “ProcurePilot 是一个企业采购有界浏览器 Agent：用确定性政策、一次性审批凭据、服务端条件提交/幂等/对账与双审计链，保证审批前 0 订单、不重复下单、响应丢失不自动重提、Agent 不执行支付。30 条场景在 CI 30/30、完整 Real Gate 90/90 可复现，其中只有 13×3 是真实模型、7×3 是确定性注入、10×3 不调用 LLM——数字和边界都写清楚。”

## 数字 → 出处对照

| 数字 / 事实 | 出处 |
|---|---|
| CI 30/30、by_category、CI tokens 3520 / P95 3915.0 ms、30/30 敏感扫描 | [`docs/eval/m6-ci-summary.md`](../eval/m6-ci-summary.md) |
| 完整 Real 90/90、pass@1=1.0、pass^3=1.0、Hero 3/3、安全 18/18、0 未审批/0 重复/0 unknown 自动重提、unknown reconcile 3、TOCTOU 12、注入 3、预算观测 48/超限 0、tokens 133747、tool_calls 306、P95 5379.0 ms、cost null、false rejections null、双审计 valid 90/90、敏感扫描 90/90、90 runs 来源分布（13×3 / 7×3 / 10×3） | [`docs/eval/m6b-real-summary.md`](../eval/m6b-real-summary.md) |
| RAG Real 13/13、四项 1.0、3/3 拒答、false_answer=0、tokens 12384、cost null | [`docs/eval/m6b-rag-real-summary.md`](../eval/m6b-rag-real-summary.md) |
| 单元 445、MySQL 集成 30、前端 12 files/97 tests、布局/E2E/并发 PASS（M7 修复 SSE 瞬态待确认 bug 并补后端/前端回归各 1 条） | [`docs/project-state.md`](../project-state.md) §3、[`docs/handoff/M7.md`](../handoff/M7.md) |
| Actions 7/7（M7 main run 50850367107；PR #2 run 50849389786；M6b checkpoint run 49837387634） | [Actions run 50850367107](https://github.com/linzengyong/procurepilot/actions/runs/50850367107) |
| 6 天 149 次提交（M0–M6b，2026-12-11→12-16）、MVP Gate 签字 | `git log` 历史、[`docs/eval/m6b-mvp-gate-signoff.md`](../eval/m6b-mvp-gate-signoff.md) |

## 按岗位侧重（可选调整，不改变事实）

- **企业级 Agent 平台 / Agent 工程**：把第 1、3、4、6 条放前面，强调边界、安全不变量、RAG 拒答、模型来源披露与门禁。
- **全栈 / 后端平台**：把第 1、2、5、6 条放前面，强调 FastAPI/LangGraph/MySQL/Redis/Chroma、SSE、前端真实链路、Compose 与 CI 7 job。
- **评测 / AI 质量**：把第 2、3、4、6 条放前面，强调三层测试、pass^k、冻结门禁、真实模型/确定性注入拆分与指标口径 bug 的诚实修复。

## 面试中别踩的坑（数字口径）

- **90/90 ≠ 90 次真实 LLM 调用**：39 runs 真实 DeepSeek+BGE-M3（9 runtime + 4 RAG probe-only）、21 runs `real_scripted` 确定性注入、30 runs 不调用 LLM。
- **`cost_cny=null`**：未配置模型单价，不是零成本；**`toctou_false_rejections=null`**：无可靠 oracle，不是零误拒。
- **`pass^3=1.0` 的样本上限**：30 条场景 ×3 = 90 runs，一次 2026-12-16 实测；不是通用 benchmark。
- **M6b 首轮真实运行曾因预算指标口径 bug 未过 gate**：修复的是评测指标（改用 `window_usage`），不是放宽阈值或改 backend 预算语义；重跑 90/90、gate passed。
- **前端 E2E 曾出现一次 stale→reconfirm 偶发时序抖动**：立即复跑 PASS 并如实记录，不隐藏。
- **不做的范围**：真实站点自动下单/支付自动化/拖拽画布/多 Agent/GraphRAG/K8s/多租户/RBAC/MCP/n8n 实现均不做（MCP/n8n 仅预留扩展缝）。
