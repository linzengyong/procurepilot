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
| CI / Eval | 自动化 | lint、类型、单测、集成测试、mock eval、Docker build |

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
  → Local gate（ruff/mypy/pytest/eval mock）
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
- 静态检查：ruff + mypy。
- 集成测试：MySQL/Redis/Chroma（Docker Compose 或 GitHub Actions services）。
- 评测门禁：mock eval 必过；real eval 人工验收。
- 架构守卫：分层 import 检查、禁止跨层依赖。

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

### 3.2 指标（MVP 结束时统计）

| 指标 | 说明 |
|---|---|
| 周期时间 | 任务从开始到 merge 的中位时间 |
| PR 大小 | 中位 diff 行数 |
| Review 评论数 | 每个 PR 的人类评论数 |
| 测试覆盖 | 核心模块覆盖率 |
| 缺陷逃逸率 | 合并后发现并修复的缺陷 / 总缺陷 |
| 评测通过率 | mock/real eval 的成功率 |
| 返工率 | 因需求/设计不清导致的返工次数 |
| AI 自主完成率 | AI 独立完成、人类只 review 的任务比例 |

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

- 审批 gate（不可绕过）
- 副作用分类与策略
- 幂等键 + 对账
- TOCTOU 复检
- Prompt Injection 防御
- 鉴权/租户/密钥
- 审计日志（append-only/hash chain）

## 6. n8n DevOps 门禁（Should，M7+）

定位：n8n 是**外部编排/报告层**，不是 Agent 运行时，也不是 CI 的唯一真相源。

### 工作流

```
GitHub PR event
  → n8n Webhook（校验 secret）
  → 读取 PR 元数据 / 检查结果
  → 触发或读取 GitHub Actions 质量门禁
  → 拉取 eval 报告
  → DeepSeek 生成风险摘要（可选）
  → PR 评论 + 标签 gate:pass / gate:fail
  → 人 approve / merge
```

### 边界

- GitHub Actions 仍是 CI source of truth；n8n 不能替代它。
- n8n 不执行不可信代码；需要运行时走 Actions runner。
- n8n 不自动合并/approve；人保留最终权力。
- n8n 使用 Sustainable Use License（fair-code）；不把 n8n 本体打包进 MIT 仓库。
- GitHub token / webhook secret 放 n8n credential store，不入库。
- 已有工作流 `n8n-pr-gate-workflow.json` 可复用双层门禁模式；适配为 JS Code 节点、参数化仓库/分支、加人工 approve 与确定性检查。

### 证据

- PR 评论截图/链接
- workflow JSON（脱敏）
- 失败 PR 的 `gate:fail` 记录
- AI-Native 报告中的“n8n 门禁”一节

> 这是目标 JD 中“n8n/Dify/Coze 类低代码平台”与“AI 辅助研发”的直接证据，但它只是支撑故事，不替代安全/评估主线。

## 7. 最终交付的 AI-Native 报告

MVP 结束时补一节：

- AI 完成了哪些模块、人类修改了什么；
- 哪些 review 发现了真实缺陷；
- 周期时间/PR 大小/覆盖率/返工率；
- 经验教训：什么任务适合 AI、什么不适合；
- 对“AI-Native 团队”的建议。

这份报告是简历/面试的差异化材料：证明你不仅能写 Agent，也能用 AI 原生方式交付 Agent。
