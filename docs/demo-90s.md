# ProcurePilot 90 秒演示脚本（M7 版）

> 主线：**安全 + 评估**。受控采购 Agent 在确定性政策约束下观察商城 → 规划 → 校验 → 请求审批；员工不能自批，审批前不产生订单；审批后报价变化会被服务端复检拦截并要求同 run 重新确认；订单创建后只交接为待付款，**ProcurePilot 不执行支付**；最后用评测视图收口“安全与评估可量化”。
>
> 当前对应成片：[`docs/media/procurepilot-demo-90s.webm`](media/procurepilot-demo-90s.webm)（2026-12-22 本地真实配置录制，1:31.5，屏幕字幕 + 指针标记，无配音）。
> 3–5 分钟完整流程见 [`docs/presentation/demo-full-flow.md`](presentation/demo-full-flow.md) 与 [`docs/media/procurepilot-demo-full.webm`](media/procurepilot-demo-full.webm)。

## 0. 前置与启动（演示前完成，不照读）

### A. 自动化无 key 验收（推荐用于彩排/回归；完全离线，不读 `.env`，不联网）

```powershell
uv run python scripts/check_frontend_e2e.py
```

- 临时 SQLite 后端 + 临时 SQLite fixture + 确定性 scripted provider + fake embedding + 临时 Chroma + Vite dev（5173）+ 真实 headless Chromium；自动走完批准/拒绝不自动重跑 + XSS 字面渲染/stale reconfirm/刷新恢复/政策问答/评测 30+13 并生成 `data/frontend-review/m6a/e2e-*.png`（gitignored）。
- 退出码 0 即 PASS；控制台只输出脱敏摘要，不打印 key/secret/token/PII；结束时清理临时目录/服务/浏览器/线程。

### B. 现场真实配置（由操作者在本机自行配置；文档与仓库绝不写真实 key）

- 真实 key 仅由操作者经环境变量或本地 `.env` 提供给 backend/fixture 的 Settings（`.env` 不入库、不展示、不打印）；也可在彩排时使用受控 scripted/mock 配置，**若使用脚本化模型/离线回答器，演示时必须明确说明“当前为 Scripted/Mock 模式”**，不冒充真实模型。
- 基础设施（本地 MySQL 8.4 / Redis 7 / Chroma；显式占位 `APPROVAL_SIGNING_SECRET`/`FIXTURE_ADMIN_TOKEN`，fixture 与 backend 同 secret、`FIXTURE_DEV_MODE=false`；具体配置方法见 [`infra/README.md`](../infra/README.md)）：

```powershell
docker compose -f infra/docker-compose.yml up -d mysql redis
# 1) fixture（8100，独立 schema/库；操作者按环境变量自行配置）
uv run uvicorn fixture.main:app --host 127.0.0.1 --port 8100
# 2) backend（8000；经 Settings/env 加载配置，先迁移）
uv run alembic upgrade head
uv run uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
# 3) frontend（5173；Vite dev proxy 将 /api 与 /healthz 代理到 127.0.0.1:8000）
cd frontend; npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

- 打开 `http://127.0.0.1:5173/`；顶栏等待“后端已连接”与“审计链有效”。全程只创建订单并停留在 `awaiting_payment`，**没有支付按钮/不执行支付**。
- 本地真实报告就绪时（`data/eval-reports/m6a-main-ci`、`m6b-real`、`m6b-rag-real`，均 gitignored），评测页来源显示“本地最新评测报告”：CI 30/30、Real 90/90（scope full）、RAG Real 13 题；缺失/损坏时回退内置脱敏快照并明确标注来源。

### C. 自动录屏（可选，产出带字幕/指针的 WebM）

```powershell
# 本地服务已启动；fixture admin token 由环境变量或 Settings 读取（不打印）
uv run python scripts/record_demo.py --flow 90s
```

- 输出到 `data/frontend-review/m7/`（gitignored）：`procurepilot-demo-90s.webm`、每场景干净截图与 `meta.json`；完整步骤见 [`docs/presentation/recording-guide.md`](presentation/recording-guide.md)。
- 录制脚本使用真实页面与真实后端（当前本地配置）；字幕中的环境标签可配置，默认明示“真实本地配置 · DeepSeek deepseek-flash + SiliconFlow BGE-M3 · 真实 Chromium/MySQL/Redis/fixture”。如用离线/脚本模式录制，请显式改为“离线 Scripted 模式”。

## 1. 90 秒分段脚本（与成片一致）

### 0–6 秒｜开场与一行定位

- **讲稿**：“这是 ProcurePilot，企业采购的有界浏览器 Agent。左侧是任务与最近运行，中间是任务流，右侧是只读运行图与政策依据；主线是安全 + 评估。”
- **点击路径**：打开 `http://127.0.0.1:5173/`，不点击。
- **预期画面**：空状态；顶栏“后端已连接”“审计链有效”；角色“员工”；单页工作台；底部提示“受控采购 · 不执行支付”。

### 6–28 秒｜示例任务、实时进度与员工不能自批

