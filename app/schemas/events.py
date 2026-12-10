"""One Pydantic model per event type."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class TransferEvent(BaseModel):
    """Money leaving an account."""

    account_id: str
    amount: float = Field(ge=0)
    currency: str = "BDT"
    payee_id: str | None = None
    card_id: str | None = None
    device_id: str | None = None
    channel: str | None = None
    merchant_category: str | None = None


class LoginEvent(BaseModel):
    """A customer authenticating."""

    account_id: str
    device_id: str | None = None
    ip_address: str | None = None
    success: bool = True
    location: str | None = None


class CardEvent(BaseModel):
    """A card-level action such as a new card or a PIN change."""

    account_id: str
    card_id: str
    action: str
    device_id: str | None = None


class PayoutEvent(BaseModel):
    """An outbound payout to a payee."""

    account_id: str
    payee_id: str
    amount: float = Field(ge=0)
    currency: str = "BDT"
    device_id: str | None = None


class MerchantEvent(BaseModel):
    """A merchant side-of-ledger observation."""

    account_id: str
    merchant_id: str
    amount: float = Field(ge=0)
    category: str | None = None


#: Maps the `type` field of an envelope to the model that validates its payload.
EVENT_MODELS: dict[str, type[BaseModel]] = {
    "TRANSFER": TransferEvent,
    "LOGIN": LoginEvent,
    "CARD": CardEvent,
    "PAYOUT": PayoutEvent,
    "MERCHANT": MerchantEvent,
}

#: Every event type the service understands.
EVENT_TYPES = tuple(EVENT_MODELS)


class UnknownEventPayload(BaseModel):
    """Fallback for a `type` we do not model; the payload is passed through."""

    model_config = {"extra": "allow"}

    def model_extra(self) -> dict[str, Any]:
        return self.__pydantic_extra__ or {}


def event_model_for(type_name: str) -> type[BaseModel] | None:
    """Return the payload model for `type_name`, or None when unmodelled."""
    return EVENT_MODELS.get(type_name)
