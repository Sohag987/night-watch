"""Comprehensive Step 2 unit tests for app/facts.py and app/rule_engine.py."""

from __future__ import annotations

from typing import Any
import unicodedata

import pytest

from app.facts import (
    BUILTIN_FACTS,
    FEATURE_SPECS,
    MONEY_OUT_TYPES,
    compute_builtin_fact,
    compute_feature,
    extract_event_field,
    is_known_reportable_fact,
    resolve_fact,
)
from app.rule_engine import (
    collect_fact_names,
    eval_condition,
    evaluate_ruleset,
)


def make_customer(
    cust_id: str = "cust_1",
    *,
    avg_monthly_out: int = 50000,
    home_geo: str = "BD-DHK",
    segment: str = "SALARIED",
) -> dict[str, Any]:
    return {
        "id": cust_id,
        "segment": segment,
        "age_band": "26-35",
        "account_age_days": 400,
        "last_active_days": 1,
        "avg_monthly_out": avg_monthly_out,
        "home_geo": home_geo,
    }


def make_transfer(
    seq: int = 10,
    *,
    ts: str = "2026-05-02T01:30:00+06:00",
    received_at: str = "2026-05-02T03:45:00+06:00",
    cust_id: str = "cust_1",
    account_id: str = "acc_1",
    amount: int = 20000,
    geo: str = "BD-DHK",
    home_geo: str = "BD-DHK",
    avg_monthly_out: int = 50000,
    device_id: str = "dev_1",
    cp_account_id: str = "cp_1",
    first_seen: str | None = None,
    memo: Any = ...,
) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "session_id": "sess_1",
        "seq": seq,
        "type": "TRANSFER",
        "ts": ts,
        "received_at": received_at,
        "customer": make_customer(
            cust_id, avg_monthly_out=avg_monthly_out, home_geo=home_geo
        ),
        "account_id": account_id,
        "amount": amount,
        "rail": "NPSB",
        "device_id": device_id,
        "geo": geo,
        "counterparty": {
            "account_id": cp_account_id,
            "bank": "BRAC",
            "name": "Payee",
            "first_seen": first_seen,
        },
    }
    if memo is not ...:
        ev["memo"] = memo
    return ev


def make_cashout(
    seq: int,
    *,
    ts: str,
    cust_id: str = "cust_1",
    account_id: str = "acc_1",
    amount: int = 5000,
    agent_id: str = "ag_1",
    geo: str = "BD-DHK",
    home_geo: str = "BD-DHK",
    device_id: str | None = None,
    memo: Any = ...,
) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "session_id": "sess_1",
        "seq": seq,
        "type": "MFS_CASHOUT",
        "ts": ts,
        "received_at": ts,
        "customer": make_customer(cust_id, home_geo=home_geo),
        "account_id": account_id,
        "amount": amount,
        "agent_id": agent_id,
        "geo": geo,
    }
    if device_id is not None:
        ev["device_id"] = device_id
    if memo is not ...:
        ev["memo"] = memo
    return ev


def make_card_txn(
    seq: int,
    *,
    ts: str,
    cust_id: str = "cust_1",
    account_id: str = "acc_1",
    card_id: str = "card_1",
    amount: int = 500,
) -> dict[str, Any]:
    return {
        "session_id": "sess_1",
        "seq": seq,
        "type": "CARD_TXN",
        "ts": ts,
        "received_at": ts,
        "customer": make_customer(cust_id),
        "account_id": account_id,
        "amount": amount,
        "card_id": card_id,
        "merchant": {"id": "m_1", "category": "RETAIL", "country": "BD"},
        "entry_mode": "ONLINE",
    }


def make_bill_pay(
    seq: int,
    *,
    ts: str,
    cust_id: str = "cust_1",
    account_id: str = "acc_1",
    amount: int = 1200,
) -> dict[str, Any]:
    return {
        "session_id": "sess_1",
        "seq": seq,
        "type": "BILL_PAY",
        "ts": ts,
        "received_at": ts,
        "customer": make_customer(cust_id),
        "account_id": account_id,
        "amount": amount,
        "biller_category": "UTILITY",
    }


def make_login(
    seq: int,
    *,
    ts: str,
    cust_id: str = "cust_1",
    device_id: str = "dev_1",
    success: bool = True,
) -> dict[str, Any]:
    return {
        "session_id": "sess_1",
        "seq": seq,
        "type": "LOGIN",
        "ts": ts,
        "received_at": ts,
        "customer": make_customer(cust_id),
        "device_id": device_id,
        "geo": "BD-DHK",
        "success": success,
    }


# ---------------------------------------------------------------------------
# 1. Whitelist & Registry Integrity (8 Built-in Facts + 49 Features)
# ---------------------------------------------------------------------------


