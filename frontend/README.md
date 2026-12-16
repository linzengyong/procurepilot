# Frontend（M5a 样式骨架 · 界面预览）

React 19 + Vite 7 + TypeScript 5.9（strict）+ Ant Design 6 / Ant Design X 2 + React Flow（`@xyflow/react`）单页工作台样式骨架。

> **当前状态：M5a 界面预览 · 样式骨架，未连接后端。** 所有数据均为 `src/preview/index.ts` 中的静态示例，所有按钮仅更新本地状态，`src/` 内无任何网络调用（`fetch`/`XMLHttpRequest`/`EventSource`）；真实 SSE/审批/政策 QA/评测接口在 M5b/M5c 接入。

## 1. 技术栈与精确依赖

运行时依赖（`package.json` 精确锁定，无 `^`/`~`）：

| 包 | 版本 | 许可证 | 用途 |
|---|---|---|---|
| `react` | `19.3.1` | MIT | UI |
| `react-dom` | `19.3.1` | MIT | DOM 渲染 |
| `antd` | `6.7.4` | MIT | 基础组件、ConfigProvider 主题、locale `zh_CN` |
| `@ant-design/x` | `2.10.0` | MIT | 对话组件（`Bubble` 用户请求气泡、`Sender` composer） |
| `@xyflow/react` | `13.1.0` | MIT | 只读运行图（固定节点、回放、列表降级） |

开发依赖（精确锁定）：

| 包 | 版本 | 许可证 | 用途 |
|---|---|---|---|
| `vite` | `7.3.8` | MIT | 开发/构建/预览服务器 |
| `@vitejs/plugin-react` | `5.2.0` | MIT | React 插件 |
| `typescript` | `5.9.3` | Apache-2.0 | 严格类型检查 |
| `@types/react` | `19.3.4` | MIT | React 类型 |
| `@types/react-dom` | `19.3.0` | MIT | React DOM 类型 |
| `@types/node` | `24.19.5` | MIT | Vite/Vitest 配置与测试 Node 类型 |
| `vitest` | `5.1.2` | MIT | 测试运行器（jsdom） |
| `jsdom` | `31.3.0` | MIT | 测试 DOM 环境 |
| `@testing-library/react` | `16.3.3` | MIT | 组件与交互测试 |
| `@testing-library/dom` | `10.4.2` | MIT | Testing Library peer |
| `@testing-library/jest-dom` | `8.0.0` | MIT | DOM 断言扩展 |

- 未安装表外直接依赖（无 ESLint/Prettier/Tailwind/Redux/axios/图表库/字体包/路由库）。
- 图标统一从 `@ant-design/icons` 导入：它随 `antd@6.7.4` 作为**传递依赖**安装（`package-lock.json` 锁定为 `6.3.4`），不单独声明为直接依赖，符合任务卡约定。
- 运行时零外网资源：系统字体栈，无外链字体/脚本/图片/CDN。

## 2. 目录结构

```
frontend/
├── index.html                 # lang="zh-CN"，标题 ProcurePilot · 受控采购 Agent
├── package.json               # private / type=module / engines.node>=22.12.0
├── package-lock.json          # lockfileVersion 3（必须提交）
├── vite.config.ts             # 5173 dev / 4173 preview / /api 代理预留 / Vitest jsdom
├── tsconfig.json              # strict + noUnusedLocals/Parameters + noFallthroughCasesInSwitch
└── src/
    ├── main.tsx               # 根挂载 + global.css
    ├── App.tsx / App.module.css  # 单页状态（角色/视图/预览任务/右栏 tab/本地审批状态）
    ├── theme.ts               # Ant Design ThemeConfig（token 对齐 CSS 变量）
    ├── types.ts               # 角色、审批、运行图、引用、评测数据类型
    ├── styles/
    │   ├── tokens.css         # 设计 token（CSS 变量单一真相源）
    │   └── global.css         # reset、字体、滚动条、focus-visible、reduced-motion
    ├── preview/index.ts       # PREVIEW_* 静态示例数据 + 本地政策回答解析（避免与根 data/ gitignore 冲突）
    ├── domain/
    │   ├── roles.ts           # canApprove/canReject/canReconfirm/canCreateRun + 中文提示
    │   └── graph.ts           # LangGraph 固定节点元数据、回放步骤解析、耗时格式化
    ├── lib/cx.ts
    ├── components/
    │   ├── TopBar.tsx         # 品牌/政策 v1/角色切换/工作台|评测/界面预览
    │   ├── LeftSidebar.tsx    # 新建采购/示例任务/最近运行/折叠 rail
    │   ├── Workbench.tsx      # 空状态/任务流/Bubble/进展/推荐卡/审批卡/composer
    │   ├── RecommendationCard.tsx  # 推荐卡 + 政策引用 chip
    │   ├── ApprovalCard.tsx   # 审批卡全部状态 + 结果卡
    │   ├── RightPanel.tsx     # 右栏 运行图 | 政策依据（窄屏抽屉）
    │   ├── RunGraph.tsx       # 只读 React Flow 运行图 + 回放 + 列表降级
    │   ├── PolicyPanel.tsx    # 引用卡片 + 问政策预览（含加载/错误样式）
    │   ├── EvalView.tsx       # 评测只读摘要 + 场景/RAG QA 表格
    │   └── PolicyChip.tsx
    ├── test/
    │   ├── setup.ts           # jest-dom + matchMedia/ResizeObserver/DOMMatrix/scrollIntoView mock
    │   └── utils.tsx          # renderWithProviders + forbidNetwork
    └── __tests__/             # 9 个测试文件，48 条测试
```

