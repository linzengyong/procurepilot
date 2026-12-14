# n8n AI-Native DevOps 门禁（Post-MVP / Optional）

> 状态：**Post-MVP / Optional**，不进入 MVP Done，不进入 required check。
> 定位：n8n 是外部 **advisory** 门禁/报告层，不是 Agent 运行时，也不是 CI 的真相源。
> 决策见 `docs/adr/0002-n8n-devops-gate.md` 与 `docs/adr/0004-extension-seams-mcp-n8n.md`。

## 目标（Post-MVP）

```
GitHub PR event / 定时轮询
  → 读取 PR 元数据、CI 与 eval 报告
  → DeepSeek 生成风险摘要（可选）
  → PR 评论 + 标签 gate:pass / gate:fail
  → 人 approve / merge（GitHub Actions required check + 人工审批）
```

## 边界

- **合并门禁** = GitHub Actions required check + 至少 1 个人工 approve。
- n8n **advisory**：只评论/标签/摘要；n8n 挂了不影响合并。
- n8n 不执行 PR 代码；不自动合并/不自动 approve。
- 不放宽 `AI Code Review` 的 required check 逻辑到 n8n；Actions 自身 fail-closed。
- 默认本地**定时轮询**；公网 webhook 为可选升级（需反代 + secret + HMAC）。
- MVP 只在 backend 预留 `AutomationEventSink`（Null/JSONL）与 `eval/report.json` 契约；**不安装 n8n、不提交 workflow**。

## 已有工作流审计（2026-08-17，`D:\deepseek-harness-workspace`）

已有资产：

- `n8n-pr-gate-workflow.json`：15 节点，定时轮询版
- `n8n-PR门禁-经验总结.md`：踩坑与部署记录
- `PR门禁操作清单.txt`：操作步骤（**含明文凭据，禁止入库/复制**）
- `n8n-python/`：自定义 n8n Python 镜像（官方镜像无 Python runner）

现有链路（已跑通，Post-MVP 可复用）：

```
Schedule Trigger（10 分钟）
  → GitHub API 拉 open PR
  → 标准化 → 过滤 base=master → 按 head_sha 去重
  → 拉 PR files → 组装 diff（≤30k）
  → DeepSeek JSON 审核（仅严重 bug/安全漏洞判 fail）
  → 解析 → 评论 PR
  → 触发 GitHub Actions ai-gate.yml（workflow_dispatch）
  → Actions 创建 "AI Code Review" check-run
  → ruleset 要求该 check 通过才能 merge
```

### 复用决策（Post-MVP）

| 项 | 决定 | 原因 |
|---|---|---|
| 双层门禁 | 复用 Actions check-run + ruleset | 已验证；n8n 只做评论/标签 |
| 触发方式 | 本地轮询；公网可选 webhook | localhost 无法接 GitHub webhook |
| Code 节点 | Python → JavaScript | 官方 n8n 镜像无 Python runner；JS 可移植 |
| 仓库/分支 | 参数化，默认 `main` | 现有工作流硬编码 `pr-gate-test`/`master` |
| 审批 | 至少 1 个人工 approve | 现有 ruleset 允许 0 approval |
| 审核范围 | 严重 bug/安全漏洞才 fail；风格建议不阻断 | 复用现有 prompt 原则 |
| 确定性检查 | 加 secret scan、禁改文件、缺失测试、eval 变化 | 不能只靠 LLM 门禁 |
| 评测结果 | 拉取 eval artifact，评论展示指标/delta | 体现 Agent 项目特性 |
| PR 标签 | `gate:pass` / `gate:fail` | 可检索、可演示 |
| 凭据 | n8n credential store | 不入库、不写 workflow JSON |

### 必须记住

- `PR门禁操作清单.txt` 含明文凭据：项目所有者确认未泄露；仍不得复制进仓库。
- n8n 使用 **Sustainable Use License（fair-code）**，不是 OSI 开源；不把 n8n 本体打包进 MIT 仓库。
- 不把 n8n 作为业务编排器；不接采购主流程。

## 本机环境（供 Post-MVP 参考）

项目所有者本机已有 Docker 版 n8n（`http://localhost:5678`）和自定义 `n8n-python:2.34.6` 镜像。Post-MVP 若改 JS 节点，可直接用官方镜像。

```bash
docker run -it --rm \
  --name procurepilot-n8n \
  -p 127.0.0.1:5678:5678 \
  -v procurepilot_n8n_data:/home/node/.n8n \
  -e N8N_HOST=localhost \
  -e N8N_PORT=5678 \
  -e N8N_PROTOCOL=http \
  -e WEBHOOK_URL=http://localhost:5678/ \
  n8nio/n8n
```

公网演示必须加反代、HTTPS、basic auth、webhook secret、IP allowlist。

## 验收（Post-MVP，不进 MVP Gate）

- 测试 PR 触发 → 评论含 CI/评测摘要 + 风险点。
- 故意失败 → `gate:fail` 评论/标签；人工仍可决定。
- 无密钥入库；n8n 挂了不影响 CI/合并。
- 不依赖 n8n 时，GitHub Actions + 人工审批独立完成门禁。
