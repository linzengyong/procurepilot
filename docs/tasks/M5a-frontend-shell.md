# M5a 任务卡：前端框架 + 设计 token + 样式骨架（React/Vite/TS + Ant Design X + React Flow）

- 里程碑：M5 前半之一（M5 拆为 **M5a 本卡** / M5b 真实链路接入 / M5c 完善与验收）
- 分支：`feat/m5a-frontend-shell`（从 `main` 创建；不推送、不合并 `main`）
- 负责人：opencode subagent（实现）/ 主 Agent（review/独立验证/合并）/ 项目所有者（观感 review）
- 状态：In Progress
- 前置（`main` `79c990b` 已包含）：M0–M4 全部完成；**M5 UI 方向已获用户认可**（`docs/design/m5-ui.md`）；用户确认敏捷策略“**先搭前端框架和样式，未来新需求/新样式视工作量再改**”；`frontend/` 目前只有 README。
- 后续：M5b 后端异步启动入口 + `GET /api/runs/{run_id}/events` SSE（`event_id`/`Last-Event-ID`）+ `GET /api/eval/summary` + 前端真实接入；M5c 评测只读表格真实数据 + 5 条场景（总 26）+ 90 秒 demo + XSS/审批/布局 review。

## 1. 目标

- 在 `frontend/` 建立 **React + Vite + TypeScript（strict）** 工程，按本卡锁定精确依赖版本/许可证（全部在合同技术栈内，不新增其它库）。
- 按 `docs/design/m5-ui.md` 落地 **设计 token/CSS 变量 + Ant Design 主题** 与 **单页工作台样式骨架**：顶栏 / 可折叠左栏 / 视觉重心主区 / 右栏（`运行图` 默认 + `政策依据`）/ 顶部 `评测` 只读视图。
- 用**受控静态预览数据**把关键视觉与状态一次展示清楚供人类 review：空状态、任务流、推荐卡+政策引用 chip、**审批卡全部状态**（待审批/员工无权/已拒绝/报价变更/已过期/已通过结果卡）、引用卡、只读运行图节点/回放/列表降级、问政策回答与拒答样式、评测摘要+表格样式。
- 预览态必须在界面显著位置诚实标注“**界面预览 · 未连接后端**”；预览按钮可本地切换状态以看观感，但**不得调用网络/后端**，不得让非技术观察者误以为 M5 已完成。所有组件按 M5b 可替换真实数据来设计（清晰 props/类型/状态缝），不提前过度抽象。
- 现代 Agent 产品观感：简约、克制、有秩序，**不是企业后台/图表看板**；第一眼看懂“Agent 在做什么 / 是否需要我决定 / 结果与依据”。桌面 1280–1440 为主；窄屏收起右栏/左栏，**页面无横向滚动**。
- 安全渲染：所有文本纯文本渲染，禁止 `dangerouslySetInnerHTML`/`innerHTML`/外链资源；XSS/注入渲染测试与 source guard。
- 测试、构建、布局检查（真实 Chromium 截图本地供 review）、CI `frontend` job、文档与 `docs/handoff/M5a.md`。

**非目标**：不写 SSE/后端路由/异步启动/`GET /api/eval/summary`/真实 API 调用（M5b/M5c）；不改 `backend/`、`fixture/`、`eval/`、`tests/`、`scripts/` 既有 Python 代码；不做多页面路由、真登录/RBAC、拖拽/连线画布、图表库、Tailwind、Redux、axios、ESLint/Prettier、移动端专用布局；不引外网字体/图标 CDN；不做商品知识 UI；不改合同/ADR/`eval/gate.yaml`/既有设计文档/`docs/project-state.md`；不推远端。

## 2. 必读输入

