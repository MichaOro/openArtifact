"""The If and Switch nodes: compare values of the run context and choose the way on.

Everything is plain text. The sides of a comparison are the node's texts with their ``${node...}`` /
``${var...}`` / ``${now}`` references replaced (:meth:`RunView.render`). Secrets are never replaced here. There
is no scripting, no pattern matching and no loop.

**If** (card #450) takes a tree of typed conditions (``engine/conditions.py``) and leaves by ``pass`` or ``not_pass``;
a value that cannot be converted, a reference that cannot be read or a tree that is not valid is an error of the node
(outcome ``fail``, port ``fail``: the setting *If the node fails* decides whether the run stops or the error output is
followed). There is no Else and the old flat rows are not read.

**Switch** compares one value with its cases by the rules below; a reference that cannot be resolved sends the node to
*Else* with a reason that names it.

Comparison rules of the Switch (both sides are trimmed of white space first):

* ``equals`` / ``not equals``: numbers when both sides are numbers, text otherwise.
* ``contains``, ``starts with``, ``ends with`` (and ``not contains``): text.
* ``greater than``, ``less than``, ``greater or equal``, ``less or equal``: both sides must be numbers.
* ``is true`` / ``is false``: the left side must be ``true`` or ``false`` (JSON spelling).
* ``is empty`` / ``is not empty``: empty text, ``null``, ``[]`` or ``{}``.

A number is ``[+-]digits[.digits][e[+-]digits]``. A side that must be a number or a boolean and is not
sends the node to *Else*. Text is compared case-sensitively unless ``case_sensitive`` is off.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from decimal import Decimal
from typing import Any

from openartifact.engine import conditions
from openartifact.engine.context import ContextError, RunView
from openartifact.engine.results import NodeResult
from openartifact.graph.node_types import (
    SWITCH_CASES,
    UNARY_OPERATORS,
    Ports,
    switch_case_used,
)

SHOWN_CHARS = 200
_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


class UnevaluableError(ValueError):
    """A condition cannot be decided (the message is the reason shown in the step)."""


def _shown(text: str) -> str:
    return text if len(text) <= SHOWN_CHARS else f"{text[:SHOWN_CHARS]}…"


def _number(text: str) -> Decimal | None:
    if not _NUMBER.fullmatch(text):
        return None
    try:
        return Decimal(text)
    except ArithmeticError:
        return None


def _is_empty(text: str) -> bool:
    if text == "" or text[0] not in "n[{":
        return text == ""
    try:
        return json.loads(text) in (None, [], {})
    except ValueError:
        return False


def compare(left: str, operator: str, right: str, *, case_sensitive: bool = True) -> bool:
    """Whether ``left operator right`` holds; :class:`UnevaluableError` if the operands do not fit."""
    left, right = left.strip(), right.strip()
    if operator == "is empty":
        return _is_empty(left)
    if operator == "is not empty":
        return not _is_empty(left)
    if operator in ("is true", "is false"):
        if left not in ("true", "false"):
            raise UnevaluableError("the value is not true or false")
        return (left == "true") == (operator == "is true")
    a, b = _number(left), _number(right)
    if operator in ("greater than", "less than", "greater or equal", "less or equal"):
        if a is None or b is None:
            raise UnevaluableError("both sides must be numbers for " + operator)
        return {
            "greater than": a > b,
            "less than": a < b,
            "greater or equal": a >= b,
            "less or equal": a <= b,
        }[operator]
    if operator in ("equals", "not equals") and a is not None and b is not None:
        return (a == b) == (operator == "equals")
    if not case_sensitive:
        left, right = left.casefold(), right.casefold()
    match operator:
        case "equals":
            return left == right
        case "not equals":
            return left != right
        case "contains":
            return right in left
        case "not contains":
            return right not in left
        case "starts with":
            return left.startswith(right)
        case "ends with":
            return left.endswith(right)
    raise UnevaluableError(f"unknown operator '{operator[:40]}'")


#: The settings of the first If node (card #450 removed them): a node that still has one of them is refused.
OLD_IF_KEYS = frozenset(
    {"combine"} | {f"{name}_{n}" for name in ("left", "operator", "right") for n in range(1, 6)}
)
OLD_FORMAT = "old If format is no longer supported: set the conditions again"
_UNARY = {
    o.name for operators in conditions.operators_by_type().values() for o in operators if o.unary
}


def has_old_format(config: dict[str, Any] | None) -> bool:
    """Whether a node's stored settings are the five rows of the If node before card #450."""
    return any(config.get(key) is not None for key in OLD_IF_KEYS) if config else False


