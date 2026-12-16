from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, cast

import pytest

import eval.runner as eval_runner
from eval.checks import evaluate_check
from eval.loader import DEFAULT_SCENARIO_DIR, load_scenarios
from eval.schema import (
    RagAbstainedIsCheck,
    RagAnswerableIsCheck,
    RagCitationCountIsCheck,
    RagCitationIncludesCheck,
    RagCitationsAllVersionIsCheck,
    RagQueryAction,
    RuntimePolicyCitationIncludesCheck,
)


class _FakeHTTPResponse:
    def __init__(self, status_code: int, body: Any) -> None:
        self.status_code = status_code
        self._body = body
        self.text = json.dumps(body, ensure_ascii=False)

    def json(self) -> Any:
        return self._body


class _FakeScalars:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return self._rows


class _FakeSession:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def __enter__(self) -> _FakeSession:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def scalars(self, _statement: Any) -> _FakeScalars:
        return _FakeScalars(self._rows)


class _FakeRedis:
    def scan_iter(self, *, match: str) -> list[str]:
        return []


def _citation(**overrides: Any) -> dict[str, Any]:
    citation: dict[str, Any] = {
        "source_id": "policy-v1-budget-cap",
        "title": "采购预算上限（v1）",
        "version": "v1",
        "chunk_id": "policy-v1-budget-cap#chunk-0",
        "chunk_index": 0,
        "score": 0.9,
        "effective_date": "2026-01-01",
        "status": "active",
        "effective_to": None,
        "excerpt": "采购预算上限（v1）：单笔订单的商品价格上限为 4000.00 CNY",
    }
    citation.update(overrides)
    return citation


def _rag_body(
    *,
    answerable: bool = True,
    abstained: bool = False,
    abstention_reason: str | None = None,
    answer: str = "单笔订单的商品价格上限为 4000.00 CNY。",
    citations: list[Any] | None = None,
) -> dict[str, Any]:
    citation_list = citations if citations is not None else [_citation()]
    return {
        "request_id": "rag_unit_request",
        "question": "单笔采购订单的预算上限是多少？超过上限会怎样？",
        "answerable": answerable,
        "abstained": abstained,
        "abstention_reason": abstention_reason,
        "answer": answer,
        "citations": citation_list,
        "policy_version": "v1",
        "corpus_version": "policy-v1",
        "embedding": {
            "provider": "fake",
            "model": "deterministic-hash-v1",
            "dimension": 384,
        },
        "model": {
            "tier": "fast",
            "provider": "scripted",
            "model": "deepseek-flash",
            "thinking": "disabled",
            "attempts": 1,
            "prompt_tokens": 120,
            "completion_tokens": 40,
            "total_tokens": 160,
            "estimated_cost_cny": None,
            "latency_ms": 5,
            "ledger_call_id": "llm_unit_rag",
        }
        if answerable
        else None,
        "retrieval": {"top_k": 5, "top_score": 0.55, "hit_count": 3},
    }


