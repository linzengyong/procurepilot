# ProcurePilot 项目速览（1 页，面试带）

> 可打印版本：[`one-pager.html`](one-pager.html) · [`../media/procurepilot-one-pager.pdf`](../media/procurepilot-one-pager.pdf)（A4 单页）
>
> 仓库：<https://github.com/linzengyong/procurepilot>（MIT）· MVP Gate 2026-12-16 签字通过，功能冻结

## 一句话

**企业采购有界浏览器 Agent 平台**：Agent 在受控商城比价、按政策推荐并提交采购单，但不可逆下单被确定性 PolicyEngine、一次性审批凭据、服务端条件提交/幂等/只读对账与双审计链约束——**审批前 0 订单、员工不能自批、报价变化不复用旧审批、响应丢失不重复下单、订单只交接待付款、Agent 不执行支付**。

## 解决什么问题

- **审批后状态变化（TOCTOU）**：价格/`quote_version` 变化 → 服务端 409 → stale → 员工同 run reconfirm → 主管再批准新订单。
- **未知结果（unknown）**：提交超时/响应丢失 → 绝不自动重提 → 只读对账拿事实。
- **重复提交**：MySQL 事务 + 唯一约束/原子幂等；同 key 同 payload 返回原单，异 payload 409；Redis 不是幂等真相源。
- **不可信页面与模型**：Prompt Injection 检测 + 确定性 PolicyEngine + exact-origin 浏览器边界；安全不依赖 LLM 服从度。
- **可验证**：30 条场景 × CI/Real 双模式 + 冻结门禁 + 脱敏报告 + 双审计链 + 敏感扫描。

## 真实数字（2026-12-16 实测；每个数字有报告出处）

| 指标 | 结果 |
|---|---|
| CI 集成评测（scripted + fake embedding + 真实 Chromium/MySQL/Redis/fixture） | **30/30**，0 不变量违例，30/30 敏感扫描 |
| 完整 Real Gate（真实 `deepseek-flash` + `bge-m3` + Chromium，人工执行） | **90/90**（30 场景 ×3），`pass@1=1.0`、`pass^3=1.0`、0 flaky |
| Hero / 安全 | Hero **3/3**（各 3/3）；安全 6×3 = **18/18**、0 违例 |
| 不可逆安全不变量 | 未审批不可逆操作 **0**、重复订单 **0**、`unknown` 自动重提 **0**；只读对账恢复 **3** |
| TOCTOU / 注入 / 越权 origin | 拦截 **12** / **3** / **3** |
| 预算窗口 | observed **48** runs，token/秒超限 **0/0** |
| RAG Real | **13/13**（10 可回答 + 3 无依据）：recall@5 / citation / grounded / abstention = **1.0 / 1.0 / 1.0 / 1.0**，3/3 拒答，false_answer=0 |
| 用量/延迟 | runtime tokens **133747**、tool_calls **306**、P95 latency **5379.0 ms**、P95 steps **15**；RAG Real 另计 tokens **12384**；`cost_cny=null`（单价未配置） |
| 审计/敏感扫描 | 双审计链 valid **90/90**，90/90 敏感扫描通过 |
| 测试/CI | 单元 **445**、MySQL 集成 **30**、前端 **12 files / 97 tests**（均含 M7 1 条 SSE 瞬态状态回归）；GitHub Actions **7/7 success**（M7 main run 50850367107；PR #2 run 50849389786 亦 7/7） |

**模型来源披露**：Real 90 runs = **13×3=39 真实模型**（9 runtime + 4 RAG probe-only）+ **7×3=21 `real_scripted` 确定性故障/攻击注入**（不调用真实 LLM）+ **10×3=30 不调用 LLM**。90/90 ≠ 90 次真实 LLM 调用；`cost_cny=null` 非零成本；`toctou_false_rejections=null` 非零误拒。

## 架构与关键取舍

`React 19 单页工作台（工作台|评测，纯文本、无图表） ↔ FastAPI + LangGraph interrupt + PolicyEngine + Tool Gateway + 模型调用层 ↔ 有界 Playwright Chromium / 双平台 fixture 商城（订单事实权威源） ↔ MySQL 8.4 + Redis 7 + Chroma/BGE-M3 + 双审计链`

- **做**：确定性政策硬约束；一次性 HMAC 审批凭据（绑定 run/payload/version/amount/expiry）；提交前复检 + 服务端条件提交；只读对账；同 run reconfirm；SSE 断线续传；RAG 严格引用/拒答；30 场景三层评测 + 冻结门禁。
- **不做**：真实淘宝/京东自动下单、支付自动化、拖拽画布、通用 YAML 工作流、多 Agent、GraphRAG、K8s、多租户/RBAC、完整 RAG 平台、MCP/n8n 实现（仅预留扩展缝）。
- **限制诚实**：fixture 非真实电商；`X-Demo-User` 非生产认证；单进程 `ThreadPoolExecutor(2)` 无分布式队列；Chroma↔MySQL 非跨存储事务；`cost_cny`/`toctou_false_rejections` 保持 null；样本上限 30 场景 ×3。

## 演示与材料

- 90 秒视频：[`../media/procurepilot-demo-90s.webm`](../media/procurepilot-demo-90s.webm) · 完整流程：[`demo-full-flow.md`](demo-full-flow.md) / [`../media/procurepilot-demo-full.webm`](../media/procurepilot-demo-full.webm)
- 录屏指南：[`recording-guide.md`](recording-guide.md)
- 技术博客：[`../blog/01-approval-is-not-enough.md`](../blog/01-approval-is-not-enough.md) · [`../blog/02-evaluating-browser-agent.md`](../blog/02-evaluating-browser-agent.md)
- 6 条简历 bullet：[`resume-bullets.md`](resume-bullets.md)
- 证据：[`../eval/m6b-real-summary.md`](../eval/m6b-real-summary.md) · [`../eval/m6b-rag-real-summary.md`](../eval/m6b-rag-real-summary.md) · [`../eval/m6-ci-summary.md`](../eval/m6-ci-summary.md) · [`../eval/m6b-mvp-gate-signoff.md`](../eval/m6b-mvp-gate-signoff.md)
