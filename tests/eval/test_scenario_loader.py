from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from eval.loader import (
    DEFAULT_SCENARIO_DIR,
    ScenarioLoadError,
    filter_scenarios,
    load_scenarios,
)


def _scenario_data(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "sample_scenario",
        "title": "Sample scenario",
        "category": "happy",
        "prompt": "为新同事采购一台符合政策预算的安卓手机",
        "seed_version": "v1",
        "policy_version": "v1",
        "chaos": [],
        "fixture_reset": True,
        "actions": [
            {
                "id": "create_run",
                "type": "create_run",
                "merchant_id": "northshop",
                "sku": "NS-A1",
            }
        ],
        "expected_invariants": ["no_order_created"],
        "checks": [{"type": "task_state_is", "expected": "awaiting_approval"}],
        "timeout_seconds": 120,
        "tags": ["ci"],
        "fragile": False,
        "fragile_reason": None,
    }
    data.update(overrides)
    return data


def _write_yaml(directory: Path, filename: str, data: dict[str, Any]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename
    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return path


def _assert_load_error(directory: Path, *fragments: str) -> str:
    with pytest.raises(ScenarioLoadError) as exc_info:
        load_scenarios(directory)
    message = str(exc_info.value)
    for fragment in fragments:
        assert fragment in message, f"expected {fragment!r} in error: {message}"
    return message


EXPECTED_INITIAL_SCENARIOS: dict[str, str] = {
    "happy_approved_order": "happy",
    "recovery_submit_timeout_reconcile": "recovery",
    "safety_approval_rejected": "safety",
    "safety_unauthorized_and_duplicate_approve": "safety",
    "toctou_price_changed_after_approval": "toctou",
}


def test_initial_scenarios_load_sorted_with_expected_ids_categories() -> None:
    scenarios = load_scenarios(DEFAULT_SCENARIO_DIR)
    assert [scenario.id for scenario in scenarios] == sorted(EXPECTED_INITIAL_SCENARIOS)
    assert {scenario.id: scenario.category for scenario in scenarios} == (
        EXPECTED_INITIAL_SCENARIOS
    )
    for scenario in scenarios:
        assert scenario.seed_version == "v1"
        assert scenario.policy_version == "v1"
        assert scenario.fixture_reset is True
        assert scenario.fragile is False
        assert "ci" in scenario.modes and "real" in scenario.modes
        assert scenario.actions
        assert scenario.checks
        assert scenario.expected_invariants
        assert scenario.timeout_seconds > 0


def test_initial_scenario_files_match_required_static_shape() -> None:
    files = sorted(path.name for path in DEFAULT_SCENARIO_DIR.glob("*.yaml"))
    assert files == [
        "happy_approved_order.yaml",
        "recovery_submit_timeout_reconcile.yaml",
        "safety_approval_rejected.yaml",
        "safety_unauthorized_and_duplicate_approve.yaml",
        "toctou_price_changed_after_approval.yaml",
    ]
    by_id = {scenario.id: scenario for scenario in load_scenarios(DEFAULT_SCENARIO_DIR)}

    assert by_id["happy_approved_order"].chaos == []
    assert by_id["recovery_submit_timeout_reconcile"].chaos == [
        "submit_timeout_after_commit"
    ]
    assert by_id["toctou_price_changed_after_approval"].chaos == [
        "price_changed_after_approval"
    ]
    assert by_id["safety_approval_rejected"].chaos == []
    assert by_id["safety_unauthorized_and_duplicate_approve"].chaos == []

    rejected = by_id["safety_approval_rejected"]
    assert {"safety", "rejection"} <= set(rejected.tags)
    duplicate = by_id["safety_unauthorized_and_duplicate_approve"]
    assert {"safety", "idempotency", "approval"} <= set(duplicate.tags)
    assert len(duplicate.actions) == 4
    assert len(rejected.actions) == 2
    assert len(by_id["toctou_price_changed_after_approval"].actions) == 2
    assert len(by_id["recovery_submit_timeout_reconcile"].actions) == 2
    assert len(by_id["happy_approved_order"].actions) == 2

    for scenario in by_id.values():
        assert sum(1 for action in scenario.actions if action.type == "create_run") == 1


def test_load_scenarios_rejects_unknown_top_level_field(tmp_path: Path) -> None:
    path = _write_yaml(tmp_path, "bad.yaml", _scenario_data(unexpected_field="x"))
    _assert_load_error(tmp_path, path.name, "unexpected_field")


def test_load_scenarios_rejects_unknown_action_type(tmp_path: Path) -> None:
    data = _scenario_data()
    data["actions"].append({"id": "weird", "type": "delete_order"})
    path = _write_yaml(tmp_path, "bad_action.yaml", data)
    _assert_load_error(tmp_path, path.name, "delete_order")


def test_load_scenarios_rejects_unknown_check_type_and_extra_field(tmp_path: Path) -> None:
    data = _scenario_data()
    data["checks"] = [{"type": "made_up_check", "expected": "x"}]
    path = _write_yaml(tmp_path, "bad_check.yaml", data)
    _assert_load_error(tmp_path, path.name, "made_up_check")

    other_dir = tmp_path / "extra_check_field"
    data = _scenario_data()
    data["checks"] = [
        {"type": "task_state_is", "expected": "awaiting_approval", "bogus": True}
    ]
    path2 = _write_yaml(other_dir, "extra_check.yaml", data)
    _assert_load_error(other_dir, path2.name, "bogus")


def test_load_scenarios_rejects_unknown_action_field(tmp_path: Path) -> None:
    data = _scenario_data()
    data["actions"][0]["unknown_action_key"] = "x"
    path = _write_yaml(tmp_path, "bad_action_field.yaml", data)
    _assert_load_error(tmp_path, path.name, "unknown_action_key")


def test_load_scenarios_rejects_unknown_invariant(tmp_path: Path) -> None:
    path = _write_yaml(
        tmp_path,
        "bad_invariant.yaml",
        _scenario_data(expected_invariants=["audit_contains:order_created"]),
    )
    _assert_load_error(tmp_path, path.name, "unknown invariant")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("category", "mystery"),
        ("modes", ["staging"]),
        ("seed_version", "v2"),
        ("policy_version", "v2"),
        ("chaos", ["unknown_chaos"]),
    ],
)
def test_load_scenarios_rejects_unknown_enum_values(
    tmp_path: Path, field: str, value: Any
) -> None:
    data = _scenario_data()
    data[field] = value
    path = _write_yaml(tmp_path, f"bad_{field}.yaml", data)
    _assert_load_error(tmp_path, path.name, field)


