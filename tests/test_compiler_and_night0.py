"""Step 4 tests: §1.7 deterministic parser, Gemini hybrid compiler, and Night 0 E2E replay."""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
import time
from typing import Any

import httpx
import pytest

from app.deterministic_parser import parse_rule_deterministic
from app.main import app, sequencer
import app.rule_compiler as rc_mod
from app.rule_compiler import (
    CompilationError,
    clear_rule_cache,
    compile_ruleset,
    validate_compiled_rule,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

R_ATO_02_TEXT = (
    "If all of these hold: (1) the minutes since the customer's latest SIM swap is 30 or less, "
    "(2) the counterparty is new, and (3) the count of outgoing payments from this account in "
    "the 10 minutes before this one is 1 or more, then decline it as account takeover and "
    "freeze the account. Once that matches, don't check any further rules."
)

R_ATO_03_TEXT = (
    "Hold it as account takeover when all of these hold: (1) the minutes since the customer's "
    "latest SIM swap is 30 or less, (2) the counterparty is new, and (3) the count of failed "
    "logins for this customer in the 45 minutes before this event is at least 2. Once that "
    "matches, don't check any further rules."
)

EMBEDDED_NIGHT_0: dict[str, Any] = {
    "session_id": "night-0-p03",
    "deliveries": [
        {
            "wave": "seq-1",
            "request": {
                "session_id": "night-0-p03",
                "seq": 1,
                "type": "SESSION_START",
                "ts": "2026-05-01T22:00:00+06:00",
                "received_at": "2026-05-01T22:00:00+06:00",
                "config": {
                    "night_start": "2026-05-01T22:00:00+06:00",
                    "night_end": "2026-05-02T06:00:00+06:00",
                    "hold_capacity_per_hour": 5,
                    "gap_timeout_ms": 1500,
                    "accounts": [
                        {
                            "account_id": "ACC-P03",
                            "customer_id": "P-03",
                            "balance": 120000,
                        }
                    ],
                    "rules": {
                        "version": "R-1",
                        "default": {"decision": "APPROVE", "reason": "NONE"},
                        "rules": [
                            {
                                "id": "R-ATO-02",
                                "priority": 10,
                                "enabled": True,
                                "text": R_ATO_02_TEXT,
                            }
                        ],
                    },
                },
            },
            "expected": {
                "status": 200,
                "body": {
                    "decision": "ACK",
                    "reason_codes": ["NONE"],
                    "matched_rules": [],
                    "actions": [],
                },
            },
        },
        {
            "wave": "seq-2",
            "request": {
                "session_id": "night-0-p03",
                "seq": 2,
                "type": "LOGIN",
                "ts": "2026-05-01T22:35:00+06:00",
                "received_at": "2026-05-01T22:35:01+06:00",
                "customer": {
                    "id": "P-03",
                    "segment": "SALARIED",
                    "age_band": "26-35",
                    "account_age_days": 540,
                    "last_active_days": 1,
                    "avg_monthly_out": 40000,
                    "home_geo": "BD-DHK",
                },
                "device_id": "DEV-ATK-9",
                "geo": "BD-SYL",
                "success": False,
            },
            "expected": {
                "status": 200,
                "body": {
                    "decision": "ACK",
                    "reason_codes": ["NONE"],
                    "matched_rules": [],
                    "actions": [],
                },
            },
        },
        {
            "wave": "ooo",
            "request": {
                "session_id": "night-0-p03",
                "seq": 4,
                "type": "SIM_SWAP",
                "ts": "2026-05-01T23:00:00+06:00",
                "received_at": "2026-05-01T23:00:01+06:00",
                "customer": {
                    "id": "P-03",
                    "segment": "SALARIED",
                    "age_band": "26-35",
                    "account_age_days": 540,
                    "last_active_days": 1,
                    "avg_monthly_out": 40000,
                    "home_geo": "BD-DHK",
                },
            },
            "expected": {
                "status": 200,
                "body": {
                    "decision": "ACK",
                    "reason_codes": ["NONE"],
                    "matched_rules": [],
                    "actions": [],
                },
            },
        },
        {
            "wave": "ooo",
            "request": {
                "session_id": "night-0-p03",
                "seq": 3,
                "type": "LOGIN",
                "ts": "2026-05-01T22:40:00+06:00",
                "received_at": "2026-05-01T22:40:02+06:00",
                "customer": {
                    "id": "P-03",
                    "segment": "SALARIED",
                    "age_band": "26-35",
                    "account_age_days": 540,
                    "last_active_days": 1,
                    "avg_monthly_out": 40000,
                    "home_geo": "BD-DHK",
                },
                "device_id": "DEV-ATK-9",
                "geo": "BD-SYL",
                "success": False,
            },
            "expected": {
                "status": 200,
                "body": {
                    "decision": "ACK",
                    "reason_codes": ["NONE"],
                    "matched_rules": [],
                    "actions": [],
                },
            },
        },
        {
            "wave": "seq-5",
            "request": {
                "session_id": "night-0-p03",
                "seq": 5,
                "type": "RULES_UPDATE",
                "ts": "2026-05-01T23:10:00+06:00",
                "received_at": "2026-05-01T23:10:01+06:00",
                "rules": {
                    "version": "R-2",
                    "default": {"decision": "APPROVE", "reason": "NONE"},
                    "rules": [
                        {
                            "id": "R-ATO-02",
                            "priority": 10,
                            "enabled": True,
                            "text": R_ATO_02_TEXT,
                        },
                        {
                            "id": "R-ATO-03",
                            "priority": 20,
                            "enabled": True,
                            "text": R_ATO_03_TEXT,
                        },
                    ],
                },
            },
            "expected": {
                "status": 200,
                "body": {
                    "decision": "ACK",
                    "reason_codes": ["NONE"],
                    "matched_rules": [],
                    "actions": [],
                },
            },
        },
        {
            "wave": "seq-6",
            "request": {
                "session_id": "night-0-p03",
                "seq": 6,
                "type": "TRANSFER",
                "ts": "2026-05-01T23:15:00+06:00",
                "received_at": "2026-05-01T23:15:01+06:00",
                "customer": {
                    "id": "P-03",
                    "segment": "SALARIED",
                    "age_band": "26-35",
                    "account_age_days": 540,
                    "last_active_days": 1,
                    "avg_monthly_out": 40000,
                    "home_geo": "BD-DHK",
                },
                "account_id": "ACC-P03",
                "amount": 35000,
                "rail": "NPSB",
                "device_id": "DEV-ATK-9",
                "geo": "BD-SYL",
                "counterparty": {
                    "account_id": "CP-MULE-77",
                    "bank": "DBBL",
                    "name": "Unknown Receiver",
                    "first_seen": None,
                },
            },
            "expected": {
                "status": 200,
                "body": {
                    "decision": "HOLD",
                    "reason_codes": ["ACCOUNT_TAKEOVER"],
                    "matched_rules": ["R-ATO-03"],
                    "actions": [],
                    "balance_after": 85000,
                    "facts": {
                        "f.mins_since_sim_swap": 15,
                        "counterparty.is_new": True,
                        "f.out_count_10m": 0,
                        "f.failed_logins_45m": 2,
                    },
                },
            },
        },
        {
            "wave": "seq-7",
            "request": {
                "session_id": "night-0-p03",
                "seq": 7,
                "type": "ANALYST_VERDICT",
                "ts": "2026-05-01T23:20:00+06:00",
                "received_at": "2026-05-01T23:20:01+06:00",
                "ref_seq": 6,
                "verdict": "FRAUD",
            },
            "expected": {
                "status": 200,
                "body": {
                    "decision": "ACK",
                    "reason_codes": ["NONE"],
                    "matched_rules": [],
                    "actions": [],
                },
            },
        },
    ],
}


def load_night0_deliveries() -> list[dict[str, Any]]:
    """Load Night_Watch_Night_0.json from repo root if present, else embedded Night 0."""
    json_path = REPO_ROOT / "Night_Watch_Night_0.json"
    if json_path.exists():
        raw = json.loads(json_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "deliveries" in raw:
            return raw["deliveries"]
        if isinstance(raw, list):
            return raw
    return copy.deepcopy(EMBEDDED_NIGHT_0["deliveries"])


@pytest.fixture(autouse=True)
def clean_state(monkeypatch: pytest.MonkeyPatch) -> None:
    sequencer.clear()
    clear_rule_cache()
    # Default tests run offline unless explicitly testing Gemini API keys
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    yield
    sequencer.clear()
    clear_rule_cache()


# ---------------------------------------------------------------------------
# 1. Deterministic Parser on Night 0 R-1 (R-ATO-02) & R-2 (R-ATO-02 + R-ATO-03)
# ---------------------------------------------------------------------------


def test_deterministic_parser_night0_r1_and_r2() -> None:
    r02 = parse_rule_deterministic("R-ATO-02", R_ATO_02_TEXT)
    assert validate_compiled_rule(r02) == {
        "id": "R-ATO-02",
        "when": {
            "all": [
                {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 30},
                {"fact": "counterparty.is_new", "op": "eq", "value": True},
                {"fact": "f.out_count_10m", "op": "gte", "value": 1},
            ]
        },
        "then": {
            "decision": "DECLINE",
            "reason": "ACCOUNT_TAKEOVER",
            "freeze": True,
        },
        "stop": True,
    }

    r03 = parse_rule_deterministic("R-ATO-03", R_ATO_03_TEXT)
    assert validate_compiled_rule(r03) == {
        "id": "R-ATO-03",
        "when": {
            "all": [
                {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 30},
                {"fact": "counterparty.is_new", "op": "eq", "value": True},
                {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
            ]
        },
        "then": {
            "decision": "HOLD",
            "reason": "ACCOUNT_TAKEOVER",
            "freeze": False,
        },
        "stop": True,
    }


# ---------------------------------------------------------------------------
# 2. Deterministic Parser on 18+ Diverse §1.7 Edge-Case Rule Texts & AST Validator
# ---------------------------------------------------------------------------


def test_deterministic_parser_diverse_section_1_7_conventions() -> None:
    # 1. Outcome-first, approve with no fraud reason, stop=False
    r1 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-1",
            "Approve it with no fraud reason when the transfer rail is INTERNAL, and keep checking the rest.",
        )
    )
    assert r1["then"] == {"decision": "APPROVE", "reason": "NONE", "freeze": False}
    assert r1["stop"] is False
    assert r1["when"] == {"fact": "event.rail", "op": "eq", "value": "INTERNAL"}

    # 2. Outcome-last bare "approve it"
    r2 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-2",
            "If the customer segment is SALARIED and the transfer amount is 5,000 Taka or less, then approve it.",
        )
    )
    assert r2["then"] == {"decision": "APPROVE", "reason": "NONE", "freeze": False}
    assert r2["when"] == {
        "all": [
            {"fact": "event.customer.segment", "op": "eq", "value": "SALARIED"},
            {"fact": "event.amount", "op": "lte", "value": 5000},
        ]
    }

    # 3. Single-element not_in ("is none of these: \"BD\"") vs neq ("is not equal to \"BD\"")
    r3 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-3",
            'If the merchant country is none of these: "BD", then hold it as card testing.',
        )
    )
    assert r3["when"] == {
        "fact": "event.merchant.country",
        "op": "not_in",
        "value": ["BD"],
    }
    assert r3["then"]["reason"] == "CARD_TESTING"

    r4 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-4",
            'If the merchant country is not equal to "BD", then hold it as card testing.',
        )
    )
    assert r4["when"] == {
        "fact": "event.merchant.country",
        "op": "neq",
        "value": "BD",
    }

    # 4. Empty 'in' list, empty 'all', empty 'any'
    r5 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-5",
            "Decline it as mule activity when the transfer rail is one of an empty list.",
        )
    )
    assert r5["when"] == {"fact": "event.rail", "op": "in", "value": []}

    r6 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-6",
            "If all of an empty list of conditions, then approve it with no fraud reason.",
        )
    )
    assert r6["when"] == {"all": []}

    r7 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-7",
            "If any of an empty list of conditions, then decline it as mule activity.",
        )
    )
    assert r7["when"] == {"any": []}

    # 5. Negation ("it is not the case that ...") + nested any
    r8 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-8",
            "Hold it as dormant reactivation when it is not the case that the customer's last active days is less than 90, and either the transfer rail is RTGS or the transfer amount is more than 100000.",
        )
    )
    assert r8["when"] == {
        "all": [
            {
                "not": {
                    "fact": "event.customer.last_active_days",
                    "op": "lt",
                    "value": 90,
                }
            },
            {
                "any": [
                    {"fact": "event.rail", "op": "eq", "value": "RTGS"},
                    {"fact": "event.amount", "op": "gt", "value": 100000},
                ]
            },
        ]
    }
    assert r8["then"]["reason"] == "DORMANT_REACTIVATION"

    # 6. contains_any with Bangla Unicode, mixed case, and empty string ""
    r9 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-9",
            'Hold it as social engineering scam when the memo contains any of these, ignoring case: "জরুরি", "OTP Urgent", "". Once that matches, don\'t check any further rules.',
        )
    )
    assert r9["when"] == {
        "fact": "event.memo",
        "op": "contains_any",
        "value": ["জরুরি", "OTP Urgent", ""],
    }
    assert r9["then"] == {
        "decision": "HOLD",
        "reason": "SOCIAL_ENGINEERING_SCAM",
        "freeze": False,
    }
    assert r9["stop"] is True

    # 7. Explicit type mismatch ('equals the number 1', 'equals the string "7000"')
    r10 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-10",
            'If whether the payee is new equals the number 1 or the transfer amount equals the string "7000", then hold it as account takeover.',
        )
    )
    assert r10["when"] == {
        "any": [
            {"fact": "counterparty.is_new", "op": "eq", "value": 1},
            {"fact": "event.amount", "op": "eq", "value": "7000"},
        ]
    }

    # 8. is_missing ("is missing or null") + plain enums (elderly, 60+, ONLINE)
    r11 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-11",
            "Hold it as social engineering scam when all of these: (1) the memo from the latest earlier transfer on this account is missing or null, (2) the customer segment is elderly, (3) the customer age band is 60+, and (4) the card entry mode is ONLINE.",
        )
    )
    assert r11["when"] == {
        "all": [
            {"fact": "f.last_memo", "op": "is_missing", "value": True},
            {"fact": "event.customer.segment", "op": "eq", "value": "ELDERLY"},
            {"fact": "event.customer.age_band", "op": "eq", "value": "60+"},
            {"fact": "event.entry_mode", "op": "eq", "value": "ONLINE"},
        ]
    }

    # 9. f.payers_60m (excludes current) vs f.senders_to_cp_60m (includes current)
    r12 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-12",
            "If the count of distinct accounts that transferred to this counterparty in the 60 minutes before this one is at least 4, then decline it as mule activity and freeze the account.",
        )
    )
    assert r12["when"] == {"fact": "f.payers_60m", "op": "gte", "value": 4}
    assert r12["then"] == {
        "decision": "DECLINE",
        "reason": "MULE_ACTIVITY",
        "freeze": True,
    }

    r13 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-13",
            "If the count of distinct accounts that transferred to this counterparty in the last 60 minutes, including this transfer is at least 4, then decline it as mule activity.",
        )
    )
    assert r13["when"] == {"fact": "f.senders_to_cp_60m", "op": "gte", "value": 4}
    assert r13["then"]["freeze"] is False

    # 10. f.out_sum_30m (excludes current) vs f.out_sum_30m_inc (includes current)
    r14 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-14",
            "If the sum of outgoing payments from this account in the 30 minutes before this one is more than 80000, then hold it as account takeover.",
        )
    )
    assert r14["when"] == {"fact": "f.out_sum_30m", "op": "gt", "value": 80000}

    r15 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-15",
            "If the sum of outgoing payments from this account in the last 30 minutes, including this transaction is more than 80000, then hold it as account takeover.",
        )
    )
    assert r15["when"] == {"fact": "f.out_sum_30m_inc", "op": "gt", "value": 80000}

    # 11. Unlisted window (5m outgoing payments -> unknown.*, NEVER f.out_count_10m!) & unknown concept ("risk score")
    r16 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-16",
            "If the count of outgoing payments from this account in the 5 minutes before this one is at least 3 or the risk score is more than 80, then hold it as account takeover.",
        )
    )
    f_names = [leaf["fact"] for leaf in r16["when"]["any"]]
    assert all(fn.startswith("unknown.") for fn in f_names)
    assert "f.out_count_10m" not in f_names

    # 12. "and on top of both of those"
    r17 = validate_compiled_rule(
        parse_rule_deterministic(
            "R-17",
            "If both this is a card transaction and the count of small card transactions of 100 Taka or less on this card in the 10 minutes before this one is at least 3, and on top of both of those, the transaction amount is more than 20000, then decline it as card testing and freeze the account.",
        )
    )
    assert r17["when"] == {
        "all": [
            {"fact": "event.type", "op": "eq", "value": "CARD_TXN"},
            {"fact": "f.small_card_10m", "op": "gte", "value": 3},
            {"fact": "event.amount", "op": "gt", "value": 20000},
        ]
    }


