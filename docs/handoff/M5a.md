# M5a Handoff — 前端框架 + 设计 token + 样式骨架（界面预览，未连接后端）

- 分支：`feat/m5a-frontend-shell`（基于 `main` `f0505d7`；未推送、未合并、未改 `main`）
- Commits：`65e3a9a`（工程/依赖）、`274aa2a`（token/主题/类型化预览数据）、`6ca4d95`（shell/卡片/右栏/评测视图）、`e618eb3`（测试/布局脚本/CI）、本文件与 README 提交
- 范围：仅新增 `frontend/`（含 `package-lock.json`）、`scripts/check_frontend_layout.py`、`.github/workflows/ci.yml` 新增 `frontend` job、`docs/handoff/M5a.md`；**未改** `backend/`、`fixture/`、`eval/`、`tests/`、既有 `scripts/` Python、合同/ADR/设计文档/`eval/gate.yaml`/`docs/project-state.md`；未改既有 CI job；未读取 `.env`；未新增 Python 依赖。

## 交付摘要

- **工程**：React 19.3.1 + Vite 7.3.8 + TS 5.9.3 strict（`noUnusedLocals`/`noUnusedParameters`/`noFallthroughCasesInSwitch`、`jsx: react-jsx`、`moduleResolution: bundler`）；`vite.config.ts` 含 `/api → 127.0.0.1:8000` 预留代理与 Vitest jsdom 配置；`index.html` `lang="zh-CN"`、标题 `ProcurePilot · 受控采购 Agent`、零外链；`package-lock.json` lockfileVersion 3，`private:true`、`type:module`、`engines.node >=22.12.0`。
- **依赖（全部精确锁定，无表外直接依赖）**：
  - 运行时：`react` 19.3.1 / `react-dom` 19.3.1 / `antd` 6.7.4 / `@ant-design/x` 2.10.0 / `@xyflow/react` 13.1.0（均 MIT；`@ant-design/icons` 6.3.4 随 antd 传递依赖，直接导入图标但不单列直接依赖，已在 package-lock 锁定并在 README 说明）。
  - 开发：`vite` 7.3.8 / `@vitejs/plugin-react` 5.2.0 / `typescript` 5.9.3（Apache-2.0）/ `@types/react` 19.3.4 / `@types/react-dom` 19.3.0 / `@types/node` 24.19.5 / `vitest` 5.1.2 / `jsdom` 31.3.0 / `@testing-library/react` 16.3.3 / `@testing-library/dom` 10.4.2 / `@testing-library/jest-dom` 8.0.0（其余 MIT）。
- **设计系统**：`src/styles/tokens.css` 为 CSS 变量单一真相源（暖中性底 `#F6F6F3`、白卡、墨字、主色深青 `#0F766E`、审批琥珀/成功绿/拒绝红、8/10/12px 圆角、细边框、轻阴影、系统字体、等宽数字、150–200ms 微动效）；`global.css` reset/滚动条/focus-visible/reduced-motion；`src/theme.ts` 对齐 Ant Design `ThemeConfig`，根组件 `ConfigProvider`（`zhCN`）+ `<AntdApp>`。
- **单页工作台**：顶栏（inline SVG 品牌 + 政策 v1 + 员工/主管/财务角色切换及能力提示 + `工作台|评测` + 诚实“界面预览”徽标）；可折叠左栏（新建采购/3 示例任务/4 最近运行，`<980` 自动 rail）；主区（诚实提示条“界面预览 · 样式骨架，未连接后端”、空状态、`@ant-design/x` `Bubble` 用户请求、自绘简洁进展行、推荐卡 + 政策引用 chip、审批卡全状态、`Sender` composer 默认填示例、微提示“演示环境 · 不执行支付”）；右栏 380px 两 tab（`运行图` 默认 / `政策依据`，`<1200` 覆盖抽屉）；评测只读视图（左/右栏隐藏、摘要指标块、场景结果 11 行、RAG QA 13 行、无图表/canvas/svg）。
- **审批卡与角色**：`src/domain/roles.ts` 纯函数与后端一致（`canCreateRun`/`canApprove`/`canReject`/`canReconfirm`）；默认员工；员工可发起/重新确认，主管可批准/拒绝（拒绝理由可选输入 + 确认/取消），财务只读；不匹配时按钮禁用并显示清晰中文提示；`pending`/`stale`/`rejected`/`expired`/`approved` 五态齐全；拒绝后不自动重跑、过期默认拒绝、结果卡“订单已创建 · 等待人工付款”+“ProcurePilot 不执行支付”+ 审计校验通过，**无支付按钮**。预览操作只改本地 React state，不持久化、零网络请求。
- **运行图**：`@xyflow/react` 只读固定 8 节点 `Observe→Plan→Validate→Act→Verify→Finish→Approval Gate` + `Recover` 旁路（Verify 侧接入）；自定义简洁节点（状态色/图标/名称/状态中文/耗时）；`nodesDraggable=false`、`nodesConnectable=false`、`elementsSelectable=false`、pan/zoom/delete 关闭、无拖拽/连线/编辑；当前路径边/节点高亮；空状态固定流程；点击节点显示安全摘要；上一步/播放暂停/下一步/重置 + `步骤 n/N`；有序列表视图降级（含 ErrorBoundary fallback）；覆盖 待执行/执行中/已完成/政策拒绝/待审批/失败/待确认/已拒绝/已过期。
- **政策依据**：5 条 active v1 引用（budget-cap/approval/brand-whitelist/warranty/product-knowledge）展示 title、`v1`、`active`、`source_id`、`chunk_id`、score、生效日期、≤300 字摘录；chip 点击切 tab 并高亮；问政策 2 个示例问题 + 输入框，本地返回“有依据回答 + 引用（abstained=false）”或“未在现行政策中找到依据，已拒答（abstained=true）”；标注“预览响应（M5b 接入真实 API）”；`PolicyAskAnswer` 预留 loading/error 样式且不联网。
- **安全**：全部文本 `{text}` 纯文本渲染；非测试 `src/` 无 `dangerouslySetInnerHTML`/`innerHTML`/`outerHTML`/`document.write`/`eval(`/`new Function`/`fetch(`/`XMLHttpRequest`/`EventSource`/外链 `http(s)://`；无完整 payload/审计 hash/原始 JSON/PII（收货/发票为合成脱敏）；XSS 字面渲染测试与 source guard 通过。