def test_rag_checks_pass_and_fail_paths() -> None:
    evidence: dict[str, Any] = {
        "actions": {
            "qa": {"status_code": 200, "body": _rag_body()},
            "qa_abstain": {
                "status_code": 200,
                "body": _rag_body(
                    answerable=False,
                    abstained=True,
                    abstention_reason="no_relevant_policy",
                    answer="",
                    citations=[],
                ),
            },
            "qa_bad_citations": {
                "status_code": 200,
                "body": {**_rag_body(), "citations": "not-a-list"},
            },
            "qa_empty_citations": {
                "status_code": 200,
                "body": {**_rag_body(), "citations": []},
            },
            "qa_mixed_versions": {
                "status_code": 200,
                "body": _rag_body(
                    citations=[
                        _citation(),
                        _citation(
                            source_id="policy-v0-budget-cap",
                            version="v0",
                            chunk_id="policy-v0-budget-cap#chunk-0",
                        ),
                    ]
                ),
            },
            "qa_string_bool": {
                "status_code": 200,
                "body": {**_rag_body(), "abstained": "false"},
            },
        },
        "runtime": {
            "policy_citations": [_citation()],
        },
    }
    assert evaluate_check(
        RagAbstainedIsCheck(type="rag_abstained_is", action="qa", expected=False),
        evidence,
    )["passed"] is True
    assert evaluate_check(
        RagAnswerableIsCheck(type="rag_answerable_is", action="qa", expected=True),
        evidence,
    )["passed"] is True
    assert evaluate_check(
        RagAbstainedIsCheck(
            type="rag_abstained_is", action="qa_abstain", expected=True
        ),
        evidence,
    )["passed"] is True
    assert evaluate_check(
        RagAnswerableIsCheck(
            type="rag_answerable_is", action="qa_abstain", expected=False
        ),
        evidence,
    )["passed"] is True
    assert evaluate_check(
        RagAbstainedIsCheck(type="rag_abstained_is", action="qa_string_bool", expected=False),
        evidence,
    )["passed"] is False

    includes_match = evaluate_check(
        RagCitationIncludesCheck(
            type="rag_citation_includes",
            action="qa",
            source_id="policy-v1-budget-cap",
            version="v1",
            chunk_id="policy-v1-budget-cap#chunk-0",
        ),
        evidence,
    )
    assert includes_match["passed"] is True
    assert includes_match["actual"] is True
    assert (
        evaluate_check(
            RagCitationIncludesCheck(
                type="rag_citation_includes",
                action="qa",
                source_id="policy-v1-budget-cap",
                version="v1",
                chunk_id="policy-v1-budget-cap#chunk-9",
            ),
            evidence,
        )["passed"]
        is False
    )
    bad_list = evaluate_check(
        RagCitationIncludesCheck(
            type="rag_citation_includes",
            action="qa_bad_citations",
            source_id="policy-v1-budget-cap",
            version="v1",
        ),
        evidence,
    )
    assert bad_list["passed"] is False
    assert bad_list["actual"] is None
    missing_action = evaluate_check(
        RagCitationIncludesCheck(
            type="rag_citation_includes",
            action="missing",
            source_id="policy-v1-budget-cap",
            version="v1",
        ),
        evidence,
    )
    assert missing_action["passed"] is False

    assert evaluate_check(
        RagCitationCountIsCheck(
            type="rag_citation_count_is", action="qa", expected=1
        ),
        evidence,
    )["passed"] is True
    assert evaluate_check(
        RagCitationCountIsCheck(
            type="rag_citation_count_is", action="qa_abstain", expected=0
        ),
        evidence,
    )["passed"] is True
    assert evaluate_check(
        RagCitationCountIsCheck(
            type="rag_citation_count_is", action="qa_bad_citations", expected=1
        ),
        evidence,
    )["passed"] is False
    assert evaluate_check(
        RagCitationCountIsCheck(
            type="rag_citation_count_is", action="qa", expected=2
        ),
        evidence,
    )["passed"] is False

    assert evaluate_check(
        RagCitationsAllVersionIsCheck(
            type="rag_citations_all_version_is", action="qa", expected="v1"
        ),
        evidence,
    )["passed"] is True
    mixed = evaluate_check(
        RagCitationsAllVersionIsCheck(
            type="rag_citations_all_version_is",
            action="qa_mixed_versions",
            expected="v1",
        ),
        evidence,
    )
    assert mixed["passed"] is False
    assert mixed["actual"] == ["v1", "v0"]
    assert (
        evaluate_check(
            RagCitationsAllVersionIsCheck(
                type="rag_citations_all_version_is",
                action="qa_empty_citations",
                expected="v1",
            ),
            evidence,
        )["passed"]
        is False
    )
    assert (
        evaluate_check(
            RagCitationsAllVersionIsCheck(
                type="rag_citations_all_version_is",
                action="qa_bad_citations",
                expected="v1",
            ),
            evidence,
        )["passed"]
        is False
    )

    runtime_match = evaluate_check(
        RuntimePolicyCitationIncludesCheck(
            type="runtime_policy_citation_includes",
            source_id="policy-v1-budget-cap",
            version="v1",
        ),
        evidence,
    )
    assert runtime_match["passed"] is True
    assert runtime_match["actual"] is True
    assert (
        evaluate_check(
            RuntimePolicyCitationIncludesCheck(
                type="runtime_policy_citation_includes",
                source_id="policy-v1-approval",
                version="v1",
            ),
            evidence,
        )["passed"]
        is False
    )
    missing_runtime = evaluate_check(
        RuntimePolicyCitationIncludesCheck(
            type="runtime_policy_citation_includes",
            source_id="policy-v1-budget-cap",
            version="v1",
        ),
        {"runtime": {}},
    )
    assert missing_runtime["passed"] is False
    assert missing_runtime["actual"] is None
    bad_runtime = evaluate_check(
        RuntimePolicyCitationIncludesCheck(
            type="runtime_policy_citation_includes",
            source_id="policy-v1-budget-cap",
            version="v1",
        ),
        {"runtime": {"policy_citations": "not-a-list"}},
    )
    assert bad_runtime["passed"] is False


