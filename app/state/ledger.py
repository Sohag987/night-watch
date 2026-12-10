"""Balances, holds, freezes and per-hour hold capacity."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.config import DEFAULT_HOLD_CAPACITY, DHAKA_TZ


@dataclass
class AccountState:
    """The ledger view of one account."""

    account_id: str
    balance: float = 0.0
    currency: str = "BDT"
    held_amount: float = 0.0
    frozen: bool = False
    monthly_avg_amount: float | None = None
    monthly_avg_count: int | None = None
    tags: list[str] = field(default_factory=list)

    @property
    def available_balance(self) -> float:
        """Balance not already held."""
        return round(self.balance - self.held_amount, 6)


class Ledger:
    """Tracks balances and holds for every account in a session."""

    def __init__(self, hold_capacity_per_hour: float = DEFAULT_HOLD_CAPACITY) -> None:
        self.accounts: dict[str, AccountState] = {}
        self.hold_capacity_per_hour = hold_capacity_per_hour
        self.holds_per_hour: dict[int, float] = {}

    # -- accounts ------------------------------------------------------------

    def add_account(
        self,
        account_id: str,
        balance: float = 0.0,
        currency: str = "BDT",
        monthly_avg_amount: float | None = None,
        monthly_avg_count: int | None = None,
        tags: list[str] | None = None,
    ) -> AccountState:
        """Register an account with the ledger."""
        state = AccountState(
            account_id=account_id,
            balance=balance,
            currency=currency,
            monthly_avg_amount=monthly_avg_amount,
            monthly_avg_count=monthly_avg_count,
            tags=list(tags or []),
        )
        self.accounts[account_id] = state
        return state

    def get(self, account_id: str) -> AccountState | None:
        """The account state, or None when the account is unknown."""
        return self.accounts.get(account_id)

    # -- balances ------------------------------------------------------------

    def debit(self, account_id: str, amount: float) -> bool:
        """Take `amount` from the account; False when funds are short."""
        state = self.accounts.get(account_id)
        if state is None or state.frozen:
            return False
        if state.available_balance < amount:
            return False
        state.balance = round(state.balance - amount, 6)
        return True

    def credit(self, account_id: str, amount: float) -> None:
        """Add `amount` to the account."""
        state = self.accounts.get(account_id)
        if state is None:
            return
        state.balance = round(state.balance + amount, 6)

    # -- holds ---------------------------------------------------------------

    def hold(self, account_id: str, amount: float, moment: datetime) -> bool:
        """Place a hold; False when funds or hourly capacity are short.

        The capacity is a count of holds per Dhaka hour, not a Taka amount: a
        night may hold at most `hold_capacity_per_hour` transactions in an
        hour, and the analyst queue behind them is what runs out.
        """
        state = self.accounts.get(account_id)
        if state is None or state.frozen:
            return False
        if state.available_balance < amount:
            return False
        hour = self._dhaka_hour(moment)
        used = self.holds_per_hour.get(hour, 0.0)
        if used + 1 > self.hold_capacity_per_hour:
            return False
        state.held_amount = round(state.held_amount + amount, 6)
        self.holds_per_hour[hour] = round(used + 1, 6)
        return True

    def release(self, account_id: str, amount: float, moment: datetime) -> None:
        """Release a previously placed hold."""
        state = self.accounts.get(account_id)
        if state is None:
            return
        state.held_amount = round(max(0.0, state.held_amount - amount), 6)
        hour = self._dhaka_hour(moment)
        used = self.holds_per_hour.get(hour, 0.0)
        self.holds_per_hour[hour] = round(max(0.0, used - 1), 6)

    def hold_capacity_used(self, moment: datetime) -> float:
        """How many holds this hour has used."""
        return self.holds_per_hour.get(self._dhaka_hour(moment), 0.0)

    def freeze(self, account_id: str) -> None:
        """Freeze an account so no money moves."""
        state = self.accounts.get(account_id)
        if state is not None:
            state.frozen = True

    def unfreeze(self, account_id: str) -> None:
        """Unfreeze an account."""
        state = self.accounts.get(account_id)
        if state is not None:
            state.frozen = False

    @staticmethod
    def _dhaka_hour(moment: datetime) -> int:
        """The Dhaka hour of `moment`."""
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=DHAKA_TZ)
        return moment.astimezone(DHAKA_TZ).hour
