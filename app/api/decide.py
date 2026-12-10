"""POST /decide — parse the envelope and dispatch by type."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import ValidationError

from app.errors import BadRequestError, UnprocessableEventError
from app.ingest.gap_timer import GapTimer
from app.ingest.sequencer import Sequencer
from app.pipeline.pipeline import run_pipeline, start_session, update_rules
from app.schemas.envelope import Envelope
from app.schemas.response import DecisionResponse
from app.state.registry import SessionRegistry, registry as default_registry
from app.state.session import Session

router = APIRouter(tags=["decide"])


def get_registry() -> SessionRegistry:
    """Dependency that yields the session registry."""
    return default_registry


#: Per-session ingest machinery, kept outside the Session dataclass because it
#: is about delivery order rather than business state.
_sequencers: dict[str, Sequencer] = {}
_gap_timers: dict[str, GapTimer] = {}


def _sequencer_for(session_id: str) -> Sequencer:
    """The sequencer for a session, creating one when needed."""
    if session_id not in _sequencers:
        _sequencers[session_id] = Sequencer()
    return _sequencers[session_id]


def _gap_timer_for(session_id: str) -> GapTimer:
    """The gap timer for a session, creating one when needed."""
    if session_id not in _gap_timers:
        _gap_timers[session_id] = GapTimer()
    return _gap_timers[session_id]


def reset_ingest_state() -> None:
    """Drop the per-session sequencers and gap timers."""
    _sequencers.clear()
    _gap_timers.clear()


def _parse_envelope(raw: Any) -> Envelope:
    """Validate the raw request body into an Envelope."""
    if isinstance(raw, Envelope):
        return raw
    if not isinstance(raw, dict):
        raise BadRequestError("Request body must be a JSON object")
    try:
        return Envelope.model_validate(raw)
    except ValidationError as exc:
        raise BadRequestError(f"Invalid envelope: {exc}") from exc


def _process(session: Session, envelope: Envelope) -> DecisionResponse:
    """Run one event through the pipeline for its session."""
    if envelope.type == "SESSION_START":
        return start_session(session, envelope)
    if envelope.type == "RULES_UPDATE":
        return update_rules(session, envelope)
    return run_pipeline(session, envelope)


@router.post("/decide", response_model=DecisionResponse, status_code=200)
def decide(
    request: Request,
    envelope: Envelope,
    registry: SessionRegistry = Depends(get_registry),
) -> DecisionResponse:
    """Accept one event and return the decision for it."""
    session = registry.get_or_create(envelope.session_id)
    lock = registry.lock_for(envelope.session_id)
    sequencer = _sequencer_for(envelope.session_id)
    gap_timer = _gap_timer_for(envelope.session_id)

    with lock:
        cached = session.responses.get(envelope.seq)
        if cached is not None and envelope.seq in session.payloads:
            from app.ingest.dedup import fingerprint

            stored = session.payloads[envelope.seq]
            if stored != fingerprint(envelope.payload or {}):
                raise UnprocessableEventError(
                    f"seq {envelope.seq} was already processed with a different payload"
                )
            return cached.model_copy(update={"duplicate": True})

        if not session.started and envelope.type != "SESSION_START":
            raise UnprocessableEventError(
                "Session has not started; a SESSION_START event must come first"
            )

        ready, accepted = sequencer.offer(envelope.seq, envelope, time.monotonic())
        if not accepted:
            raise UnprocessableEventError(
                f"seq {envelope.seq} is older than the session cursor"
            )

        if sequencer.lowest_pending() is not None:
            gap_timer.note_missing(sequencer.next_seq)
            gap_timer.note_evidence()

        response: DecisionResponse | None = None
        for pending in ready:
            processed = _process(session, pending.envelope)
            # A request may release several buffered events at once. The
            # caller asked about one seq, so answer with that seq's response.
            if processed.seq == envelope.seq:
                response = processed

        if response is None:
            if ready:
                # The request released other events; theirs are stored, and
                # this seq was processed as part of the same drain.
                response = session.responses.get(envelope.seq)
            else:
                response = DecisionResponse(
                    session_id=envelope.session_id,
                    seq=envelope.seq,
                    decision="ACK",
                    reason_codes=["DEFERRED"],
                    facts={},
                    explanation="Event is held until the missing sequence number arrives.",
                    timestamp=datetime.now(timezone.utc),
                    deferred=True,
                )

        return response