def _rendered(group: conditions.Group, view: RunView, path: str = "") -> conditions.Group:
    """The tree with the references of every ``left`` and ``right`` replaced; :class:`ContextError` names the path of the first that cannot be.

    A right side the operator ignores is not resolved (a reference in it may be one that cannot be read)."""
    items: list[conditions.Group | conditions.Condition] = []
    for index, item in enumerate(group.items):
        here = f"{path}.items[{index}]" if path else f"items[{index}]"
        if isinstance(item, conditions.Group):
            items.append(_rendered(item, view, here))
            continue
        try:
            left = view.render(item.left)
            right = "" if item.operator in _UNARY else view.render(item.right)
        except ContextError as problem:
            raise ContextError(f"{here}: {problem}") from problem
        items.append(replace(item, left=left, right=right))
    return conditions.Group(group.mode, tuple(items))


def _if_error(reason: str, data: dict[str, Any] | None = None) -> NodeResult:
    return NodeResult(
        "fail",
        reason=reason,
        error_kind="invalid_input",
        port=Ports.FAIL,
        data=data if data is not None else {"condition": None, "conditions": []},
    )


def evaluate_if(config: dict[str, Any], view: RunView) -> NodeResult:
    """The result of an If node: port *pass* or *not_pass*; an error of the node (outcome fail, port *fail*) when its conditions cannot be
    decided: a tree that is not valid, a reference that cannot be read or a value that does not fit its type.

    The type of a condition is the conversion of its texts (``engine/conditions.py``); numbers are read with the decimal separator frozen with the
    run (``view.decimal_separator``), strings with the node's ``case_sensitive``. The data holds ``condition`` and the evaluation of each condition.
    """
    if has_old_format(config):
        return _if_error(OLD_FORMAT)
    case_sensitive = config.get("case_sensitive", True) is not False
    raw = config.get("conditions")
    try:
        tree = conditions.parse_tree(raw)
    except conditions.ConditionTreeError as problem:
        return _if_error(f"Conditions: {problem}")
    try:
        tree = _rendered(tree, view)
    except ContextError as problem:
        return _if_error(f"Condition {problem}")
    outcome = conditions.evaluate_tree(
        tree, decimal_separator=view.decimal_separator, case_sensitive=case_sensitive
    )
    if outcome.passed is None:
        return _if_error(f"Condition {outcome.error}", outcome.to_data())
    port = Ports.PASS if outcome.passed else Ports.NOT_PASS
    return NodeResult("pass", output=port, port=port, data=outcome.to_data())


def evaluate_switch(config: dict[str, Any], view: RunView) -> NodeResult:
    """The result of a Switch node: the first case whose condition holds, *else* (pass) when none does,
    *else* (fail) when the value or a case cannot be resolved or compared.

    Each case compares the node's value with its own operator (``case_operator_N``, ``equals`` when not set:
    Switches of before ADR-039 behave as they did). An unused case (no value, an operator that needs one)
    is skipped.
    """
    case_sensitive = config.get("case_sensitive", True) is not False
    cases: list[dict[str, Any]] = []

    def stop(reason: str, value: str | None) -> NodeResult:
        return NodeResult(
            "fail",
            output=Ports.ELSE,
            reason=reason,
            error_kind="invalid_input",
            port=Ports.ELSE,
            data={"value": value, "matched": None, "cases": cases},
        )

    try:
        value = view.render(str(config.get("value") or ""))
    except ContextError as problem:
        return stop(str(problem), None)
    matched: str | None = None
    for n in range(1, SWITCH_CASES + 1):
        port = Ports.case(n)
        if not switch_case_used(config, port):
            continue
        operator = str(config.get(f"case_operator_{n}") or "equals")
        row: dict[str, Any] = {"case": port, "operator": operator, "right": "", "result": None}
        cases.append(row)
        try:
            right = "" if operator in UNARY_OPERATORS else view.render(str(config.get(port) or ""))
            row["right"] = _shown(right)
            row["result"] = compare(value, operator, right, case_sensitive=case_sensitive)
        except (ContextError, UnevaluableError) as problem:
            return stop(f"Case {n}: {problem}", _shown(value))
        if row["result"]:
            matched = port
            break
    port = matched or Ports.ELSE
    return NodeResult(
        "pass",
        output=port,
        port=port,
        data={"value": _shown(value), "matched": matched, "cases": cases},
    )
