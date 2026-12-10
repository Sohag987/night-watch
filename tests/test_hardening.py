"""Step 5 adversarial regression & hidden-trap hardening tests."""

from __future__ import annotations

from typing import Any
import unicodedata

import httpx
import pytest

from app.deterministic_parser import parse_rule_deterministic
from app.facts import BUILTIN_FACTS, FEATURE_SPECS, compute_feature
from app.main import app, sequencer
from app.rule_compiler import (
    GEMINI_SYSTEM_INSTRUCTION,
    _strip_markdown_fences,
    clear_rule_cache,
    compile_ruleset,
    validate_compiled_rule,
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    sequencer.clear()
    clear_rule_cache()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    yield
    sequencer.clear()
    clear_rule_cache()


def _cust(
    cid: str = "C-1",
    *,
    segment: str = "ELDERLY",
    age_band: str = "60+",
    avg_out: int = 50000,
    home_geo: str = "BD-DHK",
) -> dict[str, Any]:
    return {
        "id": cid,
        "segment": segment,
        "age_band": age_band,
        "account_age_days": 800,
        "last_active_days": 2,
        "avg_monthly_out": avg_out,
        "home_geo": home_geo,
    }


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    )


# ---------------------------------------------------------------------------
# Trap 1: include_current=True on Non-Qualifying vs Qualifying Current Events
# ---------------------------------------------------------------------------


def test_trap1_include_current_non_qualifying_vs_qualifying_events() -> None:
    # Current event is a TRANSFER (has account_id="A-1", NOT an MFS_CASHOUT)
    cur_transfer = {
        "seq": 5,
        "type": "TRANSFER",
        "ts": "2026-05-01T23:00:00+06:00",
        "received_at": "2026-05-01T23:00:00+06:00",
        "customer": _cust("C-1"),
        "account_id": "A-1",
        "amount": 15000,
        "rail": "NPSB",
        "device_id": "D-1",
        "geo": "BD-DHK",
        "counterparty": {
            "account_id": "CP-1",
            "bank": "BRAC",
            "name": "Payee",
            "first_seen": None,
        },
    }

    # Empty history: f.agents_90m on TRANSFER has grouping key account_id -> returns 0 (not None, not 1)
    assert compute_feature("f.agents_90m", cur_transfer, []) == 0

    # With 2 past MFS_CASHOUTs on A-1 -> counts those 2 agents, ignores current TRANSFER
    cashout_hist = [
        {
            "seq": 1,
            "type": "MFS_CASHOUT",
            "ts": "2026-05-01T22:00:00+06:00",
            "account_id": "A-1",
            "amount": 2000,
            "agent_id": "AG-1",
        },
        {
            "seq": 2,
            "type": "MFS_CASHOUT",
            "ts": "2026-05-01T22:30:00+06:00",
            "account_id": "A-1",
            "amount": 3000,
            "agent_id": "AG-2",
        },
    ]
    assert compute_feature("f.agents_90m", cur_transfer, cashout_hist) == 2

    # f.out_sum_30m_inc on qualifying TRANSFER includes current 15000 + past 3000 (at 22:30, exact 30m boundary!) = 18000
    assert compute_feature("f.out_sum_30m_inc", cur_transfer, cashout_hist) == 18000
    assert compute_feature("f.out_sum_30m", cur_transfer, cashout_hist) == 3000

    # f.out_sum_30m_inc on non-qualifying SALARY_CREDIT (has account_id="A-1", not money-out) -> 3000
    cur_salary = {
        "seq": 6,
        "type": "SALARY_CREDIT",
        "ts": "2026-05-01T23:00:00+06:00",
        "account_id": "A-1",
        "amount": 99999,
        "customer": _cust("C-1"),
        "source": "CORP",
    }
    assert compute_feature("f.out_sum_30m_inc", cur_salary, cashout_hist) == 3000

    # f.card_max_120m on qualifying CARD_TXN includes current amount
    cur_card = {
        "seq": 7,
        "type": "CARD_TXN",
        "ts": "2026-05-01T23:00:00+06:00",
        "account_id": "A-1",
        "card_id": "CARD-7",
        "amount": 42000,
        "customer": _cust("C-1"),
        "merchant": {"id": "M-1", "category": "AIR", "country": "BD"},
        "entry_mode": "ONLINE",
    }
    assert compute_feature("f.card_max_120m", cur_card, []) == 42000


