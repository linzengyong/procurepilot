from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

ModelTier = Literal["fast", "strong"]
OFFICIAL_MODEL_ID = "deepseek-flash"


@dataclass(frozen=True)
class TierConfig:
    """Locked tier -> DeepSeek model id + thinking mode mapping."""

    name: ModelTier
    model: str = OFFICIAL_MODEL_ID
    thinking: Literal["disabled", "enabled"] = "disabled"

    def __post_init__(self) -> None:
        if self.name not in {"fast", "strong"}:
            raise ValueError("model tier name must be 'fast' or 'strong'")
        if self.model != OFFICIAL_MODEL_ID:
            raise ValueError(
                f"model tier {self.name!r} must use the official model id "
                f"{OFFICIAL_MODEL_ID!r}, got {self.model!r}"
            )
        expected = "disabled" if self.name == "fast" else "enabled"
        if self.thinking != expected:
            raise ValueError(
                f"model tier {self.name!r} requires thinking={expected!r}, "
                f"got {self.thinking!r}"
            )


DEFAULT_TIERS: dict[ModelTier, TierConfig] = {
    "fast": TierConfig(name="fast", model=OFFICIAL_MODEL_ID, thinking="disabled"),
    "strong": TierConfig(name="strong", model=OFFICIAL_MODEL_ID, thinking="enabled"),
}

# Backwards-friendly immutable view used by callers/tests for locked mapping checks.
LOCKED_TIERS: dict[ModelTier, tuple[str, str]] = {
    "fast": (OFFICIAL_MODEL_ID, "disabled"),
    "strong": (OFFICIAL_MODEL_ID, "enabled"),
}


def resolve_tiers(
    overrides: Mapping[str, TierConfig] | None = None,
) -> dict[str, TierConfig]:
    """Return validated tier configs, rejecting unknown tiers or invalid models."""

    tiers: dict[str, TierConfig] = {
        "fast": TierConfig(name="fast", model=OFFICIAL_MODEL_ID, thinking="disabled"),
        "strong": TierConfig(name="strong", model=OFFICIAL_MODEL_ID, thinking="enabled"),
    }
    if overrides is None:
        return tiers
    if not isinstance(overrides, Mapping):
        raise ValueError("tiers must be a mapping of tier name to TierConfig")
    for key, config in overrides.items():
        if key not in {"fast", "strong"}:
            raise ValueError(f"unknown model tier config: {key!r}")
        if not isinstance(config, TierConfig):
            raise ValueError("tier configs must be TierConfig instances")
        if config.name != key:
            raise ValueError(
                f"tier config name {config.name!r} does not match tier key {key!r}"
            )
        # TierConfig.__post_init__ already validates the locked model/thinking pair.
        tiers[key] = config
    return tiers
