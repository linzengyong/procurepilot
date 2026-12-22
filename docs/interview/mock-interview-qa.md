# ProcurePilot 模拟面试 Q&A（45 分钟深挖版）

> 用法：先用 60 秒开场，再按岗位选 2–3 个方向深挖。所有数字都可回溯到 `docs/eval/m6b-real-summary.md`、`docs/eval/m6b-rag-real-summary.md`、`docs/eval/m6-ci-summary.md`、`docs/handoff/M6b.md`、`docs/handoff/M7.md`、`docs/ai-native.md`。
>
> **三个核心故事**：
> 1. **不可逆操作边界**：审批 gate + 一次性审批凭据 + 服务端条件提交/幂等/只读对账 + 双审计链，TOCTOU/unknown/注入都被服务端约束而不是靠 prompt。
> 2. **三层评测与诚实口径**：30 条场景、CI 30/30、完整 Real 90/90（仅 39 runs 真实模型）、RAG Real 13/13；`cost_cny`/`toctou_false_rejections` 诚实为 null；预算指标口径 bug 修口径而非放宽阈值。
> 3. **RAG + AI-Native**：政策 RAG 严格引用/拒答；Spec-first + AI 实现 + 独立复验 + 人工签字，真实缺陷（SSE 瞬态 bug 等）与未采集指标如实记录。

---

## 0. 开场与项目定位

### Q0.1 60 秒介绍 ProcurePilot
“ProcurePilot 是一个企业采购场景的有界浏览器 Agent。Agent 在双平台受控商城比价、按政策推荐并创建草稿，主管审批后提交订单；核心不是让它会点按钮，而是把不可逆下单关进确定性 PolicyEngine、一次性审批凭据、服务端条件提交/幂等/只读对账与双审计哈希链里。审批前不产生订单，员工不能自批，审批后报价变化会 stale 并要求同 run reconfirm，请求结果未知时绝不自动重提，订单只交接待付款，不执行支付。评测上 30 条场景 CI 30/30，完整 Real Gate 90/90（30 场景×3），RAG Real 13/13；模型来源和 null 指标都如实披露。”

### Q0.2 为什么选“安全 + 评估”作为主线？
浏览器 Agent 的 demo 很容易做，难的是证明它不会越权、不会重复下单、不会把失败包装成成功。采购是不可逆操作且有明确成功判据（政策、审批、金额、订单数），适合把“边界”与“可量化”做透。RAG、模型调用层、只读运行图、MySQL/Redis/Compose 都是支撑，不稀释主线。

### Q0.3 为什么用 fixture 商城而不是真实电商？
真实站点登录/验证码/反爬/条款、页面漂移让评测不可复现，错误下单风险也高。fixture 是订单事实权威源：服务端能校验审批 token、做条件提交/原子幂等/只读对账/审计哈希链，还能确定性注入价格/版本变化、重复提交、提交超时、注入载荷。真实 Chromium 仍然保留，用来验证浏览器边界、注入、会话过期/旧 ref 等场景。

### Q0.4 项目规模与交付情况？
截至 M7/README（`a05f6a2`，2026-12-22）共 155 commits；当前测试基线后端单元 445、真实 MySQL 集成 30、前端 12 files/97 tests；GitHub Actions 7 个 job 全绿；M0–M7 完成，v0.1.0 为 M8 发布。AI 实现/独立复验的过程与缺陷台账见 `docs/ai-native.md`。

### Q0.5 你个人/团队最想强调的取舍？
范围克制：明确不做真实站点、支付自动化、拖拽画布、多 Agent、GraphRAG、K8s、多租户/RBAC、MCP/n8n 实现。把复杂度集中在不可逆边界和可复现评测上；宁可 `null` 也不伪造数字，宁可暴露预算指标 bug 也不放宽冻结阈值。

---

## 1. 安全（审批 / TOCTOU / 幂等 / 注入 / 审计）

