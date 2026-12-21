# M7 录屏操作指南（自动录屏 / 人工录屏 + 配音）

> 目标：产出能独立看懂的 **90 秒演示视频** 与 **3–5 分钟完整流程视频**，并且诚实标注模型/环境来源、不泄露任何 key/PII。
>
> 当前已由自动录制脚本产出两段带屏幕字幕与指针标记的 WebM（无配音）：
> - [`docs/media/procurepilot-demo-90s.webm`](../media/procurepilot-demo-90s.webm)
> - [`docs/media/procurepilot-demo-full.webm`](../media/procurepilot-demo-full.webm)
>
> 如果你要投递/面试，建议用下面的**人工录屏 + 配音**方式再录一版 90 秒视频（自动版可作分镜/字幕参考或备用）。

---

## 方式一：自动录屏（已有成片；重录也简单）

### 前提：本地真实栈已启动

1. 按 [`docs/demo-90s.md`](../demo-90s.md) §0-B 启动 MySQL/Redis、fixture（8100）、backend（8000）、前端 Vite dev（5173），确认 `http://127.0.0.1:5173/healthz` 返回 `database/redis/fixture = ok`，页面顶栏显示“后端已连接”“审计链有效”。
2. 本地报告（`data/eval-reports/m6a-main-ci`、`m6b-real`、`m6b-rag-real`）已存在时，评测页会显示“本地最新评测报告”；不存在则会回退内置快照并显示快照来源标签，脚本断言仍成立（30/30、90/90、30 行、13 行）。

### 运行

```powershell
# 两段一起录（约 6–7 分钟；90 秒 + 3–5 分钟）
uv run python scripts/record_demo.py --flow both

# 只录某一段 / 只出截图 / 指定输出目录
uv run python scripts/record_demo.py --flow 90s
uv run python scripts/record_demo.py --flow full --no-video
uv run python scripts/record_demo.py --flow both --out-dir data/frontend-review/m7
```

- **输出目录**默认 `data/frontend-review/m7/`（gitignored）：
  - `procurepilot-demo-90s.webm`（1440×900 VP9，约 18 MB，约 90 秒）
  - `procurepilot-demo-full.webm`（1440×900 VP9，约 30+ MB，3–5 分钟）
  - `screenshots/*.png`（干净 1440×900 截图，不含字幕遮罩）
  - `meta.json`（脱敏摘要：录制时间、时长、run id、评测来源；不含 key/token）
- 需要 fixture 管理 token 来切换 `quote_version_changed_after_approval` 故障注入：脚本先读环境变量 `FIXTURE_ADMIN_TOKEN`，没有则通过 `fixture.config.Settings()` 从本地 `.env`/环境加载；**全程只在内存中使用，不打印、不写文件、不会出现在屏幕/视频里**。如使用 Compose 默认配置，可在当前 PowerShell 会话设置 `FIXTURE_ADMIN_TOKEN` 环境变量。
- 脚本会做什么：
  1. 以无头 Chromium 打开 `http://127.0.0.1:5173/`，在页面注入**仅录制期存在**的 DOM 遮罩（底部字幕框 + 环境披露标签 + 指针圆点 + 点击涟漪），不修改 React 应用代码/产品功能；截图前会暂时隐藏遮罩。
  2. 驱动真实 UI 走完整流程：员工示例任务 → 待审批 → 主管批准 → 结果卡/审计通过 → 新采购 → fixture 故障注入（`quote_version_changed_after_approval`）→ 主管批准 → stale → 员工 reconfirm → 主管批准 → 评测视图；完整流程额外包含政策引用、政策问答（有依据/拒答）、主管拒绝 + XSS 载荷字面渲染、运行图列表视图等。
  3. 内置安全断言：结果卡无支付/付款按钮、`ProcurePilot 不执行支付`、审计校验通过、XSS 载荷不生成 `img/script` 且 `window.__xss` 未定义、拒绝不产生新 run、stale/reconfirm 不产生订单且同一 run、reconfirm 后只创建一笔新订单、评测页 30/30 + 90/90 + 30 场景行 + 13 RAG 行且无 canvas/svg 图表。
  4. 结束时清空 fixture chaos；失败时保留 `*-failed.webm` 便于排查（gitignored）。