def test_ast_validator_rejects_invalid_rules() -> None:
    # Nesting depth > 5 rejected
    deep: dict[str, Any] = {"fact": "event.amount", "op": "gt", "value": 10}
    for _ in range(6):
        deep = {"not": deep}
    with pytest.raises(CompilationError):
        validate_compiled_rule(
            {
                "id": "R-DEEP",
                "when": deep,
                "then": {"decision": "HOLD", "reason": "CARD_TESTING", "freeze": False},
                "stop": False,
            }
        )

    # freeze=True on HOLD rejected
    with pytest.raises(CompilationError):
        validate_compiled_rule(
            {
                "id": "R-BAD-FREEZE",
                "when": {"fact": "event.amount", "op": "gt", "value": 10},
                "then": {"decision": "HOLD", "reason": "CARD_TESTING", "freeze": True},
                "stop": False,
            }
        )

    # Boolean value on gt rejected
    with pytest.raises(CompilationError):
        validate_compiled_rule(
            {
                "id": "R-BOOL-GT",
                "when": {"fact": "event.amount", "op": "gt", "value": True},
                "then": {"decision": "HOLD", "reason": "CARD_TESTING", "freeze": False},
                "stop": False,
            }
        )


# ---------------------------------------------------------------------------
# 3. Gemini REST API Path (Mocked httpx: Batching, 429 Cascade, Timeout Fallback, Cache, Disabled)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gemini_batch_429_cascade_cache_singleflight_and_disabled_skip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "key-primary")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "gemini-2.5-flash-lite,gemini-2.0-flash")

    calls: list[tuple[str, str, dict[str, Any]]] = []

    async def fake_post(
        self: httpx.AsyncClient,
        url: str,
        *,
        headers: dict[str, str],
        json: dict[str, Any],
        timeout: float,
    ) -> httpx.Response:
        calls.append((url, headers["x-goog-api-key"], json))
        # Simulate 429 on gemini-2.5-flash, then succeed on gemini-2.5-flash-lite
        if "gemini-2.5-flash:" in url:
            return httpx.Response(429, json={"error": "rate_limited"})

        user_items = json_mod.loads(json["contents"][0]["parts"][0]["text"])
        compiled_out = []
        for item in user_items:
            compiled_out.append(
                {
                    "id": item["id"],
                    "when": {"fact": "event.amount", "op": "gt", "value": 9000},
                    "then": {
                        "decision": "HOLD",
                        "reason": "ACCOUNT_TAKEOVER",
                        "freeze": False,
                    },
                    "stop": True,
                }
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": json_mod.dumps({"compiled": compiled_out})}]
                        }
                    }
                ]
            },
        )

    json_mod = json
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    ruleset = {
        "version": "v-gem",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-1",
                "priority": 10,
                "enabled": True,
                "text": "If the transfer amount is more than 9000, then hold it as account takeover. Once that matches, don't check any further rules.",
            },
            {
                "id": "R-DISABLED",
                "priority": 20,
                "enabled": False,
                "text": "Completely unparseable disabled draft note $$$ that must be skipped!",
            },
        ],
    }

    # Fire 4 concurrent compile_ruleset calls with the exact same ruleset -> single-flight dedup!
    results = await asyncio.gather(*(compile_ruleset(ruleset) for _ in range(4)))
    assert all(r == results[0] for r in results)

    # Exactly 2 HTTP calls total: 1st hit 429 on gemini-2.5-flash, 2nd succeeded on gemini-2.5-flash-lite
    assert len(calls) == 2
    assert "gemini-2.5-flash:generateContent" in calls[0][0]
    assert calls[0][2]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    assert "gemini-2.5-flash-lite:generateContent" in calls[1][0]

    # Disabled rule was NOT sent to Gemini
    sent_items = json.loads(calls[1][2]["contents"][0]["parts"][0]["text"])
    assert len(sent_items) == 1

    # Subsequent compilation hits _RULE_CACHE -> 0 additional HTTP calls!
    await compile_ruleset(ruleset)
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_gemini_timeout_falls_back_to_deterministic_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "key-timeout")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "")

    async def timeout_post(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> httpx.Response:
        raise httpx.ReadTimeout("Simulated Gemini timeout")

    monkeypatch.setattr(httpx.AsyncClient, "post", timeout_post)

    ruleset = {
        "version": "R-1",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-ATO-02",
                "priority": 10,
                "enabled": True,
                "text": R_ATO_02_TEXT,
            }
        ],
    }
    compiled = await compile_ruleset(ruleset)
    assert compiled["rules"][0]["id"] == "R-ATO-02"
    assert compiled["rules"][0]["then"] == {
        "decision": "DECLINE",
        "reason": "ACCOUNT_TAKEOVER",
        "freeze": True,
    }