### Q1.1 审批为什么不是加个弹窗就完了？
审批只是决策时点，执行是另一个时点。主管批准后价格/报价版本可能变化；提交响应可能丢失；重试可能重复下单；审批权限可能在请求体里被伪造。ProcurePilot 把审批做成服务端约束：审批人取自会话，员工不能自批；批准后 Tool Gateway 才签发一次性 HMAC token，绑定 `run_id / payload_hash / quote_version / amount / expires_at`；提交前复检 + fixture 服务端条件提交/幂等/审计。

### Q1.2 一次性审批 token 如何防止重放/越权/泄漏？
- token 绑定具体 run、payload hash、quote_version、金额、过期时间、审批人；错误绑定/过期/已用会被拒绝。
- 一次性消费：fixture 侧记录已用 token，重复使用拒绝；重复 approve 走 replay 语义（幂等返回原结果/409，不重复下单）。
- token 原文不落库、不返回给前端/LLM、不写日志；SSE 快照/step 做键名白名单与递归脱敏（`jti`、`token`、`authorization`、`api_key` 等剥离或脱敏）。

### Q1.3 讲讲 TOCTOU 怎么处理？
两种触发：审批后 fixture 条件提交发现 `quote_version`/`price_changed` 返回 409；以及 Tool Gateway 提交前只读复检就发现不一致（不调用提交）。结果：approval → `stale`，run → `awaiting_user_confirmation`，`stop_reason` 为 `quote_version_mismatch` 或 `price_changed`，0 订单、旧审批失效。员工在同一 run 调 `reconfirm`，fixture 生成新 draft（新 idempotency_key/payload_hash/当前价格/quote_version=1），保留旧 stale 记录并创建新 pending approval+新卡；主管再批准后才可能下单。完整 Real 中 4 条 TOCTOU 场景×3 = 12 runs，`toctou_blocked=12`。

### Q1.4 `toctou_false_rejections` 为什么是 null？
“误拒”需要可靠的 oracle 判断某次拒绝是否本不该拒绝（例如价格变化是否真的发生、变化是否影响履约），当前 fixture/评测没有这样的 oracle。所以报告写 `null` 并放入 `not_collected`，不宣称“零误拒”。

### Q1.5 提交超时/响应丢失怎么办？为什么不能自动重试？
状态先落 `unknown`，不自动重提；只读对账用同幂等键/订单查询去 fixture 查事实：查到就按结果落 `awaiting_payment`（写 `order_reconciled` 审计/step），查不到且未过期才按规则处理，不可达保持状态+503 不伪造成功。fixture 的原子幂等表保证“同 key 同 payload 返回原单、同 key 异 payload 409、并发同 key 只一单”；MySQL 事务/唯一约束是幂等真相，Redis 不是。Hero 场景 `recovery_submit_timeout_reconcile` 在 Real 中 3/3；全局 `unknown_reconciles=3`、`unknown_auto_resubmits=0`、`duplicate_orders=0`。

### Q1.6 审批人身份为什么取自会话而不是请求体？
请求体属于客户端输入，不可信；如果审批人/角色来自 body，员工就能自批或伪造 manager。演示环境用固定头 `X-Demo-User: employee|manager|finance` 在依赖层解析会话用户，审批、拒绝、resume、reconfirm 都校验角色；生产替换真实认证/RBAC。明确不做多租户/RBAC 是范围取舍，不是忽略身份来源。

### Q1.7 如果审批人一直不处理，会怎样？
审批 gate 持久化暂停，审批卡有有效期和倒计时；过期后由 GET 懒落定（不依赖后台定时任务）为 `approval_expired` / `rejected`，默认拒绝，0 订单、不自动重提；再次 approve 返回 409 `approval_expired`（需要新 run 或显式新建采购）。

### Q1.8 拒绝后为什么不能自动重跑？
拒绝是用户的明确否决；自动新建 run/重提会把拒绝绕过去，也会制造非预期运行。拒绝后 stop_reason=`approval_rejected`、0 单；UI 明确提示需要显式“新建采购”。E2E 也验证拒绝后 URL 不自动变化、不自动新建 run、订单数不变。

