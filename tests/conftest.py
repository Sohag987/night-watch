"""Shared pytest fixtures.

The unit tests stub the LLM so they are fast and deterministic. The live
Gemini path is covered separately in `tests/unit/test_llm_compiler.py`, which
is skipped when no API key is configured.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

from app.main import app
from app.state.registry import registry

# The live-model tests need the key from `.env`.
load_dotenv()


class StubLLM:
    """A stand-in for the Gemini client that answers with a fixed ruleset.

    It reads the rule sentences the same way a model would — by looking for
    the phrases the tests use — so the tests exercise the real compiler
    pipeline without touching the network.
    """

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def generate_json(
        self,
        prompt: str,
        schema: dict[str, Any],
        system_instruction: str | None = None,
    ) -> dict[str, Any]:
        """Answer with a compiled ruleset built from the prompt's rules."""
        self.calls.append({"prompt": prompt, "schema": schema})
        rules = []
        for rule_id, priority, text in _parse_rules(prompt):
            rules.append(_compile_one(rule_id, priority, text))
        return {"rules": rules}


def _parse_rules(prompt: str) -> list[tuple[str, int, str]]:
    """Pull the rule id, priority and text out of a compiler prompt."""
    rules: list[tuple[str, int, str]] = []
    pattern = re.compile(
        r"- id: (?P<id>\S+)\s+priority: (?P<priority>\d+)\s+text: (?P<text>.+?)(?=\n- id:|\Z)",
        re.DOTALL,
    )
    for match in pattern.finditer(prompt):
        rules.append(
            (
                match.group("id"),
                int(match.group("priority")),
                " ".join(match.group("text").split()),
            )
        )
    return rules


def _compile_one(rule_id: str, priority: int, text: str) -> dict[str, Any]:
    """Turn one rule sentence into the JSON the compiler expects."""
    lowered = text.lower()

    decision = "HOLD"
    if "decline" in lowered or "block" in lowered:
        decision = "DECLINE"
    elif "approve" in lowered or "allow" in lowered:
        decision = "APPROVE"

    reason_code = ""
    if "account takeover" in lowered:
        reason_code = "ACCOUNT_TAKEOVER"

    stop = "keep checking" not in lowered and "not check any further" not in lowered

    actions = ["FREEZE_ACCOUNT"] if "freeze the account" in lowered else []

    clauses: list[dict[str, Any]] = []
    if "amount is greater than" in lowered or "amount is more than" in lowered:
        value = _number_after(lowered, "amount is")
        clauses.append({"left": "event.amount", "op": "gt", "right": value})
    elif "amount is at least" in lowered or "amount is" in lowered:
        value = _number_after(lowered, "amount is")
        op = "gte" if "at least" in lowered else "gt"
        clauses.append({"left": "event.amount", "op": op, "right": value})
    if "payee is not new" in lowered:
        clauses.append({"left": "counterparty.is_new", "op": "eq", "right": False})
    elif "payee is new" in lowered or "never paid before" in lowered:
        clauses.append({"left": "counterparty.is_new", "op": "eq", "right": True})
    if "not the payee is new" in lowered:
        # A bare "not" in front of a clause negates it.
        for clause in clauses:
            if clause["left"] == "counterparty.is_new" and clause["right"] is True:
                clause["right"] = None
                clause["negated"] = True
    if "sim was swapped" in lowered and "60 minutes ago or less" in lowered:
        clauses.append(
            {"left": "f.mins_since_sim_swap", "op": "lte", "right": 60}
        )
    if "failed to log in" in lowered:
        clauses.append({"left": "f.failed_logins_45m", "op": "gte", "right": 2})
    if "already sent" in lowered and "outgoing payments" in lowered:
        clauses.append(
            {
                "left": "f.out_count_10m",
                "op": "gte",
                "right": 1,
                "join": "or",
            }
        )
    if "txn.hour is greater than" in lowered:
        clauses.append(
            {"left": "txn.hour", "op": "gt", "right": _number_after(lowered, "txn.hour is greater than")}
        )

    return {
        "id": rule_id,
        "priority": priority,
        "decision": decision,
        "reason_code": reason_code,
        "stop": stop,
        "actions": actions,
        "clauses": clauses,
    }


def _number_after(text: str, marker: str) -> int:
    """The first number after `marker` in `text`."""
    tail = text.split(marker, 1)[1]
    match = re.search(r"(\d+)", tail)
    return int(match.group(1)) if match else 0


@pytest.fixture(autouse=True)
def clean_state() -> None:
    """Every test starts with an empty registry."""
    from app.api.decide import reset_ingest_state

    registry.clear()
    reset_ingest_state()
    yield
    registry.clear()
    reset_ingest_state()


@pytest.fixture(autouse=True)
def stub_llm(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> StubLLM:
    """Replace the Gemini client with a stub for every test.

    A test that needs the real model marks itself with `@pytest.mark.live_llm`;
    the stub is then left alone and the live client is used.
    """
    import app.llm.client as client_module
    import app.rules.compiler as compiler_module

    if request.node.get_closest_marker("live_llm"):
        client_module.reset_client()
        monkeypatch.setattr(client_module, "_client", None)
        monkeypatch.setattr(compiler_module, "get_client", client_module.get_client)
        yield StubLLM()
        client_module.reset_client()
        return

    stub = StubLLM()
    monkeypatch.setattr(client_module, "_client", stub)
    monkeypatch.setattr(compiler_module, "get_client", lambda: stub)
    yield stub


@pytest.fixture
def client() -> TestClient:
    """A TestClient bound to the application."""
    with TestClient(app) as test_client:
        yield test_client


def make_envelope(
    session_id: str = "night-0",
    seq: int = 0,
    type: str = "TRANSFER",
    ts: str = "2024-03-15T20:00:00+06:00",
    payload: dict | None = None,
) -> dict:
    """Build an envelope payload for tests."""
    return {
        "session_id": session_id,
        "seq": seq,
        "type": type,
        "ts": ts,
        "payload": payload if payload is not None else {},
    }


def make_session_start(
    session_id: str = "night-0",
    seq: int = 0,
    accounts: list[dict] | None = None,
    rules: list[dict] | None = None,
    ts: str = "2024-03-15T20:00:00+06:00",
) -> dict:
    """A SESSION_START envelope with the given accounts and rules."""
    return make_envelope(
        session_id=session_id,
        seq=seq,
        type="SESSION_START",
        ts=ts,
        payload={
            "accounts": accounts
            if accounts is not None
            else [{"account_id": "a1", "balance": 100000, "monthly_avg_amount": 10000}],
            "ruleset": {"rules": rules or []},
        },
    )