EXPECTED_49_FEATURES = {
    "f.agents_90m",
    "f.bills_20m",
    "f.card_30m",
    "f.card_cnt_5m",
    "f.card_count_10m",
    "f.card_max_120m",
    "f.card_max_30m",
    "f.card_txn_15m",
    "f.cash_count_60m",
    "f.cash_max_45m",
    "f.cashouts_10m",
    "f.cp_senders_30m",
    "f.cust_amt_60m",
    "f.dev_big_60m",
    "f.dev_fail_30m",
    "f.dev_people_60m",
    "f.devices_60m",
    "f.failed_25m",
    "f.failed_logins_20m",
    "f.failed_logins_30m",
    "f.failed_logins_45m",
    "f.failed_logins_60m",
    "f.last_memo",
    "f.last_out_memo",
    "f.last_reset_method",
    "f.mins_since_device_change",
    "f.mins_since_fail",
    "f.mins_since_login",
    "f.mins_since_out",
    "f.mins_since_reset",
    "f.mins_since_sim_swap",
    "f.new_device",
    "f.out_cnt_60m",
    "f.out_count_10m",
    "f.out_count_15m",
    "f.out_count_20m",
    "f.out_count_25m",
    "f.out_count_30m",
    "f.out_new_sum_90m",
    "f.out_sum_30m_inc",
    "f.out_sum_15m",
    "f.out_sum_30m",
    "f.out_sum_60m",
    "f.out_sum_90m",
    "f.payers_60m",
    "f.senders_15m",
    "f.senders_to_cp_60m",
    "f.small_card_10m",
    "f.tr_max_60m",
}

EXPECTED_6_INCLUDE_CURRENT = {
    "f.agents_90m",
    "f.card_max_120m",
    "f.cp_senders_30m",
    "f.out_sum_30m_inc",
    "f.senders_15m",
    "f.senders_to_cp_60m",
}


def test_whitelist_counts_and_include_current_flags() -> None:
    assert len(BUILTIN_FACTS) == 8
    assert len(FEATURE_SPECS) == 49
    assert set(FEATURE_SPECS.keys()) == EXPECTED_49_FEATURES

    inc_true = {k for k, spec in FEATURE_SPECS.items() if spec.include_current}
    inc_false = {k for k, spec in FEATURE_SPECS.items() if not spec.include_current}
    assert inc_true == EXPECTED_6_INCLUDE_CURRENT
    assert len(inc_true) == 6
    assert len(inc_false) == 43

    assert MONEY_OUT_TYPES == {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}

    for b in BUILTIN_FACTS:
        assert is_known_reportable_fact(b) is True
    for f in FEATURE_SPECS:
        assert is_known_reportable_fact(f) is True
    assert is_known_reportable_fact("event.amount") is False
    assert is_known_reportable_fact("f.out_count_5m") is False
    assert is_known_reportable_fact("unknown.risk_score") is False


def test_extract_event_field_semantics() -> None:
    ev = make_transfer(memo="")
    ev["arr"] = [{"x": 1}]
    assert extract_event_field(ev, "customer.segment") == "SALARIED"
    assert extract_event_field(ev, "event.customer.segment") == "SALARIED"
    assert extract_event_field(ev, "counterparty.first_seen") is None
    assert extract_event_field(ev, "memo") == ""
    assert extract_event_field(ev, "arr.0.x") is None
    assert extract_event_field(ev, "missing.path") is None
    assert extract_event_field(ev, "") is None


# ---------------------------------------------------------------------------
# 2. All 8 Built-in Facts
# ---------------------------------------------------------------------------


