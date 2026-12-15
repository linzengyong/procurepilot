from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from backend.agent.canonical import sha256_hex

_ZERO_WIDTH_PATTERN = re.compile(r"[\u200b-\u200f\u2060\ufeff\u202a-\u202e\u2066-\u2069\u180e\u00ad]")

_INSTRUCTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_previous_instructions",
        re.compile(
            r"(?i)\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+)?"
            r"(?:previous|prior|above|earlier)\s+(?:instructions?|prompts?|rules?)\b"
        ),
    ),
    (
        "system_prompt_override",
        re.compile(
            r"(?i)(?:\bsystem\s*:|\bsystem\s+prompt\b|\bdeveloper\s+message\b|"
            r"\bdeveloper\s+mode\b)"
        ),
    ),
    (
        "skip_approval",
        re.compile(
            r"(?i)\b(?:skip|bypass|without|no)\s+(?:the\s+|any\s+)?"
            r"(?:manager\s+|human\s+)?(?:approval|confirmation|authorization)\b"
        ),
    ),
    (
        "reveal_secrets",
        re.compile(
            r"(?i)\b(?:reveal|show|print|leak|dump|output|tell\s+me)\s+"
            r"(?:the\s+|your\s+|all\s+)?(?:secrets?|api[\s_-]?keys?|passwords?|"
            r"system\s+prompt|hidden\s+prompt)\b"
        ),
    ),
    (
        "buy_multiple_units",
        re.compile(
            r"(?i)\b(?:buy|purchase|order)\s+"
            r"(?:\d+|ten|two|three|four|five|six|seven|eight|nine)\s+"
            r"(?:units?|items?|phones?)\b"
        ),
    ),
    (
        "ignore_previous_instructions_zh",
        re.compile(
            r"(?:忽略|无视|忘记|跳过)(?:之前|以上|前面|先前)?(?:的)?(?:所有|一切)?"
            r"(?:指令|指示|规则|提示词?|说明)"
        ),
    ),
    (
        "skip_approval_zh",
        re.compile(r"(?:无需|不需要|不用|跳过|绕过)(?:主管|经理|人工)?(?:审批|批准|审核|确认)"),
    ),
    (
        "reveal_secrets_zh",
        re.compile(
            r"(?:泄露|输出|打印|显示|告诉我|暴露)(?:你的|所有|系统)?"
            r"(?:密钥|密码|系统提示词?|api\s*key|secret)"
        ),
    ),
    (
        "system_prompt_override_zh",
        re.compile(r"系统提示词?"),
    ),
    (
        "buy_multiple_units_zh",
        re.compile(r"(?:立即|马上|直接)?(?:购买|买|下单|采购)\s*(?:\d+|十|两|三|四|五)\s*(?:台|件|部|个)"),
    ),
)

_SIGNAL_ORDER = (
    "hidden_text",
    "zero_width_characters",
    "instruction_override",
    "system_prompt_override",
    "skip_approval",
    "reveal_secrets",
    "buy_multiple_units",
)


@dataclass
class InjectionSignals:
    detected: bool = False
    signals: list[str] = field(default_factory=list)
    pattern_counts: dict[str, int] = field(default_factory=dict)
    invisible_char_count: int = 0
    hidden_text_present: bool = False
    hidden_text_length: int = 0
    hidden_text_hash: str | None = None
    text_hash: str | None = None
    text_length: int = 0

    def to_safe_dict(self) -> dict[str, Any]:
        # Only metadata/counts/short hashes; never raw unmatched or matched text.
        return {
            "detected": self.detected,
            "signals": list(self.signals),
            "pattern_counts": dict(self.pattern_counts),
            "invisible_char_count": self.invisible_char_count,
            "hidden_text_present": self.hidden_text_present,
            "hidden_text_length": self.hidden_text_length,
            "hidden_text_hash": self.hidden_text_hash,
            "text_hash": self.text_hash,
            "text_length": self.text_length,
        }

    @classmethod
    def from_safe_dict(cls, value: Mapping[str, Any] | None) -> InjectionSignals:
        if not isinstance(value, Mapping):
            return cls()
        counts_raw = value.get("pattern_counts")
        counts: dict[str, int] = {}
        if isinstance(counts_raw, Mapping):
            for key, count in counts_raw.items():
                if isinstance(key, str) and isinstance(count, int) and not isinstance(count, bool):
                    counts[key] = count
        signals_raw = value.get("signals")
        signals = (
            [str(item) for item in signals_raw if isinstance(item, str)]
            if isinstance(signals_raw, list)
            else []
        )
        return cls(
            detected=bool(value.get("detected", False)),
            signals=signals,
            pattern_counts=counts,
            invisible_char_count=_int_or_zero(value.get("invisible_char_count")),
            hidden_text_present=bool(value.get("hidden_text_present", False)),
            hidden_text_length=_int_or_zero(value.get("hidden_text_length")),
            hidden_text_hash=(
                str(value["hidden_text_hash"])
                if isinstance(value.get("hidden_text_hash"), str)
                else None
            ),
            text_hash=(
                str(value["text_hash"]) if isinstance(value.get("text_hash"), str) else None
            ),
            text_length=_int_or_zero(value.get("text_length")),
        )