- `docs/project-state.md`、`docs/design/m5-ui.md`（**核心 UI 依据**）、`docs/mvp-contract.md` §5/§9/§11 M5、`docs/tasks/M0-M8.md` M5、`frontend/README.md`、`AGENTS.md`
- `docs/handoff/M3a.md`（审批卡字段/状态/角色语义）、`docs/handoff/M4b1.md`、`docs/design/rag.md`（Citation/QA 安全响应字段）、`backend/app/routes.py`（角色：创建/`reconfirm` 仅 `employee`，审批 `approve`/`reject` 仅 `manager`，`finance` 只读；政策问答任意角色）、`backend/app/approval_cards.py` 与 `backend/app/demo_auth.py`（只读对齐字段/角色，不改后端）
- `docs/tasks/M4b2-rag-eval-scenarios.md`（任务卡格式参考）；`.env` **绝不读取/打印/写入任何输出或提交**

## 3. 范围（必须交付）

### 3.1 工程与依赖（精确版本/许可证；用户已认可合同技术栈，本卡锁定版本）

- 目录：`frontend/`（Vite 标准结构：`index.html`、`src/`、`package.json`、`package-lock.json`、`vite.config.ts`、`tsconfig*.json`、测试 setup、`README.md`）。`frontend/dist/`、`node_modules/` 已在根 `.gitignore`；**必须提交 `package-lock.json`**（npm 11，lockfileVersion 3）。
- **运行时依赖（精确锁定，不用 `^`/`~`）**：

| 包 | 版本 | 许可证 | 用途 |
|---|---|---|---|
| `react` | `19.3.1` | MIT | UI |
| `react-dom` | `19.3.1` | MIT | DOM 渲染 |
| `antd` | `6.7.4` | MIT | 基础组件 + 主题 token |
| `@ant-design/x` | `2.10.0` | MIT | Agent 对话组件（peer `antd ^6.1.1`、`react >=18`；按安装后实际导出使用 `Bubble`/`Sender` 等可用组件，不假设 API） |
| `@xyflow/react` | `13.1.0` | MIT | 只读运行图（peer `react >=18`、Node ≥20） |

- **开发依赖（精确锁定）**：

| 包 | 版本 | 许可证 | 用途 |
|---|---|---|---|
| `vite` | `7.3.8` | MIT | 构建/开发服务器（Node `^20.19 \|\| >=22.12`） |
| `@vitejs/plugin-react` | `5.2.0` | MIT | React 插件 |
| `typescript` | `5.9.3` | Apache-2.0 | 类型检查（`tsc --noEmit`） |
| `@types/react` | `19.3.4` | MIT | 类型 |
| `@types/react-dom` | `19.3.0` | MIT | 类型 |
| `@types/node` | `24.19.5` | MIT | Vite/Vitest 配置类型 |
| `vitest` | `5.1.2` | MIT | 测试运行器（peer `vite ^6.4 \|\| ^7 \|\| ^8`、Node `^22.12 \|\| ^24 \|\| >=26`） |
| `jsdom` | `31.3.0` | MIT | 测试 DOM（Node `^22.22.2 \|\| ^24.15.0 \|\| >=26`；本机 Node `24.15.0`，CI 用 Node 24 最新） |
| `@testing-library/react` | `16.3.3` | MIT | 组件测试 |
| `@testing-library/dom` | `10.4.2` | MIT | Testing Library peer |
| `@testing-library/jest-dom` | `8.0.0` | MIT | 断言扩展（peer `vitest >=5 <6`） |