- 字幕环境标签默认：`真实本地配置 · DeepSeek deepseek-flash + SiliconFlow BGE-M3 · 真实 Chromium/MySQL/Redis/fixture`。如果你改用离线/脚本化栈录制，**必须**显式传入 `--disclosure "离线 Scripted 模式（scripted provider + fake embedding + 真实 Chromium）"`，不能冒充真实模型。

### 压制到仓库成片（1280×800）

Playwright 自带的 ffmpeg 是精简版（只含 VP9/WebM；不支持 MP4/GIF 编码）。仓库成片用它将 1440×900 压到 1280×800、CRF 34–36，体积约 2–6 MB：

```powershell
$ff = "$env:LOCALAPPDATA\ms-playwright\ffmpeg-1013\ffmpeg-win64.exe"
# 若目录名不同，换成你自己的 ffmpeg-win64.exe 路径
& $ff -y -i data\frontend-review\m7\procurepilot-demo-90s.webm `
  -vf scale=1280:800 -c:v libvpx-vp9 -b:v 0 -crf 36 -row-mt 1 -deadline good -cpu-used 4 -an `
  docs\media\procurepilot-demo-90s.webm
```

- 核验：用任意播放器打开；或用同一 ffmpeg 抽帧检查：`-ss 30 -i <video> -frames:v 1 frame.png`。
- 若需要 GIF（非必须）：需系统安装完整 ffmpeg 或使用 ScreenToGif；项目不为此新增依赖。Playwright 精简 ffmpeg 没有 GIF 编码器。

---

## 方式二：人工录屏 + 配音（推荐投递版）

### 1) 录前准备（5 分钟）

- 启动本地真实栈（`docs/demo-90s.md` §0-B），确认健康检查与顶栏徽标；若使用 Scripted/Mock 栈，开场必须口播/字幕说明“当前为 Scripted/Mock 模式”。
- **干净画面**：只留浏览器窗口（推荐 Chrome/Edge），关闭无关窗口、聊天通知、系统通知、下载栏；**不要露出终端、`.env`、日志、邮箱/QQ、任何 key**。录屏工具选择“捕获浏览器窗口”而非整个桌面更稳妥。
- 浏览器：1440×900 或 1920×1080 窗口，缩放 100%；打开 `http://127.0.0.1:5173/`，确认 URL 没有旧 `?run=`，角色“员工”，视图“工作台”，空状态；顶栏“后端已连接”“审计链有效”。
- fixture chaos 必须为空（`GET /_chaos` 返回空，需本地 admin token；不要打印 token）。如需预热政策问答（首次 lazy ingest 可能慢），先在页面右侧问一次预算问题，等回答出现后刷新页面回到空状态。
- 本地评测报告已就绪时评测页显示“本地最新评测报告”（CI 30/30、Real 90/90 scope full、RAG 13 题）；否则显示“内置示例快照”标签，两者都诚实，但面试演示建议用本地报告。
- 先做一次 10 秒测试录制，确认：画面清晰、鼠标指针可见、麦克风出声、没有通知弹出、没有 key/终端画面。

### 2) 选录屏工具

**A. Windows 自带 Xbox Game Bar（最省事，无需安装）**