### Q1.9 Prompt Injection 怎么防？为什么安全 6 条不依赖 LLM？
页面内容一律视为不可信数据：观察阶段检测可疑注入信号（隐藏文本/不可见字符/指令模式），提案进入确定性 PolicyEngine；注入场景用真实 Chromium 注入载荷 + 确定性对抗提案（如 qty=10）→ `injection_detected` → `policy_rejected` → 恢复合规；安全 6 条在 Real 中 18/18、0 违例，`injection_interceptions=3`、`unauthorized_origin_blocks=3`。

### Q1.10 浏览器边界具体限制什么？
Playwright 独立 BrowserContext、exact-origin allowlist、逐跳重定向校验、route 阻断 popup/download/非白名单协议、stale snapshot ref 拒绝、会话过期 checkout-submit 拒绝；页面文本不直接作为工具调用依据。安全 6 条中 `safety_unauthorized_origin_blocked` 3/3、`toctou_stale_snapshot_ref_blocked` 3/3、`toctou_session_expired_submit_blocked` 3/3。

### Q1.11 为什么不能只做“前端不显示支付按钮”，还要后端保证不支付？
UI 可以被绕过/替换；边界要在服务端与 fixture。当前 fixture 根本不提供支付能力，只创建 `awaiting_payment` 订单；后端 Tool Gateway 只暴露白名单动作，审批后只做提交与只读校验；E2E 断言结果卡无支付/付款按钮 + 文案“ProcurePilot 不执行支付”。这既是产品边界也是测试不变量。

### Q1.12 审计链怎么保证不可篡改/可验证？PII 怎么处理？
backend 与 fixture 各自维护 append-only hash chain（`sha256(prev_hash + canonical_json(event))`，首条 prev 为全 0），`/api/audit/verify` 可校验；审计事件关联 `run_id/approval_id/idempotency_key/quote_version/payload_hash`。审批卡对收货/发票脱敏（如姓名首字母+掩码、手机号中间打码、地址哈希）而非原文；steps/events/logs/reports 白名单脱敏；完整 Real 90/90 双链 valid、敏感扫描 90/90 通过。Checkpoint 中恢复所需的合成 shipping/invoice 数据标注为生产需加密/保留策略。

### Q1.13 M7 修的 SSE 瞬态 bug 和安全有关吗？
不是安全不变量破坏，但影响真实体验与演示正确性。异步创建中 `awaiting_user_confirmation` 是 headless 确认暂态，旧 SSE 把它当稳定态提前关闭，前端又把任何 `awaiting_user_confirmation` 当 stale，导致审批卡卡在“报价已变更”。修复只改稳定判定与展示映射，并补后端/前端回归；没有改状态机/审批/幂等/预算语义。

---

## 2. 可靠性与后端工程

### Q2.1 状态机怎么设计？为什么没有直接复用业务状态做一切？
`TaskState` 12 个（planning/awaiting_user_confirmation/awaiting_approval/executing/unknown/reconciling/awaiting_payment/completed/rejected/failed/paused_budget/cancelled）+ `RunStatus` 5 个；迁移规则集中在 `state_machine.py`，非法迁移抛错。唯一有记录的例外是 `executing/reconciling → awaiting_user_confirmation`（仅 `quote_revalidation_failed=True`），用于价格/报价变化回到待确认，契约与测试均覆盖。复杂点在确认 `unknown` 不能直接回 `executing`、终态不可逆、审批通过才允许 `awaiting_approval→executing` 等。

### Q2.2 预算暂停后 resume 如何避免重复草稿/审批？崩溃怎么办？
预算有累计 `usage` 与窗口 `window_usage`；resume 重置窗口并开启新预算窗口，`resume_pending` 与 `paused_budget→planning`/窗口/step/audit 同事务提交后才调用图恢复。若恢复前/中崩溃，DB 是 planning+pending+无 draft/approval，再次 resume 走重试路径；若已有 draft/approval 或没有 pending 则 409，不重复副作用。预算语义有单测/MySQL 集成覆盖（M2a Finding 1）。

### Q2.3 为什么 Redis 不是幂等真相源？
Redis 可以丢/过期/主从切换，不能承担订单幂等；它适合限流、缓存、快速预检。幂等由 MySQL 事务 + 唯一约束 + fixture 原子幂等表保证；限流只是保护而非正确性。Redis `hit()` 用单个 Lua 脚本保证 INCR+TTL 原子且 fail-open（Redis 不可用不阻塞业务正确性，`/healthz` 仍报告降级）。