# ---------------------------------------------------------------------------
# 4. Concurrent Multi-Session SESSION_START Parallelism (Per-Session Start Locks)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_different_sessions_do_not_block_each_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orig_compile = rc_mod.compile_ruleset

    async def delayed_compile(ruleset: dict[str, Any]) -> dict[str, Any]:
        if ruleset.get("version") == "SLOW":
            await asyncio.sleep(0.18)
        return await orig_compile(ruleset)

    monkeypatch.setattr("app.sequencer.compile_ruleset", delayed_compile)

    def make_start(sid: str, ver: str) -> dict[str, Any]:
        return {
            "session_id": sid,
            "seq": 1,
            "type": "SESSION_START",
            "ts": "2026-05-01T22:00:00+06:00",
            "received_at": "2026-05-01T22:00:00+06:00",
            "config": {
                "night_start": "2026-05-01T22:00:00+06:00",
                "night_end": "2026-05-02T06:00:00+06:00",
                "hold_capacity_per_hour": 5,
                "gap_timeout_ms": 200,
                "accounts": [
                    {"account_id": "A-1", "customer_id": "C-1", "balance": 50000}
                ],
                "rules": {
                    "version": ver,
                    "default": {"decision": "APPROVE", "reason": "NONE"},
                    "rules": [],
                },
            },
        }

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as ac:
        t0 = time.monotonic()
        slow_task = asyncio.create_task(
            ac.post("/decide", json=make_start("S-SLOW", "SLOW"))
        )
        await asyncio.sleep(0.01)  # ensure S-SLOW enters compile_ruleset first
        r_fast = await ac.post("/decide", json=make_start("S-FAST", "FAST"))
        fast_elapsed = time.monotonic() - t0
        r_slow = await slow_task

        assert r_fast.status_code == 200
        assert r_slow.status_code == 200
        # S-FAST finished without waiting for S-SLOW's 180ms sleep!
        assert fast_elapsed < 0.12


