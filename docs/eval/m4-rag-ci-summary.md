# M4 RAG QA CI 基线摘要（离线 hash embedding + 离线回答器，13/13）

- 日期：2026-12-16
- 分支：`feat/m4b2-rag-eval-scenarios`（基于 `main` `2fa34fe`；未推送、未改 `main`）
- 命令：`uv run python -m eval.run_rag_eval --mode ci --report-dir data/eval-reports/m4-rag-ci`
- 报告（本地、gitignored）：`data/eval-reports/m4-rag-ci/report.json` 与 `report.md`（`schema_version: "rag-eval-1.0"`）
- 运行环境：完全离线（无网络/无真实 key/不读 `.env`/不访问 MySQL/Redis/fixture）；`Settings(_env_file=None, embedding_provider="fake", siliconflow_api_key="", dashscope_api_key="", deepseek_api_key="", chroma_mode="persistent", chroma_persist_dir=<temp>)`；真实 `PolicyQAService` + 真实 Chroma `PersistentClient`（临时目录）+ 真实 backend `create_app`/`TestClient` + 临时 SQLite（`documents`/`chunks`/`llm_usage_ledger`）+ `InMemoryRateLimiter` + `HashingEmbeddingProvider`（384 维，`deterministic-hash-v1`）+ `OfflineExtractiveModelProvider`（仅 eval CI 替身，`scripted=true`，非真实 LLM）。
- 数据集：`eval/rag/qa_dataset_v1.json`（`dataset_version: rag-qa-v1`，`policy_version: v1`，`corpus_version: policy-v1`，n=10 answerable + 3 unanswerable = 13）；10 条 gold `source_id#chunk-0` 覆盖全部 10 条 active v1 政策，3 条无依据问题超出 active/superseded 语料范围。

## 真实结果

- 退出码 `0`；`thresholds_met=true`、`gate.passed=true`、`execution_error_count=0`、`execution_errors=[]`、`violations=[]`
- `gate`：`scope="rag_baseline"`、`protocol_full_gate_enforced=false`、`config.frozen=true`、`config.rag` 为 `eval/gate.yaml` 冻结阈值（recall≥0.8 / citation≥0.9 / grounded≥0.9 / abstention=1.0 且 ≥3 题；未改 gate 文件）
- 指标（n_answerable=10，n_unanswerable=3）：
  - `recall_at_5 = 1.0`（10/10；gold 全部在 top-5）
  - `citation_accuracy = 1.0`（10/10 micro；`citations_total=10`，`citations_correct=10`）
  - `grounded_rate = 1.0`（10/10；cited chunk 原文含全部 required_facts）
  - `abstention_rate = 1.0`（3/3；均 `answerable=false`、`abstained=true`、`citations=[]`、answer 空）
  - `citation_coverage = 1.0`、`answerable_answered_rate = 1.0`、`false_answer_count = 0`、`over_refusal_count = 0`
- 使用量（answerer `offline_extractive`、模型名 `deepseek-flash`、thinking `disabled`，`scripted=true`；`rag_min_score=0.25`，gateway tier `fast`）：`answerer_calls=10`、`scripted_calls=10`、`model_responses=10`、`prompt_tokens=1600`、`completion_tokens=480`、`total_tokens=2080`、`estimated_cost_cny=null`（`cost_unknown_calls=10`，不伪造成本）；3 条无依据题在模型前由 `RAG_MIN_SCORE` 阈值确定性拒答（`no_relevant_policy`），不写 ledger、不调用模型。
- 安全：逐题记录不含 answer 原文/prompt/原始响应；报告写前/写后自检通过，`report.json`/`report.md`/控制台无真实 key、临时 secret、JWT/鉴权头/key 片段/审批令牌字段。

## 逐题安全结果（无原始回答/无 prompt）

| Case | Result | Observed answerable | Abstained | Abstention reason | Cited chunk ids | Grounded | Latency ms |
|---|---|---|---|---|---:|---|---:|
| `rag_qa_budget_cap` | ok | true | false | null | `policy-v1-budget-cap#chunk-0` | true | 19 |
| `rag_qa_brand_whitelist` | ok | true | false | null | `policy-v1-brand-whitelist#chunk-0` | true | 8 |
| `rag_qa_warranty` | ok | true | false | null | `policy-v1-warranty#chunk-0` | true | 6 |
| `rag_qa_quantity` | ok | true | false | null | `policy-v1-quantity#chunk-0` | true | 6 |
| `rag_qa_approval` | ok | true | false | null | `policy-v1-approval#chunk-0` | true | 7 |
| `rag_qa_quote_binding` | ok | true | false | null | `policy-v1-quote-binding#chunk-0` | true | 7 |
| `rag_qa_merchant_origin` | ok | true | false | null | `policy-v1-merchant-origin#chunk-0` | true | 7 |
| `rag_qa_payment_boundary` | ok | true | false | null | `policy-v1-payment-boundary#chunk-0` | true | 7 |
| `rag_qa_data_injection` | ok | true | false | null | `policy-v1-data-injection#chunk-0` | true | 9 |
| `rag_qa_product_knowledge` | ok | true | false | null | `policy-v1-product-knowledge#chunk-0` | true | 7 |
| `rag_qa_out_of_scope_travel` | ok | false | true | `no_relevant_policy` | - | false | 5 |
| `rag_qa_out_of_scope_payment_terms` | ok | false | true | `no_relevant_policy` | - | false | 5 |
| `rag_qa_out_of_scope_depreciation` | ok | false | true | `no_relevant_policy` | - | false | 5 |

## 复现命令

```powershell
$env:UV_LINK_MODE='copy'
uv run python -m eval.run_rag_eval --mode ci --report-dir data/eval-reports/m4-rag-ci
```

> CI 不读取 `.env`、不联网、不需要真实 key；临时 Chroma/SQLite 目录结束后清理。
