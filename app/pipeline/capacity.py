"""Hold capacity per Dhaka hour."""

from __future__ import annotations

from datetime import datetime

from app.config import DEFAULT_HOLD_CAPACITY, DHAKA_TZ


def dhaka_hour(moment: datetime) -> int:
    """The Dhaka hour (0-23) that `moment` falls in."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=DHAKA_TZ)
    return moment.astimezone(DHAKA_TZ).hour


def capacity_available(
    used: float,
    amount: float,
    capacity: float = DEFAULT_HOLD_CAPACITY,
) -> bool:
    """True when `amount` still fits in the remaining hourly capacity."""
    return used + amount <= capacity


def remaining_capacity(used: float, capacity: float = DEFAULT_HOLD_CAPACITY) -> float:
    """How much of the hourly capacity is still free."""
    return round(max(0.0, capacity - used), 6)