- 版本为 2026-12-16 npm registry 查询结果，全部为宽松许可证（MIT/Apache-2.0）；**不得安装表外直接依赖**（含 ESLint/Prettier/Redux/axios/Tailwind/图表库/字体包）；若某版本安装或 peer 解析失败，停止并报告，不擅自换版本。`package.json` 设 `"private": true`、`"type": "module"`、`engines.node: ">=22.12.0"`。
- 脚本：`dev`（Vite 5173）、`build`（`tsc --noEmit && vite build`）、`preview`（4173）、`typecheck`（`tsc --noEmit`）、`test`（`vitest run`）、`test:watch`。
- `vite.config.ts`：`@vitejs/plugin-react`；`server.port=5173`、`preview.port=4173`；`server.proxy["/api"] = "http://127.0.0.1:8000"`（为 M5b 预留，本阶段不发起请求）；Vitest 配置（`environment: "jsdom"`、setup 文件、`css` 可正常处理 CSS Modules/antd 注入）。tsconfig `strict` + `noUnusedLocals`/`noUnusedParameters`/`noFallthroughCasesInSwitch`、`jsx: react-jsx`、`moduleResolution: bundler`、`types: ["vitest/globals"]` 或显式 import 二选一。
- `index.html`：`lang="zh-CN"`、标题 `ProcurePilot · 受控采购 Agent`、无外链字体/脚本/图片；不引入 `.env`；运行时零网络请求。

### 3.2 设计 token 与主题（集中、可快速调样式）

- `src/styles/tokens.css`（CSS 变量，单一真相源）+ `src/styles/global.css`（reset、字体、滚动条克制样式、focus-visible、`prefers-reduced-motion` 关闭过渡/动画、`overflow-wrap:anywhere` 防长文本撑破）。组件样式用 CSS Modules 或同目录 CSS，**不引 Tailwind/UI 模板**。
- 建议 token（可微调但保持克制气质）：
  - 背景：`--pp-bg:#F6F6F3`（暖中性浅底）、`--pp-surface:#FFFFFF`、`--pp-surface-subtle:#F9F9F7`、`--pp-border:#E5E5E0`、`--pp-border-strong:#D4D4CE`。
  - 文字：`--pp-text:#1B1F1D`、`--pp-text-secondary:#5C6570`、`--pp-text-muted:#8A9199`。
  - 主色深青/墨绿：`--pp-primary:#0F766E`、hover `#0D5F59`、soft `#E7F3F1`、ring `rgba(15,118,110,.22)`。
  - 语义：审批琥珀（text `#92400E`、accent `#D97706`/`#F59E0B`、bg `#FFFBEB`、border `#FCD34D`）；成功绿（`#15803D`、soft `#ECFDF3`、border `#BBF7D0`）；拒绝红（`#B42318`、soft `#FEF3F2`、border `#FECDCA`）；中性信息不使用高饱和蓝。
  - 圆角 `8/10/12px`；1px 细边框；阴影仅 `--pp-shadow-sm: 0 1px 2px rgba(16,24,40,.04)`、`--pp-shadow-md: 0 8px 24px rgba(16,24,40,.06)`；间距 4 的倍数。
  - 字体：系统无衬线（`-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", sans-serif`），等宽数字 `font-variant-numeric: tabular-nums` + `--pp-font-mono` 用于金额/指标/ID/score；**不引外网字体**。
  - 动效：150–200ms ease，仅状态过渡/hover/focus；无渐变、玻璃拟态、发光、3D、满屏 emoji、花哨动画。
- `src/theme.ts` 导出 Ant Design `ThemeConfig`，在根用 `<ConfigProvider theme={...} locale={zhCN}>`（`antd/locale/zh_CN`）+ `<AntdApp>` 包裹；token 对齐 `colorPrimary:#0F766E`、`borderRadius:10`、`fontFamily`、`colorBgLayout`、`colorBorderSecondary`、`colorText` 等，弱化默认后台模板感。图标统一用 `@ant-design/icons`（随 antd 传递依赖，不单独新增直接依赖；如需直接 import 须在 handoff 说明其来自 antd 传递依赖且版本锁定在 package-lock）。

### 3.3 布局骨架（单页；参考 `docs/design/m5-ui.md`）

