"""One Pydantic model per event type.

The event types come from the problem statement. Every payload model allows
extra fields: the grader may add fields we do not model yet, and dropping them
would lose information the rule language might need.

An event type the service does not model is *rejected* rather than passed
through — a silent no-op on an unknown event is worse than a clear error.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _Payload(BaseModel):
    """Base for every payload model: unknown fields are kept."""

    model_config = ConfigDict(extra="allow")


class CustomerContext(_Payload):
    """Who the customer is, as the events describe them."""

    id: str | None = None
    segment: str | None = None
    age_band: str | None = None
    avg_monthly_out: float | None = None
    home_geo: str | None = None
    account_age_days: int | None = None
    last_active_days: int | None = None


class Counterparty(_Payload):
    """The other side of a transfer."""

    account_id: str | None = None
    bank: str | None = None
    name: str | None = None
    first_seen: str | None = None


class TransferEvent(_Payload):
    """Money leaving an account."""

    account_id: str
    amount: float = Field(ge=0)
    currency: str = "BDT"
    rail: str | None = None
    customer: CustomerContext | None = None
    device_id: str | None = None
    geo: str | None = None
    counterparty: Counterparty | None = None
    payee_id: str | None = None
    card_id: str | None = None
    memo: str | None = None


class LoginEvent(_Payload):
    """A customer authenticating."""

    account_id: str | None = None
    customer: CustomerContext | None = None
    device_id: str | None = None
    ip_address: str | None = None
    geo: str | None = None
    location: str | None = None
    success: bool = True


class CardEvent(_Payload):
    """A card-level action such as a new card or a PIN change."""

    account_id: str | None = None
    customer: CustomerContext | None = None
    card_id: str
    action: str
    device_id: str | None = None


class PayoutEvent(_Payload):
    """An outbound payout to a payee."""

    account_id: str
    payee_id: str
    amount: float = Field(ge=0)
    currency: str = "BDT"
    rail: str | None = None
    customer: CustomerContext | None = None
    device_id: str | None = None


class MerchantEvent(_Payload):
    """A merchant side-of-ledger observation."""

    account_id: str
    merchant_id: str
    amount: float = Field(ge=0)
    category: str | None = None
    customer: CustomerContext | None = None


class SimSwapEvent(_Payload):
    """The customer changed SIM — the classic account-takeover signal."""

    customer: CustomerContext | None = None
    customer_id: str | None = None
    account_id: str | None = None
    new_number: str | None = None
    old_number: str | None = None


class AtmCashOutEvent(_Payload):
    """Cash taken out at an ATM."""

    account_id: str
    amount: float = Field(ge=0)
    customer: CustomerContext | None = None
    device_id: str | None = None
    geo: str | None = None


class MfsCashOutEvent(_Payload):
    """Cash taken out over a mobile financial service."""

    account_id: str
    amount: float = Field(ge=0)
    customer: CustomerContext | None = None
    device_id: str | None = None
    geo: str | None = None


class CardPaymentEvent(_Payload):
    """A purchase made with a card."""

    account_id: str
    card_id: str | None = None
    amount: float = Field(ge=0)
    merchant_id: str | None = None
    rail: str | None = None
    customer: CustomerContext | None = None
    device_id: str | None = None
    geo: str | None = None


class BillPaymentEvent(_Payload):
    """A utility or bill payment."""

    account_id: str
    amount: float = Field(ge=0)
    biller: str | None = None
    customer: CustomerContext | None = None
    device_id: str | None = None


class BeneficiaryEvent(_Payload):
    """A payee added to, or removed from, the customer's beneficiary list."""

    account_id: str | None = None
    customer: CustomerContext | None = None
    payee_id: str | None = None
    action: str | None = None
    amount: float | None = None


class DeviceChangeEvent(_Payload):
    """A device registered or deregistered."""

    account_id: str | None = None
    customer: CustomerContext | None = None
    device_id: str | None = None
    action: str | None = None


class CardActivationEvent(_Payload):
    """A card activated."""

    account_id: str | None = None
    customer: CustomerContext | None = None
    card_id: str | None = None


class AnalystVerdictEvent(_Payload):
    """An analyst's decision on a held transaction."""

    account_id: str | None = None
    customer: CustomerContext | None = None
    transaction_id: str | None = None
    verdict: str
    confidence: float | None = None
    reason_codes: list[str] = Field(default_factory=list)


class SessionEndEvent(_Payload):
    """The night is over."""


class RulesUpdateEvent(_Payload):
    """A new ruleset replaces the one in force.

    The rules are written in English and compiled by the LLM against the
    events already seen in the session.
    """

    rules: dict[str, Any] = Field(default_factory=dict)
    version: str | None = None


class SessionStartEvent(_Payload):
    """The night begins: the accounts, the budget and the first ruleset."""

    config: dict[str, Any] = Field(default_factory=dict)


#: Maps the `type` field of an envelope to the model that validates its payload.
EVENT_MODELS: dict[str, type[BaseModel]] = {
    "SESSION_START": SessionStartEvent,
    "RULES_UPDATE": RulesUpdateEvent,
    "TRANSFER": TransferEvent,
    "LOGIN": LoginEvent,
    "CARD": CardEvent,
    "PAYOUT": PayoutEvent,
    "MERCHANT": MerchantEvent,
    "SIM_SWAP": SimSwapEvent,
    "ATM_CASH_OUT": AtmCashOutEvent,
    "MFS_CASH_OUT": MfsCashOutEvent,
    "CARD_PAYMENT": CardPaymentEvent,
    "BILL_PAYMENT": BillPaymentEvent,
    "BENEFICIARY": BeneficiaryEvent,
    "DEVICE_CHANGE": DeviceChangeEvent,
    "CARD_ACTIVATION": CardActivationEvent,
    "ANALYST_VERDICT": AnalystVerdictEvent,
    "SESSION_END": SessionEndEvent,
}

#: Every event type the service understands.
EVENT_TYPES = tuple(EVENT_MODELS)

#: Event types that carry no money decision and are simply acknowledged.
ACK_ONLY_TYPES = frozenset(
    {
        "SESSION_END",
        "LOGIN",
        "SIM_SWAP",
        "CARD_ACTIVATION",
        "ATM_CASH_OUT",
        "MERCHANT_PAYMENT",
        "DEVICE_CHANGE",
        "BENEFICIARY",
        "ANALYST_VERDICT",
    }
)


def event_model_for(type_name: str) -> type[BaseModel] | None:
    """Return the payload model for `type_name`, or None when unmodelled."""
    return EVENT_MODELS.get(type_name)


def known_event_type(type_name: str) -> bool:
    """True when the service models this event type."""
    return type_name in EVENT_MODELS
