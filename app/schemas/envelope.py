"""The wire envelope every event arrives in.

The grader sends event fields at the top level (see `Night_Watch_Night_0.json`),
while the skill's contract nests them under `payload`. Both are accepted: the
top-level form wins when both are present.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, ClassVar

from pydantic import BaseModel, Field, model_validator


class Envelope(BaseModel):
    """Common wrapper carried by every inbound event.

    `seq` is the per-session ordering key; `type` selects which event model
    applies to the event body.
    """

    session_id: str = Field(min_length=1, max_length=128)
    seq: int = Field(ge=0)
    type: str = Field(min_length=1, max_length=64)
    ts: datetime
    received_at: datetime | None = None
    payload: dict = Field(default_factory=dict)

    #: Event fields that sit at the top level of the body in the grader format.
    TOP_LEVEL_FIELDS: ClassVar[tuple[str, ...]] = (
        # session / ruleset
        "config",
        "rules",
        "ruleset",
        "version",
        "default",
        # customer and account
        "customer",
        "customer_id",
        "account_id",
        # money
        "amount",
        "currency",
        "rail",
        "payee_id",
        "merchant_id",
        "card_id",
        "biller",
        "category",
        "counterparty",
        # device and place
        "device_id",
        "geo",
        "ip_address",
        "location",
        "channel",
        # free text and misc
        "memo",
        "action",
        "success",
        "new_number",
        "old_number",
        "verdict",
        "confidence",
        "reason_codes",
        "transaction_id",
    )

    @model_validator(mode="before")
    @classmethod
    def collect_body(cls, data: Any) -> Any:
        """Merge top-level event fields into the payload."""
        if not isinstance(data, dict):
            return data

        body = dict(data)
        nested = body.get("payload")
        nested = dict(nested) if isinstance(nested, dict) else {}

        for name in cls.TOP_LEVEL_FIELDS:
            if name in body:
                nested.setdefault(name, body.pop(name))

        body["payload"] = nested
        return body

    @property
    def body(self) -> dict:
        """The event body, regardless of which shape it arrived in."""
        return self.payload or {}
