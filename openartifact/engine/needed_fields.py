"""The card fields a pipeline needs (ADR-116, addendum 3): derived from the frozen pipeline, checked at every start.

A card field is a value the owner defines himself under any name (ADR-035). A pipeline needs a field when a setting of one of its nodes
points at it with ``${card.NAME}`` and that setting is one the run cannot do without. Which settings count is ONE table, :data:`NEEDS`: a
row says the node kind, the setting, whether the run needs a value for it (``required``) and when it applies. The first rows are the
repository (required), the base branch (optional) and the branch (optional, required where the step fails when the branch does not exist or brings the
target in) of an agent node whose runtime is an external coding-agent CLI, and the target the branch goes back to (optional: an empty field means no
target; required where the step brings it in); a later setting that
takes its value from the card (a select, a switch, a number: card #231) adds a row, nothing else changes.

The settings are read from the **frozen** nodes (``snapshot["definitions"]``, after :func:`~openartifact.agents.freeze.freeze_agents` put
the agent's settings merged with the node's overrides on each agent node), so what is needed is what the run would use, not what the agent
alone says. The check is a gate at the start only: a run that would fail at its first node is not started. The snapshot of an execution keeps the
values it started with (``snapshot["needed_fields"]``, :func:`values_of`) as a record; no node reads them. The run context's ``card`` is read again
before each node (ADR-064, addendum 2026-12-12), so a node uses the value its field has when the node starts, whatever name the field has.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from openartifact.agents import runtimes
from openartifact.engine.context import (
    BUILT_IN_CARD,
    ContextError,
    RunContext,
    RunView,
    references_in,
)
from openartifact.models import NodeKind

#: The stable word of the refusal a start answers with when a needed field is missing or empty.
CODE = "needed_fields"


@dataclass(frozen=True)
class Need:
    """One setting of one kind of node that may point at a card field."""

    kind: str
    setting: str
    #: The run cannot do without a value (the start is refused while the field is empty); else the value is a wish with a default.
    required: bool
    #: Where the setting is found on a frozen node: its settings. Returns ``None`` when the setting does not apply to this node.
    read: Callable[[Mapping[str, Any]], Any]
    #: A setting that is required only for some nodes (``required`` is then false): whether this node's own settings make the value necessary.
    required_if: Callable[[Mapping[str, Any]], bool] | None = None


def _agent_setting(key: str) -> Callable[[Mapping[str, Any]], Any]:
    """The setting ``key`` of a frozen agent node that runs an external CLI; ``None`` for the internal runtime and for a node with no agent."""

    def read(node: Mapping[str, Any]) -> Any:
        frozen = node.get("agent")
        if not isinstance(frozen, Mapping) or not runtimes.is_external(frozen.get("runtime")):
            return None
        return (frozen.get("settings") or {}).get(key)

    return read


def _fails_when_branch_missing(node: Mapping[str, Any]) -> bool:
    """A step that fails when its branch does not exist (ADR-183) continues a branch: it has to be told which one."""
    return bool(_agent_setting("branch_missing")(node) == "fail")


def _brings_in(node: Mapping[str, Any]) -> bool:
    """A step that brings the target in (ADR-183) merges it into a branch of the user's: it has to be told the target and the branch."""
    return _agent_setting("bring_in")(node) is True


def _needs_the_branch(node: Mapping[str, Any]) -> bool:
    return _fails_when_branch_missing(node) or _brings_in(node)


#: What a pipeline can need from a card: the repository of an external agent is required, its base branch (``main`` when empty) and the name of
#: its branch (a name of the run's own when empty, ADR-183) are not, except that the branch is required where the step fails when it is missing or
#: brings the target in, and the target is required where the step brings it in.
NEEDS: tuple[Need, ...] = (
    Need(NodeKind.AGENT.value, "repo", True, _agent_setting("repo")),
    Need(NodeKind.AGENT.value, "base", False, _agent_setting("base")),
    Need(
        NodeKind.AGENT.value,
        "branch",
        False,
        _agent_setting("branch"),
        required_if=_needs_the_branch,
    ),
    Need(NodeKind.AGENT.value, "target", False, _agent_setting("target"), required_if=_brings_in),
)


@dataclass
class NeededField:
    """A card field some node of the pipeline points at, with what for."""

    name: str
    required: bool
    #: ``"<node name>: <setting>"`` of every place that points at it, in the order they were found.
    used_by: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "required": self.required, "used_by": list(self.used_by)}


def _nodes(snapshot: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    for definition in (snapshot.get("definitions") or {}).values():
        yield from definition.get("nodes") or []


def needed_fields(snapshot: Mapping[str, Any]) -> list[NeededField]:
    """The card fields the frozen pipeline points at in the settings of :data:`NEEDS`, in the order they are found. A field some node
    needs and another only wishes is needed. What every card has (``title``, ``body`` ...) is not a field to fill in and is left out."""
    found: dict[str, NeededField] = {}
    for node in _nodes(snapshot):
        for need in NEEDS:
            if str(node.get("kind")) != need.kind:
                continue
            text = need.read(node)
            if not isinstance(text, str) or "${" not in text:
                continue
            for _shown, ref, _problem in references_in(text):
                if ref is None or ref.kind != "card" or ref.name in BUILT_IN_CARD:
                    continue
                entry = found.setdefault(ref.name, NeededField(ref.name, False))
                entry.required = (
                    entry.required
                    or need.required
                    or (need.required_if is not None and need.required_if(node))
                )
                place = f"{node.get('name') or node.get('id')}: {need.setting}"
                if place not in entry.used_by:
                    entry.used_by.append(place)
    return list(found.values())


def _value(card: Mapping[str, Any], name: str) -> str | None:
    """The text a ``${card.NAME}`` is worth with the references inside the field's value resolved (ADR-114); ``None``: the card has no such
    field or its value does not resolve (a circle, too deep); the error is told by :func:`check`."""
    try:
        return RunView(RunContext.initial(card)).render("${card." + name + "}").strip()
    except ContextError:
        return None


def check(needed: list[NeededField], card: Mapping[str, Any]) -> list[tuple[str, str]]:
    """What stops a start with this card, as ``(field name, message)`` pairs. A field the card type does not have is a problem for every
    needed field (the run would fail at the node); an empty value only for a required one (an optional one has its default)."""
    problems: list[tuple[str, str]] = []
    for item in needed:
        where = "; ".join(item.used_by)
        if item.name not in card:
            problems.append(
                (
                    item.name,
                    f'The artifact has no field "{item.name}" that the pipeline needs ({where}): '
                    "add the field in the artifact fields",
                )
            )
            continue
        text = _value(card, item.name)
        if text is None:
            problems.append(
                (item.name, f"The value of the field {item.name} does not resolve ({where})")
            )
        elif item.required and not text:
            problems.append((item.name, f"The card has no value for {item.name} ({where})"))
    return problems


def report(needed: list[NeededField], card: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The needed fields as the card dialog shows them: each with whether the card type has the field (``defined``) and whether it has a
    value (``empty``, nested references resolved), so the dialog says what the server will check at the start."""
    rows = []
    for item in needed:
        text = _value(card, item.name) if item.name in card else None
        rows.append(item.as_dict() | {"defined": item.name in card, "empty": not text})
    return rows


def values_of(needed: list[NeededField], card: Mapping[str, Any]) -> dict[str, str]:
    """The needed values as the run reads them: kept in the snapshot of the execution, read once at its start."""
    return {n.name: _value(card, n.name) or "" for n in needed if n.name in card}


__all__ = ["CODE", "NEEDS", "Need", "NeededField", "check", "needed_fields", "report", "values_of"]
