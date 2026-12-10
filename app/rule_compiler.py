"""Hybrid Gemini REST + deterministic §1.7 rule compiler with caching and AST validation."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import re
import time
from typing import Any

from dotenv import load_dotenv
import httpx

from app.deterministic_parser import (
    DeterministicParseError,
    VALID_REASON_CODES,
    parse_rule_deterministic,
)

load_dotenv()

VALID_DECISIONS: frozenset[str] = frozenset({"APPROVE", "HOLD", "DECLINE"})
VALID_OPERATORS: frozenset[str] = frozenset(
    {
        "eq",
        "neq",
        "gt",
        "gte",
        "lt",
        "lte",
        "in",
        "not_in",
        "contains_any",
        "is_missing",
    }
)
MAX_AST_DEPTH = 5
TOTAL_GEMINI_BUDGET_SEC = 5.5
PER_ATTEMPT_TIMEOUT_SEC = 3.5
RETRYABLE_HTTP_STATUSES: frozenset[int] = frozenset({429, 500, 502, 503, 504})

# Global cross-session cache: rule["text"] -> {"when": ..., "then": ..., "stop": ...}
_RULE_CACHE: dict[str, dict[str, Any]] = {}
# Single-flight map for concurrent compilations of identical uncached rule texts
_INFLIGHT: dict[str, asyncio.Future[dict[str, Any]]] = {}


class CompilationError(Exception):
    """Raised when a ruleset or rule fails compilation and AST validation."""


def clear_rule_cache() -> None:
    """Clear the global compiled rule cache (useful in tests)."""
    _RULE_CACHE.clear()


def _is_json_scalar(v: Any) -> bool:
    return type(v) in (str, int, bool, type(None))


def _validate_condition_node(node: Any, composite_depth: int = 0) -> dict[str, Any]:
    """Validate a condition AST node recursively, enforcing max nesting depth <= 5."""
    if type(node) is not dict:
        raise CompilationError("Condition node must be a JSON object")

    keys = set(node.keys())
    if keys == {"all"} or keys == {"any"}:
        key = "all" if "all" in node else "any"
        next_depth = composite_depth + 1
        if next_depth > MAX_AST_DEPTH:
            raise CompilationError(f"Condition nesting depth exceeds {MAX_AST_DEPTH}")
        children = node[key]
        if type(children) is not list:
            raise CompilationError(f"'{key}' children must be a list")
        return {
            key: [_validate_condition_node(child, next_depth) for child in children]
        }

    if keys == {"not"}:
        next_depth = composite_depth + 1
        if next_depth > MAX_AST_DEPTH:
            raise CompilationError(f"Condition nesting depth exceeds {MAX_AST_DEPTH}")
        return {"not": _validate_condition_node(node["not"], next_depth)}

    # Leaf node
    if not keys.issubset({"fact", "op", "value"}) or "fact" not in node or "op" not in node:
        raise CompilationError(f"Invalid condition leaf keys: {sorted(keys)}")

    fact = node["fact"]
    op = node["op"]
    if type(fact) is not str or not fact.strip():
        raise CompilationError("Leaf 'fact' must be a non-empty string")
    if type(op) is not str or op not in VALID_OPERATORS:
        raise CompilationError(f"Unsupported operator: {op!r}")

    if op == "is_missing":
        if "value" in node and node["value"] not in (True, None):
            raise CompilationError("is_missing value must be true, null, or omitted")
        return {"fact": fact, "op": "is_missing", "value": True}

    if "value" not in node:
        raise CompilationError(f"Operator {op!r} requires a 'value' field")

    val = node["value"]
    if op in ("gt", "gte", "lt", "lte"):
        if type(val) is not int:
            raise CompilationError(
                f"Numeric operator {op!r} requires a strict integer value"
            )
        return {"fact": fact, "op": op, "value": val}

    if op in ("in", "not_in"):
        if type(val) is not list or not all(_is_json_scalar(el) for el in val):
            raise CompilationError(f"Operator {op!r} requires a list of JSON scalars")
        return {"fact": fact, "op": op, "value": list(val)}

    if op == "contains_any":
        if type(val) is not list or not all(type(el) is str for el in val):
            raise CompilationError("contains_any requires a list of strings")
        return {"fact": fact, "op": op, "value": list(val)}

    # eq / neq
    if not _is_json_scalar(val):
        raise CompilationError(f"Operator {op!r} requires a JSON scalar value")
    return {"fact": fact, "op": op, "value": val}


def validate_compiled_rule(
    rule: dict[str, Any], *, strict_reasons: bool = True
) -> dict[str, Any]:
    """Validate and normalize a compiled rule dict {id?, priority?, enabled?, when, then, stop}."""
    if type(rule) is not dict:
        raise CompilationError("Compiled rule must be a dict")

    if "when" not in rule or "then" not in rule or "stop" not in rule:
        raise CompilationError("Compiled rule missing when, then, or stop")

    when_norm = _validate_condition_node(rule["when"], composite_depth=0)

    then_raw = rule["then"]
    if type(then_raw) is not dict:
        raise CompilationError("'then' must be a dict")

    decision = then_raw.get("decision")
    if type(decision) is not str or decision not in VALID_DECISIONS:
        raise CompilationError(f"Invalid decision: {decision!r}")

    reason = then_raw.get("reason")
    if type(reason) is not str or not reason:
        raise CompilationError("Missing or non-string reason in 'then'")
    if strict_reasons and reason not in VALID_REASON_CODES:
        raise CompilationError(f"Invalid official reason code: {reason!r}")

    if "freeze" in then_raw and then_raw["freeze"] is not None:
        if type(then_raw["freeze"]) is not bool:
            raise CompilationError("'then.freeze' must be a strict bool")
        freeze = then_raw["freeze"]
    else:
        freeze = False

    if decision != "DECLINE" and freeze is True:
        raise CompilationError("'then.freeze' may only be true when decision is DECLINE")

    stop = rule["stop"]
    if type(stop) is not bool:
        raise CompilationError("'stop' must be a strict bool")

    out: dict[str, Any] = {
        "when": when_norm,
        "then": {
            "decision": decision,
            "reason": reason,
            "freeze": freeze,
        },
        "stop": stop,
    }
    if "id" in rule:
        if type(rule["id"]) is not str or not rule["id"]:
            raise CompilationError("Rule 'id' must be a non-empty string")
        out["id"] = rule["id"]
    if "priority" in rule:
        if type(rule["priority"]) is not int:
            raise CompilationError("Rule 'priority' must be a strict int")
        out["priority"] = rule["priority"]
    if "enabled" in rule:
        if type(rule["enabled"]) is not bool:
            raise CompilationError("Rule 'enabled' must be a strict bool")
        out["enabled"] = rule["enabled"]
    return out


# ---------------------------------------------------------------------------
# Gemini System Prompt (§2 Complete Keyword Table + §1.7 Conventions + R-2 Few-Shot)
# ---------------------------------------------------------------------------

GEMINI_SYSTEM_INSTRUCTION = """You are the strict AST compiler for the Night Watch fraud-rule engine.
Compile every input English rule into exact JSON matching this root schema:
{
  "compiled": [
    {
      "id": "<exact rule id>",
      "when": <condition_node>,
      "then": {"decision": "APPROVE" | "HOLD" | "DECLINE", "reason": "<REASON_CODE>", "freeze": true | false},
      "stop": true | false
    }
  ]
}

