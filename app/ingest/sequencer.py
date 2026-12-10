"""Hold out-of-order events and release them in `seq` order."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PendingEvent:
    """An event waiting for its predecessors."""

    seq: int
    envelope: Any
    received_at: float


@dataclass
class Sequencer:
    """Buffers events until the next expected `seq` arrives.

    `next_seq` is the sequence number the session is waiting for. An event with
    `seq == next_seq` is released immediately; a later one is buffered; an
    earlier one is a duplicate and is dropped.
    """

    next_seq: int = 0
    pending: dict[int, PendingEvent] = field(default_factory=dict)
    #: Sequence numbers that were given up on because of a gap.
    skipped: set[int] = field(default_factory=set)
    #: True once the first event has been released.
    released: bool = False

    def offer(self, seq: int, envelope: Any, received_at: float) -> tuple[list[PendingEvent], bool]:
        """Offer an event to the sequencer.

        Returns the list of events ready to process (in seq order) and a flag
        saying whether the offered event was accepted.
        """
        if not self.pending and not self.released and seq > self.next_seq:
            # The night starts at its first seq, not at zero.
            self.next_seq = seq

        if seq < self.next_seq:
            return [], False

        if seq == self.next_seq:
            ready = [PendingEvent(seq=seq, envelope=envelope, received_at=received_at)]
            self.next_seq += 1
            ready.extend(self._drain_pending())
            self.released = True
            return ready, True

        self.pending[seq] = PendingEvent(seq=seq, envelope=envelope, received_at=received_at)
        return [], True

    def _drain_pending(self) -> list[PendingEvent]:
        """Release any buffered events that are now contiguous."""
        released: list[PendingEvent] = []
        while self.next_seq in self.pending:
            released.append(self.pending.pop(self.next_seq))
            self.next_seq += 1
        return released

    def skip(self, seq: int) -> list[PendingEvent]:
        """Give up on a missing `seq` and release what follows."""
        self.skipped.add(seq)
        self.next_seq = max(self.next_seq, seq + 1)
        return self._drain_pending()

    def force_release_all(self) -> list[PendingEvent]:
        """Release every buffered event, in seq order."""
        released = [self.pending[key] for key in sorted(self.pending)]
        self.pending.clear()
        if released:
            self.next_seq = max(self.next_seq, released[-1].seq + 1)
        return released

    def is_empty(self) -> bool:
        """True when nothing is buffered."""
        return not self.pending

    def lowest_pending(self) -> int | None:
        """The lowest buffered seq, or None when nothing is buffered."""
        return min(self.pending) if self.pending else None
