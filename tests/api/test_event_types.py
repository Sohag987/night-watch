"""Every event type the problem statement names is accepted."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.schemas.events import EVENT_TYPES

#: A minimal valid payload for each event type.
SAMPLES: dict[str, dict] = {
    "SESSION_START": {"config": {"accounts": [{"account_id": "a1", "balance": 1000}]}},
    "RULES_UPDATE": {"rules": {"rules": []}},
    "TRANSFER": {"account_id": "a1", "amount": 10, "counterparty": {"account_id": "x1"}},
    "LOGIN": {"success": True},
    "CARD": {"card_id": "c1", "action": "new"},
    "PAYOUT": {"account_id": "a1", "payee_id": "p1", "amount": 10},
    "MERCHANT": {"account_id": "a1", "merchant_id": "m1", "amount": 10},
    "SIM_SWAP": {"new_number": "+8801700000000"},
    "ATM_CASH_OUT": {"account_id": "a1", "amount": 10},
    "MFS_CASH_OUT": {"account_id": "a1", "amount": 10},
    "CARD_PAYMENT": {"account_id": "a1", "amount": 10},
    "BILL_PAYMENT": {"account_id": "a1", "amount": 10},
    "BENEFICIARY": {"payee_id": "p1", "action": "add"},
    "DEVICE_CHANGE": {"device_id": "d1", "action": "register"},
    "CARD_ACTIVATION": {"card_id": "c1"},
    "ANALYST_VERDICT": {"verdict": "FRAUD", "confidence": 0.9},
    "SESSION_END": {},
}


def test_the_problem_event_types_are_all_modelled() -> None:
    """Every type the problem statement names has a payload model."""
    expected = {
        "SESSION_START",
        "SESSION_END",
        "RULES_UPDATE",
        "TRANSFER",
        "LOGIN",
        "CARD",
        "PAYOUT",
        "MERCHANT",
        "SIM_SWAP",
        "ATM_CASH_OUT",
        "MFS_CASH_OUT",
        "CARD_PAYMENT",
        "BILL_PAYMENT",
        "BENEFICIARY",
        "DEVICE_CHANGE",
        "CARD_ACTIVATION",
        "ANALYST_VERDICT",
    }
    assert expected <= set(EVENT_TYPES)


@pytest.mark.parametrize("event_type", sorted(SAMPLES))
def test_each_event_type_is_accepted(client: TestClient, event_type: str) -> None:
    """Every modelled event type is accepted and answered."""
    client.post(
        "/decide",
        json={
            "session_id": "types",
            "seq": 0,
            "type": "SESSION_START",
            "ts": "2024-03-15T20:00:00+06:00",
            "config": {"accounts": [{"account_id": "a1", "balance": 1000000}]},
        },
    )
    response = client.post(
        "/decide",
        json={
            "session_id": "types",
            "seq": 1,
            "type": event_type,
            "ts": "2024-03-15T21:00:00+06:00",
            **SAMPLES[event_type],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["decision"] in {"APPROVE", "HOLD", "DECLINE", "ACK"}


def test_an_unknown_event_type_is_rejected(client: TestClient) -> None:
    """An event type we do not model is a clear error, not a silent pass."""
    client.post(
        "/decide",
        json={
            "session_id": "types",
            "seq": 0,
            "type": "SESSION_START",
            "ts": "2024-03-15T20:00:00+06:00",
            "config": {"accounts": [{"account_id": "a1", "balance": 1000}]},
        },
    )
    response = client.post(
        "/decide",
        json={
            "session_id": "types",
            "seq": 1,
            "type": "NOT_A_REAL_EVENT",
            "ts": "2024-03-15T21:00:00+06:00",
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == "UNPROCESSABLE_EVENT"
