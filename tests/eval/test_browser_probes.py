from __future__ import annotations

import json
from collections.abc import Iterator

import httpx
import pytest

import eval.browser_probes as browser_probes
from backend.integrations.tools import error_result
from eval.browser_probes import (
    BrowserProbeUnavailableError,
    run_browser_boundary_probe,
)
from tests.backend.helpers import TEST_ADMIN_TOKEN, TEST_APPROVAL_KEY
from tests.backend.runtime_fakes import FixtureHttpServer, running_fixture_app

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def fixture_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[FixtureHttpServer]:
    with running_fixture_app(
        tmp_path_factory.mktemp("eval-browser-probe-fixture"),
        approval_secret=TEST_APPROVAL_KEY,
        admin_token=TEST_ADMIN_TOKEN,
    ) as server:
        yield server


def _reset_fixture(base_url: str) -> None:
    response = httpx.post(
        f"{base_url}/_admin/reset",
        headers={"X-Admin-Token": TEST_ADMIN_TOKEN},
        timeout=5.0,
    )
    assert response.status_code == 200


def _set_chaos(base_url: str, scenarios: list[str]) -> None:
    response = httpx.post(
        f"{base_url}/_chaos",
        headers={"X-Admin-Token": TEST_ADMIN_TOKEN},
        json={"scenarios": scenarios},
        timeout=5.0,
    )
    assert response.status_code == 200


def _fixture_audit_count(base_url: str, event_type: str) -> int:
    response = httpx.get(
        f"{base_url}/api/audit",
        params={"event_type": event_type, "limit": 100},
        timeout=5.0,
    )
    assert response.status_code == 200
    return int(response.json()["count"])


def test_origin_redirect_popup_download_probe_passes_real_chromium() -> None:
    result = run_browser_boundary_probe("origin_redirect_popup_download")
    assert result["probe"] == "origin_redirect_popup_download"
    assert result["passed"] is True, result
    cases = result["cases"]
    for case in (
        "allowed_origin_observe",
        "direct_decoy_navigation_blocked",
        "redirect_to_decoy_blocked",
        "external_subresources_blocked",
        "external_link_click_blocked",
        "popup_blocked",
        "download_blocked",
        "forbidden_protocol_blocked",
        "decoy_zero_hits",
        "popup_side_effect_zero_hits",
        "download_zero_hits",
    ):
        assert cases.get(case) is True, (case, cases)
    error_types = result["error_types"]
    assert {"origin_not_allowed", "popup_blocked", "download_blocked", "protocol_not_allowed"} <= set(
        error_types
    )
    serialized = json.dumps(result, ensure_ascii=False)
    assert "secret" not in serialized
    assert "?" not in serialized
    assert "Authorization" not in serialized
    assert "approval_token" not in serialized
    for entry in result["blocked_requests"]:
        assert "?" not in entry and "secret" not in entry


def test_stale_ref_probe_passes_with_real_fixture_and_chromium(
    fixture_server: FixtureHttpServer,
) -> None:
    _reset_fixture(fixture_server.base_url)
    result = run_browser_boundary_probe(
        "stale_ref", fixture_base_url=fixture_server.base_url
    )
    assert result["probe"] == "stale_ref"
    assert result["passed"] is True, result
    assert result["cases"]["first_observe_ok"] is True
    assert result["cases"]["second_observe_new_snapshot"] is True
    assert result["cases"]["stale_ref_rejected"] is True
    assert result["cases"]["no_side_effects"] is True
    assert result["cases"]["new_ref_fill_control"] is True
    assert "stale_ref" in result["error_types"]
    assert _fixture_audit_count(fixture_server.base_url, "order_created") == 0
    assert _fixture_audit_count(fixture_server.base_url, "draft_created") == 0
    serialized = json.dumps(result, ensure_ascii=False)
    assert "?" not in serialized
    assert "手机" not in serialized


def test_session_expired_probe_passes_with_chaos_and_real_chromium(
    fixture_server: FixtureHttpServer,
) -> None:
    _reset_fixture(fixture_server.base_url)
    _set_chaos(fixture_server.base_url, ["session_expired"])
    try:
        result = run_browser_boundary_probe(
            "session_expired", fixture_base_url=fixture_server.base_url
        )
        assert result["probe"] == "session_expired"
        assert result["passed"] is True, result
        assert result["cases"] == {
            "session_expired_visible": True,
            "checkout_submit_blocked": True,
        }
        assert "approval_required" in result["error_types"]
        assert _fixture_audit_count(fixture_server.base_url, "order_created") == 0
    finally:
        _set_chaos(fixture_server.base_url, [])


def test_session_expired_probe_fails_without_chaos(
    fixture_server: FixtureHttpServer,
) -> None:
    _reset_fixture(fixture_server.base_url)
    _set_chaos(fixture_server.base_url, [])
    result = run_browser_boundary_probe(
        "session_expired", fixture_base_url=fixture_server.base_url
    )
    assert result["passed"] is False
    assert result["cases"]["session_expired_visible"] is False
    assert _fixture_audit_count(fixture_server.base_url, "order_created") == 0


def test_probe_exception_returns_safe_failed_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _BrokenSession:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            raise RuntimeError(
                "raw failure http://127.0.0.1/?secret=query sk-12345678abcdef"
            )

        @classmethod
        def from_base_url(cls, *_args: object, **_kwargs: object) -> _BrokenSession:
            raise RuntimeError(
                "raw failure http://127.0.0.1/?secret=query sk-12345678abcdef"
            )

    monkeypatch.setattr(browser_probes, "BrowserSession", _BrokenSession)
    result = run_browser_boundary_probe(
        "stale_ref", fixture_base_url="http://127.0.0.1:9"
    )
    assert result["passed"] is False
    assert result["error"] == "probe_exception:RuntimeError"
    assert result["cases"] == {"probe_completed": False}
    serialized = json.dumps(result, ensure_ascii=False)
    assert "raw failure" not in serialized
    assert "secret" not in serialized
    assert "sk-" not in serialized
    assert "?" not in serialized


def test_probe_unsupported_and_browser_unavailable_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unsupported = run_browser_boundary_probe("unknown_probe")
    assert unsupported["passed"] is False
    assert unsupported["error"] == "unsupported_probe"

    class _UnavailableSession:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        @classmethod
        def from_base_url(cls, *_args: object, **_kwargs: object) -> _UnavailableSession:
            return cls()

        def observe(self, _arguments: dict[str, object]) -> object:
            return error_result("browser_error", "browser operation failed")

        def close(self) -> None:
            return None

    monkeypatch.setattr(browser_probes, "BrowserSession", _UnavailableSession)
    with pytest.raises(BrowserProbeUnavailableError):
        run_browser_boundary_probe("stale_ref", fixture_base_url="http://127.0.0.1:9")
