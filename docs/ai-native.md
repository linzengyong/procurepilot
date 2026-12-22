# AI-Native 开发方式与最终报告

> 目标：记录 ProcurePilot 如何以 **Spec-first + AI 实现 + 自动化门禁 + 人工验收** 的方式交付，并诚实汇总可复核的指标、真实缺陷与经验。它是一份工程方法论报告，不是“AI 全自动开发”的宣传材料。
>
> 结论先行：AI 显著加速了代码、测试、评测场景、文档与 CI 的产出；但**范围与安全取舍、独立验证、真实环境验收与最终签字仍由人类/独立复核承担**。本项目没有从 Day 1 完整采集所有 PR 级指标，未采集项在 §3.2 明确写“未采集”，不估算、不补造。

## 1. 角色与分工

| 角色 | 谁 | 职责 |
|---|---|---|
| Product / Architect / 最终验收 | 项目所有者（人类） | 目标、范围、优先级、架构与安全取舍、真实验收签字、GitHub 仓库所有者 |
| 编排 / Reviewer / 独立验证 | 主 Agent（AI） | 任务拆解、里程碑编排、代码 review、独立运行测试/验收、合并与 checkpoint、修复关键缺陷 |
| Implementer | opencode / subagents（AI） | 按任务卡实现模块、测试、场景、文档、CI 修复、handoff、PR 说明 |
| CI / Eval | 自动化 | ruff、mypy、单测、真实 MySQL/Redis/fixture/Chromium 集成评测、Docker build、secret scan |

**人类拥有**：范围、架构、安全取舍、最终验收与签字。
**AI 拥有**：实现细节、测试、文档、CI 修复、重构建议（需通过门禁与独立验证）。
**AI 不拥有**：擅自加依赖、改范围、跳过测试、放宽冻结阈值、伪造验收/真实结果。

## 2. 工作流

```text
Spec（合同/任务卡/设计说明）
  → Branch（小步、可独立理解）
  → Tests（正常/异常/边界/失败路径）
  → Implementation
  → Local gate（ruff / mypy / pytest / MySQL 集成 / CI eval / 前端）
  → Handoff（docs/handoff/<M>.md）
  → Review / 独立验证（主 Agent 或项目所有者）
  → PR + GitHub Actions 7 jobs
  → Merge → checkpoint
```

### 2.1 Spec-first 与范围控制

- `docs/mvp-contract.md` 是唯一范围基准；新想法先写入 `docs/post-mvp.md`，不临时加塞。
- 每个里程碑拆成 `docs/tasks/M*.md`（目标、验收、非目标、依赖、风险）。
- 非平凡改动先写 design note / ADR（如状态机、安全契约、评测协议、RAG、UI 设计）。
- 明确“不做”的范围（真实站点、支付自动化、拖拽画布、多 Agent、GraphRAG、K8s、多租户/RBAC、MCP/n8n 实现）写在合同与 `docs/design/tradeoffs.md`。

### 2.2 小步提交与合并

- 每个里程碑在独立分支实现，提交信息遵循 Conventional Commits，每个提交可独立理解。
- 公开仓库阶段使用 GitHub PR + CI：PR #1（secret-scan 基线规范化）、#2（M7 呈现 + SSE 修复）、#3（README 开源化）、#4（M8 发布材料）。
- 历史里程碑在主分支上保留 merge commit 与 handoff 记录（便于追溯每个模块的验收证据）。
- **诚实偏差**：早期里程碑以较大的功能分支合并（单次合并 diff 中位数约 5.1k 行，含测试/文档），未完全达到原“目标 < 400 行 PR”的小步目标；提交粒度较细（M0–M6b 共 149 次提交），但 PR 级拆分不足。

### 2.3 测试与门禁

