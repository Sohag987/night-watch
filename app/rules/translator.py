"""Translate English rule sentences into compiled rules.

The supported grammar (deliberately small, but enough for the demo):

    <condition> [and <condition>]*
    <condition> := <comparison> | not <comparison> | all of ... | any of ...

    <comparison> := <keyword> <operator phrase> <literal>
    <literal>    := number | quoted string | bare word | list of literals

Examples:

    "if amount is greater than 50000 then HOLD"
    "if the payee is new and amount is greater than 1000 then HOLD"
    "if not (account is frozen) then ALLOW"
    "if channel is in [atm, pos] then BLOCK"
"""

from __future__ import annotations

import re
from typing import Any

from app.errors import RuleTranslationError
from app.rules.ast import AllOf, AnyOf, Comparison, CompiledRule, Condition, Not, Then
from app.rules.keywords import KEYWORD_BY_NAME, resolve_phrase
from app.rules.operators import resolve_operator

#: Clause separators, longest first so "and" does not eat "or".
_CONJUNCTIONS = (" and ", " or ", " but also ")

_LIST_RE = re.compile(r"\[([^\]]*)\]")
_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_WORD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")
_QUOTED_RE = re.compile(r"^['\"](.*)['\"]$")


def _normalise(text: str) -> str:
    """Lowercase and collapse whitespace."""
    return " ".join(text.lower().split())


def _split_condition_text(text: str) -> list[str]:
    """Split a condition string on `and` / `or`, keeping each clause intact."""
    lowered = _normalise(text)
    parts = [lowered]
    # Split iteratively so mixed `and`/`or` clauses are separated.
    for separator in _CONJUNCTIONS:
        next_parts: list[str] = []
        for part in parts:
            next_parts.extend(part.split(separator))
        parts = next_parts
    return [part.strip() for part in parts if part.strip()]


def _parse_literal(raw: str) -> Any:
    """Turn a literal token into a Python value."""
    token = raw.strip().rstrip(".")
    if not token:
        return ""
    list_match = _LIST_RE.match(token)
    if list_match:
        inner = list_match.group(1)
        items = [item.strip() for item in inner.split(",") if item.strip()]
        return [_parse_literal(item) for item in items]
    quoted = _QUOTED_RE.match(token)
    if quoted:
        return quoted.group(1)
    if _NUMBER_RE.match(token):
        return float(token) if "." in token else int(token)
    if token.lower() in ("true", "false"):
        return token.lower() == "true"
    if token.lower() in ("null", "none"):
        return None
    if _WORD_RE.match(token):
        return token
    return token.strip("'\"")


def _find_keyword(clause: str) -> tuple[str, str] | None:
    """Locate the keyword and the remaining text in a clause."""
    best_name: str | None = None
    best_len = 0
    best_rest = ""
    for name in KEYWORD_BY_NAME:
        for variant in (name, name.replace(".", " "), name.split(".")[-1]):
            needle = _normalise(variant)
            index = clause.find(needle)
            if index == -1:
                continue
            # Prefer the longest match that starts earliest.
            if len(needle) > best_len or (len(needle) == best_len and index < clause.find(best_name or "")):
                best_name = name
                best_len = len(needle)
                best_rest = clause[:index] + " " + clause[index + len(needle) :]
    if best_name is None:
        # Fall back to phrase matching for natural phrasings like "new payee".
        keyword = resolve_phrase(clause)
        if keyword is None:
            return None
        return keyword.name, clause
    return best_name, best_rest


def _parse_comparison(clause: str) -> Comparison:
    """Parse a single comparison clause."""
    located = _find_keyword(clause)
    if located is None:
        raise RuleTranslationError(f"Could not find a keyword in clause: {clause!r}")
    keyword_name, rest = located

    operator = resolve_operator(rest)
    if operator is None:
        raise RuleTranslationError(f"Could not find an operator in clause: {clause!r}")

    # The literal is whatever follows the operator phrase.
    literal_text = _literal_after_operator(rest, operator)
    right = _parse_literal(literal_text)
    return Comparison(left=keyword_name, op=operator, right=right)


