"""The rules of a Switch node (ADR-167): what its setting ``rules`` holds, how a rule is told from another, and what the fallback may be.

A rule is ``{"id", "name", "conditions"}``: ``conditions`` is the tree of the If node (``engine/conditions.py``), ``name`` an optional text for the
output of the rule, ``id`` a short stable text (``r1``, ``r2``) that the server gives. The output of a rule is the port of its place in the list
(``case_1`` to ``case_20``); the id is what lets the connections follow a rule when the list is reordered or a rule is removed (:func:`moved_ports`).

Everything here is a function of plain values: no run, no database, no node. The decision that uses it is ``engine/branching.py``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from openartifact.engine import conditions

#: Rules of one Switch (the ports ``case_1`` to ``case_20``).
MAX_RULES = 20
MAX_NAME_LENGTH = 80
#: What a Switch does when no rule holds: leave by nothing (the action ends there; the default), leave by ``else``, or leave by the output of a rule.
FALLBACKS = ("none", "else", "rule")
DEFAULT_FALLBACK = "none"
#: The port of the node when it leaves by nothing (no connection can start there).
NONE_PORT = "none"
CASE_PREFIX = "case_"
ELSE_PORT = "else"
_ID = re.compile(r"r([1-9][0-9]{0,3})")
_RULE_KEYS = {"id", "name", "conditions"}

#: The settings of the first Switch (six cases, one value): a node that still has one of them is refused (ADR-167).
OLD_KEYS = frozenset(
    {"value"} | {f"case_{n}" for n in range(1, 7)} | {f"case_operator_{n}" for n in range(1, 7)}
)
OLD_FORMAT = "Old Switch format is no longer supported: set the rules again"
NO_RULES = "The Switch has no rule"


class RulesError(ValueError):
    """The rules are not valid; the message says which rule and why."""


@dataclass(frozen=True)
class Rule:
    """A rule read from its stored form: ``port`` is the output of its place in the list."""

    id: str
    name: str
    position: int
    conditions: conditions.Group

    @property
    def port(self) -> str:
        return port_of(self.position)

    @property
    def label(self) -> str:
        """How a message names the rule: ``Rule 2`` or ``Rule 2 (Gold)``."""
        return f"Rule {self.position}" + (f" ({self.name})" if self.name else "")


def port_of(position: int) -> str:
    """The output of the rule at this place (counted from 1)."""
    return f"{CASE_PREFIX}{position}"


def position_of(port: str) -> int | None:
    """The place of the rule that owns an output (``case_3``: 3); ``None`` for a port that is no rule's."""
    number = port.removeprefix(CASE_PREFIX)
    return int(number) if port.startswith(CASE_PREFIX) and number.isdigit() else None


def default_rules() -> list[dict[str, Any]]:
    """The rules of a Switch that has none stored: one rule with one empty string condition (the default of the setting)."""
    return [
        {
            "id": "r1",
            "name": "",
            "conditions": {
                "type": "group",
                "mode": "all",
                "items": [
                    {
                        "type": "condition",
                        "value_type": "string",
                        "operator": "equals",
                        "left": "",
                        "right": "",
                    }
                ],
            },
        }
    ]


def has_old_format(config: dict[str, Any] | None) -> bool:
    """Whether a node's stored settings are those of the Switch before the rules (``value``, ``case_N``, ``case_operator_N``)."""
    return any(config.get(key) is not None for key in OLD_KEYS) if config else False


def stored_rules(config: dict[str, Any] | None) -> Any:
    """The rules a node has: what is stored, else the default (a node that was never given rules has the one of the setting)."""
    value = (config or {}).get("rules")
    return default_rules() if value is None else value


def rule_count(config: dict[str, Any] | None) -> int:
    """How many outputs of rules the node has (a value that is no list has none)."""
    rules = stored_rules(config)
    return len(rules) if isinstance(rules, list) else 0