## 3. 脚本

```bash
cd frontend
npm ci                # 按 package-lock.json 安装
npm run dev           # Vite 开发服务器（127.0.0.1:5173；/api 代理到 127.0.0.1:8000，预留 M5b）
npm run typecheck     # tsc --noEmit
npm run test          # vitest run（jsdom）
npm run test:watch    # vitest
npm run build         # tsc --noEmit && vite build -> dist/
npm run preview       # Vite preview（4173）
```

布局检查（仓库根目录，复用现有 Python Playwright + Chromium，不新增依赖）：

```bash
uv run python scripts/check_frontend_layout.py
```

脚本会先执行 `npm run build`，然后启动 `npm run preview -- --host 127.0.0.1 --port 4173 --strictPort`（结束清理子进程），在 `1440×900`、`1280×800`、`1024×768`、`768×1024` 检查空状态/待审批/报价变更/已通过/政策依据/问政策/评测视图无页面级横向滚动与关键元素可见，截图保存到 gitignored 的 `data/frontend-review/m5a/`。

## 4. 设计 token 与主题

- **内容真相源**：`src/styles/tokens.css` 的 CSS 变量；`src/theme.ts` 的 `appTheme` 映射到 Ant Design `ConfigProvider`（`locale=zhCN` + `<AntdApp>`）。
- **气质**：浅暖中性底 `#F6F6F3` + 白卡 + 深墨字 `#1B1F1D`；主色深青 `#0F766E`；审批待处理琥珀（`#FFFBEB`/`#FCD34D`/`#92400E`）；成功绿 `#15803D`；拒绝红 `#B42318`；无渐变/无玻璃拟态/无图表库/无高饱和蓝。
- **形状与层级**：1px 细边框、8/10/12px 圆角、`--pp-shadow-sm`/`--pp-shadow-md` 轻阴影、4px 间距体系、系统无衬线字体与 `--pp-font-mono` 等宽数字（金额/耗时/指标/chunk/score）。
- **动效**：150–200ms ease 仅用于 hover/focus/状态过渡；`global.css` 在 `prefers-reduced-motion: reduce` 下关闭动画与过渡。
- **可访问性**：`:focus-visible` 2px 主色 outline；导航图标/折叠态按钮带 `aria-label` 与 Tooltip；右栏使用 `role="tablist"/"tab"/"tabpanel"`；表格为语义 `<table>` 且容器可横向滚动。

## 5. 角色与审批状态矩阵

角色语义与 `backend/app/routes.py` / `demo_auth.py` 保持一致（纯函数 `src/domain/roles.ts`，M5b 可直接复用）：

| 能力 | 员工 `employee` | 主管 `manager` | 财务 `finance` |
|---|---|---|---|
| 发起采购 / composer 发送 | ✅ | ❌ 禁用 + “切换为‘员工’后发起采购” | ❌ 禁用 + 同上 |
| 审批 `pending`（批准/拒绝） | ❌ 禁用 + “切换为‘主管’后审批” | ✅ | ❌ 禁用 + “审批由主管完成（财务只读）” |
| `stale` 重新确认报价 | ✅ | ❌ 禁用 + “仅‘员工’可重新确认报价” | ❌ 禁用 + 同上 |
| 查看任务/审批卡/运行图/引用/评测 | ✅ | ✅ | ✅ |

审批卡状态（本地预览状态条可切换，不持久化、不联网）：

| 状态 | 关键文案 / 行为 |
|---|---|
| `pending` 待审批 | 动作、商品/SKU/数量、金额 `¥3,299.00`、`quote_version 1`、脱敏收货/发票、副作用（不可逆/幂等/需主管审批）、预期结果 `awaiting_payment`、有效期/静态倒计时、`demo:employee`；主管批准/拒绝（可选理由输入 + 确认/取消） |
| `stale` 报价变更 | “报价已变更，需要重新确认” + `quote_version 1 → 2` + 主按钮“重新确认报价”（仅员工可点，本地切换为 `pending` 并递增 `quote_version`） |
| `rejected` 已拒绝 | “已拒绝，未创建订单” + 理由 + 明确“不会自动重跑”，需显式“新建采购” |
| `expired` 已过期 | “审批已过期，默认拒绝” + `approval_expired` + 未创建订单 |
| `approved` 已通过 | 结果卡“订单已创建 · 等待人工付款” + 订单号 `ORD-20261216-0001` + 金额 + “审计校验通过” + **明确“ProcurePilot 不执行支付”**；无任何支付按钮 |