def _literal_after_operator(rest: str, operator: str) -> str:
    """Extract the right-hand literal from the text after the keyword."""
    from app.rules.operators import OPERATOR_PHRASES

    candidates = [phrase for phrase, name in OPERATOR_PHRASES.items() if name == operator]
    best: str | None = None
    best_len = 0
    for phrase in candidates:
        index = rest.find(phrase)
        if index == -1:
            continue
        if len(phrase) > best_len:
            best = phrase
            best_len = len(phrase)
    if best is None:
        raise RuleTranslationError(f"Could not locate operator {operator!r} in {rest!r}")
    return rest[rest.find(best) + len(best) :].strip()


def _parse_clause(clause: str) -> tuple[Condition, str]:
    """Parse one clause, returning the condition and its connector."""
    lowered = _normalise(clause)
    negated = False
    if lowered.startswith("not ") or lowered.startswith("it is not "):
        negated = True
        lowered = lowered[4:] if lowered.startswith("not ") else lowered[7:]
        negated = True

    condition: Condition
    if lowered.startswith("all of ") or lowered.startswith("all "):
        condition = AllOf(children=())
    elif lowered.startswith("any of ") or lowered.startswith("any "):
        condition = AnyOf(children=())
    else:
        condition = _parse_comparison(lowered)

    if negated:
        condition = Not(child=condition)
    return condition, lowered


def _detect_connector(clause: str) -> str | None:
    """Return the connector that precedes a clause, if any."""
    lowered = _normalise(clause)
    if " or " in lowered:
        return "or"
    if " and " in lowered:
        return "and"
    return None


def translate_condition(text: str) -> Condition:
    """Translate an English condition into a condition tree."""
    cleaned = _strip_condition_filler(text)
    if not cleaned:
        raise RuleTranslationError("Empty condition text")

    clauses = _split_condition_text(cleaned)
    if not clauses:
        raise RuleTranslationError(f"Could not parse condition: {text!r}")

    conditions: list[Condition] = []
    connectors: list[str] = []
    for clause in clauses:
        connector = _detect_connector(clause)
        condition, _ = _parse_clause(clause)
        conditions.append(condition)
        connectors.append(connector or "and")

    # Merge `any` groups where an `or` connector appears.
    merged: list[Condition] = []
    group: list[Condition] = []
    for condition, connector in zip(conditions, connectors):
        if connector == "or":
            group.append(condition)
            continue
        if group:
            merged.append(AnyOf(children=tuple(group)))
            group = []
        merged.append(condition)
    if group:
        merged.append(AnyOf(children=tuple(group)))

    if len(merged) == 1:
        return merged[0]
    return AllOf(children=tuple(merged))


def _strip_condition_filler(text: str) -> str:
    """Remove leading `if`/`when` and trailing `then ...` clauses."""
    cleaned = _normalise(text)
    cleaned = re.sub(r"^\s*(if|when|whenever)\s+", "", cleaned)
    cleaned = re.sub(r"\bthen\b.*$", "", cleaned)
    cleaned = re.sub(r"\b(hold|block|allow)\b\s*$", "", cleaned)
    return cleaned.strip(" ,")


def translate_rule(rule_id: str, text: str, priority: int = 100, then_action: str = "HOLD") -> CompiledRule:
    """Compile one English rule sentence into a `CompiledRule`."""
    condition_text, action, reason_code = _split_rule(text, then_action)
    try:
        condition = translate_condition(condition_text)
    except RuleTranslationError:
        raise
    then = Then(action=action, reason_code=reason_code, stop=True)
    return CompiledRule(
        rule_id=rule_id,
        priority=priority,
        condition=condition,
        then=then,
        source_text=text,
    )


def _split_rule(text: str, default_action: str) -> tuple[str, str, str | None]:
    """Split a rule sentence into condition, action, and reason code."""
    normalised = _normalise(text)
    action = default_action
    reason_code: str | None = None

    if " then " in normalised:
        condition_text, action_text = normalised.split(" then ", 1)
        action_text = action_text.strip()
        for candidate in ("hold", "block", "allow"):
            if action_text.startswith(candidate):
                action = candidate.upper()
                remainder = action_text[len(candidate) :].strip()
                reason_code = remainder or None
                break
    else:
        condition_text = normalised

    condition_text = condition_text.strip()
    if condition_text.startswith("if "):
        condition_text = condition_text[3:]
    return condition_text, action, reason_code
