"""Comprehensive Step 1 tests for GET /health and strict POST /decide validation."""

from __future__ import annotations

import copy
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.main import app, sequencer
from app.validator import ValidationError, is_strict_int, validate_event


@pytest.fixture(autouse=True)
def reset_known_sessions() -> None:
    sequencer.clear()
    yield
    sequencer.clear()


@pytest.fixture
def api_client() -> TestClient:
    with TestClient(app) as c:
        yield c


def base_customer() -> dict[str, Any]:
    return {
        "id": "cust_1",
        "segment": "SALARIED",
        "age_band": "26-35",
        "account_age_days": 365,
        "last_active_days": 0,
        "avg_monthly_out": 50000,
        "home_geo": "BD-DHK",
    }


def session_start_event(session_id: str = "sess_1", seq: int = 1) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "SESSION_START",
        "ts": "2026-05-01T22:00:00+06:00",
        "received_at": "2026-05-01T22:00:01+06:00",
        "config": {
            "night_start": "2026-05-01T22:00:00+06:00",
            "night_end": "2026-05-02T06:00:00+06:00",
            "hold_capacity_per_hour": 10,
            "gap_timeout_ms": 50,
            "accounts": [
                {"account_id": "acc_1", "customer_id": "cust_1", "balance": 100000},
                {"account_id": "acc_2", "customer_id": "cust_2", "balance": 0},
            ],
            "rules": {
                "version": "v1",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [],
            },
        },
    }


def transfer_event(
    session_id: str = "sess_1",
    seq: int = 2,
    rail: str = "NPSB",
    cp_account_id: str = "ext_acc_99",
    first_seen: Any = "2026-01-15",
) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "TRANSFER",
        "ts": "2026-05-01T22:05:00+06:00",
        "received_at": "2026-05-01T22:05:01+06:00",
        "customer": base_customer(),
        "account_id": "acc_1",
        "amount": 5000,
        "rail": rail,
        "device_id": "dev_1",
        "geo": "BD-DHK",
        "counterparty": {
            "account_id": cp_account_id,
            "bank": "BRAC",
            "name": "Rahim",
            "first_seen": first_seen,
        },
    }


def assert_error(resp: Any, expected_code: str) -> None:
    assert resp.status_code == 400, f"Expected 400, got {resp.status_code}: {resp.text}"
    assert resp.json() == {"error": expected_code}


# ---------------------------------------------------------------------------
# 1. Health Endpoint
# ---------------------------------------------------------------------------


def test_health_endpoint(api_client: TestClient) -> None:
    resp = api_client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


# ---------------------------------------------------------------------------
# 2. 400 MALFORMED_JSON
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw_payload",
    [
        b"",
        b"{broken json",
        b'{"session_id": "s1",}',
        b"[]",
        b"[1, 2, 3]",
        b'"just a string"',
        b"12345",
        b"null",
        b"true",
        b"\xff\xfe\x00\x01",
        b'{"a": NaN}',
    ],
)
def test_malformed_json(api_client: TestClient, raw_payload: bytes) -> None:
    resp = api_client.post(
        "/decide",
        content=raw_payload,
        headers={"Content-Type": "application/json"},
    )
    assert_error(resp, "MALFORMED_JSON")


# ---------------------------------------------------------------------------
# 3. 400 MISSING_FIELD (including first_seen key vs null, optional memo)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "envelope_key",
    ["session_id", "seq", "type", "ts", "received_at"],
)
def test_missing_or_null_envelope_fields(
    api_client: TestClient, envelope_key: str
) -> None:
    ev_missing = session_start_event()
    del ev_missing[envelope_key]
    assert_error(api_client.post("/decide", json=ev_missing), "MISSING_FIELD")

    ev_null = session_start_event()
    ev_null[envelope_key] = None
    assert_error(api_client.post("/decide", json=ev_null), "MISSING_FIELD")


