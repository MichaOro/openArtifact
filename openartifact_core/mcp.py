"""The MCP server host: the slots ``mcp.tools``, ``mcp.instructions`` and ``mcp.gate`` (ADR-131, addendum 28).

The core carries an MCP server that has **no function of its own**: the sum of what the distributions contribute is its scope. With no
distribution it exists with zero tools (:func:`build_mcp_app`). It is the same shape as ``http.routers``: the core hosts, the
distributions fill.

``mcp.tools`` (additive). A contribution is an :class:`McpTool` (one tool: a name and ``make(app)``, which returns the async function
with typed arguments; the server derives the input schema from its signature) or an :class:`McpToolSet` (several tools whose names are
known only when the application is built). Use :func:`contribute_tool` for one tool: its name is the key, so a name that is taken is the
registry's refusal of a duplicate key. A set is checked when the server is built: a name that appears twice raises a :class:`McpError`
that names the distribution that came second, and the host refuses that whole distribution (fail closed, addendum 15). The order of the
slot is the order of ``tools/list``.

``mcp.instructions`` (additive). A text (a ``str``; anything else refuses its distribution) per contribution, joined with one space in the order of the slot, is what the server tells a
client about itself. The name of the server is the title of the application.

``mcp.gate`` (additive, **the security rule**). The core has no authentication, so it never serves the server by itself: the route is
mounted by :func:`install_mcp` only when at least one distribution contributes a gate, a function ``(app, asgi_app) -> asgi_app`` that
wraps the server (it checks who may come in). Several gates are all in force: the first of the slot is outermost, so a gate can only
make the entry stricter, never looser. Without a gate nothing is mounted (fail closed) and :func:`status` says so. A gate is contributed ``locked``
(:func:`contribute_gate`): the layout cannot hide it.

The MCP library is imported only when a server is built, so a core without it still loads.
"""

from __future__ import annotations

import inspect
import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from starlette.routing import Route

from openartifact_core.contract import FailClosedError

if TYPE_CHECKING:
    from fastapi import FastAPI

    from openartifact_core.contract import DistributionContext
    from openartifact_core.registry import Registry

logger = logging.getLogger(__name__)

TOOLS_SLOT = "mcp.tools"
INSTRUCTIONS_SLOT = "mcp.instructions"
GATE_SLOT = "mcp.gate"
#: Where the server answers.
PATH = "/mcp"
#: The slots of this module with the sentence that describes each (the registry declares them).
SLOTS = {
    TOOLS_SLOT: "the tools of the MCP server: an McpTool (name, make(app) -> async function) or an McpToolSet; the order is the order of tools/list, the name is the key",
    INSTRUCTIONS_SLOT: "what the MCP server tells a client about itself: a text per contribution, joined in this order",
    GATE_SLOT: "who may reach the MCP server: a function (app, asgi_app) -> asgi_app; all gates apply, the first is outermost; without one the server is NOT mounted (fail closed)",
}
#: A tool name: lower case, digits and underscores, starting with a letter.
NAME_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,47}")

Function = Callable[..., Any]
Gate = Callable[["FastAPI", Any], Any]


class McpError(FailClosedError):
    """A tool, set or gate that is of the wrong kind or cannot be built, or a tool name that is taken: the distribution is refused."""


@dataclass(frozen=True)
class Tool:
    """A tool that is built: its ``name``, the async ``function`` and the ``description`` (none: the docstring of the function)."""

    name: str
    function: Function
    description: str | None = None


@dataclass(frozen=True)
class McpTool:
    """One tool of the server. ``make(app)`` is called once, when the server is built, after the services exist; it returns the async
    function (typed arguments, a docstring) or ``None`` when the tool is not offered in this build. ``description`` (optional) is shown
    instead of the docstring."""

    name: str
    make: Callable[[FastAPI], Function | None]
    description: str | None = None


@dataclass(frozen=True)
class McpToolSet:
    """Several tools whose names are known only when the application is built: ``make(app)`` returns them in their order."""

    make: Callable[[FastAPI], Iterable[Tool]]


def contribute_tool(ctx: DistributionContext, tool: McpTool, *, order: int = 0) -> None:
    """Add ``tool`` to the slot ``mcp.tools``, its name as the key. A name of a wrong shape raises :class:`ValueError`, which refuses the
    distribution (its register hook fails); a name that is taken is refused by the registry in the same way."""
    if not NAME_PATTERN.fullmatch(tool.name):
        raise ValueError(
            f"the tool name {tool.name!r} is not allowed: it has to match {NAME_PATTERN.pattern}"
        )
    ctx.contribute(TOOLS_SLOT, tool.name, tool, order=order)


def contribute_gate(ctx: DistributionContext, key: str, gate: Gate, *, order: int = 0) -> None:
    """Add a gate to the slot ``mcp.gate``; it is ``locked``: the layout cannot hide it."""
    ctx.contribute(GATE_SLOT, key, gate, order=order, adapt="locked")


def instructions_of(registry: Registry) -> str:
    """The texts of ``mcp.instructions`` joined in the order of the slot. A contribution that is no text raises :class:`McpError`
    naming its distribution."""
    texts: list[str] = []
    for c in registry.contributions(INSTRUCTIONS_SLOT):
        if not isinstance(c.value, str):
            raise McpError(
                c.distribution,
                f"the instructions {c.distribution}/{c.key} are no text ({type(c.value).__name__})",
            )
        texts.append(c.value)
    return " ".join(texts)


