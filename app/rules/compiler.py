"""Compile a ruleset into an ordered list of compiled rules."""

from __future__ import annotations

from app.errors import RuleTranslationError
from app.rules.ast import CompiledRule
from app.rules.translator import translate_rule


def compile_ruleset(ruleset) -> list[CompiledRule]:
    """Compile every enabled rule in `ruleset`, sorted by priority.

    `ruleset` may be a `RulesetConfig` or a plain list of rule specs.
    """
    specs = _rule_specs(ruleset)
    compiled: list[CompiledRule] = []
    for spec in specs:
        if not getattr(spec, "enabled", True):
            continue
        try:
            compiled.append(
                translate_rule(
                    rule_id=spec.id,
                    text=spec.when,
                    priority=spec.priority,
                    then_action=getattr(spec, "then", "HOLD") or "HOLD",
                )
            )
        except RuleTranslationError as exc:
            raise RuleTranslationError(
                f"Rule {spec.id!r} could not be compiled: {exc.message}"
            ) from exc
    return sorted(compiled, key=lambda rule: (rule.priority, rule.rule_id))


def _rule_specs(ruleset) -> list:
    """Normalise the input into a list of rule specs."""
    if hasattr(ruleset, "rules"):
        return list(ruleset.rules)
    return list(ruleset)