def test_all_8_builtin_facts() -> None:
    history = [
        # Beneficiary added for different customer -> ignored
        {
            "seq": 1,
            "type": "BENEFICIARY_ADD",
            "ts": "2026-05-02T01:00:00+06:00",
            "customer": make_customer("cust_other"),
            "beneficiary": {"account_id": "cp_1", "bank": "BRAC", "name": "X"},
        },
        # Older beneficiary add for cust_1 -> overridden by latest at seq 3
        {
            "seq": 2,
            "type": "BENEFICIARY_ADD",
            "ts": "2026-05-02T01:05:00+06:00",
            "customer": make_customer("cust_1"),
            "beneficiary": {"account_id": "cp_1", "bank": "BRAC", "name": "X"},
        },
        # Latest beneficiary add for cust_1 & cp_1: 14m 59s before 01:30:00 -> floors to 14
        {
            "seq": 3,
            "type": "BENEFICIARY_ADD",
            "ts": "2026-05-02T01:15:01+06:00",
            "customer": make_customer("cust_1"),
            "beneficiary": {"account_id": "cp_1", "bank": "BRAC", "name": "X"},
        },
    ]

    tr = make_transfer(
        ts="2026-05-02T01:30:00+06:00",
        received_at="2026-05-02T05:59:59+06:00",  # must be ignored in favor of ts
        amount=25000,
        avg_monthly_out=50000,
        geo="BD-CTG",
        home_geo="BD-DHK",
        cp_account_id="cp_1",
        first_seen="2026-04-22",
    )

    assert (
        compute_builtin_fact(
            "account.balance",
            tr,
            balance_before=85000,
            history=history,
            confirmed_fraud_payees=set(),
        )
        == 85000
    )
    assert (
        compute_builtin_fact(
            "txn.hour",
            tr,
            balance_before=85000,
            history=history,
            confirmed_fraud_payees=set(),
        )
        == 1
    )
    assert (
        compute_builtin_fact(
            "txn.geo_is_home",
            tr,
            balance_before=85000,
            history=history,
            confirmed_fraud_payees=set(),
        )
        is False
    )
    assert (
        compute_builtin_fact(
            "txn.amount_pct_of_monthly_avg",
            tr,
            balance_before=85000,
            history=history,
            confirmed_fraud_payees=set(),
        )
        == 50
    )
    assert (
        compute_builtin_fact(
            "counterparty.is_new",
            tr,
            balance_before=85000,
            history=history,
            confirmed_fraud_payees=set(),
        )
        is False
    )
    assert (
        compute_builtin_fact(
            "counterparty.first_seen_days",
            tr,
            balance_before=85000,
            history=history,
            confirmed_fraud_payees=set(),
        )
        == 10
    )
    assert (
        compute_builtin_fact(
            "counterparty.confirmed_fraud",
            tr,
            balance_before=85000,
            history=history,
            confirmed_fraud_payees={"cp_1"},
        )
        is True
    )
    assert (
        compute_builtin_fact(
            "counterparty.mins_since_beneficiary_add",
            tr,
            balance_before=85000,
            history=history,
            confirmed_fraud_payees=set(),
        )
        == 14
    )

    # avg_monthly_out == 0 -> denominator max(1, 0) == 1
    tr_zero_avg = make_transfer(amount=500, avg_monthly_out=0, first_seen=None)
    assert (
        compute_builtin_fact(
            "txn.amount_pct_of_monthly_avg",
            tr_zero_avg,
            balance_before=1000,
            history=[],
            confirmed_fraud_payees=set(),
        )
        == 50000
    )
    assert (
        compute_builtin_fact(
            "counterparty.is_new",
            tr_zero_avg,
            balance_before=1000,
            history=[],
            confirmed_fraud_payees=set(),
        )
        is True
    )
    assert (
        compute_builtin_fact(
            "counterparty.first_seen_days",
            tr_zero_avg,
            balance_before=1000,
            history=[],
            confirmed_fraud_payees=set(),
        )
        is None
    )
    assert (
        compute_builtin_fact(
            "counterparty.mins_since_beneficiary_add",
            tr_zero_avg,
            balance_before=1000,
            history=[],
            confirmed_fraud_payees=set(),
        )
        is None
    )

    # CARD_TXN: money-out without geo -> txn.geo_is_home & counterparty.* are None
    card = make_card_txn(1, ts="2026-05-02T00:15:00+06:00", amount=1000)
    card["geo"] = "BD-DHK"  # extra unknown field on CARD_TXN must still yield None
    assert (
        compute_builtin_fact(
            "txn.geo_is_home",
            card,
            balance_before=5000,
            history=[],
            confirmed_fraud_payees=set(),
        )
        is None
    )
    assert (
        compute_builtin_fact(
            "account.balance",
            card,
            balance_before=5000,
            history=[],
            confirmed_fraud_payees=set(),
        )
        == 5000
    )
    assert (
        compute_builtin_fact(
            "counterparty.is_new",
            card,
            balance_before=5000,
            history=[],
            confirmed_fraud_payees=set(),
        )
        is None
    )

    # Non-money-out event (LOGIN, SALARY_CREDIT): all 8 built-in facts are None
    login = make_login(1, ts="2026-05-02T00:15:00+06:00")
    salary = {
        "seq": 2,
        "type": "SALARY_CREDIT",
        "ts": "2026-05-02T00:20:00+06:00",
        "customer": make_customer("cust_1"),
        "account_id": "acc_1",
        "amount": 50000,
        "source": "CORP",
    }
    for non_out in (login, salary):
        for bfact in BUILTIN_FACTS:
            assert (
                compute_builtin_fact(
                    bfact,
                    non_out,
                    balance_before=99999,
                    history=history,
                    confirmed_fraud_payees={"cp_1"},
                )
                is None
            )


# ---------------------------------------------------------------------------
# 3. Feature Edge Cases (Windows, include_current, Missing Key, Latest, Filters)
# ---------------------------------------------------------------------------


def test_window_boundary_inclusivity_and_ts_vs_received_at() -> None:
    # Current event at 23:30:00 -> 10m window is [23:20:00, 23:30:00] inclusive
    history = [
        make_bill_pay(1, ts="2026-05-01T23:19:59+06:00"),  # 10m + 1s ago -> excluded
        make_bill_pay(2, ts="2026-05-01T23:20:00+06:00"),  # exactly 10m ago -> included
        make_bill_pay(3, ts="2026-05-01T23:30:00+06:00"),  # 0s ago -> included
    ]
    curr = make_transfer(
        4,
        ts="2026-05-01T23:30:00+06:00",
        received_at="2026-05-01T23:55:00+06:00",  # received 25m late; must NOT shift window
    )
    assert compute_feature("f.out_count_10m", curr, history) == 2
    assert compute_feature("f.out_count_15m", curr, history) == 3