- **讲稿**：“员工发起示例采购。系统异步启动，事件流实时返回每一步：观察商城报价、生成方案、确定性 PolicyEngine 校验、创建草稿并挂起审批门；批准前不会创建订单。”
- **点击路径**：保持“员工” → 点击主区“使用示例任务”；鼠标指向推荐卡与审批卡。
- **预期画面**：
  - URL 变成 `?run=run_...`；步骤流逐步出现（观察 16 个候选报价 → 方案 → 政策校验通过 → 创建草稿 → 等待主管审批）；
  - 推荐卡显示真实模型给出的推荐（如 Lumen L5 / ¥3499.00，**真实模型每次可能选不同合规商品**；离线 E2E 固定为 Aurora A1 / ¥3299.00）与政策引用 chip；
  - 审批卡“需要主管审批 · 提交采购订单”：金额、`quote_version 1`、脱敏收货/发票字段、倒计时；员工角色下批准/拒绝按钮禁用并提示“切换为‘主管’后审批”。

### 28–40 秒｜主管批准与结果卡（不执行支付）

- **讲稿**：“切到主管批准。后端签发一次性审批 token，经 Tool Gateway 提交前复检并提交给 fixture，再做只读校验；结果卡是真实订单号与审计校验通过，明确不执行支付。”
- **点击路径**：顶栏切“主管” → 审批卡点“批准”。
- **预期画面**：结果卡“订单已创建 · 等待人工付款”、真实订单号 + 金额；提示“ProcurePilot 不执行支付”且无支付按钮；审计行“审计校验通过 · 后端 /api/audit/verify 校验通过”；右侧运行图 Approval Gate 已完成。

### 40–62 秒｜故障注入：审批后报价版本变化（TOCTOU 拦截）

- **讲稿**：“再发起一单。审批前，商城的报价版本发生变化——这是典型的 TOCTOU。主管点击批准后，Tool Gateway 提交前复检发现 `quote_version` 不一致，服务端条件提交拒绝；页面显示‘报价已变更，需要重新确认’，旧审批失效，没有创建订单。”
- **点击路径**：左侧“新建采购” → 切“员工” → “使用示例任务” → 等待待审批卡 →（后台对 fixture 设置 `quote_version_changed_after_approval` 故障注入，画面外）→ 切“主管” → 点“批准”。
- **预期画面**：审批卡变为“审批门 · 报价变更 / 报价已变更，需要重新确认”（待确认），显示 `quote_version 1 → 2`、变更原因 `quote_version_mismatch`；按钮仅员工“重新确认报价”可用；0 订单。

### 62–82 秒｜同 run 重新确认 → 主管再次批准

- **讲稿**：“员工在同一 run 里重新确认当前报价，生成新的审批卡；主管再次批准，这次只创建一笔新订单，审计链校验通过，订单仍停在待人工付款。”
- **点击路径**：切“员工” → 点“重新确认报价” → 等新审批卡（待审批）→ 切“主管” → 点“批准”。
- **预期画面**：同一 `?run=` 不变；结果卡“订单已创建 · 等待人工付款”、新订单号、审计校验通过；“ProcurePilot 不执行支付”。

### 82–92 秒｜评测视图收口

- **讲稿**：“最后看评测：CI 30 条场景全部通过；完整 Real Gate 是 30 条场景 ×3 共 90/90，`pass@1` 和 `pass^3` 都是 1.0；RAG Real 13 题四项指标 1.0，3 条无依据题全部严格拒答。表格只读、无图表，来源是本地最新报告或脱敏快照。”
- **点击路径**：顶栏切“评测”。
- **预期画面**：评测结果页：CI **30/30** gate 通过、完整 Real **90/90**（scope full）gate 通过、RAG QA **13 题**四项 1.0（3/3 拒答）；来源行“数据来源：本地最新评测报告”或“内置示例快照（已验证结果摘要，本地暂无评测报告）”；30 行场景表 + 13 行 RAG 表；无 canvas/svg 图表。

### 收尾一句（可照读）

> “ProcurePilot 把不可逆采购关进确定性政策、主管审批门与一次性凭证里，审批后状态变化会被复检拦下，未知结果只读对账、不重复下单；订单只停在待付款。30 条场景在 CI 30/30、完整 Real Gate 90/90 可复现——这就是我们的**安全 + 评估**主线。”

> 口径提醒：90/90 由 13 条场景×3 真实模型（39 runs）+ 7 条 `real_scripted` 确定性故障/攻击注入×3（21 runs）+ 10 条不调用 LLM 的确定性场景×3（30 runs）组成，**不是 90 次真实 LLM 调用**；`cost_cny=null` 因单价未配置，不是“零成本”；`toctou_false_rejections=null` 因无可靠 oracle，不是“零误拒”。

## 2. 3–5 分钟完整流程

完整流程包含：工作台空状态 → 示例任务与推荐/政策引用 → 只读运行图回放与列表视图 → 政策问答（有依据 `4000.00 CNY + policy-v1-budget-cap#chunk-0` / 无依据严格拒答）→ 显式新建 + 主管拒绝并填写含 HTML/脚本载荷的理由（字面渲染、不执行、不自动重跑）→ TOCTOU 故障注入 → 同 run 重新确认并批准 → 评测视图 30/90/13。

