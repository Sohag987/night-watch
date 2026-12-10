"""The wire envelope every event arrives in."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class Envelope(BaseModel):
    """Common wrapper carried by every inbound event.

    `seq` is the per-session ordering key; `type` selects which event model
    applies to `payload`.
    """

    session_id: str = Field(min_length=1, max_length=128)
    seq: int = Field(ge=0)
    type: str = Field(min_length=1, max_length=64)
    ts: datetime
    received_at: datetime | None = None
    payload: dict = Field(default_factory=dict)
