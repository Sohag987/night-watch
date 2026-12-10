"""One function per keyword, driven by the keyword table.

`compute_features` is the single entry point: it resolves every keyword the
rule language knows about and fills in a flat mapping of fact values. The
mapping is what the evaluator reads.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.features.builtin import (
    build_builtin_facts,
    dhaka_day_of_week,
    dhaka_hour,
    is_weekend,
)
from app.features.history import History
from app.features.windows import filter_window
from app.rules.keywords import EVENT_KEYWORDS, FACT_KEYWORDS, FEATURE_KEYWORDS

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
    customer: dict[str, Any] | None = None,
    rule_texts: list[str] | None = None,
) -> dict[str, Any]:
    """Build the full fact mapping for one event.

    `rule_texts` lets window-sized features pick up an N from the rule
    sentence that referenced them, when the keyword itself does not name one.
    """
    customer = customer or payload.get("customer") or {}
    customer_id = customer.get("id") or payload.get("customer_id")
    monthly_avg = getattr(account_state, "monthly_avg_amount", None)
    if monthly_avg is None:
        monthly_avg = customer.get("avg_monthly_out")

    facts: dict[str, Any] = dict(
        build_builtin_facts(moment, payload, history, monthly_avg)
    )

    for keyword in EVENT_KEYWORDS:
        facts[keyword.name] = _event_value(keyword.name, payload, moment)

    for keyword in FACT_KEYWORDS:
        facts[keyword.name] = _fact_value(
            keyword.name,
            payload,
            history,
            account_state,
            customer,
            monthly_avg,
            moment,
        )

    for keyword in FEATURE_KEYWORDS:
        facts[keyword.name] = _feature_value(
            keyword.name, moment, payload, history, customer_id, rule_texts
        )

    return facts


def _event_value(name: str, payload: dict[str, Any], moment: datetime) -> Any:
    """Read a value straight off the current event."""
    key = name.split(".", 1)[1]
    if key == "type":
        return payload.get("event_type")
    if key == "customer_id":
        customer = payload.get("customer") or {}
        return customer.get("id")
    return payload.get(key)


def _fact_value(
    name: str,
    payload: dict[str, Any],
    history: History,
    account_state: Any,
    customer: dict[str, Any],
    monthly_avg: float | None,
    moment: datetime | None = None,
) -> Any:
    """Compute one world fact."""
    customer = customer or {}

    if name == "txn.hour":
        return dhaka_hour(moment) if moment is not None else None
    if name == "txn.dow":
        return dhaka_day_of_week(moment) if moment is not None else None
    if name == "txn.is_weekend":
        return is_weekend(moment) if moment is not None else None

    if name == "counterparty.is_new":
        counterparty = payload.get("counterparty") or {}
        counterparty_id = counterparty.get("account_id") or payload.get("payee_id")
        if not counterparty_id:
            return True
        return not history.seen("payee", counterparty_id)

    if name == "customer.avg_monthly_out":
        return customer.get("avg_monthly_out")
    if name == "customer.account_age_days":
        return customer.get("account_age_days")
    if name == "customer.last_active_days":
        return customer.get("last_active_days")
    if name == "customer.home_geo":
        return customer.get("home_geo")
    if name == "customer.segment":
        return customer.get("segment")

    if name == "account.frozen":
        return bool(getattr(account_state, "frozen", False))
    if name == "account.balance":
        return getattr(account_state, "balance", None)

    if name == "device.is_new":
        device_id = payload.get("device_id")
        return not history.seen("device", device_id) if device_id else True
    if name == "card.is_new":
        card_id = payload.get("card_id")
        return not history.seen("card", card_id) if card_id else True

    if name == "txn.amount_pct_of_monthly_avg":
        amount = payload.get("amount")
        if amount is None or not monthly_avg:
            return None
        return round((amount / monthly_avg) * 100.0, 4)

    return None


def _feature_value(
    name: str,
    moment: datetime,
    payload: dict[str, Any],
    history: History,
    customer_id: str | None,
    rule_texts: list[str] | None,
) -> Any:
    """Compute one history feature."""
    account_id = payload.get("account_id")

    if name == "f.mins_since_sim_swap":
        return history.minutes_since_sim_swap(customer_id, moment)

    if name == "f.failed_logins_45m":
        minutes = _window_for(rule_texts, 45, "45 minutes")
        return _count_failed_logins(history, customer_id, account_id, moment, minutes)

    if name == "f.logins_45m":
        minutes = _window_for(rule_texts, 45, "45 minutes")
        entries = history.customer_entries(customer_id) or history.account_entries(account_id)
        return history.count_in_window(entries, moment, minutes, ("LOGIN",))

    if name == "f.out_count_10m":
        minutes = _window_for(rule_texts, 10, "10 minutes")
        entries = history.account_entries(account_id)
        return history.count_in_window(
            entries,
            moment,
            minutes,
            ("TRANSFER", "MFS_CASH_OUT", "CARD_PAYMENT", "BILL_PAYMENT", "PAYOUT"),
        )

    if name == "f.txn_count_10m":
        minutes = _window_for(rule_texts, 10, "10 minutes")
        entries = history.account_entries(account_id)
        return history.count_in_window(
            entries,
            moment,
            minutes,
            (
                "TRANSFER",
                "MFS_CASH_OUT",
                "CARD_PAYMENT",
                "BILL_PAYMENT",
                "PAYOUT",
                "ATM_CASH_OUT",
                "MERCHANT_PAYMENT",
            ),
        )

    return None


def _count_failed_logins(
    history: History,
    customer_id: str | None,
    account_id: str | None,
    moment: datetime,
    minutes: float,
) -> int:
    """Count failed logins in the window."""
    entries = history.customer_entries(customer_id) or history.account_entries(account_id)
    return history.count_in_window(
        (entry for entry in entries if entry.success is False),
        moment,
        minutes,
        ("LOGIN",),
    )


def _window_for(
    rule_texts: list[str] | None, default: float, label: str
) -> float:
    """Find the window size a rule sentence mentions.

    A rule that says "in the 45 minutes before this event" wins over the
    window baked into the keyword name.
    """
    if not rule_texts:
        return default
    for text in rule_texts:
        minutes = _window_minutes(text)
        if minutes is not None:
            return minutes
    return default