# ---------------------------------------------------------------------------
# Trap 2: HOLD_CAPACITY_EXCEEDED on INTERNAL Transfer Credits Receiver Immediately
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_trap2_hold_capacity_exceeded_on_internal_transfer() -> None:
    async with _client() as ac:
        start_ev = {
            "session_id": "S-TRAP2",
            "seq": 1,
            "type": "SESSION_START",
            "ts": "2026-05-01T22:00:00+06:00",
            "received_at": "2026-05-01T22:00:00+06:00",
            "config": {
                "night_start": "2026-05-01T22:00:00+06:00",
                "night_end": "2026-05-02T06:00:00+06:00",
                "hold_capacity_per_hour": 1,
                "gap_timeout_ms": 100,
                "accounts": [
                    {"account_id": "A-1", "customer_id": "C-1", "balance": 50000},
                    {"account_id": "A-2", "customer_id": "C-2", "balance": 10000},
                ],
                "rules": {
                    "version": "v1",
                    "default": {"decision": "APPROVE", "reason": "NONE"},
                    "rules": [
                        {
                            "id": "R-HOLD-ALL-NEW",
                            "priority": 10,
                            "enabled": True,
                            "text": "If the counterparty is new, then hold it as account takeover.",
                        }
                    ],
                },
            },
        }
        assert (await ac.post("/decide", json=start_ev)).status_code == 200

        # 1st INTERNAL transfer -> HOLD (A-1: 50000 -> 46000, A-2 stays 10000, open_holds has seq 2)
        r2 = await ac.post(
            "/decide",
            json={
                "session_id": "S-TRAP2",
                "seq": 2,
                "type": "TRANSFER",
                "ts": "2026-05-01T22:10:00+06:00",
                "received_at": "2026-05-01T22:10:00+06:00",
                "customer": _cust("C-1"),
                "account_id": "A-1",
                "amount": 4000,
                "rail": "INTERNAL",
                "device_id": "D-1",
                "geo": "BD-DHK",
                "counterparty": {
                    "account_id": "A-2",
                    "bank": "SAME",
                    "name": "Peer",
                    "first_seen": None,
                },
            },
        )
        assert r2.json()["decision"] == "HOLD"
        assert sequencer.sessions["S-TRAP2"].accounts["A-1"] == 46000
        assert sequencer.sessions["S-TRAP2"].accounts["A-2"] == 10000
        assert 2 in sequencer.sessions["S-TRAP2"].open_holds

        # 2nd INTERNAL transfer in same hour -> degrades to APPROVE via HOLD_CAPACITY_EXCEEDED!
        r3 = await ac.post(
            "/decide",
            json={
                "session_id": "S-TRAP2",
                "seq": 3,
                "type": "TRANSFER",
                "ts": "2026-05-01T22:15:00+06:00",
                "received_at": "2026-05-01T22:15:00+06:00",
                "customer": _cust("C-1"),
                "account_id": "A-1",
                "amount": 6000,
                "rail": "INTERNAL",
                "device_id": "D-1",
                "geo": "BD-DHK",
                "counterparty": {
                    "account_id": "A-2",
                    "bank": "SAME",
                    "name": "Peer",
                    "first_seen": None,
                },
            },
        )
        b3 = r3.json()
        assert b3["decision"] == "APPROVE"
        assert b3["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
        assert b3["matched_rules"] == ["R-HOLD-ALL-NEW"]
        assert b3["actions"] == []
        assert b3["facts"] == {"counterparty.is_new": True}
        assert b3["balance_after"] == 40000

        sess = sequencer.sessions["S-TRAP2"]
        # Receiver A-2 MUST be credited immediately (+6000 -> 16000) and NO open hold for seq=3!
        assert sess.accounts["A-2"] == 16000
        assert 3 not in sess.open_holds
        assert sess.hold_usage[("2026-05-01", 22)] == 1


# ---------------------------------------------------------------------------
# Trap 3: ANALYST_VERDICT Edge Cases (Future, Skipped, Non-Money, Declined Transfer, Double Verdict)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_trap3_analyst_verdict_edge_cases() -> None:
    async with _client() as ac:
        await ac.post(
            "/decide",
            json={
                "session_id": "S-TRAP3",
                "seq": 1,
                "type": "SESSION_START",
                "ts": "2026-05-01T22:00:00+06:00",
                "received_at": "2026-05-01T22:00:00+06:00",
                "config": {
                    "night_start": "2026-05-01T22:00:00+06:00",
                    "night_end": "2026-05-02T06:00:00+06:00",
                    "hold_capacity_per_hour": 5,
                    "gap_timeout_ms": 50,
                    "accounts": [
                        {"account_id": "A-1", "customer_id": "C-1", "balance": 5000}
                    ],
                    "rules": {
                        "version": "v1",
                        "default": {"decision": "APPROVE", "reason": "NONE"},
                        "rules": [
                            {
                                "id": "R-FRAUD-CP",
                                "priority": 1,
                                "enabled": True,
                                "text": "If the payee has been confirmed as a fraudster by the bank's analysts, then decline it as mule activity.",
                            }
                        ],
                    },
                },
            },
        )

        # seq=2: LOGIN (non-money)
        await ac.post(
            "/decide",
            json={
                "session_id": "S-TRAP3",
                "seq": 2,
                "type": "LOGIN",
                "ts": "2026-05-01T22:01:00+06:00",
                "received_at": "2026-05-01T22:01:00+06:00",
                "customer": _cust("C-1"),
                "device_id": "D-1",
                "geo": "BD-DHK",
                "success": True,
            },
        )

        # Skip seq=3 (gap timeout 50ms) and send seq=4: TRANSFER of 20000 (> 5000 -> DECLINE INSUFFICIENT_FUNDS)
        r4 = await ac.post(
            "/decide",
            json={
                "session_id": "S-TRAP3",
                "seq": 4,
                "type": "TRANSFER",
                "ts": "2026-05-01T22:05:00+06:00",
                "received_at": "2026-05-01T22:05:00+06:00",
                "customer": _cust("C-1"),
                "account_id": "A-1",
                "amount": 20000,
                "rail": "NPSB",
                "device_id": "D-1",
                "geo": "BD-DHK",
                "counterparty": {
                    "account_id": "CP-DECLINED-FRAUD",
                    "bank": "CITY",
                    "name": "Scammer",
                    "first_seen": None,
                },
            },
        )
        assert r4.json()["decision"] == "DECLINE"
        assert r4.json()["reason_codes"] == ["INSUFFICIENT_FUNDS"]

        # Verdicts on: non-money seq=2, skipped seq=3, future seq=99, DECLINE'd transfer seq=4 (twice!)
        for s_idx, (ref, verd) in enumerate(
            [(2, "FRAUD"), (3, "FRAUD"), (99, "LEGIT"), (4, "FRAUD"), (4, "FRAUD")],
            start=5,
        ):
            rv = await ac.post(
                "/decide",
                json={
                    "session_id": "S-TRAP3",
                    "seq": s_idx,
                    "type": "ANALYST_VERDICT",
                    "ts": "2026-05-01T22:10:00+06:00",
                    "received_at": "2026-05-01T22:10:00+06:00",
                    "ref_seq": ref,
                    "verdict": verd,
                },
            )
            assert rv.status_code == 200
            assert rv.json()["decision"] == "ACK"

        # Balance unchanged at 5000, and CP-DECLINED-FRAUD IS marked confirmed_fraud!
        assert sequencer.sessions["S-TRAP3"].accounts["A-1"] == 5000
        assert "CP-DECLINED-FRAUD" in sequencer.sessions["S-TRAP3"].confirmed_fraud_payees

        # Subsequent small transfer (1000 <= 5000) to CP-DECLINED-FRAUD triggers R-FRAUD-CP!
        r10 = await ac.post(
            "/decide",
            json={
                "session_id": "S-TRAP3",
                "seq": 10,
                "type": "TRANSFER",
                "ts": "2026-05-01T22:12:00+06:00",
                "received_at": "2026-05-01T22:12:00+06:00",
                "customer": _cust("C-1"),
                "account_id": "A-1",
                "amount": 1000,
                "rail": "NPSB",
                "device_id": "D-1",
                "geo": "BD-DHK",
                "counterparty": {
                    "account_id": "CP-DECLINED-FRAUD",
                    "bank": "CITY",
                    "name": "Scammer",
                    "first_seen": None,
                },
            },
        )
        assert r10.json()["decision"] == "DECLINE"
        assert r10.json()["matched_rules"] == ["R-FRAUD-CP"]
        assert r10.json()["facts"] == {"counterparty.confirmed_fraud": True}


# ---------------------------------------------------------------------------
# Trap 4: Markdown Fence Stripping & Connection Error Fallback
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_trap4_markdown_code_fences_and_connect_error_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fenced = '```json\n{"compiled": [{"id": "R1"}]}\n```'
    assert _strip_markdown_fences(fenced) == '{"compiled": [{"id": "R1"}]}'

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    # 1. Gemini returns markdown-fenced JSON -> succeeds via Gemini without fallback
    async def fenced_post(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> httpx.Response:
        user_items = httpx._models.json.loads(
            kwargs["json"]["contents"][0]["parts"][0]["text"]
        )
        rid = user_items[0]["id"]
        payload = (
            "```json\n"
            + httpx._models.json.dumps(
                {
                    "compiled": [
                        {
                            "id": rid,
                            "when": {"fact": "txn.hour", "op": "lte", "value": 5},
                            "then": {
                                "decision": "HOLD",
                                "reason": "ACCOUNT_TAKEOVER",
                                "freeze": False,
                            },
                            "stop": True,
                        }
                    ]
                }
            )
            + "\n```"
        )
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": payload}]}}]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fenced_post)
    compiled = await compile_ruleset(
        {
            "version": "v1",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-FENCE",
                    "priority": 1,
                    "enabled": True,
                    "text": "If the Dhaka clock hour is 5 or less, then hold it as account takeover. Once that matches, don't check any further rules.",
                }
            ],
        }
    )
    assert compiled["rules"][0]["when"] == {"fact": "txn.hour", "op": "lte", "value": 5}

    # 2. Gemini raises ConnectError -> falls back cleanly to deterministic parser
    clear_rule_cache()

    async def connect_err_post(
        self: httpx.AsyncClient, *args: Any, **kwargs: Any
    ) -> httpx.Response:
        raise httpx.ConnectError("Network unreachable")

    monkeypatch.setattr(httpx.AsyncClient, "post", connect_err_post)
    compiled_fb = await compile_ruleset(
        {
            "version": "v2",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-NET",
                    "priority": 1,
                    "enabled": True,
                    "text": "If what the customer could still spend is less than 20000, then hold it as social engineering scam.",
                }
            ],
        }
    )
    assert compiled_fb["rules"][0]["when"] == {
        "fact": "account.balance",
        "op": "lt",
        "value": 20000,
    }


