"""Each of the 7 steps, plus HOLD capacity."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.errors import UnprocessableEventError
from app.pipeline.capacity import capacity_available, remaining_capacity
from app.pipeline.pipeline import run_pipeline, start_session, update_rules
from app.pipeline.verdicts import derive_verdict
from app.schemas.envelope import Envelope
from app.state.ledger import Ledger
from app.state.session import Session

DHAKA = timezone(timedelta(hours=6))
TS = "2024-03-15T20:00:00+06:00"


def _envelope(seq: int, type_: str = "TRANSFER", payload: dict | None = None) -> Envelope:
    return Envelope(
        session_id="s1",
        seq=seq,
        type=type_,
        ts=datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA),
        payload=payload or {},
    )


def _started_session(rules: list[dict] | None = None, balance: float = 100000.0) -> Session:
    """A session that has already been started."""
    session = Session(session_id="s1")
    config = {
        "accounts": [{"account_id": "a1", "balance": balance, "monthly_avg_amount": 10000}],
        "ruleset": {"rules": rules or []},
    }
    start_session(session, _envelope(0, "SESSION_START", config))
    session.last_seq = 0
    return session


def test_step1_rejects_an_invalid_payload() -> None:
    session = _started_session()
    with pytest.raises(UnprocessableEventError):
        run_pipeline(session, _envelope(1, "TRANSFER", {"account_id": "a1", "amount": -5}))


def test_step1_rejects_an_unknown_event_type() -> None:
    session = _started_session()
    with pytest.raises(UnprocessableEventError):
        run_pipeline(session, _envelope(1, "NOT_A_REAL_TYPE", {"account_id": "a1"}))


def test_step5_evaluates_rules_in_priority_order() -> None:
    rules = [
        {"id": "low", "priority": 50, "when": "if amount is greater than 1 then APPROVE"},
        {"id": "high", "priority": 10, "when": "if amount is greater than 100 then HOLD"},
    ]
    session = _started_session(rules)
    response = run_pipeline(session, _envelope(1, "TRANSFER", {"account_id": "a1", "amount": 500}))
    assert response.decision == "HOLD"
    assert response.rule_id == "high"


def test_step5_approves_when_no_rule_matches() -> None:
    rules = [{"id": "r1", "priority": 10, "when": "if amount is greater than 100000 then HOLD"}]
    session = _started_session(rules)
    response = run_pipeline(session, _envelope(1, "TRANSFER", {"account_id": "a1", "amount": 50}))
    assert response.decision == "APPROVE"
    assert response.rule_id is None


def test_step6_debits_on_approve() -> None:
    session = _started_session()
    run_pipeline(session, _envelope(1, "TRANSFER", {"account_id": "a1", "amount": 500}))
    assert session.ledger.get("a1").balance == 99500.0


def test_step6_holds_instead_of_debiting() -> None:
    rules = [{"id": "r1", "priority": 10, "when": "if amount is greater than 100 then HOLD"}]
    session = _started_session(rules)
    run_pipeline(session, _envelope(1, "TRANSFER", {"account_id": "a1", "amount": 500}))
    account = session.ledger.get("a1")
    assert account.balance == 100000.0
    assert account.held_amount == 500.0


def test_step6_declining_freezes_the_account() -> None:
    rules = [
        {"id": "r1", "priority": 10, "when": "if amount is greater than 100 then DECLINE"}
    ]
    session = _started_session(rules)
    run_pipeline(session, _envelope(1, "TRANSFER", {"account_id": "a1", "amount": 500}))
    assert session.ledger.get("a1").frozen is True


def test_step7_explains_the_decision() -> None:
    rules = [{"id": "r1", "priority": 10, "when": "if amount is greater than 100 then HOLD"}]
    session = _started_session(rules)
    response = run_pipeline(session, _envelope(1, "TRANSFER", {"account_id": "a1", "amount": 500}))
    assert "r1" in response.explanation
    assert response.analyst_verdict is not None


def test_a_hold_reports_the_available_balance() -> None:
    rules = [{"id": "r1", "priority": 10, "when": "if amount is greater than 100 then HOLD"}]
    session = _started_session(rules)
    response = run_pipeline(session, _envelope(1, "TRANSFER", {"account_id": "a1", "amount": 500}))
    assert response.balance_after == 99500.0


def test_an_event_that_carries_no_decision_is_acknowledged() -> None:
    session = _started_session()
    response = run_pipeline(session, _envelope(1, "LOGIN", {"success": False}))
    assert response.decision == "ACK"
    assert response.reason_codes == ["NONE"]


def test_a_rules_update_replaces_the_ruleset() -> None:
    session = _started_session()
    update_rules(
        session,
        _envelope(
            1,
            "RULES_UPDATE",
            {
                "rules": {
                    "version": "R-2",
                    "rules": [
                        {
                            "id": "r-new",
                            "priority": 10,
                            "text": "if amount is greater than 100 then HOLD",
                        }
                    ],
                }
            },
        ),
    )
    assert [rule.rule_id for rule in session.rules] == ["r-new"]

    response = run_pipeline(session, _envelope(2, "TRANSFER", {"account_id": "a1", "amount": 500}))
    assert response.decision == "HOLD"
    assert response.rule_id == "r-new"


def test_hold_respects_account_balance() -> None:
    ledger = Ledger()
    ledger.add_account("a1", balance=100.0)
    moment = datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA)
    assert ledger.hold("a1", 500.0, moment) is False
    assert ledger.hold("a1", 50.0, moment) is True


def test_hold_respects_hourly_capacity() -> None:
    """The capacity counts holds per hour, not Taka."""
    ledger = Ledger(hold_capacity_per_hour=2)
    ledger.add_account("a1", balance=10000.0)
    moment = datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA)
    assert ledger.hold("a1", 600.0, moment) is True
    assert ledger.hold("a1", 600.0, moment) is True
    assert ledger.hold("a1", 600.0, moment) is False


def test_capacity_helpers() -> None:
    assert capacity_available(used=400.0, amount=500.0, capacity=1000.0) is True
    assert capacity_available(used=400.0, amount=700.0, capacity=1000.0) is False
    assert remaining_capacity(used=250.0, capacity=1000.0) == 750.0


def test_verdict_marks_a_new_payee_as_fraud() -> None:
    verdict = derive_verdict(
        facts={"counterparty.is_new": True, "device.is_new": True},
        reason_codes=["r1"],
        rule_id="r1",
    )
    assert verdict.verdict == "FRAUD"
    assert verdict.is_fraud is True
