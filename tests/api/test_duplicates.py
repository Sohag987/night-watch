"""The same seq returns the first answer."""

from __future__ import annotations

from tests.conftest import make_envelope


def _start(client) -> None:
    """Start a session with one hold rule."""
    client.post(
        "/decide",
        json=make_envelope(
            seq=0,
            type="SESSION_START",
            payload={
                "accounts": [{"account_id": "a1", "balance": 10000, "monthly_avg_amount": 1000}],
                "ruleset": {
                    "rules": [
                        {"id": "r1", "priority": 10, "when": "if amount is greater than 100 then HOLD"}
                    ]
                },
            },
        ),
    )


def test_duplicate_seq_returns_the_first_answer(client) -> None:
    _start(client)
    first = client.post(
        "/decide",
        json=make_envelope(seq=1, type="TRANSFER", payload={"account_id": "a1", "amount": 500}),
    )
    second = client.post(
        "/decide",
        json=make_envelope(seq=1, type="TRANSFER", payload={"account_id": "a1", "amount": 500}),
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["decision"] == first.json()["decision"]
    assert second.json()["duplicate"] is True


def test_duplicate_does_not_double_hold(client) -> None:
    _start(client)
    payload = make_envelope(seq=1, type="TRANSFER", payload={"account_id": "a1", "amount": 500})
    client.post("/decide", json=payload)
    client.post("/decide", json=payload)

    from app.state.registry import registry

    session = registry.get("night-0")
    assert session is not None
    assert session.ledger.get("a1").held_amount == 500.0


def test_duplicate_does_not_debit_twice(client) -> None:
    client.post(
        "/decide",
        json=make_envelope(
            seq=0,
            type="SESSION_START",
            payload={
                "accounts": [{"account_id": "a1", "balance": 10000}],
                "ruleset": {"rules": []},
            },
        ),
    )
    payload = make_envelope(seq=1, type="TRANSFER", payload={"account_id": "a1", "amount": 500})
    client.post("/decide", json=payload)
    client.post("/decide", json=payload)

    from app.state.registry import registry

    session = registry.get("night-0")
    assert session is not None
    assert session.ledger.get("a1").balance == 9500.0