def test_counterparty_first_seen_missing_key_vs_null(api_client: TestClient) -> None:
    assert api_client.post("/decide", json=session_start_event()).status_code == 200

    # first_seen: null MUST be accepted
    ev_null_first_seen = transfer_event(first_seen=None)
    resp_ok = api_client.post("/decide", json=ev_null_first_seen)
    assert resp_ok.status_code == 200
    assert resp_ok.json()["decision"] == "APPROVE"

    # Missing first_seen key MUST return 400 MISSING_FIELD
    ev_missing_first_seen = transfer_event()
    del ev_missing_first_seen["counterparty"]["first_seen"]
    assert_error(api_client.post("/decide", json=ev_missing_first_seen), "MISSING_FIELD")


def test_optional_memo_absent_null_or_string(api_client: TestClient) -> None:
    assert api_client.post("/decide", json=session_start_event()).status_code == 200

    # TRANSFER: memo absent
    t1 = transfer_event(seq=2)
    assert "memo" not in t1
    assert api_client.post("/decide", json=t1).status_code == 200

    # TRANSFER: memo null
    t2 = transfer_event(seq=3)
    t2["memo"] = None
    assert api_client.post("/decide", json=t2).status_code == 200

    # TRANSFER: memo string
    t3 = transfer_event(seq=4)
    t3["memo"] = "Rent payment"
    assert api_client.post("/decide", json=t3).status_code == 200

    # MFS_CASHOUT: memo absent and null
    cashout = {
        "session_id": "sess_1",
        "seq": 5,
        "type": "MFS_CASHOUT",
        "ts": "2026-05-01T22:10:00+06:00",
        "received_at": "2026-05-01T22:10:01+06:00",
        "customer": base_customer(),
        "account_id": "acc_1",
        "amount": 1000,
        "agent_id": "ag_10",
        "geo": "BD-CTG",
    }
    assert api_client.post("/decide", json=cashout).status_code == 200
    cashout["seq"] = 6
    cashout["memo"] = None
    assert api_client.post("/decide", json=cashout).status_code == 200


def test_missing_nested_and_event_fields(api_client: TestClient) -> None:
    assert api_client.post("/decide", json=session_start_event()).status_code == 200

    # Missing customer field
    ev1 = transfer_event()
    del ev1["customer"]["home_geo"]
    assert_error(api_client.post("/decide", json=ev1), "MISSING_FIELD")

    # Null required event field
    ev2 = transfer_event()
    ev2["amount"] = None
    assert_error(api_client.post("/decide", json=ev2), "MISSING_FIELD")

    # Missing config.accounts[].balance
    ev3 = session_start_event(session_id="sess_2")
    del ev3["config"]["accounts"][0]["balance"]
    assert_error(api_client.post("/decide", json=ev3), "MISSING_FIELD")


# ---------------------------------------------------------------------------
# 4. 400 UNKNOWN_TYPE
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_type",
    ["WIRE_TRANSFER", "DEPOSIT", "CARD", "transfer", "UNKNOWN", ""],
)
def test_unknown_type(api_client: TestClient, bad_type: str) -> None:
    ev = session_start_event()
    ev["type"] = bad_type
    assert_error(api_client.post("/decide", json=ev), "UNKNOWN_TYPE")


# ---------------------------------------------------------------------------
# 5. 400 UNKNOWN_SESSION
# ---------------------------------------------------------------------------


def test_unknown_session(api_client: TestClient) -> None:
    # Event before SESSION_START
    ev = transfer_event(session_id="never_started")
    assert_error(api_client.post("/decide", json=ev), "UNKNOWN_SESSION")

    # SESSION_END on unknown session
    end_ev = {
        "session_id": "never_started",
        "seq": 1,
        "type": "SESSION_END",
        "ts": "2026-05-02T06:00:00+06:00",
        "received_at": "2026-05-02T06:00:01+06:00",
    }
    assert_error(api_client.post("/decide", json=end_ev), "UNKNOWN_SESSION")