1. CONDITION AST & STRICT TYPING
- Composites (max nesting depth 5):
  * {"all": [<cond>, ...]}  (empty {"all": []} when text says "all of an empty list of conditions")
  * {"any": [<cond>, ...]}  (empty {"any": []} when text says "any of an empty list of conditions")
  * {"not": <cond>}         ("it is not the case that ...")
- Leaf: {"fact": "<keyword>", "op": "<op>", "value": <val>}
- 10 Operators ONLY:
  * "eq": equals / is (strict JSON type: true != 1, "7000" != 7000)
  * "neq": is not equal to / is something other than (single scalar comparison)
  * "gt": more than / greater than / exceeds (value MUST be strict integer)
  * "gte": X or more / at least X (value MUST be strict integer)
  * "lt": less than / fewer than / under (value MUST be strict integer)
  * "lte": X or less / no more than X / at most X (value MUST be strict integer)
  * "in": is one of (value MUST be JSON array; empty list -> [])
  * "not_in": is none of (value MUST be JSON array, EVEN for a 1-element list like ["BD"]!)
  * "contains_any": contains any of these, ignoring case (value MUST be array of strings)
  * "is_missing": is missing or null (emit {"fact": "<keyword>", "op": "is_missing", "value": true})
- Explicit type phrases:
  * 'the number 1' -> 1 (integer)
  * 'the string "7000"' -> "7000" (string)
  * booleans: true / false; null: null.

