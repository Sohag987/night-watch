"""Time-window helpers.

Every window is "last N minutes" and is inclusive at both ends: an event at
exactly `now - N minutes` is inside the window, and the current event's own
timestamp is included when it falls inside.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable, Sequence

from app.config import DHAKA_TZ


def to_dhaka(moment: datetime) -> datetime:
    """Convert a datetime to Dhaka local time (naive if already naive)."""
    if moment.tzinfo is None:
        return moment
    return moment.astimezone(DHAKA_TZ)


def window_bounds(now: datetime, minutes: float) -> tuple[datetime, datetime]:
    """Return the (inclusive) start and end of the last `minutes` window."""
    end = to_dhaka(now)
    start = end - timedelta(minutes=minutes)
    return start, end


def in_window(moment: datetime, now: datetime, minutes: float) -> bool:
    """True when `moment` falls inside the last `minutes` window of `now`."""
    start, end = window_bounds(now, minutes)
    candidate = to_dhaka(moment)
    return start <= candidate <= end


def filter_window(
    moments: Iterable[datetime],
    now: datetime,
    minutes: float,
) -> list[datetime]:
    """Keep only the moments inside the last `minutes` window of `now`."""
    return [moment for moment in moments if in_window(moment, now, minutes)]


def last_n_minutes(now: datetime, minutes: float) -> Sequence[datetime]:
    """The ordered sequence of minute boundaries covered by the window."""
    start, end = window_bounds(now, minutes)
    return (start, end)
