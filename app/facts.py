"""Built-in facts (8) and keyword-table historical features (49) for Night Watch."""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import itertools
from typing import Any

DHAKA_TZ = timezone(timedelta(hours=6))

MONEY_OUT_TYPES: frozenset[str] = frozenset(
    {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
)

BUILTIN_FACTS: frozenset[str] = frozenset(
    {
        "account.balance",
        "txn.hour",
        "txn.geo_is_home",
        "txn.amount_pct_of_monthly_avg",
        "counterparty.is_new",
        "counterparty.first_seen_days",
        "counterparty.confirmed_fraud",
        "counterparty.mins_since_beneficiary_add",
    }
)


@dataclass(frozen=True)
class FeatureSpec:
    """Declarative specification for one keyword-table feature."""

    name: str
    agg: str  # "count", "sum", "max", "distinct", "latest", "mins_since"
    types: frozenset[str]
    key: str
    window_minutes: int | None = None
    include_current: bool = False
    target_field: str | None = None
    predicate: str | None = None


def _fs(
    name: str,
    agg: str,
    types: set[str] | frozenset[str],
    key: str,
    window_minutes: int | None = None,
    *,
    include_current: bool = False,
    target_field: str | None = None,
    predicate: str | None = None,
) -> tuple[str, FeatureSpec]:
    return (
        name,
        FeatureSpec(
            name=name,
            agg=agg,
            types=frozenset(types),
            key=key,
            window_minutes=window_minutes,
            include_current=include_current,
            target_field=target_field,
            predicate=predicate,
        ),
    )


FEATURE_SPECS: dict[str, FeatureSpec] = dict(
    [
        # 1
        _fs(
            "f.agents_90m",
            "distinct",
            {"MFS_CASHOUT"},
            "account_id",
            90,
            include_current=True,
            target_field="agent_id",
        ),
        # 2
        _fs("f.bills_20m", "count", {"BILL_PAY"}, "account_id", 20),
        # 3
        _fs("f.card_30m", "count", {"CARD_TXN"}, "card_id", 30),
        # 4
        _fs("f.card_cnt_5m", "count", {"CARD_TXN"}, "card_id", 5),
        # 5
        _fs("f.card_count_10m", "count", {"CARD_TXN"}, "card_id", 10),
        # 6
        _fs(
            "f.card_max_120m",
            "max",
            {"CARD_TXN"},
            "card_id",
            120,
            include_current=True,
            target_field="amount",
        ),
        # 7
        _fs(
            "f.card_max_30m",
            "max",
            {"CARD_TXN"},
            "card_id",
            30,
            target_field="amount",
        ),
        # 8
        _fs("f.card_txn_15m", "count", {"CARD_TXN"}, "card_id", 15),
        # 9
        _fs("f.cash_count_60m", "count", {"MFS_CASHOUT"}, "customer.id", 60),
        # 10
        _fs(
            "f.cash_max_45m",
            "max",
            {"MFS_CASHOUT"},
            "account_id",
            45,
            target_field="amount",
        ),
        # 11
        _fs("f.cashouts_10m", "count", {"MFS_CASHOUT"}, "account_id", 10),
        # 12
        _fs(
            "f.cp_senders_30m",
            "distinct",
            {"TRANSFER"},
            "counterparty.account_id",
            30,
            include_current=True,
            target_field="account_id",
        ),
        # 13
        _fs(
            "f.cust_amt_60m",
            "sum",
            {"TRANSFER", "LOGIN"},
            "customer.id",
            60,
            target_field="amount",
        ),
        # 14
        _fs(
            "f.dev_big_60m",
            "count",
            {"TRANSFER", "MFS_CASHOUT"},
            "device_id",
            60,
            predicate="amount_gte_10000",
        ),
        # 15
        _fs(
            "f.dev_fail_30m",
            "count",
            {"LOGIN"},
            "device_id",
            30,
            predicate="login_fail",
        ),
        # 16
        _fs(
            "f.dev_people_60m",
            "distinct",
            {"LOGIN", "TRANSFER"},
            "device_id",
            60,
            target_field="customer.id",
        ),
        # 17
        _fs(
            "f.devices_60m",
            "distinct",
            {"LOGIN"},
            "customer.id",
            60,
            target_field="device_id",
        ),
        # 18
        _fs(
            "f.failed_25m",
            "count",
            {"LOGIN"},
            "customer.id",
            25,
            predicate="login_fail",
        ),
        # 19-22
        _fs(
            "f.failed_logins_20m",
            "count",
            {"LOGIN"},
            "customer.id",
            20,
            predicate="login_fail",
        ),
        _fs(
            "f.failed_logins_30m",
            "count",
            {"LOGIN"},
            "customer.id",
            30,
            predicate="login_fail",
        ),
        _fs(
            "f.failed_logins_45m",
            "count",
            {"LOGIN"},
            "customer.id",
            45,
            predicate="login_fail",
        ),
        _fs(
            "f.failed_logins_60m",
            "count",
            {"LOGIN"},
            "customer.id",
            60,
            predicate="login_fail",
        ),
        # 23
        _fs(
            "f.last_memo",
            "latest",
            {"TRANSFER"},
            "account_id",
            target_field="memo",
        ),
        # 24
        _fs(
            "f.last_out_memo",
            "latest",
            {"TRANSFER", "MFS_CASHOUT"},
            "account_id",
            target_field="memo",
        ),
        # 25
        _fs(
            "f.last_reset_method",
            "latest",
            {"PASSWORD_RESET"},
            "customer.id",
            target_field="method",
        ),
        # 26
        _fs(
            "f.mins_since_device_change",
            "mins_since",
            {"DEVICE_CHANGE"},
            "customer.id",
        ),
        # 27
        _fs(
            "f.mins_since_fail",
            "mins_since",
            {"LOGIN"},
            "customer.id",
            predicate="login_fail",
        ),
        # 28
        _fs(
            "f.mins_since_login",
            "mins_since",
            {"LOGIN"},
            "customer.id",
            predicate="login_success",
        ),
        # 29
        _fs("f.mins_since_out", "mins_since", MONEY_OUT_TYPES, "account_id"),
        # 30
        _fs("f.mins_since_reset", "mins_since", {"PASSWORD_RESET"}, "customer.id"),
        # 31
        _fs("f.mins_since_sim_swap", "mins_since", {"SIM_SWAP"}, "customer.id"),
        # 32
        _fs(
            "f.new_device",
            "latest",
            {"DEVICE_CHANGE"},
            "customer.id",
            target_field="new_device_id",
        ),
        # 33
        _fs("f.out_cnt_60m", "count", MONEY_OUT_TYPES, "account_id", 60),
        # 34-38
        _fs("f.out_count_10m", "count", MONEY_OUT_TYPES, "account_id", 10),
        _fs("f.out_count_15m", "count", MONEY_OUT_TYPES, "account_id", 15),
        _fs("f.out_count_20m", "count", MONEY_OUT_TYPES, "account_id", 20),
        _fs("f.out_count_25m", "count", MONEY_OUT_TYPES, "account_id", 25),
        _fs("f.out_count_30m", "count", MONEY_OUT_TYPES, "account_id", 30),
        # 39
        _fs(
            "f.out_new_sum_90m",
            "sum",
            {"TRANSFER"},
            "account_id",
            90,
            target_field="amount",
            predicate="cp_is_new",
        ),
        # 40
        _fs(
            "f.out_sum_30m_inc",
            "sum",
            MONEY_OUT_TYPES,
            "account_id",
            30,
            include_current=True,
            target_field="amount",
        ),
        # 41-44
        _fs(
            "f.out_sum_15m",
            "sum",
            MONEY_OUT_TYPES,
            "account_id",
            15,
            target_field="amount",
        ),
        _fs(
            "f.out_sum_30m",
            "sum",
            MONEY_OUT_TYPES,
            "account_id",
            30,
            target_field="amount",
        ),
        _fs(
            "f.out_sum_60m",
            "sum",
            MONEY_OUT_TYPES,
            "account_id",
            60,
            target_field="amount",
        ),
        _fs(
            "f.out_sum_90m",
            "sum",
            MONEY_OUT_TYPES,
            "account_id",
            90,
            target_field="amount",
        ),
        # 45
        _fs(
            "f.payers_60m",
            "distinct",
            {"TRANSFER"},
            "counterparty.account_id",
            60,
            target_field="account_id",
        ),
        # 46
        _fs(
            "f.senders_15m",
            "distinct",
            {"TRANSFER"},
            "counterparty.account_id",
            15,
            include_current=True,
            target_field="account_id",
        ),
        # 47
        _fs(
            "f.senders_to_cp_60m",
            "distinct",
            {"TRANSFER"},
            "counterparty.account_id",
            60,
            include_current=True,
            target_field="account_id",
        ),
        # 48
        _fs(
            "f.small_card_10m",
            "count",
            {"CARD_TXN"},
            "card_id",
            10,
            predicate="amount_lte_100",
        ),
        # 49
        _fs(
            "f.tr_max_60m",
            "max",
            {"TRANSFER"},
            "account_id",
            60,
            target_field="amount",
        ),
    ]
)


def _parse_dhaka_ts(ts_str: str) -> datetime:
    """Parse an ISO-8601 timestamp string and convert to Dhaka (+06:00)."""
    return datetime.fromisoformat(ts_str).astimezone(DHAKA_TZ)


def extract_event_field(event: dict[str, Any], path: str) -> Any:
    """Resolve a dotted path on an event dict (accepts 'a.b' or 'event.a.b').

    Returns None if any segment is missing, None, or traverses a non-dict.
    Empty string "" is preserved as "".
    """
    if not path or type(event) is not dict:
        return None
    if path.startswith("event.") and "event" not in event:
        path = path[6:]
    if not path:
        return None

    cur: Any = event
    for segment in path.split("."):
        if type(cur) is not dict or segment not in cur:
            return None
        cur = cur[segment]
        if cur is None:
            return None
    return cur


def _matches_predicate(predicate: str, ev: dict[str, Any]) -> bool:
    if predicate == "amount_gte_10000":
        amt = ev.get("amount")
        return type(amt) is int and amt >= 10000
    if predicate == "amount_lte_100":
        amt = ev.get("amount")
        return type(amt) is int and amt <= 100
    if predicate == "login_fail":
        return ev.get("success") is False
    if predicate == "login_success":
        return ev.get("success") is True
    if predicate == "cp_is_new":
        cp = ev.get("counterparty")
        return type(cp) is dict and "first_seen" in cp and cp["first_seen"] is None
    return False


def _same_key(a: Any, b: Any) -> bool:
    return a is not None and b is not None and type(a) is type(b) and a == b


def compute_builtin_fact(
    name: str,
    event: dict[str, Any],
    *,
    balance_before: int,
    history: list[dict[str, Any]],
    confirmed_fraud_payees: set[str],
) -> Any:
    """Compute one of the 8 built-in facts, returning None when not applicable."""
    ev_type = event.get("type")

    if name == "account.balance":
        if ev_type not in MONEY_OUT_TYPES:
            return None
        return balance_before

    if name == "txn.hour":
        if ev_type not in MONEY_OUT_TYPES:
            return None
        return _parse_dhaka_ts(event["ts"]).hour

    if name == "txn.geo_is_home":
        if ev_type not in {"TRANSFER", "MFS_CASHOUT"}:
            return None
        geo = extract_event_field(event, "geo")
        home_geo = extract_event_field(event, "customer.home_geo")
        if type(geo) is not str or type(home_geo) is not str:
            return None
        return geo == home_geo

    if name == "txn.amount_pct_of_monthly_avg":
        if ev_type not in MONEY_OUT_TYPES:
            return None
        amount = extract_event_field(event, "amount")
        avg_out = extract_event_field(event, "customer.avg_monthly_out")
        if type(amount) is not int or type(avg_out) is not int:
            return None
        return (amount * 100) // max(1, avg_out)

    if name == "counterparty.is_new":
        if ev_type != "TRANSFER":
            return None
        cp = event.get("counterparty")
        if type(cp) is not dict or "first_seen" not in cp:
            return None
        return cp["first_seen"] is None

    if name == "counterparty.first_seen_days":
        if ev_type != "TRANSFER":
            return None
        first_seen = extract_event_field(event, "counterparty.first_seen")
        if type(first_seen) is not str:
            return None
        event_date = _parse_dhaka_ts(event["ts"]).date()
        return (event_date - date.fromisoformat(first_seen)).days

    if name == "counterparty.confirmed_fraud":
        if ev_type != "TRANSFER":
            return None
        cp_acc = extract_event_field(event, "counterparty.account_id")
        if type(cp_acc) is not str:
            return None
        return cp_acc in confirmed_fraud_payees

    if name == "counterparty.mins_since_beneficiary_add":
        if ev_type != "TRANSFER":
            return None
        cust_id = extract_event_field(event, "customer.id")
        cp_acc = extract_event_field(event, "counterparty.account_id")
        if cust_id is None or cp_acc is None:
            return None
        event_ts = _parse_dhaka_ts(event["ts"])
        for past in reversed(history):
            if past.get("type") != "BENEFICIARY_ADD":
                continue
            if not _same_key(extract_event_field(past, "customer.id"), cust_id):
                continue
            if not _same_key(extract_event_field(past, "beneficiary.account_id"), cp_acc):
                continue
            past_ts = _parse_dhaka_ts(past["ts"])
            return int((event_ts - past_ts).total_seconds()) // 60
        return None

    return None


def compute_feature(
    name: str,
    event: dict[str, Any],
    history: list[dict[str, Any]],
) -> Any:
    """Compute one of the 49 keyword-table features over session history."""
    spec = FEATURE_SPECS.get(name)
    if spec is None:
        return None

    curr_key = extract_event_field(event, spec.key)
    if curr_key is None:
        return None

    if spec.agg == "latest":
        assert spec.target_field is not None
        for past in reversed(history):
            if past.get("type") not in spec.types:
                continue
            if not _same_key(extract_event_field(past, spec.key), curr_key):
                continue
            if spec.predicate and not _matches_predicate(spec.predicate, past):
                continue
            return extract_event_field(past, spec.target_field)
        return None

    if spec.agg == "mins_since":
        event_ts = _parse_dhaka_ts(event["ts"])
        for past in reversed(history):
            if past.get("type") not in spec.types:
                continue
            if not _same_key(extract_event_field(past, spec.key), curr_key):
                continue
            if spec.predicate and not _matches_predicate(spec.predicate, past):
                continue
            past_ts = _parse_dhaka_ts(past["ts"])
            return int((event_ts - past_ts).total_seconds()) // 60
        return None

    # Windowed aggregations: count, sum, max, distinct
    assert spec.window_minutes is not None
    event_ts = _parse_dhaka_ts(event["ts"])
    max_window_seconds = spec.window_minutes * 60
    candidates = (
        itertools.chain(history, (event,)) if spec.include_current else history
    )

    count_acc = 0
    sum_acc = 0
    max_acc: int | None = None
    distinct_acc: set[tuple[type, Any]] = set()

    for cand in candidates:
        if cand.get("type") not in spec.types:
            continue
        if not _same_key(extract_event_field(cand, spec.key), curr_key):
            continue
        delta_seconds = (event_ts - _parse_dhaka_ts(cand["ts"])).total_seconds()
        if not (0 <= delta_seconds <= max_window_seconds):
            continue
        if spec.predicate and not _matches_predicate(spec.predicate, cand):
            continue

        if spec.agg == "count":
            count_acc += 1
        elif spec.agg == "sum":
            assert spec.target_field is not None
            val = extract_event_field(cand, spec.target_field)
            if type(val) is int:
                sum_acc += val
        elif spec.agg == "max":
            assert spec.target_field is not None
            val = extract_event_field(cand, spec.target_field)
            if type(val) is int and (max_acc is None or val > max_acc):
                max_acc = val
        elif spec.agg == "distinct":
            assert spec.target_field is not None
            val = extract_event_field(cand, spec.target_field)
            if val is not None and isinstance(val, Hashable):
                distinct_acc.add((type(val), val))

    if spec.agg == "count":
        return count_acc
    if spec.agg == "sum":
        return sum_acc
    if spec.agg == "max":
        return max_acc
    if spec.agg == "distinct":
        return len(distinct_acc)
    return None


def is_known_reportable_fact(name: str) -> bool:
    """Return True iff name is a built-in fact or one of the 49 features."""
    return name in BUILTIN_FACTS or name in FEATURE_SPECS


def resolve_fact(
    name: str,
    event: dict[str, Any],
    *,
    balance_before: int,
    history: list[dict[str, Any]],
    confirmed_fraud_payees: set[str],
    cache: dict[str, Any],
) -> Any:
    """Resolve an event.*, built-in fact, or f.* feature with memoization."""
    if name.startswith("event."):
        return extract_event_field(event, name[6:])
    if name in cache:
        return cache[name]
    if name in BUILTIN_FACTS:
        val = compute_builtin_fact(
            name,
            event,
            balance_before=balance_before,
            history=history,
            confirmed_fraud_payees=confirmed_fraud_payees,
        )
        cache[name] = val
        return val
    if name in FEATURE_SPECS:
        val = compute_feature(name, event, history)
        cache[name] = val
        return val
    return None
