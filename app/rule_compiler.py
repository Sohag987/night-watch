"""Rule compiler interface hook (expanded with Gemini + English parser in Step 4)."""

from __future__ import annotations

import copy
from typing import Any

VALID_DECISIONS: frozenset[str] = frozenset({"APPROVE", "HOLD", "DECLINE"})


class CompilationError(Exception):
    """Raised when a ruleset cannot be compiled into a valid AST ruleset."""


def _is_valid_precompiled_rule(rule: Any) -> bool:
    if type(rule) is not dict:
        return False
    if not (
        type(rule.get("id")) is str
        and type(rule.get("priority")) is int
        and type(rule.get("enabled")) is bool
        and type(rule.get("when")) is dict
        and type(rule.get("then")) is dict
        and type(rule.get("stop")) is bool
    ):
        return False
    then_block = rule["then"]
    if then_block.get("decision") not in VALID_DECISIONS:
        return False
    if type(then_block.get("reason")) is not str or not then_block["reason"]:
        return False
    return True


async def compile_ruleset(ruleset: dict[str, Any]) -> dict[str, Any]:
    """Compile or normalize a ruleset dict into the canonical AST ruleset structure."""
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

    compiled_rules: list[dict[str, Any]] = []
    for raw_rule in raw_rules:
        if not _is_valid_precompiled_rule(raw_rule):
            raise CompilationError("Rule text compiler not yet wired")
        rule_copy = copy.deepcopy(raw_rule)
        rule_copy["then"]["freeze"] = bool(rule_copy["then"].get("freeze", False))
        compiled_rules.append(rule_copy)

    return {
        "version": ruleset.get("version", ""),
        "default": {
            "decision": default_block["decision"],
            "reason": default_block["reason"],
        },
        "rules": compiled_rules,
    }
