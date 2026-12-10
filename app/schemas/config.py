"""Session configuration: accounts, ruleset, and session start payload."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class AccountConfig(BaseModel):
    """A single account tracked during the night."""

    model_config = {"extra": "allow"}

    account_id: str
    customer_id: str | None = None
    balance: float = 0.0
    currency: str = "BDT"
    monthly_avg_amount: float | None = None
    monthly_avg_count: int | None = None
    tags: list[str] = Field(default_factory=list)


class RuleSpec(BaseModel):
    """An English rule sentence plus its priority.

    `when` is the condition text; `then` names the action to take when it
    holds (for example `HOLD`).
    """

    model_config = {"extra": "allow"}

    id: str
    priority: int = 100
    when: str = ""
    then: str = "HOLD"
    reason_code: str | None = None
    enabled: bool = True

    @property
    def freeze(self) -> bool:
        """True when the rule text asks for the account to be frozen."""
        return "freeze the account" in self.when.lower()


class RulesetConfig(BaseModel):
    """The ordered set of rules that governs a session."""

    model_config = {"extra": "allow"}

    rules: list[RuleSpec] = Field(default_factory=list)

    def enabled_rules(self) -> list[RuleSpec]:
        """Rules that should be evaluated, in priority order."""
        return sorted(
            (rule for rule in self.rules if rule.enabled),
            key=lambda rule: (rule.priority, rule.id),
        )


class SessionStartConfig(BaseModel):
    """The payload of a `SESSION_START` event."""

    model_config = {"extra": "allow"}

    accounts: list[AccountConfig] = Field(default_factory=list)
    ruleset: RulesetConfig = Field(default_factory=RulesetConfig)
    hold_capacity_per_hour: float | None = None
    gap_timeout_ms: int | None = None
    night_start: str | None = None
    night_end: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)
