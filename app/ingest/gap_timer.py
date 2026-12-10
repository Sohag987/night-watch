"""Give up on a lost `seq` once `gap_timeout_ms` has elapsed."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.config import GAP_TIMEOUT_MS


@dataclass
class GapTimer:
    """Tracks when a missing sequence number first went missing.

    The gap is only declared once the timeout has elapsed *and* a later event
    has actually arrived — otherwise a slow client would be punished for
    simply being slow.
    """

    timeout_ms: int = GAP_TIMEOUT_MS
    #: Sequence number that is missing.
    expected_seq: int = 0
    #: Monotonic timestamp when the gap was first noticed.
    started_at: float | None = None
    #: Set when a later event proves the gap is real.
    evidence: bool = False
    deadlines: dict[int, float] = field(default_factory=dict)

    def note_missing(self, expected_seq: int, now: float | None = None) -> None:
        """Record that `expected_seq` has not arrived yet."""
        moment = now if now is not None else time.monotonic()
        if self.started_at is None or expected_seq != self.expected_seq:
            self.expected_seq = expected_seq
            self.started_at = moment
            self.evidence = False

    def note_evidence(self, now: float | None = None) -> None:
        """A later event arrived, so the gap is real rather than just slow."""
        self.evidence = True
        if self.started_at is None:
            self.note_missing(self.expected_seq, now)

    def elapsed_ms(self, now: float | None = None) -> float:
        """How long the gap has been open, in milliseconds."""
        if self.started_at is None:
            return 0.0
        moment = now if now is not None else time.monotonic()
        return (moment - self.started_at) * 1000.0

    def expired(self, now: float | None = None) -> bool:
        """True when the gap should be given up on."""
        if self.started_at is None:
            return False
        if self.elapsed_ms(now) < self.timeout_ms:
            return False
        return self.evidence or self.timeout_ms == 0

    def reset(self) -> None:
        """Clear the tracked gap."""
        self.started_at = None
        self.evidence = False
        self.expected_seq = 0