拒绝后不自动重跑；过期默认拒绝；任何状态下都不存在支付按钮。

## 6. 预览态 vs 真实链路（M5b 替换点）

- **M5a 预览**：`src/preview/index.ts` 提供 `PREVIEW_*` 静态场景、active v1 引用、运行图回放步骤、`PREVIEW_EVAL_*` 摘要/表格；`buildPreviewPolicyAnswer()` 用本地规则返回“有依据回答 + 引用”或“无依据拒答”。
- **M5b 接入点**：
  - `App.tsx` 持有当前角色/视图/场景/本地审批状态；把回调 `onApprove/onReject/onReconfirm/onSend/onPreviewStateChange/onCitationClick` 与数据 props（`scenario/approval/requestText/timeline/citations`）传给展示组件。
  - `RightPanel` 的 `resolvePolicyAnswer` 当前注入 `buildPreviewPolicyAnswer`；M5b 换成 `POST /api/rag/policy/query` 真实响应，并启用 `PolicyAskAnswer` 已预留的 `loading` / `error` 状态。
  - `RunGraph` 只消费 `timeline`（持久化步骤数组）与 `hasActiveRun`；M5b 由 SSE 持久化步骤驱动即可，无需改视觉组件。
  - `ApprovalCard` / `RecommendationCard` / `PolicyPanel` / `EvalView` 均为纯 props 展示组件，可替换为真实 `approval_card`、`policy_citations`、`GET /api/eval/summary` 数据。
- **安全渲染**：所有文本直接 `{text}` 渲染；`src/` 非测试代码无 `dangerouslySetInnerHTML`/`innerHTML`/`outerHTML`/`document.write`/`eval`/`new Function`/`fetch`/`XMLHttpRequest`/`EventSource`，无外链 `http(s)://` 资源（由 `source-guard.test.ts` 强制）。

## 7. 断点与布局策略

- `≥1200px`：顶栏 56px + 三栏 Grid：左 `232px` / 主区弹性 / 右 `380px`；三栏各自内部滚动，页面 `height: 100dvh` 无页面级横向滚动。
- `<1200px`：右栏默认收起为右侧覆盖抽屉（顶栏“运行图”按钮打开，带遮罩与关闭按钮）；点击政策引用 chip 会切到“政策依据”并打开抽屉。
- `<980px`：左栏自动收起为 `56px` rail（只保留新建采购按钮、示例任务图标、最近运行状态点，带 `aria-label`/Tooltip）；不做移动端专用设计。
- 主区内容最小 `min-width: 0`，长文本 `overflow-wrap: anywhere`；评测表格容器 `overflow-x: auto` 内部滚动。

## 8. 测试与布局检查

- `npm run test`：9 个测试文件、48 条测试（jsdom），覆盖 Shell 渲染与切换、角色语义与审批操作、审批卡 5 种状态、运行图固定节点/回放播放暂停/列表降级/只读 flags、政策引用与问政策有依据/拒答/加载错误样式、评测摘要与两张表（无 canvas/svg 图表）、XSS 字面渲染、source guard（禁用 API/网络/外链/依赖精确版本）。
- 测试 setup（`src/test/setup.ts`）mock 了 `matchMedia`、`ResizeObserver`、`DOMMatrixReadOnly`、`scrollIntoView` 等 jsdom 缺失能力。
- 布局脚本 `scripts/check_frontend_layout.py` 产出（本地、不提交）：
  - 必需：`workbench-empty-1440.png`、`workbench-pending-1440.png`、`workbench-stale-1440.png`、`workbench-approved-1440.png`、`policy-ask-1440.png`、`eval-1440.png`、`narrow-1024.png`、`narrow-768.png`；
  - 额外 review 用：`workbench-pending-approval-1440.png`、`workbench-pending-1280.png`、`policy-citations-1440.png`、`policy-abstain-1440.png`、`eval-rag-1440.png`、`narrow-1024-panel.png`、`narrow-768-panel.png`、`narrow-768-eval.png`。

## 9. M5a 限制

- 未连接后端：不创建真实 run、不接 SSE、不写审批/审计、不调用政策 QA API、不读取本地评测报告（M5b/M5c）。
- 预览状态切换与审批/拒绝/重新确认仅修改本地 React state，刷新即回到空状态；无持久化/登录/真实 RBAC。
- 运行图固定 8 节点与预览时间线；不可拖拽/连线/编辑（`nodesDraggable={false}`、`nodesConnectable={false}`、`selectable={false}`、pan/zoom 关闭）；React Flow 渲染异常时降级为有序列表视图。
- 评测表为 M4 已验证 CI 结果的脱敏示例节选（11 行场景 + 13 行 RAG QA），非实时报告，不含图表。
- 未做多页面路由、图表看板、商品知识 UI、移动端专用布局、真实支付（永不执行支付）。