- **AppShell**：`display:grid` 顶栏 56px + 下方三栏；`height:100dvh`；各栏 `min-width:0`、内部独立滚动（主区/左栏/右栏），**页面本身无横向滚动**。断点：≥1200 三栏（左 232px / 主区弹性 / 右 380px）；`<1200` 右栏默认收起为可打开抽屉/覆盖层（顶栏或主区提供“运行图/依据”按钮）；`<980` 左栏收起为 rail/抽屉；768 宽度仍可用、不横向溢出；不做移动端专用设计。
- **TopBar**：左侧品牌（简单 inline SVG 几何标记 + `ProcurePilot` 字标 + 小号副标“受控采购 Agent”）；`政策 v1` 徽标；中间/右侧 **demo 角色切换** `员工 | 主管 | 财务`（Segmented，选中态清晰，配一句角色能力说明/提示，如“员工：发起采购与重新确认 · 主管：审批 · 财务：只读”）；右侧 `工作台 | 评测` 两态切换（不引 router）与诚实状态徽标（M5a 显示 `界面预览`，非“已连接”）。
- **LeftSidebar**（可折叠）：顶部 `+ 新建采购` 主按钮（返回空状态）；`示例任务` 2–3 条（点击加载对应预览流程）；`最近运行` 4 条（状态点 + 标题 + 相对时间/时间，选中高亮，点击加载对应预览场景：待审批 / 报价变更 / 已拒绝 / 已完成）；折叠时只显示图标/状态点并带 `aria-label`/Tooltip。
- **主区（视觉重心）**：
  - **空状态**：克制标题（如“受控的企业采购 Agent”）+ 一句说明（在政策约束下比价、校验、申请审批并创建待付款订单）+ 主按钮“使用示例任务”/默认示例卡；底部输入框默认填入示例任务，面试官无需思考输入什么。
  - **任务流**（预览场景）：用户请求气泡（可用 `@ant-design/x` `Bubble`）→ Agent 人类可读进展（非 JSON 堆砌，如“正在查看 NorthShop / StarMall 的实时报价…”“已观察 16 个报价，政策校验通过：预算、品牌、保修、数量均合规”，可用 `ThoughtChain` 或自绘简洁步骤行）→ **推荐卡**（商品名/规格、SKU、价格、保修、商家、来源、quote_version + 政策引用 chip；chip 点击切到右栏“政策依据”并高亮对应引用）→ **审批卡** → **结果卡**；主区顶部有细的诚实预览提示条（“界面预览 · 样式骨架，未连接后端”）。
  - **审批卡（全场最重要，琥珀色强调）**：动作（提交采购订单）、商品/SKU/数量、金额（大号等宽数字 `¥3,299.00`）、`quote_version`、脱敏收货/发票摘要、副作用（不可逆 · 幂等 · 需主管审批）、预期结果（创建订单并等待人工付款）、过期时间/倒计时（预览静态或本地倒计时均可，M5a 以静态展示为主）、`requested_by`。
    - 状态：`pending`（待审批）；`stale`（“报价已变更，需要重新确认” + 主按钮“重新确认报价”）；`rejected`（“已拒绝，未创建订单” + 理由 + 明确需显式新建采购、不自动重跑）；`expired`（“审批已过期，默认拒绝” + 未创建订单）；`approved`（结果卡：“订单已创建 · 等待人工付款” + 订单号 + 金额 + 审计校验通过 + **明确“ProcurePilot 不执行支付”**，**无支付按钮**）。
    - 角色绑定（与后端一致，M5b 复用）：`员工` 时审批按钮禁用并提示“切换为“主管”后审批”；`主管` 时批准/拒绝可用；`财务` 只读（提示“审批由主管完成”）。拒绝理由输入：点击“拒绝”展开可选理由输入 + 确认/取消（不强制填理由）。`stale` 的“重新确认报价”仅 `员工` 可点，其他角色禁用并提示原因；预览中可本地切换状态看观感（按钮标注清晰、不持久化）。
  - **Composer**：`@ant-design/x` `Sender` 或等价输入组件（若实际 API 不合适可自绘但需保持 Ant Design X 在对话流中的真实使用），占位“描述采购需求，例如：为新同事采购一台 4000 元以内的手机…”；底部微提示“演示环境 · 不执行支付”；M5a 点击发送仅加载静态“待审批”预览（不联网），非员工角色时禁用并提示“切换为“员工”后发起采购”。