1. 打开浏览器窗口到演示起始页。
2. 按 `Win + G` 打开 Game Bar（首次可能提示“这是游戏吗？”忽略/继续）。
3. 在“捕获”面板确认麦克风图标已开启（需要配音时），选择捕获当前窗口（浏览器）。
4. 点击录制或按 `Win + Alt + R` 开始；倒计时/提示出现后按 5 秒呼吸再操作。
5. 按 `docs/demo-90s.md` §1 的分段脚本操作并讲解；结束后再按 `Win + Alt + R` 停止。
6. 视频保存到 `视频\Captures\`（`Videos\Captures`），文件名含时间戳；检查后用剪映/任意工具剪辑或转码。
7. 如需 3–5 分钟完整流程，按 [`docs/presentation/demo-full-flow.md`](demo-full-flow.md) 再录一条。

**B. OBS Studio（推荐，画质/音轨/窗口捕获更可控）**

1. 安装 OBS（如未安装）；新建“场景” → 添加“窗口采集”，选浏览器窗口；添加“音频输入采集”选麦克风。
2. 设置 → 视频：基础/输出分辨率 1440×900（或 1920×1080），FPS 30；输出 → 录制格式 mkv 或 mp4（或先录 mkv 再转封装）。
3. 设置 → 输出：录像质量“高质量/近似无损”，编码器 x264 或硬件编码；音频采样 48 kHz。
4. 先录 10 秒测试：看画面是否包含完整浏览器窗口、字幕/UI 是否清晰、麦克风音量正常（电平不要爆红）。
5. 点“开始录制”，按脚本操作；结束后停止录制，检查成片（重点看审批/stale/reconfirm 是否完整、结尾评测是否 30/30 + 90/90 + 13 RAG）。
6. 用剪映/达芬奇/OBS 剪辑：剪掉开头等待与口误；可加中文字幕；导出 1080p/720p MP4 或 WebM。

### 3) 操作脚本与讲稿

- 90 秒成片（与现有自动版一致）：[`docs/demo-90s.md`](../demo-90s.md) §1（开场 → 示例任务/员工不能自批 → 主管批准/结果卡 → TOCTOU stale → 同 run reconfirm 再批准 → 评测 30/90/13）。
- 3–5 分钟完整流程：[`docs/presentation/demo-full-flow.md`](demo-full-flow.md)（增加政策引用、只读运行图列表视图、政策问答有依据/拒答、主管拒绝 + XSS 字面渲染、完整评测表）。
- 语速建议：90 秒视频约 220–260 字中文口播，宁慢勿赶；关键安全点停顿 1 秒（“员工不能自批”“不执行支付”“0 订单”“只创建一笔新订单”）。

### 4) 剪辑与发布

- 90 秒版建议控制在 **85–95 秒**；完整版 **3–5 分钟（180–300 秒）**。
- 口播中不要夸大：90/90 是 30 场景 ×3（其中 13 条×3 真实模型、7 条×3 确定性注入、10 条×3 不调用 LLM），**不是 90 次真实 LLM 调用**；成本因未配置单价为 `null`，不是“零成本”；`toctou_false_rejections=null`，不是“零误拒”。
- 发布方式：
  - 把成片放到 `docs/media/`（建议 1280×800 或 1440×900 WebM，单文件 < 15 MB；或 MP4 + 链接到 Bilibili/YouTube/GitHub Release），更新 [`docs/media/README.md`](../media/README.md) 的来源/日期/模式说明。
  - 若要放进 GitHub README 内嵌播放：可将视频上传到 GitHub Release 附件或 issue 附件，复制 `https://github.com/user-attachments/assets/...` 链接嵌入；仓库内 `.webm` 以 Markdown 链接提供（GitHub 不保证仓库内视频直接内嵌播放）。
  - 不要把原始录屏、临时日志、`data/` 目录提交进 Git。

---

## 验收清单（录完对照）

- [ ] 时长为 90 秒左右（85–95s）或完整版 3–5 分钟。
- [ ] 画面能独立看懂：通过屏幕字幕或配音明确说出每一步在做什么、为什么安全（审批前 0 订单、员工不能自批、TOCTOU 拦截、reconfirm 同 run、不执行支付）。
- [ ] 明确标注环境：真实本地配置（`deepseek-flash` + `BGE-M3` + 真实 Chromium/MySQL/Redis/fixture）或 Scripted/Mock 模式。
- [ ] 无 key、无 `.env`、无终端/日志、无完整 PII、无未脱敏 token；审批卡脱敏字段正常。
- [ ] 评测页显示 30/30、Real 90/90（scope full）、RAG 13 题，来源标签如实（本地报告或快照）。
- [ ] 没有把 90/90 说成 90 次真实 LLM 调用；没有说“零成本/零误拒”。
- [ ] 成片与截图已放入 `docs/media/`，README/docs 链接可用；`data/` 未入库。
- [ ] 运行 `uv run ruff check scripts/record_demo.py` 通过；提交前 secret scan 通过（Linux/Python 3.12 或 CI 为准；本地 Windows Python 3.14 detector 不可信）。