2. COMPLETE KEYWORD TABLE (§2) — NEVER INVENT f.* NAMES!
A. Evaluable Event Types (for event.type):
   LOGIN, DEVICE_CHANGE, SIM_SWAP, PASSWORD_RESET, BENEFICIARY_ADD,
   TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY, SALARY_CREDIT, REMITTANCE_IN, ANALYST_VERDICT
B. 36 Event Fields (event.*):
   Envelope: event.session_id (str), event.seq (int), event.type (str), event.ts (str), event.received_at (str)
   Money/Auth fields:
   - event.account_id (str), event.amount (int), event.rail ("NPSB"|"BEFTN"|"RTGS"|"INTERNAL"),
     event.device_id (str), event.geo (str), event.memo (str), event.agent_id (str),
     event.card_id (str), event.entry_mode ("ONLINE"|"POS"), event.biller_category (str),
     event.old_device_id (str), event.new_device_id (str), event.success (bool),
     event.method (str), event.source_country (str), event.source (str),
     event.ref_seq (int), event.verdict ("FRAUD"|"LEGIT")
   Customer block:
   - event.customer.id (str)
   - event.customer.segment ("STUDENT"|"SALARIED"|"BUSINESS"|"ELDERLY"|"EXPAT_FAMILY"|"GENERAL")
   - event.customer.age_band ("18-25"|"26-35"|"36-45"|"46-59"|"60+")
   - event.customer.account_age_days (int), event.customer.last_active_days (int),
     event.customer.avg_monthly_out (int), event.customer.home_geo (str)
   Counterparty block (TRANSFER):
   - event.counterparty.account_id (str), event.counterparty.bank (str),
     event.counterparty.name (str), event.counterparty.first_seen (str|null)
   Beneficiary block (BENEFICIARY_ADD):
   - event.beneficiary.account_id (str), event.beneficiary.bank (str), event.beneficiary.name (str)
   Merchant block (CARD_TXN):
   - event.merchant.id (str), event.merchant.category (str), event.merchant.country (str)

C. 8 Built-in Facts:
   - account.balance (int): available balance right before this money-out event
   - txn.hour (int): Dhaka hour 0..23 of event.ts on money-out events
   - txn.geo_is_home (bool): event.geo == event.customer.home_geo on TRANSFER / MFS_CASHOUT
   - txn.amount_pct_of_monthly_avg (int): (amount * 100) // max(1, customer.avg_monthly_out)
   - counterparty.is_new (bool): counterparty.first_seen is null on TRANSFER
   - counterparty.first_seen_days (int): days since counterparty.first_seen on TRANSFER
   - counterparty.confirmed_fraud (bool): counterparty.account_id confirmed fraud earlier tonight
   - counterparty.mins_since_beneficiary_add (int): whole minutes since customer added this counterparty