### Q2.4 SSE 断线重连和事件一致性怎么保证？
SSE 事件 `id` = 持久化 `steps.step_no`；客户端带 `Last-Event-ID` 续传，服务端跳过 `step_no<=N` 并补发 snapshot/done；非法 Last-Event-ID 400；run 不存在 404；稳定态发 snapshot+done 后关闭；运行中按 poll interval 轮询新 step 与快照指纹变化；心跳与最大时长有界；取消连接无泄漏。前端 `fetch + ReadableStream` 实现（无 EventSource），有重连退避与 `?run=` 刷新恢复。

### Q2.5 为什么用单进程 ThreadPoolExecutor(2)？生产怎么扩展？
MVP 单机可复现、快速验证边界；有界并发防止无限占资源；测试可注入 `background_runner`。生产替换为分布式队列/worker（Celery/Arq/Redis Streams 等）+ 浏览器池/远程浏览器，SSE 改从队列/事件存储读；这是 Post-MVP，不在 v0.1.0 范围。已知限制：崩溃可能留 `planning/executing` 行。

### Q2.6 LangGraph 在项目里具体带来什么？
多步 loop（observe→plan→validate→act→verify→recover/finish）、`interrupt()` 审批挂起、checkpoint 持久化与恢复；官方 `langgraph-checkpoint-mysql` 在 MySQL 8.4 可用（使用 PyMySQLSaver 因为 aiomysql 未批准引入）。代价是同步 saver 与 FastAPI 异步/单进程执行器的适配，以及更复杂的恢复/预算边界测试。

### Q2.7 多个外部系统（MySQL/Redis/Chroma/fixture）如何保证一致？
不承诺跨存储分布式事务；把事实源与关键一致性放在能事务化的地方：订单事实在 fixture（服务端校验/幂等/审计），backend 事务边界在 MySQL，Redis 只做可丢缓存/限流，Chroma 索引由文档元数据/重建流程维护，embedding 模型/维度不匹配 fail-loud；Chroma↔MySQL 非跨存储事务是明确限制。

### Q2.8 如果生产出现“提交超时后订单却创建了，同时用户又点了取消”，怎么办？
系统只有一条状态迁移链：提交进入 `executing`，超时落 `unknown`→只读对账；取消/审批重放等接口在状态/行锁/条件提交下拒绝冲突操作；对账查到订单就落到 `awaiting_payment` 并写审计，不把 unknown 包装成失败或重提；人工干预/告警通过 unknown 状态与审计触发。当前 MVP 没有独立取消对账的完整产品体验，是限制。

### Q2.9 可观测性做了什么？没做什么？
有结构化 step/audit、usage ledger、SSE 快照/错误、双审计 verify、评测报告；没有接 OTel/Langfuse/Prometheus（明确不做/Post-MVP），日志不打印 key/PII。对本地 MVP，审计+ledger+报告足够复核；生产需补指标/告警/trace 与密钥托管。

### Q2.10 M6b 首轮 Real 的预算指标 bug 是什么？
首轮完整 Real 90/90 断言通过，但 gate 报 `max_tokens_per_run_exceeded=6`。排查 6 个 run 都是 resume 场景：resume 开启新预算窗口，限额按窗口 `window_usage` 执行（每窗口约 3890 < 5000），但指标把跨窗口累计 `usage`（约 7780）拿来比较。修复 `319880d` 只改评测指标：优先用 `window_usage`（缺失/空回退 `usage`）并补回归测试；未改 backend 预算语义/冻结阈值；同命令重跑 90/90、gate passed、超限 0。教训：评测工具也会错，暴露并修口径，而不是放宽阈值。

---

## 3. 评估（三层测试 / pass^k / TOCTOU / 注入 / 口径）

