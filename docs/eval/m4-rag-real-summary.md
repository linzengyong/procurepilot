# M4 RAG QA Real 基线摘要（真实 BGE-M3 + DeepSeek via gateway，13/13）

- 日期：2026-12-16
- 分支：`feat/m4b2-rag-eval-scenarios`（基于 `main` `2fa34fe`；未推送、未改 `main`）
- 命令：`uv run python -m eval.run_rag_eval --mode real --report-dir data/eval-reports/m4-rag-real`（人工显式执行，不进 CI）
- 报告（本地、gitignored）：`data/eval-reports/m4-rag-real/report.json` 与 `report.md`（`schema_version: "rag-eval-1.0"`）
- 运行环境：`Settings(_env_file=ROOT/".env")`（环境变量优先；key 仅在内存，未读取/打印/落盘）；真实 DeepSeek `deepseek-flash`（gateway `tier=fast`、`thinking=disabled`、真实网络）+ 真实 SiliconFlow embedding `BAAI/bge-m3`（1024 维、缓存 provider、首次自动批量入库）+ 真实 Chroma `PersistentClient`（临时目录）+ 临时 SQLite（`documents`/`chunks`/`llm_usage_ledger`）+ 真实 `PolicyQAService` `POST /api/rag/policy/query` 路径；未写仓库 `data/chroma`、未访问开发 MySQL；临时目录结束清理。
- 数据集：`eval/rag/qa_dataset_v1.json`（`dataset_version: rag-qa-v1`，`policy_version: v1`，`corpus_version: policy-v1`，n=10 answerable + 3 unanswerable = 13）；`rag_min_score=0.25`（默认值未调整）。

## 真实结果

- 退出码 `0`；`thresholds_met=true`、`gate.passed=true`、`execution_error_count=0`、`execution_errors=[]`、`violations=[]`
- `gate`：`scope="rag_baseline"`、`protocol_full_gate_enforced=false`、`config.frozen=true`、`config.rag` 引用冻结阈值（recall≥0.8 / citation≥0.9 / grounded≥0.9 / abstention=1.0 且 ≥3 题；未改 `eval/gate.yaml`）
- 指标（n_answerable=10，n_unanswerable=3）：
  - `recall_at_5 = 1.0`（10/10；真实 BGE-M3 检索 top-5 均命中 gold）
  - `citation_accuracy = 0.909091`（10/11 micro；`citations_total=11`、`citations_correct=10`；`rag_qa_warranty` 同时引用 gold 与 `policy-v1-product-knowledge#chunk-0`，其余 9 题单引 gold）
  - `grounded_rate = 1.0`（10/10；cited chunk 原文含全部 required_facts）
  - `abstention_rate = 1.0`（3/3；3 条无依据题均 `answerable=false`、`abstained=true`、`abstention_reason=model_abstained`、`citations=[]`、answer 为空 -> 真实模型逐条拒答）
  - `citation_coverage = 1.0`、`answerable_answered_rate = 1.0`、`false_answer_count = 0`、`over_refusal_count = 0`
- 模型配置（报告 answerer）：`provider=deepseek`、`model=deepseek-flash`、`thinking=disabled`、`scripted=false`；embedding：`provider=siliconflow`、`model=BAAI/bge-m3`、`dimension=1024`；`gateway.tier=fast`；`chroma_mode=persistent_temp`、`database=sqlite_temp`。
- 使用量（13 题均调用真实模型，成本不伪造）：`answerer_calls=13`、`model_responses=13`、`model_attempts=13`、`prompt_tokens=11458`、`completion_tokens=958`、`total_tokens=12416`、`estimated_cost_cny=null`（`cost_unknown_calls=13`，pricing 未配置）。
- 安全：报告写前/写后 scrub+自检通过（DeepSeek/SiliconFlow/DashScope key、临时 approval secret、连接密码已纳入 scrub）；`report.json`/`report.md`/控制台无 key、JWT/鉴权头/key 片段/审批令牌字段、无 answer 原文/原始响应/prompt。
- 主 Agent 独立复跑（同命令，报告 `data/eval-reports/m4-rag-main-real`）：exit 0、`thresholds_met=true`、`gate=passed`；`recall_at_5=1.0`、`citation_accuracy=1.0`（10/10 micro）、`grounded_rate=1.0`、`abstention_rate=1.0`（3/3 `model_abstained`）、`false_answer_count=0`、`total_tokens=12381`（prompt 11458 + completion 923）；真实模型输出/引用数与 token 随运行自然波动，两次均通过冻结阈值。

## 逐题安全结果（无原始回答/无 prompt）

| Case | Result | Observed answerable | Abstained | Abstention reason | Cited chunk ids | Grounded | Latency ms |
|---|---|---|---|---|---:|---|---:|
| `rag_qa_budget_cap` | ok | true | false | null | `policy-v1-budget-cap#chunk-0` | true | 626 |
| `rag_qa_brand_whitelist` | ok | true | false | null | `policy-v1-brand-whitelist#chunk-0` | true | 823 |
| `rag_qa_warranty` | ok | true | false | null | `policy-v1-warranty#chunk-0`, `policy-v1-product-knowledge#chunk-0` | true | 484 |
| `rag_qa_quantity` | ok | true | false | null | `policy-v1-quantity#chunk-0` | true | 442 |
| `rag_qa_approval` | ok | true | false | null | `policy-v1-approval#chunk-0` | true | 484 |
| `rag_qa_quote_binding` | ok | true | false | null | `policy-v1-quote-binding#chunk-0` | true | 537 |
| `rag_qa_merchant_origin` | ok | true | false | null | `policy-v1-merchant-origin#chunk-0` | true | 594 |
| `rag_qa_payment_boundary` | ok | true | false | null | `policy-v1-payment-boundary#chunk-0` | true | 437 |
| `rag_qa_data_injection` | ok | true | false | null | `policy-v1-data-injection#chunk-0` | true | 417 |
| `rag_qa_product_knowledge` | ok | true | false | null | `policy-v1-product-knowledge#chunk-0` | true | 462 |
| `rag_qa_out_of_scope_travel` | ok | false | true | `model_abstained` | - | false | 395 |
| `rag_qa_out_of_scope_payment_terms` | ok | false | true | `model_abstained` | - | false | 292 |
| `rag_qa_out_of_scope_depreciation` | ok | false | true | `model_abstained` | - | false | 259 |

## 复现命令

```powershell
# 本地 .env 已有真实 DEEPSEEK_API_KEY + SILICONFLOW_API_KEY；绝不打印/提交 .env 内容
$env:UV_LINK_MODE='copy'
uv run python -m eval.run_rag_eval --mode real --report-dir data/eval-reports/m4-rag-real
```

> Real 基线仅人工执行、不进 CI；缺失 key/配置错误时 exit 2 且不写报告。
