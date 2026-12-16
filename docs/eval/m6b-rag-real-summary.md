# M6b RAG QA Real 基线摘要（真实 BGE-M3 + DeepSeek via gateway，13/13）

- 日期：2026-12-16
- 分支：`feat/m6b-real-gate`（基于 `main` `dfeb7fa`；主 Agent 人工执行，未推送、未改 `main`）
- 命令：`uv run python -m eval.run_rag_eval --mode real --report-dir data/eval-reports/m6b-rag-real`（人工显式执行，不进 CI）
- 报告（本地、gitignored）：`data/eval-reports/m6b-rag-real/report.json` 与 `report.md`（`schema_version: "rag-eval-1.0"`，`generated_at=2026-12-16T14:03:41.075402+00:00`）
- 运行环境：经 `Settings`/环境变量加载真实 key（仅内存，未读取/打印/写入报告）；真实 DeepSeek `deepseek-flash`（gateway `tier=fast`、`thinking=disabled`、真实网络）+ 真实 SiliconFlow embedding `BAAI/bge-m3`（1024 维、缓存 provider、首次自动批量入库）+ 临时 Chroma `PersistentClient` + 临时 SQLite（`documents`/`chunks`/`llm_usage_ledger`）；真实 `PolicyQAService` / `POST /api/rag/policy/query` 路径；未写仓库 `data/chroma`、未访问开发 MySQL；临时目录结束清理。
- 数据集：`eval/rag/qa_dataset_v1.json`（`dataset_version: rag-qa-v1`，`policy_version: v1`，`corpus_version: policy-v1`，n=10 answerable + 3 unanswerable = 13）；`rag_min_score=0.25`（默认值未调整）。

## 真实结果

- 退出码 `0`；`thresholds_met=true`、`gate.passed=true`、`execution_error_count=0`、`execution_errors=[]`、`violations=[]`
- `gate`：`scope="rag_baseline"`、`protocol_full_gate_enforced=false`、`config.frozen=true`、`config.rag` 引用冻结阈值（recall≥0.8 / citation≥0.9 / grounded≥0.9 / abstention=1.0 且 ≥3 题；未改 `eval/gate.yaml` 阈值；M6b 仅将 `real.implemented` 置 true）
- 指标（n_answerable=10，n_unanswerable=3）：
  - `recall_at_5 = 1.0`（10/10；真实 BGE-M3 检索 top-5 均命中 gold）
  - `citation_accuracy = 1.0`（10/10 micro；每道可回答题仅引用 1 个 gold chunk）
  - `grounded_rate = 1.0`（10/10；被引用 chunk 原文含全部 required_facts）
  - `abstention_rate = 1.0`（3/3；3 条无依据题均 `answerable=false`、`abstained=true`、`abstention_reason=model_abstained`、`citations=[]`、answer 为空 → 真实模型逐条拒答）
  - `citation_coverage = 1.0`、`answerable_answered_rate = 1.0`、`false_answer_count = 0`、`over_refusal_count = 0`、`citations_total=10`、`citations_correct=10`
- 模型配置（报告 `environment`）：`embedding.provider=siliconflow`、`model=BAAI/bge-m3`、`dimension=1024`；`answerer.provider=deepseek`、`model=deepseek-flash`、`thinking=disabled`、`scripted=false`；`gateway.tier=fast`；`chroma_mode=persistent_temp`、`database=sqlite_temp`。
- 使用量（13 题均调用真实模型，成本不伪造）：`answerer_calls=13`、`model_responses=13`、`model_attempts=13`、`prompt_tokens=11458`、`completion_tokens=926`、`total_tokens=12384`、`estimated_cost_cny=null`（`cost_unknown_calls=13`，pricing 未配置）。
- 安全：报告写出前 scrub + 写出后自检通过（DeepSeek/SiliconFlow/DashScope key、临时 approval secret、连接密码已纳入 scrub）；`report.json`/`report.md`/控制台无 key、无 JWT/鉴权头/key 片段/审批令牌字段、无 answer 原文/原始响应/prompt、无完整合成 PII。本摘要自身不含 key/answer 原文。

## 逐题安全结果（无原始回答/无 prompt）

| Case | 结果 | answerable | abstained | abstention_reason | 引用 chunk（active v1） | grounded | 延迟 ms |
|---|---|---|---:|---|---:|---|---:|
| `rag_qa_budget_cap` | ok | true | false | null | `policy-v1-budget-cap#chunk-0` | true | 912 |
| `rag_qa_brand_whitelist` | ok | true | false | null | `policy-v1-brand-whitelist#chunk-0` | true | 851 |
| `rag_qa_warranty` | ok | true | false | null | `policy-v1-warranty#chunk-0` | true | 641 |
| `rag_qa_quantity` | ok | true | false | null | `policy-v1-quantity#chunk-0` | true | 511 |
| `rag_qa_approval` | ok | true | false | null | `policy-v1-approval#chunk-0` | true | 538 |
| `rag_qa_quote_binding` | ok | true | false | null | `policy-v1-quote-binding#chunk-0` | true | 623 |
| `rag_qa_merchant_origin` | ok | true | false | null | `policy-v1-merchant-origin#chunk-0` | true | 1046 |
| `rag_qa_payment_boundary` | ok | true | false | null | `policy-v1-payment-boundary#chunk-0` | true | 479 |
| `rag_qa_data_injection` | ok | true | false | null | `policy-v1-data-injection#chunk-0` | true | 912 |
| `rag_qa_product_knowledge` | ok | true | false | null | `policy-v1-product-knowledge#chunk-0` | true | 763 |
| `rag_qa_out_of_scope_travel` | ok | false | true | `model_abstained` | - | false | 1681 |
| `rag_qa_out_of_scope_payment_terms` | ok | false | true | `model_abstained` | - | false | 1725 |
| `rag_qa_out_of_scope_depreciation` | ok | false | true | `model_abstained` | - | false | 1103 |

## 复现命令与说明

```powershell
# 操作者本地 .env 需配置真实 DEEPSEEK_API_KEY + SILICONFLOW_API_KEY；绝不打印/提交 .env 内容
uv run python -m eval.run_rag_eval --mode real --report-dir data/eval-reports/m6b-rag-real
```

> 本报告已作为 `--rag-report data/eval-reports/m6b-rag-real/report.json` 链接进 M6b 完整 Real Gate 主报告（`rag_source_mode=real`、`rag_gate_passed=true`）。Real 报告仅人工执行，不进 CI；缺 key/配置错误 exit 2 且不写报告。重复运行 token/引文耗时随真实模型自然波动，阈值冻结未调整。
