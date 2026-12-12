"""The tools of an agent node for one run (ADR-040): what the model is told, and calling them.

:class:`Toolbox` holds the tools as the model sees them: OpenAI function tools with names that are valid
and unique (a name two tools share gets the tool node's name in front). :meth:`Toolbox.call` never
raises: an unknown tool, arguments that are not a JSON object, or a tool that fails become an
``Error: ...`` text the model reads (as n8n does). Results are cut to :data:`TOOL_RESULT_LIMIT_BYTES`, or, in the box of an agent node, to
the limit of the node (:meth:`Toolbox.set_result_limit`, ADR-170).

:func:`open_toolbox` builds the toolbox from the tools frozen into the snapshot: it connects to the MCP
servers (their tools listed and filtered) and builds the HTTP Request and Code tools; it raises
:class:`ToolboxError` when a tool cannot be used, so the node fails before its first request.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from openartifact.agents import github_copy, github_scope, search_tools
from openartifact.agents.mcp_client import (
    McpServer,
    McpToolError,
    includes,
    open_mcp,
    recording_retries,
    retry_text,
)
from openartifact.agents.tool_config import default_tool_name
from openartifact.credentials.refs import mask_text
from openartifact.engine.context import unresolved_references
from openartifact.models import NodeKind

TOOL_RESULT_LIMIT_BYTES = 16 * 1024
#: The most bytes one character of a result takes (UTF-8): the box of an agent node keeps this many for each character of the node's limit, so
#: the cut for the model (in characters, ``agents/context_window.py``) is the one that decides and the box only guards the size.
BYTES_PER_CHAR = 4
CUT_NOTE = "\n[cut: the result is longer than 16 KiB]"
_INVALID = re.compile(r"[^A-Za-z0-9_-]+")

Run = Callable[[dict[str, Any]], Awaitable[str]]


class ToolboxError(Exception):
    """A tool of the node cannot be used (the message names the tool node)."""


@dataclass
class Tool:
    """One tool for the model. ``name`` is the tool's own name; ``prefix`` (the tool node's name for
    the model) goes in front only when another tool has the same name."""

    name: str
    description: str
    parameters: dict[str, Any]
    run: Run
    prefix: str = ""
    #: The tool changes something outside the run (ADR-086): a dry run does not run it and tells the model so. Unknown counts as
    #: changing; the builders of the kinds that only read say ``False``.
    writes: bool = True
    #: The arguments are data that stay in the run (an answer of the answer format, a handed-over document): they are never read
    #: for ``${...}`` (ADR-080), so a text that looks like a reference is kept as text and not refused as an unresolved one.
    #: Every tool whose arguments leave the run (a request, a query, a call of a server) is checked (ADR-114).
    data_only: bool = False
    #: The tool node it came from (id and name): a node can offer many tools (an MCP server), and the run shows the state
    #: of the node, so every call says whose it is.
    node_id: str = ""
    node_name: str = ""
    #: The name the model calls it by, set by the toolbox.
    called: str = field(default="", init=False)


@dataclass
class ToolCallRecord:
    """One tool call as the history keeps it."""

    id: str
    tool: str
    arguments: str
    result: str
    error: bool
    duration_ms: int
    #: The tool node the call belongs to (empty for a call of a tool that does not exist, and in records of before).
    node_id: str = ""
    node_name: str = ""
    #: The tries again of a request of the call that failed for now (``{"attempt", "of", "pause", "reason"}``); the trace shows them.
    retries: list[dict[str, Any]] = field(default_factory=list)

    def to_data(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "tool": self.tool,
            "arguments": cut(self.arguments),
            "result": self.result,
            "error": self.error,
            "duration_ms": self.duration_ms,
            "node_id": self.node_id,
            "node_name": self.node_name,
        }
        if self.retries:
            data["retries"] = list(self.retries)
        return data


def args_key(arguments: str) -> str:
    """A short fingerprint of the arguments of a tool call (the same arguments give the same key, whatever the order of the keys or
    the spaces): the guards tell "the same call again" from "the same tool for other things" by it. It is a hash, never the text."""
    try:
        text = json.dumps(
            json.loads(arguments), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
    except ValueError:
        text = arguments.strip()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def cut(text: str, limit: int = TOOL_RESULT_LIMIT_BYTES) -> str:
    """``text`` within ``limit`` bytes (UTF-8, default :data:`TOOL_RESULT_LIMIT_BYTES`), with a note when it was longer."""
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    note = (
        CUT_NOTE
        if limit == TOOL_RESULT_LIMIT_BYTES
        else f"\n[cut: the result is longer than {limit} bytes]"
    )
    return raw[: limit - len(note)].decode("utf-8", "ignore") + note


def _valid(name: str) -> str:
    return _INVALID.sub("_", name).strip("_")[:64] or "tool"


def _parameters(schema: Mapping[str, Any]) -> dict[str, Any]:
    """A JSON schema of an object, as the function tools of OpenAI want it."""
    found = dict(schema)
    if found.get("type") != "object":
        return {"type": "object", "properties": {}}
    found.setdefault("properties", {})
    return found


class Toolbox:
    """The tools of one agent node run, by the names the model calls them."""

    def __init__(
        self,
        tools: Sequence[Tool],
        mask: Callable[[str], str] | None = None,
        notes: Sequence[str] = (),
        dry_run: bool = False,
        live_notes: Sequence[Callable[[], list[str]]] = (),
    ) -> None:
        #: What the run says about the tools it could not offer as asked (a wanted tool the server does not have); the step shows it.
        self.notes = list(notes)
        #: What the tools say about the run once it is under way (what was read from a local copy): asked for when the step is made.
        self._live_notes = list(live_notes)
        #: A dry run (ADR-086): a tool that changes something is not run, the model is told it was a dry run.
        self._dry_run = dry_run
        #: Masks the run's secret values in every answer (returned or raised) before the model reads it.
        self._mask = mask or (lambda text: text)
        self._result_limit_bytes = TOOL_RESULT_LIMIT_BYTES
        own = [_valid(t.name) for t in tools]
        shared = {n for n in own if own.count(n) > 1}
        self._tools: dict[str, Tool] = {}
        for tool, name in zip(tools, own, strict=True):
            if name in shared and tool.prefix:
                name = _valid(f"{tool.prefix}_{name}")
            base, number = name, 2
            while name in self._tools:
                name = f"{base[:60]}_{number}"
                number += 1
            tool.called = name
            self._tools[name] = tool

    def __bool__(self) -> bool:
        return bool(self._tools)

    @property
    def result_limit_bytes(self) -> int:
        """The most bytes of one result the box keeps; longer ones are cut with a note (:data:`TOOL_RESULT_LIMIT_BYTES` unless the node set more)."""
        return self._result_limit_bytes

    def set_result_limit(self, chars: int) -> None:
        """Keep up to ``chars`` characters of a result (:data:`BYTES_PER_CHAR` bytes each, never less than :data:`TOOL_RESULT_LIMIT_BYTES`): the
        limit of an agent node (ADR-170). The box of the assistant does not call this and keeps 16 KiB."""
        self._result_limit_bytes = max(TOOL_RESULT_LIMIT_BYTES, int(chars) * BYTES_PER_CHAR)

    def current_notes(self) -> list[str]:
        """The notes of the opening and what the tools have to say about the run so far."""
        return [*self.notes, *(line for source in self._live_notes for line in source())]

    def add(self, tool: Tool) -> str:
        """Add one more tool after the box was made (the answer format's report tool, ADR-085); returns the name the model calls it by
        (its own name unless another tool took it)."""
        base = _valid(tool.name)
        name, number = base, 2
        while name in self._tools:
            name = f"{base[:60]}_{number}"
            number += 1
        tool.called = name
        self._tools[name] = tool
        return name

    def schemas(self, only: str | None = None) -> list[dict[str, Any]]:
        """The tools as the model is told them; ``only`` names the one tool to offer (the final request of an agent with an
        answer format offers nothing else)."""
        return [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": tool.description,
                    "parameters": _parameters(tool.parameters),
                },
            }
            for name, tool in self._tools.items()
            if only is None or name == only
        ]

    def node_of(self, name: str) -> tuple[str, str]:
        """The tool node (id, name) the tool called ``name`` came from; empty when there is no such tool."""
        tool = self._tools.get(name)
        return (tool.node_id, tool.node_name) if tool else ("", "")

    async def call_within(
        self, call_id: str, name: str, arguments: str, seconds: float
    ) -> ToolCallRecord:
        """:meth:`call`, but a call that does not answer within ``seconds`` becomes an error text for the model (the tool is
        stopped): a tool that hangs does not hold the run until the time limit of the node."""
        began = time.monotonic()
        try:
            async with asyncio.timeout(seconds):
                return await self.call(call_id, name, arguments)
        except TimeoutError:
            node_id, node_name = self.node_of(name)
            return ToolCallRecord(
                call_id,
                name,
                arguments,
                f"Error: the tool {name} did not answer within {max(1, round(seconds))} s",
                True,
                round((time.monotonic() - began) * 1000),
                node_id,
                node_name,
            )

    async def call(self, call_id: str, name: str, arguments: str) -> ToolCallRecord:
        """Run one call of the model; the outcome is always a text for the model."""
        began = time.monotonic()
        node_id, node_name = self.node_of(name)

        retries: list[dict[str, Any]] = []

        def record(result: str, error: bool) -> ToolCallRecord:
            duration = round((time.monotonic() - began) * 1000)
            limit = self._result_limit_bytes
            return ToolCallRecord(
                call_id,
                name,
                arguments,
                cut(self._mask(result), limit),
                error,
                duration,
                node_id,
                node_name,
                retries,
            )

        tool = self._tools.get(name)
        if tool is None:
            return record(f"Error: there is no tool named {name}", True)
        try:
            parsed = json.loads(arguments) if arguments.strip() else {}
        except ValueError:
            return record("Error: the arguments are not valid JSON", True)
        if not isinstance(parsed, dict):
            return record("Error: the arguments are not a JSON object", True)
        if not tool.data_only and (left := unresolved_references(arguments, secrets=False)):
            return record(
                f"Error: the arguments hold a reference that was not resolved ({', '.join(left[:3])}): "
                "the call was not made. Use the real value, not the reference.",
                True,
            )
        if self._dry_run and tool.writes:
            return record(
                f"Dry run: {name} was not executed, it changes something. Go on as if it had worked.",
                False,
            )
        try:
            with recording_retries() as seen:
                try:
                    result = await tool.run(parsed)
                finally:
                    retries.extend(seen)
        except Exception as error:  # a tool's failure is the model's to handle
            return record(f"Error: the tool failed ({type(error).__name__}: {error})", True)
        return record(result, result.startswith("Error:"))


@dataclass(frozen=True)
class ToolContext:
    """What tools need from the run: the resolved secrets and the operator's permissions."""

    secrets: Mapping[str, str]
    allow_private_networks: bool
    limits: Any = None
    view: Any = None
    #: Where the Hand Over Tools of the node put the documents they accepted (``agents/handover.py``); ``None`` outside a run.
    handovers: Any = None
    #: The run is a dry run (ADR-086): the tools that change something are not run.
    dry_run: bool = False
    #: The name of the agent node the tools belong to: the actor of what its board tools change (ADR-111).
    agent_name: str | None = None
    #: URLs discovered by tool calls during this run (Keenable search results, used for egress protection).
    allowed_urls: set[str] = field(default_factory=set)
    #: Where a GitHub MCP node may keep its throw-away copies of repositories for the run (ADR-166); ``None``: it keeps none.
    copy_root: Path | None = None
    #: The most bytes of one result the box keeps (:attr:`Toolbox.result_limit_bytes`, ADR-170), asked for when a tool answers: the tool that
    #: collects rows (the Postgres and the SQLite Tool) fills its answer up to it instead of a limit of its own. ``None``: the default of the box.
    result_limit: Callable[[], int] | None = None


#: Builders of tools that run here (HTTP Request Tool, Code Tool), by kind: see ``agents/local_tools.py``.
LocalBuilder = Callable[[Mapping[str, Any], ToolContext], Tool]
LOCAL_TOOLS: dict[str, LocalBuilder] = {}


def secret_names(tools: Sequence[Mapping[str, Any]]) -> list[str]:
    """The secrets the frozen tools use (resolved and masked by the engine like every secret)."""
    from openartifact.agents import local_tools

    names: list[str] = []
    for tool in tools:
        config = tool.get("config") or {}
        if tool.get("kind") in (NodeKind.MCP_TOOL, NodeKind.GITHUB_TOOL, *search_tools.PROVIDERS):
            found = [str(config.get("secret") or "").strip()]
        else:
            found = local_tools.secret_names(str(tool.get("kind")), config)
        names.extend(n for n in found if n and n not in names)
    return names


@asynccontextmanager
async def open_toolbox(
    tools: Sequence[Mapping[str, Any]], context: ToolContext
) -> AsyncIterator[Toolbox]:
    """The toolbox of the frozen ``tools``, with the MCP servers connected for the time of the block."""
    from openartifact.agents import local_tools  # registers the local builders

    del local_tools
    boxes: list[Toolbox] = []
    context = replace(
        context,
        result_limit=lambda: boxes[0].result_limit_bytes if boxes else TOOL_RESULT_LIMIT_BYTES,
    )
    async with AsyncExitStack() as stack:
        built: list[Tool] = []
        notes: list[str] = []
        live: list[Callable[[], list[str]]] = []
        for frozen in tools:
            config = frozen.get("config") or {}
            label, prefix = str(frozen.get("name") or "tool"), str(frozen.get("tool_name") or "")
            kind = str(frozen.get("kind"))
            if kind in search_tools.PROVIDERS:
                found_web, web_notes = await _open_web_tool(
                    stack, search_tools.PROVIDERS[kind], frozen, context
                )
                built.extend(found_web)
                notes.extend(web_notes)
                continue
            if kind in (NodeKind.MCP_TOOL, NodeKind.GITHUB_TOOL):
                secret = str(config.get("secret") or "").strip()
                github = kind == NodeKind.GITHUB_TOOL
                try:
                    with recording_retries() as opening:
                        server = await stack.enter_async_context(
                            open_mcp(
                                _github_mcp_config(config) if github else config,
                                context.secrets.get(secret) if secret else None,
                                allow_private=context.allow_private_networks
                                if github
                                else bool(config.get("allow_private"))
                                and context.allow_private_networks,
                                # GitHub's server enforces read-only itself when asked; the tools it marks as changing are also left out
                                headers=_github_mcp_headers(config) if github else None,
                                # GitHub: held to reading unless Allow writes; any other server: Read tools only (SA-16), where a
                                # tool must announce itself as read only to be offered at all
                                read_only=(github and not config.get("allow_write"))
                                or (not github and config.get("read_only") is True),
                                strict=not github,
                                label=label,
                            )
                        )
                except McpToolError as error:
                    raise ToolboxError(_named(label, error)) from None
                notes.extend(f"Tool {label}: {retry_text(event)}" for event in opening)
                # find_files is a tool of the node, not of the server: a node that names it is not missing a tool
                missing = [
                    n for n in server.missing if not (github and n == github_scope.FIND_FILES)
                ]
                if missing:
                    notes.append(f"Tool {label}: the server has no tool named {', '.join(missing)}")
                if server.held_back:
                    notes.append(
                        f"Tool {label}: {', '.join(server.held_back)} not offered (it changes something and Allow writes is off)"
                    )
                if github:
                    found_github, github_notes, copies = _github_tools(
                        server,
                        frozen,
                        context,
                        label,
                        context.secrets.get(secret) if secret else None,
                    )
                    built.extend(found_github)
                    notes.extend(github_notes)
                    if copies is not None:
                        stack.callback(
                            copies.close
                        )  # the run ends, fails or is stopped: the copies go with it
                        live.append(lambda copies=copies, label=label: copies.notes(label))  # type: ignore[misc]
                    continue
                for offered in server.tools:
                    built.append(
                        Tool(
                            offered.name,
                            offered.description,
                            offered.input_schema,
                            _mcp_call(server.call, offered.name),
                            writes=not offered.read_only,  # a tool the server does not announce as read only changes something
                            prefix=prefix,
                            node_id=str(frozen.get("node_id") or ""),
                            node_name=label,
                        )
                    )
                continue
            if kind == NodeKind.OPENARTIFACT_TOOL:
                from openartifact.agents.board_toolbox import board_tools

                gateway = getattr(context.limits, "board", None)
                board = (
                    gateway(
                        run=getattr(context.view, "execution_id", None), agent=context.agent_name
                    )
                    if callable(gateway)
                    else None
                )
                if board is None:
                    raise ToolboxError(f"Tool {label}: the board tools are not available here")
                from openartifact import database
                from openartifact.agents.tool_slot import ToolEnv

                found, found_notes = board_tools(
                    frozen,
                    board,
                    prefix=default_tool_name(label),
                    label=label,
                    surface="agents",
                    env=ToolEnv(
                        "agents",
                        context.agent_name or "agent",
                        database.new_session,
                        getattr(context.view, "execution_id", None),
                    ),
                )
                built.extend(found)
                notes.extend(found_notes)
                continue
            builder = LOCAL_TOOLS.get(kind)
            if builder is None:
                raise ToolboxError(f"Tool {label}: a {kind} cannot be used by an agent")
            try:
                tool = builder(frozen, context)
            except ValueError as error:
                raise ToolboxError(f"Tool {label}: {error}") from None
            tool.prefix = default_tool_name(
                label
            )  # its own name is the Tool name; on a clash the node's goes in front
            tool.node_id, tool.node_name = str(frozen.get("node_id") or ""), label
            built.append(tool)
        values = [v for v in context.secrets.values() if v]
        box = Toolbox(
            built,
            mask=(lambda text: mask_text(text, values)) if values else None,
            notes=notes,
            dry_run=context.dry_run,
            live_notes=live,
        )
        boxes.append(box)
        yield box


#: Where the GitHub MCP node connects: GitHub's own MCP server (the node has no address setting).
GITHUB_MCP_URL = "https://api.githubcopilot.com/mcp/"


def _github_mcp_config(config: Mapping[str, Any]) -> dict[str, Any]:
    """The settings of an MCP connection for a GitHub MCP node: the fixed address and the node's *Tools to include*."""
    return {
        "url": GITHUB_MCP_URL,
        "tools_mode": config.get("tools_mode") or "all",
        "tool_names": config.get("tool_names") or "",
        "timeout_seconds": config.get("timeout_seconds") or 60,
    }


def _github_mcp_headers(config: Mapping[str, Any]) -> dict[str, str]:
    """What GitHub's server needs to hold the connection to reading: it then offers and runs read tools only."""
    return {} if config.get("allow_write") else {"X-MCP-Readonly": "true"}


async def _open_web_tool(
    stack: AsyncExitStack,
    provider: search_tools.SearchProvider,
    frozen: Mapping[str, Any],
    context: ToolContext,
) -> tuple[list[Tool], list[str]]:
    """The tools of a web research node (ADR-117): the provider's hosted MCP server, the key as the bearer token, only the tools the
    provider lists, their arguments bounded by the node, their answers marked as content from the internet."""
    config = frozen.get("config") or {}
    label, prefix = str(frozen.get("name") or "tool"), str(frozen.get("tool_name") or "")
    secret = str(config.get("secret") or "").strip()
    token = context.secrets.get(secret) if secret else None
    if not token:
        raise ToolboxError(f"Tool {label}: no credential is chosen, or its value is not available")
    try:
        with recording_retries() as opening:
            server = await stack.enter_async_context(
                open_mcp(
                    search_tools.mcp_config(provider, config),
                    token,
                    allow_private=context.allow_private_networks,  # the address is the provider's own; the operator's switch decides, as for GitHub
                    label=label,
                )
            )
    except McpToolError as error:
        raise ToolboxError(_named(label, error)) from None
    limit = int(config.get("size_limit") or search_tools.DEFAULT_SIZE_LIMIT)
    built: list[Tool] = []
    roles: set[str] = set()
    for offered in server.tools:
        web = provider.tool_for(offered.name)
        if web is None or web.role in roles:
            continue  # the other spelling of a tool already offered
        roles.add(web.role)
        built.append(
            Tool(
                offered.name,
                offered.description,
                search_tools.offered_schema(offered.input_schema, web, config),
                search_tools.web_run(provider, web, config, server.call, offered.name, limit),
                writes=False,
                prefix=prefix,
                node_id=str(frozen.get("node_id") or ""),
                node_name=label,
            )
        )
    notes = [f"Tool {label}: {retry_text(event)}" for event in opening]
    notes += [
        f"Tool {label}: the server has no {role} tool"
        for role in ("search", "read")
        if role not in roles
    ]
    return built, notes


def _named(label: str, error: McpToolError) -> str:
    """The failure of a tool server with the name of its tool node in front (once)."""
    return error.message if error.tool else f"Tool {label}: {error.message}"


def _github_tools(
    server: McpServer,
    frozen: Mapping[str, Any],
    context: ToolContext,
    label: str,
    token: str | None,
) -> tuple[list[Tool], list[str], github_copy.Copies | None]:
    """The tools of a GitHub MCP node (ADR-165): each of the server's tools behind what reads owner and repository, with the repository the
    node holds (its settings may name a field of the run's card) taken out of what the model is told. Unless the node's *Local copy* is
    off (or the run has no place for copies), code is read from a throw-away copy of the repository (ADR-166): the copies the node
    makes are returned so that the toolbox removes them when the run is over."""
    config = frozen.get("config") or {}
    view = context.view
    fixed = github_scope.bound_repository(config, view.render if view is not None else str)
    ask = _hidden_call(server)
    login = github_scope.Login(ask)
    limits = github_scope.Limits.of(config)
    key = github_scope.token_key(token)
    copies = (
        github_copy.Copies(
            context.copy_root,
            token,
            base_url=github_copy.API_BASE,
            allow_private=context.allow_private_networks,
        )
        if context.copy_root is not None and config.get("local_copy", True) is not False
        else None
    )
    built: list[Tool] = []
    for offered in server.tools:
        takes = github_scope.takes_repository(offered.input_schema)
        tool = github_scope.GithubTool(
            offered.name,
            server.call,
            ask,
            takes_repository=takes,
            login=login,
            fixed=fixed,
            budget=github_scope.BUDGET,
            key=key,
            limits=limits,
            copies=copies,
        )
        schema, description = github_scope.offered_schema(
            offered.input_schema,
            offered.description,
            fixed,
            takes_repository=takes,
            scoped=tool.scoped,
        )
        built.append(
            Tool(
                offered.name,
                description,
                schema,
                tool.run,
                writes=not offered.read_only,  # a tool the server does not announce as read only changes something
                prefix=str(frozen.get("tool_name") or ""),
                node_id=str(frozen.get("node_id") or ""),
                node_name=label,
            )
        )
    if (
        copies is not None
        and any(t.name == "get_file_contents" for t in built)
        and includes(github_scope.FIND_FILES, _github_mcp_config(config))
    ):
        built.append(_find_files_tool(frozen, label, fixed, copies, ask, login))
    notes = [f"Tool {label}: {fixed.problem}"] if fixed is not None and fixed.problem else []
    return built, notes, copies


#: What the model is told about ``find_files``, the one tool the node adds (ADR-166): the owner and the repository are described as the
#: server describes them for its own tools.
_FIND_FILES = (
    "Find the files of a repository by their path. The pattern is a glob: `*.css` finds every CSS file, `src/**/*.py` every Python "
    "file below src, `Makefile` the file of that name anywhere. A pattern without a slash is matched against the file name only; "
    "case does not matter. Answers at most 100 paths. Reads a local copy of the repository, not GitHub."
)


def _find_files_tool(
    frozen: Mapping[str, Any],
    label: str,
    fixed: github_scope.Bound | None,
    copies: github_copy.Copies,
    ask: Callable[[str, Mapping[str, Any]], Awaitable[str]],
    login: github_scope.Login,
) -> Tool:
    server_schema = {
        "type": "object",
        "properties": {
            "owner": {"type": "string", "description": "Repository owner (user or organisation)"},
            "repo": {"type": "string", "description": "Repository name"},
            "pattern": {
                "type": "string",
                "description": "The glob on the path, e.g. *.css or src/**/*.py",
            },
        },
        "required": ["owner", "repo", "pattern"],
    }

    async def refuse(name: str, arguments: Mapping[str, Any]) -> str:
        return f"Error: the tool {name} is answered from the local copy only"

    tool = github_scope.GithubTool(
        github_scope.FIND_FILES,
        refuse,
        ask,
        takes_repository=True,
        login=login,
        fixed=fixed,
        copies=copies,
    )
    schema, description = github_scope.offered_schema(
        server_schema, _FIND_FILES, fixed, takes_repository=True
    )
    return Tool(
        github_scope.FIND_FILES,
        description,
        schema,
        tool.run,
        writes=False,  # it only reads
        prefix=str(frozen.get("tool_name") or ""),
        node_id=str(frozen.get("node_id") or ""),
        node_name=label,
    )


def _hidden_call(server: McpServer) -> Callable[[str, Mapping[str, Any]], Awaitable[str]]:
    """What the GitHub node asks of the server on its own account: only the reads of ``github_scope.HIDDEN_READS``."""

    async def ask(name: str, arguments: Mapping[str, Any]) -> str:
        if name not in github_scope.HIDDEN_READS:
            return f"Error: the node does not ask for {name}"
        return await server.call_hidden(name, arguments)

    return ask


def _mcp_call(call: Callable[[str, Mapping[str, Any]], Awaitable[str]], name: str) -> Run:
    async def run(arguments: dict[str, Any]) -> str:
        return await call(name, arguments)

    return run
