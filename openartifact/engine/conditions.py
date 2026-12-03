"""The comparison module: typed conditions in a tree of groups (card #449, amends ADR-034).

A *condition tree* is a group ``{"type": "group", "mode": "all" | "any", "items": [...]}`` whose items are
groups or conditions ``{"type": "condition", "value_type": "string" | "number" | "boolean" | "datetime",
"operator": ..., "left": ..., "right": ...}``. The module works on texts that are already resolved: it renders
no references and does no network, file or database access. Everything is a pure function of its arguments.

The type of a condition *is* the conversion of its texts: ``"5"`` is a number under ``number``. A text that
cannot be converted is an error (:class:`ValueConversionError`, per condition in the result), never a quiet
``false``. Both sides are trimmed first.

* **string**: equals, not equals, contains, not contains, starts with, ends with, is empty (empty after
  trimming), is not empty. ``case_sensitive`` (a parameter of the call) applies to strings only.
* **number**: =, !=, >, <, >=, <=, is empty, is not empty. Compared as :class:`~decimal.Decimal`:
  ``[+-]digits[<sep>digits][e[+-]digits]``. ``decimal_separator`` (a parameter) is ``.`` or ``,``; the other
  character anywhere in a number is an error (there is no thousands separator).
* **boolean**: is true, is false (only ``true`` / ``false``, any case), is empty, is not empty.
* **datetime**: is equal to, is before, is after, is before or equal, is after or equal, is empty, is not
  empty. ISO 8601 as written: ``YYYY-MM-DD`` (counts as 00:00:00), or with time after ``T`` or a space
  (``hh:mm``, ``hh:mm:ss``, fraction of up to nine digits). A trailing ``Z`` or ``+hh:mm`` is checked but **not
  converted**: the wall clock counts. A whole number is an epoch in **seconds**, read as a UTC wall clock;
  milliseconds are an error with a hint.

Limits (a protection, reported clearly): depth :data:`MAX_DEPTH`, :data:`MAX_CONDITIONS` conditions,
:data:`MAX_VALUE_LENGTH` characters per text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

MAX_DEPTH = 10
MAX_CONDITIONS = 200
MAX_VALUE_LENGTH = 500
SHOWN_CHARS = 200

_EPOCH_MILLISECONDS = 10**11
_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_DATETIME = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})"
    r"(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,9}))?)?(Z|[+-]\d{2}:\d{2})?)?"
)
_EPOCH = re.compile(r"-?\d+")
_GROUP_KEYS = {"type", "mode", "items"}
_CONDITION_KEYS = {"type", "value_type", "operator", "left", "right"}


class ConditionTreeError(ValueError):
    """The tree is malformed or beyond a limit; ``path`` names the item (``items[2].items[0]``)."""

    def __init__(self, path: str, message: str) -> None:
        super().__init__(f"{path or 'tree'}: {message}")
        self.path = path
        self.reason = message


class ValueConversionError(ValueError):
    """A text cannot be converted to the type of its condition (the message is the reason)."""


@dataclass(frozen=True)
class Operator:
    """An operator of a type: ``name`` is stored, ``label`` is shown, ``unary`` means no right side."""

    name: str
    label: str
    unary: bool = False


_EMPTY = (Operator("is empty", "is empty", True), Operator("is not empty", "is not empty", True))
_OPERATORS: dict[str, tuple[Operator, ...]] = {
    "string": (
        Operator("equals", "equals"),
        Operator("not equals", "not equals"),
        Operator("contains", "contains"),
        Operator("not contains", "not contains"),
        Operator("starts with", "starts with"),
        Operator("ends with", "ends with"),
        *_EMPTY,
    ),
    "number": (
        Operator("=", "="),
        Operator("!=", "≠"),
        Operator(">", ">"),
        Operator("<", "<"),
        Operator(">=", "≥"),
        Operator("<=", "≤"),
        *_EMPTY,
    ),
    "boolean": (
        Operator("is true", "is true", True),
        Operator("is false", "is false", True),
        *_EMPTY,
    ),
    "datetime": (
        Operator("is equal to", "is equal to"),
        Operator("is before", "is before"),
        Operator("is after", "is after"),
        Operator("is before or equal", "is before or equal"),
        Operator("is after or equal", "is after or equal"),
        *_EMPTY,
    ),
}
VALUE_TYPES = tuple(_OPERATORS)


def operators_by_type() -> dict[str, tuple[Operator, ...]]:
    """The operators of every type, in display order (the source for the editor and the handbook)."""
    return dict(_OPERATORS)


@dataclass(frozen=True)
class Condition:
    value_type: str
    operator: str
    left: str
    right: str


@dataclass(frozen=True)
class Group:
    mode: Literal["all", "any"]
    items: tuple[Group | Condition, ...]


@dataclass(frozen=True)
class ConditionResult:
    """One condition of a run: shortened trimmed texts, the result (``None`` on an error) and the error."""

    path: str
    value_type: str
    operator: str
    left: str
    right: str
    result: bool | None
    error: str | None


@dataclass(frozen=True)
class TreeResult:
    """``passed`` is ``None`` when any condition could not be evaluated (then ``error`` names the first)."""

    passed: bool | None
    conditions: tuple[ConditionResult, ...]

    @property
    def error(self) -> str | None:
        for item in self.conditions:
            if item.error is not None:
                return f"{item.path}: {item.error}"
        return None

    def to_data(self) -> dict[str, Any]:
        """The data of the step: the overall result and the evaluation of each condition."""
        return {
            "condition": self.passed,
            "conditions": [
                {
                    "path": c.path,
                    "type": c.value_type,
                    "operator": c.operator,
                    "left": c.left,
                    "right": c.right,
                    "result": c.result,
                    "error": c.error,
                }
                for c in self.conditions
            ],
        }


# --- parsing ---------------------------------------------------------------------------------------------------


def _child(path: str, index: int) -> str:
    return f"{path}.items[{index}]" if path else f"items[{index}]"


def parse_tree(raw: Any) -> Group:
    """The checked tree of a raw (JSON) value; :class:`ConditionTreeError` names the path of the first problem."""
    if isinstance(raw, dict) and raw.get("type") == "condition":
        raise ConditionTreeError("", "the top level must be a group")
    counter = [0]
    node = _parse_node(raw, "", 1, counter)
    assert isinstance(node, Group)
    return node


def _parse_node(raw: Any, path: str, depth: int, counter: list[int]) -> Group | Condition:
    if not isinstance(raw, dict):
        raise ConditionTreeError(path, f"expected an object, got {type(raw).__name__}")
    kind = raw.get("type")
    if kind == "group":
        return _parse_group(raw, path, depth, counter)
    if kind == "condition":
        return _parse_condition(raw, path, counter)
    raise ConditionTreeError(path, "'type' must be 'group' or 'condition'")


def _parse_group(raw: dict[str, Any], path: str, depth: int, counter: list[int]) -> Group:
    if depth > MAX_DEPTH:
        raise ConditionTreeError(path, f"groups are nested too deep (more than {MAX_DEPTH} levels)")
    for key in raw:
        if key not in _GROUP_KEYS:
            raise ConditionTreeError(path, f"unknown key '{str(key)[:40]}'")
    mode = raw.get("mode")
    if mode not in ("all", "any"):
        raise ConditionTreeError(path, f"'mode' must be 'all' or 'any', got '{str(mode)[:40]}'")
    items = raw.get("items")
    if not isinstance(items, list):
        raise ConditionTreeError(path, "'items' must be a list")
    if not items:
        raise ConditionTreeError(path, "the group has no condition")
    parsed = tuple(
        _parse_node(item, _child(path, i), depth + 1, counter) for i, item in enumerate(items)
    )
    return Group(mode, parsed)


def _text(raw: dict[str, Any], key: str, path: str) -> str:
    value = raw.get(key, "")
    if not isinstance(value, str):
        raise ConditionTreeError(path, f"'{key}' must be text, got {type(value).__name__}")
    if len(value) > MAX_VALUE_LENGTH:
        raise ConditionTreeError(
            path, f"'{key}' is longer than {MAX_VALUE_LENGTH} characters ({len(value)})"
        )
    return value


def _parse_condition(raw: dict[str, Any], path: str, counter: list[int]) -> Condition:
    counter[0] += 1
    if counter[0] > MAX_CONDITIONS:
        raise ConditionTreeError(path, f"more than {MAX_CONDITIONS} conditions")
    for key in raw:
        if key not in _CONDITION_KEYS:
            raise ConditionTreeError(path, f"unknown key '{str(key)[:40]}'")
    value_type = raw.get("value_type")
    if not isinstance(value_type, str) or value_type not in _OPERATORS:
        raise ConditionTreeError(
            path,
            f"'value_type' must be one of {', '.join(VALUE_TYPES)}, got '{str(value_type)[:40]}'",
        )
    operator = raw.get("operator")
    if operator is None:
        raise ConditionTreeError(path, "'operator' is missing")
    allowed = [o.name for o in _OPERATORS[value_type]]
    if not isinstance(operator, str) or operator not in allowed:
        raise ConditionTreeError(
            path,
            f"operator '{str(operator)[:40]}' does not belong to type '{value_type}'; allowed: {', '.join(allowed)}",
        )
    return Condition(value_type, operator, _text(raw, "left", path), _text(raw, "right", path))


def texts_of(raw: Any) -> list[tuple[str, str]]:
    """``(path, text)`` of every ``left`` and ``right`` of a raw tree, however malformed it is (the parts that are no tree are skipped).

    For the checks that look at the texts of a node without judging the tree: the references in them, a secret in one.
    """
    found: list[tuple[str, str]] = []

    def walk(item: Any, path: str) -> None:
        if not isinstance(item, dict):
            return
        if item.get("type") == "condition":
            for key in ("left", "right"):
                if isinstance(item.get(key), str):
                    found.append((path, item[key]))
        elif isinstance(item.get("items"), list):
            for index, child in enumerate(item["items"]):
                walk(child, _child(path, index))

    walk(raw, "")
    return found


# --- converting the texts --------------------------------------------------------------------------------------


def _shown(text: str) -> str:
    return text if len(text) <= SHOWN_CHARS else f"{text[:SHOWN_CHARS]}…"


def _number(text: str, side: str, separator: str) -> Decimal:
    if not text:
        raise ValueConversionError(f"{side} value is empty (an empty value is not a number)")
    other = "," if separator == "." else "."
    if other in text:
        raise ValueConversionError(
            f"{side} value '{_shown(text)}' contains '{other}'; the decimal separator is '{separator}'"
        )
    candidate = text.replace(",", ".")
    if not _NUMBER.fullmatch(candidate):
        raise ValueConversionError(f"{side} value '{_shown(text)}' is not a number")
    try:
        return Decimal(candidate)
    except ArithmeticError:
        raise ValueConversionError(f"{side} value '{_shown(text)}' is not a number") from None


def _datetime(text: str, side: str) -> tuple[datetime, int]:
    """The wall clock as written (a zone is checked and dropped) and the nanoseconds of the fraction."""
    if not text:
        raise ValueConversionError(f"{side} value is empty (an empty value is not a date or time)")
    shown = _shown(text)
    if _EPOCH.fullmatch(text):
        seconds = int(text)
        if abs(seconds) >= _EPOCH_MILLISECONDS:
            raise ValueConversionError(
                f"{side} value '{shown}' looks like milliseconds; only seconds are read"
            )
        try:
            return datetime(1970, 1, 1) + timedelta(seconds=seconds), 0
        except OverflowError:
            raise ValueConversionError(
                f"{side} value '{shown}' is outside the range of dates"
            ) from None
    found = _DATETIME.fullmatch(text)
    if found is None:
        raise ValueConversionError(f"{side} value '{shown}' is not a date or time")
    year, month, day, hour, minute, second, fraction, zone = found.groups()
    try:
        date(int(year), int(month), int(day))
    except ValueError:
        raise ValueConversionError(f"{side} value '{shown}' is not a valid date") from None
    h, m, s = int(hour or 0), int(minute or 0), int(second or 0)
    if h > 23 or m > 59 or s > 59:
        raise ValueConversionError(f"{side} value '{shown}' is not a valid time")
    if zone and zone != "Z" and (int(zone[1:3]) > 23 or int(zone[4:6]) > 59):
        raise ValueConversionError(f"{side} value '{shown}' is not a valid time zone")
    nanos = int((fraction or "0").ljust(9, "0"))
    return datetime(int(year), int(month), int(day), h, m, s), nanos


def _boolean(text: str) -> bool:
    lowered = text.lower()
    if lowered not in ("true", "false"):
        raise ValueConversionError(f"'{_shown(text)}' is not true or false")
    return lowered == "true"


# --- evaluating ------------------------------------------------------------------------------------------------


def _check_separator(decimal_separator: str) -> None:
    if decimal_separator not in (".", ","):
        raise ValueError("decimal_separator must be '.' or ','")


def _is_unary(condition: Condition) -> bool:
    return any(o.unary for o in _OPERATORS[condition.value_type] if o.name == condition.operator)


def evaluate_condition(
    condition: Condition, *, decimal_separator: str = ".", case_sensitive: bool = True
) -> bool:
    """Whether the condition holds; :class:`ValueConversionError` when a text does not fit the type."""
    _check_separator(decimal_separator)
    left, right = condition.left.strip(), condition.right.strip()
    operator = condition.operator
    if operator == "is empty":
        return left == ""
    if operator == "is not empty":
        return left != ""
    match condition.value_type:
        case "boolean":
            return _boolean(left) == (operator == "is true")
        case "number":
            a, b = (
                _number(left, "left", decimal_separator),
                _number(right, "right", decimal_separator),
            )
            return {"=": a == b, "!=": a != b, ">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[
                operator
            ]
        case "datetime":
            x, y = _datetime(left, "left"), _datetime(right, "right")
            return {
                "is equal to": x == y,
                "is before": x < y,
                "is after": x > y,
                "is before or equal": x <= y,
                "is after or equal": x >= y,
            }[operator]
    if not case_sensitive:
        left, right = left.casefold(), right.casefold()
    return {
        "equals": left == right,
        "not equals": left != right,
        "contains": right in left,
        "not contains": right not in left,
        "starts with": left.startswith(right),
        "ends with": left.endswith(right),
    }[operator]


def evaluate_tree(
    tree: Group, *, decimal_separator: str = ".", case_sensitive: bool = True
) -> TreeResult:
    """Evaluate every condition (no short circuit, so the trace is complete) and combine them by the groups.

    A condition that cannot be evaluated has ``result`` ``None``; then the groups above it and ``passed`` are
    ``None`` as well: an undecidable condition is not a ``false``.
    """
    _check_separator(decimal_separator)
    results: list[ConditionResult] = []

    def walk(group: Group, path: str) -> bool | None:
        outcomes: list[bool | None] = []
        for index, item in enumerate(group.items):
            here = _child(path, index)
            if isinstance(item, Group):
                outcomes.append(walk(item, here))
                continue
            error: str | None = None
            outcome: bool | None = None
            try:
                outcome = evaluate_condition(
                    item, decimal_separator=decimal_separator, case_sensitive=case_sensitive
                )
            except ValueConversionError as problem:
                error = str(problem)
            unary = _is_unary(item)
            results.append(
                ConditionResult(
                    here,
                    item.value_type,
                    item.operator,
                    _shown(item.left.strip()),
                    "" if unary else _shown(item.right.strip()),
                    outcome,
                    error,
                )
            )
            outcomes.append(outcome)
        if any(o is None for o in outcomes):
            return None
        return all(outcomes) if group.mode == "all" else any(outcomes)

    passed = walk(tree, "")
    return TreeResult(passed, tuple(results))
