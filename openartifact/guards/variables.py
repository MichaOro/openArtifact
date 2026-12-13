"""The values the system gives a guard's own action as ``${var.guard_*}`` (ADR-060 §2.5, ADR-177 §5.5): ONE list.

``_GuardHooks.run_body`` (``engine/runner.py``) names each fact of the firing with :func:`variable_of` and adds the fixed names of this module;
the check before publishing (``graph/preflight.py``) does not warn about a guard value in a guard action (:func:`is_guard_variable`); and
``GET /api/rules/schemas/guard`` carries :data:`VARIABLES`, which the action editor of a guard action lists in the Mapping Explorer and the
suggestions of a field. So the three never differ; ``tests/test_guard_variables.py`` proves that every name ``run_body`` makes from a full set
of facts is in the list.

A value is ``always`` there, or only sometimes (``when``): ``cost`` once the scope has a cost, ``agent`` once an agent of the execution did
something, ``agent_tool_call`` once an agent called a tool, ``lane`` when the guard's condition names a lane (then one value per lane).
The labels are those of the guard schema's fields (``rules/catalog.py``) the values come from; the three that are no fact have their own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from openartifact.rules.catalog import GUARD

#: What every guard value starts with.
PREFIX = "guard_"
#: The fact that counts how often this guard fired on its scope; its value is ``guard_firing`` (``guard_runs`` is the rounds of the scope).
FIRING_FACT = "guard.runs"
#: The facts that are run variables already (``var.NAME``): not given again.
RUN_VARIABLE_FACT = "var."

#: The three values that are no fact of the condition.
NAME = "guard_name"
EXECUTION = "guard_execution"
TASK = "guard_task"

#: The families of values whose names depend on the run: any name that starts with one of these is a guard value.
AGENT_PREFIX = "guard_agent_"
LANE_PREFIX = "guard_lane_"
FAMILIES = (AGENT_PREFIX, LANE_PREFIX)


def variable_of(fact: str) -> str | None:
    """The name of the variable a fact of the firing is given as: ``guard.runs`` is ``guard_firing``; any other fact is ``guard_`` and the fact
    with ``.`` and ``-`` as ``_`` (the id of a lane has hyphens). ``None`` for a fact ``var.NAME``, which is a run variable already."""
    if fact.startswith(RUN_VARIABLE_FACT):
        return None
    if fact == FIRING_FACT:
        return "guard_firing"
    return PREFIX + fact.replace(".", "_").replace("-", "_")


@dataclass(frozen=True)
class GuardVariable:
    #: The whole name (``guard_runs``), or for a family the start of every name (``guard_lane_``, ``family`` set).
    name: str
    #: ``text`` or ``number``.
    type: str
    label: str
    #: ``always``, ``cost``, ``agent``, ``agent_tool_call`` or ``lane``.
    when: str
    #: The key of the guard schema's field it comes from (``runs``, ``agent.turns``, ``lane.``); ``None`` for the three that are no fact.
    field: str | None = None
    #: ``seconds`` for a time.
    unit: str | None = None
    #: A family: ``lanes`` (one value per lane, the lane's id after the prefix).
    family: str | None = None

    def to_data(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "label": self.label,
            "when": self.when,
            "field": self.field,
            "unit": self.unit,
            "family": self.family,
        }


#: When a fact is there (every fact not named here is always there).
_WHEN = {
    "cost": "cost",
    "agent.since_tool_call": "agent_tool_call",
    "lane.": "lane",
}


def _of_field(key: str) -> GuardVariable:
    spec = GUARD.field_for(key)
    if spec is None:  # pragma: no cover - the list below names fields of the schema only
        raise LookupError(f"the guard schema has no field {key!r}")
    return GuardVariable(
        name=variable_of(key) or "",
        type="text" if spec.kind in ("choice", "text") else "number",
        label=spec.label,
        when=_WHEN.get(key, "agent" if key.startswith("agent.") else "always"),
        field=key,
        unit="seconds" if spec.kind == "duration" else None,
        family="lanes" if spec.names == "lanes" else None,
    )


#: Every value a guard action can read, in the order the editor lists them: the ones that are always there first.
VARIABLES: tuple[GuardVariable, ...] = (
    GuardVariable(NAME, "text", "Name of the guard", "always"),
    _of_field(FIRING_FACT),
    *(_of_field(key) for key in ("runs", "errors", "passes", "elapsed", "idle", "last_status")),
    GuardVariable(EXECUTION, "text", "Id of the execution", "always"),
    GuardVariable(TASK, "text", "Id of the card", "always"),
    _of_field("cost"),
    *(
        _of_field(spec.key)
        for spec in GUARD.fields
        if spec.key.startswith("agent.")  # the agent's facts, in the order of the schema
    ),
    _of_field("lane."),
)

#: The names of the values that are not a family.
NAMES = frozenset(v.name for v in VARIABLES if v.family is None)


def is_guard_variable(name: str) -> bool:
    """Whether ``${var.NAME}`` is a value the system gives a guard action: one of the fixed names, or any name of a family (``guard_agent_*``,
    ``guard_lane_*``)."""
    return name in NAMES or name.startswith(FAMILIES)


def to_data() -> list[dict[str, Any]]:
    """The list as ``GET /api/rules/schemas/guard`` gives it (``variables``)."""
    return [v.to_data() for v in VARIABLES]