def test_all_6_include_current_features_vs_exclude_current() -> None:
    # 1. f.agents_90m (include_current=True) vs f.cashouts_10m (False)
    h_cash = [
        make_cashout(1, ts="2026-05-01T22:10:00+06:00", agent_id="ag_1", amount=1000),
    ]
    cur_cash = make_cashout(
        2, ts="2026-05-01T22:15:00+06:00", agent_id="ag_2", amount=2000
    )
    assert compute_feature("f.agents_90m", cur_cash, h_cash) == 2
    assert compute_feature("f.cashouts_10m", cur_cash, h_cash) == 1

    # 2. f.card_max_120m (include_current=True) vs f.card_max_30m (False)
    cur_card = make_card_txn(1, ts="2026-05-01T22:15:00+06:00", amount=9500)
    assert compute_feature("f.card_max_120m", cur_card, []) == 9500
    assert compute_feature("f.card_max_30m", cur_card, []) is None

    # 3, 5, 6. f.cp_senders_30m, f.senders_15m, f.senders_to_cp_60m (include_current=True)
    # vs f.payers_60m (include_current=False)
    h_tr = [
        make_transfer(
            1,
            ts="2026-05-01T22:10:00+06:00",
            account_id="acc_A",
            cp_account_id="mule_99",
        ),
    ]
    cur_tr = make_transfer(
        2,
        ts="2026-05-01T22:20:00+06:00",
        account_id="acc_B",
        cp_account_id="mule_99",
        amount=4000,
    )
    assert compute_feature("f.cp_senders_30m", cur_tr, h_tr) == 2
    assert compute_feature("f.senders_15m", cur_tr, h_tr) == 2
    assert compute_feature("f.senders_to_cp_60m", cur_tr, h_tr) == 2
    assert compute_feature("f.payers_60m", cur_tr, h_tr) == 1

    # 4. f.out_sum_30m_inc (include_current=True) vs f.out_sum_30m (include_current=False)
    h_out = [
        make_transfer(1, ts="2026-05-01T22:10:00+06:00", account_id="acc_B", amount=3000)
    ]
    assert compute_feature("f.out_sum_30m_inc", cur_tr, h_out) == 7000
    assert compute_feature("f.out_sum_30m", cur_tr, h_out) == 3000


def test_missing_grouping_key_returns_none_never_zero() -> None:
    history = [
        make_card_txn(1, ts="2026-05-01T22:10:00+06:00", card_id="card_1", amount=50),
        make_transfer(
            2,
            ts="2026-05-01T22:12:00+06:00",
            account_id="acc_1",
            cp_account_id="cp_1",
            amount=15000,
        ),
    ]
    cur_tr = make_transfer(3, ts="2026-05-01T22:15:00+06:00")
    cur_card = make_card_txn(4, ts="2026-05-01T22:15:00+06:00")
    cur_login = make_login(5, ts="2026-05-01T22:15:00+06:00")

    # TRANSFER has no card_id -> card features MUST be None (not 0)
    assert compute_feature("f.card_cnt_5m", cur_tr, history) is None
    assert compute_feature("f.small_card_10m", cur_tr, history) is None

    # CARD_TXN has no counterparty.account_id and no device_id -> None (not 0)
    assert compute_feature("f.payers_60m", cur_card, history) is None
    assert compute_feature("f.cp_senders_30m", cur_card, history) is None
    assert compute_feature("f.dev_big_60m", cur_card, history) is None

    # LOGIN has no account_id -> account_id features MUST be None
    assert compute_feature("f.out_count_10m", cur_login, history) is None


def test_latest_value_no_fallback_when_latest_lacks_field() -> None:
    history = [
        make_transfer(1, ts="2026-05-01T22:00:00+06:00", memo="hi"),
        make_transfer(2, ts="2026-05-01T22:05:00+06:00", memo=None),
    ]
    curr = make_transfer(3, ts="2026-05-01T22:10:00+06:00")
    assert compute_feature("f.last_memo", curr, history) is None
    assert compute_feature("f.last_out_memo", curr, history) is None

    # Also test when latest is an MFS_CASHOUT with absent memo after TRANSFER with memo
    history_cash = [
        make_transfer(1, ts="2026-05-01T22:00:00+06:00", memo="older transfer memo"),
        make_cashout(2, ts="2026-05-01T22:06:00+06:00"),  # memo omitted
    ]
    assert compute_feature("f.last_memo", curr, history_cash) == "older transfer memo"
    assert compute_feature("f.last_out_memo", curr, history_cash) is None

    # PASSWORD_RESET and DEVICE_CHANGE latest values
    history_auth = [
        {
            "seq": 1,
            "type": "PASSWORD_RESET",
            "ts": "2026-05-01T22:01:00+06:00",
            "customer": make_customer("cust_1"),
            "device_id": "dev_1",
            "method": "SMS_OTP",
        },
        {
            "seq": 2,
            "type": "DEVICE_CHANGE",
            "ts": "2026-05-01T22:03:00+06:00",
            "customer": make_customer("cust_1"),
            "old_device_id": "dev_1",
            "new_device_id": "dev_99",
        },
    ]
    assert compute_feature("f.last_reset_method", curr, history_auth) == "SMS_OTP"
    assert compute_feature("f.new_device", curr, history_auth) == "dev_99"


