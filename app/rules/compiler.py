"""Compile an English ruleset into executable rules, using Gemini.

The Rule Language is described to the model rather than parsed by hand. The
model is given the keyword table (every fact and feature a rule may reference)
and the list of decision values, and it answers with a JSON condition tree
that mirrors `app/rules/ast.py`.

The compiled tree is validated against the keyword table before it is used: a
rule that names an unknown keyword is a translation failure, not a silent
no-match.
"""

from __future__ import annotations

import logging
from typing import Any

from app.errors import RuleTranslationError
from app.llm.client import GeminiClient, get_client
from app.rules.ast import AllOf, AnyOf, Comparison, CompiledRule, Condition, Not, Then
from app.rules.keywords import KEYWORD_BY_NAME, keyword_reference

logger = logging.getLogger(__name__)

#: The decisions a rule may ask for.
DECISIONS = ("APPROVE", "HOLD", "DECLINE")

#: The JSON schema the model must answer with.
#:
#: The condition is a *flat* list of clauses rather than a nested tree. The
#: nested form is what the AST uses, but Gemini's schema validator will not
#: populate a recursive `children` array, so the model answers with clauses
#: and the compiler rebuilds the tree from them.
_CLAUSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "left": {"type": "string"},
        "op": {
            "type": "string",
            "enum": [
                "eq",
                "neq",
                "gt",
                "gte",
                "lt",
                "lte",
                "in",
                "contains_any",
                "is_missing",
                "is_present",
            ],
        },
        "right": {
            "anyOf": [
                {"type": "number"},
                {"type": "string"},
                {"type": "boolean"},
                {"type": "array", "items": {"type": "string"}},
                {"type": "null"},
            ]
        },
        #: "and" (default), "or" — how this clause joins the ones before it.
        "join": {"type": "string", "enum": ["and", "or"]},
        #: "not" wraps this clause.
        "negated": {"type": "boolean"},
    },
    "required": ["left", "op"],
}

RULESET_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "rules": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "priority": {"type": "integer"},
                    "decision": {"type": "string", "enum": list(DECISIONS)},
                    "reason_code": {"type": "string"},
                    "stop": {"type": "boolean"},
                    "actions": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "clauses": {
                        "type": "array",
                        "items": _CLAUSE_SCHEMA,
                    },
                },
                "required": ["id", "decision", "clauses"],
            },
        }
    },
    "required": ["rules"],
}


SYSTEM_INSTRUCTION = """\
You compile a fraud-detection ruleset written in plain English into a flat list
of clauses.

You are given a keyword table. The `left` value of every clause MUST be one of
the keyword names in that table, spelled exactly as written there. Never invent
a keyword. If a sentence mentions something the keyword table cannot express,
use the closest keyword that is available.

Output one clause per condition in the sentence, in the order they appear:
- "and" becomes join "and"; "or", "either ... or" and "come together" become
  join "or".
- The first clause of a rule always uses join "and".
- "not" sets negated to true on that clause.
- "60 minutes ago or less", "at most 60 minutes" -> op "lte".
- "60 minutes ago" on its own -> op "lte".
- "at least N", "N or more" -> op "gte".
- "more than N", "over N", "exceeds N" -> op "gt".
- "fewer than N", "under N" -> op "lt".
- "is new", "never paid before" -> op "eq" with right true.
- "is not new" -> op "eq" with right false.
- A bare identifier comparison such as "the rail is NPSB" -> op "eq" with the
  identifier as a string on the right.
- A list comparison such as "the rail is one of NPSB, BEFTN" -> op "in" with a
  list on the right.
- A rule with no condition at all gets an empty clause list.

Also report:
- "stop" is true when the rule says to not check any further rules; "keep
  checking" means stop is false.
- The decision is APPROVE, HOLD or DECLINE. Read the action word in the
  sentence: "decline"/"block" -> DECLINE, "hold" -> HOLD, "approve"/"allow" ->
  APPROVE.
- The reason code is the short label the sentence gives for the decision, in
  upper case with underscores, such as ACCOUNT_TAKEOVER. Leave it empty when
  the sentence gives none.
- The actions list holds side effects the sentence asks for; use
  ["FREEZE_ACCOUNT"] when it says to freeze the account.
"""


def compile_prompt(
    ruleset_texts: list[dict[str, Any]],
    history: list[dict[str, Any]] | None = None,
) -> str:
    """Build the prompt that asks the model to compile `ruleset_texts`."""
    lines = ["Compile each rule below into a condition tree.", ""]
    lines.append("Keyword table:")
    lines.append(keyword_reference())
    lines.append("")

    if history:
        lines.append("Events already seen in this session:")
        for item in history:
            lines.append(f"- {item}")
        lines.append("")

    lines.append("Rules:")
    for spec in ruleset_texts:
        lines.append(
            f"- id: {spec.get('id')}\n"
            f"  priority: {spec.get('priority', 100)}\n"
            f"  text: {spec.get('text', '')}"
        )
    return "\n".join(lines)


