"""Strict-typed compiled rule AST evaluator and ruleset aggregator."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
import unicodedata

from app.facts import is_known_reportable_fact, resolve_fact

SEVERITY_PRECEDENCE: dict[str, int] = {
    "APPROVE": 1,
    "HOLD": 2,
    "DECLINE": 3,
}


@dataclass
class RuleEvaluationResult:
    """Aggregated outcome of evaluating a compiled ruleset against one event."""

    decision: str
    reason_codes: list[str]
    matched_rules: list[str]
    should_freeze: bool
    facts: dict[str, Any]


def collect_fact_names(node: dict[str, Any]) -> list[str]:
    """Walk a condition AST (all, any, not, leaf) and return unique fact names in encounter order."""
    names: list[str] = []
    seen: set[str] = set()

    def _walk(cur: Any) -> None:
        if type(cur) is not dict:
            return
        if "all" in cur and isinstance(cur["all"], list):
            for child in cur["all"]:
                _walk(child)
        elif "any" in cur and isinstance(cur["any"], list):
            for child in cur["any"]:
                _walk(child)
        elif "not" in cur:
            _walk(cur["not"])
        elif "fact" in cur and type(cur["fact"]) is str:
            fname = cur["fact"]
            if fname not in seen:
                seen.add(fname)
                names.append(fname)

    _walk(node)
    return names


def _strict_equals(a: Any, b: Any) -> bool:
    return type(a) is type(b) and a == b


def eval_condition(node: dict[str, Any], resolver: Callable[[str], Any]) -> bool:
    """Evaluate a compiled condition AST node with strict JSON-type semantics."""
    if "all" in node:
        return all(eval_condition(child, resolver) for child in node["all"])
    if "any" in node:
        return any(eval_condition(child, resolver) for child in node["any"])
    if "not" in node:
        return not eval_condition(node["not"], resolver)

    fact_name = node["fact"]
    op = node["op"]
    val = node.get("value")
    fact_val = resolver(fact_name)

    if op == "is_missing":
        return fact_val is None

    # Every operator other than is_missing evaluates to False when fact_val is None.
    if fact_val is None:
        return False

    if op == "eq":
        return _strict_equals(fact_val, val)

    if op == "neq":
        return type(fact_val) is type(val) and fact_val != val

    if op in ("gt", "gte", "lt", "lte"):
        if type(fact_val) is not int or type(val) is not int:
            return False
        if op == "gt":
            return fact_val > val
        if op == "gte":
            return fact_val >= val
        if op == "lt":
            return fact_val < val
        return fact_val <= val

    if op == "in":
        if not isinstance(val, list):
            return False
        return any(_strict_equals(fact_val, elem) for elem in val)

    if op == "not_in":
        if not isinstance(val, list):
            return False
        return all(not _strict_equals(fact_val, elem) for elem in val)

    if op == "contains_any":
        if type(fact_val) is not str or not isinstance(val, list):
            return False
        norm_fact = unicodedata.normalize("NFC", fact_val).lower()
        return any(
            unicodedata.normalize("NFC", elem).lower() in norm_fact
            for elem in val
            if type(elem) is str
        )

    return False


def evaluate_ruleset(
    ruleset: dict[str, Any],
    event: dict[str, Any],
    *,
    balance_before: int,
    history: list[dict[str, Any]],
    confirmed_fraud_payees: set[str],
) -> RuleEvaluationResult:
    """Evaluate a compiled ruleset against one event and aggregate decisions and facts."""
    cache: dict[str, Any] = {}

    def resolver(fact_name: str) -> Any:
        return resolve_fact(
            fact_name,
            event,
            balance_before=balance_before,
            history=history,
            confirmed_fraud_payees=confirmed_fraud_payees,
            cache=cache,
        )

    enabled_rules = sorted(
        (r for r in ruleset.get("rules", []) if r.get("enabled") is True),
        key=lambda r: (r["priority"], r["id"]),
    )

    # Compute reportable facts referenced across ALL enabled rules in sorted order,
    # regardless of whether an earlier stop=True rule short-circuits evaluation.
    facts_out: dict[str, Any] = {}
    for rule in enabled_rules:
        for fname in collect_fact_names(rule.get("when", {})):
            if is_known_reportable_fact(fname) and fname not in facts_out:
                facts_out[fname] = resolver(fname)

    matched: list[dict[str, Any]] = []
    for rule in enabled_rules:
        if eval_condition(rule["when"], resolver):
            matched.append(rule)
            if rule.get("stop") is True:
                break

    if not matched:
        default_block = ruleset["default"]
        return RuleEvaluationResult(
            decision=default_block["decision"],
            reason_codes=[default_block["reason"]],
            matched_rules=[],
            should_freeze=False,
            facts=facts_out,
        )

    matched_rules = [r["id"] for r in matched]
    decision = max(
        (r["then"]["decision"] for r in matched),
        key=lambda d: SEVERITY_PRECEDENCE[d],
    )

    reason_codes: list[str] = []
    seen_reasons: set[str] = set()
    for r in matched:
        reason = r["then"]["reason"]
        if reason != "NONE" and reason not in seen_reasons:
            seen_reasons.add(reason)
            reason_codes.append(reason)
    if not reason_codes:
        reason_codes = ["NONE"]

    should_freeze = decision == "DECLINE" and any(
        r["then"]["decision"] == "DECLINE" and bool(r["then"].get("freeze", False))
        for r in matched
    )

    return RuleEvaluationResult(
        decision=decision,
        reason_codes=reason_codes,
        matched_rules=matched_rules,
        should_freeze=should_freeze,
        facts=facts_out,
    )
