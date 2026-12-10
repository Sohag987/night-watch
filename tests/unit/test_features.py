"""Window edges, key matching, and whether the current event counts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.features.features import feature_count_last_n_minutes
from app.features.history import History, HistoryEntry
from app.features.windows import in_window

DHAKA = timezone(timedelta(hours=6))


def _history_with(minutes_ago: list[int], account_id: str = "a1") -> History:
    """Build a history with events at the given minutes before now."""
    history = History()
    now = datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA)
    for offset in minutes_ago:
        history.record(
            HistoryEntry(
                ts=now - timedelta(minutes=offset),
                type="TRANSFER",
                account_id=account_id,
                amount=100.0,
            )
        )
    return history


def test_window_includes_the_exact_lower_edge() -> None:
    now = datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA)
    edge = now - timedelta(minutes=30)
    assert in_window(edge, now, 30) is True


def test_window_excludes_just_outside_the_edge() -> None:
    now = datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA)
    outside = now - timedelta(minutes=31)
    assert in_window(outside, now, 30) is False


def test_count_only_matches_the_same_account() -> None:
    now = datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA)
    history = _history_with([1, 2, 3], account_id="a1")
    assert feature_count_last_n_minutes(history, now, "a1", 30) == 3
    assert feature_count_last_n_minutes(history, now, "a2", 30) == 0


def test_count_respects_the_window() -> None:
    now = datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA)
    history = _history_with([5, 10, 45])
    assert feature_count_last_n_minutes(history, now, "a1", 30) == 2


def test_current_event_does_not_count_itself() -> None:
    """History holds only past events, so the current one is never counted."""
    now = datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA)
    history = _history_with([0])
    assert feature_count_last_n_minutes(history, now, "a1", 30) == 1


def test_seen_matches_the_right_index() -> None:
    history = History()
    history.record(
        HistoryEntry(ts=datetime.now(DHAKA), type="TRANSFER", account_id="a1", device_id="d1", card_id="c1", payee_id="p1")
    )
    assert history.seen("device", "d1") is True
    assert history.seen("card", "d1") is False
    assert history.seen("payee", "p1") is True
    assert history.seen("account", "unknown") is False