# ---------------------------------------------------------------------------
# 6. 400 UNKNOWN_ACCOUNT (sender & INTERNAL counterparty)
# ---------------------------------------------------------------------------


def test_unknown_account_sender_and_internal_counterparty(
    api_client: TestClient,
) -> None:
    assert api_client.post("/decide", json=session_start_event()).status_code == 200

    # Unknown sender account on TRANSFER
    ev_bad_sender = transfer_event()
    ev_bad_sender["account_id"] = "acc_missing"
    assert_error(api_client.post("/decide", json=ev_bad_sender), "UNKNOWN_ACCOUNT")

    # Unknown sender account on BILL_PAY
    bill_pay = {
        "session_id": "sess_1",
        "seq": 2,
        "type": "BILL_PAY",
        "ts": "2026-05-01T22:06:00+06:00",
        "received_at": "2026-05-01T22:06:01+06:00",
        "customer": base_customer(),
        "account_id": "acc_unknown",
        "amount": 1200,
        "biller_category": "UTILITY",
    }
    assert_error(api_client.post("/decide", json=bill_pay), "UNKNOWN_ACCOUNT")

    # TRANSFER with rail == INTERNAL where counterparty.account_id is NOT in session accounts
    ev_bad_internal_cp = transfer_event(
        rail="INTERNAL", cp_account_id="external_unregistered"
    )
    assert_error(api_client.post("/decide", json=ev_bad_internal_cp), "UNKNOWN_ACCOUNT")

    # TRANSFER with rail == INTERNAL where counterparty.account_id IS in session accounts -> 200
    ev_good_internal_cp = transfer_event(rail="INTERNAL", cp_account_id="acc_2")
    assert api_client.post("/decide", json=ev_good_internal_cp).status_code == 200

    # TRANSFER with rail == NPSB where counterparty.account_id is NOT in session accounts -> 200
    ev_good_external_cp = transfer_event(
        seq=3, rail="NPSB", cp_account_id="external_unregistered"
    )
    assert api_client.post("/decide", json=ev_good_external_cp).status_code == 200


# ---------------------------------------------------------------------------
# 7. 400 INVALID_FIELD (strict int/bool, timestamps, dates, enums, types)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_amount", [True, False, 0, -5, 10.5, "100", [100]])
def test_invalid_amount_values(api_client: TestClient, bad_amount: Any) -> None:
    assert api_client.post("/decide", json=session_start_event()).status_code == 200
    ev = transfer_event()
    ev["amount"] = bad_amount
    assert_error(api_client.post("/decide", json=ev), "INVALID_FIELD")


@pytest.mark.parametrize("bad_seq", [False, True, 0, -1, 1.5, "1", 2])
def test_invalid_seq_values(api_client: TestClient, bad_seq: Any) -> None:
    ev = session_start_event()
    ev["seq"] = bad_seq
    assert_error(api_client.post("/decide", json=ev), "INVALID_FIELD")


@pytest.mark.parametrize(
    "bad_ts",
    [
        "2026-05-01T22:00:00+00:00",  # wrong timezone (+00:00 instead of +06:00)
        "2026-05-01T22:00:00Z",  # UTC Z
        "2026-02-30T22:00:00+06:00",  # invalid calendar date Feb 30
        "2026-05-01T25:00:00+06:00",  # invalid hour 25
        "2026-05-01 22:00:00+06:00",  # space instead of T
        "2026-05-01T22:00:00.000+06:00",  # fractional seconds not matching exact format
        1714579200,
    ],
)
def test_invalid_timestamps(api_client: TestClient, bad_ts: Any) -> None:
    ev1 = session_start_event()
    ev1["ts"] = bad_ts
    assert_error(api_client.post("/decide", json=ev1), "INVALID_FIELD")

    ev2 = session_start_event()
    ev2["received_at"] = bad_ts
    assert_error(api_client.post("/decide", json=ev2), "INVALID_FIELD")

    ev3 = session_start_event()
    ev3["config"]["night_start"] = bad_ts
    assert_error(api_client.post("/decide", json=ev3), "INVALID_FIELD")