## 验证结果（本地，2026-12-16）

- `cd frontend && npm run typecheck`：通过（`tsc --noEmit`）。
- `cd frontend && npm run test`：**9 个测试文件，48 passed**（jsdom；覆盖 shell、角色审批、审批卡 5 态、运行图回放/列表/状态、政策引用与问政策、评测表、XSS、source guard）。
- `cd frontend && npm run build`：通过（5748 modules；产物 `index.html` + CSS/JS；仅有 Vite >500kB chunk 体积提示，非错误）。
- `uv run python scripts/check_frontend_layout.py`：**PASS，exit 0**；自动 `npm run build` + 启停 `npm run preview -- --host 127.0.0.1 --port 4173 --strictPort`；在 `1440×900`、`1280×800`、`1024×768`、`768×1024` 检查空状态/待审批/报价变更/已通过/政策引用/问政策/评测视图无页面级横向滚动（`documentElement/body scrollWidth <= innerWidth+1`）、关键元素可见、评测无 canvas/svg 图表；仅观测到 3 个本地静态资源请求、无 `/api/` 或外域请求。
- 截图（本地 gitignored，`data/frontend-review/m5a/`）：必需 8 张 `workbench-empty-1440.png`、`workbench-pending-1440.png`、`workbench-stale-1440.png`、`workbench-approved-1440.png`、`policy-ask-1440.png`、`eval-1440.png`、`narrow-1024.png`、`narrow-768.png`；另产出 `workbench-pending-approval-1440.png`、`workbench-pending-1280.png`、`policy-citations-1440.png`、`policy-abstain-1440.png`、`eval-rag-1440.png`、`narrow-1024-panel.png`、`narrow-768-panel.png`、`narrow-768-eval.png` 供 review。
- `uv run detect-secrets-hook --baseline .secrets.baseline $(git ls-files)`：exit 0（未新增/提交密钥；未改 `.secrets.baseline`）。
- `uv run ruff check scripts/check_frontend_layout.py`：通过；`.github/workflows/ci.yml` YAML 解析通过，新增 `frontend` job（Node 24、npm cache `frontend/package-lock.json`、`npm ci`/typecheck/test/build），既有 job 未改。

## 偏差 / 说明 / 风险

- 预览数据放在 `src/preview/index.ts` 而非 `src/data/preview.ts`：根 `.gitignore` 的 `data/` 规则会忽略任意 `data/` 目录，任务卡明确允许 `src/preview/`；README 已同步。
- 商品卡“保修 24 个月（政策下限 12 个月）”：fixture seed 中 Aurora A1（NS-A1）实际为 24 个月，同时展示政策最低 12 个月，避免与后端事实冲突。
- 图标从 `@ant-design/icons` 直接 import，依赖 `antd@6.7.4` 的传递安装（lock 中 6.3.4），未新增直接依赖。
- Vite 构建提示 JS chunk 约 1.1MB（antd/@ant-design/x/@xyflow 合并），M5a 不拆包；M5c/后续可按需动态导入。
- 运行图节点在 jsdom 下无布局尺寸（React Flow 节点 DOM 仍渲染、可测试）；真实浏览器布局/绘制由 Playwright 布局脚本与截图验证。
- 问政策预览为本地规则/静态响应，不是真实模型输出；加载/错误样式仅预留并由单测覆盖。
- 未运行：GitHub Actions 远程流水线（仓库未推送）；M5b/M5c 真实 SSE/审批 API/政策 QA/评测摘要（本卡非目标）；未运行 Python 全量门禁（未改 Python 代码，仅新增 `scripts/check_frontend_layout.py`）。

