# M7 媒体资产说明

> 本目录是投递/演示用成片与截图（已入库、控制体积）。原始 1440×900 录屏、临时截图与日志保存在 gitignored 的 `data/frontend-review/m7/`，不提交。

## 资产清单

| 文件 | 规格 | 说明 |
|---|---|---|
| [`procurepilot-demo-90s.webm`](procurepilot-demo-90s.webm) | 1280×800 · VP9 WebM · CRF 36 · **1:31.5** · 2.42 MB | 90 秒速览：示例任务/审批卡 → 主管批准/结果卡 → TOCTOU 故障注入 stale → 同 run reconfirm 再批准 → 评测 30/90/13；屏幕字幕 + 指针标记，无配音 |
| [`procurepilot-demo-full.webm`](procurepilot-demo-full.webm) | 1280×800 · VP9 WebM · CRF 36 · **3:23.4** · 5.75 MB | 3–5 分钟完整流程：工作台、政策引用、只读运行图回放/列表、政策问答（有依据/拒答）、拒绝 + XSS 字面渲染、TOCTOU stale/reconfirm、评测视图；屏幕字幕 + 指针标记，无配音 |
| [`architecture.svg`](architecture.svg) / [`architecture.png`](architecture.png) | 1440×930 | 架构图源文件（SVG）与 PNG 版本；数字来源见 `docs/eval/m6b-*.md` 与 `docs/eval/m6-ci-summary.md` |
| [`procurepilot-one-pager.pdf`](procurepilot-one-pager.pdf) | A4 单页 PDF | 项目速览打印版（源：`docs/presentation/one-pager.html` / `.md`） |
| [`screenshots/`](screenshots/) | 1440×900 PNG ×11 | 干净界面截图（无字幕遮罩），取自 2026-12-22 完整流程真实本地录制 |

### 截图清单（`screenshots/`）

| 文件 | 画面 |
|---|---|
| `01-empty.png` | 空状态 + 顶栏“后端已连接/审计链有效” |
| `02-pending-approval.png` | 示例任务完成、推荐卡、审批卡待审批（员工按钮禁用/提示切主管）、运行图 |
| `03-policy-citations.png` | 政策依据：3 条 active v1 引用（保修/预算/品牌），无 superseded v0 |
| `04-approved-result.png` | 主管批准：结果卡“订单已创建 · 等待人工付款”、真实订单号、审计校验通过、不执行支付 |
| `05-policy-qa-grounded.png` | 政策问答有依据：4000.00 CNY + `policy-v1-budget-cap#chunk-0`（v1/active） |
| `06-policy-qa-abstained.png` | 政策问答无依据：`model_abstained`，严格拒答，0 引用 |
| `07-rejected-xss.png` | 主管拒绝：`<img onerror>` / `<script>` 载荷按字面文本渲染，0 订单，不自动重跑 |
| `08-stale-reconfirm.png` | TOCTOU：`quote_version 1 → 2`、`quote_version_mismatch`，待员工重新确认，0 订单 |
| `09-reconfirmed-approved.png` | 同 run reconfirm → 主管再批准：只创建一笔新订单，审计通过，待人工付款 |
| `10-eval-summary.png` | 评测汇总：CI 30/30、Real 90/90（scope full）、RAG Real 13 题四项 1.0；本地最新报告来源 |
| `11-eval-rag-table.png` | 评测只读表格：RAG QA 13 题（10 命中 + 3 拒答）与场景结果表尾部；无图表 |

## 录制环境与诚实披露

- 录制时间：**2026-12-22 00:09–00:13（本地 CST）**，即 `2026-12-21T16:09–16:13Z`；本地真实配置：
  - 模型：DeepSeek `deepseek-flash`（thinking disabled）；
  - Embedding：SiliconFlow `BAAI/bge-m3`（1024 维）；
  - 真实 Chromium（Playwright）、MySQL 8.4、Redis 7、fixture 商城（`http://127.0.0.1:8100`）、FastAPI 后端、Vite dev 前端；
  - 评测页来源：本地最新评测报告（`m6a-main-ci` CI 30/30、`m6b-real` Real 90/90 scope full、`m6b-rag-real` RAG Real 13 题；报告生成于 2026-12-16，原始文件在本地 gitignored `data/eval-reports/`）。
