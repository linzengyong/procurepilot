# ADR 0002：n8n 作为外部 DevOps 门禁，而不是 Agent 运行时

- 状态：Accepted（M0，Should）
- 日期：2026-12-11
- 决策人：项目所有者 / opencode

## 背景

目标 JD 提到 n8n/Dify/Coze 类低代码工作流平台。项目所有者本机已有 Docker 版 n8n，并曾用 AI 生成过一个 GitHub PR 管控工作流。希望把 n8n 结合进本项目，做一个“简易工作流模拟 DevOps 门禁”。

关键问题：n8n 应该放在哪里？

## 决策

**n8n 作为外部 DevOps 门禁/报告层，不作为 Agent 运行时或业务编排器。**

- Agent 运行时仍然是 LangGraph；n8n 不编排采购主流程。
- CI 的 source of truth 仍然是 GitHub Actions；n8n 只读取/触发/汇总/评论。
- n8n 监听 GitHub PR 事件，触发或读取质量门禁，拉取 eval 报告，调用 DeepSeek 生成风险摘要，回写 PR 评论和标签。
- 人类保留 approve/merge 权；n8n 不自动合并、不自动 approve。
- n8n 不执行不可信代码；需要运行时走 GitHub Actions runner。
- n8n 通过 credential store 管理 GitHub token/webhook secret，不写入 workflow JSON。
- n8n 本体不打包进 MIT 仓库；只提供 compose profile、导入说明、脱敏 workflow JSON。

## 已有工作流（2026-08-17）

`D:\deepseek-harness-workspace\n8n-pr-gate-workflow.json` 已跑通一条双层门禁：

- n8n 定时轮询 open PR → 过滤 base=master → 按 head_sha 去重；
- 拉 diff → DeepSeek JSON 审核 → PR 评论；
- 触发 GitHub Actions `ai-gate.yml` 创建 `AI Code Review` check-run；
- ruleset 要求该 check 通过才能 merge。

复用与修改：

- **复用**双层门禁模式（n8n + Actions check-run + ruleset）；
- **改成 JS Code 节点**，避免依赖自定义 Python 镜像；
- **参数化** repo/base branch，默认 `main`；
- **加人工 approve**（至少 1 人），AI 不能是唯一审批人；
- **加确定性检查**（secret scan、禁改文件、缺失测试、eval 变化），不只靠 LLM；
- **加 eval 摘要/PR 标签**，让门禁体现 Agent 项目特性；
- **加 fail-closed**：n8n/Actions 异常时 PR 不可合并。

## 备选方案

### A. 只用 GitHub Actions

- 优点：简单、原生、无额外服务。
- 缺点：无法展示低代码平台/AI-Native 工作流能力；JD 的 n8n 关键词覆盖弱。
- 结论：保留为 CI 真相源，n8n 作为加法。

### B. n8n 编排采购业务主流程

- 优点：能展示业务工作流。
- 缺点：与 LangGraph 形成两个编排器；审批/checkpoint/安全边界会被拆散；核心叙事变弱。
- 结论：拒绝。

### C. Dify/Coze

- 优点：更贴近 JD 的“工作流平台”。
- 缺点：引入更重的平台，和本项目“安全/评估深度”主线冲突；时间成本高。
- 结论：不做；n8n 已足够覆盖“低代码工作流”信号。

## 后果

### 正面

- 覆盖 JD 的低代码平台/AI 辅助研发关键词。
- 复用本机 n8n 和已有 PR 管控工作流，边际成本低。
- 产出可演示的 AI-Native DevOps 证据（PR 评论/标签/失败门禁）。
- 不污染 Agent 运行时，不影响 MVP Gate。

### 负面 / 风险

- n8n 是 fair-code（Sustainable Use License），不是 OSI 开源；公开仓库不打包本体，只放 compose/import。
- Webhook 暴露面：本地绑定 localhost，生产需反代 + secret + IP allowlist。
- 外部依赖可能不稳定；必须保证“没有 n8n 也能 CI”。
- 不能自动合并；否则安全/审计故事崩塌。

## 验收

- 测试 PR 触发 n8n → 评论包含质量门禁结果 + 评测摘要 + 风险点。
- 失败检查 → `gate:fail` 标签，阻止合并（人工确认）。
- workflow JSON 无密钥；credential 配置有文档。
- GitHub Actions 独立运行仍绿。

## 后续

- 若时间不足，n8n 门禁是 Should，可延后到 MVP 后；不影响核心交付。
- 若 n8n license/运维成本超预期，退回 GitHub Actions + 脚本评论。
