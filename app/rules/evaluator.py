"""Evaluate compiled rules against a facts mapping.

Missing-value semantics: a comparison against a missing fact is false, except
`neq` and `is_missing`, which are true. This keeps "not equal" usable when the
value is absent without letting unknown values satisfy a positive condition.
"""

from __future__ import annotations

from typing import Any

from app.rules.ast import AllOf, AnyOf, Comparison, CompiledRule, Condition, Not
from app.rules.operators import MISSING, OPERATORS


class Evaluator:
    """Evaluates conditions against a flat mapping of fact values."""

    def __init__(self, facts: dict[str, Any]) -> None:
        self.facts = facts

    def value_of(self, key: str) -> Any:
        """Look up a fact, returning MISSING when it is absent."""
        return self.facts.get(key, MISSING)

    def evaluate(self, condition: Condition | None) -> bool:
        """Evaluate a condition tree."""
        if condition is None:
            return True
        if isinstance(condition, AllOf):
            return all(self.evaluate(child) for child in condition.children)
        if isinstance(condition, AnyOf):
            return any(self.evaluate(child) for child in condition.children)
        if isinstance(condition, Not):
            return not self.evaluate(condition.child)
        if isinstance(condition, Comparison):
            return self.evaluate_comparison(condition)
        return False

    def evaluate_comparison(self, comparison: Comparison) -> bool:
        """Evaluate a single `left op right` node."""
        operator = OPERATORS.get(comparison.op)
        if operator is None:
            return False
        left = self.value_of(comparison.left)
        right = comparison.right
        if comparison.op == "is_missing":
            return operator(left)
        if comparison.op == "is_present":
            return operator(left)
        return bool(operator(left, right))


def evaluate_rule(rule: CompiledRule, facts: dict[str, Any]) -> bool:
    """Return True when `rule`'s condition holds for `facts`."""
    return Evaluator(facts).evaluate(rule.condition)
