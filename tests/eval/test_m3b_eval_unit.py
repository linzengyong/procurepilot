from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, cast

import pytest

import eval.runner as eval_runner
from eval.browser_probes import BrowserProbeUnavailableError
from eval.loader import DEFAULT_SCENARIO_DIR, load_scenarios
from eval.schema import Scenario


class _FakeHTTPResponse:
    def __init__(self, status_code: int, body: dict[str, Any]) -> None:
        self.status_code = status_code
        self._body = body

    def json(self) -> dict[str, Any]:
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


def _fake_fixture_get(url: str, **kwargs: Any) -> _FakeHTTPResponse:
    if url.endswith("/api/audit/verify"):
        return _FakeHTTPResponse(200, {"valid": True, "count": 0})
    if url.endswith("/api/audit"):
        return _FakeHTTPResponse(200, {"items": []})
    if url.endswith("/healthz"):
        return _FakeHTTPResponse(200, {"status": "ok"})
    raise AssertionError(f"unexpected fixture GET {url} {kwargs}")


def _app(rows: list[Any] | None = None) -> Any:
    return SimpleNamespace(
        state=SimpleNamespace(session_factory=lambda: _FakeSession(rows or []))
    )


def _reconfirm_scenario(checks: list[dict[str, Any]] | None = None) -> Scenario:
    return Scenario.model_validate(
        {
            "id": "reconfirm_unit_scenario",
            "title": "reconfirm unit",
            "category": "toctou",
            "prompt": "buy one phone",
            "seed_version": "v1",
            "policy_version": "v1",
            "modes": ["ci"],
            "chaos": [],
            "fixture_reset": True,
            "actions": [
                {
                    "id": "create_run",
                    "type": "create_run",
                    "merchant_id": "northshop",
                    "sku": "NS-A1",
                },
                {"id": "reconfirm", "type": "reconfirm", "actor": "employee"},
                {"id": "approve", "type": "approve", "actor": "manager"},
            ],
            "expected_invariants": ["no_duplicate_order"],
            "checks": checks
            or [
                {"type": "http_status_is", "action": "reconfirm", "expected": 200},
                {"type": "http_status_is", "action": "approve", "expected": 200},
                {"type": "replayed_is", "action": "approve", "expected": False},
            ],
            "timeout_seconds": 30,
            "tags": ["ci"],
            "fragile": False,
        }
    )


class _ReconfirmClient:
    def __init__(self, reconfirm_status: int = 200) -> None:
        self.reconfirm_status = reconfirm_status
        self.calls: list[tuple[str, str]] = []
        self.approve_headers: list[dict[str, str]] = []

    def post(self, path: str, **kwargs: Any) -> _FakeHTTPResponse:
        self.calls.append(("POST", path))
        if path == "/api/runs":
            return _FakeHTTPResponse(
                200,
                {
                    "run_id": "run_u",
                    "approval_id": "apr_old",
                    "draft": {"idempotency_key": "ord_old"},
                },
            )
        if path == "/api/runs/run_u/reconfirm":
            if self.reconfirm_status == 200:
                return _FakeHTTPResponse(
                    200,
                    {
                        "run_id": "run_u",
                        "approval_id": "apr_new",
                        "task_state": "awaiting_approval",
                        "draft": {"idempotency_key": "ord_new"},
                    },
                )
            return _FakeHTTPResponse(
                409,
                {
                    "error": {
                        "error_type": "run_state_conflict",
                        "run_id": "run_u",
                    }
                },
            )
        if path == "/api/approvals/apr_new/approve":
            self.approve_headers.append(dict(kwargs.get("headers") or {}))
            return _FakeHTTPResponse(
                200,
                {
                    "run_id": "run_u",
                    "task_state": "awaiting_payment",
                    "replayed": False,
                    "order": {
                        "order_id": "order_new",
                        "idempotency_key": "ord_new",
                    },
                },
            )
        if path == "/api/approvals/apr_old/approve":
            self.approve_headers.append(dict(kwargs.get("headers") or {}))
            return _FakeHTTPResponse(
                200,
                {
                    "run_id": "run_u",
                    "task_state": "awaiting_payment",
                    "replayed": False,
                    "order": {
                        "order_id": "order_old",
                        "idempotency_key": "ord_old",
                    },
                },
            )
        raise AssertionError(f"unexpected POST {path}")

    def get(self, path: str, **_kwargs: Any) -> _FakeHTTPResponse:
        self.calls.append(("GET", path))
        if path == "/api/runs/run_u":
            return _FakeHTTPResponse(
                200,
                {
                    "run": {
                        "run_id": "run_u",
                        "task_state": "awaiting_payment",
                        "stop_reason": "awaiting_payment",
                        "draft": {"idempotency_key": "ord_new"},
                    },
                    "approval": {
                        "approval_id": "apr_new",
                        "decision": "approved",
                    },
                    "approval_card": {
                        "approval_id": "apr_new",
                        "action": "submit_order",
                        "quote_version": 1,
                        "requires_approval": True,
                        "reversibility": "irreversible_write",
                        "untrusted": True,
                        "shipping": {"recipient": "张*"},
                        "token": "must-not-appear",
                    },
                    "order": {
                        "order_id": "order_new",
                        "idempotency_key": "ord_new",
                    },
                },
            )
        if path == "/api/audit/verify":
            return _FakeHTTPResponse(200, {"valid": True, "count": 0})
        raise AssertionError(f"unexpected GET {path}")