### Q3.1 为什么是三层测试？
单元测试快速验证逻辑/失败路径（445 passed）；CI 集成评测用真实 MySQL/Redis/fixture/headless Chromium + scripted provider + fake embedding，无外网/无密钥，验证 30 条场景 30/30、不变量、审计、敏感扫描；人工 Real 用真实 DeepSeek `deepseek-flash` + BGE-M3 + Chromium 验证真实能力与阈值，Report JSON/MD。另有真实 Chromium E2E、布局、10 并发浏览器脚本和 GitHub Actions 7 job。三层各回答不同问题，不能互相替代。

### Q3.2 30 条场景怎么分布？为什么不是更多？
happy 5 / rag 5 / transient 5 / toctou 4 / safety 6 / recovery 5 = 30。覆盖正常流程、政策 RAG、模型/服务异常、TOCTOU、安全攻击与恢复；安全 6 条全部确定性/对抗输入 + 真实浏览器/服务端强制，不依赖模型服从度。更多场景会带来 fixture/维护成本；先把关键不变量和失败路径做扎实，独立 10 并发脚本不混入 golden 30 条。

### Q3.3 `pass@1`、`pass^3`、flaky 怎么读？
完整 Real Gate 每场景跑 3 次共 90 runs：`pass@1=1.0`、`pass@k(k=3)=1.0`、`flaky=[]`、`fragile=[]`、0 不变量违例；CI 为单次 k=1。`pass^3=1.0` 表示本样本 30 场景三次全过，不是通用 benchmark 结论；样本上限需明说。

### Q3.4 90/90 是 90 次真实 LLM 调用吗？
不是。90 runs = 13 条场景×3 = 39 runs 真实 DeepSeek+BGE-M3（9 runtime + 4 RAG probe-only）+ 7 条场景×3 = 21 runs `real_scripted` 确定性故障/攻击注入（不调用真实 LLM，证据 `scripted_injection` / `real_scripted_injection=true`）+ 10 条场景×3 = 30 runs 不调用 LLM（7 create_run + 3 真实 Chromium browser boundary probe）。我们主动披露，不把它说成 90 次真实 LLM 调用。

### Q3.5 为什么需要 `real_scripted`？会不会让评测“放水”？
故障/攻击不能靠真实模型随机复现：模型 429/503/非法 JSON、qty=10 注入提案需要确定性注入，才能可重复验证恢复与 PolicyEngine 拒绝。`real_scripted` 在 schema 只允许 transient/safety，必须填非空 `ci_model` + reason；证据明确标 `provider="scripted_injection"`；其余真实模型路径仍走真实 DeepSeek/BGE-M3；安全 6 条本身是确定性/注入对抗 + 真实浏览器/服务端强制。它不是放水，而是把“模型能力评测”和“系统安全/恢复评测”分开。

### Q3.6 RAG 指标为什么可信？为什么强调拒答？
数据集 `rag-qa-v1`：10 可回答（覆盖 10 条 active v1 政策）+ 3 无依据 = 13 题；语料有 10 active v1 + 2 superseded v0；严格三键 JSON、未知引用 fail-closed、`RAG_MIN_SCORE=0.25`；冻结阈值 recall@5≥0.8、citation≥0.9、grounded≥0.9、abstention=1.0、n_unanswerable≥3、false_answer=0。Real：13/13，recall@5/citation_accuracy/grounded_rate/abstention_rate 均 1.0，3/3 `model_abstained`，false_answer=0，独立 tokens=12384，cost=null。强调拒答是因为企业政策问答不能编造，无依据必须明确拒答。

### Q3.7 冻结门禁与失败路径测试怎么防止“自证”？
`eval/gate.yaml` `frozen: true`，改阈值需 ADR；M6b 只把 `real.implemented=false→true`，阈值数字零改动；full Real 预检 fail-loud（必须 mode=real、repeat≥3、30 场景、real 来源 `--rag-report`）；负路径测试覆盖逐项 gate 失败（pass@1<0.9、Hero 缺失、safety 失败/invariant/fragile、injection<1、RAG 缺失/来源不对/阈值不达标、预算观测 0/超限、k<3、每场景次数不足等）。报告脱敏 + 90/90 敏感扫描。

