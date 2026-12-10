"""The sequencer holds early events and releases them in seq order."""

from __future__ import annotations

from app.ingest.sequencer import Sequencer


def test_the_first_event_starts_the_night() -> None:
    """A night that starts at seq 5 does not wait for seq 0."""
    sequencer = Sequencer()
    ready, accepted = sequencer.offer(5, "e5", 0.0)
    assert accepted is True
    assert [event.seq for event in ready] == [5]
    assert sequencer.next_seq == 6


def test_an_in_order_event_is_released_immediately() -> None:
    sequencer = Sequencer()
    sequencer.offer(1, "e1", 0.0)
    ready, accepted = sequencer.offer(2, "e2", 0.0)
    assert accepted is True
    assert [event.seq for event in ready] == [2]


def test_an_early_event_is_buffered() -> None:
    """Seq 4 arriving before seq 3 waits for seq 3."""
    sequencer = Sequencer()
    sequencer.offer(1, "e1", 0.0)
    sequencer.offer(2, "e2", 0.0)

    ready, accepted = sequencer.offer(4, "e4", 0.0)
    assert accepted is True
    assert ready == []
    assert sorted(sequencer.pending) == [4]
    assert sequencer.lowest_pending() == 4


def test_the_buffer_is_drained_when_the_gap_fills() -> None:
    """Seq 3 arriving releases both seq 3 and the waiting seq 4."""
    sequencer = Sequencer()
    sequencer.offer(1, "e1", 0.0)
    sequencer.offer(2, "e2", 0.0)
    sequencer.offer(4, "e4", 0.0)

    ready, _ = sequencer.offer(3, "e3", 0.0)
    assert [event.seq for event in ready] == [3, 4]
    assert sequencer.is_empty()
    assert sequencer.next_seq == 5


def test_an_event_older_than_the_cursor_is_rejected() -> None:
    sequencer = Sequencer()
    sequencer.offer(1, "e1", 0.0)
    sequencer.offer(2, "e2", 0.0)
    ready, accepted = sequencer.offer(2, "e2-again", 0.0)
    assert accepted is False
    assert ready == []


def test_skipping_a_gap_releases_what_follows() -> None:
    """A lost seq is given up on and the rest of the night continues."""
    sequencer = Sequencer()
    sequencer.offer(1, "e1", 0.0)
    sequencer.offer(3, "e3", 0.0)
    assert sorted(sequencer.pending) == [3]

    ready = sequencer.skip(2)
    assert [event.seq for event in ready] == [3]
    assert 2 in sequencer.skipped
    assert sequencer.is_empty()


def test_force_release_drains_everything_in_order() -> None:
    sequencer = Sequencer()
    sequencer.offer(1, "e1", 0.0)
    sequencer.offer(4, "e4", 0.0)
    sequencer.offer(3, "e3", 0.0)
    ready = sequencer.force_release_all()
    assert [event.seq for event in ready] == [3, 4]
    assert sequencer.is_empty()