- **右栏（380px）**：顶部 `运行图 | 政策依据` 两 tab（默认 `运行图`），样式克制不用默认后台 Tabs 重边框；窄屏关闭按钮。
  - **运行图**：`@xyflow/react` **只读**固定 LangGraph 节点：`Observe → Plan → Validate → Act → Verify → Finish → Approval Gate`，`Recover` 作为旁路（从 Verify/Failed 侧接入，布局清晰不交叉）。自定义简洁矩形节点（白底/状态色点/图标/节点名/状态中文/耗时），**`nodesDraggable={false}`、`nodesConnectable={false}`、禁止新增/删除/连线**；节点状态：待执行/执行中/已完成/政策拒绝/待审批/失败；当前路径边/节点高亮；fitView 适配 380px 宽，不溢出；空状态也显示固定流程。点击节点在下方详情区显示安全摘要（节点状态、耗时、工具调用、校验/审批中断说明，纯文本）。**简单回放**：上一步/播放暂停/下一步/重置 + `步骤 n/N`，按持久化预览步骤点亮节点；**列表降级**：可切换“列表视图”渲染同样有序节点/状态/耗时/摘要（也可作为 React Flow 异常时的 fallback）；不得有编辑/拖拽提示。
  - **政策依据**：当前运行引用卡片列表（来自预览 runtime citations，仅 active `v1`）：标题、`v1` 版本徽标、`source_id`、`chunk_id`、`score`（等宽）、生效日期、状态、原文摘录（≤300 字符、纯文本）；点击 chip 定位/高亮。下方 **“问政策”** 区块：轻量输入 + 2 个示例问题 chip（如“单笔预算上限是多少？”/“员工出差住宿报销标准是多少？”）；点击后展示预览中的“有依据回答 + 引用卡”（含 `abstained=false` 样式）与“无依据拒答”样式（明确“未在现行政策中找到依据，已拒答”+ 说明）；标注“预览响应（M5b 接入真实 API）”。预留加载/错误样式但不联网。
- **评测视图（顶部 `评测`）**：左栏/右栏隐藏，内容全宽居中；顶部标题“评测结果”+ 说明“只读表格 · 示例快照（M5 后续接入真实报告）”；摘要行（简洁指标块，非图表）：CI `21/21`、Real acceptance `2/2`、RAG `recall@5 1.0` / `citation_accuracy 1.0` / `grounded 1.0` / `abstention 1.0（3/3）`，标注数据来源 `M4 已验证结果摘要 · 示例快照`；两张只读表（Ant Design `Table` 或语义 table，干净样式）：① 场景结果（场景/类别/结果/耗时/tokens/关键说明，示例节选≥8 行覆盖 happy/rag/recovery/transient/safety/toctou，含 `rag_runtime_policy_citations`）② RAG QA（问题/类别/是否可回答/是否拒答/引用命中/grounded，示例节选含 3 条无依据均拒答）；表格容器窄屏内部滚动，页面本身不横向滚动；**无图表/看板/canvas**。

### 3.4 静态预览数据、状态与 M5b 接口缝