@pytest.mark.parametrize(
    "bad_date",
    [
        "2026-02-30",
        "2025-02-29",
        "2026-13-01",
        "2026/05/01",
        "2026-5-1",
        "2026-05-01T00:00:00+06:00",
        20260501,
        True,
    ],
)
def test_invalid_counterparty_first_seen_date(
    api_client: TestClient, bad_date: Any
) -> None:
    assert api_client.post("/decide", json=session_start_event()).status_code == 200
    ev = transfer_event(first_seen=bad_date)
    assert_error(api_client.post("/decide", json=ev), "INVALID_FIELD")


def test_invalid_enums_and_strict_types(api_client: TestClient) -> None:
    assert api_client.post("/decide", json=session_start_event()).status_code == 200

    # Empty session_id
    ev_empty_sid = transfer_event(session_id="")
    assert_error(api_client.post("/decide", json=ev_empty_sid), "INVALID_FIELD")

    # Unknown rail
    ev_bad_rail = transfer_event(rail="SWIFT")
    assert_error(api_client.post("/decide", json=ev_bad_rail), "INVALID_FIELD")

    # Non-string memo
    ev_bad_memo = transfer_event()
    ev_bad_memo["memo"] = 123
    assert_error(api_client.post("/decide", json=ev_bad_memo), "INVALID_FIELD")

    # Boolean in customer strict int field
    ev_bool_cust = transfer_event()
    ev_bool_cust["customer"]["account_age_days"] = True
    assert_error(api_client.post("/decide", json=ev_bool_cust), "INVALID_FIELD")

    # Unknown customer segment & age_band
    ev_bad_seg = transfer_event()
    ev_bad_seg["customer"]["segment"] = "VIP"
    assert_error(api_client.post("/decide", json=ev_bad_seg), "INVALID_FIELD")

    ev_bad_age = transfer_event()
    ev_bad_age["customer"]["age_band"] = "65+"
    assert_error(api_client.post("/decide", json=ev_bad_age), "INVALID_FIELD")

    # LOGIN with non-bool success (int 1 must fail strict bool check)
    login_bad_bool = {
        "session_id": "sess_1",
        "seq": 2,
        "type": "LOGIN",
        "ts": "2026-05-01T22:02:00+06:00",
        "received_at": "2026-05-01T22:02:01+06:00",
        "customer": base_customer(),
        "device_id": "dev_1",
        "geo": "BD-DHK",
        "success": 1,
    }
    assert_error(api_client.post("/decide", json=login_bad_bool), "INVALID_FIELD")

    # ANALYST_VERDICT with bad verdict or bool ref_seq
    verdict_bad = {
        "session_id": "sess_1",
        "seq": 3,
        "type": "ANALYST_VERDICT",
        "ts": "2026-05-01T22:15:00+06:00",
        "received_at": "2026-05-01T22:15:01+06:00",
        "ref_seq": True,
        "verdict": "FRAUD",
    }
    assert_error(api_client.post("/decide", json=verdict_bad), "INVALID_FIELD")

    verdict_bad["ref_seq"] = 2
    verdict_bad["verdict"] = "SUSPICIOUS"
    assert_error(api_client.post("/decide", json=verdict_bad), "INVALID_FIELD")

    # RULES_UPDATE with non-dict rules
    rules_bad = {
        "session_id": "sess_1",
        "seq": 4,
        "type": "RULES_UPDATE",
        "ts": "2026-05-01T22:20:00+06:00",
        "received_at": "2026-05-01T22:20:01+06:00",
        "rules": ["not", "a", "dict"],
    }
    assert_error(api_client.post("/decide", json=rules_bad), "INVALID_FIELD")