- 单元测试：`pytest`；当前基线 **445 passed**（含 M7 SSE 回归）。
- 集成：真实 MySQL 8.4 + Redis 7 + fixture + headless Chromium，`pytest -m mysql` **30 passed**。
- 前端：`vitest` **12 files / 97 passed** + `tsc --noEmit` + `vite build`；布局检查、真实 Chromium E2E、10 并发浏览器检查。
- **CI 集成评测**：scripted provider + fake embedding + 真实 headless Chromium/MySQL/Redis/fixture，30 条场景 **30/30**，0 不变量违例，30/30 敏感扫描通过。
- **人工 Real 验收**：真实 DeepSeek `deepseek-flash` + 真实 SiliconFlow `BAAI/bge-m3` + Chromium/MySQL/Redis/fixture；完整 Real Gate **90/90**（30 场景 ×3），RAG Real **13/13**；不进 CI、不使用 CI 真实 key。
- 静态与供应链：ruff、mypy（144 files）、`detect-secrets`（Linux/Python 3.12 容器与 CI 为准）、Docker build + compose config、`npm ls` 精确锁定。
- 架构守卫：分层 import 检查；`backend` 不 import `fixture`/`eval`；新增依赖需人类批准。

### 2.4 安全与密钥纪律

- `.env` 不入库、不打印、不写报告/摘要/日志/提交；真实 key 仅经 Settings/环境变量加载。
- Real 验收仅人工执行；报告写出前 scrub + 写出后自检；90/90 敏感扫描通过。
- 安全关键模块（审批 gate、Tool Gateway、幂等/对账、PolicyEngine、注入/浏览器边界、审计链）必须具备失败路径测试。
- 功能冻结后只修 bug/文档/性能：M7 唯一代码变更是修复真实录制暴露的 SSE 瞬态状态 bug，补后端/前端回归各 1 条。

## 3. 证据与度量

### 3.1 过程证据

- GitHub PR / Actions：PR #1–#4 与对应 CI 运行记录（公开仓库 `linzengyong/procurepilot`）。
- `docs/adr/`：状态机、技术选型、扩展缝、n8n 边界。
- `docs/tasks/` 与 `docs/handoff/`：每个里程碑的任务卡、实现、验证、偏差与给下一里程碑的接口。
- `docs/eval/`：CI / Real / RAG 脱敏摘要与原始报告自检记录（原始报告本地 gitignored）。
- `CHANGELOG.md`、`docs/release-notes-v0.1.0.md`、本文件。
- Git 历史：可按提交、日期、diff 复核。

### 3.2 指标（Day 1 起记录，MVP 结束时汇总）

> 原规范要求从第一个 PR 起记录上述指标，未记录项必须写“未采集”，不估算。实际情况：本项目在 W1–W8 主要按里程碑分支推进与本地验收，**未建立完整的 Day 1 PR 仪表盘/标签/缺陷台账**；以下严格区分“未采集”“可复核事实”与“git 代理值”。