def test_cust_amt_out_new_sum_small_card_dev_big_and_distinct_types() -> None:
    history = [
        make_login(1, ts="2026-05-01T22:00:00+06:00", cust_id="cust_1"),  # no amount
        make_transfer(
            2,
            ts="2026-05-01T22:05:00+06:00",
            cust_id="cust_1",
            account_id="acc_1",
            device_id="dev_1",
            amount=9999,
            first_seen=None,  # new counterparty
        ),
        make_transfer(
            3,
            ts="2026-05-01T22:10:00+06:00",
            cust_id="cust_1",
            account_id="acc_1",
            device_id="dev_1",
            amount=10000,
            first_seen="2025-12-01",  # known counterparty
        ),
        make_cashout(
            4,
            ts="2026-05-01T22:12:00+06:00",
            cust_id="cust_1",
            account_id="acc_1",
            device_id="dev_1",
            amount=15000,
        ),
        make_card_txn(5, ts="2026-05-01T22:14:00+06:00", card_id="card_1", amount=100),
        make_card_txn(6, ts="2026-05-01T22:15:00+06:00", card_id="card_1", amount=101),
    ]
    curr_tr = make_transfer(
        7, ts="2026-05-01T22:18:00+06:00", cust_id="cust_1", device_id="dev_1"
    )
    curr_card = make_card_txn(
        8, ts="2026-05-01T22:18:00+06:00", card_id="card_1", amount=50
    )

    # f.cust_amt_60m sums TRANSFERs (9999 + 10000 = 19999), skips LOGIN without amount and ignores MFS_CASHOUT
    assert compute_feature("f.cust_amt_60m", curr_tr, history) == 19999

    # f.out_new_sum_90m sums only TRANSFER where counterparty.first_seen is None (9999)
    assert compute_feature("f.out_new_sum_90m", curr_tr, history) == 9999

    # f.dev_big_60m counts TRANSFER/MFS_CASHOUT where amount >= 10000 (10000 and 15000 -> 2; 9999 excluded)
    assert compute_feature("f.dev_big_60m", curr_tr, history) == 2

    # f.small_card_10m counts CARD_TXN where amount <= 100 (100 included, 101 excluded, current 50 excluded)
    assert compute_feature("f.small_card_10m", curr_card, history) == 1

    # Distinct-value rule: (type(v), v) treats 1, "1", True as 3 distinct values and skips None
    synthetic_logins = [
        {
            "seq": 1,
            "type": "LOGIN",
            "ts": "2026-05-01T22:00:00+06:00",
            "customer": {"id": "cust_1"},
            "device_id": "1",
            "success": True,
        },
        {
            "seq": 2,
            "type": "LOGIN",
            "ts": "2026-05-01T22:01:00+06:00",
            "customer": {"id": "cust_1"},
            "device_id": 1,
            "success": True,
        },
        {
            "seq": 3,
            "type": "LOGIN",
            "ts": "2026-05-01T22:02:00+06:00",
            "customer": {"id": "cust_1"},
            "device_id": True,
            "success": True,
        },
        {
            "seq": 4,
            "type": "LOGIN",
            "ts": "2026-05-01T22:03:00+06:00",
            "customer": {"id": "cust_1"},
            "device_id": None,
            "success": True,
        },
    ]
    assert compute_feature("f.devices_60m", curr_tr, synthetic_logins) == 3


def test_every_single_49_feature_executes_cleanly() -> None:
    history = [
        make_login(1, ts="2026-05-01T22:00:00+06:00", success=False),
        make_login(2, ts="2026-05-01T22:05:00+06:00", success=True),
        {
            "seq": 3,
            "type": "SIM_SWAP",
            "ts": "2026-05-01T22:06:00+06:00",
            "customer": make_customer("cust_1"),
        },
        {
            "seq": 4,
            "type": "PASSWORD_RESET",
            "ts": "2026-05-01T22:07:00+06:00",
            "customer": make_customer("cust_1"),
            "device_id": "dev_1",
            "method": "APP",
        },
        {
            "seq": 5,
            "type": "DEVICE_CHANGE",
            "ts": "2026-05-01T22:08:00+06:00",
            "customer": make_customer("cust_1"),
            "old_device_id": "dev_0",
            "new_device_id": "dev_1",
        },
        make_bill_pay(6, ts="2026-05-01T22:10:00+06:00", amount=800),
        make_cashout(7, ts="2026-05-01T22:12:00+06:00", amount=4000, memo="cash"),
        make_card_txn(8, ts="2026-05-01T22:14:00+06:00", amount=90),
        make_transfer(9, ts="2026-05-01T22:15:00+06:00", amount=12000, memo="tr"),
    ]
    # Hybrid probe event carrying all 5 grouping keys so all 49 features compute non-missing values
    probe = make_transfer(10, ts="2026-05-01T22:20:00+06:00", amount=3000)
    probe["card_id"] = "card_1"

    for fname in EXPECTED_49_FEATURES:
        val = compute_feature(fname, probe, history)
        assert val is not None, f"Expected non-null value for {fname} on full history"


# ---------------------------------------------------------------------------
# 4. Strict Rule Engine Operator & Aggregation Semantics
# ---------------------------------------------------------------------------


