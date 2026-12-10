"""Window edges, key matching, and the f.* features."""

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
        HistoryEntry(
            ts=datetime.now(DHAKA),
            type="TRANSFER",
            account_id="a1",
            device_id="d1",
            card_id="c1",
            payee_id="p1",
        )
    )
    assert history.seen("device", "d1") is True
    assert history.seen("card", "d1") is False
    assert history.seen("payee", "p1") is True
    assert history.seen("account", "unknown") is False


def test_minutes_since_the_latest_sim_swap() -> None:
    now = datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA)
    history = History()
    history.record(
        HistoryEntry(
            ts=now - timedelta(minutes=15),
            type="SIM_SWAP",
            customer_id="c1",
        )
    )
    assert history.minutes_since_sim_swap("c1", now) == 15.0


def test_minutes_since_sim_swap_is_none_when_there_was_none() -> None:
    now = datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA)
    history = History()
    assert history.minutes_since_sim_swap("c1", now) is None


def test_failed_logins_are_counted_separately_from_successful_ones() -> None:
    now = datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA)
    history = History()
    for offset, success in ((5, False), (10, False), (20, True)):
        history.record(
            HistoryEntry(
                ts=now - timedelta(minutes=offset),
                type="LOGIN",
                customer_id="c1",
                success=success,
            )
        )
    assert history.count_in_window(
        history.customer_entries("c1"), now, 45, ("LOGIN",)
    ) == 3
    assert (
        history.count_in_window(
            (e for e in history.customer_entries("c1") if e.success is False),
            now,
            45,
            ("LOGIN",),
        )
        == 2
    )


def test_outgoing_payments_are_counted_by_rail_type() -> None:
    now = datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA)
    history = History()
    for offset, type_ in ((5, "TRANSFER"), (8, "MFS_CASH_OUT"), (30, "LOGIN")):
        history.record(
            HistoryEntry(
                ts=now - timedelta(minutes=offset),
                type=type_,
                account_id="a1",
            )
        )
    assert (
        history.count_in_window(
            history.account_entries("a1"), now, 10, ("TRANSFER", "MFS_CASH_OUT")
        )
        == 2
    )