| 指标 | 口径 | 记录状态 / 实际结果 |
|---|---|---|
| 周期时间 | 任务首个提交到 merge 的中位时间 | **未按 Day 1 口径采集**。Git 可复核代理：18 次合并的 branch 首提交→merge 中位数约 **9.6 分钟**（单会话自动化节奏，不代表人类团队周期；其中 M1a 首次跨越约 19.3 小时，其余多在分钟级）。 |
| PR 大小 | 中位 diff 行数（不含 lock/generated/测试数据） | **未按 PR 口径采集**。Git 代理：M1a–M6b 16 次里程碑合并（排除媒体与 lock）单次变更中位约 **5,112 行**（含测试/文档；未细分测试数据），说明“里程碑分支”偏大、早期小步 PR 目标未完全落实。 |
| Review 评论数 | 每个 PR 的人类评论数 | **未采集**。GitHub PR #1–#3 的 review/comment 数为 0；早期里程碑 review 主要以主 Agent 独立复核 + handoff 记录呈现，未沉淀为 GitHub 评论。 |
| 测试覆盖 | 核心模块覆盖率（安全模块 ≥ 90%） | **未采集**（未接入 coverage 工具，不估算）。可复核事实：unit 445 / MySQL 30 / frontend 97 + 布局/E2E/并发脚本；CI 30/30 + 敏感扫描。 |
| 缺陷逃逸率 | 合并后发现并修复的缺陷 / 总缺陷 | **台账为 M8 回溯整理，非 Day 1 完整台账**（见 §3.3）。按本台账：确认代码/指标缺陷 8 项，其中合并后暴露并修复 1 项（SSE 瞬态状态 bug，`4a51ce7`），约 **12.5%（1/8）**；CI/环境类问题（secret-scan 基线误报、镜像下载超时、E2E 一次时序抖动）另列，不计为产品缺陷。 |
| 评测通过率 | CI 集成 30/30；Real 按 `eval-protocol` 阈值 | **已实测**：CI **30/30**；完整 Real Gate **90/90**（`pass@1=1.0`、`pass^3=1.0`、0 flaky、0 不变量违例）；RAG Real **13/13**（四项 1.0、3/3 拒答）；数据见 `docs/eval/m6b-*.md`。 |
| 返工率 | 因需求/设计不清导致的返工任务数 / 总任务数 | **未采集**（未按任务建立返工台账）。可观察事实：范围在 M0 v0.2 定稿后未扩范围；review-fix 多为实现/安全缺陷而非需求返工。 |
| AI 自主完成率 | AI 独立完成、人类只 review 的任务比例 | **未按任务口径采集**。实际流程：AI（opencode/subagent 实现 + 主 Agent 编排/review/独立验证）完成绝大多数代码、测试、文档、评测与 CI；项目所有者负责范围/架构/安全取舍、最终验收签字与仓库所有者操作；未逐任务打标，不能给出可信百分比。 |

### 3.3 缺陷与 review 发现台账（回溯整理）

| # | 缺陷 / 发现 | 发现阶段 | 修复 / 证据 | 是否合并后暴露 |
|---:|---|---|---|---|
| 1 | Fixture `price_changed` chaos 在 token 绑定草稿前改价，错误绑定/错误 key 也会改价并写审计 | M1a 主 Agent review | 调整到 token 绑定 `payload_hash` + `idempotency_key` 匹配之后，补失败路径测试（`docs/handoff/M1a.md`） | 否（合并前） |
| 2 | 审批落库时序/重放语义：执行失败路径未置 `approval.decision=failed`、恢复重放可能误判、并发幂等保护不足 | M1b1 Review Finding 1 | `a24c72a`：统一 failed 语义、只读对账→同 jti 重签→正常处理、并发幂等测试（`docs/handoff/M1b1.md`） | 否（合并前） |
| 3 | Redis 限流 `hit()` 非原子（INCR 与 EXPIRE 分离） | M1b1 Review Finding 2 | M1b2 `ed684a3`：单个 Lua 脚本原子 INCR + TTL，补真实 Redis 测试 | 否（合并前） |
| 4 | 预算暂停后 resume 崩溃安全：DB 切换与 checkpoint/图执行之间崩溃可能不可恢复 | M2a Review Finding 1 | `4e92dd8`：同事务 `resume_pending` + planning 重试路径，补崩溃注入测试 | 否（合并前） |
| 5 | approve 成功落 `awaiting_payment` 后未发 `run.completed` 事件 | M2a Review Finding 2 | `4e92dd8`：仅在成功 approve 后发 `run.completed`（安全 payload），补顺序/排除路径测试 | 否（合并前） |
| 6 | PolicyQA 模型输出未严格校验三键（额外字段可被接受） | M4b1 主 Agent review-fix | 改为严格三键校验（缺失/额外字段 fail-closed 502），补测试与 ledger 断言 | 否（合并前） |
| 7 | 完整 Real 首轮预算指标口径错误：用跨预算窗口累计 `usage` 对比窗口限额，误报 6 个超限 | M6b 真实运行 | `319880d`：指标改用 `window_usage`（缺失回退 `usage`），补回归测试；未改 backend 预算语义/冻结阈值，重跑 90/90 gate passed | 否（合并前修复） |
| 8 | 异步创建瞬态 `awaiting_user_confirmation` 被 SSE 当稳定态提前 `done`、前端误显示 `stale` 卡死 | M7 真实录制（已在 `main` 存在，源于 M5b 状态映射） | `4a51ce7`：`_is_stable_projection` 仅对报价复检失败/审批 stale 视为稳定；前端瞬态不再映射 stale；后端/前端各补 1 条回归 | **是（合并后暴露，已修复）** |