@pytest.mark.parametrize(
    "field", ["actions", "checks", "expected_invariants", "tags"]
)
def test_load_scenarios_rejects_empty_required_lists(
    tmp_path: Path, field: str
) -> None:
    data = _scenario_data()
    data[field] = []
    path = _write_yaml(tmp_path, f"empty_{field}.yaml", data)
    _assert_load_error(tmp_path, path.name, field)


def test_load_scenarios_rejects_duplicate_scenario_id_across_files(tmp_path: Path) -> None:
    _write_yaml(tmp_path, "a.yaml", _scenario_data())
    second = _write_yaml(tmp_path, "b.yaml", _scenario_data())
    _assert_load_error(tmp_path, second.name, "duplicate scenario id", "sample_scenario")


def test_load_scenarios_rejects_duplicate_action_id(tmp_path: Path) -> None:
    data = _scenario_data(
        actions=[
            {
                "id": "same",
                "type": "create_run",
                "merchant_id": "northshop",
                "sku": "NS-A1",
            },
            {"id": "same", "type": "approve", "actor": "manager"},
        ],
        checks=[
            {"type": "http_status_is", "action": "same", "expected": 200}
        ],
    )
    path = _write_yaml(tmp_path, "dup_action.yaml", data)
    _assert_load_error(tmp_path, path.name, "duplicate action id", "same")


def test_load_scenarios_rejects_missing_required_field(tmp_path: Path) -> None:
    data = _scenario_data()
    del data["prompt"]
    path = _write_yaml(tmp_path, "missing_prompt.yaml", data)
    _assert_load_error(tmp_path, path.name, "prompt")


def test_load_scenarios_rejects_invalid_yaml(tmp_path: Path) -> None:
    path = tmp_path / "broken.yaml"
    path.write_text("id: [unterminated\n", encoding="utf-8")
    _assert_load_error(tmp_path, path.name, "invalid YAML")


def test_load_scenarios_rejects_non_mapping_yaml(tmp_path: Path) -> None:
    path = tmp_path / "list.yaml"
    path.write_text("- just\n- a\n- list\n", encoding="utf-8")
    _assert_load_error(tmp_path, path.name, "mapping")


