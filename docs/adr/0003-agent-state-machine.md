# ADR 0003：Agent 状态机、审批边界与恢复语义

- 状态：Accepted（M0 v0.2）
- 日期：2026-12-15
- 决策人：项目所有者 / opencode

## 背景

原合同里出现了 `awaiting_approval`、`awaiting_payment`、`unknown`、`completed` 等状态，但没有统一枚举、迁移条件和终态约束。M1 的“填单 → 审批 → 提交 → 验证”和 M2 的“真实 DeepSeek 完成采购”都依赖审批/对账，而审批 gate 又排在 M3，导致 M1/M2 无法验收或必然返工。

## 决策

### 1. 状态枚举

**任务状态（TaskState）**：

```
planning
  → awaiting_user_confirmation
  → awaiting_approval
  → executing
  → (unknown → reconciling)
  → awaiting_payment
  → completed

旁路终态：rejected / failed / paused_budget / cancelled
```

| 状态 | 含义 | 允许的下一步 |
|---|---|---|
| `planning` | 解析需求、检索政策、收集候选 | `awaiting_user_confirmation` / `failed` / `paused_budget` |
| `awaiting_user_confirmation` | 等待员工确认型号/数量 | `awaiting_approval` / `cancelled` / `failed` |
| `awaiting_approval` | 等待主管审批不可逆动作 | `executing` / `rejected` / `cancelled` |
| `executing` | 执行已批准的动作（含浏览器操作） | `unknown` / `awaiting_payment` / `completed` / `failed` |
| `unknown` | 不可逆提交已发出但结果未知 | `reconciling`（**禁止**直接回 `executing` 重提） |
| `reconciling` | 只读对账中 | `awaiting_payment` / `completed` / `failed`；fixture 幂等且确认未生效时可同 key 重试 |
| `awaiting_payment` | 订单已创建并验证，等待人工付款 | `completed`（外部确认付款） |
| `completed` | 任务完成（订单已验证；或无需付款的任务完成） | 终态 |
| `rejected` | 审批被拒 | `planning`（用户要求替代方案）或 `cancelled` |
| `failed` | 不可恢复失败 | 终态 |
| `paused_budget` | 预算/时间耗尽，已保存 checkpoint | 恢复后 `planning`/`awaiting_approval`/`reconciling` |
| `cancelled` | 用户取消 | 终态 |

**运行状态（RunStatus，用于 API/SSE）**：`running` / `paused` / `completed` / `failed` / `cancelled`。
`TaskState` 是业务状态，`RunStatus` 是接口状态；二者通过映射表转换，SSE 事件必须带 `task_state`。

### 2. 硬不变量

1. **只有订单已验证存在才是 `completed`**；`awaiting_payment` 是 Agent 的成功交接态，不代表已付款。
2. `unknown` **不能直接执行不可逆提交**；必须先只读对账。
3. 审批被拒（`rejected`）**不能执行**被拒动作。
4. 审批 token 一次性、绑定 `run_id/action/payload_hash/quote_version/amount/expires_at`；由 Tool Gateway 校验，fixture 服务端复核（见 `docs/design/security-contract.md`）。
5. LangGraph `interrupt()` 只是流程挂起机制，**不是安全边界**；安全边界 = PolicyEngine + Tool Gateway 审批凭据 + fixture 服务端条件提交/原子幂等 + 审计。
6. 恢复运行时：
   - 浏览器会话不保证恢复，必须重新 `observe`；
   - 若上次停在 `unknown`，先 `reconciling`，禁止重放提交；
   - checkpoint 只恢复任务状态与预算，不恢复页面状态。
7. 任何路径不得把失败/未知包装成 `completed`。

### 3. M1–M3 边界

| 里程碑 | 审批/幂等实现 | 验收 |
|---|---|---|
| M1 | **Headless 审批 stub**：后端 API/CLI 生成一次性 approval token；fixture 服务端校验 token + 幂等键 + 草稿版本；脚本化模型 | 无/错/过期审批被拒；重复提交只产生一单；审批后价格变化 409 |
| M2 | 复用 M1 的 stub；真实 DeepSeek `deepseek-flash` 跑多步 loop | “真实模型完成采购（带 headless 审批人）” |
| M3 | 替换为 LangGraph `interrupt()` + 审批卡 UI；同一套状态/凭据/审计语义 | 拒绝/批准/超时/未知结果对账可演示 |

M3 只替换“挂起/展示”层，不改变状态机和 fixture 安全契约。

### 4. Checkpointer 选型

- 使用 **`langgraph-checkpoint-mysql` v3.0.0**（MIT，PyPI）作为 LangGraph checkpointer；异步实现优先 `AsyncMySaver` / `AIOMySQLSaver`。
- MySQL 版本使用 **8.4 LTS**（要求 ≥ 8.0.19；注意 MySQL ≥ 9.6 的 MD5 生成列兼容问题）。
- checkpoint 表与业务表同库不同表；首次启动/迁移调用 `.setup()`（或 Alembic 管理）。
- 不自研 checkpointer；如后续换 Postgres，替换 saver 实现，不改状态机。

## 后果

- M1 即可验收安全闭环，不依赖 M3 UI。
- M1/M2/M3 共享同一套状态/幂等/审批 token 契约，避免返工。
- `unknown` 与 `awaiting_payment` 语义清晰，评测可断言。
- 需要 M1 就实现 fixture 的幂等表、审批 token 校验和 headless 审批 API（原计划这些在 M3，工作量前移）。
- 需要引入 `langgraph-checkpoint-mysql` 依赖并验证 MySQL 8.4 兼容性（M2 完成）。

## 未决

- 真实商户无 `idempotency_key`/对账 API 时的 `unknown` 处理：只读查单，查不清进入 `needs_human`，绝不自动重提；在安全契约中写明。
- 是否支持 `rejected → planning` 自动替代方案：MVP 先要求用户显式发起，避免 Agent 绕过拒绝。
