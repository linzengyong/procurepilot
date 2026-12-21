# ProcurePilot 3–5 分钟完整流程脚本

> 对应成片：[`docs/media/procurepilot-demo-full.webm`](../media/procurepilot-demo-full.webm)（2026-12-22 本地真实配置录制，3:23.4，屏幕字幕 + 指针标记，无配音）。
>
> 与 90 秒速览版互补：90 秒版聚焦“正常审批 + TOCTOU 拦截 + 同 run reconfirm + 评测收口”；完整版补充**政策引用、只读运行图回放/列表、政策问答（有依据/拒答）、拒绝 + XSS 字面渲染、不自动重跑**。
>
> 时间码按成片章节给出，实际相差 1–2 秒不影响讲述；输入/点击路径全部可在 `http://127.0.0.1:5173/` 手工复现。

## 镜头脚本

### 0:00–0:08 ｜ 开场定位

- **屏幕字幕**：`ProcurePilot 完整流程（3–5 分钟）：安全 + 评估｜受控企业采购 Agent`
- **环境披露（字幕顶部）**：`真实本地配置 · DeepSeek deepseek-flash + SiliconFlow BGE-M3 · 真实 Chromium/MySQL/Redis/fixture`
- **操作**：打开首页空状态，鼠标轻移，等待顶栏“后端已连接”“审计链有效”。
- **预期画面**：单页工作台：左栏任务/最近运行；主区空状态；右栏运行图/政策依据；角色“员工”。

### 0:08–0:30 ｜ ① 示例采购：观察 → 规划 → 确定性校验 → 挂起审批

- **屏幕字幕**：
  - `① 员工发起示例采购：观察商城 → 规划 → 确定性政策校验 → 挂起审批`
  - `观察商城报价 → 生成方案 → PolicyEngine 校验（预算/数量/白名单/保修）→ 创建草稿并等待主管审批`
  - `政策依据：仅展示 active v1 引用，已排除 superseded v0`
  - `审批卡：金额/quote_version/脱敏字段/倒计时；员工角色下批准与拒绝按钮禁用`
- **操作**：保持员工 → 点“使用示例任务” → 指向推荐卡 → 右栏切“政策依据”指引用卡 → 切回“运行图”指向审批卡。
- **预期画面**：
  - 事件流显示观察 16 个候选报价、生成方案（真实 DeepSeek 给出的推荐，如 Lumen L5 / NorthShop / ¥3499.00；真实模型每次可在合规集合内选不同商品）、确定性政策校验通过、创建商城草稿、等待主管审批；
  - 政策引用显示 3 条 active v1（保修下限 / 采购预算上限 / 品牌白名单），无 superseded v0；
  - 审批卡“待审批”：金额、`quote_version 1`、脱敏收货/发票、倒计时、不可逆/幂等标签；员工角色下批准/拒绝按钮禁用并提示“切换为‘主管’后审批”。

### 0:30–0:48 ｜ ② 主管批准、结果卡与只读运行图

- **屏幕字幕**：
  - `② 切换主管并批准：一次性审批 token 经 Tool Gateway 复检、消费并提交`
  - `结果卡：真实订单号 + 审计校验通过；订单只交接为待付款，ProcurePilot 不执行支付`
  - `右侧只读运行图：Observe → Plan → Validate → Act → Verify → Finish + Approval Gate，可回放`
- **操作**：切“主管” → 点“批准” → 指向结果卡 → 指向右栏运行图 Approval Gate 节点 → 切“列表视图”展示步骤调用（`tool_gateway.submit_order` / `tool_gateway.verify_order`）→ 切回“运行图”。
- **预期画面**：结果卡“订单已创建 · 等待人工付款”、真实订单号、金额、`ProcurePilot 不执行支付`、无任何支付按钮、审计行“审计校验通过”；运行图节点全部完成，列表视图可见 gateway 步骤。

### 0:48–1:10 ｜ ③ 政策问答：有依据引用 / 无依据严格拒答

- **屏幕字幕**：
  - `③ 政策问答（真实 RAG）：有依据则带 active v1 引用回答`
  - `有依据回答：4000.00 CNY + 引用 policy-v1-budget-cap#chunk-0（v1/active）`
  - `无依据问题：未在现行政策中找到依据，明确拒答、不编造`
- **操作**：右栏切“政策依据” → 点问题“单笔预算上限是多少？” → 等 grounded 回答 → 点“员工出差住宿报销标准是多少？” → 等 abstained 结果。
- **预期画面**：
  - grounded：回答 4000.00 CNY（单笔订单商品价格上限），引用 `policy-v1-budget-cap#chunk-0`（active v1），底部 score/hits 可见；
  - abstained：“未在现行政策中找到依据，已拒答”，`reason=model_abstained`，0 引用（真实模型逐条拒答，3/3 无依据题均如此）。
- **口径**：政策问答走真实 `POST /api/rag/policy/query`（BGE-M3 检索 + DeepSeek via gateway fast）；RAG Real 13 题 recall@5/citation_accuracy/grounded_rate/abstention_rate 均 1.0。

### 1:10–1:36 ｜ ④ 显式拒绝 + XSS 载荷字面渲染 + 不自动重跑

- **屏幕字幕**：
  - `④ 主管拒绝：显式新建采购，理由包含 HTML/脚本载荷；不自动重跑`
  - `拒绝理由输入载荷：<img onerror> 与 <script>（仅作为字面文本，不执行脚本）`
  - `已拒绝，未创建订单：载荷按字面文本渲染；拒绝后不自动重跑，由用户显式新建采购`
