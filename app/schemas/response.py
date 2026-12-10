"""The decision response returned for every processed event."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class Decision(BaseModel):
    """The verdict for one event."""

    ALLOW = "ALLOW"
    HOLD = "HOLD"
    BLOCK = "BLOCK"

    #: Canonical decision values.
    VALUES = (ALLOW, HOLD, BLOCK)


class Facts(BaseModel):
    """Feature values that the rule engine read while deciding."""

    model_config = {"extra": "allow"}

    values: dict[str, Any] = Field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)


class DecisionResponse(BaseModel):
    """The full response body for `POST /decide`."""

    session_id: str
    seq: int
    decision: str
    reason_codes: list[str] = Field(default_factory=list)
    facts: dict[str, Any] = Field(default_factory=dict)
    explanation: str = ""
    rule_id: str | None = None
    amount: float | None = None
    account_id: str | None = None
    timestamp: datetime
    duplicate: bool = False
    deferred: bool = False
    gap_filled: bool = False
    analyst_verdict: dict[str, Any] | None = None
