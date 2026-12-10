# n8n AI-Native DevOps 门禁（Should，M7+）

> 定位：n8n 是**外部编排/报告层**，不是 Agent 运行时，也不是 CI 的唯一真相源。
> 详细决策见 `docs/adr/0002-n8n-devops-gate.md`。

## 目标

用 n8n 搭一个简化版 DevOps 门禁：

```
GitHub PR event
  → n8n Webhook（校验 secret）
  → 读取 PR 元数据 / GitHub Actions 检查结果
  → 触发或读取质量门禁
  → 拉取 eval 报告
  → DeepSeek 生成风险摘要（可选）
  → PR 评论 + 标签 gate:pass / gate:fail
  → 人 approve / merge
```

## 已有工作流审计（2026-08-17，`D:\deepseek-harness-workspace`）

已有资产：

- `n8n-pr-gate-workflow.json`：15 节点，定时轮询版
- `n8n-PR门禁-经验总结.md`：踩坑与部署记录
- `PR门禁操作清单.txt`：操作步骤（**含明文凭据，禁止入库/复制**）
- `n8n-python/`：自定义 n8n Python 镜像（官方镜像无 Python runner）

现有链路（已跑通）：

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

### 复用决策

| 项 | 决定 | 原因 |
|---|---|---|
| 双层门禁 | **复用** | n8n 审核 + Actions check-run + ruleset，已被验证 |
| 触发方式 | 本地轮询；公网可选 webhook | localhost 无法接 GitHub webhook |
| Code 节点 | **Python → JavaScript** | 官方 n8n 镜像无 Python runner；JS 可移植，免自定义镜像 |
| 仓库/分支 | 参数化，默认 `main` | 现有工作流硬编码 `pr-gate-test`/`master` |
| 审批 | **要求 1 个人工 approve** | 现有 ruleset 允许 0 approval，AI 不能是唯一审批人 |
| 审核范围 | 严重 bug/安全漏洞才 fail；风格建议不阻断 | 复用现有 prompt 原则 |
| 确定性检查 | **新增** secret scan、禁改文件、缺失测试、eval 变化 | 不能只靠 LLM 门禁 |
| 评测结果 | **新增** 拉取 eval artifact，评论里展示指标/delta | 让门禁体现 Agent 项目特性 |
| PR 标签 | **新增** `gate:pass` / `gate:fail` | 可检索、可演示 |
| n8n 故障 | fail closed + 评论 | required check 缺失时 PR 不可合并 |

### 必须修的问题

- 现有 `PR门禁操作清单.txt` 含明文 GitHub PAT / DeepSeek key → **立即 revoke/rotate，删除明文**。
- 硬编码 `linzengyong/pr-gate-test` → 参数化。
- `base_ref == master` → 默认 `main`，可配置。
- Python Code 节点 → JS，避免依赖自定义镜像。
- ruleset 的 Required approvals=0 → 至少 1 个人工 approve。
- 只靠 LLM 审核 → 加确定性检查 + CI/eval 摘要。

## 本机环境

项目所有者本机已有 Docker 版 n8n。推荐用独立 compose profile，避免和主 compose 耦合：

```bash
# 示例：只起 n8n（端口绑定 localhost）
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

生产/公网演示必须加反代、HTTPS、basic auth、webhook secret、IP allowlist。

## 导入工作流

1. 在 n8n 中创建 credentials：
   - GitHub PAT（repo / pull_request / checks 读权限；如需评论/标签则加 issues/write）
   - DeepSeek API key（可选，用于风险摘要）
2. 导入 `workflows/pr-quality-gate.json`（脱敏版本；M7+ 提供）。
3. 配置 Webhook secret；GitHub webhook 指向 n8n URL。
4. 在一个测试 PR 上验证：评论/标签/失败路径。

## 节点清单（草案）

| 节点 | 作用 |
|---|---|
| Webhook | 接收 GitHub `pull_request` 事件 |
| Code / Crypto | 校验 `X-Hub-Signature-256` |
| GitHub | 读取 PR 文件、检查结果、标签 |
| HTTP Request | 触发/读取 GitHub Actions `quality-gate` |
| Wait / IF | 轮询检查状态，超时失败 |
| HTTP Request | 下载 eval JSON artifact |
| DeepSeek | 生成 diff 风险摘要（可选） |
| GitHub | 创建/更新 PR 评论 |
| GitHub | 添加 `gate:pass` / `gate:fail` 标签 |
| Error Trigger | 失败告警 + 审计日志 |

## 安全

- GitHub token / DeepSeek key 只放 n8n credential store，**不入库**。
- Webhook secret 必填；校验 HMAC。
- 只绑定 localhost；公网需反代 + auth + allowlist。
- 不在 n8n 容器里执行 PR 代码；需要运行时走 GitHub Actions runner。
- n8n 不自动合并/approve。

## License

n8n 使用 **Sustainable Use License（fair-code）**，不是 OSI 开源。  
本项目 MIT 只覆盖自己的代码/workflow JSON；**不把 n8n 本体打包进仓库**。使用时请遵守 n8n license。

## 验收

- 测试 PR 触发 → 评论含门禁结果 + eval 摘要 + 风险点。
- 故意失败 → `gate:fail`，不合并。
- 无密钥入库。
- 没有 n8n 时，GitHub Actions 仍能独立完成 CI。