## 给 M5b 的接口 / 替换点

- 数据/动作集中在 `App.tsx` + `src/preview/index.ts`：`loadScenario`、`handleSend/handleApprove/handleReject/handleReconfirm/handleCitationClick` 替换为真实 API/SSE 调用即可；预览类型定义在 `src/types.ts`（`PreviewScenario`/`PreviewApproval`/`PolicyCitation`/`GraphTimelineStep`/`PolicyAskResult`/`EvalSummary`/`Eval*Row`）。
- 展示组件均为受控 props：`Workbench`（scenario/approval/requestText/timeline 由 App 传入）、`RecommendationCard`、`ApprovalCard`（onApprove/onReject/onReconfirm/onNewPurchase）、`RightPanel`（tab、citations、highlightedCitationId、resolvePolicyAnswer）、`RunGraph`（timeline/hasActiveRun，按持久化步骤回放）、`PolicyPanel`/`PolicyAskAnswer`（预留 `loading`/`error` 状态）、`EvalView`（替换 `PREVIEW_EVAL_*` props/数据源）。
- 角色逻辑 `src/domain/roles.ts` 可直接复用并对接 `X-Demo-User`；新增 SSE 断线重连提示/结构化错误横幅时复用现有 token 与布局槽位（main preview banner / right panel 现有空状态）。

## 重点 review 文件

- UI/交互：`frontend/src/App.tsx`、`src/components/Workbench.tsx`、`src/components/ApprovalCard.tsx`、`src/components/PolicyPanel.tsx`
- 运行图与数据：`src/components/RunGraph.tsx`、`src/domain/roles.ts`、`src/domain/graph.ts`、`src/preview/index.ts`
- 样式/主题：`src/styles/tokens.css`、`src/styles/global.css`、`src/theme.ts`
- 测试/守卫/布局：`src/__tests__/*.test.ts(x)`、`scripts/check_frontend_layout.py`、`.github/workflows/ci.yml`、`frontend/package.json`、`frontend/package-lock.json`、`frontend/README.md`

## 主 Agent 复核（2026-12-16）

- Review：核对 `package.json` 精确版本（`npm ls --depth=0` 与锁文件一致，无表外直接依赖）；阅读 `App.tsx`/`domain/roles.ts`/`ApprovalCard.tsx`/`RunGraph.tsx`/`TopBar.tsx`/`theme.ts`/`tokens.css`/`preview/index.ts`、XSS 测试、source guard、布局脚本与 CI diff；确认角色语义与 `backend/app/routes.py` 一致（employee 发起/重新确认、manager 审批、finance 只读）、审批卡全状态与“不执行支付”文案完整、预览数据为静态合成且与后端字段/已验证 M4 数字一致（`sha256:` 地址哈希对齐 `backend/agent/redaction.py`）、无 `dangerouslySetInnerHTML`/网络调用/外链资源、未改后端/合同/ADR/gate/设计文档。
- 主 Agent 独立验证（HEAD `793716f`）：`npm run typecheck` 通过；`npm run test` **9 files / 48 passed**；`npm run build` 通过（仅 Vite chunk 体积提示）；`uv run python scripts/check_frontend_layout.py` **PASS / exit 0**（1440/1280/1024/768 无页面级横向滚动，仅 3 个本地静态请求）；`uv run ruff check backend/ fixture/ eval/ tests/ scripts/` 通过；`uv run pytest -m "not mysql" -q` **377 passed, 29 deselected**（无回归）；`uv run detect-secrets-hook --baseline .secrets.baseline $(git ls-files)` exit 0。
- 观感 review：查看 `data/frontend-review/m5a/` 全部关键截图（空状态/待审批/报价变更/已通过/政策依据/问政策/评测/1024/768）；整体达到现代 Agent 产品气质：浅中性底 + 白卡 + 深青主色 + 琥珀审批卡，层级清楚、无花哨/无图表看板；1024/768 右栏抽屉与左栏 rail 正常。已合并，等待项目所有者对样式观感 review。
- 结论：M5a 可合并；M5 剩余 M5b（真实 SSE/审批/引用/评测摘要接入）与 M5c（评测真实表格 + 5 场景 + 90 秒 demo + 验收）。
