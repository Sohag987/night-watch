"""The Gemini rule compiler: English sentence -> compiled rule."""

from __future__ import annotations

import os

import pytest

from app.errors import RuleTranslationError
from app.rules.ast import AllOf, AnyOf, Comparison, Not
from app.rules.compiler import compile_ruleset


def _compile(text: str, rule_id: str = "r1", priority: int = 100):
    """Compile one rule sentence with the stubbed model."""
    return compile_ruleset(
        [{"id": rule_id, "priority": priority, "text": text}]
    )[0]


def test_a_single_comparison_becomes_one_clause() -> None:
    rule = _compile("if the amount is greater than 50000 then HOLD")
    assert isinstance(rule.condition, Comparison)
    assert rule.condition.left == "event.amount"
    assert rule.condition.op == "gt"
    assert rule.condition.right == 50000


def test_two_clauses_are_anded() -> None:
    rule = _compile(
        "if the amount is greater than 1000 and the payee is new then HOLD"
    )
    assert isinstance(rule.condition, AllOf)
    assert len(rule.condition.children) == 2


def test_an_or_clause_becomes_an_any_group() -> None:
    rule = _compile(
        "if the amount is at least 50000 or the account already sent 1 or more "
        "outgoing payments in the 10 minutes before this one then HOLD"
    )
    assert isinstance(rule.condition, AllOf)
    assert any(isinstance(child, AnyOf) for child in rule.condition.children)


def test_a_negated_clause_is_wrapped() -> None:
    rule = _compile("if the amount is greater than 1000 and not the payee is new then HOLD")
    assert isinstance(rule.condition, AllOf)
    assert any(isinstance(child, Not) for child in rule.condition.children)


def test_the_decision_comes_from_the_action_word() -> None:
    assert _compile("if the amount is greater than 1 then DECLINE").then.action == "DECLINE"
    assert _compile("if the amount is greater than 1 then HOLD").then.action == "HOLD"
    assert _compile("if the amount is greater than 1 then APPROVE").then.action == "APPROVE"


def test_the_reason_code_is_taken_from_the_sentence() -> None:
    rule = _compile("if the amount is greater than 1 then HOLD as an account takeover")
    assert rule.then.reason_code == "ACCOUNT_TAKEOVER"


def test_a_rule_that_freezes_the_account_asks_for_the_action() -> None:
    rule = _compile(
        "if the amount is greater than 1 then decline it and freeze the account"
    )
    assert "FREEZE_ACCOUNT" in rule.actions


def test_stop_is_false_when_the_rule_says_to_keep_checking() -> None:
    rule = _compile("if the amount is greater than 1 then HOLD and keep checking")
    assert rule.then.stop is False


def test_rules_are_sorted_by_priority() -> None:
    compiled = compile_ruleset(
        [
            {"id": "low", "priority": 50, "text": "if the amount is greater than 1 then HOLD"},
            {"id": "high", "priority": 10, "text": "if the amount is greater than 2 then HOLD"},
        ]
    )
    assert [rule.rule_id for rule in compiled] == ["high", "low"]


def test_an_empty_ruleset_compiles_to_nothing() -> None:
    assert compile_ruleset([]) == []


def test_a_rule_naming_an_unknown_keyword_is_a_translation_failure() -> None:
    from app.rules.compiler import _condition_from

    with pytest.raises(RuleTranslationError):
        _condition_from([{"left": "f.purple_monkey", "op": "eq", "right": 1}], "r1")


def test_the_compiler_is_given_the_event_history() -> None:
    """A ruleset written mid-night can be read against what already happened."""
    from app.rules.compiler import compile_prompt

    prompt = compile_prompt(
        [{"id": "r1", "priority": 10, "text": "if the amount is greater than 1 then HOLD"}],
        history=["type=LOGIN, at=2026-12-10T22:40:00+06:00, success=False"],
    )
    assert "Events already seen in this session" in prompt
    assert "type=LOGIN" in prompt


def test_the_keyword_table_is_given_to_the_model() -> None:
    from app.rules.compiler import compile_prompt

    prompt = compile_prompt(
        [{"id": "r1", "priority": 10, "text": "if the amount is greater than 1 then HOLD"}]
    )
    assert "f.mins_since_sim_swap" in prompt
    assert "f.failed_logins_45m" in prompt
    assert "counterparty.is_new" in prompt


@pytest.mark.live_llm
@pytest.mark.skipif(
    not os.getenv("GEMINI_API_KEY"), reason="GEMINI_API_KEY is not configured"
)
def test_the_live_model_compiles_a_real_rule() -> None:
    """The live Gemini path, when a key is available."""
    from app.llm.client import reset_client

    reset_client()
    try:
        rule = compile_ruleset(
            [
                {
                    "id": "R-ATO-03",
                    "priority": 20,
                    "text": (
                        "If the customer has failed to log in 2 or more times in the "
                        "45 minutes before this event, and their SIM was swapped 60 "
                        "minutes ago or less, hold it for the analysts as an account "
                        "takeover, and keep checking the rest."
                    ),
                }
            ]
        )[0]
    finally:
        reset_client()

    assert rule.then.action == "HOLD"
    assert rule.then.reason_code == "ACCOUNT_TAKEOVER"
    assert rule.then.stop is False