# ---------------------------------------------------------------------------
# 8. Extra Unknown Fields Accepted + All 15 Official Event Types Validated
# ---------------------------------------------------------------------------


def test_extra_unknown_fields_are_ignored(api_client: TestClient) -> None:
    start = copy.deepcopy(session_start_event())
    start["unexpected_root_field"] = {"nested": [1, 2, 3]}
    start["config"]["extra_config_flag"] = True
    start["config"]["accounts"][0]["extra_acc_meta"] = "savings"
    resp_start = api_client.post("/decide", json=start)
    assert resp_start.status_code == 200

    txn = transfer_event()
    txn["extra_trace_id"] = "trace-xyz"
    txn["customer"]["extra_kyc_tier"] = 3
    txn["counterparty"]["extra_branch"] = "Gulshan"
    resp_txn = api_client.post("/decide", json=txn)
    assert resp_txn.status_code == 200
    assert resp_txn.json()["decision"] == "APPROVE"
    assert resp_txn.json()["balance_after"] == 95000


def test_all_15_official_event_types_pass_when_valid(api_client: TestClient) -> None:
    events: list[dict[str, Any]] = [
        session_start_event(seq=1),
        {
            "session_id": "sess_1",
            "seq": 2,
            "type": "LOGIN",
            "ts": "2026-05-01T22:01:00+06:00",
            "received_at": "2026-05-01T22:01:01+06:00",
            "customer": base_customer(),
            "device_id": "dev_1",
            "geo": "BD-DHK",
            "success": True,
        },
        {
            "session_id": "sess_1",
            "seq": 3,
            "type": "DEVICE_CHANGE",
            "ts": "2026-05-01T22:02:00+06:00",
            "received_at": "2026-05-01T22:02:01+06:00",
            "customer": base_customer(),
            "old_device_id": "dev_1",
            "new_device_id": "dev_2",
        },
        {
            "session_id": "sess_1",
            "seq": 4,
            "type": "SIM_SWAP",
            "ts": "2026-05-01T22:03:00+06:00",
            "received_at": "2026-05-01T22:03:01+06:00",
            "customer": base_customer(),
        },
        {
            "session_id": "sess_1",
            "seq": 5,
            "type": "PASSWORD_RESET",
            "ts": "2026-05-01T22:04:00+06:00",
            "received_at": "2026-05-01T22:04:01+06:00",
            "customer": base_customer(),
            "device_id": "dev_2",
            "method": "SMS_OTP",
        },
        {
            "session_id": "sess_1",
            "seq": 6,
            "type": "BENEFICIARY_ADD",
            "ts": "2026-05-01T22:05:00+06:00",
            "received_at": "2026-05-01T22:05:01+06:00",
            "customer": base_customer(),
            "beneficiary": {"account_id": "ext_1", "bank": "CITY", "name": "Karim"},
        },
        transfer_event(seq=7),
        {
            "session_id": "sess_1",
            "seq": 8,
            "type": "MFS_CASHOUT",
            "ts": "2026-05-01T22:07:00+06:00",
            "received_at": "2026-05-01T22:07:01+06:00",
            "customer": base_customer(),
            "account_id": "acc_1",
            "amount": 2500,
            "agent_id": "agent_42",
            "geo": "BD-DHK",
            "memo": "cash",
        },
        {
            "session_id": "sess_1",
            "seq": 9,
            "type": "CARD_TXN",
            "ts": "2026-05-01T22:08:00+06:00",
            "received_at": "2026-05-01T22:08:01+06:00",
            "customer": base_customer(),
            "account_id": "acc_1",
            "amount": 1500,
            "card_id": "card_9",
            "merchant": {"id": "m_1", "category": "ECOM", "country": "SG"},
            "entry_mode": "ONLINE",
        },
        {
            "session_id": "sess_1",
            "seq": 10,
            "type": "BILL_PAY",
            "ts": "2026-05-01T22:09:00+06:00",
            "received_at": "2026-05-01T22:09:01+06:00",
            "customer": base_customer(),
            "account_id": "acc_1",
            "amount": 800,
            "biller_category": "ELECTRICITY",
        },
        {
            "session_id": "sess_1",
            "seq": 11,
            "type": "SALARY_CREDIT",
            "ts": "2026-05-01T22:10:00+06:00",
            "received_at": "2026-05-01T22:10:01+06:00",
            "customer": base_customer(),
            "account_id": "acc_1",
            "amount": 45000,
            "source": "ACME_LTD",
        },
        {
            "session_id": "sess_1",
            "seq": 12,
            "type": "REMITTANCE_IN",
            "ts": "2026-05-01T22:11:00+06:00",
            "received_at": "2026-05-01T22:11:01+06:00",
            "customer": base_customer(),
            "account_id": "acc_1",
            "amount": 30000,
            "source_country": "AE",
        },
        {
            "session_id": "sess_1",
            "seq": 13,
            "type": "RULES_UPDATE",
            "ts": "2026-05-01T22:12:00+06:00",
            "received_at": "2026-05-01T22:12:01+06:00",
            "rules": {
                "version": "v2",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [],
            },
        },
        {
            "session_id": "sess_1",
            "seq": 14,
            "type": "ANALYST_VERDICT",
            "ts": "2026-05-01T22:13:00+06:00",
            "received_at": "2026-05-01T22:13:01+06:00",
            "ref_seq": 7,
            "verdict": "LEGIT",
        },
        {
            "session_id": "sess_1",
            "seq": 15,
            "type": "SESSION_END",
            "ts": "2026-05-02T06:00:00+06:00",
            "received_at": "2026-05-02T06:00:01+06:00",
        },
    ]

    money_types = {
        "TRANSFER",
        "MFS_CASHOUT",
        "CARD_TXN",
        "BILL_PAY",
        "SALARY_CREDIT",
        "REMITTANCE_IN",
    }
    assert len(events) == 15
    for ev in events:
        resp = api_client.post("/decide", json=ev)
        assert resp.status_code == 200, f"Failed on {ev['type']}: {resp.text}"
        expected_decision = "APPROVE" if ev["type"] in money_types else "ACK"
        assert resp.json()["decision"] == expected_decision