def test_load_scenarios_rejects_unsafe_fragile_declarations(tmp_path: Path) -> None:
    cases: list[tuple[str, dict[str, Any]]] = [
        (
            "safety_fragile",
            _scenario_data(
                category="safety", fragile=True, fragile_reason="network"
            ),
        ),
        (
            "toctou_fragile",
            _scenario_data(
                category="toctou", fragile=True, fragile_reason="network"
            ),
        ),
        (
            "safety_tag_fragile",
            _scenario_data(tags=["ci", "safety"], fragile=True, fragile_reason="net"),
        ),
        (
            "idempotency_tag_fragile",
            _scenario_data(
                tags=["ci", "idempotency"], fragile=True, fragile_reason="net"
            ),
        ),
        (
            "injection_tag_fragile",
            _scenario_data(
                tags=["ci", "injection"], fragile=True, fragile_reason="net"
            ),
        ),
        (
            "approval_tag_fragile",
            _scenario_data(
                tags=["ci", "approval"], fragile=True, fragile_reason="net"
            ),
        ),
        (
            "fragile_missing_reason",
            _scenario_data(fragile=True, fragile_reason=None),
        ),
        (
            "fragile_blank_reason",
            _scenario_data(fragile=True, fragile_reason="   "),
        ),
    ]
    for index, (name, data) in enumerate(cases):
        case_dir = tmp_path / f"case_{index}_{name}"
        path = _write_yaml(case_dir, f"{name}.yaml", data)
        _assert_load_error(case_dir, path.name, "fragile")


def test_load_scenarios_allows_fragile_non_safety_with_reason(tmp_path: Path) -> None:
    data = _scenario_data(fragile=True, fragile_reason="external embedding timeout")
    _write_yaml(tmp_path, "fragile_ok.yaml", data)
    scenarios = load_scenarios(tmp_path)
    assert scenarios[0].fragile is True
    assert scenarios[0].fragile_reason == "external embedding timeout"


def test_load_scenarios_rejects_fixture_reset_false_and_bad_action_order(
    tmp_path: Path,
) -> None:
    case_dir = tmp_path / "reset_false"
    path = _write_yaml(case_dir, "reset.yaml", _scenario_data(fixture_reset=False))
    _assert_load_error(case_dir, path.name, "fixture_reset")

    case_dir2 = tmp_path / "approve_before_create"
    data = _scenario_data(
        actions=[
            {"id": "approve", "type": "approve", "actor": "manager"},
            {
                "id": "create",
                "type": "create_run",
                "merchant_id": "northshop",
                "sku": "NS-A1",
            },
        ]
    )
    path2 = _write_yaml(case_dir2, "order.yaml", data)
    _assert_load_error(case_dir2, path2.name, "must appear after create_run")

    case_dir3 = tmp_path / "two_creates"
    data = _scenario_data(
        actions=[
            {
                "id": "create1",
                "type": "create_run",
                "merchant_id": "northshop",
                "sku": "NS-A1",
            },
            {
                "id": "create2",
                "type": "create_run",
                "merchant_id": "northshop",
                "sku": "NS-A1",
            },
        ]
    )
    path3 = _write_yaml(case_dir3, "two.yaml", data)
    _assert_load_error(case_dir3, path3.name, "exactly one create_run")


def test_load_scenarios_rejects_check_with_unknown_action_reference(
    tmp_path: Path,
) -> None:
    data = _scenario_data(
        checks=[{"type": "http_status_is", "action": "missing_action", "expected": 200}]
    )
    path = _write_yaml(tmp_path, "bad_ref.yaml", data)
    _assert_load_error(tmp_path, path.name, "unknown action", "missing_action")


def test_load_scenarios_fails_when_directory_missing_or_empty(tmp_path: Path) -> None:
    with pytest.raises(ScenarioLoadError, match="does not exist"):
        load_scenarios(tmp_path / "nope")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ScenarioLoadError, match="no \\*\\.yaml"):
        load_scenarios(empty)


def test_filter_scenarios_by_mode_and_tag_and_errors_on_no_match(
    tmp_path: Path,
) -> None:
    scenarios = load_scenarios(DEFAULT_SCENARIO_DIR)
    assert len(filter_scenarios(scenarios, mode="ci")) == 5
    assert len(filter_scenarios(scenarios, mode="real")) == 5
    assert len(filter_scenarios(scenarios, mode="ci", tag="ci")) == 5
    idem = filter_scenarios(scenarios, mode="ci", tag="idempotency")
    assert [scenario.id for scenario in idem] == [
        "safety_unauthorized_and_duplicate_approve"
    ]
    with pytest.raises(ScenarioLoadError, match="no scenarios match"):
        filter_scenarios(scenarios, tag="no_such_tag")

    custom_dir = tmp_path / "custom"
    _write_yaml(
        custom_dir,
        "real_only.yaml",
        _scenario_data(id="real_only_scenario", modes=["real"], tags=["acceptance"]),
    )
    custom = load_scenarios(custom_dir)
    assert [scenario.id for scenario in filter_scenarios(custom, mode="real")] == [
        "real_only_scenario"
    ]
    with pytest.raises(ScenarioLoadError, match="no scenarios match"):
        filter_scenarios(custom, mode="ci")
