"""Hold capacity per Dhaka hour.

The capacity is a *count* of holds, not a Taka amount: an analyst queue can
only take so many transactions an hour, and a night that holds more than the
capacity must let the rest through.
"""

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
    amount: float = 1.0,
    capacity: float = DEFAULT_HOLD_CAPACITY,
) -> bool:
    """True when another hold still fits in this hour's capacity.

    `amount` is the size of the hold being placed; it defaults to one hold.
    """
    return used + amount <= capacity


def remaining_capacity(used: float, capacity: float = DEFAULT_HOLD_CAPACITY) -> float:
    """How many more holds this hour can take."""
    return round(max(0.0, capacity - used), 6)
