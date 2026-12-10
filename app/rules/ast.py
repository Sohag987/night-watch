"""The compiled rule AST: condition / then / stop dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Condition:
    """Base class for every node that can appear in a condition."""

    kind: str = field(default="condition", init=False)


@dataclass(frozen=True)
class Comparison(Condition):
    """`left <op> right`, where left is a keyword reference."""

    left: str
    op: str
    right: Any = None

    @property
    def kind(self) -> str:
        """The node kind."""
        return "comparison"


@dataclass(frozen=True)
class AllOf(Condition):
    """Every child condition must hold."""

    children: tuple[Condition, ...] = field(default_factory=tuple)

    @property
    def kind(self) -> str:
        """The node kind."""
        return "all"


@dataclass(frozen=True)
class AnyOf(Condition):
    """At least one child condition must hold."""

    children: tuple[Condition, ...] = field(default_factory=tuple)

    @property
    def kind(self) -> str:
        """The node kind."""
        return "any"


@dataclass(frozen=True)
class Not(Condition):
    """The child condition must not hold."""

    child: Condition | None = None

    @property
    def kind(self) -> str:
        """The node kind."""
        return "not"


@dataclass(frozen=True)
class Then:
    """What to do when the condition holds."""

    action: str
    reason_code: str | None = None
    stop: bool = True


@dataclass(frozen=True)
class CompiledRule:
    """A rule sentence turned into an executable form."""

    rule_id: str
    priority: int
    condition: Condition | None
    then: Then
    source_text: str = ""
    #: Side effects the rule asks for, such as `FREEZE_ACCOUNT`.
    actions: tuple[str, ...] = ()

    def describe(self) -> str:
        """A short human-readable rendering, used in explanations."""
        if self.condition is None:
            return f"{self.rule_id}: always {self.then.action}"
        return f"{self.rule_id}: if {describe_condition(self.condition)} -> {self.then.action}"


def describe_condition(condition: Condition | None) -> str:
    """Render a condition tree back to readable English."""
    if condition is None:
        return "always"
    if isinstance(condition, Comparison):
        return f"{condition.left} {condition.op} {condition.right!r}"
    if isinstance(condition, AllOf):
        return "all(" + " and ".join(describe_condition(c) for c in condition.children) + ")"
    if isinstance(condition, AnyOf):
        return "any(" + " or ".join(describe_condition(c) for c in condition.children) + ")"
    if isinstance(condition, Not):
        return "not(" + describe_condition(condition.child) + ")"
    return condition.kind