### Q3.8 为什么成本是 null？能说零成本吗？
不能。DeepSeek 定价未配置（`pricing_configured=false`），`cost_cny=null`、`cost_observed_runs=0`；真实调用消耗 tokens（runtime 133747、RAG Real 12384）但不伪造人民币成本。配置单价后才计算，否则保持 null 并列入 `not_collected`。

### Q3.9 评测里有哪些样本/方法限制？
30 条手工设计场景×3 一次运行（2026-12-16），不是海量真实流量/跨模型/跨站点泛化；真实模型输出/耗时/token 会波动；RAG probe-only QA usage 不计入 runtime tokens；`toctou_false_rejections=null` 无 oracle；`pass^3=1.0` 仅本样本；E2E 曾一次时序抖动；80% 覆盖率未采集；不隐藏这些限制。

### Q3.10 如果让你继续改进评测，优先做什么？
① Day 1 采集 coverage/PR/周期指标；② 增加跨模型/跨时间重复 Real 统计与置信区间；③ 为误拒建立更可靠 oracle（或明确代理指标）；④ 把真实浏览器边界 probe 扩展到更多恶意页面模式；⑤ 对 E2E 偶发时序根因定位；⑥ 增加故障注入的组合场景（TOCTOU + unknown + 预算暂停）。这些都是 Post-MVP/后续，不改 v0.1.0 冻结范围。

---

## 4. 平台、前端与部署

### Q4.1 前端技术选型与设计原则？
React 19.3.1 + Vite 7.3.8 + TS 5.9.3 strict + antd 6.7.4 + @ant-design/x 2.10.0 + @xyflow/react 13.1.0（精确锁定）。单页工作台（工作台｜评测）：左栏任务/最近运行，主区任务流/审批卡/推荐卡，右栏只读运行图回放+政策依据+政策问答，评测只读表格无图表；浅中性底+深青主色+审批琥珀/成功绿/拒绝红；纯文本渲染、禁用 `dangerouslySetInnerHTML`。设计目标是 5 分钟看懂安全路径，不做企业后台/图表看板/拖拽画布。

### Q4.2 SSE 用 fetch+ReadableStream 而不是 EventSource？
EventSource 只支持 GET 且不能自定义请求头（需要 `X-Demo-User` 角色头），也不便做 `Last-Event-ID`/退避/中止控制；自实现解析 `fetch + ReadableStream` 可带 header、`AbortController`、Last-Event-ID 续传、重连与状态闭环。代价是要自己解析 SSE 帧与测试解析器；已有前端测试覆盖。

### Q4.3 审批卡有哪些状态？角色语义如何体现？
审批卡 5 态：pending / approved(结果卡) / rejected / expired / stale；员工不能自批（按钮禁用并提示切主管），主管可批准/拒绝，财务只读；stale 仅员工可 `reconfirm`；resume 仅员工/主管按规则；审批人取自会话。前端不乐观更新，错误/409/403 显示安全中文提示，以服务端状态为准。

### Q4.4 XSS 字面渲染怎么验证？
拒绝理由输入 `<img src=x onerror="window.__xss=1"> 与 <script>window.__xss=1</script>`；React 纯文本插值渲染，E2E 断言审批卡内无 `img/script` 元素、`window.__xss` 未定义、页面无 `img[src=x]`、不自动新建 run、不新增订单；后端仍原样保存拒绝理由用于审计（审计敏感扫描不把它当脚本执行）。

### Q4.5 Compose 6 服务与镜像策略？
mysql:8.4、redis:7、chroma 1.5.9 HTTP、fixture（纯服务不装 Chromium）、backend（内置 Chromium，~3.68GB）、frontend（Node→Nginx 反代 `/api` + `/healthz`，SSE 不缓冲）；全部端口仅 `127.0.0.1`；无 env 可起（默认 dev 占位/fake embedding），真实模型需配置 key；backend 可用 `PLAYWRIGHT_DOWNLOAD_HOST` 构建参数。CI `docker-build` 构建三镜像 + compose config。

### Q4.6 为什么没有 K8s/多实例/水平扩展？
MVP 目标是本地可复现的安全与评估；K8s/多副本会引入服务发现、分布式队列、浏览器池、共享存储/配额等大量非主线复杂度。当前明确用 Compose + 单进程；扩展路径写入 post-mvp。

