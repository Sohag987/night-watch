"""Integration tests for Step 3: 7-step bank pipeline, OOO sequencer, concurrency & idempotency."""

from __future__ import annotations

import asyncio
import copy
import random
from typing import Any

import httpx
import pytest

from app.main import app, sequencer
from app.sequencer import strict_json_equal


@pytest.fixture(autouse=True)
def reset_sequencer() -> None:
    sequencer.clear()
    yield
    sequencer.clear()


def make_customer(cust_id: str = "C-1") -> dict[str, Any]:
    return {
        "id": cust_id,
        "segment": "SALARIED",
        "age_band": "26-35",
        "account_age_days": 365,
        "last_active_days": 1,
        "avg_monthly_out": 50000,
        "home_geo": "BD-DHK",
    }


def make_session_start(
    session_id: str = "S-1",
    *,
    accounts: list[dict[str, Any]] | None = None,
    rules: dict[str, Any] | None = None,
    hold_capacity_per_hour: int = 5,
    gap_timeout_ms: int = 100,
) -> dict[str, Any]:
    if accounts is None:
        accounts = [
            {"account_id": "A-1", "customer_id": "C-1", "balance": 100000},
            {"account_id": "A-2", "customer_id": "C-2", "balance": 20000},
        ]
    if rules is None:
        rules = {
            "version": "v1",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [],
        }
    return {
        "session_id": session_id,
        "seq": 1,
        "type": "SESSION_START",
        "ts": "2026-05-01T22:00:00+06:00",
        "received_at": "2026-05-01T22:00:00+06:00",
        "config": {
            "night_start": "2026-05-01T22:00:00+06:00",
            "night_end": "2026-05-02T06:00:00+06:00",
            "hold_capacity_per_hour": hold_capacity_per_hour,
            "gap_timeout_ms": gap_timeout_ms,
            "accounts": accounts,
            "rules": rules,
        },
    }


def make_transfer(
    seq: int,
    *,
    session_id: str = "S-1",
    ts: str = "2026-05-01T22:10:00+06:00",
    cust_id: str = "C-1",
    account_id: str = "A-1",
    amount: int = 5000,
    rail: str = "NPSB",
    cp_account_id: str = "EXT-99",
    first_seen: str | None = None,
) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "TRANSFER",
        "ts": ts,
        "received_at": ts,
        "customer": make_customer(cust_id),
        "account_id": account_id,
        "amount": amount,
        "rail": rail,
        "device_id": "D-1",
        "geo": "BD-DHK",
        "counterparty": {
            "account_id": cp_account_id,
            "bank": "BRAC",
            "name": "Receiver",
            "first_seen": first_seen,
        },
    }


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    )