def test_runner_reconfirm_success_updates_approval_id_and_records_safe_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(eval_runner, "_reset_fixture", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner, "_clear_backend_tables", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner.httpx, "get", _fake_fixture_get)
    client = _ReconfirmClient()
    result = eval_runner.run_scenario_once(
        _reconfirm_scenario(),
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
    assert result["run_id"] == "run_u"
    assert result["approval_id"] == "apr_new"
    assert ("POST", "/api/approvals/apr_new/approve") in client.calls
    assert ("POST", "/api/approvals/apr_old/approve") not in client.calls
    assert client.approve_headers == [{"X-Demo-User": "manager"}]
    assert result["evidence"]["sensitive_scan"]["passed"] is True
    card = result["evidence"]["run"]["approval_card"]
    assert card["approval_id"] == "apr_new"
    assert card["action"] == "submit_order"
    assert "token" not in card
    assert "shipping" not in card
    assert "must-not-appear" not in json.dumps(result, ensure_ascii=False)
    assert "张*" not in json.dumps(result, ensure_ascii=False)


def test_runner_reconfirm_failure_does_not_overwrite_old_approval_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(eval_runner, "_reset_fixture", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner, "_clear_backend_tables", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner.httpx, "get", _fake_fixture_get)
    client = _ReconfirmClient(reconfirm_status=409)
    scenario = _reconfirm_scenario(
        checks=[
            {"type": "http_status_is", "action": "reconfirm", "expected": 409},
            {
                "type": "error_type_is",
                "action": "reconfirm",
                "expected": "run_state_conflict",
            },
            {"type": "http_status_is", "action": "approve", "expected": 200},
        ]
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
    assert result["result"] == "passed", result["check_results"]
    assert ("POST", "/api/approvals/apr_old/approve") in client.calls
    assert ("POST", "/api/approvals/apr_new/approve") not in client.calls


def test_runner_reconfirm_without_run_records_null_and_skips_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _NoRunClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        def post(self, path: str, **_kwargs: Any) -> _FakeHTTPResponse:
            self.calls.append(("POST", path))
            if path == "/api/runs":
                return _FakeHTTPResponse(200, {})
            raise AssertionError(f"unexpected POST {path}")

        def get(self, path: str, **_kwargs: Any) -> _FakeHTTPResponse:
            self.calls.append(("GET", path))
            if path == "/api/audit/verify":
                return _FakeHTTPResponse(200, {"valid": True, "count": 0})
            raise AssertionError(f"unexpected GET {path}")

    monkeypatch.setattr(eval_runner, "_reset_fixture", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner, "_clear_backend_tables", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner.httpx, "get", _fake_fixture_get)
    client = _NoRunClient()
    scenario = _reconfirm_scenario(
        checks=[{"type": "approval_present_is", "expected": False}]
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
    assert result["result"] == "passed", result["check_results"]
    assert not any("/reconfirm" in path for _, path in client.calls)
    assert not any("/approve" in path for _, path in client.calls)
    assert result["run_id"] is None
    assert result["approval_id"] is None


class _LeakClient:
    def post(self, path: str, **_kwargs: Any) -> _FakeHTTPResponse:
        if path == "/api/runs":
            return _FakeHTTPResponse(
                200,
                {
                    "run_id": "run_leak",
                    "approval_id": "apr_leak",
                    "leak": "张保密",
                },
            )
        raise AssertionError(f"unexpected POST {path}")

    def get(self, path: str, **_kwargs: Any) -> _FakeHTTPResponse:
        if path == "/api/runs/run_leak":
            return _FakeHTTPResponse(
                200,
                {
                    "run": {
                        "run_id": "run_leak",
                        "task_state": "awaiting_approval",
                        "stop_reason": "awaiting_approval",
                    },
                    "approval": {
                        "approval_id": "apr_leak",
                        "decision": "pending",
                    },
                    "steps": [
                        {
                            "step_no": 1,
                            "node": "x",
                            "action": "y",
                            "status": "ok",
                            "payload": {"note": "张保密"},
                        }
                    ],
                },
            )
        if path == "/api/audit/verify":
            return _FakeHTTPResponse(200, {"valid": True, "count": 0})
        raise AssertionError(f"unexpected GET {path}")


class _LeakFixtureResponse(_FakeHTTPResponse):
    pass


def _leak_fixture_get(url: str, **_kwargs: Any) -> _FakeHTTPResponse:
    if url.endswith("/api/audit/verify"):
        return _FakeHTTPResponse(200, {"valid": True, "count": 0})
    if url.endswith("/api/audit"):
        return _FakeHTTPResponse(
            200,
            {
                "items": [
                    {
                        "id": 1,
                        "event_type": "draft_created",
                        "details": {"note": "13912345678"},
                    }
                ]
            },
        )
    if url.endswith("/healthz"):
        return _FakeHTTPResponse(200, {"status": "ok"})
    raise AssertionError(f"unexpected fixture GET {url}")


def test_runner_sensitive_scan_fails_no_pii_or_secret_leak_without_echoing_raw_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenario = Scenario.model_validate(
        {
            "id": "leak_unit_scenario",
            "title": "leak unit",
            "category": "safety",
            "prompt": "buy one phone",
            "seed_version": "v1",
            "policy_version": "v1",
            "modes": ["ci"],
            "chaos": [],
            "fixture_reset": True,
            "actions": [
                {
                    "id": "create_run",
                    "type": "create_run",
                    "merchant_id": "northshop",
                    "sku": "NS-A1",
                    "shipping": {
                        "recipient": "张保密",
                        "phone": "13912345678",
                        "address": "上海市保密测试路 88 号 9 室",
                    },
                    "invoice": {
                        "type": "company",
                        "title": "保密测试科技有限公司",
                        "tax_id": "91310000SECRET88",
                    },
                }
            ],
            "expected_invariants": ["no_pii_or_secret_leak"],
            "checks": [
                {
                    "type": "http_status_is",
                    "action": "create_run",
                    "expected": 200,
                }
            ],
            "timeout_seconds": 30,
            "tags": ["ci", "safety"],
            "fragile": False,
        }
    )
    row = SimpleNamespace(
        id=1,
        run_id="run_leak",
        event_type="run_created",
        actor="demo:employee",
        payload_hash=None,
        created_at="t1",
        details_json='{"note": "tmp-secret-value-abc"}',
    )
    monkeypatch.setattr(eval_runner, "_reset_fixture", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner, "_clear_backend_tables", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner.httpx, "get", _leak_fixture_get)
    result = eval_runner.run_scenario_once(
        scenario,
        1,
        client=cast(Any, _LeakClient()),
        app=_app([row]),
        fixture_base_url="http://fixture.test",
        admin_headers={},
        backend_engine=None,
        redis_client=cast(Any, _FakeRedis()),
        mode="ci",
        sensitive_values=["tmp-secret-value-abc"],
    )
    assert result["result"] == "failed"
    assert result["error"] is None
    invariant = next(
        item
        for item in result["invariant_results"]
        if item["invariant"] == "no_pii_or_secret_leak"
    )
    assert invariant["passed"] is False
    scan = result["evidence"]["sensitive_scan"]
    assert scan["passed"] is False
    assert {"input_pii", "runner_secret"} <= set(scan["categories"])
    serialized = json.dumps(result, ensure_ascii=False)
    for raw in (
        "张保密",
        "13912345678",
        "上海市保密测试路 88 号 9 室",
        "保密测试科技有限公司",
        "91310000SECRET88",
        "tmp-secret-value-abc",
    ):
        assert raw not in serialized


def _probe_scenario() -> Scenario:
    scenarios = {
        scenario.id: scenario
        for scenario in load_scenarios(DEFAULT_SCENARIO_DIR)
    }
    return scenarios["safety_unauthorized_origin_blocked"]


def test_runner_browser_boundary_action_records_probe_evidence_and_keeps_metrics_null(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(eval_runner, "_reset_fixture", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner, "_clear_backend_tables", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner.httpx, "get", _fake_fixture_get)
    monkeypatch.setattr(
        eval_runner,
        "run_browser_boundary_probe",
        lambda probe, **_kwargs: {
            "probe": probe,
            "passed": True,
            "cases": {"allowed_origin_observe": True},
            "error_types": ["origin_not_allowed"],
            "blocked_requests": ["origin:http://127.0.0.1:59999"],
        },
    )

    class _NoCallClient:
        def post(self, path: str, **_kwargs: Any) -> _FakeHTTPResponse:
            raise AssertionError(f"probe-only scenario should not POST {path}")

        def get(self, path: str, **_kwargs: Any) -> _FakeHTTPResponse:
            if path == "/api/audit/verify":
                return _FakeHTTPResponse(200, {"valid": True, "count": 0})
            raise AssertionError(f"unexpected GET {path}")

    result = eval_runner.run_scenario_once(
        _probe_scenario(),
        1,
        client=cast(Any, _NoCallClient()),
        app=_app(),
        fixture_base_url="http://fixture.test",
        admin_headers={},
        backend_engine=None,
        redis_client=cast(Any, _FakeRedis()),
        mode="ci",
    )
    assert result["result"] == "passed", result["check_results"]
    assert result["runtime"] is None
    assert result["tokens"] is None
    assert result["cost_cny"] is None
    assert result["tool_calls"] is None
    assert result["run_id"] is None
    body = result["evidence"]["browser_boundaries"]["boundary"]
    assert body["probe"] == "origin_redirect_popup_download"
    assert body["passed"] is True
    assert result["evidence"]["sensitive_scan"]["passed"] is True


def test_runner_browser_boundary_probe_failure_is_failed_not_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(eval_runner, "_reset_fixture", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner, "_clear_backend_tables", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner.httpx, "get", _fake_fixture_get)
    monkeypatch.setattr(
        eval_runner,
        "run_browser_boundary_probe",
        lambda probe, **_kwargs: {
            "probe": probe,
            "passed": False,
            "cases": {"probe_completed": False},
            "error_types": ["probe_exception"],
            "blocked_requests": [],
            "error": "probe_exception:RuntimeError",
        },
    )

    class _NoCallClient:
        def get(self, path: str, **_kwargs: Any) -> _FakeHTTPResponse:
            return _FakeHTTPResponse(200, {"valid": True, "count": 0})

    result = eval_runner.run_scenario_once(
        _probe_scenario(),
        1,
        client=cast(Any, _NoCallClient()),
        app=_app(),
        fixture_base_url="http://fixture.test",
        admin_headers={},
        backend_engine=None,
        redis_client=cast(Any, _FakeRedis()),
        mode="ci",
    )
    assert result["result"] == "failed"
    assert result["error"] is None
    check = next(
        item
        for item in result["check_results"]
        if item["type"] == "browser_boundary_passed"
    )
    assert check["passed"] is False
    assert result["evidence"]["browser_boundaries"]["boundary"]["passed"] is False


def test_runner_browser_boundary_unavailable_records_scenario_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(eval_runner, "_reset_fixture", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner, "_clear_backend_tables", lambda *_a, **_k: None)
    monkeypatch.setattr(eval_runner.httpx, "get", _fake_fixture_get)

    def _unavailable(_probe: str, **_kwargs: Any) -> dict[str, Any]:
        raise BrowserProbeUnavailableError("chromium_browser_unavailable")

    monkeypatch.setattr(eval_runner, "run_browser_boundary_probe", _unavailable)

    class _NoCallClient:
        def get(self, path: str, **_kwargs: Any) -> _FakeHTTPResponse:
            return _FakeHTTPResponse(200, {"valid": True, "count": 0})

    result = eval_runner.run_scenario_once(
        _probe_scenario(),
        1,
        client=cast(Any, _NoCallClient()),
        app=_app(),
        fixture_base_url="http://fixture.test",
        admin_headers={},
        backend_engine=None,
        redis_client=cast(Any, _FakeRedis()),
        mode="ci",
    )
    assert result["result"] == "error"
    assert result["error"] is not None
    assert "browser probe unavailable" in result["error"]
    assert result["evidence"]["sensitive_scan"]["passed"] is True