- `src/data/preview.ts`（或 `src/preview/`）：全部 `PREVIEW_*` 命名、类型化、标注静态示例；领域数值与已验证事实一致（预算 `4000.00 CNY`、Aurora A1 5G `¥3,299.00`、保修 12 个月、数量 1、`quote_version`、政策引用 active v1 如 `policy-v1-budget-cap#chunk-0`、`policy-v1-approval`、`policy-v1-product-knowledge`；审批卡/订单号/收货人脱敏均为合成数据；不使用真实 token/密钥/完整 PII）。
- 状态管理仅用 React 内置（`useState`/`useReducer`/Context）；纯逻辑抽成可测函数（如 `canApprove(role, status)`、`canReconfirm(role, status)`、`canCreateRun(role)` 等）。
- **为 M5b 预留**：把“数据源/动作”集中在少量接口（如 `PreviewDataSource` 或组件 props：任务场景、引用、图步骤、问政策结果；回调 `onApprove/onReject/onReconfirm/onAskPolicy/onSend`），M5a 由本地 preview 提供，M5b 换成真实 API/SSE 不需要重写视觉组件；不要过度抽象。
- 安全：所有展示文本直接 `{text}` 渲染；禁用 `dangerouslySetInnerHTML`/`innerHTML`/`outerHTML`/`document.write`/`eval`/`new Function`；无外链图片/字体/脚本；M5a `src/` 中不出现 `fetch(`/`XMLHttpRequest`/`EventSource`（真实网络在 M5b 引入并由 source guard 更新）。不展示完整 payload/审计 hash/原始 JSON；不出现支付按钮。

### 3.5 测试、布局检查、CI、文档

- 前端测试（`vitest run`，jsdom；AntD 需要的 `matchMedia`/`ResizeObserver`/`getComputedStyle`/`scrollTo` 在 setup mock；React Flow 需要时在 setup 提供 `ResizeObserver`/`DOMMatrixReadOnly` 等最小 mock，并保留列表降级测试）：
  - Shell 渲染：品牌、`政策 v1`、角色切换、`工作台 | 评测` 切换、左栏/右栏、空状态、预览诚实标注。
  - 角色与审批：默认员工 → 批准/拒绝禁用 + 提示；切主管 → 可用；切财务 → 禁用 + 提示；`stale` 重新确认仅员工可用；composer 非员工禁用；点击批准/拒绝/重新确认在预览中只更新本地状态、不访问网络。
  - 审批卡状态：pending/stale/rejected/expired/approved 结果卡文案与关键约束（拒绝不自动重跑、过期默认拒绝、无支付按钮、明确不执行支付、金额/quote_version 展示）。
  - 运行图：固定节点存在、节点点击详情、回放上一步/下一步/播放暂停、切换列表视图；无拖拽/连线（只读）；状态/耗时展示。
  - 政策依据：引用卡字段（source_id/version/chunk/score/effective date/excerpt）、ask 预览有依据与拒答两种结果、无网络。
  - 评测视图：摘要数字、场景表/RAG QA 表行、无 canvas/svg 图表、切换视图保留角色状态。
  - **XSS/注入渲染**：把 `<img src=x onerror="window.__xss=1">`、`<script>window.__xss=1</script>`、`<svg onload=...>` 作为标题/详情/引用/回答文本传入 → 应按字面文本出现、DOM 中无注入的 `img/script/svg`、`window.__xss` 未定义。
  - **Source guard**：读取 `src/` 非测试源码断言不含 `dangerouslySetInnerHTML`/`innerHTML`/`outerHTML`/`document.write`/`eval(`/`new Function`/`fetch(`/`XMLHttpRequest`/`EventSource`；断言无外链 `http(s)://` 资源引用（注释/文本示例中的政策文案除外，按 import/src 资源检查）。