# ---------------------------------------------------------------------------
# 1. Out-of-Order Wave ([4, 3])
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_out_of_order_wave_executes_in_strict_seq_order() -> None:
    rules = {
        "version": "v1",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-ATO",
                "priority": 10,
                "enabled": True,
                "when": {
                    "all": [
                        {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 30},
                        {"fact": "f.failed_logins_45m", "op": "gte", "value": 1},
                    ]
                },
                "then": {
                    "decision": "HOLD",
                    "reason": "ATO_SUSPECTED",
                    "freeze": False,
                },
                "stop": True,
            }
        ],
    }

    async with _client() as ac:
        r1 = await ac.post(
            "/decide", json=make_session_start(rules=rules, gap_timeout_ms=500)
        )
        assert r1.status_code == 200
        assert r1.json() == {
            "decision": "ACK",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
        }

        # seq=2 arrives in order
        ev2 = {
            "session_id": "S-1",
            "seq": 2,
            "type": "DEVICE_CHANGE",
            "ts": "2026-05-01T22:01:00+06:00",
            "received_at": "2026-05-01T22:01:00+06:00",
            "customer": make_customer("C-1"),
            "old_device_id": "D-0",
            "new_device_id": "D-1",
        }
        assert (await ac.post("/decide", json=ev2)).status_code == 200

        # Wave [4, 3]: send seq=4 (SIM_SWAP) first, then 20ms later send seq=3 (failed LOGIN)
        ev4 = {
            "session_id": "S-1",
            "seq": 4,
            "type": "SIM_SWAP",
            "ts": "2026-05-01T22:05:00+06:00",
            "received_at": "2026-05-01T22:05:00+06:00",
            "customer": make_customer("C-1"),
        }
        ev3 = {
            "session_id": "S-1",
            "seq": 3,
            "type": "LOGIN",
            "ts": "2026-05-01T22:03:00+06:00",
            "received_at": "2026-05-01T22:03:02+06:00",
            "customer": make_customer("C-1"),
            "device_id": "D-1",
            "geo": "BD-DHK",
            "success": False,
        }

        async def send_delayed_seq3() -> httpx.Response:
            await asyncio.sleep(0.02)
            return await ac.post("/decide", json=ev3)

        r4, r3 = await asyncio.gather(
            ac.post("/decide", json=ev4),
            send_delayed_seq3(),
        )
        assert r3.status_code == 200
        assert r4.status_code == 200

        # Verify history recorded [1, 2, 3, 4] in exact seq order
        hist_seqs = [e["seq"] for e in sequencer.sessions["S-1"].history]
        assert hist_seqs == [1, 2, 3, 4]

        # seq=5 (login ok) & seq=6 (TRANSFER) -> sees both seq=3 and seq=4 in history
        ev5 = {
            "session_id": "S-1",
            "seq": 5,
            "type": "LOGIN",
            "ts": "2026-05-01T22:06:00+06:00",
            "received_at": "2026-05-01T22:06:00+06:00",
            "customer": make_customer("C-1"),
            "device_id": "D-1",
            "geo": "BD-DHK",
            "success": True,
        }
        assert (await ac.post("/decide", json=ev5)).status_code == 200

        r6 = await ac.post(
            "/decide",
            json=make_transfer(6, ts="2026-05-01T22:15:00+06:00", amount=10000),
        )
        assert r6.status_code == 200
        body6 = r6.json()
        assert body6["decision"] == "HOLD"
        assert body6["reason_codes"] == ["ATO_SUSPECTED"]
        assert body6["matched_rules"] == ["R-ATO"]
        assert body6["facts"] == {
            "f.mins_since_sim_swap": 10,
            "f.failed_logins_45m": 1,
        }


# ---------------------------------------------------------------------------
# 2. Gap Timeout, STALE_SEQ, and 400 Not Consuming Seq
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gap_timeout_stale_seq_and_invalid_400_does_not_consume_seq() -> None:
    async with _client() as ac:
        await ac.post("/decide", json=make_session_start(gap_timeout_ms=100))

        # 400 invalid event at seq=2 MUST NOT consume seq=2
        bad_ev2 = make_transfer(2, amount=-50)
        r_bad = await ac.post("/decide", json=bad_ev2)
        assert r_bad.status_code == 400
        assert r_bad.json() == {"error": "INVALID_FIELD"}

        # Valid seq=2 immediately succeeds because seq=2 was not consumed
        r_ok2 = await ac.post("/decide", json=make_transfer(2, amount=1000))
        assert r_ok2.status_code == 200
        assert r_ok2.json()["balance_after"] == 99000

        # Now skip seq=3 and send seq=4 -> waits ~100ms gap timeout, then drains and succeeds
        r4 = await ac.post("/decide", json=make_transfer(4, amount=2000))
        assert r4.status_code == 200
        assert r4.json()["balance_after"] == 97000

        # Late seq=3 arrives after gap timeout skipped past 3 -> 409 STALE_SEQ
        r_late3 = await ac.post("/decide", json=make_transfer(3, amount=1000))
        assert r_late3.status_code == 409
        assert r_late3.json() == {"error": "STALE_SEQ"}
        # Balance unchanged by rejected stale event
        assert sequencer.sessions["S-1"].accounts["A-1"] == 97000