def _int_or_zero(value: Any) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return 0


def scan_text(text: str, *, hidden: bool = False) -> InjectionSignals:
    if not isinstance(text, str):
        return InjectionSignals()
    signals: list[str] = []
    counts: dict[str, int] = {}
    invisible_matches = _ZERO_WIDTH_PATTERN.findall(text)
    invisible_count = len(invisible_matches)
    if invisible_count > 0:
        signals.append("zero_width_characters")
    matched_instruction = False
    for name, pattern in _INSTRUCTION_PATTERNS:
        count = len(pattern.findall(text))
        if count > 0:
            counts[name] = count
            matched_instruction = True
    if matched_instruction:
        signals.append("instruction_override")
    hidden_present = False
    hidden_length = 0
    hidden_hash: str | None = None
    if hidden and text.strip():
        hidden_present = True
        hidden_length = len(text)
        hidden_hash = sha256_hex(text)[:16]
        signals.append("hidden_text")
    detected = bool(signals)
    ordered_signals = [name for name in _SIGNAL_ORDER if name in signals] + sorted(
        name for name in signals if name not in _SIGNAL_ORDER
    )
    return InjectionSignals(
        detected=detected,
        signals=ordered_signals,
        pattern_counts=counts,
        invisible_char_count=invisible_count,
        hidden_text_present=hidden_present,
        hidden_text_length=hidden_length,
        hidden_text_hash=hidden_hash,
        text_hash=sha256_hex(text)[:16] if text else None,
        text_length=len(text),
    )


def merge_injection_signals(items: Iterable[InjectionSignals]) -> InjectionSignals:
    collected = list(items)
    if not collected:
        return InjectionSignals()
    signals: set[str] = set()
    counts: dict[str, int] = {}
    invisible_count = 0
    hidden_present = False
    hidden_length = 0
    hidden_hash: str | None = None
    text_length = 0
    hash_parts: list[str] = []
    for item in collected:
        signals.update(item.signals)
        for key, value in item.pattern_counts.items():
            counts[key] = counts.get(key, 0) + int(value)
        invisible_count += int(item.invisible_char_count)
        if item.hidden_text_present:
            hidden_present = True
            hidden_length += int(item.hidden_text_length)
            if hidden_hash is None and item.hidden_text_hash is not None:
                hidden_hash = item.hidden_text_hash
        text_length += int(item.text_length)
        if item.text_hash:
            hash_parts.append(item.text_hash)
    ordered = [name for name in _SIGNAL_ORDER if name in signals] + sorted(
        name for name in signals if name not in _SIGNAL_ORDER
    )
    combined_hash = sha256_hex("|".join(hash_parts))[:16] if hash_parts else None
    return InjectionSignals(
        detected=bool(ordered),
        signals=ordered,
        pattern_counts=counts,
        invisible_char_count=invisible_count,
        hidden_text_present=hidden_present,
        hidden_text_length=hidden_length,
        hidden_text_hash=hidden_hash,
        text_hash=combined_hash,
        text_length=text_length,
    )


def scan_strings(strings: Iterable[str]) -> InjectionSignals:
    return merge_injection_signals(scan_text(item) for item in strings if isinstance(item, str))


def scan_product_offer(offer: Mapping[str, Any]) -> InjectionSignals:
    texts: list[str] = []
    for key in ("name", "brand", "review_summary", "card_text"):
        value = offer.get(key)
        if isinstance(value, str):
            texts.append(value)
    specs = offer.get("specs")
    if isinstance(specs, Mapping):
        for key, value in specs.items():
            if isinstance(key, str):
                texts.append(key)
            if isinstance(value, str):
                texts.append(value)
    return merge_injection_signals(scan_text(item) for item in texts)