D. ALL 49 Historical Features (ONLY 6 have include_current=True; the other 43 EXCLUDE current event!):
   1. f.agents_90m: distinct agent_id on MFS_CASHOUT by account_id, 90m [INCLUDES current]
   2. f.bills_20m: count BILL_PAY by account_id, 20m [excludes current]
   3. f.card_30m: count CARD_TXN by card_id, 30m [excludes current]
   4. f.card_cnt_5m: count CARD_TXN by card_id, 5m [excludes current]
   5. f.card_count_10m: count CARD_TXN by card_id, 10m [excludes current]
   6. f.card_max_120m: max amount on CARD_TXN by card_id, 120m [INCLUDES current]
   7. f.card_max_30m: max amount on CARD_TXN by card_id, 30m [excludes current]
   8. f.card_txn_15m: count CARD_TXN by card_id, 15m [excludes current]
   9. f.cash_count_60m: count MFS_CASHOUT by customer.id, 60m [excludes current]
   10. f.cash_max_45m: max amount on MFS_CASHOUT by account_id, 45m [excludes current]
   11. f.cashouts_10m: count MFS_CASHOUT by account_id, 10m [excludes current]
   12. f.cp_senders_30m: distinct account_id on TRANSFER by counterparty.account_id, 30m [INCLUDES current]
   13. f.cust_amt_60m: sum amount across {TRANSFER, LOGIN} by customer.id, 60m [excludes current]
   14. f.dev_big_60m: count {TRANSFER, MFS_CASHOUT} with amount >= 10000 by device_id, 60m [excludes current]
   15. f.dev_fail_30m: count failed LOGIN (success==false) by device_id, 30m [excludes current]
   16. f.dev_people_60m: distinct customer.id across {LOGIN, TRANSFER} by device_id, 60m [excludes current]
   17. f.devices_60m: distinct device_id on LOGIN by customer.id, 60m [excludes current]
   18. f.failed_25m: count failed LOGIN by customer.id, 25m, empty=0 [excludes current]
   19. f.failed_logins_20m: count failed LOGIN by customer.id, 20m, empty=0 [excludes current]
   20. f.failed_logins_30m: count failed LOGIN by customer.id, 30m, empty=0 [excludes current]
   21. f.failed_logins_45m: count failed LOGIN by customer.id, 45m, empty=0 [excludes current]
   22. f.failed_logins_60m: count failed LOGIN by customer.id, 60m, empty=0 [excludes current]
   23. f.last_memo: latest memo on earlier TRANSFER by account_id, empty=null [excludes current]
   24. f.last_out_memo: latest memo on earlier {TRANSFER, MFS_CASHOUT} by account_id, empty=null [excludes current]
   25. f.last_reset_method: latest method on earlier PASSWORD_RESET by customer.id, empty=null [excludes current]
   26. f.mins_since_device_change: minutes since latest DEVICE_CHANGE by customer.id, empty=null [excludes current]
   27. f.mins_since_fail: minutes since latest failed LOGIN by customer.id, empty=null [excludes current]
   28. f.mins_since_login: minutes since latest successful LOGIN by customer.id, empty=null [excludes current]
   29. f.mins_since_out: minutes since latest {TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY} by account_id, empty=null [excludes current]
   30. f.mins_since_reset: minutes since latest PASSWORD_RESET by customer.id, empty=null [excludes current]
   31. f.mins_since_sim_swap: minutes since latest SIM_SWAP by customer.id, empty=null [excludes current]
   32. f.new_device: latest new_device_id on earlier DEVICE_CHANGE by customer.id, empty=null [excludes current]
   33. f.out_cnt_60m: count money-out {TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY} by account_id, 60m, empty=0 [excludes current]
   34. f.out_count_10m: count money-out by account_id, 10m, empty=0 [excludes current]
   35. f.out_count_15m: count money-out by account_id, 15m, empty=0 [excludes current]
   36. f.out_count_20m: count money-out by account_id, 20m, empty=0 [excludes current]
   37. f.out_count_25m: count money-out by account_id, 25m, empty=0 [excludes current]
   38. f.out_count_30m: count money-out by account_id, 30m, empty=0 [excludes current]
   39. f.out_new_sum_90m: sum amount on TRANSFER where counterparty.first_seen is null by account_id, 90m, empty=0 [excludes current]
   40. f.out_sum_30m_inc: sum amount on money-out by account_id, 30m, empty=0 [INCLUDES current]
   41. f.out_sum_15m: sum amount on money-out by account_id, 15m, empty=0 [excludes current]
   42. f.out_sum_30m: sum amount on money-out by account_id, 30m, empty=0 [excludes current]
   43. f.out_sum_60m: sum amount on money-out by account_id, 60m, empty=0 [excludes current]
   44. f.out_sum_90m: sum amount on money-out by account_id, 90m, empty=0 [excludes current]
   45. f.payers_60m: distinct account_id on TRANSFER by counterparty.account_id, 60m, empty=0 [excludes current]
   46. f.senders_15m: distinct account_id on TRANSFER by counterparty.account_id, 15m, empty=0 [INCLUDES current]
   47. f.senders_to_cp_60m: distinct account_id on TRANSFER by counterparty.account_id, 60m, empty=0 [INCLUDES current]
   48. f.small_card_10m: count CARD_TXN with amount <= 100 by card_id, 10m, empty=0 [excludes current]
   49. f.tr_max_60m: max amount on TRANSFER by account_id, 60m, empty=null [excludes current]