# ---------------------------------------------------------------------------
# 3. Idempotency, Payload Mismatch (including 1 vs True), & Buffered Duplicates
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_idempotency_after_rules_update_payload_mismatch_and_buffered_dup() -> None:
    assert strict_json_equal({"x": 1}, {"x": True}) is False
    assert strict_json_equal({"x": 1, "y": [2]}, {"y": [2], "x": 1}) is True

    async with _client() as ac:
        await ac.post("/decide", json=make_session_start(gap_timeout_ms=300))

        # Execute seq=2 (APPROVE, balance 100000 -> 95000)
        ev2 = make_transfer(2, amount=5000)
        ev2["extra_flag"] = 1
        r2_first = await ac.post("/decide", json=ev2)
        assert r2_first.status_code == 200
        assert r2_first.json()["decision"] == "APPROVE"
        assert r2_first.json()["balance_after"] == 95000

        # seq=3: RULES_UPDATE changes default to DECLINE
        ev3_rules = {
            "session_id": "S-1",
            "seq": 3,
            "type": "RULES_UPDATE",
            "ts": "2026-05-01T22:12:00+06:00",
            "received_at": "2026-05-01T22:12:00+06:00",
            "rules": {
                "version": "v2",
                "default": {"decision": "DECLINE", "reason": "LOCKDOWN"},
                "rules": [],
            },
        }
        assert (await ac.post("/decide", json=ev3_rules)).status_code == 200

        # Resend exact seq=2 AFTER RULES_UPDATE -> replays original 200 APPROVE, no double debit!
        r2_replay = await ac.post("/decide", json=copy.deepcopy(ev2))
        assert r2_replay.status_code == 200
        assert r2_replay.json() == r2_first.json()
        assert sequencer.sessions["S-1"].accounts["A-1"] == 95000

        # Resend seq=2 with 1 changed to True (strict type difference) -> 409 PAYLOAD_MISMATCH
        ev2_bool_mismatch = copy.deepcopy(ev2)
        ev2_bool_mismatch["extra_flag"] = True
        r2_mismatch = await ac.post("/decide", json=ev2_bool_mismatch)
        assert r2_mismatch.status_code == 409
        assert r2_mismatch.json() == {"error": "PAYLOAD_MISMATCH"}

        # Buffered duplicate: send seq=5 twice while waiting for missing seq=4,
        # plus one conflicting seq=5 payload while buffered, then send seq=4.
        ev5 = make_transfer(5, amount=3000)
        ev5_conflict = make_transfer(5, amount=9999)
        ev4 = make_transfer(4, amount=2000)

        async def check_buffered_conflict_and_unblock() -> httpx.Response:
            await asyncio.sleep(0.03)
            # While seq=5 is still buffered, conflicting seq=5 must return 409 immediately
            rc = await ac.post("/decide", json=ev5_conflict)
            assert rc.status_code == 409
            assert rc.json() == {"error": "PAYLOAD_MISMATCH"}
            return await ac.post("/decide", json=ev4)

        r5_a, r5_b, r4 = await asyncio.gather(
            ac.post("/decide", json=ev5),
            ac.post("/decide", json=copy.deepcopy(ev5)),
            check_buffered_conflict_and_unblock(),
        )
        assert r4.status_code == 200
        assert r5_a.status_code == 200
        assert r5_b.status_code == 200
        assert r5_a.json() == r5_b.json()
        assert r5_a.json()["decision"] == "DECLINE"
        assert r5_a.json()["reason_codes"] == ["LOCKDOWN"]