另记非产品缺陷/环境观察：

- 首次 GitHub push `secret-scan` 失败：Linux/Python 3.12 下历史文档占位符误报 + 旧基线为 Windows 反斜杠路径；PR #1 在 Linux Python 3.12 容器重建 forward-slash 基线（52 条均审阅为占位/合成误报），修复后 CI 通过；非真实密钥泄漏。
- 镜像下载抖动：GitHub runner 访问清华源偶发超时，重试恢复；已在 workflow 顶层加 `UV_HTTP_TIMEOUT=120` / `UV_HTTP_RETRIES=5`。
- E2E 偶发时序：M6b 在 stale→reconfirm 步骤出现过一次一次性的时序抖动（立即复跑 PASS）；M7 未复现，保持观察，不隐藏。
- 首轮完整 Real 由评测工具自身指标 bug 拦截（#7）：评测工具也需要负路径测试与口径复核。

### 3.4 实际交付数据（可复核）

- Git 历史：截至 M7/README 合并 `a05f6a2`（2026-12-22）：**155 commits**（2026-12-11: 3、12-15: 64、12-16: 82、12-22: 6；M0–M6b 到签字 checkpoint `f705044` 为 149 commits），18 次合并；M8 文档/发布提交在其后追加。
- 评测证据：CI 30/30、Real 90/90、RAG Real 13/13；模型来源拆分 13×3 真实模型 / 7×3 `real_scripted` 确定性注入 / 10×3 无 LLM；`cost_cny=null`、`toctou_false_rejections=null` 诚实保留。
- 工程证据：Actions 7 个 job 均通过；M7 PR #2 `50849389786`、main `50850367107`、checkpoint `50852297126`、README PR #3 `50854661378`/`50855695653` 均 7/7 success。

## 4. 人工与 AI 的分工总结

### 4.1 AI 完成的模块

- Fixture 双平台商城、服务端幂等/条件提交/对账/chaos/审计与测试；
- 后端 FastAPI 组合根、状态机、LangGraph runtime、审批 gate/Tool Gateway、PolicyEngine、模型调用层/ledger、政策 RAG、SSE/评测摘要接口；
- 前端 React 单页工作台、审批卡、只读运行图、政策问答、评测只读表、SSE 客户端与测试；
- 30 条评测场景、CI/Real runner、冻结 gate、JSON/Markdown 报告、脱敏/敏感扫描；
- 单元/MySQL 集成/浏览器 E2E/布局/并发测试、Docker Compose、GitHub Actions、文档与 handoff、M7 呈现材料（视频/博客/演示脚本/录屏指南）。

### 4.2 人类（及独立复核）做了什么

- **项目所有者（人类）**：定目标与范围、关键取舍（安全 + 评估主线、不做项）、真实验收签字（2026-12-16）、GitHub 仓库创建/所有者操作；未在 Git 中单独记录人类直接改代码的 commit/行。
- **主 Agent（AI reviewer）**：逐里程碑 review 与独立复验，发现/修复多项真实缺陷（#1、#2、#4、#5、#6、#7、#8 等）；真实环境人工执行 Real Gate/RAG Real；在 M7 录制中发现并修复 SSE 瞬态 bug。
- **诚实说明**：AI 生成代码并非零错误；关键缺陷多由**独立验证/真实运行/负路径测试**发现。人类的核心价值在于范围克制、安全取舍、验收标准与最终责任，而不是逐行手写实现。

## 5. Review 中发现的真实缺陷（经验）