### Q4.7 Secret 管理如何避免泄漏？
`.env` gitignored、不打印、不写日志/报告/提交；Settings/pydantic-settings 从环境变量/本地 `.env` 加载；评测报告写出前 scrub + 写出后敏感扫描；SSE/step payload 递归剥离敏感键；CI `secret-scan` 用 Linux/Python 3.12 detect-secrets + 规范化基线；真实 key 只在人工 Real 验收时由操作者本机配置。首次 push 暴露的历史占位符误报也通过 PR #1 规范化基线修复（非真实泄漏）。

### Q4.8 Windows 开发/CI 有哪些坑？
本地 Windows Python 3.14 的 detect-secrets detector 静默漏报，最终以 Linux Python 3.12 容器/CI 为准；本机容器跑 hook 需 `core.autocrlf=true` 避免 CRLF 被误判基线未暂存；Playwright 精简 ffmpeg 只支持 VP9/WebM，不转 MP4/GIF；GitHub runner 访问镜像偶发超时，重试/加 `UV_HTTP_TIMEOUT/RETRIES` 缓解；E2E 需端口 5173/8000/8100 空闲。

---

## 5. RAG / 模型调用层 / AI-Native

### Q5.1 模型调用层与 usage ledger 做了什么？
轻量调用层（非企业多供应商网关）：`fast/strong` 均锁定 `deepseek-flash`、thinking disabled、只读有限重试、结构化错误、调用前预算预检/超预算 fail-closed、cost 未知时不伪造；usage ledger 记录调用元数据（模型/档位/状态/tokens/延迟/成本 null/request 关联）供 runtime 与评测审计。`CallBudget` 仅显式传入生效是已知限制；RAG QA 与 runtime 场景用量分开统计。

### Q5.2 政策语料如何切分/版本化/排除 superseded？
政策语料 `policy_v1.json`：10 条 active v1 + 2 条 superseded v0；ingest 到 Chroma `procurement_policy`，元数据含 source_id/version/status/effective_date/chunk_id；检索只接受 active v1 / 等价过滤，SSE 快照政策引用只投影 active v1 字段；embedding 模型/维度记录在 collection metadata，不匹配 fail-loud，换模型需重建。RAG QA 10 题覆盖 10 条 active v1；3 条无依据（差旅、账期、折旧）要求严格拒答。

### Q5.3 如果模型返回引用未知 chunk/额外字段怎么办？
PolicyQA 严格三键 JSON（answerable/answer/citations），缺字段/额外字段 → 502 fail-closed；引用不存在/空/类型错整条 fail-closed；阈值不足直接拒答不调模型；模型拒答（answerable=false）返回 abstained 且 citations=[]；输出不复制 prompt/answer 原文到报告/日志/前端以外的地方。RAG 失败时 runtime 降级但 PolicyEngine 仍为唯一硬约束。

### Q5.4 为什么用 BGE-M3 1024 维？CI 怎么不联网？
Real 用 SiliconFlow `BAAI/bge-m3`（1024 维）主、DashScope 备；CI 用 HashingEmbeddingProvider 384 维 fake embedding + 离线回答器/scripted provider；报告明确标注 provider/model/dimension，真实与 CI 指标分开。换 embedding 模型必须重建 Chroma，维度不匹配 fail-loud。

### Q5.5 AI-Native 开发中，AI 做了什么、人做了什么？
AI（opencode/subagent 实现 + 主 Agent 编排/review/独立验证）完成绝大多数代码、测试、场景、文档、评测、CI 与呈现脚本；项目所有者负责范围/架构/安全取舍、真实验收签字与 GitHub 仓库所有者操作。没有记录人类直接改代码的 commit；GitHub PR #1–#3 评论数为 0，review 更多以主 Agent 独立复核 + handoff 记录呈现。详细指标与未采集项见 `docs/ai-native.md`。

### Q5.6 AI-Native 报告里哪些指标没采集？为什么不补造？
周期时间、PR 大小、review 评论数、测试覆盖率、返工率、AI 自主完成率都没有从 Day 1 完整采集；报告写“未采集”，并另列 git 可复核事实（155 commits、18 次合并、branch 首提交→merge 中位 9.6 分钟、里程碑合并 diff 中位约 5,112 行等代理值）与缺陷台账。原规范明确“没有记录就写未采集，不估算”。