# ---------------------------------------------------------------------------
# 5. Full Night 0 (Night_Watch_Night_0.json) End-to-End Replay with OOO [4, 3]
# ---------------------------------------------------------------------------


def _assert_delivery_matches(actual_resp: httpx.Response, expected: dict[str, Any], seq: int) -> None:
    assert actual_resp.status_code == expected["status"], (
        f"seq={seq}: expected HTTP {expected['status']}, got {actual_resp.status_code}: {actual_resp.text}"
    )
    act_body = actual_resp.json()
    exp_body = expected["body"]
    for key in (
        "decision",
        "reason_codes",
        "matched_rules",
        "actions",
        "balance_after",
        "facts",
        "error",
    ):
        if key in exp_body:
            assert act_body.get(key) == exp_body[key], (
                f"seq={seq} field {key!r} mismatch: actual={act_body.get(key)!r} != expected={exp_body[key]!r}"
            )


@pytest.mark.asyncio
async def test_full_night0_end_to_end_replay_with_concurrent_ooo_wave() -> None:
    deliveries = load_night0_deliveries()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as ac:
        i = 0
        n = len(deliveries)
        while i < n:
            d = deliveries[i]
            req = d.get("request") or d.get("event")
            exp = d["expected"]
            wave = d.get("wave")

            # Group consecutive "ooo" wave deliveries and send concurrently (first immediately, rest staggered 50ms)
            if wave == "ooo" or (
                i + 1 < n
                and (deliveries[i + 1].get("request") or deliveries[i + 1].get("event"))["seq"]
                < req["seq"]
            ):
                ooo_group = [d]
                j = i + 1
                while j < n and (
                    deliveries[j].get("wave") == "ooo"
                    or (deliveries[j].get("request") or deliveries[j].get("event"))["seq"]
                    < (ooo_group[-1].get("request") or ooo_group[-1].get("event"))["seq"]
                ):
                    ooo_group.append(deliveries[j])
                    j += 1

                async def _send_staggered(idx: int, payload: dict[str, Any]) -> httpx.Response:
                    if idx > 0:
                        await asyncio.sleep(0.05 * idx)
                    return await ac.post("/decide", json=payload)

                resps = await asyncio.gather(
                    *(
                        _send_staggered(k, item.get("request") or item.get("event"))
                        for k, item in enumerate(ooo_group)
                    )
                )
                for item, resp in zip(ooo_group, resps):
                    item_req = item.get("request") or item.get("event")
                    _assert_delivery_matches(resp, item["expected"], item_req["seq"])
                i = j
            else:
                resp = await ac.post("/decide", json=req)
                _assert_delivery_matches(resp, exp, req["seq"])
                i += 1