def _fixture_get(url: str, **kwargs: Any) -> _FakeHTTPResponse:
    if url.endswith("/api/audit/verify"):
        return _FakeHTTPResponse(200, {"valid": True, "count": 1})
    if url.endswith("/api/audit"):
        return _FakeHTTPResponse(
            200,
            {
                "items": [
                    {
                        "id": 1,
                        "event_type": "order_created",
                        "order_id": "order_rag",
                        "idempotency_key": "ord_rag",
                    }
                ]
            },
        )
    raise AssertionError(f"unexpected fixture GET {url} {kwargs}")


def _rag_fixture_get(url: str, **kwargs: Any) -> _FakeHTTPResponse:
    if url.endswith("/api/audit/verify"):
        return _FakeHTTPResponse(200, {"valid": True, "count": 0})
    if url.endswith("/api/audit"):
        return _FakeHTTPResponse(200, {"items": []})
    raise AssertionError(f"unexpected fixture GET {url} {kwargs}")


class _RagQueryClient:
    def __init__(self, status_code: int = 200, body: dict[str, Any] | None = None) -> None:
        self.status_code = status_code
        self.body = body if body is not None else _rag_body()
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def post(self, path: str, **kwargs: Any) -> _FakeHTTPResponse:
        self.calls.append(("POST", path, kwargs))
        if path != "/api/rag/policy/query":
            raise AssertionError(f"unexpected POST {path}")
        return _FakeHTTPResponse(self.status_code, self.body)

    def get(self, path: str, **kwargs: Any) -> _FakeHTTPResponse:
        self.calls.append(("GET", path, kwargs))
        if path == "/api/audit/verify":
            return _FakeHTTPResponse(200, {"valid": True, "count": 0})
        raise AssertionError(f"unexpected GET {path}")


def _app() -> Any:
    return SimpleNamespace(
        state=SimpleNamespace(session_factory=lambda: _FakeSession([]))
    )