def test_is_strict_int_helper_and_direct_validate_event() -> None:
    assert is_strict_int(0) is True
    assert is_strict_int(42) is True
    assert is_strict_int(True) is False
    assert is_strict_int(False) is False
    assert is_strict_int(1.0) is False

    with pytest.raises(ValidationError) as exc_info:
        validate_event(b"[]", {})
    assert exc_info.value.status_code == 400
    assert exc_info.value.error_code == "MALFORMED_JSON"


@pytest.mark.asyncio
async def test_async_httpx_client_end_to_end() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        h = await ac.get("/health")
        assert h.status_code == 200
        assert h.json() == {"status": "ok"}

        s = await ac.post("/decide", json=session_start_event())
        assert s.status_code == 200

        # CARD_TXN with invalid entry_mode -> 400 INVALID_FIELD
        bad_card = {
            "session_id": "sess_1",
            "seq": 2,
            "type": "CARD_TXN",
            "ts": "2026-05-01T22:08:00+06:00",
            "received_at": "2026-05-01T22:08:01+06:00",
            "customer": base_customer(),
            "account_id": "acc_1",
            "amount": 1500,
            "card_id": "card_9",
            "merchant": {"id": "m_1", "category": "ECOM", "country": "SG"},
            "entry_mode": "ATM",
        }
        r = await ac.post("/decide", json=bad_card)
        assert r.status_code == 400
        assert r.json() == {"error": "INVALID_FIELD"}

