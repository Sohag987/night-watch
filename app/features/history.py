"""Indexes of past events, by account, card, device and payee."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable


@dataclass
class HistoryEntry:
    """One event recorded in the session history."""

    ts: datetime
    type: str
    account_id: str | None = None
    amount: float = 0.0
    card_id: str | None = None
    device_id: str | None = None
    payee_id: str | None = None
    merchant_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


class History:
    """Past events for one session, indexed for fast lookup."""

    def __init__(self) -> None:
        self.entries: list[HistoryEntry] = []
        self.by_account: dict[str, list[HistoryEntry]] = {}
        self.by_card: dict[str, list[HistoryEntry]] = {}
        self.by_device: dict[str, list[HistoryEntry]] = {}
        self.by_payee: dict[str, list[HistoryEntry]] = {}

    def record(self, entry: HistoryEntry) -> None:
        """Append an event to the history and all applicable indexes."""
        self.entries.append(entry)
        self._index(self.by_account, entry.account_id, entry)
        self._index(self.by_card, entry.card_id, entry)
        self._index(self.by_device, entry.device_id, entry)
        self._index(self.by_payee, entry.payee_id, entry)

    @staticmethod
    def _index(index: dict[str, list[HistoryEntry]], key: str | None, entry: HistoryEntry) -> None:
        if not key:
            return
        index.setdefault(key, []).append(entry)

    def account_entries(self, account_id: str | None) -> list[HistoryEntry]:
        """Every event recorded against `account_id`."""
        if not account_id:
            return []
        return list(self.by_account.get(account_id, []))

    def card_entries(self, card_id: str | None) -> list[HistoryEntry]:
        return list(self.by_card.get(card_id, [])) if card_id else []

    def device_entries(self, device_id: str | None) -> list[HistoryEntry]:
        return list(self.by_device.get(device_id, [])) if device_id else []

    def payee_entries(self, payee_id: str | None) -> list[HistoryEntry]:
        return list(self.by_payee.get(payee_id, [])) if payee_id else []

    def seen(self, index_name: str, key: str | None) -> bool:
        """True when `key` was already seen in the named index."""
        index = {
            "account": self.by_account,
            "card": self.by_card,
            "device": self.by_device,
            "payee": self.by_payee,
        }.get(index_name, {})
        if not key:
            return False
        return bool(index.get(key))

    def all_entries(self) -> Iterable[HistoryEntry]:
        return iter(self.entries)