def compile_ruleset(
    ruleset_texts: list[dict[str, Any]],
    client: GeminiClient | None = None,
    history: list[dict[str, Any]] | None = None,
) -> list[CompiledRule]:
    """Compile a list of rule specs into compiled rules, sorted by priority.

    `ruleset_texts` is a list of `{"id", "priority", "text", "then"}` dicts.
    `history` is the events already seen in the session; it is passed to the
    model so a rule written for this night can be read against what actually
    happened.
    """
    if not ruleset_texts:
        return []

    llm = client or get_client()
    answer = llm.generate_json(
        prompt=compile_prompt(ruleset_texts, history),
        schema=RULESET_SCHEMA,
        system_instruction=SYSTEM_INSTRUCTION,
    )

    compiled = _rules_from_answer(answer, ruleset_texts)
    return sorted(compiled, key=lambda rule: (rule.priority, rule.rule_id))


def _rules_from_answer(
    answer: dict[str, Any],
    ruleset_texts: list[dict[str, Any]],
) -> list[CompiledRule]:
    """Turn the model's answer into compiled rules."""
    by_id = {str(spec.get("id")): spec for spec in ruleset_texts}
    compiled: list[CompiledRule] = []

    for entry in answer.get("rules") or []:
        rule_id = str(entry.get("id") or "").strip()
        if not rule_id:
            raise RuleTranslationError("The model returned a rule without an id")

        spec = by_id.get(rule_id, {})
        decision = str(entry.get("decision") or spec.get("then") or "HOLD").upper()
        if decision not in DECISIONS:
            raise RuleTranslationError(
                f"Rule {rule_id!r} asked for an unknown decision {decision!r}"
            )

        reason_code = entry.get("reason_code") or spec.get("reason_code") or None
        if not reason_code:
            reason_code = _reason_code_from_text(spec.get("text", ""))

        then = Then(
            action=decision,
            reason_code=reason_code,
            stop=bool(entry.get("stop", True)),
        )
        condition = _condition_from(entry.get("clauses"), rule_id)

        compiled.append(
            CompiledRule(
                rule_id=rule_id,
                priority=int(entry.get("priority", spec.get("priority", 100))),
                condition=condition,
                then=then,
                source_text=str(spec.get("text", "")),
                actions=list(entry.get("actions") or []),
            )
        )

    if not compiled:
        raise RuleTranslationError("The model returned no compiled rules")

    # The model may drop a rule; note it rather than silently losing it.
    answered = {rule.rule_id for rule in compiled}
    for spec in ruleset_texts:
        rule_id = str(spec.get("id"))
        if rule_id not in answered:
            logger.warning("Rule %s was not compiled by the model", rule_id)

    return compiled


def _reason_code_from_text(text: str) -> str | None:
    """Pull the reason code out of a rule sentence."""
    lowered = text.lower()
    for label in ("account takeover", "sim swap", "velocity", "structuring"):
        if label in lowered:
            return label.replace(" ", "_").upper()
    return None

def _condition_from(clauses: Any, rule_id: str) -> Condition | None:
    """Rebuild the condition tree from the model's flat clause list.

    Consecutive clauses joined by "or" become one `any` node; the `or` groups
    and the `and` clauses around them become one `all` node. A single clause
    is the condition itself.
    """
    if not clauses:
        return None
    if not isinstance(clauses, list):
        raise RuleTranslationError(
            f"Rule {rule_id!r} has clauses that are not a list"
        )

    comparisons: list[Condition] = []
    for clause in clauses:
        comparisons.append(_comparison_from(clause, rule_id))

    if len(comparisons) == 1:
        return comparisons[0]

    groups: list[Condition] = []
    or_group: list[Condition] = []

    for comparison, clause in zip(comparisons, clauses):
        join = str((clause or {}).get("join") or "and").lower()
        if join == "or":
            or_group.append(comparison)
            continue
        if or_group:
            groups.append(AnyOf(children=tuple(or_group)))
            or_group = []
        groups.append(comparison)

    if or_group:
        groups.append(AnyOf(children=tuple(or_group)))

    if len(groups) == 1:
        return groups[0]
    return AllOf(children=tuple(groups))


def _comparison_from(clause: Any, rule_id: str) -> Condition:
    """Turn one clause into a comparison node."""
    if not isinstance(clause, dict):
        raise RuleTranslationError(
            f"Rule {rule_id!r} has a clause that is not an object"
        )

    left = str(clause.get("left") or "").strip()
    if left not in KEYWORD_BY_NAME:
        raise RuleTranslationError(
            f"Rule {rule_id!r} refers to the unknown keyword {left!r}"
        )

    op = str(clause.get("op") or "eq").strip()
    if op not in {
        "eq",
        "neq",
        "gt",
        "gte",
        "lt",
        "lte",
        "in",
        "contains_any",
        "is_missing",
        "is_present",
    }:
        raise RuleTranslationError(
            f"Rule {rule_id!r} uses the unknown operator {op!r}"
        )

    comparison = Comparison(left=left, op=op, right=clause.get("right"))
    if clause.get("negated"):
        return Not(child=comparison)
    return comparison