# ---------------------------------------------------------------------------
# Trap 5: Prompt Completeness & Tricky Plain-English Desk Phrases
# ---------------------------------------------------------------------------


def test_trap5_system_prompt_lists_all_57_keywords_and_tricky_phrases_parse() -> None:
    for bfact in BUILTIN_FACTS:
        assert bfact in GEMINI_SYSTEM_INSTRUCTION, f"Missing built-in {bfact} in prompt"
    for ffeat in FEATURE_SPECS:
        assert ffeat in GEMINI_SYSTEM_INSTRUCTION, f"Missing feature {ffeat} in prompt"

    cases: list[tuple[str, dict[str, Any]]] = [
        (
            "Hold it as account takeover when the transaction is outside their home city.",
            {"fact": "txn.geo_is_home", "op": "eq", "value": False},
        ),
        (
            "Approve it with no fraud reason when the payment is from the customer's home district.",
            {"fact": "txn.geo_is_home", "op": "eq", "value": True},
        ),
        (
            "Hold it as account takeover when the transaction amount as a percentage of the customer's average monthly outgoing amount is at least 300.",
            {"fact": "txn.amount_pct_of_monthly_avg", "op": "gte", "value": 300},
        ),
        (
            "Hold it as account takeover when the hour of the day in Dhaka is 4 or less.",
            {"fact": "txn.hour", "op": "lte", "value": 4},
        ),
        (
            "Hold it as social engineering scam when what the customer could still spend is no more than 10000.",
            {"fact": "account.balance", "op": "lte", "value": 10000},
        ),
        (
            "Decline it as mule activity when the payee has been confirmed as a fraudster by the bank's analysts.",
            {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True},
        ),
        (
            "Hold it as social engineering scam when how many days ago the customer first paid this payee is less than 3.",
            {"fact": "counterparty.first_seen_days", "op": "lt", "value": 3},
        ),
        (
            "Hold it as account takeover when full minutes since the customer last added this payee as a beneficiary is 10 or less.",
            {
                "fact": "counterparty.mins_since_beneficiary_add",
                "op": "lte",
                "value": 10,
            },
        ),
        (
            "Hold it as social engineering scam when the customer is aged 60 or more.",
            {"fact": "event.customer.age_band", "op": "eq", "value": "60+"},
        ),
        (
            "Hold it as mule activity when the customer is aged 18 to 25.",
            {"fact": "event.customer.age_band", "op": "eq", "value": "18-25"},
        ),
        (
            "Hold it as social engineering scam when the customer is an elderly customer.",
            {"fact": "event.customer.segment", "op": "eq", "value": "ELDERLY"},
        ),
        (
            "Approve it with no fraud reason when the customer is in the expat family segment.",
            {"fact": "event.customer.segment", "op": "eq", "value": "EXPAT_FAMILY"},
        ),
        (
            "Hold it as dormant reactivation when the transfer is sent by RTGS.",
            {"fact": "event.rail", "op": "eq", "value": "RTGS"},
        ),
        (
            "Hold it as card testing when this is an online card payment.",
            {"fact": "event.entry_mode", "op": "eq", "value": "ONLINE"},
        ),
        (
            "Approve it with no fraud reason when the card payment is at a point of sale.",
            {"fact": "event.entry_mode", "op": "eq", "value": "POS"},
        ),
    ]

    for idx, (text, expected_when) in enumerate(cases):
        parsed = validate_compiled_rule(parse_rule_deterministic(f"R-T{idx}", text))
        assert parsed["when"] == expected_when, f"Failed on {text!r}: got {parsed['when']!r}"


