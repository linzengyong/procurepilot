# AI-Native 开发方式

> 目标：让“全程使用 opencode 开发”成为可验证的工程方法论，而不是“让 AI 随便写代码”的口号。它同时服务两个目的：
> 1. 提高交付速度；
> 2. 成为目标 JD 中“坚定的 AI 拥抱者 / 熟练运用 AI 辅助编码工具”的直接证据。

## 1. 角色

| 角色 | 谁 | 职责 |
|---|---|---|
| Product / Architect | 项目所有者 | 目标、范围、优先级、技术取舍、最终验收 |
| Reviewer | 项目所有者 | 每个 PR 的代码质量、安全、可维护性审核；安全模块逐行 review |
| Implementer | opencode | 任务拆解、编码、测试、文档、CI 修复、PR 说明 |
| CI / Eval | 自动化 | lint、类型、单测、CI 集成评测（真实 headless 浏览器 + fixture + fake LLM）、Docker build、secret scan |

**人类拥有**：范围、架构、安全取舍、最终合并权。
**AI 拥有**：实现细节、测试、文档、重构建议。
**AI 不拥有**：擅自加依赖、改范围、跳过测试、直接推 main。

## 2. 工作流

```
Spec（合同/任务卡）
  → Design note（非平凡任务先写 1 页设计）
  → Branch（小步）
  → Tests（先写失败测试）
  → Implementation
  → Local gate（ruff/mypy/pytest/CI 集成 eval）
  → PR（说明 + 风险 + 证据）
  → Human review（评论/修改）
  → CI green
  → Merge（人类批准）
```

### 2.1 Spec-first

- `docs/mvp-contract.md` 是唯一范围基准。
- 每个里程碑拆成 `docs/tasks/M*.md`，包含：目标、验收、非目标、依赖、风险。
- 非平凡改动先写 design note（≤1 页），人类确认后再写代码。

### 2.2 小步 PR

- 一个 PR 只做一件事；目标 < 400 行 diff（不含生成代码/测试数据）。
- 每个 PR 必须包含：做了什么、为什么、怎么验证、风险、截图（UI）。
- 安全关键模块（审批、幂等、策略、注入、鉴权、密钥）单独 PR，逐行 review。

### 2.3 测试与门禁

- 单元测试：pytest；覆盖率目标 ≥ 80%（核心安全模块 ≥ 90%）。
- 静态检查：ruff + mypy + secret scan（gitleaks/detect-secrets）。
- **CI 集成评测**：fake/scripted LLM + 真实 headless Chromium + 本地 fixture + MySQL/Redis，无外网/无密钥；30 条场景跑在这里（见 `docs/design/eval-protocol.md`）。
- Real 验收：DeepSeek `deepseek-flash` + 硅基流动 BGE-M3，人工执行，不进 CI。
- 架构守卫：分层 import 检查、禁止跨层依赖。
- 依赖：新增依赖需人类批准。

### 2.4 分支与合并

- `main` 保护：禁止直接 push；PR + CI + 1 次人类 approve。
- 分支命名：`feat/...`、`fix/...`、`docs/...`、`test/...`。
- 提交信息：Conventional Commits；每个提交可独立理解。
- 合并：Squash merge；PR 描述保留。

## 3. 证据与度量

### 3.1 过程证据

- GitHub Issues/PR/评论：任务、设计讨论、review 意见。
- `docs/adr/`：关键取舍。
- `docs/tasks/`：里程碑与验收。
- `CHANGELOG.md`：版本变更。
- `docs/ai-native.md`：本文件，最终补“AI/人类分工 + 指标”。

### 3.2 指标（**Day 1 起记录**，MVP 结束时汇总）

| 指标 | 口径 |
|---|---|
| 周期时间 | 任务首个提交到 merge 的中位时间 |
| PR 大小 | 中位 diff 行数（不含 lock/generated/测试数据） |
| Review 评论数 | 每个 PR 的人类评论数 |
| 测试覆盖 | 核心模块覆盖率（安全模块 ≥ 90%） |
| 缺陷逃逸率 | 合并后发现并修复的缺陷 / 总缺陷（缺陷台账） |
| 评测通过率 | CI 集成 30/30；Real 验收按 `eval-protocol` 阈值 |
| 返工率 | 因需求/设计不清导致的返工任务数 / 总任务数 |
| AI 自主完成率 | AI 独立完成、人类只 review 的任务比例 |

