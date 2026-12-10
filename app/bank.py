"""Session ledger state and the exact 7-step Night Watch decision pipeline."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
import json
from typing import Any

from app.facts import DHAKA_TZ, MONEY_OUT_TYPES
from app.rule_compiler import CompilationError, compile_ruleset
from app.rule_engine import evaluate_ruleset

MONEY_IN_TYPES: frozenset[str] = frozenset({"SALARY_CREDIT", "REMITTANCE_IN"})


def make_ack_body() -> dict[str, Any]:
    """Return a fresh non-money ACK response body."""
    return {
        "decision": "ACK",
        "reason_codes": ["NONE"],
        "matched_rules": [],
        "actions": [],
    }


@dataclass
class OpenHold:
    """Escrowed funds for an unresolved HOLD decision on a money-out event."""

    account_id: str
    amount: int
    is_internal: bool
    receiver_id: str | None = None


@dataclass
class SessionState:
    """Complete isolated in-memory state for a single Night Watch session."""

    session_id: str
    night_start: str
    night_end: str
    hold_capacity_per_hour: int
    gap_timeout_ms: int
    accounts: dict[str, int]
    frozen_accounts: set[str] = field(default_factory=set)
    open_holds: dict[int, OpenHold] = field(default_factory=dict)
    hold_usage: dict[tuple[str, int], int] = field(default_factory=dict)
    confirmed_fraud_payees: set[str] = field(default_factory=set)
    active_ruleset: dict[str, Any] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    events_by_seq: dict[int, dict[str, Any]] = field(default_factory=dict)
    next_expected_seq: int = 2
    completed: dict[int, tuple[dict[str, Any], int, dict[str, Any]]] = field(
        default_factory=dict
    )
    buffered: dict[
        int, tuple[dict[str, Any], asyncio.Future[tuple[int, dict[str, Any]]]]
    ] = field(default_factory=dict)
    gap_timer: asyncio.Task[None] | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


async def execute_event(
    session: SessionState, event: dict[str, Any]
) -> tuple[int, dict[str, Any]]:
    """Execute one ordered non-SESSION_START event against SessionState."""
    ev_type = event["type"]

    # ------------------------------------------------------------------
    # Non-money events
    # ------------------------------------------------------------------
    if ev_type == "RULES_UPDATE":
        try:
            compiled = await compile_ruleset(event["rules"])
        except CompilationError:
            return (422, {"error": "COMPILATION_FAILED"})
        session.active_ruleset = compiled
        session.history.append(event)
        return (200, make_ack_body())

    if ev_type == "ANALYST_VERDICT":
        ref_seq = event["ref_seq"]
        verdict = event["verdict"]

        if ref_seq in session.open_holds:
            hold = session.open_holds.pop(ref_seq)
            if verdict == "FRAUD":
                session.accounts[hold.account_id] += hold.amount
            elif verdict == "LEGIT":
                if hold.is_internal and hold.receiver_id is not None:
                    session.accounts[hold.receiver_id] += hold.amount
            # Hourly hold_usage is NEVER decremented.

        if verdict == "FRAUD":
            orig = session.events_by_seq.get(ref_seq)
            if orig is not None and orig.get("type") == "TRANSFER":
                session.confirmed_fraud_payees.add(orig["counterparty"]["account_id"])

        session.history.append(event)
        return (200, make_ack_body())

    if ev_type in {
        "LOGIN",
        "DEVICE_CHANGE",
        "SIM_SWAP",
        "PASSWORD_RESET",
        "BENEFICIARY_ADD",
        "SESSION_END",
    }:
        session.history.append(event)
        return (200, make_ack_body())

    # ------------------------------------------------------------------
    # Step 1: Money-in events (SALARY_CREDIT, REMITTANCE_IN)
    # ------------------------------------------------------------------
    if ev_type in MONEY_IN_TYPES:
        account_id = event["account_id"]
        amount = event["amount"]
        session.accounts[account_id] += amount
        session.history.append(event)
        return (
            200,
            {
                "decision": "APPROVE",
                "reason_codes": ["NONE"],
                "matched_rules": [],
                "actions": [],
                "balance_after": session.accounts[account_id],
                "explanation": f"APPROVE incoming {ev_type} of {amount} Taka.",
            },
        )

    # ------------------------------------------------------------------
    # Steps 2-7: Money-out events (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY)
    # ------------------------------------------------------------------
    assert ev_type in MONEY_OUT_TYPES
    account_id = event["account_id"]
    amount = event["amount"]
    balance_before = session.accounts[account_id]

    # Step 2: Frozen account check
    if account_id in session.frozen_accounts:
        session.history.append(event)
        return (
            200,
            {
                "decision": "DECLINE",
                "reason_codes": ["ACCOUNT_FROZEN"],
                "matched_rules": [],
                "actions": [],
                "balance_after": balance_before,
                "explanation": "DECLINE: account is frozen (ACCOUNT_FROZEN).",
            },
        )

    # Step 3: Insufficient funds check
    if balance_before < amount:
        session.history.append(event)
        return (
            200,
            {
                "decision": "DECLINE",
                "reason_codes": ["INSUFFICIENT_FUNDS"],
                "matched_rules": [],
                "actions": [],
                "balance_after": balance_before,
                "explanation": (
                    "DECLINE: insufficient available balance (INSUFFICIENT_FUNDS)."
                ),
            },
        )

    # Step 4: Rule engine evaluation
    eval_res = evaluate_ruleset(
        session.active_ruleset,
        event,
        balance_before=balance_before,
        history=session.history,
        confirmed_fraud_payees=session.confirmed_fraud_payees,
    )
    decision = eval_res.decision
    reason_codes = list(eval_res.reason_codes)
    matched_rules = list(eval_res.matched_rules)
    should_freeze = eval_res.should_freeze
    facts = dict(eval_res.facts)

    # Step 5: Hold capacity per Dhaka hour
    if decision == "HOLD":
        dt = datetime.fromisoformat(event["ts"]).astimezone(DHAKA_TZ)
        hour_key = (dt.date().isoformat(), dt.hour)
        used = session.hold_usage.get(hour_key, 0)
        if used >= session.hold_capacity_per_hour:
            decision = "APPROVE"
            reason_codes = ["HOLD_CAPACITY_EXCEEDED"]
        else:
            session.hold_usage[hour_key] = used + 1

    # Step 6: Freeze action
    if decision == "DECLINE" and should_freeze:
        actions: list[dict[str, str]] = [{"type": "FREEZE", "account_id": account_id}]
        session.frozen_accounts.add(account_id)
    else:
        actions = []

    # Step 7: Apply ledger mutation & store event in history
    if decision == "APPROVE":
        session.accounts[account_id] -= amount
        if ev_type == "TRANSFER" and event["rail"] == "INTERNAL":
            session.accounts[event["counterparty"]["account_id"]] += amount
    elif decision == "HOLD":
        session.accounts[account_id] -= amount
        is_internal = ev_type == "TRANSFER" and event["rail"] == "INTERNAL"
        receiver_id = event["counterparty"]["account_id"] if is_internal else None
        session.open_holds[event["seq"]] = OpenHold(
            account_id=account_id,
            amount=amount,
            is_internal=is_internal,
            receiver_id=receiver_id,
        )
    # DECLINE: no balance change

    balance_after = session.accounts[account_id]
    session.history.append(event)

    explanation = (
        f"{decision} by {', '.join(matched_rules) if matched_rules else 'default'} "
        f"({', '.join(reason_codes)}); "
        f"facts: {', '.join(f'{k}={json.dumps(v)}' for k, v in facts.items())}."
    )

    return (
        200,
        {
            "decision": decision,
            "reason_codes": reason_codes,
            "matched_rules": matched_rules,
            "actions": actions,
            "balance_after": balance_after,
            "facts": facts,
            "explanation": explanation,
        },
    )
