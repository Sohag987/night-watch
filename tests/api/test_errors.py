"""400/409/422 codes, and that invalid events change no state."""

from __future__ import annotations

from tests.conftest import make_envelope


def test_health_returns_ok(client) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_malformed_body_returns_400(client) -> None:
    response = client.post("/decide", json={"session_id": "s", "seq": "not-a-number"})
    assert response.status_code == 400
    assert response.json()["code"] == "BAD_REQUEST"


def test_missing_required_field_returns_400(client) -> None:
    response = client.post("/decide", json={"session_id": "s"})
    assert response.status_code == 400
    assert response.json()["code"] == "BAD_REQUEST"


def test_invalid_payload_returns_422(client) -> None:
    client.post("/decide", json=make_envelope(seq=0, type="SESSION_START", payload={}))
    response = client.post(
        "/decide",
        json=make_envelope(seq=1, type="TRANSFER", payload={"account_id": "a1", "amount": -1}),
    )
    assert response.status_code == 422
    assert response.json()["code"] == "UNPROCESSABLE_EVENT"


def test_event_before_session_start_returns_422(client) -> None:
    response = client.post(
        "/decide",
        json=make_envelope(seq=1, type="TRANSFER", payload={"account_id": "a1", "amount": 10}),
    )
    assert response.status_code == 422
    assert response.json()["code"] == "UNPROCESSABLE_EVENT"


def test_invalid_event_changes_no_state(client) -> None:
    client.post(
        "/decide",
        json=make_envelope(
            seq=0,
            type="SESSION_START",
            payload={
                "accounts": [{"account_id": "a1", "balance": 1000}],
                "ruleset": {"rules": []},
            },
        ),
    )
    client.post(
        "/decide",
        json=make_envelope(seq=1, type="TRANSFER", payload={"account_id": "a1", "amount": -1}),
    )

    from app.state.registry import registry

    session = registry.get("night-0")
    assert session is not None
    assert session.ledger.get("a1").balance == 1000.0
    assert session.last_seq == 0


def test_conflicting_payload_for_same_seq_returns_422(client) -> None:
    client.post(
        "/decide",
        json=make_envelope(
            seq=0,
            type="SESSION_START",
            payload={
                "accounts": [{"account_id": "a1", "balance": 1000}],
                "ruleset": {"rules": []},
            },
        ),
    )
    client.post(
        "/decide",
        json=make_envelope(seq=1, type="TRANSFER", payload={"account_id": "a1", "amount": 10}),
    )
    response = client.post(
        "/decide",
        json=make_envelope(seq=1, type="TRANSFER", payload={"account_id": "a1", "amount": 999}),
    )
    assert response.status_code == 422