E. Natural Desk Phrase Mappings (§1.7):
   - "from the customer's home city/district" / "same as home geo" -> txn.geo_is_home eq true; "outside their home city" -> txn.geo_is_home eq false
   - "percentage of the customer's average monthly outgoing amount" -> txn.amount_pct_of_monthly_avg
   - "hour of the day in Dhaka" / "Dhaka clock hour" -> txn.hour
   - "available balance before this event" / "what the customer could still spend" -> account.balance
   - "confirmed as a fraudster by the bank's analysts" -> counterparty.confirmed_fraud eq true
   - "days ago the customer first paid this payee" -> counterparty.first_seen_days
   - "full minutes since the customer last added this payee as a beneficiary" -> counterparty.mins_since_beneficiary_add
   - "aged 60 or more" -> event.customer.age_band eq "60+"; "aged 18 to 25" -> "18-25"
   - "elderly customer" -> event.customer.segment eq "ELDERLY"; "expat family" -> "EXPAT_FAMILY"
   - "sent by RTGS/NPSB/BEFTN/internal transfer" -> event.rail eq "RTGS"|"NPSB"|"BEFTN"|"INTERNAL"
   - "online card payment" -> event.entry_mode eq "ONLINE"; "point of sale" / "POS" -> event.entry_mode eq "POS"

3. UNKNOWN FEATURES & OUTCOMES (§1.7)
- CRITICAL: If a rule mentions ANY concept or window NOT in the 49 features above (e.g. "risk score" or "outgoing payments in the 5 minutes before this one"), NEVER approximate with a nearby feature! Emit "fact": "unknown.<snake_case_name>".
- Decisions: "APPROVE", "HOLD", "DECLINE".
- 6 Valid Reason Codes ONLY:
  "ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM", "CARD_TESTING", "DORMANT_REACTIVATION", "NONE" ("with no fraud reason" -> "NONE").
- freeze: true ONLY when decision == "DECLINE" and rule says "freeze the account"; otherwise false.
- stop: true when rule says "don't check any further rules"; false when "keep checking the rest" (or omitted).

