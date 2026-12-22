# ProcurePilot v0.1.0

**A governed browser agent for enterprise procurement — safety + evaluation.**

This is the first public release (`v0.1.0`, 2026-12-22) of ProcurePilot: a bounded browser agent that compares products across two controlled fixture marketplaces, applies deterministic procurement policy, stops at a human approval gate, and submits orders only through a one-time approval credential, pre-submit revalidation, conditional submit, atomic idempotency, read-only reconciliation, and dual audit hash chains.

## Highlights

- **Safety boundary first**: deterministic `PolicyEngine`; one-time HMAC approval token bound to `run_id / payload_hash / quote_version / amount / expires_at`; Tool Gateway revalidation; fixture-side conditional submit (`409` on price/quote change); same-run `reconfirm`; unknown-result read-only reconciliation (never auto-resubmit); prompt-injection detection; exact-origin Playwright boundary; dual audit hash chains. Orders stop at `awaiting_payment`; **the agent never pays**.
- **Policy RAG**: Chroma + `BAAI/bge-m3` over 10 active v1 + 2 superseded v0 policy documents; strict three-key JSON; fail-closed citations; strict abstention on unanswerable questions.
- **Single-page workbench**: React 19 + Vite + TypeScript + Ant Design X + read-only React Flow run graph; SSE step stream with `Last-Event-ID` resume; approval card states; policy Q&A; read-only evaluation tables; plain-text rendering only.
- **Evaluation**: 30 fixture scenarios across happy / RAG / transient / TOCTOU / safety / recovery; CI mode with real Chromium/MySQL/Redis/fixture and scripted model + fake embedding; full Real Gate with DeepSeek `deepseek-flash` + BGE-M3 + real Chromium.
- **Deployment & CI**: Docker Compose 6 services on `127.0.0.1`; GitHub Actions 7 jobs (lint/type/unit, backend, MySQL integration, eval-ci, frontend, docker-build, secret-scan).

## Verified results (2026-12-16 runs)

| Check | Result |
|---|---|
| CI evaluation | **30/30**, 0 invariant violations, 30/30 sensitive scan passed |
| Full Real Gate | **90/90** (30 scenarios ×3), `pass@1=1.0`, `pass^3=1.0`, 0 flaky, 0 fragile; `gate.passed=true` (`scope=full`) |
| Hero scenarios | 3/3 each (normal browser recommendation, approval rejection, submit-timeout reconcile) |
| Safety | Safety 6×3 = **18/18**, 0 violations; 0 unapproved irreversible operations, 0 duplicate orders, 0 `unknown` auto-resubmits; 3 reconciles, 12 TOCTOU blocks, 3 injection interceptions |
| RAG Real | **13/13** (10 answerable + 3 unanswerable): recall@5 / citation_accuracy / grounded_rate / abstention_rate = **1.0 / 1.0 / 1.0 / 1.0**; `false_answer_count=0` |
| Budget / usage | Budget window observed 48 runs, 0 token/second limit exceeded; runtime tokens 133747, tool calls 306, P95 latency 5379.0 ms; `cost_cny=null` |
| Audits / sensitive scan | Dual audit chains valid **90/90**; sensitive scan passed **90/90** |
| Local test baseline | Unit **445 passed**, MySQL integration **30 passed**, frontend **12 files / 97 tests**; typecheck/build, layout, real Chromium E2E, 10-concurrency browser check passed |
| GitHub Actions | 7/7 jobs passing |

### Model source & honest reporting

- Real 90 runs = **13 scenarios ×3 = 39 runs with real DeepSeek `deepseek-flash` + `BAAI/bge-m3`** (9 runtime + 4 RAG probe-only) + **7 scenarios ×3 = 21 deterministic `real_scripted` fault/attack injection runs** (no real LLM; evidence `scripted_injection`) + **10 scenarios ×3 = 30 deterministic runs without LLM**. It is **not** 90 real LLM calls.
- `cost_cny=null` means model pricing is not configured; it does **not** mean zero cost. `toctou_false_rejections=null` means no reliable oracle exists; it does **not** mean zero false rejections. RAG probe-only QA usage is counted separately from runtime tokens (RAG Real standalone tokens: 12384).
- Real acceptance is manual only (not in CI) and uses operator-provided keys via Settings/environment; raw reports are local and gitignored, sanitized summaries are in `docs/eval/`.

## Fixed during development

- **Budget metric semantics**: budget exceeded metrics now compare per-window `window_usage` with limits (fallback `usage`), not cumulative cross-window usage; frozen thresholds and backend budget semantics unchanged.
- **SSE transient confirmation**: transient `awaiting_user_confirmation` during async run creation no longer ends the SSE stream early or renders as a stale quote; backend/frontend regression tests added.
- **Secret scan baseline**: normalized Linux/Python 3.12 `detect-secrets` baseline for tracked files; false positives on historical placeholder examples were reviewed and marked `is_secret: false`.

## Known limitations / non-goals

- Fixture marketplaces only (NorthShop / StarMall); no real Taobao/JD ordering, no payment automation, no drag-and-drop canvas, no generic workflow engine, no multi-agent orchestration, no GraphRAG, no Kubernetes/multi-tenant/RBAC, no full RAG platform, no MCP/n8n implementation (extension seams only).
- `X-Demo-User` is a fixed demo identity, not production auth; async executor is single-process (`ThreadPoolExecutor(2)`); Chroma ↔ MySQL are not a cross-store transaction.
- Videos are local-real-config recordings with on-screen captions and pointer overlays, no voiceover; see `docs/media/README.md`.
- Uncollected process metrics (coverage, PR cycle time, review comments, rework, AI autonomy) are documented as “未采集” in `docs/ai-native.md` rather than estimated.
- E2E previously showed one intermittent stale→reconfirm timing flake (rerun passed; not reproduced in M7; tracked as a known observation).

## Documentation

- [README](../README.md)
- [Architecture and design tradeoffs](design/tradeoffs.md)
- [Evaluation protocol](design/eval-protocol.md) and [eval summaries](eval/m6b-real-summary.md)
- [AI-Native report](ai-native.md)
- [Demo scripts](demo-90s.md) and [recording guide](recording-guide.md)
- [Changelog](../CHANGELOG.md)

## License

MIT.