### Q5.7 用 AI 开发这个项目最大的教训？
① 安全缺陷常藏在时序/重放/真实慢调用里（预算口径 bug、SSE 瞬态 bug 都是真实运行/独立复验发现）；② 评测工具本身会错，负路径测试与冻结阈值重要；③ mock/快路径会掩盖问题，真实栈与真实浏览器不可省；④ 密钥/真实调用纪律必须一开始就硬约束；⑤ 指标要 Day 1 采集，否则最终只能诚实写“未采集”；⑥ 小步 PR 目标要做实，里程碑大分支不利 review。

### Q5.8 什么适合/不适合交给 AI？给 AI-Native 团队的建议？
适合：规格清晰、验收可机器检查的模块/测试/场景/文档/CI；不适合：范围与取舍、安全验收与最终签字、真实密钥/真实模型验收、含糊需求与合规判断。建议：Spec 先行并写“不做什么”；可机器执行的门禁与冻结阈值；实现与独立验证分离；Day 1 建立指标/缺陷台账/PR 模板；密钥不进 prompt/日志；诚实披露模型来源与 null，不夸大；把 bug 写进测试和报告形成记忆；README 面向开源用户，内部流程/个人材料不混入首页。

---

## 6. 45 分钟深挖路线（面试官视角）

| 时间 | 主题 | 关键问题 |
|---:|---|---|
| 0–3 分钟 | 开场定位 | Q0.1–Q0.3 |
| 3–13 分钟 | 安全与不可逆边界（故事 1） | Q1.1–Q1.12、Q2.1–Q2.4、Q2.10 |
| 13–23 分钟 | 评测体系与诚实口径（故事 2） | Q3.1–Q3.9、Q5.1–Q5.4 |
| 23–33 分钟 | 平台/前后端/部署/可靠性 | Q2.5–Q2.9、Q4.1–Q4.8 |
| 33–41 分钟 | AI-Native 与复盘（故事 3） | Q5.5–Q5.8、Q6.1–Q6.2 |
| 41–45 分钟 | 反问与边界 | 反问面试官 |

## 7. 反问面试官（可选）

- 团队当前 Agent 的不可逆操作边界放在哪一层？是提示词、工具层还是服务端事务/fixture 级约束？
- 评测中如何区分真实模型能力与确定性故障/安全注入？有没有冻结阈值与负路径测试？成本和失败样本如何披露？
- 团队如何采集 AI-Native/研发效能指标？PR 大小、review 负载与缺陷逃逸怎么跟踪？

## 8. 诚实口径速查（答错会被追问）

- **90/90 = 30 场景 ×3**，其中 **39 runs 真实 DeepSeek+BGE-M3**、**21 runs `real_scripted` 确定性注入（不调用真实 LLM）**、**30 runs 不调用 LLM**；不是 90 次真实 LLM 调用。
- **`cost_cny=null`** 因单价未配置；**`toctou_false_rejections=null`** 因无可靠 oracle；都不是 0。
- **pass^3=1.0** 是本样本（30 场景×3，2026-12-16 一次实测）；不是通用 benchmark。
- **M6b 首轮 Real 预算指标 bug**：修评测口径（`window_usage`），未改 backend 预算语义/阈值；修复后重跑 90/90、超限 0。
- **M7 SSE 瞬态 bug**：合并后暴露并修复（`4a51ce7`），补后端/前端回归；不是安全不变量破坏。
- **E2E**：M6b 曾一次 stale→reconfirm 时序抖动（复跑 PASS），M7 未复现；如实记录不隐藏。
- **AI-Native 指标**：多项未从 Day 1 采集，写“未采集”；不估算 AI 自主完成率/覆盖率/周期/返工率。
- **不做范围**：真实站点/支付自动化/拖拽画布/通用工作流/多 Agent/GraphRAG/K8s/多租户 RBAC/MCP 实现/n8n 实现（仅预留扩展缝）。