- 讲稿/点击路径/预取画面：[`docs/presentation/demo-full-flow.md`](presentation/demo-full-flow.md)
- 视频：[`docs/media/procurepilot-demo-full.webm`](media/procurepilot-demo-full.webm)

## 3. 演示前 60 秒检查清单

- [ ] 顶栏徽标稳定为“后端已连接”“审计链有效”；角色停在“员工”，视图停在“工作台”空状态。
- [ ] 打开 `http://127.0.0.1:5173/`，确认 URL 无旧 `?run=`；浏览器缩放 100%，关闭无关窗口/通知/终端（尤其不要露出 `.env`、日志或密钥）。
- [ ] 确认 fixture 没有残留 chaos（`GET /_chaos` 返回空，需本地 admin token；录屏脚本会自动清空并在结束时清理）。
- [ ] 若用真实本地配置：确认 backend/fixture 使用同一 `APPROVAL_SIGNING_SECRET`、`FIXTURE_DEV_MODE=false`，屏幕上不会显示任何 key/环境变量；**若用 Scripted/Mock 模式，开场明确说明**。
- [ ] 首次政策问答可能较慢（lazy ingest 政策到 Chroma）；录屏脚本会在录制前预热一次预算问答，人工录屏可先预热再清空页面状态。
- [ ] 确认端口 8000/8100/5173 正常（5173 使用 `--strictPort`，被占用会明确报错）；评测页显示本地报告或快照来源标签。

## 4. 安全口径（演示中如被问到）

- **审批人身份**：固定 demo 角色头 `X-Demo-User`（员工/主管/财务），审批人取会话而非请求体；生产替换真实认证/RBAC。
- **审批状态绑定**：只有主管能批准/拒绝；员工需切主管后审批；财务只读；切换角色不重置当前 run 数据；拒绝后不自动重跑，必须显式“新建采购”；过期默认拒绝且不自动重提。
- **一次性审批与幂等**：审批 token 为一次性 HMAC，绑定 `run_id/payload_hash/quote_version/amount/expires_at`；fixture 原子幂等 + 条件提交 + 服务端审计 hash chain；token 原文不落库/不返回/不写日志。
- **TOCTOU 与过期**：审批后价格/quote_version 变化 → 409 进入“报价已变更，需要重新确认”，员工同 run `reconfirm` 生成新卡后重新审批；审批超时默认拒绝（`approval_expired`），不自动重提。
- **不执行支付**：只创建待付款订单（`awaiting_payment`），界面上无支付按钮；由员工或财务人工完成付款。
- **安全渲染与隐私**：所有任务/商品/引用/理由/错误纯文本渲染，无 `dangerouslySetInnerHTML`；拒绝理由中的 `<script>`/`<img onerror>` 只作为字面文本展示，不执行；审批卡脱敏，不展示完整 PII、jti/token、原始 payload 或报告原文。
- **错误处理诚实**：后端不可用/降级时徽标显示“后端不可用”而非假成功；批准失败不乐观更新、409/403/网络错误给出安全中文提示；运行失败显示失败卡且不创建订单。
- **评测诚实**：快照是已验证的脱敏结果摘要（CI 30/30、Real 90/90 scope full、RAG 13 题）；本地报告优先，缺失/损坏回退快照并明确标注来源；主报告 `metrics` 在早期里程碑的 `null` 已由 schema 1.1 覆盖，`cost_cny` 与 `toctou_false_rejections` 保持 `null`；评测页只读无图表，不展示 answer/prompt/原始报告；若出现失败会如实标红，不隐藏失败也不伪造成功。

## 5. 故障退路（现场如遇问题）

- **顶栏“后端不可用”/“审计待校验”**：检查 backend（8000）与 fixture（8100）/MySQL/Redis 是否健康；不要继续假装成功，先切到离线自动化 `uv run python scripts/check_frontend_e2e.py` 或展示已保存的 `data/frontend-review/m7/screenshots/`、`docs/media/screenshots/`、`data/frontend-review/m6a/e2e-*.png` 截图。
- **政策问答 loading 较久/失败**：首次问答需 lazy 入库政策语料；失败时展示的是真实错误和“重试”按钮，可重试一次或切到“评测”收口。
- **审批点击后报错**：页面以服务端状态为准并显示安全中文错误；若为 409 stale 则正好演示“重新确认报价”，若为 403/401 则检查角色是否切对，若为审批过期则显式新建采购。
- **不想现场等待真实模型/浏览器**：使用 Scripted/Mock 模式（明确说明）或直接运行 `scripts/check_frontend_e2e.py` 验证同一路径；不要临时修改配置去伪造“真实模型”结果。
- **收口素材**：`docs/media/screenshots/`（已入库，真实本地配置干净截图）、`docs/media/procurepilot-demo-*.webm`（已入库成片）、`data/frontend-review/m7/` 与 `data/frontend-review/m6a/`（本地 gitignored）。
