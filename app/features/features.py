"""One function per `f.*` keyword, driven by the keyword table.

`compute_features` is the single entry point: it resolves every keyword the
rule language knows about and fills in a flat mapping of fact values. The
mapping is what the evaluator reads.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.features.builtin import build_builtin_facts
from app.features.history import History
from app.features.keywords import FIELD_KEYWORDS, FEATURE_KEYWORDS
from app.features.windows import filter_window

#: `count in the last 30 minutes` -> 30
_WINDOW_MINUTES_RE = re.compile(r"last\s+(\d+(?:\.\d+)?)\s*minutes?")
_WINDOW_HOURS_RE = re.compile(r"last\s+(\d+(?:\.\d+)?)\s*hours?")


def _window_minutes(text: str) -> float | None:
    """Extract the minute count from a window phrase, if present."""
    match = _WINDOW_MINUTES_RE.search(text.lower())
    if match:
        return float(match.group(1))
    hours = _WINDOW_HOURS_RE.search(text.lower())
    if hours:
        return float(hours.group(1)) * 60
    return None


def feature_count_last_n_minutes(
    history: History,
    now: datetime,
    account_id: str | None,
    minutes: float,
) -> int:
    """Count of this account's events inside the last `minutes` window.

    The current event is *not* counted: history holds only past events.
    """
    entries = history.account_entries(account_id)
    windowed = filter_window((entry.ts for entry in entries), now, minutes)
    return len(windowed)


def feature_amount_sum_last_n_minutes(
    history: History,
    now: datetime,
    account_id: str | None,
    minutes: float,
) -> float:
    """Sum of this account's amounts inside the last `minutes` window."""
    entries = history.account_entries(account_id)
    windowed = filter_window((entry.ts for entry in entries), now, minutes)
    return round(sum(entry.amount for entry in entries if entry.ts in windowed), 6)


def feature_count_last_n_hours(
    history: History,
    now: datetime,
    account_id: str | None,
    hours: float,
) -> int:
    """Count of this account's events inside the last `hours` window."""
    return feature_count_last_n_minutes(history, now, account_id, hours * 60)


def compute_features(
    moment: datetime,
    payload: dict[str, Any],
    history: History,
    account_state: Any = None,
    rule_texts: list[str] | None = None,
) -> dict[str, Any]:
    """Build the full fact mapping for one event.

    `rule_texts` lets window-sized features pick up the N from the rule
    sentence that referenced them.
    """
    account_id = payload.get("account_id")
    monthly_avg = getattr(account_state, "monthly_avg_amount", None)

    facts: dict[str, Any] = dict(build_builtin_facts(moment, payload, history, monthly_avg))

    for keyword in FIELD_KEYWORDS:
        facts[keyword.name] = _field_value(keyword.name, payload)

    for keyword in FEATURE_KEYWORDS:
        facts[keyword.name] = _feature_value(keyword.name, moment, payload, history, account_state, rule_texts)

    return facts


def _field_value(name: str, payload: dict[str, Any]) -> Any:
    """Read a payload field for a `txn.*` keyword."""
    key = name.split(".", 1)[1]
    return payload.get(key)


def _feature_value(
    name: str,
    moment: datetime,
    payload: dict[str, Any],
    history: History,
    account_state: Any,
    rule_texts: list[str] | None,
) -> Any:
    """Compute one history/account/device feature."""
    account_id = payload.get("account_id")

    if name == "history.count_last_n_minutes":
        return feature_count_last_n_minutes(history, moment, account_id, _minutes_for(rule_texts, "minutes", 60))
    if name == "history.amount_sum_last_n_minutes":
        return feature_amount_sum_last_n_minutes(history, moment, account_id, _minutes_for(rule_texts, "minutes", 60))
    if name == "history.count_last_n_hours":
        return feature_count_last_n_hours(history, moment, account_id, _hours_for(rule_texts, 1))

    if name == "account.balance":
        return getattr(account_state, "balance", None)
    if name == "account.frozen":
        return bool(getattr(account_state, "frozen", False))
    if name == "account.held_amount":
        return getattr(account_state, "held_amount", 0.0)

    if name == "device.is_new":
        device_id = payload.get("device_id")
        return not history.seen("device", device_id) if device_id else True
    if name == "card.is_new":
        card_id = payload.get("card_id")
        return not history.seen("card", card_id) if card_id else True
    if name == "payee.is_new":
        payee_id = payload.get("payee_id")
        return not history.seen("payee", payee_id) if payee_id else True

    return None


def _minutes_for(rule_texts: list[str] | None, unit: str, default: float) -> float:
    """Find the window size mentioned in the rule texts."""
    if not rule_texts:
        return default
    for text in rule_texts:
        minutes = _window_minutes(text)
        if minutes is not None and unit == "minutes":
            return minutes
    return default


def _hours_for(rule_texts: list[str] | None, default: float) -> float:
    """Find the hour window size mentioned in the rule texts."""
    if not rule_texts:
        return default
    for text in rule_texts:
        lowered = text.lower()
        match = _WINDOW_HOURS_RE.search(lowered)
        if match:
            return float(match.group(1))
    return default
