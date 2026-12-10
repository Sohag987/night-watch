"""The ANALYST_VERDICT attached to a hold: FRAUD or LEGIT."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

FRAUD = "FRAUD"
LEGIT = "LEGIT"
UNKNOWN = "UNKNOWN"

VERDICTS = (FRAUD, LEGIT, UNKNOWN)


@dataclass
class AnalystVerdict:
    """The analyst's read on a held transaction."""

    verdict: str = UNKNOWN
    confidence: float = 0.0
    reason_codes: list[str] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)

    @property
    def is_fraud(self) -> bool:
        """True when the analyst called it fraud."""
        return self.verdict == FRAUD

    def to_payload(self) -> dict[str, Any]:
        """The wire representation."""
        return {
            "verdict": self.verdict,
            "confidence": self.confidence,
            "reason_codes": list(self.reason_codes),
            "facts": dict(self.facts),
        }


def derive_verdict(
    facts: dict[str, Any],
    reason_codes: list[str],
    rule_id: str | None,
) -> AnalystVerdict:
    """Derive an analyst verdict from the facts that triggered the hold.

    New counterparty plus an amount well above the monthly average reads as
    fraud; a rule hit that matches known-good behaviour reads as legitimate.
    """
    reasons = list(reason_codes)
    confidence = 0.0
    verdict = UNKNOWN

    is_new = bool(facts.get("counterparty.is_new") or facts.get("payee.is_new"))
    new_device = bool(facts.get("device.is_new"))
    new_card = bool(facts.get("card.is_new"))
    pct = facts.get("txn.amount_pct_of_monthly_avg")

    signals = 0
    if is_new:
        signals += 1
    if new_device:
        signals += 1
    if new_card:
        signals += 1
    if isinstance(pct, (int, float)) and pct >= 200:
        signals += 1

    if signals >= 2:
        verdict = FRAUD
        confidence = min(0.95, 0.55 + 0.1 * signals)
    elif signals == 1:
        verdict = UNKNOWN
        confidence = 0.4
    elif reasons:
        verdict = LEGIT
        confidence = 0.6

    return AnalystVerdict(
        verdict=verdict,
        confidence=round(confidence, 3),
        reason_codes=reasons,
        facts={
            "counterparty_is_new": is_new,
            "device_is_new": new_device,
            "card_is_new": new_card,
            "amount_pct_of_monthly_avg": pct,
            "rule_id": rule_id,
        },
    )