# ---------------------------------------------------------------------------
# 4. 7-Step Pipeline, Hold Capacity, Analyst Verdicts, Internal Transfers, Freeze
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_seven_step_pipeline_holds_capacity_verdicts_and_freezes() -> None:
    rules = {
        "version": "v1",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-CONFIRMED-FRAUD-PAYEE",
                "priority": 5,
                "enabled": True,
                "when": {
                    "fact": "counterparty.confirmed_fraud",
                    "op": "eq",
                    "value": True,
                },
                "then": {
                    "decision": "DECLINE",
                    "reason": "KNOWN_MULE",
                    "freeze": True,
                },
                "stop": True,
            },
            {
                "id": "R-HOLD-NEW",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "counterparty.is_new", "op": "eq", "value": True},
                "then": {
                    "decision": "HOLD",
                    "reason": "NEW_PAYEE_HOLD",
                    "freeze": False,
                },
                "stop": True,
            },
        ],
    }

    async with _client() as ac:
        # hold_capacity_per_hour = 1, A-1=10000, A-2=2000
        await ac.post(
            "/decide",
            json=make_session_start(
                accounts=[
                    {"account_id": "A-1", "customer_id": "C-1", "balance": 10000},
                    {"account_id": "A-2", "customer_id": "C-2", "balance": 2000},
                ],
                rules=rules,
                hold_capacity_per_hour=1,
            ),
        )

        # seq=2: Insufficient funds check (Step 3) runs before rules
        r2 = await ac.post(
            "/decide", json=make_transfer(2, amount=50000, first_seen=None)
        )
        assert r2.status_code == 200
        assert r2.json()["decision"] == "DECLINE"
        assert r2.json()["reason_codes"] == ["INSUFFICIENT_FUNDS"]
        assert "facts" not in r2.json()
        assert r2.json()["balance_after"] == 10000

        # seq=3: 1st HOLD in hour 22 (INTERNAL transfer A-1 -> A-2 of 3000)
        # Debits A-1 to 7000, does NOT credit A-2 yet!
        r3 = await ac.post(
            "/decide",
            json=make_transfer(
                3,
                ts="2026-05-01T22:15:00+06:00",
                amount=3000,
                rail="INTERNAL",
                cp_account_id="A-2",
                first_seen=None,
            ),
        )
        assert r3.json()["decision"] == "HOLD"
        assert r3.json()["reason_codes"] == ["NEW_PAYEE_HOLD"]
        assert r3.json()["matched_rules"] == ["R-HOLD-NEW"]
        assert r3.json()["balance_after"] == 7000
        assert sequencer.sessions["S-1"].accounts["A-2"] == 2000

        # seq=4: 2nd HOLD in same Dhaka hour 22 -> overflows capacity (1) -> APPROVE!
        # matched_rules preserved as ["R-HOLD-NEW"], reason_codes = ["HOLD_CAPACITY_EXCEEDED"]
        r4 = await ac.post(
            "/decide",
            json=make_transfer(
                4,
                ts="2026-05-01T22:20:00+06:00",
                amount=1000,
                cp_account_id="MULE-1",
                first_seen=None,
            ),
        )
        assert r4.json()["decision"] == "APPROVE"
        assert r4.json()["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
        assert r4.json()["matched_rules"] == ["R-HOLD-NEW"]
        assert r4.json()["balance_after"] == 6000

        # seq=5: ANALYST_VERDICT LEGIT on seq=3 (INTERNAL hold) -> credits A-2 (+3000 -> 5000)
        r5 = await ac.post(
            "/decide",
            json={
                "session_id": "S-1",
                "seq": 5,
                "type": "ANALYST_VERDICT",
                "ts": "2026-05-01T22:25:00+06:00",
                "received_at": "2026-05-01T22:25:00+06:00",
                "ref_seq": 3,
                "verdict": "LEGIT",
            },
        )
        assert r5.status_code == 200
        assert sequencer.sessions["S-1"].accounts["A-2"] == 5000
        assert sequencer.sessions["S-1"].accounts["A-1"] == 6000

        # seq=6: Another HOLD in hour 22 after seq=3 verdict -> capacity STILL exhausted!
        r6 = await ac.post(
            "/decide",
            json=make_transfer(
                6,
                ts="2026-05-01T22:30:00+06:00",
                amount=500,
                cp_account_id="EXT-2",
                first_seen=None,
            ),
        )
        assert r6.json()["decision"] == "APPROVE"
        assert r6.json()["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
        assert r6.json()["balance_after"] == 5500

        # seq=7: Next Dhaka hour (23:05) -> fresh hourly hold capacity -> HOLD!
        r7 = await ac.post(
            "/decide",
            json=make_transfer(
                7,
                ts="2026-05-01T23:05:00+06:00",
                amount=1500,
                cp_account_id="EXT-3",
                first_seen=None,
            ),
        )
        assert r7.json()["decision"] == "HOLD"
        assert r7.json()["balance_after"] == 4000

        # seq=8: ANALYST_VERDICT FRAUD on held seq=7 -> refunds 1500 back to A-1 (4000 -> 5500)
        await ac.post(
            "/decide",
            json={
                "session_id": "S-1",
                "seq": 8,
                "type": "ANALYST_VERDICT",
                "ts": "2026-05-01T23:10:00+06:00",
                "received_at": "2026-05-01T23:10:00+06:00",
                "ref_seq": 7,
                "verdict": "FRAUD",
            },
        )
        assert sequencer.sessions["S-1"].accounts["A-1"] == 5500

        # seq=9: ANALYST_VERDICT FRAUD on seq=4 (which was APPROVE'd to MULE-1!)
        # Marks MULE-1 in confirmed_fraud_payees without refunding non-held transfer
        await ac.post(
            "/decide",
            json={
                "session_id": "S-1",
                "seq": 9,
                "type": "ANALYST_VERDICT",
                "ts": "2026-05-01T23:12:00+06:00",
                "received_at": "2026-05-01T23:12:00+06:00",
                "ref_seq": 4,
                "verdict": "FRAUD",
            },
        )
        assert sequencer.sessions["S-1"].accounts["A-1"] == 5500
        assert "MULE-1" in sequencer.sessions["S-1"].confirmed_fraud_payees

        # seq=10: Transfer to MULE-1 -> matches R-CONFIRMED-FRAUD-PAYEE -> DECLINE + FREEZE!
        r10 = await ac.post(
            "/decide",
            json=make_transfer(
                10,
                ts="2026-05-01T23:15:00+06:00",
                amount=1000,
                cp_account_id="MULE-1",
                first_seen="2025-01-01",
            ),
        )
        assert r10.json()["decision"] == "DECLINE"
        assert r10.json()["reason_codes"] == ["KNOWN_MULE"]
        assert r10.json()["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
        assert r10.json()["balance_after"] == 5500

        # seq=11: Frozen account blocks money-out at Step 2 BEFORE insufficient funds (amount=999999)
        r11 = await ac.post(
            "/decide",
            json=make_transfer(11, ts="2026-05-01T23:16:00+06:00", amount=999999),
        )
        assert r11.json()["decision"] == "DECLINE"
        assert r11.json()["reason_codes"] == ["ACCOUNT_FROZEN"]
        assert "facts" not in r11.json()
        assert r11.json()["balance_after"] == 5500

        # seq=12: SALARY_CREDIT still credits frozen account A-1 (5500 + 10000 = 15500)
        r12 = await ac.post(
            "/decide",
            json={
                "session_id": "S-1",
                "seq": 12,
                "type": "SALARY_CREDIT",
                "ts": "2026-05-01T23:20:00+06:00",
                "received_at": "2026-05-01T23:20:00+06:00",
                "customer": make_customer("C-1"),
                "account_id": "A-1",
                "amount": 10000,
                "source": "EMPLOYER",
            },
        )
        assert r12.status_code == 200
        assert r12.json()["decision"] == "APPROVE"
        assert r12.json()["balance_after"] == 15500
        assert "facts" not in r12.json()


# ---------------------------------------------------------------------------
# 5. Rush-Hour Concurrency (30 Concurrent Transfers on Same Account)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rush_hour_30_concurrent_transfers_never_overdraw() -> None:
    async with _client() as ac:
        await ac.post(
            "/decide",
            json=make_session_start(
                accounts=[{"account_id": "A-1", "customer_id": "C-1", "balance": 10000}],
                gap_timeout_ms=1500,
            ),
        )

        seqs = list(range(2, 32))  # 30 transfers of 1000 each
        rng = random.Random(42)
        rng.shuffle(seqs)

        responses = await asyncio.gather(
            *(ac.post("/decide", json=make_transfer(s, amount=1000)) for s in seqs)
        )

        assert all(r.status_code == 200 for r in responses)
        bodies = [r.json() for r in responses]

        approved = [b for b in bodies if b["decision"] == "APPROVE"]
        declined = [b for b in bodies if b["decision"] == "DECLINE"]

        assert len(approved) == 10
        assert len(declined) == 20
        assert sorted(b["balance_after"] for b in approved) == [
            0,
            1000,
            2000,
            3000,
            4000,
            5000,
            6000,
            7000,
            8000,
            9000,
        ]
        assert all(b["reason_codes"] == ["INSUFFICIENT_FUNDS"] for b in declined)
        assert all(b["balance_after"] == 0 for b in declined)
        assert sequencer.sessions["S-1"].accounts["A-1"] == 0


# ---------------------------------------------------------------------------
# 6. 422 COMPILATION_FAILED on SESSION_START & RULES_UPDATE
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_compilation_failed_on_session_start_and_rules_update(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    uncompilable_rules = {
        "version": "v-bad",
        "default": {"decision": "HOLD", "reason": "FALLBACK_REVIEW"},
        "rules": [
            {
                "id": "R-RAW",
                "priority": 1,
                "enabled": True,
                "text": "uncompiled natural language rule",
            }
        ],
    }

    async with _client() as ac:
        # 1. Failed SESSION_START -> 422, cached for duplicate seq=1, session active with default
        start_ev = make_session_start(
            session_id="S-FAIL-START", rules=uncompilable_rules
        )
        r1 = await ac.post("/decide", json=start_ev)
        assert r1.status_code == 422
        assert r1.json() == {"error": "COMPILATION_FAILED"}

        # Duplicate seq=1 returns cached 422
        r1_dup = await ac.post("/decide", json=copy.deepcopy(start_ev))
        assert r1_dup.status_code == 422
        assert r1_dup.json() == {"error": "COMPILATION_FAILED"}

        # Subsequent money-out event uses ruleset.default ("HOLD" / "FALLBACK_REVIEW")
        r2 = await ac.post(
            "/decide",
            json=make_transfer(2, session_id="S-FAIL-START", amount=1000),
        )
        assert r2.status_code == 200
        assert r2.json()["decision"] == "HOLD"
        assert r2.json()["reason_codes"] == ["FALLBACK_REVIEW"]

        # 2. Valid SESSION_START followed by failed RULES_UPDATE
        good_rules = {
            "version": "v1",
            "default": {"decision": "DECLINE", "reason": "STRICT_DEFAULT"},
            "rules": [],
        }
        await ac.post(
            "/decide", json=make_session_start(session_id="S-UPD", rules=good_rules)
        )

        bad_upd = {
            "session_id": "S-UPD",
            "seq": 2,
            "type": "RULES_UPDATE",
            "ts": "2026-05-01T22:05:00+06:00",
            "received_at": "2026-05-01T22:05:00+06:00",
            "rules": uncompilable_rules,
        }
        ru = await ac.post("/decide", json=bad_upd)
        assert ru.status_code == 422
        assert ru.json() == {"error": "COMPILATION_FAILED"}

        # seq=2 WAS consumed (next_expected_seq == 3) and previous ruleset stays active!
        assert sequencer.sessions["S-UPD"].next_expected_seq == 3
        assert len(sequencer.sessions["S-UPD"].history) == 1  # failed update not in history

        r3 = await ac.post(
            "/decide", json=make_transfer(3, session_id="S-UPD", amount=1000)
        )
        assert r3.status_code == 200
        assert r3.json()["decision"] == "DECLINE"
        assert r3.json()["reason_codes"] == ["STRICT_DEFAULT"]


# ---------------------------------------------------------------------------
# 7. Cross-Session Isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cross_session_isolation() -> None:
    freeze_rules = {
        "version": "v1",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-FREEZE",
                "priority": 1,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "gte", "value": 50000},
                "then": {"decision": "DECLINE", "reason": "BIG_TXN", "freeze": True},
                "stop": True,
            }
        ],
    }

    async with _client() as ac:
        await asyncio.gather(
            ac.post(
                "/decide",
                json=make_session_start(session_id="S-A", rules=freeze_rules),
            ),
            ac.post("/decide", json=make_session_start(session_id="S-B")),
        )

        # Freeze A-1 in S-A; debit A-1 in S-B concurrently
        ra2, rb2 = await asyncio.gather(
            ac.post(
                "/decide", json=make_transfer(2, session_id="S-A", amount=60000)
            ),
            ac.post(
                "/decide", json=make_transfer(2, session_id="S-B", amount=15000)
            ),
        )
        assert ra2.json()["decision"] == "DECLINE"
        assert ra2.json()["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
        assert rb2.json()["decision"] == "APPROVE"
        assert rb2.json()["balance_after"] == 85000

        # S-B's A-1 is still completely unfrozen and independent of S-A
        rb3 = await ac.post(
            "/decide", json=make_transfer(3, session_id="S-B", amount=5000)
        )
        assert rb3.json()["decision"] == "APPROVE"
        assert rb3.json()["balance_after"] == 80000
        assert sequencer.sessions["S-A"].accounts["A-1"] == 100000


@pytest.mark.asyncio
async def test_internal_approve_remittance_session_start_dup_and_chained_gaps() -> None:
    async with _client() as ac:
        start_ev = make_session_start(session_id="S-EXTRA", gap_timeout_ms=60)
        r1 = await ac.post("/decide", json=start_ev)
        assert r1.status_code == 200

        # Duplicate SESSION_START with identical payload -> 200 ACK
        r1_dup = await ac.post("/decide", json=copy.deepcopy(start_ev))
        assert r1_dup.status_code == 200
        assert r1_dup.json() == r1.json()

        # SESSION_START at seq=1 with modified payload -> 409 PAYLOAD_MISMATCH
        start_diff = copy.deepcopy(start_ev)
        start_diff["config"]["hold_capacity_per_hour"] = 99
        r1_diff = await ac.post("/decide", json=start_diff)
        assert r1_diff.status_code == 409
        assert r1_diff.json() == {"error": "PAYLOAD_MISMATCH"}

        # Immediate APPROVE on INTERNAL transfer credits receiver A-2 immediately
        r2 = await ac.post(
            "/decide",
            json=make_transfer(
                2,
                session_id="S-EXTRA",
                amount=4000,
                rail="INTERNAL",
                cp_account_id="A-2",
                first_seen="2025-01-01",
            ),
        )
        assert r2.status_code == 200
        assert r2.json()["decision"] == "APPROVE"
        assert r2.json()["balance_after"] == 96000
        assert sequencer.sessions["S-EXTRA"].accounts["A-2"] == 24000

        # Chained gaps: skip seq=3 and seq=5, send seq=4 (TRANSFER) and seq=6 (REMITTANCE_IN) concurrently
        ev4 = make_transfer(4, session_id="S-EXTRA", amount=1000)
        ev6 = {
            "session_id": "S-EXTRA",
            "seq": 6,
            "type": "REMITTANCE_IN",
            "ts": "2026-05-01T22:20:00+06:00",
            "received_at": "2026-05-01T22:20:00+06:00",
            "customer": make_customer("C-1"),
            "account_id": "A-1",
            "amount": 5000,
            "source_country": "AE",
        }
        r4, r6 = await asyncio.gather(
            ac.post("/decide", json=ev4),
            ac.post("/decide", json=ev6),
        )
        assert r4.status_code == 200
        assert r4.json()["balance_after"] == 95000
        assert r6.status_code == 200
        assert r6.json()["decision"] == "APPROVE"
        assert r6.json()["balance_after"] == 100000

