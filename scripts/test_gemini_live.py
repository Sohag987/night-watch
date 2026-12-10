"""Live diagnostic tester for the Gemini free-tier rule compiler.

Usage:
    1. Paste GEMINI_API_KEY=<your_key> into .env
    2. Run: python scripts/test_gemini_live.py
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import time
from typing import Any

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

load_dotenv(REPO_ROOT / ".env")

from app.rule_compiler import (
    _get_gemini_api_keys,
    _get_gemini_models,
    compile_ruleset_live_diagnostic,
    validate_compiled_rule,
)
from app.rule_engine import collect_fact_names

LIVE_TEST_RULESET: dict[str, Any] = {
    "version": "LIVE-DIAG-5",
    "default": {"decision": "APPROVE", "reason": "NONE"},
    "rules": [
        {
            "id": "R-ATO-03",
            "priority": 10,
            "enabled": True,
            "text": (
                "Hold it as account takeover when all of these hold: "
                "(1) the minutes since the customer's latest SIM swap is 30 or less, "
                "(2) the counterparty is new, and "
                "(3) the count of failed logins for this customer in the 45 minutes before this event is at least 2. "
                "Once that matches, don't check any further rules."
            ),
        },
        {
            "id": "R-SCAM-BN-01",
            "priority": 20,
            "enabled": True,
            "text": (
                'If the customer is an elderly customer and the memo contains any of these, '
                'ignoring case: "জরুরি", "OTP", "লটারি", then hold it as social engineering scam '
                "and keep checking the rest."
            ),
        },
        {
            "id": "R-MULE-01",
            "priority": 30,
            "enabled": True,
            "text": (
                "Decline it as mule activity and freeze the account when either the payee has been "
                "confirmed as a fraudster by the bank's analysts or the count of distinct accounts "
                "that transferred to this counterparty in the last 60 minutes, including this transfer "
                "is at least 4. Once that matches, don't check any further rules."
            ),
        },
        {
            "id": "R-CARD-01",
            "priority": 40,
            "enabled": True,
            "text": (
                "If this is an online card payment and the count of small card transactions of "
                "100 Taka or less on this card in the 10 minutes before this one is 3 or more, "
                "then decline it as card testing."
            ),
        },
        {
            "id": "R-UNLISTED-5M",
            "priority": 50,
            "enabled": True,
            "text": (
                "Hold it as account takeover when the count of outgoing payments from this account "
                "in the 5 minutes before this one is at least 3."
            ),
        },
    ],
}


def _verify_expected_ground_truth(compiled: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    by_id = {r["id"]: r for r in compiled["rules"]}

    for rid, rule in by_id.items():
        try:
            validate_compiled_rule(rule, strict_reasons=True)
        except Exception as exc:
            errors.append(f"{rid} failed strict AST validation: {exc}")

    # 1. R-ATO-03
    r1 = by_id["R-ATO-03"]
    if r1["then"] != {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False}:
        errors.append(f"R-ATO-03 unexpected then: {r1['then']}")
    if r1["stop"] is not True:
        errors.append("R-ATO-03 expected stop=True")
    f1 = set(collect_fact_names(r1["when"]))
    if f1 != {"f.mins_since_sim_swap", "counterparty.is_new", "f.failed_logins_45m"}:
        errors.append(f"R-ATO-03 unexpected facts: {f1}")

    # 2. R-SCAM-BN-01
    r2 = by_id["R-SCAM-BN-01"]
    if r2["then"] != {
        "decision": "HOLD",
        "reason": "SOCIAL_ENGINEERING_SCAM",
        "freeze": False,
    }:
        errors.append(f"R-SCAM-BN-01 unexpected then: {r2['then']}")
    if r2["stop"] is not False:
        errors.append("R-SCAM-BN-01 expected stop=False")
    f2 = set(collect_fact_names(r2["when"]))
    if f2 != {"event.customer.segment", "event.memo"}:
        errors.append(f"R-SCAM-BN-01 unexpected facts: {f2}")

    # 3. R-MULE-01
    r3 = by_id["R-MULE-01"]
    if r3["then"] != {"decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": True}:
        errors.append(f"R-MULE-01 unexpected then: {r3['then']}")
    if r3["stop"] is not True:
        errors.append("R-MULE-01 expected stop=True")
    f3 = set(collect_fact_names(r3["when"]))
    if f3 != {"counterparty.confirmed_fraud", "f.senders_to_cp_60m"}:
        errors.append(f"R-MULE-01 unexpected facts (must use f.senders_to_cp_60m): {f3}")

    # 4. R-CARD-01
    r4 = by_id["R-CARD-01"]
    if r4["then"] != {"decision": "DECLINE", "reason": "CARD_TESTING", "freeze": False}:
        errors.append(f"R-CARD-01 unexpected then: {r4['then']}")
    f4 = set(collect_fact_names(r4["when"]))
    if "f.small_card_10m" not in f4 or "event.entry_mode" not in f4:
        errors.append(f"R-CARD-01 missing expected facts: {f4}")

    # 5. R-UNLISTED-5M (MUST map to unknown.*, NEVER f.out_count_10m!)
    r5 = by_id["R-UNLISTED-5M"]
    f5 = collect_fact_names(r5["when"])
    if not f5 or not all(fn.startswith("unknown.") for fn in f5):
        errors.append(
            f"R-UNLISTED-5M must map unlisted 5m outgoing window to unknown.*, got: {f5}"
        )

    return errors


async def main_async() -> int:
    keys = _get_gemini_api_keys()
    models = _get_gemini_models()

    if not keys:
        print(
            "[INFO] No GEMINI_API_KEY (or GEMINI_API_KEYS) found in .env or environment.\n"
            "Paste your free-tier Gemini API key into .env:\n"
            "    GEMINI_API_KEY=AIza...\n"
            "and re-run: python scripts/test_gemini_live.py"
        )
        return 0

    print(
        f"Testing live Gemini batch compiler with {len(keys)} key(s), "
        f"model cascade={models} (5 rules, cache bypassed)..."
    )
    t0 = time.perf_counter()
    compiled, sources = await compile_ruleset_live_diagnostic(LIVE_TEST_RULESET)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    gemini_cnt = sum(1 for src in sources.values() if src == "gemini")
    fb_cnt = sum(1 for src in sources.values() if src == "deterministic_fallback")

    print(f"Completed in {elapsed_ms:.1f} ms | Gemini={gemini_cnt}/5 | Fallback={fb_cnt}/5")
    for rid, src in sources.items():
        print(f"  - {rid}: {src}")

    errors = _verify_expected_ground_truth(compiled)
    if errors:
        print("\n[FAIL] AST Ground-Truth Mismatches:")
        for err in errors:
            print(f"  * {err}")
        return 1

    print("\n[PASS] All 5 compiled rule ASTs matched expected ground truth 100%!")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main_async()))
