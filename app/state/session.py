"""The per-session state: config, accounts, rules, history and seq cursor."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.features.history import History, HistoryEntry
from app.rules.ast import CompiledRule
from app.schemas.config import SessionStartConfig
from app.state.ledger import Ledger


@dataclass
class Session:
    """Everything known about one night of activity."""

    session_id: str
    config: SessionStartConfig = field(default_factory=SessionStartConfig)
    ledger: Ledger = field(default_factory=Ledger)
    history: History = field(default_factory=History)
    rules: list[CompiledRule] = field(default_factory=list)
    started: bool = False
    started_at: datetime | None = None
    last_seq: int = -1
    #: Responses already produced, keyed by seq — used for duplicate replay.
    responses: dict[int, Any] = field(default_factory=dict)
    #: Payloads already processed, keyed by seq — used for duplicate detection.
    payloads: dict[int, str] = field(default_factory=dict)

    def start(self, config: SessionStartConfig, rules: list[CompiledRule]) -> None:
        """Apply the SESSION_START payload and install the compiled rules."""
        self.config = config
        self.rules = rules
        capacity = config.hold_capacity_per_hour
        if capacity is not None:
            self.ledger.hold_capacity_per_hour = capacity
        for account in config.accounts:
            self.ledger.add_account(
                account_id=account.account_id,
                balance=account.balance,
                currency=account.currency,
                monthly_avg_amount=account.monthly_avg_amount,
                monthly_avg_count=account.monthly_avg_count,
                tags=account.tags,
            )
        self.started = True

    def account_state(self, account_id: str | None):
        """The ledger state for `account_id`, or None."""
        if not account_id:
            return None
        return self.ledger.get(account_id)

    def record_event(
        self,
        ts: datetime,
        event_type: str,
        payload: dict[str, Any],
    ) -> HistoryEntry:
        """Add an event to the history and its indexes."""
        counterparty = payload.get("counterparty") or {}
        customer = payload.get("customer") or {}
        entry = HistoryEntry(
            ts=ts,
            type=event_type,
            account_id=payload.get("account_id"),
            amount=float(payload.get("amount") or 0.0),
            card_id=payload.get("card_id"),
            device_id=payload.get("device_id"),
            payee_id=counterparty.get("account_id") or payload.get("payee_id"),
            merchant_id=payload.get("merchant_id"),
            customer_id=customer.get("id") or payload.get("customer_id"),
            geo=payload.get("geo"),
            success=payload.get("success"),
            new_number=payload.get("new_number"),
            payload=dict(payload),
        )
        self.history.record(entry)
        return entry

    def is_duplicate(self, seq: int, fingerprint: str) -> bool:
        """True when this seq was already seen with the same payload."""
        return self.payloads.get(seq) == fingerprint
