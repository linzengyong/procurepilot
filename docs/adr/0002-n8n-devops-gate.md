# ADR 0002：n8n 作为外部可选 DevOps 门禁（Post-MVP，仅预留接口）

- 状态：Accepted as Deferred / Optional（Post-MVP）
- 日期：2026-12-15（v0.2 修订）
- 决策人：项目所有者 / opencode

## 背景

目标 JD 提到 n8n/Dify/Coze 类低代码工作流平台。项目所有者本机已有 Docker 版 n8n，并有一个已跑通的 GitHub PR 管控工作流（`D:\deepseek-harness-workspace\n8n-pr-gate-workflow.json`）。

关键问题：n8n 放在哪里？MVP 是否交付？

## 决策

1. **n8n 不进入 Agent 运行时，也不进入 MVP Done。**
   - Agent 运行时仍然是 LangGraph；n8n 不编排采购主流程。
   - MVP 只预留 `AutomationEventSink` + `eval/report.json` 契约（ADR 0004）。
2. **n8n 作为外部可选 DevOps 门禁/报告层（Post-MVP）**：
   - 监听/轮询 GitHub PR → 读取 CI/评测结果 → DeepSeek 生成风险摘要 → PR 评论/标签。
   - **advisory**：n8n 只做评论/标签/摘要；合并门禁由 **GitHub Actions required check + 至少 1 个人工 approve** 承担。n8n 挂了不影响合并。
   - 不自动合并、不自动 approve；不执行不可信代码。
3. **默认本地轮询（定时触发）**；公网 webhook 为可选升级（需反代 + secret + HMAC 校验）。
4. **不把 n8n 本体打包进 MIT 仓库**；只提供 compose/import 说明与脱敏 workflow JSON（Post-MVP）。n8n 是 Sustainable Use License（fair-code），不是 OSI 开源。
5. **凭据只放 n8n credential store**；workflow JSON 不含 token/secret。

## 已有工作流（2026-08-17）

`D:\deepseek-harness-workspace\n8n-pr-gate-workflow.json` 已跑通：

- 定时轮询 open PR → 过滤 base=master → 按 head_sha 去重；
- 拉 diff → DeepSeek JSON 审核 → PR 评论；
- 触发 GitHub Actions `ai-gate.yml` 创建 `AI Code Review` check-run；
- ruleset 要求该 check 通过才能 merge。

### Post-MVP 适配计划

- Python Code 节点 → **JavaScript**（去掉自定义 Python 镜像依赖，官方 n8n 镜像可跑）；
- 参数化 repo/base branch，默认 `main`；
- 加人工 approve（至少 1 人），AI 不能是唯一审批人；
- 加确定性检查（secret scan、禁改文件、缺失测试、eval 变化），不只靠 LLM；
- 拉取 eval artifact/报告，评论展示指标/delta；标签 `gate:pass` / `gate:fail`；
- 保持 advisory：n8n 不进入 required check；Actions + 人工审批是门禁。

## 备选方案

### A. 只用 GitHub Actions

- 优点：简单、原生、无额外服务；作为门禁真相源已足够。
- 缺点：不展示低代码平台/AI-Native 工作流能力。
- 结论：MVP 采用；n8n 作为 Post-MVP 加法。

### B. n8n 编排采购业务主流程

- 缺点：与 LangGraph 形成两个编排器；审批/checkpoint/安全边界被拆散。
- 结论：拒绝。

### C. Dify/Coze

- 缺点：引入更重平台，与安全/评估主线冲突；时间成本高。
- 结论：不做。

## 后果

### 正面

- MVP 不被 n8n 拖累；安全/评估主线完整。
- 预留事件/报告接口，未来接入不改核心。
- 已有工作流的踩坑经验可复用。

### 负面 / 风险

- 若时间不足，n8n 门禁可能永远停留在 Post-MVP；可接受（Should/Optional）。
- n8n license/安全需按文档执行；不打包本体。
- 已有 `PR门禁操作清单.txt` 含明文凭据；项目所有者确认未泄露，仍需按密钥卫生规则处理。

## 验收（Post-MVP，不进入 MVP Gate）

- 测试 PR 触发 n8n → 评论包含 CI/评测摘要 + 风险点；标签 `gate:pass` / `gate:fail`。
- 失败检查 → `gate:fail` 评论；人工仍可决定是否合并（advisory）。
- workflow JSON 无密钥；credential 配置有文档。
- 没有 n8n 时，GitHub Actions + 人工审批仍能独立完成门禁。