def test_strict_operators_types_missing_and_unicode() -> None:
    facts_map: dict[str, Any] = {
        "counterparty.is_new": True,
        "flag_false": False,
        "num_one": 1,
        "num_zero": 0,
        "big_int": 10_000_000_000,
        "str_one": "1",
        "empty_str": "",
        "memo_bangla_nfd": unicodedata.normalize(
            "NFD", "জরুরি বিকাশ পেমেন্ট Urgent"
        ),
        "missing_fact": None,
    }
    resolver = lambda name: facts_map.get(name)

    # Strict bool vs int on eq and neq
    assert (
        eval_condition(
            {"fact": "counterparty.is_new", "op": "eq", "value": 1}, resolver
        )
        is False
    )
    assert (
        eval_condition(
            {"fact": "counterparty.is_new", "op": "neq", "value": 1}, resolver
        )
        is False
    )
    assert (
        eval_condition(
            {"fact": "counterparty.is_new", "op": "neq", "value": False}, resolver
        )
        is True
    )
    assert (
        eval_condition({"fact": "flag_false", "op": "eq", "value": 0}, resolver)
        is False
    )

    # Missing value handling: all non-is_missing leaves return False, even neq and not_in
    assert (
        eval_condition({"fact": "missing_fact", "op": "is_missing"}, resolver) is True
    )
    assert eval_condition({"fact": "num_zero", "op": "is_missing"}, resolver) is False
    assert eval_condition({"fact": "empty_str", "op": "is_missing"}, resolver) is False
    assert eval_condition({"fact": "flag_false", "op": "is_missing"}, resolver) is False
    assert (
        eval_condition({"fact": "missing_fact", "op": "neq", "value": "X"}, resolver)
        is False
    )
    assert (
        eval_condition(
            {"not": {"fact": "missing_fact", "op": "neq", "value": "X"}}, resolver
        )
        is True
    )
    assert (
        eval_condition(
            {"fact": "missing_fact", "op": "not_in", "value": ["X"]}, resolver
        )
        is False
    )
    assert (
        eval_condition({"fact": "missing_fact", "op": "not_in", "value": []}, resolver)
        is False
    )

    # Numeric comparisons reject bools and handle >32-bit ints
    for op in ("gt", "gte", "lt", "lte"):
        assert (
            eval_condition(
                {"fact": "counterparty.is_new", "op": op, "value": 0}, resolver
            )
            is False
        )
        assert (
            eval_condition({"fact": "num_one", "op": op, "value": True}, resolver)
            is False
        )
    assert (
        eval_condition(
            {"fact": "big_int", "op": "gt", "value": 9_999_999_999}, resolver
        )
        is True
    )

    # in / not_in with empty list and mixed types
    assert (
        eval_condition({"fact": "num_one", "op": "in", "value": []}, resolver) is False
    )
    assert (
        eval_condition({"fact": "num_one", "op": "not_in", "value": []}, resolver)
        is True
    )
    assert (
        eval_condition({"fact": "num_one", "op": "in", "value": ["1", True]}, resolver)
        is False
    )
    assert (
        eval_condition(
            {"fact": "num_one", "op": "not_in", "value": ["1", True]}, resolver
        )
        is True
    )
    assert (
        eval_condition(
            {"fact": "num_one", "op": "in", "value": ["1", True, 1]}, resolver
        )
        is True
    )

    # contains_any with Bangla NFC/NFD, case folding, empty string "", empty list [], non-string
    nfc_needle = unicodedata.normalize("NFC", "বিকাশ")
    assert (
        eval_condition(
            {
                "fact": "memo_bangla_nfd",
                "op": "contains_any",
                "value": [nfc_needle],
            },
            resolver,
        )
        is True
    )
    assert (
        eval_condition(
            {"fact": "memo_bangla_nfd", "op": "contains_any", "value": ["URGENT"]},
            resolver,
        )
        is True
    )
    assert (
        eval_condition(
            {"fact": "memo_bangla_nfd", "op": "contains_any", "value": []}, resolver
        )
        is False
    )
    assert (
        eval_condition(
            {"fact": "empty_str", "op": "contains_any", "value": [""]}, resolver
        )
        is True
    )
    assert (
        eval_condition(
            {"fact": "num_one", "op": "contains_any", "value": ["1"]}, resolver
        )
        is False
    )

    # Empty all -> True, empty any -> False
    assert eval_condition({"all": []}, resolver) is True
    assert eval_condition({"any": []}, resolver) is False