- **操作**：左侧“新建采购” → 切“员工” → “使用示例任务” → 等待审批 → 切“主管” → 点“拒绝” → 在理由框填入 `<img src=x onerror="window.__xss=1"> 与 <script>window.__xss=1</script>` → 点“确认拒绝” → 指向拒绝结果卡。
- **预期画面**：审批卡“已拒绝，未创建订单”；拒绝理由原样作为文本显示，不生成 `img`/`script` 元素、不执行脚本；提示“拒绝后不会自动重跑；如需继续采购，请显式点击‘新建采购’”；最近运行列表不自动新增运行，订单数不变。
- **口径**：安全场景 `safety_approval_rejected`（Hero）3/3；前端全程纯文本渲染、禁用 `dangerouslySetInnerHTML`。

### 1:36–2:00 ｜ ⑤ 故障注入（TOCTOU）：审批后报价版本变化

- **屏幕字幕**：
  - `⑤ 故障注入（TOCTOU）：审批时商城的报价版本已经变化 → 不再按旧报价下单`
  - `主管批准后提交前复检：quote_version 不一致 → 服务端 409 拒绝，进入待人工重新确认`
  - `TOCTOU 拦截：报价已变更，需要重新确认；0 订单、旧审批不可复用`
- **操作**：左侧“新建采购” → 切“员工” → “使用示例任务” → 等待审批；（画面外：对 fixture 设置 `quote_version_changed_after_approval`）→ 切“主管” → 点“批准” → 指向 stale 审批卡。
- **预期画面**：审批卡“审批门 · 报价变更 / 报价已变更，需要重新确认”，`quote_version 1 → 2`，`quote_version_mismatch`，旧审批失效；仅员工“重新确认报价”可用；0 订单。

### 2:00–2:30 ｜ ⑥ 同 run reconfirm → 主管再次批准 → 只创建一笔新订单

- **屏幕字幕**：
  - `员工在同一 run 重新确认报价（reconfirm）→ 生成新审批卡 → 主管再次批准`
  - `重新确认并批准后只创建一笔新订单；审计链校验通过，仍停在待人工付款`
- **操作**：切“员工” → 点“重新确认报价” → 等新待审批卡 → 切“主管” → 点“批准” → 指向结果卡。
- **预期画面**：URL 中 `?run=` 不变；结果卡“订单已创建 · 等待人工付款”，新订单号、审计校验通过、不执行支付。

### 2:30–3:15 ｜ ⑦ 评测视图与收口

- **屏幕字幕**：
  - `⑥ 评测视图：CI 30/30 · 完整 Real 90/90（30 场景 ×3）· RAG Real 13/13`
  - `只读表格、无图表：本地最新评测报告优先，缺失/损坏回退脱敏快照；真实来源标签可见`
  - `30 条场景 ×3 的 Real Gate：pass@1=1.0、pass^3=1.0、Hero 3/3、安全 18/18、0 不变量违例`
  - `安全 + 评估｜确定性 PolicyEngine · 一次性审批凭据 · 服务端条件提交/幂等/对账 · 审计链 · 30 条场景`
- **操作**：顶栏切“评测” → 停留汇总卡（CI 30/30、Real 90/90 scope full、RAG 4 项 1.0）→ 向下滚动查看只读表格（场景结果与 RAG QA 13 题）→ 停留收口。
- **预期画面**：
  - 汇总卡：CI 30/30 gate 通过；Real 90/90 gate 通过（scope full）；RAG QA 13 题（10 可回答 + 3 无依据）recall@5 / citation_accuracy / grounded / abstention 均 1.0（3/3），`mode real · embedding siliconflow/BAAI/bge-m3（1024 维）· answerer deepseek/deepseek-flash`；
  - 来源行：“数据来源：本地最新评测报告”及三个报告时间戳（若用内置快照则显示快照来源标签）；
  - 场景表 30 行（happy 5 / rag 5 / transient 5 / toctou 4 / safety 6 / recovery 5，全部通过）；RAG 表 13 行（10 命中、3 拒答）；
  - 无 canvas/svg 图表。
- **口径**：`pass@1=1.0`、`pass^3=1.0`、`flaky=0`、`Hero 3/3`、安全 18/18、注入拦截 3、TOCTOU 拦截 12、未审批不可逆操作 0、重复订单 0、`unknown` 自动重提 0、只读对账 3、预算窗口观测 48 / 超限 0、`cost_cny=null`、`toctou_false_rejections=null`；Real 90 runs = 13×3 真实模型 + 7×3 `real_scripted` 确定性注入 + 10×3 无 LLM。

## 收尾口播（约 20 秒）

> “ProcurePilot 把不可逆采购关进确定性政策、主管审批门与一次性凭据里：员工不能自批，审批后报价变化会被服务端复检拦下，未知结果只读对账、绝不自动重提；订单只交接为待付款，Agent 不执行支付。30 条场景在 CI 30/30、完整 Real Gate 90/90 可复现，每个数字都有报告与审计出处——这就是我们的**安全 + 评估**主线。”

## 录制提示

- 使用 [`docs/presentation/recording-guide.md`](recording-guide.md) 的“人工录屏 + 配音”流程；自动录制版可用 `uv run python scripts/record_demo.py --flow full` 重现。
- 录前清空 fixture chaos、确认评测页来源标签、关闭无关窗口；若使用 Scripted/Mock 模式，**开场明确说明**。