def tools_of(app: FastAPI, registry: Registry) -> list[tuple[str, Tool]]:
    """``(distribution, tool)`` for every tool the slot makes, in order. A value that is neither a tool nor a set, a function that fails,
    a tool of a wrong name and a name that appears twice raise a :class:`McpError` that names the distribution (fail closed)."""
    found: list[tuple[str, Tool]] = []
    taken: dict[str, str] = {}
    for contribution in registry.contributions(TOOLS_SLOT):
        who, value = contribution.distribution, contribution.value
        where = f"{who}/{contribution.key}"
        if isinstance(value, McpTool):
            if value.name != contribution.key:
                raise McpError(who, f"tool {where}: the key has to be the name {value.name!r}")
            made: list[Tool] = []
            try:
                function = value.make(app)
            except FailClosedError:
                raise
            except Exception as error:
                raise _failed(who, where, error) from error
            if function is not None:
                if not callable(function):
                    raise McpError(who, f"tool {where} made no function: {function!r}")
                made.append(Tool(value.name, function, value.description))
        elif isinstance(value, McpToolSet):
            try:
                made = list(value.make(app))
            except FailClosedError:  # a set may name the distribution a tool really belongs to
                raise
            except Exception as error:
                raise _failed(who, where, error) from error
            if not all(isinstance(t, Tool) for t in made):
                raise McpError(who, f"tool set {where} made something that is no Tool")
        else:
            raise McpError(who, f"tool {where} is neither an McpTool nor an McpToolSet: {value!r}")
        for tool in made:
            if not NAME_PATTERN.fullmatch(tool.name) or not callable(tool.function):
                raise McpError(
                    who, f"tool {tool.name!r} of {who} refused: no allowed name or no function"
                )
            if tool.name in taken:
                raise McpError(
                    who,
                    f"tool {tool.name!r} of {who} refused: the name is taken by {taken[tool.name]}",
                    summary=f"tool {tool.name!r} refused: the name is taken by {taken[tool.name]}",
                )
            taken[tool.name] = who
            found.append((who, tool))
    return found


def _failed(distribution: str, where: str, error: Exception) -> McpError:
    return McpError(
        distribution,
        f"tool {where} cannot be made ({type(error).__name__}: {error})",
        summary=f"tool {where} cannot be made ({type(error).__name__})",
    )


def build_mcp_app(app: FastAPI, registry: Registry, name: str | None = None) -> Any:
    """The ASGI application of the server (Streamable HTTP, stateless) with the tools of the slot; with none it has no tool. It is
    **not gated**: serve it only through :func:`install_mcp`. ``name`` is the server's name (the title of ``app`` when omitted).

    ``host="0.0.0.0"`` switches the library's own DNS-rebinding check off: the gates of ``mcp.gate`` and the host's middleware are the
    protection."""
    from mcp.server import MCPServer

    server = MCPServer(name or app.title, instructions=instructions_of(registry) or None)
    for _, tool in tools_of(app, registry):
        server.tool(name=tool.name, description=tool.description)(tool.function)
    return server.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")


def gates_of(registry: Registry) -> list[tuple[str, Gate]]:
    """``(distribution, gate)`` in the order of the slot (outermost first). A gate that is not callable raises :class:`McpError`."""
    found: list[tuple[str, Gate]] = []
    for contribution in registry.contributions(GATE_SLOT):
        if not callable(contribution.value):
            raise McpError(
                contribution.distribution,
                f"gate {contribution.distribution}/{contribution.key} is not a function: {contribution.value!r}",
                summary=f"gate {contribution.key!r} is not a function",
            )
        found.append((contribution.distribution, contribution.value))
    return found


class _Served:
    """A gate that returns a plain function, as an object: Starlette takes a function for a handler of requests, not for an ASGI
    application."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        await self.app(scope, receive, send)


def install_mcp(app: FastAPI, registry: Registry, served: Any) -> Route | None:
    """Mount ``served`` (the server of :func:`build_mcp_app`) at ``/mcp`` behind every gate of ``mcp.gate``; call it before the routers
    are included. **Without a gate nothing is mounted** (fail closed): the core has no authentication of its own. Returns the route, or
    ``None`` when there is no gate."""
    gates = gates_of(registry)
    if not gates:
        logger.warning(
            "the MCP server is not served: no distribution provides a gate in %s", GATE_SLOT
        )
        return None
    endpoint = served
    for who, gate in reversed(gates):
        try:
            endpoint = gate(app, endpoint)
        except Exception as error:
            raise McpError(
                who,
                f"gate of {who} cannot be made ({type(error).__name__}: {error})",
                summary=f"gate cannot be made ({type(error).__name__})",
            ) from error
    # an object (a class with __call__) is an ASGI application for Starlette as it is; a plain function would be taken for a handler
    asgi = (
        _Served(endpoint)
        if inspect.isfunction(endpoint) or inspect.ismethod(endpoint)
        else endpoint
    )
    route = Route(PATH, endpoint=asgi)
    app.router.routes.append(route)
    return route


def status(registry: Registry) -> str:
    """One sentence for a person: whether the server is served, behind how many gates, and with how many tools (a set counts as one
    until the application is built)."""
    tools = len(registry.contributions(TOOLS_SLOT))
    gates = [c.distribution for c in registry.contributions(GATE_SLOT)]
    if not gates:
        return f"NOT served: no distribution provides a gate in {GATE_SLOT} (fail closed); {tools} contributions in {TOOLS_SLOT}"
    return f"served at {PATH} behind {len(gates)} gate(s) from {', '.join(sorted(set(gates)))}; {tools} contributions in {TOOLS_SLOT}"