- 构建与类型：`npm run typecheck`、`npm run test`、`npm run build` 全过。
- **布局检查脚本** `scripts/check_frontend_layout.py`（复用现有 Python Playwright，不新增依赖；本地手工/主 Agent review 用，不纳入 pytest 计数）：启动 `npm run preview -- --host 127.0.0.1 --port 4173 --strictPort`（等待就绪、结束清理子进程），Chromium 打开并依次检查 `1440×900`、`1280×800`、`1024×768`、`768×1024` 的 `工作台`（空状态/待审批）、`评测` 视图：断言 `document.documentElement.scrollWidth <= window.innerWidth + 1` 且 `body.scrollWidth <= window.innerWidth + 1`（无页面级横向滚动），关键元素可见（顶栏、主区、右栏在宽屏可见）；保存脱敏截图到 `data/frontend-review/m5a/`（gitignored，不提交）供人类 review：至少 `workbench-empty-1440.png`、`workbench-pending-1440.png`、`workbench-stale-1440.png`、`workbench-approved-1440.png`、`policy-ask-1440.png`、`eval-1440.png`、`narrow-1024.png`、`narrow-768.png`；脚本退出码非 0 表示失败。
- **CI**（`.github/workflows/ci.yml` 新增 `frontend` job，不改既有 job）：`actions/setup-node@v4` Node `24` + npm cache（`frontend/package-lock.json`）；`npm ci`、`npm run typecheck`、`npm run test`、`npm run build`（`working-directory: frontend`）。
- 文档：`frontend/README.md`（技术栈/精确依赖版本与许可证表、目录结构、脚本、token/主题说明、角色/审批状态矩阵、预览 vs 真实链路、断点/布局策略、测试与布局脚本、M5a 限制）；`docs/handoff/M5a.md`（≤100 行：分支/commit、交付摘要、依赖表、测试/构建/布局脚本结果、截图本地路径、偏差/未运行/风险、给 M5b 的接口/替换点、重点 review 文件）。不改 `docs/project-state.md`、合同、ADR、`docs/design/*`、`eval/gate.yaml`、`backend/`、`fixture/`、`eval/`。
- Git：分支 `feat/m5a-frontend-shell`；小步提交（工程/依赖、token+shell、卡片与面板、测试/CI、文档/handoff）；`detect-secrets-hook --baseline .secrets.baseline` 对 tracked files exit 0（如行号漂移仅刷新 baseline，不提交密钥）；结束时 `git status` 干净，所有变更已提交当前分支。

## 4. 验收（主 Agent 复核）

- [ ] 工程可 `npm ci`/`typecheck`/`test`/`build`；依赖仅表内精确版本，`package-lock.json` 入库，无表外直接依赖。
- [ ] 视觉骨架覆盖顶栏/左栏/主区（空状态、任务流、推荐卡、审批卡全状态、结果卡、composer）/右栏（只读运行图 + 回放 + 列表降级、政策依据 + 问政策预览）/评测只读表格；现代 Agent 产品气质、简约克制、无花哨/无图表看板。
- [ ] 预览诚实标注未连接后端、无任何网络请求；角色语义与后端一致（员工发起/重新确认、主管审批、财务只读）；无支付按钮。
- [ ] 纯文本渲染、无 `dangerouslySetInnerHTML`/`innerHTML`；XSS 注入测试与 source guard 通过。
- [ ] `scripts/check_frontend_layout.py` 在 1440/1280/1024/768 全部无页面级横向滚动并产出本地截图；主 Agent 会查看截图 review 观感。
- [ ] CI 新增 `frontend` job；既有 Python 门禁不回归（本卡不改 Python 代码，主 Agent 抽查 `ruff`/单测）。
- [ ] `frontend/README.md` 与 `docs/handoff/M5a.md` 完成；未改合同/ADR/设计文档/`backend/`/`fixture/`/`eval/`/`docs/project-state.md`；未推远端/未改 main。

## 5. 环境提示

- Windows；Node `v24.15.0`、npm `11.12.1` 已安装；`frontend/node_modules` 尚未安装（首次 `npm install` 需联网，之后测试/构建离线）；Python 现有 Playwright + Chromium 可用于布局脚本（`uv run python scripts/check_frontend_layout.py`）。
- 不要修改/读取 `.env`；前端不引入任何密钥配置；不启动 Docker/后端。
- 结束确保 `git status` 干净、所有变更提交到 `feat/m5a-frontend-shell`。

## 6. 最终回复（给主 Agent）

≤ 10 行：分支、commits、依赖安装/版本、`typecheck`/`test` 数量/`build` 结果、布局脚本结果与截图路径、偏差/风险、重点 review 文件；不贴大段代码/日志。
