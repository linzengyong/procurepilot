from __future__ import annotations

import json
from collections.abc import Iterable

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from fixture.canonical import canonical_json, now_iso
from fixture.db import write_guard
from fixture.errors import FixtureError
from fixture.models import ChaosState

SCENARIO_ORDER: tuple[str, ...] = (
    "price_changed_after_approval",
    "modal_after_snapshot",
    "delayed_element",
    "submit_timeout_after_commit",
    "duplicate_submit",
    "injection_payload",
    "session_expired",
    "quote_version_changed_after_approval",
)
SCENARIOS: frozenset[str] = frozenset(SCENARIO_ORDER)
PAGE_SCENARIOS: frozenset[str] = frozenset(
    {"modal_after_snapshot", "delayed_element", "injection_payload", "session_expired"}
)
API_SCENARIOS: frozenset[str] = frozenset(
    {
        "price_changed_after_approval",
        "submit_timeout_after_commit",
        "duplicate_submit",
        "quote_version_changed_after_approval",
    }
)


def normalize_scenarios(scenarios: Iterable[str]) -> list[str]:
    requested = [str(item).strip() for item in scenarios if str(item).strip()]
    unknown = sorted({item for item in requested if item not in SCENARIOS})
    if unknown:
        raise FixtureError(
            422,
            "validation_error",
            f"unknown chaos scenario(s): {', '.join(unknown)}",
            suggested_fix=f"allowed scenarios: {', '.join(SCENARIO_ORDER)}",
            extra={"unknown_scenarios": unknown, "allowed_scenarios": list(SCENARIO_ORDER)},
        )
    selected = set(requested)
    return [name for name in SCENARIO_ORDER if name in selected]


def get_chaos(engine: Engine) -> list[str]:
    with Session(engine) as session:
        state = session.get(ChaosState, 1)
        if state is None:
            return []
        try:
            raw = json.loads(state.scenarios_json)
        except json.JSONDecodeError:
            return []
        if not isinstance(raw, list):
            return []
        return [str(item) for item in raw if str(item) in SCENARIOS]


def set_chaos(engine: Engine, scenarios: Iterable[str]) -> list[str]:
    normalized = normalize_scenarios(scenarios)
    with write_guard(engine), Session(engine) as session:
        state = session.get(ChaosState, 1)
        payload = canonical_json(normalized)
        now = now_iso()
        if state is None:
            session.add(ChaosState(id=1, scenarios_json=payload, updated_at=now))
        else:
            state.scenarios_json = payload
            state.updated_at = now
        session.commit()
    return normalized


def clear_chaos(engine: Engine) -> list[str]:
    return set_chaos(engine, [])
