"""Operators used by the rule language."""

from __future__ import annotations

from typing import Any, Callable

MISSING = object()


def _as_number(value: Any) -> float | None:
    """Best-effort numeric coercion; None when the value is not numeric."""
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", "").strip())
        except ValueError:
            return None
    return None


def op_eq(left: Any, right: Any) -> bool:
    if left is MISSING:
        return False
    left_num, right_num = _as_number(left), _as_number(right)
    if left_num is not None and right_num is not None:
        return left_num == right_num
    return left == right


def op_neq(left: Any, right: Any) -> bool:
    if left is MISSING:
        return True
    return not op_eq(left, right)


def op_gt(left: Any, right: Any) -> bool:
    left_num, right_num = _as_number(left), _as_number(right)
    if left_num is None or right_num is None:
        return False
    return left_num > right_num


def op_gte(left: Any, right: Any) -> bool:
    left_num, right_num = _as_number(left), _as_number(right)
    if left_num is None or right_num is None:
        return False
    return left_num >= right_num


def op_lt(left: Any, right: Any) -> bool:
    left_num, right_num = _as_number(left), _as_number(right)
    if left_num is None or right_num is None:
        return False
    return left_num < right_num


def op_lte(left: Any, right: Any) -> bool:
    left_num, right_num = _as_number(left), _as_number(right)
    if left_num is None or right_num is None:
        return False
    return left_num <= right_num


def op_in(left: Any, right: Any) -> bool:
    if left is MISSING:
        return False
    if isinstance(right, (list, tuple, set)):
        return any(op_eq(left, item) for item in right)
    return False


def op_contains_any(left: Any, right: Any) -> bool:
    if left is MISSING:
        return False
    if isinstance(left, str) and isinstance(right, (list, tuple, set)):
        return any(str(item) in left for item in right)
    if isinstance(left, (list, tuple, set)) and isinstance(right, (list, tuple, set)):
        return any(item in left for item in right)
    return False


def op_is_missing(left: Any, right: Any = None) -> bool:
    return left is MISSING or left is None


def op_is_present(left: Any, right: Any = None) -> bool:
    return not op_is_missing(left)


def op_starts_with(left: Any, right: Any) -> bool:
    if left is MISSING or not isinstance(left, str):
        return False
    return left.lower().startswith(str(right).lower())


def op_ends_with(left: Any, right: Any) -> bool:
    if left is MISSING or not isinstance(left, str):
        return False
    return left.lower().endswith(str(right).lower())


def op_contains(left: Any, right: Any) -> bool:
    if left is MISSING or not isinstance(left, str):
        return False
    return str(right).lower() in left.lower()


OPERATORS: dict[str, Callable[..., bool]] = {
    "eq": op_eq,
    "neq": op_neq,
    "gt": op_gt,
    "gte": op_gte,
    "lt": op_lt,
    "lte": op_lte,
    "in": op_in,
    "contains_any": op_contains_any,
    "is_missing": op_is_missing,
    "is_present": op_is_present,
    "starts_with": op_starts_with,
    "ends_with": op_ends_with,
    "contains": op_contains,
}

#: Natural-language operator phrases mapped to operator names.
OPERATOR_PHRASES: dict[str, str] = {
    "is greater than": "gt",
    "is more than": "gt",
    "exceeds": "gt",
    "above": "gt",
    "greater than": "gt",
    "at least": "gte",
    "is at least": "gte",
    "or more": "gte",
    "is less than": "lt",
    "below": "lt",
    "under": "lt",
    "fewer than": "lt",
    "less than": "lt",
    "at most": "lte",
    "or less": "lte",
    "equals": "eq",
    "is exactly": "eq",
    "equal to": "eq",
    "is": "eq",
    "does not equal": "neq",
    "is not": "neq",
    "not equal to": "neq",
    "is in": "in",
    "in the list": "in",
    "contains any of": "contains_any",
    "contains": "contains",
    "starts with": "starts_with",
    "ends with": "ends_with",
    "is missing": "is_missing",
    "is not present": "is_missing",
    "is present": "is_present",
}


def resolve_operator(phrase: str) -> str | None:
    """Map an operator phrase to its operator name, longest match first."""
    needle = " ".join(phrase.lower().split())
    best: str | None = None
    best_len = 0
    for candidate, name in OPERATOR_PHRASES.items():
        if candidate in needle and len(candidate) > best_len:
            best = name
            best_len = len(candidate)
    return best