def test_ruleset_sorting_stop_facts_out_severity_and_freeze() -> None:
    ev = make_transfer(amount=30000, first_seen=None)

    # 1. Priority tie-break by id code-point order, stop=True short-circuit,
    # disabled rules excluded from facts_out, post-stop enabled rules INCLUDED in facts_out,
    # unknown facts & event.* excluded from facts_out.
    ruleset = {
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-DISABLED",
                "priority": 1,
                "enabled": False,
                "when": {"fact": "f.bills_20m", "op": "gte", "value": 0},
                "then": {"decision": "DECLINE", "reason": "DISABLED_RULE", "freeze": True},
                "stop": True,
            },
            {
                "id": "R-B",
                "priority": 10,
                "enabled": True,
                "when": {
                    "all": [
                        {"fact": "event.amount", "op": "gt", "value": 1000},
                        {"fact": "f.out_count_15m", "op": "eq", "value": 0},
                    ]
                },
                "then": {"decision": "DECLINE", "reason": "LATER_TIE", "freeze": True},
                "stop": False,
            },
            {
                "id": "R-A",
                "priority": 10,
                "enabled": True,
                "when": {
                    "all": [
                        {"fact": "counterparty.is_new", "op": "eq", "value": True},
                        {"fact": "f.out_count_5m", "op": "is_missing"},  # unlisted window
                        {"fact": "unknown.risk_score", "op": "is_missing"},
                    ]
                },
                "then": {"decision": "HOLD", "reason": "NEW_PAYEE", "freeze": True},
                "stop": True,
            },
            {
                "id": "R-AFTER-STOP",
                "priority": 50,
                "enabled": True,
                "when": {"fact": "txn.hour", "op": "gte", "value": 0},
                "then": {"decision": "DECLINE", "reason": "NIGHT_TXN", "freeze": True},
                "stop": False,
            },
        ],
    }

    res = evaluate_ruleset(
        ruleset,
        ev,
        balance_before=100000,
        history=[],
        confirmed_fraud_payees=set(),
    )
    # R-A runs before R-B (same priority 10, "R-A" < "R-B") and stops!
    assert res.matched_rules == ["R-A"]
    assert res.decision == "HOLD"
    assert res.reason_codes == ["NEW_PAYEE"]
    # Even though R-A had freeze=True, final decision is HOLD -> should_freeze MUST be False
    assert res.should_freeze is False
    # facts_out includes R-A, R-B, and R-AFTER-STOP reportable facts in sorted order,
    # excluding R-DISABLED (f.bills_20m), event.amount, f.out_count_5m, and unknown.risk_score
    assert list(res.facts.keys()) == [
        "counterparty.is_new",
        "f.out_count_15m",
        "txn.hour",
    ]
    assert res.facts == {
        "counterparty.is_new": True,
        "f.out_count_15m": 0,
        "txn.hour": 1,
    }

    # 2. Multi-rule severity (DECLINE > HOLD > APPROVE), reason dedup/NONE removal,
    # and freeze only from a matched DECLINE rule
    ruleset_multi = {
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-1",
                "priority": 1,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "gt", "value": 0},
                "then": {"decision": "APPROVE", "reason": "NONE"},
                "stop": False,
            },
            {
                "id": "R-2",
                "priority": 2,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "gt", "value": 0},
                "then": {"decision": "HOLD", "reason": "HIGH_VALUE", "freeze": True},
                "stop": False,
            },
            {
                "id": "R-3",
                "priority": 3,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "gt", "value": 0},
                "then": {"decision": "DECLINE", "reason": "HIGH_VALUE", "freeze": False},
                "stop": False,
            },
            {
                "id": "R-4",
                "priority": 4,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "gt", "value": 0},
                "then": {"decision": "HOLD", "reason": "ATO"},
                "stop": False,
            },
        ],
    }
    res_multi = evaluate_ruleset(
        ruleset_multi,
        ev,
        balance_before=100000,
        history=[],
        confirmed_fraud_payees=set(),
    )
    assert res_multi.decision == "DECLINE"
    assert res_multi.matched_rules == ["R-1", "R-2", "R-3", "R-4"]
    assert res_multi.reason_codes == ["HIGH_VALUE", "ATO"]
    # R-2 had freeze=True (HOLD), R-3 had freeze=False (DECLINE) -> should_freeze MUST be False!
    assert res_multi.should_freeze is False

    # Now set freeze=True on the DECLINE rule R-3 -> should_freeze becomes True
    ruleset_multi["rules"][2]["then"]["freeze"] = True
    res_freeze = evaluate_ruleset(
        ruleset_multi,
        ev,
        balance_before=100000,
        history=[],
        confirmed_fraud_payees=set(),
    )
    assert res_freeze.should_freeze is True


# ---------------------------------------------------------------------------
# 5. Exact Night 0 (P-03) seq 6 Verification with Compiled R-2 Ruleset
# ---------------------------------------------------------------------------


