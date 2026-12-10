"""The keyword table, as code.

Every fact and feature the rule language can reference lives here. A keyword
maps to a dotted name (`txn.amount`), the function that produces it, and the
phrase variants an English rule may use for it.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Keyword:
    """One addressable value in the rule language."""

    name: str
    kind: str  # "field" | "feature" | "builtin"
    description: str = ""
    phrases: tuple[str, ...] = field(default_factory=tuple)


#: Built-in facts that are computed rather than read off the event payload.
BUILTIN_KEYWORDS: tuple[Keyword, ...] = (
    Keyword("txn.hour", "builtin", "Dhaka hour of the transaction", ("hour", "txn hour")),
    Keyword(
        "counterparty.is_new",
        "builtin",
        "True when the payee has never been seen before",
        ("new payee", "new counterparty", "counterparty is new"),
    ),
    Keyword(
        "txn.amount_pct_of_monthly_avg",
        "builtin",
        "Transaction amount as a percentage of the monthly average",
        ("percentage of monthly average", "percent of monthly average"),
    ),
    Keyword("txn.dow", "builtin", "Day of week in Dhaka", ("day of week",)),
    Keyword("txn.is_weekend", "builtin", "True on Friday/Saturday in Dhaka", ("weekend",)),
)

#: Facts read directly from the event payload.
FIELD_KEYWORDS: tuple[Keyword, ...] = (
    Keyword("txn.amount", "field", "Amount of the transaction", ("amount",)),
    Keyword("txn.currency", "field", "Currency of the transaction", ("currency",)),
    Keyword("txn.channel", "field", "Channel used", ("channel",)),
    Keyword("txn.merchant_category", "field", "Merchant category", ("merchant category", "category")),
    Keyword("txn.payee_id", "field", "Payee identifier", ("payee",)),
    Keyword("txn.card_id", "field", "Card identifier", ("card",)),
    Keyword("txn.device_id", "field", "Device identifier", ("device",)),
    Keyword("txn.account_id", "field", "Account identifier", ("account",)),
    Keyword("txn.type", "field", "Event type", ("event type",)),
)

#: Features computed over the session history.
FEATURE_KEYWORDS: tuple[Keyword, ...] = (
    Keyword(
        "history.count_last_n_minutes",
        "feature",
        "Count of matching events in the last N minutes",
        ("count in last n minutes", "count last n minutes", "number of events in the last n minutes"),
    ),
    Keyword(
        "history.amount_sum_last_n_minutes",
        "feature",
        "Sum of amounts in the last N minutes",
        ("sum in last n minutes", "total amount in the last n minutes"),
    ),
    Keyword(
        "history.count_last_n_hours",
        "feature",
        "Count of matching events in the last N hours",
        ("count in last n hours",),
    ),
    Keyword(
        "account.balance",
        "feature",
        "Current available balance of the account",
        ("balance", "available balance"),
    ),
    Keyword(
        "account.frozen",
        "feature",
        "True when the account is frozen",
        ("frozen", "account is frozen"),
    ),
    Keyword(
        "account.held_amount",
        "feature",
        "Amount currently held on the account",
        ("held amount", "held"),
    ),
    Keyword(
        "device.is_new",
        "feature",
        "True when the device has never been seen before",
        ("new device",),
    ),
    Keyword(
        "card.is_new",
        "feature",
        "True when the card has never been seen before",
        ("new card",),
    ),
    Keyword(
        "payee.is_new",
        "feature",
        "True when the payee has never been seen before",
        ("new payee",),
    ),
)

ALL_KEYWORDS: tuple[Keyword, ...] = BUILTIN_KEYWORDS + FIELD_KEYWORDS + FEATURE_KEYWORDS

KEYWORD_BY_NAME: dict[str, Keyword] = {kw.name: kw for kw in ALL_KEYWORDS}


def keyword_names() -> list[str]:
    """Every addressable keyword name, sorted."""
    return sorted(KEYWORD_BY_NAME)


def resolve_phrase(phrase: str) -> Keyword | None:
    """Find the keyword a natural-language phrase refers to.

    Matching is longest-phrase-first so "new payee" wins over "payee".
    """
    needle = " ".join(phrase.lower().split())
    best: Keyword | None = None
    best_len = 0
    for kw in ALL_KEYWORDS:
        for candidate in kw.phrases:
            if candidate in needle and len(candidate) > best_len:
                best = kw
                best_len = len(candidate)
    return best
