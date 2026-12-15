from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import ValidationError

from eval.schema import GateConfig, Scenario

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCENARIO_DIR = ROOT / "eval" / "scenarios"
DEFAULT_GATE_PATH = ROOT / "eval" / "gate.yaml"


class ScenarioLoadError(Exception):
    """Raised when scenario files are missing, invalid, or ambiguous."""


class GateLoadError(Exception):
    """Raised when the eval gate configuration is missing or invalid."""


def _format_validation_error(path: Path, exc: ValidationError) -> str:
    reasons: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ()))
        message = str(error.get("msg", "invalid value"))
        reasons.append(f"{location}: {message}" if location else message)
    return f"{path}: " + "; ".join(reasons)


def load_scenarios(scenario_dir: str | Path) -> list[Scenario]:
    directory = Path(scenario_dir)
    if not directory.is_dir():
        raise ScenarioLoadError(f"{directory}: scenario directory does not exist")
    files = sorted(directory.glob("*.yaml"))
    if not files:
        raise ScenarioLoadError(f"{directory}: no *.yaml scenario files found")

    loaded: list[tuple[Path, Scenario]] = []
    seen_ids: dict[str, Path] = {}
    for path in files:
        try:
            raw_text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ScenarioLoadError(f"{path}: cannot read scenario file: {exc}") from exc
        try:
            data = yaml.safe_load(raw_text)
        except yaml.YAMLError as exc:
            raise ScenarioLoadError(f"{path}: invalid YAML: {exc}") from exc
        if not isinstance(data, dict):
            raise ScenarioLoadError(f"{path}: scenario YAML must be a mapping")
        try:
            scenario = Scenario.model_validate(data)
        except ValidationError as exc:
            raise ScenarioLoadError(_format_validation_error(path, exc)) from exc
        if scenario.id in seen_ids:
            raise ScenarioLoadError(
                f"{path}: duplicate scenario id '{scenario.id}' "
                f"(already defined in {seen_ids[scenario.id]})"
            )
        seen_ids[scenario.id] = path
        loaded.append((path, scenario))

    loaded.sort(key=lambda item: item[1].id)
    return [scenario for _, scenario in loaded]


def filter_scenarios(
    scenarios: list[Scenario],
    *,
    mode: str | None = None,
    tag: str | None = None,
) -> list[Scenario]:
    selected = list(scenarios)
    if mode is not None:
        selected = [scenario for scenario in selected if mode in scenario.modes]
    if tag is not None:
        selected = [scenario for scenario in selected if tag in scenario.tags]
    if not selected:
        filters = []
        if mode is not None:
            filters.append(f"mode={mode}")
        if tag is not None:
            filters.append(f"tag={tag}")
        detail = ", ".join(filters) if filters else "no filters"
        raise ScenarioLoadError(f"no scenarios match filters ({detail})")
    return selected


def load_gate(path: str | Path = DEFAULT_GATE_PATH) -> GateConfig:
    gate_path = Path(path)
    if not gate_path.is_file():
        raise GateLoadError(f"{gate_path}: gate file does not exist")
    try:
        data = yaml.safe_load(gate_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise GateLoadError(f"{gate_path}: cannot load gate YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise GateLoadError(f"{gate_path}: gate YAML must be a mapping")
    try:
        return GateConfig.model_validate(data)
    except ValidationError as exc:
        raise GateLoadError(_format_validation_error(gate_path, exc)) from exc
