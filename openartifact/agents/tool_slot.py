"""Tools of the assistant, of the agents and of the MCP server as a slot of distribution 0 (ADR-131, addendum 16).

A tool is declared once, as a :class:`ToolSpec`: its name, its description, how it is built (a function with typed arguments, from which
every surface derives the same input schema), its classification (``read``, ``write`` or ``run_only``) and the surfaces that may use
it (``assistant``, ``agents``, ``mcp``). Distribution 0 declares its own tools through the slot :data:`SLOT` (the board tools here, in
:data:`BOARD_SPECS`, and the tools of the assistant, ``assistant/registry.py``, by ``agent_tools.py``); ``agents/board_tool_names.py``
derives the old constants from :data:`BOARD_SPECS`.

Another distribution that needs distribution 0 adds a tool by contributing a spec whose ``factory`` is given a :class:`ToolEnv` and
returns the async function. It then rules ``write`` and ``run_only`` the same as a tool of distribution 0: the surfaces hold back what
changes something while *Allow writes* is off, the assistant spends its write budget, audits the call and frames the answer as data, and
a dry run does not run it. A tool cannot say it is exempt: the classification is the only thing it says, and every layer reads it.

Refusals. :func:`tools_of` checks what the other distributions contribute: a name that is not a lower-case name, a name that distribution 0
(or an earlier distribution) uses already, a spec without a factory or a description. A refusal is a :class:`ToolSlotError`, a
:class:`~openartifact_core.contract.FailClosedError`: the application leaves that distribution out as a whole and shows the refusal as a
startup finding (addendum 14). Nothing global is written until :func:`activate` makes the result the tools of the process.

This module imports no service: a setting rule may use the names without loading them (ADR-079).
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from openartifact_core.contract import FailClosedError
from openartifact_core.mcp import TOOLS_SLOT as MCP_TOOLS_SLOT

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from openartifact_core import DistributionContext, Registry

NAME = "openartifact"
SLOT = f"{NAME}.agent-tools"
#: Who may use a tool: the assistant (``assistant/``), the agents of a run (the agent node *OpenArtifact MCP*) and the MCP server (``/mcp``).
SURFACES = ("assistant", "agents", "mcp")
CLASSIFICATIONS = ("read", "write", "run_only")
#: What the name of a tool of another distribution looks like.
TOOL_NAME = re.compile(r"[a-z][a-z0-9_]{0,47}")
#: The tools only the MCP server has (they need its services and are no spec): their names are taken for the rule on names.
MCP_ONLY_TOOLS = (
    "get_stop_switch",
    "set_stop_switch",
    "get_storage_status",
    "preview_storage_cleanup",
    "list_secrets",
    "list_agents",
    "get_agent",
    "list_providers",
    "list_guards",
    "set_guard_enabled",
    "get_observe_mode",
    "set_observe_mode",
    "release_observe_block",
    "observe_again",
    "heartbeat",
)


@dataclass(frozen=True)
class ToolEnv:
    """What the function of a tool may use: who asks (the surface and the actor's name), a database session of its own and, inside a run,
    the id of the execution."""

    surface: str
    actor: str
    session: Callable[[], AbstractAsyncContextManager[AsyncSession]]
    run: str | None = None


ToolFunction = Callable[..., Awaitable[Any]]
#: ``factory(env)`` returns the async function the tool runs; its parameters (typed, with defaults) are the input schema.
ToolFactory = Callable[[ToolEnv], ToolFunction]


class ToolSlotError(FailClosedError):
    """A tool a distribution contributes that cannot be used: the distribution is refused as a whole (addendum 14)."""


@dataclass(frozen=True)
class ToolSpec:
    """One tool, declared once.

    ``factory`` is ``None`` only for the tools distribution 0 implements itself (the methods of ``BoardTools``, the tools of
    ``assistant/``): the spec then names them and says how they are classified. ``run_only`` is a tool only an agent inside a run has (it
    changes something, so it counts as a write too); its only surface is ``agents``."""

    name: str
    classification: str = "read"
    surfaces: tuple[str, ...] = SURFACES
    description: str = ""
    factory: ToolFactory | None = None

    def __post_init__(self) -> None:
        if self.classification not in CLASSIFICATIONS:
            raise ValueError(
                f"tool {self.name}: classification {self.classification!r} is none of {', '.join(CLASSIFICATIONS)}"
            )
        if not self.surfaces or any(s not in SURFACES for s in self.surfaces):
            raise ValueError(f"tool {self.name}: surfaces are some of {', '.join(SURFACES)}")
        if self.classification == "run_only" and self.surfaces != ("agents",):
            raise ValueError(f"tool {self.name}: a run-only tool has the surface agents only")

    @property
    def writes(self) -> bool:
        """Whether the tool changes something: ``write`` and ``run_only`` do."""
        return self.classification != "read"


_READ = (
    "list_pipelines",
    "list_lanes",
    "list_states",
    "get_sort_rules",
    "list_labels",
    "list_artifact_fields",
    "list_artifacts",
    "count_artifacts",
    "search_artifacts",
    "get_artifact",
    "get_artifacts",
    "get_processing_status",
    "get_processing_results",
    "list_comments",
    "list_open_questions",
    "list_activity",
    "list_executions",
    "list_all_executions",
    "list_uncontrolled_executions",
    "get_execution",
    "get_execution_flow",
    "get_execution_position",
    "list_workbench",
    "get_workbench_file",
    "get_graph_neighbours",
    "search_docs",
    "read_doc",
)
_WRITE = (
    "create_artifact",
    "update_artifact",
    "start_processing",
    "dry_run_graph",
    "rerun_execution",
    "acknowledge_executions",
    "stop_processing",
    "add_comment",
    "archive_artifact",
    "unarchive_artifact",
    "move_artifacts",
    "archive_artifacts",
    "set_parent",
    "set_fields",
    "add_comments",
    "ask_yes_no",
)
#: The tools that only an agent inside a run has (ADR-111): the MCP server does not offer them, there is no run to end.
_RUN_ONLY = ("ask_yes_no",)
#: The tools that start or stop work (ADR-125 addendum, card #261): the assistant has none of them (card #271 gives it one safe start tool).
#: They are the board tools without the surface ``assistant`` and are listed in the order the constant has always had.
NOT_FOR_ASSISTANT = (
    "start_processing",
    "stop_processing",
    "rerun_execution",
    "acknowledge_executions",
)


def _board_spec(name: str) -> ToolSpec:
    if name in _RUN_ONLY:
        return ToolSpec(name, "run_only", ("agents",))
    classification = "write" if name in _WRITE else "read"
    surfaces = ("agents", "mcp") if name in NOT_FOR_ASSISTANT else SURFACES
    return ToolSpec(name, classification, surfaces)


#: The board tools of distribution 0 (``api/board_tools.py``) in the order of the agent node and the MCP server: the reading ones, then
#: the ones that change something.
BOARD_SPECS: tuple[ToolSpec, ...] = tuple(_board_spec(n) for n in (*_READ, *_WRITE))


# ── the tools other distributions add ─────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ToolSet:
    """The tools other distributions add to one registry: the specs in the order of the slot, and who made each."""

    specs: tuple[ToolSpec, ...] = ()
    owners: tuple[tuple[str, str], ...] = ()

    def owner(self, name: str) -> str | None:
        return dict(self.owners).get(name)


_active = ToolSet()


def tools_of(registry: Registry) -> ToolSet:
    """The tools the other distributions contribute to ``registry``, checked; nothing global is written. A refusal raises
    :class:`ToolSlotError` naming the distribution, so that the application is built again without it."""
    if not registry.has_slot(SLOT):
        return ToolSet()
    own = [c for c in registry.contributions(SLOT) if c.distribution == NAME]
    taken = {c.key for c in own} | set(MCP_ONLY_TOOLS)
    # the tools of the MCP server are one set (ADR-131, add. 28): a name that another distribution gave the slot ``mcp.tools`` is taken
    # on the MCP surface too (the tools of a set are checked when the server is built)
    mcp_names = (
        {c.key: c.distribution for c in registry.contributions(MCP_TOOLS_SLOT)}
        if registry.has_slot(MCP_TOOLS_SLOT)
        else {}
    )
    specs: list[ToolSpec] = []
    owners: list[tuple[str, str]] = []
    for c in registry.contributions(SLOT):
        if c.distribution == NAME:
            continue
        where = f"{c.distribution}/{c.key}"
        spec = c.value
        if not isinstance(spec, ToolSpec):
            raise ToolSlotError(c.distribution, f"tool {where} is no ToolSpec: {spec!r}")
        if spec.name != c.key:
            raise ToolSlotError(
                c.distribution, f"tool {where}: the key has to be the name {spec.name!r}"
            )
        if not TOOL_NAME.fullmatch(spec.name):
            raise ToolSlotError(
                c.distribution,
                f"tool {where} refused: the name is not a lower-case name of up to 48 characters",
            )
        if spec.name in taken:
            owner = next((o for n, o in owners if n == spec.name), NAME)
            raise ToolSlotError(
                c.distribution,
                f"tool {spec.name!r} of {c.distribution} refused: the name is taken by {owner}",
            )
        if "mcp" in spec.surfaces and spec.name in mcp_names:
            raise ToolSlotError(
                c.distribution,
                f"tool {spec.name!r} of {c.distribution} refused: the name is taken in mcp.tools by {mcp_names[spec.name]} (one source per tool)",
            )
        if spec.factory is None or not callable(spec.factory):
            raise ToolSlotError(c.distribution, f"tool {where} has no function to run (factory)")
        if not spec.description.strip():
            raise ToolSlotError(c.distribution, f"tool {where} has no description")
        taken.add(spec.name)
        specs.append(spec)
        owners.append((spec.name, c.distribution))
    return ToolSet(tuple(specs), tuple(owners))


def activate(tools: ToolSet) -> None:
    """Make ``tools`` the extra tools of the process, in the place of those activated before (building a second application never
    inherits the first one's tools)."""
    global _active
    _active = tools


def active() -> ToolSet:
    return _active


def foreign(surface: str | None = None) -> tuple[ToolSpec, ...]:
    """The tools other distributions add, in the order of the slot, for one surface (or all)."""
    return tuple(s for s in _active.specs if surface is None or surface in s.surfaces)


def foreign_spec(name: str) -> ToolSpec | None:
    return next((s for s in _active.specs if s.name == name), None)


def contribute(ctx: DistributionContext, extra: tuple[ToolSpec, ...] = ()) -> None:
    """Declare the slot and contribute the tools of distribution 0: the board tools, then ``extra`` (the tools of the assistant), 100
    apart in the order the surfaces list them."""
    ctx.declare_additive(
        SLOT,
        description="the tools of the assistant, the agents and the MCP server: a ToolSpec (name, description, function, classification, surfaces)",
    )
    for number, spec in enumerate((*BOARD_SPECS, *extra), start=1):
        ctx.contribute(SLOT, spec.name, spec, order=number * 100)
