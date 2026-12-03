"""The condition that made a guard fire, in plain words (ADR-110): the text of the question of a handover names what holds and the limit it
holds against ("Rounds of the scope is 10 (limit: at least 10)"). One function reads the condition tree generically (the format of
``rules/tree.py``, the labels of the ``guard`` schema of ``rules/catalog.py``), so every field the catalog has is described the same way and a
new field needs no text of its own. The words are English like every other note of a run (a run has no language of its own)."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from openartifact.rules import tree
from openartifact.rules.catalog import GUARD, FieldSpec

#: How many conditions the text names; the rest is "and N more".
MAX_NAMED = 3

#: The limit of an operator in words (the number or the choices follow).
_LIMIT = {
    "at_least": "at least",
    "below": "below",
    "equals": "exactly",
    "is": "is",
    "is_not": "is not",
    "contains": "contains",
    "older_than": "more than",
    "beyond": "at least",
}


def span(seconds: float) -> str:
    """A time in a few words ("14 min", "30 s")."""
    return f"{round(seconds / 60)} min" if seconds >= 120 else f"{int(seconds)} s"


def _value(spec: FieldSpec | None, value: Any) -> str:
    """A value of a condition (or a fact) as the field's kind shows it."""
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return str(value)
    if spec is not None and spec.kind == "duration":
        return span(value)
    return str(int(value)) if float(value).is_integer() else str(value)


def _label(spec: FieldSpec | None, key: str, lanes: Mapping[str, str]) -> str:
    """The name of a field: the catalog's label; a field that stands for many (``lane.ID``, ``var.NAME``) says which one (a lane by its title)."""
    if spec is None:
        return key
    if spec.prefix and key.startswith(spec.prefix):
        name = key[len(spec.prefix) :]
        return f"{spec.label} {lanes.get(name, name) if spec.names == 'lanes' else name}"
    return spec.label


def _holding(group: Any, facts: Mapping[str, Any]) -> Iterator[Any]:
    """The conditions of the tree that hold for ``facts`` (inner groups are walked; the tree as a whole is what made the guard fire)."""
    for item in group.items:
        if item.type == "group":
            yield from _holding(item, facts)
        elif tree.holds(item, facts):
            yield item


def sentence(
    condition: Any, facts: Mapping[str, Any], lanes: Mapping[str, str] | None = None
) -> str:
    """One condition that holds, with its fact and its limit: ``Rounds of the scope is 10 (limit: at least 10)``. ``lanes`` (id -> title)
    lets a condition on a lane say the lane's title."""
    spec = GUARD.field_for(condition.field)
    actual = _value(spec, facts.get(condition.field))
    limit = f"{_LIMIT.get(condition.op, condition.op)} {_value(spec, condition.value)}"
    return f"{_label(spec, condition.field, lanes or {})} is {actual} (limit: {limit})"


def describe(group: Any, facts: Mapping[str, Any], lanes: Mapping[str, str] | None = None) -> str:
    """The conditions that hold, at most :data:`MAX_NAMED` of them, then "and N more"; empty when none holds (an empty tree)."""
    holding = list(_holding(group, facts))
    named = [sentence(c, facts, lanes) for c in holding[:MAX_NAMED]]
    if len(holding) > MAX_NAMED:
        named.append(f"and {len(holding) - MAX_NAMED} more")
    return "; ".join(named)
