"""Missing values, empty lists, not, neq."""

from __future__ import annotations

from app.rules.ast import AllOf, AnyOf, Comparison, Not
from app.rules.evaluator import Evaluator


def test_missing_value_makes_positive_comparison_false() -> None:
    evaluator = Evaluator({})
    condition = Comparison(left="txn.amount", op="gt", right=10)
    assert evaluator.evaluate(condition) is False


def test_missing_value_makes_neq_true() -> None:
    evaluator = Evaluator({})
    condition = Comparison(left="txn.amount", op="neq", right=10)
    assert evaluator.evaluate(condition) is True


def test_is_missing_on_absent_fact() -> None:
    evaluator = Evaluator({})
    assert evaluator.evaluate(Comparison(left="txn.card_id", op="is_missing")) is True


def test_is_present_on_present_fact() -> None:
    evaluator = Evaluator({"txn.card_id": "c1"})
    assert evaluator.evaluate(Comparison(left="txn.card_id", op="is_present")) is True


def test_empty_list_membership_is_false() -> None:
    evaluator = Evaluator({"txn.channel": "atm"})
    condition = Comparison(left="txn.channel", op="in", right=[])
    assert evaluator.evaluate(condition) is False


def test_not_inverts_the_child() -> None:
    evaluator = Evaluator({"txn.amount": 5})
    condition = Not(child=Comparison(left="txn.amount", op="gt", right=10))
    assert evaluator.evaluate(condition) is True


def test_all_of_requires_every_child() -> None:
    evaluator = Evaluator({"a": 1, "b": 2})
    condition = AllOf(
        children=(
            Comparison(left="a", op="gt", right=0),
            Comparison(left="b", op="gt", right=5),
        )
    )
    assert evaluator.evaluate(condition) is False


def test_any_of_needs_one_child() -> None:
    evaluator = Evaluator({"a": 1, "b": 2})
    condition = AnyOf(
        children=(
            Comparison(left="a", op="gt", right=5),
            Comparison(left="b", op="gt", right=1),
        )
    )
    assert evaluator.evaluate(condition) is True


def test_none_condition_is_true() -> None:
    assert Evaluator({}).evaluate(None) is True


def test_contains_any_matches_a_member() -> None:
    evaluator = Evaluator({"txn.channel": "atm_withdrawal"})
    condition = Comparison(left="txn.channel", op="contains_any", right=["atm", "pos"])
    assert evaluator.evaluate(condition) is True