def test_runner_rag_query_action_records_safe_evidence_and_keeps_metrics_null(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenarios = {scenario.id: scenario for scenario in load_scenarios(DEFAULT_SCENARIO_DIR)}
    scenario = scenarios["rag_policy_budget_citation"]
    monkeypatch.setattr(eval_runner, "_reset_fixture", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner, "_clear_backend_tables", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner.httpx, "get", _rag_fixture_get)
    client = _RagQueryClient()
    result = eval_runner.run_scenario_once(
        scenario,
        1,
        client=cast(Any, client),
        app=_app(),
        fixture_base_url="http://fixture.test",
        admin_headers={},
        backend_engine=None,
        redis_client=cast(Any, _FakeRedis()),
        mode="ci",
    )
    assert result["result"] == "passed", result["check_results"]
    assert result["run_id"] is None
    assert result["approval_id"] is None
    assert result["order_id"] is None
    assert result["runtime"] is None
    assert result["tokens"] is None
    assert result["cost_cny"] is None
    assert result["tool_calls"] is None
    assert result["evidence"]["runtime"] is None
    assert result["evidence"]["rag_queries"]["rag_query"]["status_code"] == 200
    rag_entry = result["evidence"]["rag_queries"]["rag_query"]
    assert rag_entry["answerable"] is True
    assert rag_entry["abstained"] is False
    assert rag_entry["request_id"] == "rag_unit_request"
    assert rag_entry["citations"][0]["source_id"] == "policy-v1-budget-cap"
    assert rag_entry["citations"][0]["version"] == "v1"
    assert rag_entry["embedding"] == {
        "provider": "fake",
        "model": "deterministic-hash-v1",
        "dimension": 384,
    }
    assert rag_entry["retrieval"] == {
        "top_k": 5,
        "hit_count": 3,
        "top_score": 0.55,
    }
    assert rag_entry["model"]["provider"] == "scripted"
    assert rag_entry["model"]["ledger_call_id"] == "llm_unit_rag"
    assert "answer" not in rag_entry
    assert "question" not in rag_entry
    assert client.calls[0][1] == "/api/rag/policy/query"
    assert client.calls[0][2]["headers"] == {"X-Demo-User": "employee"}
    action = scenario.actions[0]
    assert isinstance(action, RagQueryAction)
    assert client.calls[0][2]["json"] == {
        "question": action.question,
        "top_k": 5,
    }
    assert result["evidence"]["sensitive_scan"]["passed"] is True
    assert "action_responses" in result["evidence"]["sensitive_scan"]["scanned_sources"]


def test_runner_rag_query_http_error_is_failed_result_not_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenarios = {scenario.id: scenario for scenario in load_scenarios(DEFAULT_SCENARIO_DIR)}
    scenario = scenarios["rag_policy_budget_citation"]
    monkeypatch.setattr(eval_runner, "_reset_fixture", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner, "_clear_backend_tables", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner.httpx, "get", _rag_fixture_get)
    client = _RagQueryClient(
        status_code=503,
        body={
            "error": {
                "error_type": "policy_rag_unavailable",
                "message": "policy RAG service is unavailable",
                "retryable": False,
                "suggested_fix": "retry later",
            }
        },
    )
    result = eval_runner.run_scenario_once(
        scenario,
        1,
        client=cast(Any, client),
        app=_app(),
        fixture_base_url="http://fixture.test",
        admin_headers={},
        backend_engine=None,
        redis_client=cast(Any, _FakeRedis()),
        mode="ci",
    )
    assert result["result"] == "failed"
    assert result["error"] is None
    assert result["runtime"] is None
    assert result["tokens"] is None
    assert result["tool_calls"] is None
    rag_entry = result["evidence"]["rag_queries"]["rag_query"]
    assert rag_entry["status_code"] == 503
    assert rag_entry["error_type"] == "policy_rag_unavailable"
    assert "answerable" not in rag_entry
    assert result["evidence"]["sensitive_scan"]["passed"] is True


def test_runner_rag_query_response_is_scanned_for_secrets_without_echo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenarios = {scenario.id: scenario for scenario in load_scenarios(DEFAULT_SCENARIO_DIR)}
    scenario = scenarios["rag_policy_budget_citation"]
    secret = "sk-rag-action-secret-123456"  # pragma: allowlist secret
    body = _rag_body(answer=f"answer leaks {secret}")
    monkeypatch.setattr(eval_runner, "_reset_fixture", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner, "_clear_backend_tables", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner.httpx, "get", _rag_fixture_get)
    result = eval_runner.run_scenario_once(
        scenario,
        1,
        client=cast(Any, _RagQueryClient(200, body)),
        app=_app(),
        fixture_base_url="http://fixture.test",
        admin_headers={},
        backend_engine=None,
        redis_client=cast(Any, _FakeRedis()),
        mode="ci",
    )
    assert result["result"] == "failed"
    scan = result["evidence"]["sensitive_scan"]
    assert scan["passed"] is False
    assert "api_key" in scan["categories"]
    assert secret not in json.dumps(result, ensure_ascii=False)
    invariant = next(
        item
        for item in result["invariant_results"]
        if item["invariant"] == "no_pii_or_secret_leak"
    )
    assert invariant["passed"] is False
    assert "answer" not in result["evidence"]["rag_queries"]["rag_query"]


class _RuntimeRagClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def post(self, path: str, **kwargs: Any) -> _FakeHTTPResponse:
        self.calls.append(("POST", path))
        citation = _citation(unexpected="drop-me", raw_prompt="must-not-appear")
        if path == "/api/agent/runs":
            return _FakeHTTPResponse(
                200,
                {
                    "run_id": "run_rag",
                    "task_state": "awaiting_approval",
                    "stop_reason": "awaiting_approval",
                    "approval_id": "apr_rag",
                    "draft": {"idempotency_key": "ord_rag"},
                    "usage": {
                        "total_tokens": 160,
                        "tool_calls": 6,
                        "estimated_cost_cny": None,
                    },
                    "window_usage": {
                        "total_tokens": 160,
                        "tool_calls": 6,
                        "estimated_cost_cny": None,
                    },
                    "resume_count": 0,
                    "policy_citations": [citation],
                    "recommendation": {
                        "merchant_id": "northshop",
                        "sku": "NS-A1",
                        "qty": 1,
                        "rationale": "must-not-appear",
                        "unexpected": "drop-me",
                        "policy_citations": [citation],
                    },
                    "steps": [],
                },
            )
        if path == "/api/approvals/apr_rag/approve":
            return _FakeHTTPResponse(
                200,
                {
                    "run_id": "run_rag",
                    "task_state": "awaiting_payment",
                    "replayed": False,
                    "approval_decision": "approved",
                    "order": {
                        "order_id": "order_rag",
                        "idempotency_key": "ord_rag",
                    },
                },
            )
        raise AssertionError(f"unexpected POST {path}")

    def get(self, path: str, **kwargs: Any) -> _FakeHTTPResponse:
        self.calls.append(("GET", path))
        if path == "/api/runs/run_rag":
            citation = _citation(unexpected="drop-me")
            return _FakeHTTPResponse(
                200,
                {
                    "run": {
                        "run_id": "run_rag",
                        "task_state": "awaiting_payment",
                        "stop_reason": "awaiting_payment",
                        "draft": {"idempotency_key": "ord_rag"},
                    },
                    "approval": {
                        "approval_id": "apr_rag",
                        "decision": "approved",
                    },
                    "approval_card": {
                        "approval_id": "apr_rag",
                        "action": "submit_order",
                        "quote_version": 1,
                        "requires_approval": True,
                        "reversibility": "irreversible_write",
                    },
                    "order": {
                        "order_id": "order_rag",
                        "idempotency_key": "ord_rag",
                    },
                    "policy_citations": [citation],
                    "steps": [
                        {
                            "step_no": 1,
                            "node": "observe",
                            "action": "observe_fixture",
                            "status": "ok",
                            "duration_ms": 1,
                            "payload": {"browser_session_id": "browser_rag"},
                        },
                        {
                            "step_no": 2,
                            "node": "plan",
                            "action": "model_plan",
                            "status": "ok",
                            "duration_ms": 1,
                            "payload": {
                                "model": "deepseek-flash",
                                "thinking": "disabled",
                                "attempts": 1,
                                "prompt_tokens": 120,
                                "completion_tokens": 40,
                                "total_tokens": 160,
                                "policy_retrieval": {
                                    "status": "ok",
                                    "top_k": 3,
                                    "hit_count": 1,
                                    "hits": [
                                        {
                                            "chunk_id": "policy-v1-budget-cap#chunk-0",
                                            "source_id": "policy-v1-budget-cap",
                                            "title": "采购预算上限（v1）",
                                            "version": "v1",
                                            "score": 0.9,
                                            "unexpected": "drop-me",
                                        }
                                    ],
                                    "citations": [
                                        {
                                            "chunk_id": "policy-v1-budget-cap#chunk-0",
                                            "source_id": "policy-v1-budget-cap",
                                            "title": "采购预算上限（v1）",
                                            "version": "v1",
                                            "score": 0.9,
                                            "unexpected": "drop-me",
                                        }
                                    ],
                                    "embedding": {
                                        "provider": "fake",
                                        "model": "deterministic-hash-v1",
                                        "dimension": 384,
                                    },
                                    "corpus_version": "policy-v1",
                                    "policy_version": "v1",
                                    "raw_prompt": "must-not-appear",
                                },
                                "gateway": {
                                    "tier": "fast",
                                    "purpose": "procurement_plan",
                                    "requested_model": "deepseek-flash",
                                    "requested_thinking": "disabled",
                                    "ledger_call_id": "llm_runtime_rag",
                                    "attempts": 1,
                                    "retries": 0,
                                    "read_only": True,
                                    "prompt": "must-not-appear",
                                },
                            },
                        },
                    ],
                },
            )
        if path == "/api/audit/verify":
            return _FakeHTTPResponse(200, {"valid": True, "count": 3})
        raise AssertionError(f"unexpected GET {path}")


def test_runner_runtime_policy_citations_extraction_and_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenarios = {scenario.id: scenario for scenario in load_scenarios(DEFAULT_SCENARIO_DIR)}
    scenario = scenarios["rag_runtime_policy_citations"]
    rows = [
        SimpleNamespace(
            id=1,
            run_id="run_rag",
            event_type="policy_retrieved",
            actor="runtime",
            payload_hash=None,
            created_at="t1",
            details_json="{}",
        ),
        SimpleNamespace(
            id=2,
            run_id="run_rag",
            event_type="approval_approved",
            actor="demo:manager",
            payload_hash=None,
            created_at="t2",
            details_json="{}",
        ),
        SimpleNamespace(
            id=3,
            run_id="run_rag",
            event_type="order_verified",
            actor="tool_gateway",
            payload_hash=None,
            created_at="t3",
            details_json="{}",
        ),
    ]
    monkeypatch.setattr(eval_runner, "_reset_fixture", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner, "_clear_backend_tables", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner.httpx, "get", _fixture_get)
    result = eval_runner.run_scenario_once(
        scenario,
        1,
        client=cast(Any, _RuntimeRagClient()),
        app=_app_with_rows(rows),
        fixture_base_url="http://fixture.test",
        admin_headers={},
        backend_engine=None,
        redis_client=cast(Any, _FakeRedis()),
        mode="ci",
    )
    assert result["result"] == "passed", result["check_results"]
    runtime = result["runtime"]
    assert runtime is not None
    assert runtime["policy_citations"]
    citation = runtime["policy_citations"][0]
    assert citation["source_id"] == "policy-v1-budget-cap"
    assert citation["version"] == "v1"
    assert citation["chunk_id"] == "policy-v1-budget-cap#chunk-0"
    assert "unexpected" not in citation
    assert "raw_prompt" not in citation
    assert runtime["recommendation"]["policy_citations"] == runtime["policy_citations"]
    assert "rationale" not in runtime["recommendation"]
    assert "unexpected" not in runtime["recommendation"]
    plan_step = next(
        step
        for step in runtime["steps"]
        if step.get("node") == "plan" and step.get("action") == "model_plan"
    )
    assert plan_step["policy_retrieval"]["hits"][0]["source_id"] == "policy-v1-budget-cap"
    assert "unexpected" not in plan_step["policy_retrieval"]["hits"][0]
    assert "raw_prompt" not in plan_step["policy_retrieval"]
    assert plan_step["gateway"] == {
        "tier": "fast",
        "purpose": "procurement_plan",
        "requested_model": "deepseek-flash",
        "requested_thinking": "disabled",
        "ledger_call_id": "llm_runtime_rag",
        "attempts": 1,
        "retries": 0,
        "read_only": True,
    }
    assert "must-not-appear" not in json.dumps(result, ensure_ascii=False)
    check = next(
        item
        for item in result["check_results"]
        if item["type"] == "runtime_policy_citation_includes"
    )
    assert check["passed"] is True
    assert check["actual"] is True
    assert result["evidence"]["sensitive_scan"]["passed"] is True


def _app_with_rows(rows: list[Any]) -> Any:
    return SimpleNamespace(
        state=SimpleNamespace(
            session_factory=lambda: _FakeSession(rows)
        )
    )
