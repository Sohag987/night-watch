"""The keyword table: every fact and feature a rule may reference.

A keyword maps to a dotted name, the kind of value it holds, and a short
description. The table is the contract between the rule compiler (which tells
the model what it may reference) and the feature engine (which computes the
values).

Three families of name appear in the Rule Language:

- `f.*` — computed from the session history (`f.failed_logins_45m`).
- `event.*` — read straight off the current event (`event.amount`).
- Bare names — facts about the world (`counterparty.is_new`).

The `f.*` name carries its own window size: `f.out_count_10m` counts outgoing
payments in the last 10 minutes. A rule may also name its own window, and the
engine honours that when the rule asks for it.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Keyword:
    """One addressable value in the rule language."""

    name: str
    kind: str  # "event" | "feature" | "fact"
    description: str = ""
    #: For `f.*` keywords: the window size in minutes baked into the name.
    window_minutes: int | None = None
    #: For `f.*` keywords: what the feature counts.
    counts: str | None = None
    #: The event types that count towards this feature.
    event_types: tuple[str, ...] = field(default_factory=tuple)


#: Facts read directly off the current event.
EVENT_KEYWORDS: tuple[Keyword, ...] = (
    Keyword("event.amount", "event", "Amount of the transaction"),
    Keyword("event.currency", "event", "Currency of the transaction"),
    Keyword("event.rail", "event", "Payment rail"),
    Keyword("event.geo", "event", "Geography of the event"),
    Keyword("event.memo", "event", "Free-text memo"),
    Keyword("event.account_id", "event", "Account identifier"),
    Keyword("event.device_id", "event", "Device identifier"),
    Keyword("event.customer_id", "event", "Customer identifier"),
    Keyword("event.type", "event", "Event type"),
)

#: Facts about the world that are neither on the event nor a window count.
FACT_KEYWORDS: tuple[Keyword, ...] = (
    Keyword(
        "counterparty.is_new",
        "fact",
        "True when the counterparty has never been paid before",
    ),
    Keyword(
        "customer.avg_monthly_out",
        "fact",
        "The customer's average monthly outgoing amount",
    ),
    Keyword(
        "customer.account_age_days",
        "fact",
        "Age of the account in days",
    ),
    Keyword(
        "customer.last_active_days",
        "fact",
        "Days since the customer was last active",
    ),
    Keyword("customer.home_geo", "fact", "The customer's home geography"),
    Keyword("customer.segment", "fact", "The customer's segment"),
    Keyword(
        "account.frozen",
        "fact",
        "True when the account is frozen",
    ),
    Keyword("account.balance", "fact", "Current available balance"),
    Keyword(
        "device.is_new",
        "fact",
        "True when the device has never been seen before",
    ),
    Keyword(
        "card.is_new",
        "fact",
        "True when the card has never been seen before",
    ),
    Keyword("txn.hour", "fact", "The hour of day in Dhaka"),
    Keyword("txn.dow", "fact", "The day of week in Dhaka, Monday is 0"),
    Keyword("txn.is_weekend", "fact", "True on Friday or Saturday in Dhaka"),
    Keyword(
        "txn.amount_pct_of_monthly_avg",
        "fact",
        "The amount as a percentage of the monthly average",
    ),
)

#: Features computed over the session history. The window size and the thing
#: being counted are both baked into the keyword name.
FEATURE_KEYWORDS: tuple[Keyword, ...] = (
    Keyword(
        "f.mins_since_sim_swap",
        "feature",
        "Minutes since the customer's latest SIM swap",
        counts="mins_since_sim_swap",
    ),
    Keyword(
        "f.failed_logins_45m",
        "feature",
        "Failed logins by the same customer in the last 45 minutes",
        window_minutes=45,
        counts="failed_logins",
        event_types=("LOGIN",),
    ),
    Keyword(
        "f.out_count_10m",
        "feature",
        "Outgoing payments by the account in the last 10 minutes",
        window_minutes=10,
        counts="out_count",
        event_types=(
            "TRANSFER",
            "MFS_CASH_OUT",
            "CARD_PAYMENT",
            "BILL_PAYMENT",
            "PAYOUT",
        ),
    ),
    Keyword(
        "f.logins_45m",
        "feature",
        "Logins by the same customer in the last 45 minutes",
        window_minutes=45,
        counts="logins",
        event_types=("LOGIN",),
    ),
    Keyword(
        "f.txn_count_10m",
        "feature",
        "Transactions by the account in the last 10 minutes",
        window_minutes=10,
        counts="txn_count",
        event_types=(
            "TRANSFER",
            "MFS_CASH_OUT",
            "CARD_PAYMENT",
            "BILL_PAYMENT",
            "PAYOUT",
            "ATM_CASH_OUT",
            "MERCHANT_PAYMENT",
        ),
    ),
)

ALL_KEYWORDS: tuple[Keyword, ...] = EVENT_KEYWORDS + FACT_KEYWORDS + FEATURE_KEYWORDS

KEYWORD_BY_NAME: dict[str, Keyword] = {kw.name: kw for kw in ALL_KEYWORDS}

#: Kept under the old name so existing imports keep working.
FIELD_KEYWORDS = EVENT_KEYWORDS


def keyword_names() -> list[str]:
    """Every addressable keyword name, sorted."""
    return sorted(KEYWORD_BY_NAME)


def keyword_reference() -> str:
    """The keyword table as text, for the rule compiler's prompt."""
    lines: list[str] = []
    for group, title in (
        (EVENT_KEYWORDS, "event.* — read off the current event"),
        (FACT_KEYWORDS, "facts — about the world"),
        (FEATURE_KEYWORDS, "f.* — computed from the session history"),
    ):
        lines.append(f"{title}:")
        for kw in group:
            detail = kw.description
            if kw.window_minutes is not None:
                detail += f" (window: {kw.window_minutes} minutes)"
            lines.append(f"  {kw.name} — {detail}")
        lines.append("")
    return "\n".join(lines).strip()


def resolve_phrase(phrase: str) -> Keyword | None:
    """Find the keyword a natural-language phrase refers to.

    Matching is longest-phrase-first, and reversed word order counts too, so
    "the payee is new" and "new payee" both resolve to `counterparty.is_new`.
    """
    needle = " ".join(phrase.lower().split())
    best: Keyword | None = None
    best_len = 0

    for kw in ALL_KEYWORDS:
        for candidate in _phrases_of(kw):
            if candidate in needle and len(candidate) > best_len:
                best = kw
                best_len = len(candidate)
                break

    if best is not None:
        return best

    for kw in ALL_KEYWORDS:
        for candidate in _phrases_of(kw):
            words = candidate.split()
            if len(words) < 2:
                continue
            reversed_form = " ".join(reversed(words))
            if reversed_form in needle and len(candidate) > best_len:
                best = kw
                best_len = len(candidate)

    return best


def _phrases_of(kw: Keyword) -> tuple[str, ...]:
    """The English phrases that point at `kw`."""
    tail = kw.name.split(".", 1)[1]
    return (kw.name, tail, tail.replace("_", " "))
