# M7 呈现材料索引（可投递版本）

> 功能冻结（MVP Gate 2026-12-16 签字通过）下的呈现交付：不改产品功能，只做文档、演示、切片与诚实口径整理。所有数字出处见 [`docs/eval/`](../eval/) 摘要与 [`docs/project-state.md`](../project-state.md)。

## 交付清单

| 交付 | 文件 |
|---|---|
| 项目速览（1 页，面试带） | [`one-pager.md`](one-pager.md) · [`one-pager.html`](one-pager.html) · [`../media/procurepilot-one-pager.pdf`](../media/procurepilot-one-pager.pdf) |
| 90 秒演示脚本 + 成片 | [`../demo-90s.md`](../demo-90s.md) · [`../media/procurepilot-demo-90s.webm`](../media/procurepilot-demo-90s.webm) |
| 3–5 分钟完整流程脚本 + 成片 | [`demo-full-flow.md`](demo-full-flow.md) · [`../media/procurepilot-demo-full.webm`](../media/procurepilot-demo-full.webm) |
| 录屏操作指南（自动录屏 / Win+G / OBS + 配音） | [`recording-guide.md`](recording-guide.md) · 脚本 [`../../scripts/record_demo.py`](../../scripts/record_demo.py) |
| 2 篇技术博客 | [`../blog/01-approval-is-not-enough.md`](../blog/01-approval-is-not-enough.md) · [`../blog/02-evaluating-browser-agent.md`](../blog/02-evaluating-browser-agent.md) |
| 6 条简历 bullet + 口径对照 | [`resume-bullets.md`](resume-bullets.md) |
| 架构图 / 运行截图 / 媒体资产说明 | [`../media/architecture.svg`](../media/architecture.svg) · [`../media/architecture.png`](../media/architecture.png) · [`../media/screenshots/`](../media/screenshots/) · [`../media/README.md`](../media/README.md) |
| README 第一屏 | [`../../README.md`](../../README.md) |

## 一页话术（面试 5 分钟版）

1. **问题（30 秒）**：浏览器 Agent 做企业采购，难点不是点按钮，而是不可逆操作：审批后状态变化（TOCTOU）、响应丢失不知道订单有没有创建、重复提交、页面注入、超时恢复、以及如何证明。
2. **方案（90 秒）**：Agent 只负责观察/规划提案；确定性 PolicyEngine 管硬约束；LangGraph `interrupt()` 审批门 + 一次性 HMAC 审批凭据 + Tool Gateway 提交前复检；fixture 商城是订单事实源，做服务端条件提交（409）/原子幂等/只读对账/双审计哈希链；Redis 只做限流/缓存/预检；订单只到待付款、不执行支付。
3. **证据（90 秒）**：CI 30/30；完整 Real Gate 90/90（30 场景×3）`pass@1=1.0`、`pass^3=1.0`、Hero 3/3、安全 18/18、0 未审批/0 重复/0 自动重提、TOCTOU 12、注入 3、预算超限 0；RAG Real 13/13 四项 1.0；90/90 双审计链 + 敏感扫描。**诚实披露**：90 runs = 39 真实模型 + 21 `real_scripted` 确定性注入 + 30 无 LLM；cost 与 false rejections 为 null。
4. **演示（60 秒）**：打开 90 秒视频或本地前端：员工发起 → 审批卡禁用 → 主管批准 → 结果卡不执行支付 → 注入 TOCTOU → stale → 同 run reconfirm → 再批准 1 单 → 评测页 30/90/13。
5. **取舍与反思（60 秒）**：为什么不做真实站点/支付/拖拽画布/多 Agent/GraphRAG/K8s/RBAC/MCP 实现；首轮 Real 预算指标口径 bug 如何暴露并修口径而不放宽阈值；E2E 偶发时序抖动如实记录；单进程执行器/无分布式队列等限制。

## 诚实口径（所有材料必须一致）

- 90/90 是 30 场景 ×3（2026-12-16 一次人工 Real Gate 实测），**不是 90 次真实 LLM 调用**：13×3=39 真实 DeepSeek+BGE-M3（9 runtime + 4 RAG probe-only）、7×3=21 `real_scripted` 确定性故障/攻击注入（不调用真实 LLM，证据 `scripted_injection`）、10×3=30 不调用 LLM（7 create_run + 3 真实 Chromium browser boundary）。
- `cost_cny=null` 是单价未配置，**不是零成本**；`toctou_false_rejections=null` 是无可靠 oracle，**不是零误拒**；RAG probe-only QA usage 不计入 runtime tokens 133747（RAG Real 独立 12384 tokens）。
- CI 30/30 使用 scripted provider + fake embedding + 真实 Chromium/MySQL/Redis/fixture；Real 人工执行、不进 CI、不使用 CI 中的真实 key。
- 视频成片于 2026-12-22 本地（UTC 2026-12-21）在真实本地配置录制，字幕明确标注真实配置与“无配音 / 脚本叠加字幕与指针”；如用 Scripted/Mock 重录必须显式标注。
- 不写真实 key、`.env` 内容、审批 token、合成/真实 PII；原始报告/录屏/日志保存在 gitignored `data/`。