# ---------------------------------------------------------------------------
# Full Multi-Night Adversarial Simulation (>32-bit ints, Bangla NFC/NFD, Mule & Scam Rules)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_full_adversarial_simulation_bangla_64bit_mule_and_beneficiary() -> None:
    big_balance = 10_000_000_000  # > 32-bit signed/unsigned integer (10 billion Taka)
    big_transfer = 5_000_000_000  # 5 billion Taka

    rules = {
        "version": "v-adv",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-01-BANGLA-SCAM",
                "priority": 10,
                "enabled": True,
                "text": (
                    'If all of these hold: (1) the customer is an elderly customer, '
                    '(2) full minutes since the customer last added this payee as a beneficiary is 15 or less, '
                    'and (3) the memo contains any of these, ignoring case: "জরুরি", "লটারি", "OTP", '
                    "then hold it as social engineering scam. Once that matches, don't check any further rules."
                ),
            },
            {
                "id": "R-02-MULE-FANIN",
                "priority": 20,
                "enabled": True,
                "text": (
                    "Decline it as mule activity when the count of distinct accounts that transferred "
                    "to this counterparty in the last 60 minutes, including this transfer is at least 2 "
                    "and the count of distinct accounts that transferred to this counterparty in the "
                    "60 minutes before this one is at least 1."
                ),
            },
            {
                "id": "R-03-WHALE",
                "priority": 30,
                "enabled": True,
                "text": (
                    "If the transfer is sent by RTGS and the transfer amount is at least 4000000000 "
                    "and the count of distinct agents on MFS cashouts from this account in the last 90 minutes, "
                    "including this transaction is 0, then hold it as dormant reactivation."
                ),
            },
        ],
    }

    async with _client() as ac:
        r_start = await ac.post(
            "/decide",
            json={
                "session_id": "S-ADV",
                "seq": 1,
                "type": "SESSION_START",
                "ts": "2026-05-01T22:00:00+06:00",
                "received_at": "2026-05-01T22:00:00+06:00",
                "config": {
                    "night_start": "2026-05-01T22:00:00+06:00",
                    "night_end": "2026-05-02T06:00:00+06:00",
                    "hold_capacity_per_hour": 10,
                    "gap_timeout_ms": 100,
                    "accounts": [
                        {
                            "account_id": "A-ELDER",
                            "customer_id": "C-ELDER",
                            "balance": big_balance,
                        },
                        {
                            "account_id": "A-PEER",
                            "customer_id": "C-PEER",
                            "balance": 100000,
                        },
                    ],
                    "rules": rules,
                },
            },
        )
        assert r_start.status_code == 200

        # seq=2: BENEFICIARY_ADD for C-ELDER adding CP-SCAM
        await ac.post(
            "/decide",
            json={
                "session_id": "S-ADV",
                "seq": 2,
                "type": "BENEFICIARY_ADD",
                "ts": "2026-05-01T22:05:00+06:00",
                "received_at": "2026-05-01T22:05:00+06:00",
                "customer": _cust("C-ELDER", segment="ELDERLY", age_band="60+"),
                "beneficiary": {
                    "account_id": "CP-SCAM",
                    "bank": "BKASH",
                    "name": "Fake Agent",
                },
            },
        )

        # seq=3: TRANSFER 7 minutes later with NFD Bangla memo -> matches R-01-BANGLA-SCAM (HOLD)
        r3 = await ac.post(
            "/decide",
            json={
                "session_id": "S-ADV",
                "seq": 3,
                "type": "TRANSFER",
                "ts": "2026-05-01T22:12:00+06:00",
                "received_at": "2026-05-01T22:12:00+06:00",
                "customer": _cust("C-ELDER", segment="ELDERLY", age_band="60+"),
                "account_id": "A-ELDER",
                "amount": 25000,
                "rail": "NPSB",
                "device_id": "D-1",
                "geo": "BD-DHK",
                "memo": unicodedata.normalize("NFD", "ভাই জরুরি টাকা পাঠান"),
                "counterparty": {
                    "account_id": "CP-SCAM",
                    "bank": "BKASH",
                    "name": "Fake Agent",
                    "first_seen": None,
                },
            },
        )
        b3 = r3.json()
        assert b3["decision"] == "HOLD"
        assert b3["reason_codes"] == ["SOCIAL_ENGINEERING_SCAM"]
        assert b3["matched_rules"] == ["R-01-BANGLA-SCAM"]
        assert b3["facts"] == {
            "counterparty.mins_since_beneficiary_add": 7,
            "f.senders_to_cp_60m": 1,
            "f.payers_60m": 0,
            "f.agents_90m": 0,
        }

        # seq=4: Second distinct sender A-PEER transfers to CP-SCAM -> senders_to_cp_60m=2, payers_60m=1 -> DECLINE!
        r4 = await ac.post(
            "/decide",
            json={
                "session_id": "S-ADV",
                "seq": 4,
                "type": "TRANSFER",
                "ts": "2026-05-01T22:15:00+06:00",
                "received_at": "2026-05-01T22:15:00+06:00",
                "customer": _cust("C-PEER", segment="SALARIED", age_band="26-35"),
                "account_id": "A-PEER",
                "amount": 10000,
                "rail": "NPSB",
                "device_id": "D-2",
                "geo": "BD-DHK",
                "counterparty": {
                    "account_id": "CP-SCAM",
                    "bank": "BKASH",
                    "name": "Fake Agent",
                    "first_seen": None,
                },
            },
        )
        b4 = r4.json()
        assert b4["decision"] == "DECLINE"
        assert b4["reason_codes"] == ["MULE_ACTIVITY"]
        assert b4["matched_rules"] == ["R-02-MULE-FANIN"]
        assert b4["facts"]["f.senders_to_cp_60m"] == 2
        assert b4["facts"]["f.payers_60m"] == 1

        # seq=5: >32-bit integer RTGS transfer (5,000,000,000 Taka) -> matches R-03-WHALE
        r5 = await ac.post(
            "/decide",
            json={
                "session_id": "S-ADV",
                "seq": 5,
                "type": "TRANSFER",
                "ts": "2026-05-01T22:20:00+06:00",
                "received_at": "2026-05-01T22:20:00+06:00",
                "customer": _cust("C-ELDER", segment="BUSINESS", age_band="46-59"),
                "account_id": "A-ELDER",
                "amount": big_transfer,
                "rail": "RTGS",
                "device_id": "D-1",
                "geo": "BD-DHK",
                "counterparty": {
                    "account_id": "CP-CORP",
                    "bank": "SONALI",
                    "name": "Corp Ltd",
                    "first_seen": "2024-01-01",
                },
            },
        )
        b5 = r5.json()
        assert b5["decision"] == "HOLD"
        assert b5["matched_rules"] == ["R-03-WHALE"]
        assert b5["balance_after"] == big_balance - 25000 - big_transfer