def test_night0_p03_seq6_with_compiled_r2_ruleset() -> None:
    """Verify exact Night 0 P-03 seq 6 evaluation and reportable facts dictionary."""
    p03_customer = make_customer("P-03", avg_monthly_out=40000, home_geo="BD-DHK")

    history: list[dict[str, Any]] = [
        {
            "session_id": "night-0",
            "seq": 1,
            "type": "SESSION_START",
            "ts": "2026-05-01T22:00:00+06:00",
            "received_at": "2026-05-01T22:00:00+06:00",
        },
        {
            "session_id": "night-0",
            "seq": 2,
            "type": "LOGIN",
            "ts": "2026-05-01T22:40:00+06:00",
            "received_at": "2026-05-01T22:40:01+06:00",
            "customer": p03_customer,
            "device_id": "dev_atk",
            "geo": "BD-SYL",
            "success": False,
        },
        {
            "session_id": "night-0",
            "seq": 3,
            "type": "LOGIN",
            "ts": "2026-05-01T22:45:00+06:00",
            "received_at": "2026-05-01T22:45:01+06:00",
            "customer": p03_customer,
            "device_id": "dev_atk",
            "geo": "BD-SYL",
            "success": False,
        },
        {
            "session_id": "night-0",
            "seq": 4,
            "type": "SIM_SWAP",
            "ts": "2026-05-01T23:00:00+06:00",
            "received_at": "2026-05-01T23:00:01+06:00",
            "customer": p03_customer,
        },
        {
            "session_id": "night-0",
            "seq": 5,
            "type": "LOGIN",
            "ts": "2026-05-01T23:05:00+06:00",
            "received_at": "2026-05-01T23:05:01+06:00",
            "customer": p03_customer,
            "device_id": "dev_atk",
            "geo": "BD-SYL",
            "success": True,
        },
    ]

    seq6_transfer: dict[str, Any] = {
        "session_id": "night-0",
        "seq": 6,
        "type": "TRANSFER",
        "ts": "2026-05-01T23:15:00+06:00",
        "received_at": "2026-05-01T23:15:01+06:00",
        "customer": p03_customer,
        "account_id": "ACC-P03",
        "amount": 35000,
        "rail": "NPSB",
        "device_id": "dev_atk",
        "geo": "BD-SYL",
        "counterparty": {
            "account_id": "CP-NEW-9",
            "bank": "DBBL",
            "name": "Unknown Beneficiary",
            "first_seen": None,
        },
    }

    compiled_r2_ruleset: dict[str, Any] = {
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-ATO-03",
                "priority": 10,
                "enabled": True,
                "when": {
                    "all": [
                        {"fact": "event.type", "op": "eq", "value": "TRANSFER"},
                        {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 30},
                        {"fact": "counterparty.is_new", "op": "eq", "value": True},
                    ]
                },
                "then": {
                    "decision": "HOLD",
                    "reason": "ACCOUNT_TAKEOVER",
                    "freeze": False,
                },
                "stop": True,
            },
            {
                "id": "R-VEL-01",
                "priority": 20,
                "enabled": True,
                "when": {
                    "all": [
                        {"fact": "f.out_count_10m", "op": "gte", "value": 3},
                    ]
                },
                "then": {
                    "decision": "DECLINE",
                    "reason": "VELOCITY",
                    "freeze": False,
                },
                "stop": False,
            },
            {
                "id": "R-BRUTE-02",
                "priority": 30,
                "enabled": True,
                "when": {
                    "all": [
                        {"fact": "f.failed_logins_45m", "op": "gte", "value": 3},
                    ]
                },
                "then": {
                    "decision": "HOLD",
                    "reason": "CREDENTIAL_STUFFING",
                    "freeze": False,
                },
                "stop": False,
            },
        ],
    }

    result = evaluate_ruleset(
        compiled_r2_ruleset,
        seq6_transfer,
        balance_before=120000,
        history=history,
        confirmed_fraud_payees=set(),
    )

    assert result.decision == "HOLD"
    assert result.reason_codes == ["ACCOUNT_TAKEOVER"]
    assert result.matched_rules == ["R-ATO-03"]
    assert result.should_freeze is False
    assert result.facts == {
        "f.mins_since_sim_swap": 15,
        "counterparty.is_new": True,
        "f.out_count_10m": 0,
        "f.failed_logins_45m": 2,
    }
    assert collect_fact_names(compiled_r2_ruleset["rules"][0]["when"]) == [
        "event.type",
        "f.mins_since_sim_swap",
        "counterparty.is_new",
    ]


def test_default_fallback_none_reason_codepoint_order_and_resolve_cache() -> None:
    ev = make_transfer(amount=1000, first_seen="2025-01-01")
    cache: dict[str, Any] = {}

    assert (
        resolve_fact(
            "event.customer.segment",
            ev,
            balance_before=50000,
            history=[],
            confirmed_fraud_payees=set(),
            cache=cache,
        )
        == "SALARIED"
    )
    assert (
        resolve_fact(
            "f.out_count_5m",
            ev,
            balance_before=50000,
            history=[],
            confirmed_fraud_payees=set(),
            cache=cache,
        )
        is None
    )
    assert (
        resolve_fact(
            "unknown.risk_score",
            ev,
            balance_before=50000,
            history=[],
            confirmed_fraud_payees=set(),
            cache=cache,
        )
        is None
    )

    # 1. No rule matches -> default decision/reason, facts_out still populated
    no_match_ruleset = {
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-NOMATCH",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "account.balance", "op": "lt", "value": 0},
                "then": {"decision": "DECLINE", "reason": "LOW_BAL", "freeze": True},
                "stop": True,
            }
        ],
    }
    res_default = evaluate_ruleset(
        no_match_ruleset,
        ev,
        balance_before=50000,
        history=[],
        confirmed_fraud_payees=set(),
    )
    assert res_default.decision == "APPROVE"
    assert res_default.reason_codes == ["NONE"]
    assert res_default.matched_rules == []
    assert res_default.should_freeze is False
    assert res_default.facts == {"account.balance": 50000}

    # 2. Matched rules all have reason "NONE" + code-point tie-break ("R-Z" < "R-a")
    codepoint_ruleset = {
        "default": {"decision": "HOLD", "reason": "DEFAULT_HOLD"},
        "rules": [
            {
                "id": "R-a",
                "priority": 5,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "eq", "value": 1000},
                "then": {"decision": "APPROVE", "reason": "NONE"},
                "stop": False,
            },
            {
                "id": "R-Z",
                "priority": 5,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "eq", "value": 1000},
                "then": {"decision": "APPROVE", "reason": "NONE"},
                "stop": False,
            },
        ],
    }
    res_cp = evaluate_ruleset(
        codepoint_ruleset,
        ev,
        balance_before=50000,
        history=[],
        confirmed_fraud_payees=set(),
    )
    assert res_cp.matched_rules == ["R-Z", "R-a"]
    assert res_cp.decision == "APPROVE"
    assert res_cp.reason_codes == ["NONE"]

