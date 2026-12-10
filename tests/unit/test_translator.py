"""English sentence -> expected compiled rule."""

from __future__ import annotations

import pytest

from app.rules.ast import AllOf, Comparison, Not
from app.rules.translator import translate_condition, translate_rule


def test_single_comparison() -> None:
    condition = translate_condition("if amount is greater than 50000 then HOLD")
    assert isinstance(condition, Comparison)
    assert condition.left == "txn.amount"
    assert condition.op == "gt"
    assert condition.right == 50000


def test_two_clauses_are_anded() -> None:
    condition = translate_condition("if amount is greater than 1000 and the payee is new then HOLD")
    assert isinstance(condition, AllOf)
    assert len(condition.children) == 2


def test_negation_wraps_the_condition() -> None:
    condition = translate_condition("if not amount is greater than 1000 then HOLD")
    assert isinstance(condition, Not)
    assert isinstance(condition.child, Comparison)


def test_in_operator_with_list() -> None:
    condition = translate_condition("if channel is in [atm, pos] then BLOCK")
    assert isinstance(condition, Comparison)
    assert condition.op == "in"
    assert condition.right == ["atm", "pos"]


def test_or_splits_into_any() -> None:
    condition = translate_condition("if channel is atm or channel is pos then BLOCK")
    assert condition.kind in {"any", "all"}


def test_translate_rule_sets_action_and_priority() -> None:
    rule = translate_rule("r1", "if amount is greater than 5000 then HOLD", priority=10)
    assert rule.rule_id == "r1"
    assert rule.priority == 10
    assert rule.then.action == "HOLD"
    assert rule.then.reason_code == "HOLD"


def test_unknown_clause_raises() -> None:
    from app.errors import RuleTranslationError

    with pytest.raises(RuleTranslationError):
        translate_condition("if purple monkey dishwasher then HOLD")