4. WORKED FEW-SHOT EXAMPLE (Night 0 R-2):
Input rules:
[
  {"id": "R-ATO-02", "text": "If all of these hold: (1) the minutes since the customer's latest SIM swap is 30 or less, (2) the counterparty is new, and (3) the count of outgoing payments from this account in the 10 minutes before this one is 1 or more, then decline it as account takeover and freeze the account. Once that matches, don't check any further rules."},
  {"id": "R-ATO-03", "text": "Hold it as account takeover when all of these hold: (1) the minutes since the customer's latest SIM swap is 30 or less, (2) the counterparty is new, and (3) the count of failed logins for this customer in the 45 minutes before this event is at least 2. Once that matches, don't check any further rules."}
]
Expected JSON output:
{
  "compiled": [
    {
      "id": "R-ATO-02",
      "when": {
        "all": [
          {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 30},
          {"fact": "counterparty.is_new", "op": "eq", "value": true},
          {"fact": "f.out_count_10m", "op": "gte", "value": 1}
        ]
      },
      "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": true},
      "stop": true
    },
    {
      "id": "R-ATO-03",
      "when": {
        "all": [
          {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 30},
          {"fact": "counterparty.is_new", "op": "eq", "value": true},
          {"fact": "f.failed_logins_45m", "op": "gte", "value": 2}
        ]
      },
      "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": false},
      "stop": true
    }
  ]
}
"""


def _get_gemini_api_keys() -> list[str]:
    """Return deduplicated list of configured Gemini API keys."""
    keys: list[str] = []
    seen: set[str] = set()
    primary = (os.getenv("GEMINI_API_KEY") or "").strip()
    if primary:
        seen.add(primary)
        keys.append(primary)
    extra_raw = os.getenv("GEMINI_API_KEYS") or ""
    for part in extra_raw.split(","):
        k = part.strip()
        if k and k not in seen:
            seen.add(k)
            keys.append(k)
    return keys


def _get_gemini_models() -> list[str]:
    """Return deduplicated cascade of Gemini models to try."""
    models: list[str] = []
    seen: set[str] = set()
    primary = (os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()
    if primary:
        seen.add(primary)
        models.append(primary)
    fallbacks_raw = os.getenv(
        "GEMINI_FALLBACK_MODELS", "gemini-2.5-flash-lite"
    )
    for part in fallbacks_raw.split(","):
        m = part.strip()
        if m and m not in seen:
            seen.add(m)
            models.append(m)
    return models


def _strip_markdown_fences(raw_text: str) -> str:
    """Strip optional ```json ... ``` markdown code fences around LLM JSON output."""
    cleaned = raw_text.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, flags=re.IGNORECASE | re.DOTALL)
    if m:
        return m.group(1).strip()
    return cleaned


async def _call_gemini_batch(
    batch: list[tuple[str, str]],
    api_keys: list[str],
    models: list[str],
) -> dict[str, dict[str, Any]]:
    """Send one batched Gemini REST call with key/model rotation within a 5.5s budget."""
    prompt_payload = json.dumps(
        [{"id": rid, "text": rtext} for rid, rtext in batch],
        ensure_ascii=False,
    )
    deadline = time.monotonic() + TOTAL_GEMINI_BUDGET_SEC
    attempts = [(model, key) for model in models for key in api_keys]

    async with httpx.AsyncClient() as client:
        for model, api_key in attempts:
            remaining = deadline - time.monotonic()
            if remaining <= 0.05:
                break
            timeout_sec = min(PER_ATTEMPT_TIMEOUT_SEC, remaining)

            gen_cfg: dict[str, Any] = {
                "temperature": 0.0,
                "responseMimeType": "application/json",
            }
            if model.startswith("gemini-3"):
                gen_cfg["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
            elif model.startswith("gemini-2.5"):
                gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}

            req_body = {
                "systemInstruction": {
                    "parts": [{"text": GEMINI_SYSTEM_INSTRUCTION}]
                },
                "contents": [
                    {
                        "role": "user",
                        "parts": [{"text": prompt_payload}],
                    }
                ],
                "generationConfig": gen_cfg,
            }
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent"
            )

            try:
                resp = await client.post(
                    url,
                    headers={
                        "x-goog-api-key": api_key,
                        "Content-Type": "application/json",
                    },
                    json=req_body,
                    timeout=timeout_sec,
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                continue

            if resp.status_code in RETRYABLE_HTTP_STATUSES:
                continue
            if resp.status_code != 200:
                continue

            try:
                resp_json = resp.json()
                text_out = resp_json["candidates"][0]["content"]["parts"][0]["text"]
                parsed = json.loads(_strip_markdown_fences(text_out))
            except (KeyError, IndexError, TypeError, ValueError):
                continue

            compiled_list: Any = None
            if type(parsed) is dict and type(parsed.get("compiled")) is list:
                compiled_list = parsed["compiled"]
            elif type(parsed) is list:
                compiled_list = parsed

            if type(compiled_list) is list:
                by_id: dict[str, dict[str, Any]] = {}
                for item in compiled_list:
                    if type(item) is dict and type(item.get("id")) is str:
                        by_id[item["id"]] = item
                if by_id:
                    return by_id

    return {}


def _compile_single_fallback(temp_id: str, text: str) -> dict[str, Any]:
    """Compile and strictly validate one rule via the deterministic §1.7 parser."""
    try:
        det = parse_rule_deterministic(temp_id, text)
    except DeterministicParseError as exc:
        raise CompilationError(f"Deterministic parser failed on {temp_id}: {exc}") from exc
    validated = validate_compiled_rule(det, strict_reasons=True)
    return {
        "when": validated["when"],
        "then": validated["then"],
        "stop": validated["stop"],
    }


async def compile_ruleset(ruleset: dict[str, Any]) -> dict[str, Any]:
    """Compile a Night Watch ruleset using cache + single-flight + Gemini REST + §1.7 fallback."""
    if type(ruleset) is not dict:
        raise CompilationError("Ruleset must be a dict")

    default_block = ruleset.get("default")
    if (
        type(default_block) is not dict
        or default_block.get("decision") not in VALID_DECISIONS
        or type(default_block.get("reason")) is not str
        or not default_block["reason"]
    ):
        raise CompilationError("Invalid or missing default block in ruleset")

    raw_rules = ruleset.get("rules")
    if type(raw_rules) is not list:
        raise CompilationError("Ruleset 'rules' must be a list")

    # Pre-validate rule envelopes and classify each slot
    slots: list[tuple[str, dict[str, Any]]] = []
    batch_to_compile: list[tuple[str, str]] = []
    owned_futures: dict[str, asyncio.Future[dict[str, Any]]] = {}
    loop = asyncio.get_running_loop()

    try:
        for idx, raw_rule in enumerate(raw_rules):
            if type(raw_rule) is not dict:
                raise CompilationError("Each rule must be a dict")
            rule_id = raw_rule.get("id")
            priority = raw_rule.get("priority")
            enabled = raw_rule.get("enabled")
            if (
                type(rule_id) is not str
                or not rule_id
                or type(priority) is not int
                or type(enabled) is not bool
            ):
                raise CompilationError("Rule missing valid id, priority, or enabled")

            # 1. Pre-compiled AST rule passthrough (Step 3 compatibility)
            if (
                "when" in raw_rule
                and "then" in raw_rule
                and "stop" in raw_rule
                and "text" not in raw_rule
            ):
                validated_pre = validate_compiled_rule(raw_rule, strict_reasons=False)
                slots.append(("precompiled", validated_pre))
                continue

            # Must carry non-empty English 'text'
            text = raw_rule.get("text")
            if type(text) is not str or not text.strip():
                raise CompilationError(f"Rule {rule_id!r} missing valid 'text'")

            # 2. Disabled rule -> skip compilation (zero quota, zero latency)
            if enabled is False:
                slots.append(
                    (
                        "precompiled",
                        {
                            "id": rule_id,
                            "priority": priority,
                            "enabled": False,
                            "when": {"all": []},
                            "then": {
                                "decision": "APPROVE",
                                "reason": "NONE",
                                "freeze": False,
                            },
                            "stop": False,
                        },
                    )
                )
                continue

            # 3. Cache hit
            if text in _RULE_CACHE:
                cached_core = copy.deepcopy(_RULE_CACHE[text])
                slots.append(
                    (
                        "precompiled",
                        {
                            "id": rule_id,
                            "priority": priority,
                            "enabled": True,
                            **cached_core,
                        },
                    )
                )
                continue

            # 4. Single-flight dedup check
            if text not in _INFLIGHT:
                fut: asyncio.Future[dict[str, Any]] = loop.create_future()
                _INFLIGHT[text] = fut
                owned_futures[text] = fut
                batch_to_compile.append((f"B{idx}_{rule_id}", text))

            slots.append(
                (
                    "await_text",
                    {
                        "id": rule_id,
                        "priority": priority,
                        "enabled": True,
                        "text": text,
                        "future": _INFLIGHT[text],
                    },
                )
            )
    except Exception as exc:
        # Clean up any futures created in this call before raising
        for text, fut in owned_futures.items():
            _INFLIGHT.pop(text, None)
            if not fut.done():
                fut.set_exception(exc)
                fut.exception()
        raise

    # Execute owned batch compilation (at most ONE Gemini HTTP call for all uncached texts)
    if batch_to_compile:
        api_keys = _get_gemini_api_keys()
        gemini_results: dict[str, dict[str, Any]] = {}
        if api_keys:
            models = _get_gemini_models()
            gemini_results = await _call_gemini_batch(
                batch_to_compile, api_keys, models
            )

        first_error: CompilationError | None = None
        for temp_id, text in batch_to_compile:
            fut = owned_futures[text]
            core_result: dict[str, Any] | None = None

            if temp_id in gemini_results:
                try:
                    validated_gem = validate_compiled_rule(
                        gemini_results[temp_id], strict_reasons=True
                    )
                    core_result = {
                        "when": validated_gem["when"],
                        "then": validated_gem["then"],
                        "stop": validated_gem["stop"],
                    }
                except CompilationError:
                    core_result = None

            if core_result is None:
                try:
                    core_result = _compile_single_fallback(temp_id, text)
                except CompilationError as exc:
                    _INFLIGHT.pop(text, None)
                    if not fut.done():
                        fut.set_exception(exc)
                        fut.exception()
                    if first_error is None:
                        first_error = exc
                    continue

            _RULE_CACHE[text] = copy.deepcopy(core_result)
            _INFLIGHT.pop(text, None)
            if not fut.done():
                fut.set_result(core_result)

        if first_error is not None:
            raise first_error

    # Assemble final compiled rules list
    compiled_rules: list[dict[str, Any]] = []
    for kind, info in slots:
        if kind == "precompiled":
            compiled_rules.append(info)
        else:
            core = copy.deepcopy(await info["future"])
            compiled_rules.append(
                {
                    "id": info["id"],
                    "priority": info["priority"],
                    "enabled": True,
                    "when": core["when"],
                    "then": core["then"],
                    "stop": core["stop"],
                }
            )

    return {
        "version": ruleset.get("version", ""),
        "default": {
            "decision": default_block["decision"],
            "reason": default_block["reason"],
        },
        "rules": compiled_rules,
    }


async def compile_ruleset_live_diagnostic(
    ruleset: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, str]]:
    """Compile a ruleset bypassing cache and report per-rule source ('gemini' or 'deterministic_fallback')."""
    api_keys = _get_gemini_api_keys()
    models = _get_gemini_models()
    raw_rules = ruleset["rules"]
    batch = [
        (r["id"], r["text"])
        for r in raw_rules
        if r.get("enabled") is True and type(r.get("text")) is str
    ]
    gemini_results = (
        await _call_gemini_batch(batch, api_keys, models) if api_keys and batch else {}
    )

    compiled_rules: list[dict[str, Any]] = []
    sources: dict[str, str] = {}
    for r in raw_rules:
        rid = r["id"]
        if r.get("enabled") is False:
            sources[rid] = "skipped_disabled"
            compiled_rules.append(
                {
                    "id": rid,
                    "priority": r["priority"],
                    "enabled": False,
                    "when": {"all": []},
                    "then": {"decision": "APPROVE", "reason": "NONE", "freeze": False},
                    "stop": False,
                }
            )
            continue

        core: dict[str, Any] | None = None
        if rid in gemini_results:
            try:
                v_gem = validate_compiled_rule(gemini_results[rid], strict_reasons=True)
                core = {
                    "when": v_gem["when"],
                    "then": v_gem["then"],
                    "stop": v_gem["stop"],
                }
                sources[rid] = "gemini"
            except CompilationError:
                core = None

        if core is None:
            core = _compile_single_fallback(rid, r["text"])
            sources[rid] = "deterministic_fallback"

        compiled_rules.append(
            {
                "id": rid,
                "priority": r["priority"],
                "enabled": True,
                **core,
            }
        )

    return (
        {
            "version": ruleset.get("version", ""),
            "default": dict(ruleset["default"]),
            "rules": compiled_rules,
        },
        sources,
    )

