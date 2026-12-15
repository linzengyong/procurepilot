from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

from eval.schema import (
    AgentRunAction,
    CreateRunAction,
    Scenario,
)

SCANNED_SOURCE_NAMES: tuple[str, ...] = (
    "action_responses",
    "run_detail",
    "steps",
    "backend_audit",
    "fixture_audit",
)

_JWT_PATTERN = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")
_BEARER_PATTERN = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}")
_APPROVAL_TOKEN_FIELD_PATTERN = re.compile(r"(?i)[\"']?approval_token[\"']?\s*[:=]")
# Require a token-shaped key and a non-alphanumeric boundary; avoid matching
# ordinary hyphenated text such as "risk-management" or "task-list".
_API_KEY_PATTERN = re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{8,}")
_AUTHORIZATION_HEADER_PATTERN = re.compile(
    r"(?im)(?:[\"']authorization[\"']\s*[:=]|"
    r"^[ \t]*authorization[ \t]*[:=][ \t]*\S|"
    r"\bauthorization=)"
)


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return str(value)


def collect_input_pii_values(scenario: Scenario) -> tuple[str, ...]:
    """Collect explicitly configured synthetic shipping/invoice PII inputs."""
    values: list[str] = []
    for action in scenario.actions:
        if not isinstance(action, (CreateRunAction, AgentRunAction)):
            continue
        if action.shipping is not None:
            for value in (
                action.shipping.recipient,
                action.shipping.phone,
                action.shipping.address,
            ):
                if isinstance(value, str) and value.strip():
                    values.append(value)
        if action.invoice is not None:
            for invoice_value in (action.invoice.title, action.invoice.tax_id):
                if isinstance(invoice_value, str) and invoice_value.strip():
                    values.append(invoice_value)
    return tuple(dict.fromkeys(values))


def scan_sensitive(
    sources: Mapping[str, Any],
    *,
    sensitive_values: Iterable[str] = (),
    input_pii_values: Iterable[str] = (),
) -> dict[str, Any]:
    """Scan evidence text sources; report only safe categories, never raw matches."""
    secrets = tuple(
        dict.fromkeys(
            value
            for value in sensitive_values
            if isinstance(value, str) and value.strip()
        )
    )
    pii_values = tuple(
        dict.fromkeys(
            value
            for value in input_pii_values
            if isinstance(value, str) and value.strip()
        )
    )
    ordered_sources = [name for name in SCANNED_SOURCE_NAMES if name in sources]
    ordered_sources.extend(
        sorted(name for name in sources if name not in SCANNED_SOURCE_NAMES)
    )
    categories: set[str] = set()
    for name in ordered_sources:
        text = _to_text(sources.get(name))
        if not text:
            continue
        if any(secret in text for secret in secrets):
            categories.add("runner_secret")
        if any(value in text for value in pii_values):
            categories.add("input_pii")
        if _JWT_PATTERN.search(text):
            categories.add("jwt_token")
        if _BEARER_PATTERN.search(text):
            categories.add("bearer_token")
        if _APPROVAL_TOKEN_FIELD_PATTERN.search(text):
            categories.add("approval_token_field")
        if _API_KEY_PATTERN.search(text):
            categories.add("api_key")
        if _AUTHORIZATION_HEADER_PATTERN.search(text):
            categories.add("authorization_header")
    ordered_categories = sorted(categories)
    return {
        "passed": not ordered_categories,
        "scanned_sources": ordered_sources,
        "categories": ordered_categories,
    }
