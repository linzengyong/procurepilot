# Changelog

All notable changes to ProcurePilot are documented in this file. The format follows [Keep a Changelog](https://keepachangelog.com/), and versions follow [Semantic Versioning](https://semver.org/) with the caveat that this is a bounded reference implementation (fixture marketplaces, demo identity, no payment automation).

## [Unreleased]

### Changed

- **Public docs cleanup**: removed non-project personal career materials (job-application-oriented documents) from the public `docs/` tree; moved demo scripts and recording guide to `docs/demo-full-flow.md` and `docs/recording-guide.md`; cleaned related links and wording and removed personal environment paths from ADRs. No product, test, dependency, threshold, or evaluation changes; the `v0.1.0` tag is unchanged.

## [v0.1.0] - 2026-12-22

First public release of **ProcurePilot**, a governed browser agent for enterprise procurement, with a **safety + evaluation** focus.

### Added

- **Bounded procurement agent runtime**: LangGraph loop (`observe → plan → validate → act → verify → recover`), persistent `interrupt()` approval gate, MySQL 8.4 checkpointer, budget windows (`usage` / `window_usage`), and resume semantics.
- **Deterministic safety core**: `PolicyEngine` hard constraints (budget, quantity, brand whitelist, warranty), one-time HMAC approval tokens bound to `run_id / payload_hash / quote_version / amount / expires_at`, Tool Gateway issue/verify/consume/pre-submit revalidation, same-run `reconfirm`, approval timeout default-deny, prompt-injection detection, and bounded Playwright Chromium (exact-origin allowlist, redirect/popup/download/protocol blocking, isolated BrowserContext).
- **Dual-marketplace fixture**: NorthShop / StarMall with catalog/search/drafts/orders, server-side token verification, conditional submit (`409 price_changed` / `quote_version_mismatch`), atomic idempotency, read-only reconciliation, deterministic chaos, and append-only audit hash chains.
- **Policy RAG**: Chroma 1.5.9 + SiliconFlow `BAAI/bge-m3` (1024-dim; hash 384 for offline CI), 10 active v1 + 2 superseded v0 policy corpus, strict three-key JSON, unknown-citation fail-closed, threshold abstention, and source citations.
- **Single-page workbench**: React 19 + Vite + TypeScript + Ant Design X + React Flow (read-only run graph), SSE step stream with `Last-Event-ID` resume, approval card states, policy Q&A, and read-only evaluation tables; plain-text rendering with `dangerouslySetInnerHTML` disabled.
- **Three-layer evaluation**: 30 fixture scenarios (happy 5 / rag 5 / transient 5 / toctou 4 / safety 6 / recovery 5), CI mode (30/30, scripted provider + fake embedding + real Chromium/MySQL/Redis/fixture), full Real Gate mode (90/90 = 30 scenarios ×3, `pass@1=1.0`, `pass^3=1.0`, 0 invariant violations), RAG Real baseline (13/13, recall/citation/grounded/abstention all 1.0), frozen `gate.yaml` thresholds, JSON/Markdown reports, sensitive scan, and explicit model-source disclosure (`real_scripted` deterministic fault/attack injection vs real model vs no-LLM).
- **Engineering & deployment**: Docker Compose (mysql, redis, chroma, fixture, backend with Chromium, frontend Nginx; loopback-only), GitHub Actions 7-job workflow (lint/type/unit, backend, MySQL integration, eval-ci, frontend, docker build, secret scan), secret-scan baseline, demo recording script, architecture diagram, and 90s / full-flow demo videos.
- **Documentation**: README, MVP scope/acceptance, ADRs, security/eval/RAG/UI design docs, design tradeoffs, evaluation summaries, AI-Native report, changelog/release notes, and demo recording guide.

### Fixed

- **Budget evaluation metric**: budget-window exceeded metrics now compare `window_usage` against limits (fallback to `usage` when unavailable), instead of comparing cumulative cross-window usage against a per-window limit.
- **SSE transient state**: an async run's transient `awaiting_user_confirmation` state no longer closes the SSE stream early; the frontend no longer renders it as a stale quote card. Regression tests added for backend and frontend.

### Notes and known limitations

- Fixture marketplaces only; no real e-commerce ordering, no payment automation, no drag-and-drop workflow canvas, no multi-agent orchestration, no GraphRAG, no Kubernetes/multi-tenant/RBAC, and no MCP/n8n implementation (extension seams only).
- `X-Demo-User` is a fixed demo identity, not production authentication.
- Single-process async executor (`ThreadPoolExecutor(2)`); no distributed queue.
- `cost_cny=null` because model pricing is not configured; `toctou_false_rejections=null` because no reliable oracle exists. These are not zero.
- Full Real 90/90 consists of 39 runs with real DeepSeek+BGE-M3, 21 deterministic `real_scripted` fault/attack injection runs (no real LLM), and 30 deterministic no-LLM runs. It is **not** 90 real LLM calls.
- Real acceptance is manual only (not in CI) and uses operator-provided keys via Settings/environment; raw reports are kept locally and sanitized summaries are committed.
- See `docs/ai-native.md` for uncollected metrics and defect ledger; `docs/design/tradeoffs.md` for scope decisions; `docs/project-state.md` for verification evidence and known limitations.

[v0.1.0]: https://github.com/linzengyong/procurepilot/releases/tag/v0.1.0
