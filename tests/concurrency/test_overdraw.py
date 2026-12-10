"""Many transfers on one account never overdraw it."""

from __future__ import annotations

import threading

from app.pipeline.pipeline import run_pipeline
from app.schemas.envelope import Envelope
from app.state.session import Session
from datetime import datetime, timedelta, timezone

DHAKA = timezone(timedelta(hours=6))
BALANCE = 1000.0
AMOUNT = 100.0
TRANSFERS = 50


def _session() -> Session:
    """A started session with a single account."""
    from app.pipeline.pipeline import start_session

    session = Session(session_id="overdraw")
    start_session(
        session,
        Envelope(
            session_id="overdraw",
            seq=0,
            type="SESSION_START",
            ts=datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA),
            payload={
                "accounts": [{"account_id": "a1", "balance": BALANCE}],
                "ruleset": {"rules": []},
            },
        ),
    )
    return session


def test_concurrent_transfers_never_overdraw() -> None:
    session = _session()
    errors: list[Exception] = []

    def send(index: int) -> None:
        try:
            run_pipeline(
                session,
                Envelope(
                    session_id="overdraw",
                    seq=index + 1,
                    type="TRANSFER",
                    ts=datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA),
                    payload={"account_id": "a1", "amount": AMOUNT},
                ),
            )
        except Exception as exc:  # noqa: BLE001 - recorded and asserted below
            errors.append(exc)

    threads = [threading.Thread(target=send, args=(index,)) for index in range(TRANSFERS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    account = session.ledger.get("a1")
    assert account.balance >= 0.0
    assert account.balance == BALANCE - AMOUNT * (BALANCE // AMOUNT)


def test_a_transfer_beyond_the_balance_is_not_applied() -> None:
    session = _session()
    run_pipeline(
        session,
        Envelope(
            session_id="overdraw",
            seq=1,
            type="TRANSFER",
            ts=datetime(2024, 3, 15, 20, 0, tzinfo=DHAKA),
            payload={"account_id": "a1", "amount": BALANCE + 1},
        ),
    )
    account = session.ledger.get("a1")
    assert account.balance == BALANCE