def check_shape(raw: Any) -> None:
    """Raise :class:`RulesError` unless ``raw`` is a list of one to :data:`MAX_RULES` rules of the right shape; the trees are judged by
    :func:`read_rules`."""
    if not isinstance(raw, list):
        raise RulesError("must be a list of rules")
    if not raw:
        raise RulesError("needs at least one rule")
    if len(raw) > MAX_RULES:
        raise RulesError(f"holds at most {MAX_RULES} rules")
    seen: dict[str, int] = {}
    for number, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise RulesError(f"Rule {number}: must be an object")
        for key in item:
            if key not in _RULE_KEYS:
                raise RulesError(f"Rule {number}: unknown key '{str(key)[:40]}'")
        if "conditions" not in item:
            raise RulesError(f"Rule {number}: has no conditions")
        name = item.get("name", "")
        if not isinstance(name, str):
            raise RulesError(f"Rule {number}: the name must be text")
        if len(name) > MAX_NAME_LENGTH:
            raise RulesError(f"Rule {number}: the name is longer than {MAX_NAME_LENGTH} characters")
        if "\n" in name or "\r" in name:
            raise RulesError(f"Rule {number}: the name is a single line")
        if "\x00" in name:
            raise RulesError(f"Rule {number}: the name must not contain NUL characters")
        if "id" in item:
            given = item["id"]
            if not isinstance(given, str) or not _ID.fullmatch(given):
                raise RulesError(
                    f"Rule {number}: the id '{str(given)[:40]}' is not an id of a rule"
                )
            if given in seen:
                raise RulesError(
                    f"Rule {number}: the id '{given}' is used by rule {seen[given]} as well"
                )
            seen[given] = number


def read_rules(raw: Any) -> list[Rule]:
    """The rules of a stored value, each tree read by the module of the conditions; :class:`RulesError` names the rule and the place in it."""
    check_shape(raw)
    found: list[Rule] = []
    for number, item in enumerate(raw, start=1):
        try:
            tree = conditions.parse_tree(item["conditions"])
        except conditions.ConditionTreeError as problem:
            raise RulesError(f"Rule {number}: {problem}") from problem
        found.append(Rule(str(item.get("id") or ""), str(item.get("name") or ""), number, tree))
    return found


def assign_ids(old: Any, new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``new`` with an id for each rule that has none: the next number above every id of ``old`` and of ``new``, so the id of a rule that was removed
    is not given to a rule that is added. The rules that have one are kept as they are."""
    taken = {
        str(r["id"])
        for r in (*(old if isinstance(old, list) else ()), *new)
        if isinstance(r, dict) and isinstance(r.get("id"), str)
    }
    numbers = [int(m.group(1)) for i in taken if (m := _ID.fullmatch(i))]
    start = max(numbers, default=0) + 1
    result: list[dict[str, Any]] = []
    for item in new:
        if item.get("id"):
            result.append(item)
            continue
        # above every id there is; past the last number (a thousand rules were added and removed) the smallest one that is free
        number = next(n for n in (*range(start, 10000), *range(1, start)) if f"r{n}" not in taken)
        taken.add(f"r{number}")
        result.append({"id": f"r{number}", **item})
        start = number + 1
    return result


def moved_ports(old: Any, new: Any) -> dict[str, str | None]:
    """Where the output of each rule goes when the list changes from ``old`` to ``new``: ``{old port: new port}``, ``None`` for a rule that is gone;
    a rule that stays where it is is not named. Nothing is moved when the node had no stored rules (its connections stay where they are)."""
    if not isinstance(old, list) or not isinstance(new, list):
        return {}
    places = {
        str(r["id"]): n
        for n, r in enumerate(new, start=1)
        if isinstance(r, dict) and isinstance(r.get("id"), str)
    }
    moved: dict[str, str | None] = {}
    for number, item in enumerate(old, start=1):
        identifier = item.get("id") if isinstance(item, dict) else None
        target = places.get(identifier) if isinstance(identifier, str) else None
        if target == number:
            continue
        moved[port_of(number)] = None if target is None else port_of(target)
    return moved


def fallback_error(config: dict[str, Any] | None) -> str | None:
    """Why the fallback of a node cannot be followed (``None``: it can): a value that is none of :data:`FALLBACKS`, or a rule it names that is not there."""
    config = config or {}
    fallback = config.get("fallback")
    if fallback is None or fallback in ("else", "none"):
        return None
    if fallback != "rule":
        return "The fallback must be else, none or rule"
    named = config.get("fallback_rule")
    if not named:
        return "The fallback is the output of a rule: choose which"
    rules = stored_rules(config)
    ids = {r.get("id") for r in rules if isinstance(r, dict)} if isinstance(rules, list) else set()
    if named not in ids:
        return f"The fallback is the output of rule '{str(named)[:40]}', which is not there"
    return None
