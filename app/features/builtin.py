"""Built-in facts computed directly from the current event and its session."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.config import DHAKA_TZ
from app.features.history import History


def dhaka_hour(moment: datetime) -> int:
    """The hour of day in Dhaka (0-23) for `moment`."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=DHAKA_TZ)
    return moment.astimezone(DHAKA_TZ).hour


def dhaka_day_of_week(moment: datetime) -> int:
    """The Dhaka day of week (Monday=0 ... Sunday=6)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=DHAKA_TZ)
    return moment.astimezone(DHAKA_TZ).weekday()


def is_weekend(moment: datetime) -> bool:
    """True on Friday or Saturday in Dhaka."""
    return dhaka_day_of_week(moment) in (4, 5)


def counterparty_is_new(counterparty_id: str | None, history: History) -> bool:
    """True when the counterparty has never been seen before in this session.

    A missing counterparty counts as new: nothing proves it is known.
    """
    if not counterparty_id:
        return True
    return not history.seen("payee", counterparty_id)


def amount_pct_of_monthly_avg(amount: float | None, monthly_avg: float | None) -> float | None:
    """Amount as a percentage of the monthly average; None when unknown."""
    if amount is None or not monthly_avg:
        return None
    return round((amount / monthly_avg) * 100.0, 4)


def build_builtin_facts(
    moment: datetime,
    payload: dict[str, Any],
    history: History,
    monthly_avg: float | None = None,
) -> dict[str, Any]:
    """Compute every built-in fact for the current event."""
    amount = payload.get("amount")
    counterparty = payload.get("counterparty") or {}
    counterparty_id = counterparty.get("account_id") or payload.get("payee_id")
    return {
        "txn.hour": dhaka_hour(moment),
        "txn.dow": dhaka_day_of_week(moment),
        "txn.is_weekend": is_weekend(moment),
        "counterparty.is_new": counterparty_is_new(counterparty_id, history),
        "txn.amount_pct_of_monthly_avg": amount_pct_of_monthly_avg(amount, monthly_avg),
    }