**从第一个 PR 开始启用**：

- PR 模板：任务卡 ID、AI 参与方式、人工修改点、验证命令、风险、合同影响。
- Issue/PR 标签：`task`、`ai-implemented`、`human-fixed`、`rework`、`defect-escaped`。
- 极简缺陷台账：发现阶段、PR、修复、是否合并后逃逸。
- 不允许 W9 才回头补指标；没有记录就写“未采集”，不估算。

### 3.3 不做什么

- 不公开原始 prompt/对话（可能含密钥/噪声）。
- 不把“AI 生成代码行数”当指标。
- 不宣称“AI 全自动开发”；人类 review 是流程的一部分。
- 不用 AI 替代安全评审。

## 4. Review Checklist

每个 PR 按以下清单 review：

- [ ] 行为符合任务卡验收标准
- [ ] 测试覆盖正常/异常/边界
- [ ] 错误处理不吞异常、不伪造成功
- [ ] 安全：无密钥、无越权、无注入、审批不可绕过
- [ ] 数据：迁移可回滚、事务边界正确、幂等
- [ ] 性能：无明显 N+1/阻塞/泄漏
- [ ] 可观测：关键路径有日志/trace
- [ ] 可维护：命名、分层、依赖方向、无过度抽象
- [ ] 文档：README/ADR/任务卡同步
- [ ] 演示：UI/CLI 可复现

## 5. 安全关键模块的额外要求

以下模块必须：设计说明 + threat model + 单测/集成测试 + 逐行 review + 失败注入测试。

- 审批 gate（不可绕过）：一次性 approval token + Tool Gateway 校验 + fixture 复核
- 副作用分类与确定性 PolicyEngine
- 幂等键 + 服务端条件提交 + 对账（`docs/design/security-contract.md`）
- TOCTOU 复检 + 服务端 `quote_version` 条件提交
- Prompt Injection 防御 + 浏览器边界（allowlist/route 阻断/BrowserContext）
- 固定 demo 用户会话、审批人身份（取自会话）、密钥/凭据
- 审计日志（append-only/hash chain）+ PII 脱敏

> 明确不做多租户/RBAC；安全评审不能以“以后加租户”为借口跳过当前身份来源。

## 6. MCP / n8n：只预留接口（Post-MVP）

MVP 不实现 MCP/n8n；只预留扩展缝（见 `docs/adr/0004-extension-seams-mcp-n8n.md`）：

- **MCP**：`ToolSource` / `ToolRegistry` 抽象；MVP 实现 `LocalToolSource` + `FakeRemoteToolSource` 契约测试；Post-MVP 实现 `MCPToolSource`，不改 Agent/Policy/审批。
- **n8n**：`AutomationEventSink`（Null/JSONL）+ `eval/report.json` 稳定契约；n8n 为 Post-MVP/Optional、**advisory**（评论/标签/风险摘要），不是 required check；合并门禁 = GitHub Actions required check + 至少 1 个人工 approve。
- **边界**：n8n 不进入 Agent 运行时、不编排采购主流程、不执行不可信代码、不自动合并；token/secret 只放 n8n credential store；不打包 n8n 本体（fair-code）。
- **已有工作流**：`n8n-pr-gate-workflow.json` 的踩坑经验与双层门禁模式，Post-MVP 适配为 JS Code 节点、参数化仓库/分支、人工 approve + 确定性检查。

> MCP/n8n 是扩展缝，不占 MVP 主线；简历中最多作为“预留可插拔工具源与自动化事件出口”一句。

## 7. 最终交付的 AI-Native 报告

MVP 结束时补一节：

- AI 完成了哪些模块、人类修改了什么；
- 哪些 review 发现了真实缺陷；
- 周期时间/PR 大小/覆盖率/返工率；
- 经验教训：什么任务适合 AI、什么不适合；
- 对“AI-Native 团队”的建议。

这份报告是简历/面试的差异化材料：证明你不仅能写 Agent，也能用 AI 原生方式交付 Agent。