1. **安全边界问题往往在时序与重放里**：审批/幂等/恢复缺陷（#1、#2、#4、#7、#8）都不是“功能跑不通”，而是只在重放、并发、崩溃、跨状态窗口或真实慢调用时出现；失败路径测试、确定性 chaos 与真实模式验收不可省。
2. **评测工具本身会错**：#7 首轮 Real 90/90 断言全过却被 gate 拦下，根因是指标把累计 `usage` 对比窗口限额；修复口径而非放宽阈值，并补回归测试——这比一个“全绿数字”更有价值。
3. **Mock/快路径会掩盖状态映射问题**：#8 在脚本化 E2E 中几乎观察不到（创建瞬间完成），只在真实模型/真实 fixture 延迟下把 5 秒窗口暴露出来；真实运行与录屏也是测试。
4. **Secret scan 的平台差异是真实风险**：Windows Python 3.14 的 detector 静默漏报，Linux/Python 3.12 CI 才暴露历史占位符误报；最终以 Linux CI 与容器为准，基线需按 tracked files 生成并审阅。
5. **文档与口径也要代码化校验**：README/摘要/博客/发布说明中的数字必须能追溯到报告与 commit；不能把 90/90 写成 90 次真实 LLM 调用，不能把 null 写成 0。

## 6. 什么任务适合 AI、什么不适合

### 适合交给 AI
- 规格清晰、验收可机器检查的模块：状态机、API、校验器、测试、场景 YAML、报告、CI 配置。
- 重复但需要精确性的工作：跨层类型同步、契约测试、失败路径覆盖、文档整理、命令与证据汇总。
- 在明确安全不变量下的重构/修复：有回归测试、门禁与独立复验兜底。

### 不适合完全交给 AI
- **范围与取舍**：做什么/不做什么、为何不做真实站点/支付/多 Agent、何时冻结范围，需要人对风险与目标负责。
- **安全验收与最终签字**：AI 可以写测试与 review，但不能替代人类对风险接受与对外声明负责。
- **真实环境/真实密钥/真实模型验收**：必须由操作者显式执行与检查，不能让自动化在 CI 里偷偷调用真实 key。
- **含糊需求与跨系统政治/合规约束**：需要人澄清目标、边界与不可接受风险。
- **只靠 mock 的“真实感”判断**：真实延迟、网络、UI 时序需要真实栈验证或明确标注未验证。

## 7. 对“AI-Native 团队”的建议

1. **Spec 先行，范围写“不做什么”**：把范围冻结/变更规则写进合同与 backlog，避免 AI 无限扩展。
2. **让门禁可机器执行**：ruff/mypy/pytest/真实集成/敏感扫描/secret scan/负路径测试；冻结阈值改动需 ADR。
3. **独立验证角色不可省**：实现 AI 与 review/验证 AI（或人类）分离；真实运行证据优先于自述。
4. **Day 1 就建立指标采集**：PR 模板、标签、缺陷台账、coverage、review 评论、任务周期；否则最终只能写“未采集”（本项目教训）。
5. **密钥与真实调用纪律**：`.env` 绝不进 prompt/日志/报告；真实验收人工执行，CI 只用 fake/scripted。
6. **诚实标注与可追溯**：区分真实模型/确定性注入/无 LLM；null 不伪造；样本上限、失败与偏差如实记录。
7. **把 bug 当资产**：预算口径 bug、SSE 瞬态 bug、secret-scan 基线误报都写进报告与测试，形成组织记忆。
8. **小步 PR 要真的做到**：分支实现快不等于可审查；里程碑分支最终合并 diff 偏大，是下一项目应改进的流程问题。
9. **文档面向使用者**：公开仓库 README 从开源用户视角写问题/演示/架构/快速开始/限制；内部流程与个人材料放独立文档，不混入首页。

## 8. 结论

ProcurePilot 证明了：**AI 可以在强约束、强门禁、强验证下高效交付一个包含安全边界、真实浏览器、RAG、评测与部署的完整 Agent 项目**；但它不是“AI 全自动开发”的证明。真正决定质量的是：明确的范围与安全不变量、可执行的测试/评测门禁、独立复验、真实环境验收，以及对未采集数据与失败经历的诚实记录。