- 两段视频均由 [`scripts/record_demo.py`](../../scripts/record_demo.py) 自动录制：
  - 页面像素录制（无头 Chromium `record_video`），原始输出 1440×900 VP9；用 Playwright 自带 ffmpeg 压到 1280×800 CRF 36（仅用于减小仓库体积；Playwright 精简 ffmpeg 只支持 VP9/WebM，不转 MP4/GIF）；
  - 屏幕字幕与环境标签（`真实本地配置 · DeepSeek deepseek-flash + SiliconFlow BGE-M3 · 真实 Chromium/MySQL/Redis/fixture`）、指针圆点与点击涟漪由录制脚本在页面 DOM 注入（位于 React 根之外、仅录制期存在；截图时隐藏遮罩），**不修改产品功能/应用代码**；成片**无配音**，可按 [`docs/presentation/recording-guide.md`](../presentation/recording-guide.md) 人工录屏 + 配音替换/补充；
  - 视频中真实模型在合规集合内选择了 **Lumen L5（NorthShop NS-L5，¥3499.00）**；真实模型每次可能选择不同合规商品，截图/视频只是本次运行样本，不保证固定 SKU；
  - 审批卡收货/发票字段已脱敏；屏幕上的订单号为本地 fixture 合成订单号；画面不包含 key、`.env`、审批 token 原始值或完整合成 PII；
  - 录制脚本在录制前清空 fixture chaos，并在 90 秒/完整流程中分别注入 `quote_version_changed_after_approval`；结束清理 chaos；对应本地运行记录保存在开发库（非生产数据）。
- 口径：两段视频演示的是真实本地栈/真实模型路径；**完整 Real Gate 90/90（30 场景 ×3）** 的摘要见 [`docs/eval/m6b-real-summary.md`](../eval/m6b-real-summary.md)，其中仅 13 条场景×3 为真实 DeepSeek+BGE-M3、7 条×3 为 `real_scripted` 确定性注入、10 条×3 不调用 LLM；**不要把视频或 90/90 说成“90 次真实 LLM 调用”**。`cost_cny=null`、`toctou_false_rejections=null` 的含义见摘要。

## 复现与重新生成

```powershell
# 1) 启动本地真实栈（MySQL/Redis + fixture + backend + Vite；见 docs/demo-90s.md §0-B）
# 2) 录制两段视频 + 干净截图 + 安全 meta.json（输出到 data/frontend-review/m7/）
uv run python scripts/record_demo.py --flow both

# 3) 仅重录某一段 / 仅截图 / 指定截图落库目录
uv run python scripts/record_demo.py --flow 90s --no-shots
uv run python scripts/record_demo.py --flow full --shots-dir docs/media/screenshots

# 4) 压制到 1280x800（示例；ffmpeg 路径以本机 Playwright 安装为准）
$ff = "$env:LOCALAPPDATA\ms-playwright\ffmpeg-1013\ffmpeg-win64.exe"
& $ff -y -i data\frontend-review\m7\procurepilot-demo-90s.webm `
  -vf scale=1280:800 -c:v libvpx-vp9 -b:v 0 -crf 36 -row-mt 1 -deadline good -cpu-used 4 -an `
  docs\media\procurepilot-demo-90s.webm
```

- 脚本安全断言：结果卡无支付/付款按钮、`ProcurePilot 不执行支付`、审计校验通过、XSS 载荷不生成元素且不执行、拒绝不自动新建 run、stale/reconfirm 同 run 且 0 订单、reconfirm 后仅 1 笔新订单、评测页 30/30 + 90/90 + 30 行 + 13 行且无 canvas/svg；`meta.json` 只含脱敏摘要（不含 key/token）。
- 若使用离线 Scripted 栈录制，必须传 `--disclosure "离线 Scripted 模式（scripted provider + fake embedding + 真实 Chromium）"`，不得沿用默认真实配置标签。
- 原始录制文件、失败尝试视频与日志均在 gitignored 的 `data/frontend-review/m7/`，不进入仓库。
