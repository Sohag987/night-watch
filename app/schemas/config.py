"""Session configuration: accounts, ruleset, and session start payload."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class AccountConfig(BaseModel):
    """A single account tracked during the night."""

    account_id: str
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

    id: str
    priority: int = 100
    when: str
    then: str = "HOLD"
    reason_code: str | None = None
    enabled: bool = True


class RulesetConfig(BaseModel):
    """The ordered set of rules that governs a session."""

    rules: list[RuleSpec] = Field(default_factory=list)

    def enabled_rules(self) -> list[RuleSpec]:
        """Rules that should be evaluated, in priority order."""
        return sorted(
            (rule for rule in self.rules if rule.enabled),
            key=lambda rule: (rule.priority, rule.id),
        )


class SessionStartConfig(BaseModel):
    """The payload of a `SESSION_START` event."""

    accounts: list[AccountConfig] = Field(default_factory=list)
    ruleset: RulesetConfig = Field(default_factory=RulesetConfig)
    hold_capacity_per_hour: float | None = None
    options: dict[str, Any] = Field(default_factory=dict)
