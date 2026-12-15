"""The executors of execution nodes: what the engine does when a run reaches a node of an action definition.

An executor is an async function ``(node, limits) -> NodeResult`` registered for a kind of node
(:func:`register_executor`), the same way a node type is registered. The engine looks the kind up,
runs it, stores the result (a step of the run, see ``RunNodeResult``) and leaves the node by the port
that matches the outcome: *On Pass* or *On Fail* for kinds with ``by_outcome``, *Next* for the rest, or
by the port the result names itself (``NodeResult.port``: the If and Switch nodes choose their branch).
Triggers and outputs have no executor: the engine handles them itself (start and end of a definition).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from openartifact.agents import github_copy
from openartifact.agents import tools as agent_tools
from openartifact.agents.handover import HandoverSink
from openartifact.agents.mcp_client import McpToolError
from openartifact.agents.runtime import run_node as run_agent_node
from openartifact.agents.runtimes import is_external
from openartifact.comments.schemas import Author
from openartifact.config import Settings
from openartifact.credentials.refs import (
    SecretReferenceError,
    mask_data,
    mask_text,
    names_in,
    parse_name_lines,
)
from openartifact.credentials.store import SecretResolveError
from openartifact.engine import external_runner
from openartifact.engine.agent_output import attach_output_file
from openartifact.engine.agent_turns import TurnLog, TurnStore
from openartifact.engine.artifact_runner import ArtifactsGateway, CommentsGateway, run_artifact
from openartifact.engine.branching import evaluate_if, evaluate_switch
from openartifact.engine.code_runner import CodeLimits, LocalRuntime, execute
from openartifact.engine.context import DATA_LEFT_OUT, INPUTS_LIMIT_BYTES, ContextError, RunView
from openartifact.engine.context_builder import CardsGateway, run_context
from openartifact.engine.fields import run_set
from openartifact.engine.github_runner import run_github
from openartifact.engine.http_runner import run_http
from openartifact.engine.lists import (
    KEPT_IN_CONTEXT_BYTES,
    ListError,
    join_items,
    joined_limits,
    parse_list,
    unescape,
)
from openartifact.engine.loops import run_for_each, run_repeat
from openartifact.engine.postgres_runner import run_postgres
from openartifact.engine.results import FileLimits, NodeResult, failed
from openartifact.engine.script_runner import (
    SCRIPT_REQUIRES_RUNNER,
    SCRIPTS_DISABLED_REASON,
    ScriptResultError,
    execute_script,
    resolve_input_files,
)
from openartifact.engine.script_values import bind_values, check_declared, declared, with_values
from openartifact.engine.sqlite_runner import (
    APP_CONTENT_SOURCE,
    APP_SOURCE,
    DataSource,
    application_source,
    content_source,
    run_sqlite,
)
from openartifact.engine.wait_runner import run_wait_children
from openartifact.engine.workbench import Workbench
from openartifact.engine.workbench_runner import run_workbench
from openartifact.logging_config import masked_in_logs
from openartifact.models import NodeKind
from openartifact.runtime import file_paths
from openartifact.runtime.base import ExecutionRuntime, Job
from openartifact.runtime.policy import OperatorLimits, PolicyError, policy_for
from openartifact.runtime.sandbox import SandboxRuntime

logger = logging.getLogger(__name__)

OPEN_MODE_CODE_REASON = (
    "Execute Command nodes need OPENARTIFACT_API_TOKEN: the application is open without it"
)
OPEN_MODE_SCRIPT_REASON = (
    "Code nodes need OPENARTIFACT_API_TOKEN: the application is open without it"
)
#: The reason of an Execute Command node (and the Execute Command Tool of an agent) while the instance has them switched off.
CODE_DISABLED_REASON = (
    "Execute Command nodes are switched off on this instance: set OPENARTIFACT_CODE_NODES_ENABLED=true "
    "in the environment and restart to switch them on"
)

#: Gives the values of secrets by name; raises :class:`SecretResolveError`.
SecretResolver = Callable[[Sequence[str]], Awaitable[dict[str, str]]]


@dataclass(frozen=True)
class Limits:
    """The settings the executors depend on (taken from :class:`~openartifact.config.Settings`)."""

    code_nodes_enabled: bool = True
    #: Whether Code nodes (kind ``script``, ADR-118) run: ``OPENARTIFACT_CODE_SCRIPTS_ENABLED``; they also need the sandbox runtime.
    code_scripts_enabled: bool = True
    code_output_limit_bytes: int = 65536
    http_response_limit_bytes: int = 1024 * 1024
    http_allow_private_networks: bool = False
    code: CodeLimits = field(default_factory=CodeLimits)
    #: Where a node's secrets come from (the credential store); ``None``: no secret can be used.
    secrets: SecretResolver | None = None
    #: Open mode (no API token) without the explicit opt-in: Code nodes must not run, because anyone who
    #: reaches the port could write one. ``from_settings`` decides; the default keeps unit tests simple.
    code_blocked_in_open_mode: bool = False
    #: The operator's half of the permission for an LLM provider on a private network (the other half
    #: is the provider's own ``allow_private``). Independent of ``http_allow_private_networks``.
    llm_allow_private_networks: bool = False
    #: The comments of artifacts, for the Artifact node (ADR-055); ``None``: the node fails.
    comments: CommentsGateway | None = None
    #: The parent, children, siblings and earlier executions of a card, for the Build Context node (ADR-078); ``None``: those sources fail.
    cards: CardsGateway | None = None
    #: The settings of a credential that are no secret, by its name (the address of a GitHub server); ``None``: none.
    credential_settings: Callable[[str], Awaitable[dict[str, str]]] | None = None
    #: The SQLite databases a SQLite node may read, by name (``engine/sqlite_runner.py``, ADR-068): the application's own
    #: (``app``, through the ``v_guard_*`` views); an extension adds more.
    data_sources: Mapping[str, DataSource] = field(default_factory=dict)
    #: Told what a running node does that others may want to see (``agent.tool_call``: the event type and its data); the
    #: application hands it to the event bus. ``None``: nobody listens.
    publish: Callable[[str, dict[str, Any]], object] | None = None
    #: CPUs a job may use and whether a node may ask for network (``OPENARTIFACT_CODE_CPU_LIMIT``, ``..._NETWORK_ALLOWED``).
    code_cpus: float = 1.0
    code_network_allowed: bool = False
    #: Whether the job of an external coding agent may ask for network (``OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED``, ADR-116): a
    #: switch of its own, separate from the one of Execute Command.
    external_agents_network_allowed: bool = False
    #: The branch names no node moves or deletes (``OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES``): the Branch writes of the GitHub node read it (ADR-104).
    protected_branches: tuple[str, ...] = ()
    #: The Unix socket of the relay (``OPENARTIFACT_RELAY_SOCKET``, ADR-184) and the seconds a run's token outlives the job's time limit
    #: (``OPENARTIFACT_RELAY_DEADLINE_GRACE_SECONDS``). Empty socket: the relay is off, and an external agent with a maintained provider is refused.
    relay_socket: str = ""
    relay_deadline_grace_seconds: int = 120
    #: Where Execute Command and its tool run (ADR-113). ``from_settings`` chooses by ``OPENARTIFACT_CODE_RUNTIME`` (the sandbox
    #: by default); a ``Limits()`` made by hand (unit tests) runs the code as a child of this process.
    runtime: ExecutionRuntime = field(default_factory=LocalRuntime)
    #: Writes the security event of each run of code (``SecurityLog.record``, WP-06); ``None``: nobody records.
    audit: Callable[..., Awaitable[None]] | None = None
    #: The board tools an agent's OpenArtifact MCP node calls (``api/board_tools.py``, ADR-079): gives the tools when a run
    #: needs them (the services do not exist yet when the engine is made); ``None``: such a node fails before its first request.
    board: Callable[..., object] | None = None
    #: The limits of the files a Code node returns and of the input files it opens (ADR-119).
    files: FileLimits = field(default_factory=FileLimits)
    #: The artifacts as the Artifact node changes them (``tasks/node_gateway.py``, ADR-111): gives the gateway when a node needs it
    #: (the artifact service comes after the engine); ``None``: the node's artifact operations fail.
    artifacts: Callable[[], ArtifactsGateway] | None = None
    #: The files a Workbench node keeps for the card (``engine/workbench.py``, ADR-123); ``None``: the node fails.
    workbench: Workbench | None = None
    #: Where the rounds of an agent step are written while it works (``engine/agent_turns.py``, card #430); ``None``: the step keeps them itself.
    turns: TurnStore | None = None
    #: Where a GitHub MCP node of an agent keeps its throw-away copies of repositories for a run (ADR-166); ``None``: it keeps none and
    #: asks GitHub for everything, as a ``Limits()`` made by hand (unit tests) does.
    github_copies: Path | None = None
    #: The most the inputs of one action or pipeline may be together (``OPENARTIFACT_RUN_INPUTS_MAX_BYTES``; ``context.INPUTS_LIMIT_BYTES`` by default).
    inputs_max_bytes: int = INPUTS_LIMIT_BYTES
    #: How far the children of a card are, ``(done, total)`` by the rules of the lanes (``tasks/wakes.py``, ADR-182): what the node *Wait for children* reads;
    #: ``None``: the node fails.
    children_progress: Callable[[str], Awaitable[tuple[int, int]]] | None = None

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        secrets: SecretResolver | None = None,
        comments: CommentsGateway | None = None,
        credential_settings: Callable[[str], Awaitable[dict[str, str]]] | None = None,
        publish: Callable[[str, dict[str, Any]], object] | None = None,
        cards: CardsGateway | None = None,
        board: Callable[..., object] | None = None,
        artifacts: Callable[[], ArtifactsGateway] | None = None,
        audit: Callable[..., Awaitable[None]] | None = None,
        workbench: Workbench | None = None,
        turns: TurnStore | None = None,
        children_progress: Callable[[str], Awaitable[tuple[int, int]]] | None = None,
    ) -> Limits:
        return cls(
            settings.code_nodes_enabled,
            settings.code_scripts_enabled,
            settings.code_output_limit_bytes,
            settings.http_response_limit_bytes,
            settings.http_allow_private_networks,
            CodeLimits(
                settings.code_memory_limit_mb,
                settings.code_process_limit,
                settings.code_file_size_limit_mb,
                settings.code_open_files_limit,
            ),
            secrets,
            code_blocked_in_open_mode=not settings.api_token
            and not settings.code_nodes_without_token,
            llm_allow_private_networks=settings.llm_allow_private_networks,
            comments=comments,
            cards=cards,
            credential_settings=credential_settings,
            data_sources={
                APP_SOURCE: application_source(settings.data_dir / settings.database_filename),
                APP_CONTENT_SOURCE: content_source(settings.data_dir / settings.database_filename),
            },
            publish=publish,
            board=board,
            code_cpus=settings.code_cpu_limit,
            code_network_allowed=settings.code_network_allowed,
            external_agents_network_allowed=settings.external_agents_network_allowed,
            protected_branches=settings.external_agents_protected_branch_list,
            relay_socket=settings.relay_socket,
            relay_deadline_grace_seconds=settings.relay_deadline_grace_seconds,
            runtime=SandboxRuntime(settings.code_runner_socket)
            if settings.code_runtime == "sandbox"
            else LocalRuntime(),
            audit=audit,
            artifacts=artifacts,
            workbench=workbench,
            turns=turns,
            github_copies=settings.data_dir / github_copy.FOLDER,
            inputs_max_bytes=settings.run_inputs_max_bytes,
            children_progress=children_progress,
            files=FileLimits(
                settings.run_files_max_count,
                settings.run_files_max_file_bytes,
                settings.run_files_max_node_bytes,
                settings.run_files_max_execution_bytes,
                settings.script_input_max_bytes,
            ),
        )


def operator_limits(limits: Limits) -> OperatorLimits:
    """What the operator allows every job (the policy's side of the instance, ADR-113)."""
    return OperatorLimits(
        memory_mb=limits.code.memory_mb,
        processes=limits.code.processes,
        file_mb=limits.code.file_mb,
        open_files=limits.code.open_files,
        cpus=limits.code_cpus,
        output_bytes=limits.code_output_limit_bytes,
        network_allowed=limits.code_network_allowed,
        external_network_allowed=limits.external_agents_network_allowed,
    )


class Executor(Protocol):
    """``(node, limits, view)``: ``view`` is what the node may read of its run (the context)."""

    def __call__(
        self, node: dict[str, Any], limits: Limits, view: RunView | None = None
    ) -> Awaitable[NodeResult]: ...


@dataclass(frozen=True)
class Registered:
    run: Executor
    #: Leave by On Pass / On Fail (True) or by the single *Next* output (False).
    by_outcome: bool = True


EXECUTORS: dict[str, Registered] = {}


def register_executor(kind: NodeKind | str, run: Executor, *, by_outcome: bool = True) -> None:
    """Make the engine able to run nodes of ``kind``."""
    EXECUTORS[kind] = Registered(run, by_outcome)


async def _resolve(names: list[str], limits: Limits) -> dict[str, str]:
    """The values of the secrets a node uses (executor-side, so snapshots only ever hold names)."""
    if not names:
        return {}
    if limits.secrets is None:
        raise SecretResolveError("Secrets are not available")
    return await limits.secrets(names)


def _masked(result: NodeResult, values: dict[str, str]) -> NodeResult:
    """The result with every form of every used secret value replaced by ``***``."""
    used = list(values.values())
    if not used:
        return result
    result.output = mask_text(result.output, used)
    if result.reason is not None:
        result.reason = mask_text(result.reason, used)
    if result.data is not None:
        result.data = mask_data(result.data, used)
    if result.variables is not None:
        result.variables = mask_data(result.variables, used)
    if result.detail is not None:
        result.detail = mask_data(result.detail, used)
    for (
        _,
        other,
    ) in result.recorded:  # what the node handed over is masked like the rest of its result
        _masked(other, values)
    return result


async def _with_secrets(
    names: list[str], limits: Limits, run: Callable[[dict[str, str]], Awaitable[NodeResult]]
) -> NodeResult:
    """Run a node with the values of ``names``; whatever it returns or raises is masked."""
    try:
        values = await _resolve(names, limits)
    except SecretResolveError as error:
        return failed(str(error), kind="credentials_missing")
    with masked_in_logs(values.values()):
        try:
            result = await run(values)
        except (
            McpToolError
        ) as error:  # its message is made for people and never holds the token: the reason is told
            result = failed(error.message, kind="unavailable")
        except Exception as error:  # the text of an exception may hold a URL or an echoed value
            result = failed(f"The node failed ({type(error).__name__})", kind="unknown")
        return _masked(result, values)


async def _code(node: dict[str, Any], limits: Limits, view: RunView | None = None) -> NodeResult:
    if not limits.code_nodes_enabled:
        return failed(CODE_DISABLED_REASON, kind="permission_denied")
    if limits.code_blocked_in_open_mode:
        return failed(OPEN_MODE_CODE_REASON, kind="permission_denied")
    config = node["config"]
    try:
        names = parse_name_lines(str(config.get("secrets") or ""))
    except SecretReferenceError as error:
        return failed(str(error), kind="invalid_input")
    try:
        policy = policy_for(NodeKind.CODE.value, config, operator_limits(limits), tuple(names))
    except PolicyError as error:
        return failed(error.message, kind=error.kind)

    async def run(values: dict[str, str]) -> NodeResult:
        job = Job(
            policy,
            str(config.get("code") or ""),
            (view or RunView()).context_file(),
            values,
            str(node.get("id") or ""),
        )
        return await execute(job, limits.runtime, limits.audit)

    return _note_left_out(_note_variables(await _with_secrets(names, limits, run), config), view)


async def _script(node: dict[str, Any], limits: Limits, view: RunView | None = None) -> NodeResult:
    """The Code node (ADR-118): Python in a job of the sandbox with no network, no secrets and no workspace; never anywhere else."""
    if not limits.code_scripts_enabled:
        return failed(SCRIPTS_DISABLED_REASON, kind="permission_denied")
    if limits.code_blocked_in_open_mode:
        return failed(OPEN_MODE_SCRIPT_REASON, kind="permission_denied")
    if limits.runtime.name != "sandbox":
        return failed(SCRIPT_REQUIRES_RUNNER, kind="unavailable")
    config = node["config"]
    try:
        policy = policy_for(NodeKind.SCRIPT.value, config, operator_limits(limits))
    except PolicyError as error:
        return failed(error.message, kind=error.kind)
    try:
        inputs = resolve_input_files(config.get("input_files"), view or RunView(), limits.files)
    except ScriptResultError as error:
        return failed(str(error), kind="invalid_input")
    try:
        values = bind_values(config, view or RunView())
        outputs = declared(config, "output_values")
        out_files = file_paths.parse_output_lines(str(config.get("output_files") or ""))
    except (ScriptResultError, file_paths.FilePathError) as error:
        return failed(str(error), kind="invalid_input")
    job = Job(
        policy,
        str(config.get("code") or ""),
        with_values((view or RunView()).context_file(), values),
        {},
        str(node.get("id") or ""),
        input_files=inputs,
    )
    result = await execute_script(
        job, limits.runtime, policy.limits.output_bytes, limits.audit, limits.files
    )
    return _note_left_out(check_declared(result, outputs, out_files), view)


def _note_left_out(result: NodeResult, view: RunView | None) -> NodeResult:
    """A failing code node says which carried results have no data here (they were too large to be carried and the execution that kept them is gone): its own
    failure is then most likely a read of that data, and the engine can tell why it is not there."""
    names = view.context.left_out_data() if view is not None else []
    if result.outcome == "fail" and names:
        listed = ", ".join(f'"{name}"' for name in names)
        note = f"Note: the data of {listed} is missing in the context: {DATA_LEFT_OUT}"
        # the note comes first: a reason is cut at its limit
        result.reason = f"{note}; {result.reason}" if result.reason else note
        result.__post_init__()
    return result


def _note_variables(result: NodeResult, config: dict[str, Any]) -> NodeResult:
    """A passing node's reason says where its variables differ from ``sets_variables`` (a hint only)."""
    declared = {line.strip() for line in str(config.get("sets_variables") or "").splitlines()}
    declared.discard("")
    if result.outcome != "pass" or not declared:
        return result
    notes = [f"undeclared variable '{n}'" for n in sorted(set(result.variables or {}) - declared)]
    notes += [
        f"declared variable '{n}' was not set"
        for n in sorted(declared - set(result.variables or {}))
    ]
    if notes:
        result.reason = "; ".join(notes)
        result.__post_init__()
    return result


async def _http(node: dict[str, Any], limits: Limits, view: RunView | None = None) -> NodeResult:
    config = node["config"]
    try:
        names = names_in(*(str(config.get(k) or "") for k in ("url", "headers", "body")))
    except SecretReferenceError as error:
        return failed(str(error), kind="invalid_input")

    async def run(values: dict[str, str]) -> NodeResult:
        return await run_http(
            config,
            response_limit_bytes=limits.http_response_limit_bytes,
            allow_private_networks=limits.http_allow_private_networks,
            secrets=values,
            view=view,
        )

    return await _with_secrets(names, limits, run)


async def _postgres(
    node: dict[str, Any], limits: Limits, view: RunView | None = None
) -> NodeResult:
    """One SQL statement on the database of the secret's URL (``engine/postgres_runner.py``, ADR-041). The
    URL is resolved here, like every secret, so the result is masked for it and the snapshot only holds
    the secret's name."""
    config = node["config"]
    secret = str(config.get("secret") or "").strip()
    if not secret:
        return failed("No secret with the connection URL is set", kind="credentials_missing")
    try:
        names = parse_name_lines(secret)
    except SecretReferenceError as error:
        return failed(str(error), kind="invalid_input")

    async def run(values: dict[str, str]) -> NodeResult:
        return await run_postgres(
            config,
            values[secret],
            view=view,
            operator_allows_private=limits.http_allow_private_networks,
        )

    return await _with_secrets(names, limits, run)


async def _sqlite(node: dict[str, Any], limits: Limits, view: RunView | None = None) -> NodeResult:
    """One read-only SQL statement on a data source of the application (``engine/sqlite_runner.py``, ADR-068): only through the
    listed views, never a change."""
    return await run_sqlite(node["config"], limits.data_sources, view=view)


async def _github(node: dict[str, Any], limits: Limits, view: RunView | None = None) -> NodeResult:
    """One call of GitHub's API (``engine/github_runner.py``, ADR-041). The token is the value of the secret the
    node names (none: public data); it is resolved here, like every secret."""
    config = node["config"]
    secret = str(config.get("secret") or "").strip()
    try:
        names = parse_name_lines(secret) if secret else []
    except SecretReferenceError as error:
        return failed(str(error), kind="invalid_input")

    # the address of the GitHub server is kept with the credential, not in the node (a value stored in an older node is not used)
    base = (
        (await limits.credential_settings(secret)).get("base_url", "")
        if secret and limits.credential_settings
        else ""
    )
    config = {**config, "api_url": base}

    async def run(values: dict[str, str]) -> NodeResult:
        return await run_github(
            config,
            token=values.get(secret) if secret else None,
            view=view,
            operator_allows_private=limits.http_allow_private_networks,
            response_limit_bytes=limits.http_response_limit_bytes,
            protected_branches=limits.protected_branches,
        )

    return await _with_secrets(names, limits, run)


async def _artifact(
    node: dict[str, Any], limits: Limits, view: RunView | None = None
) -> NodeResult:
    """Read or write the comments of the run's own artifact (ADR-055), or create, change, archive or delete an artifact (ADR-111)
    (``engine/artifact_runner.py``); no secret."""
    return await run_artifact(
        node["config"],
        node_name=str(node["name"]),
        view=view or RunView(),
        gateway=limits.comments,
        author_factory=Author,
        artifacts=limits.artifacts() if limits.artifacts else None,
        node_id=str(node.get("id") or ""),
        files=limits.files,
    )


async def _workbench(
    node: dict[str, Any], limits: Limits, view: RunView | None = None
) -> NodeResult:
    """Keep, remove, list or read the text files of the run's own card (``engine/workbench_runner.py``, ADR-123); no secret is involved."""
    return await run_workbench(
        node["config"],
        node_name=str(node["name"]),
        node_id=str(node.get("id") or ""),
        view=view or RunView(),
        workbench=limits.workbench,
    )


async def _context(node: dict[str, Any], limits: Limits, view: RunView | None = None) -> NodeResult:
    """Build the package of the node's sources within its size limit (``engine/context_builder.py``, ADR-078); no secret."""
    return await run_context(
        node["config"], view=view or RunView(), cards=limits.cards, comments=limits.comments
    )


async def _timer(node: dict[str, Any], limits: Limits, view: RunView | None = None) -> NodeResult:
    seconds = node["seconds"] or 0
    if (
        view is not None and view.dry_run
    ):  # a dry run does not wait (ADR-086): the step says how long it would have
        return NodeResult(
            "pass",
            reason=f"Dry run: would have waited {seconds} s",
            data={"dry_run": True, "would_have": f"waited {seconds} s", "skipped_seconds": seconds},
        )
    started = time.monotonic()
    await asyncio.sleep(seconds)
    return NodeResult("pass", reason=f"Waited {seconds} s", duration=time.monotonic() - started)


async def _wait_children(
    node: dict[str, Any], limits: Limits, view: RunView | None = None
) -> NodeResult:
    """Wait for children: the check of the setting; the engine ends the run or lets it pass (``engine/wait_runner.py``, ADR-182); no secret is involved."""
    return run_wait_children(node["config"])


async def _if(node: dict[str, Any], limits: Limits, view: RunView | None = None) -> NodeResult:
    return evaluate_if(node["config"], view or RunView())


async def _switch(node: dict[str, Any], limits: Limits, view: RunView | None = None) -> NodeResult:
    return evaluate_switch(node["config"], view or RunView())


async def _set(node: dict[str, Any], limits: Limits, view: RunView | None = None) -> NodeResult:
    """Edit Fields: variables from text and references (``engine/fields.py``); no secret is involved."""
    return run_set(
        node["config"],
        view or RunView(),
        limits.files,
        str(node.get("name") or "NAME"),
        str(node.get("id") or ""),
    )


async def _split_list(
    node: dict[str, Any], limits: Limits, view: RunView | None = None
) -> NodeResult:
    """Split List: the text of ``source`` as a list in ``data.items`` (``engine/lists.py``, card #237); no secret is involved."""
    view = view or RunView()
    config = node["config"]
    source = str(config.get("source") or "")
    if not source.strip():
        return failed("No source is set: say which text to split", kind="invalid_input")
    try:
        text = view.render(source)
        items = parse_list(text, str(config.get("mode") or "auto"), max_items=view.list_max_items)
    except ContextError as error:
        return failed(f"Field 'source': {error}", kind="invalid_input")
    except ListError as error:
        return failed(str(error), kind=error.kind)
    return NodeResult(
        "pass",
        output=f"{len(items)} item" + ("" if len(items) == 1 else "s"),
        data={"items": items, "count": len(items)},
    )


async def _join_list(
    node: dict[str, Any], limits: Limits, view: RunView | None = None
) -> NodeResult:
    """Join List: a list as one text, every item cut and fenced as asked (``engine/lists.py``, card #237); no secret is involved."""
    view = view or RunView()
    config = node["config"]
    source = str(config.get("list") or "")
    if not source.strip():
        return failed("No list is set: say which list to join", kind="invalid_input")
    notes: list[str] = []
    try:
        text = view.render(source)
        items = parse_list(text, "auto", max_items=view.list_max_items)
        item_limit, size_limit, notes = joined_limits(config)
        joined = join_items(
            items,
            field=str(config.get("field") or "").strip(),
            prefix=unescape(str(config.get("prefix") or "")),
            separator=unescape(str(config.get("separator", "\\n") or "")),
            item_limit=item_limit,
            size_limit=size_limit,
            on_overflow=str(config.get("on_overflow") or "fail"),
            fence=str(config.get("fence") or "untrusted"),
        )
    except ContextError as error:
        return failed(f"Field 'list': {error}", kind="invalid_input")
    except ListError as error:
        return failed("; ".join([str(error), *notes]), kind=error.kind)
    said = (["The text was cut (marked …[cut])"] if joined.cut else []) + notes
    return NodeResult(
        "pass",
        output=joined.text,
        data={"count": joined.count, "size_bytes": joined.size_bytes, "cut": joined.cut},
        reason="; ".join(said) or None,
        keep_bytes=min(size_limit, KEPT_IN_CONTEXT_BYTES),
    )


async def _for_each(
    node: dict[str, Any], limits: Limits, view: RunView | None = None
) -> NodeResult:
    """For Each: one visit of the loop, by where the walk came from (``engine/loops.py``, card #238); no secret is involved. It chooses its
    port itself (``each``, ``done``, ``fail``), so the engine neither retries it nor leaves it by On Pass."""
    return run_for_each(node, view or RunView())


async def _repeat(node: dict[str, Any], limits: Limits, view: RunView | None = None) -> NodeResult:
    """Repeat: one visit of the loop, by where the walk came from (``engine/loops.py``, card #239); no secret is involved. It chooses its
    port itself (``round``, ``limit``, ``fail``), so the engine neither retries it nor leaves it by On Pass."""
    return run_repeat(node, view or RunView())


def _agent_events(limits: Limits, view: RunView) -> Callable[[str, dict[str, Any]], None] | None:
    """What an agent node tells the application while it runs, with the artifact and the execution: ``agent.tool_call`` (a call of a
    tool node started or ended: the flow page shows the node working) and ``agent.turn`` (a request started or ended, with the start
    of the answer and the tokens: the flow page shows the rounds). Names, counts and states; never arguments or results."""
    if limits.publish is None or view.execution_id is None:
        return None
    publish = limits.publish

    def tell(event: str, data: dict[str, Any]) -> None:
        publish(
            f"agent.{event}", {"task_id": view.task_id, "execution_id": view.execution_id, **data}
        )

    return tell


def _note_handover_files(result: NodeResult) -> None:
    """Say in the step of an agent which texts of its handed over documents are files of their tool nodes (ADR-142, second pass): name, size and
    checksum in ``detail.handover_files``, and a note that names the reference that reads each."""
    listed = [
        {
            "node": str(other["name"]),
            "path": item.path,
            "size": len(item.content.encode("utf-8")),
            "sha256": hashlib.sha256(item.content.encode("utf-8")).hexdigest(),
        }
        for other, made in result.recorded
        for item in made.files
    ]
    if not listed:
        return
    result.detail = {**(result.detail or {}), "handover_files": listed}
    note = (
        "a text of a handed over document does not fit what the run keeps, so it is a file of the tool node: "
        + ", ".join(f"{f['path']} (${{node:{f['node']}.file:{f['path']}}})" for f in listed)
    )
    result.reason = f"{result.reason}; {note}" if result.reason else f"Note: {note}"


async def _agent(node: dict[str, Any], limits: Limits, view: RunView | None = None) -> NodeResult:
    """The node's agent asks its model, with the attached tools (see ``agents/runtime.py``). The key of
    the provider and the secrets of the tools are resolved here, like every secret, so the answer, the
    reason, the data and the detail (prompts, tool calls) are masked for them and the snapshot only ever
    holds their names."""
    frozen = node.get("agent")
    if isinstance(frozen, dict) and not frozen.get("error") and is_external(frozen.get("runtime")):
        return await _external_agent(node, frozen, limits, view)
    usable = isinstance(frozen, dict) and not frozen.get(
        "error"
    )  # else it fails before any request
    provider = frozen.get("provider") if usable and isinstance(frozen, dict) else None
    name = provider.get("secret_name") if isinstance(provider, dict) else None
    tools = (frozen.get("tools") or []) if usable and isinstance(frozen, dict) else []
    other = frozen.get("fallback_provider") if usable and isinstance(frozen, dict) else None
    other_name = other.get("secret_name") if isinstance(other, dict) else None
    try:
        names = (
            ([name] if name else [])
            + ([other_name] if other_name else [])
            + agent_tools.secret_names(tools)
        )
    except SecretReferenceError as error:
        return failed(str(error), kind="invalid_input")
    run_view = view or RunView()

    async def run(values: dict[str, str]) -> NodeResult:
        handovers = HandoverSink()  # the documents the node's Hand Over Tools accept (ADR-080)
        allowed_urls: set[str] = set()  # URLs discovered by Keenable search in this run
        context = agent_tools.ToolContext(
            values,
            limits.llm_allow_private_networks,
            limits=limits,
            view=run_view,
            handovers=handovers,
            dry_run=run_view.dry_run,
            agent_name=str(node.get("name") or "") or None,
            allowed_urls=allowed_urls,
            copy_root=limits.github_copies,
        )
        result = await run_agent_node(
            node,
            run_view,
            values.get(name) if name else None,
            fallback_api_key=values.get(other_name) if other_name else None,
            open_tools=lambda: agent_tools.open_toolbox(tools, context),
            comments=limits.comments,
            on_event=_agent_events(limits, run_view),
            turns=TurnLog(
                limits.turns,
                run_view.execution_id,
                str(node["id"]),
                secrets=list(values.values()),
                entry_chars=run_view.turn_entry_chars,
            )
            if limits.turns is not None and run_view.execution_id is not None and node.get("id")
            else None,
        )
        documents = handovers.documents()
        if documents:
            result.recorded = handovers.recorded()
            result.data = {**(result.data or {}), "handovers": documents}
            _note_handover_files(result)
        return attach_output_file(result, str(node.get("name") or ""), limits.files)

    return await _with_secrets(list(dict.fromkeys(names)), limits, run)


async def _external_agent(
    node: dict[str, Any], frozen: dict[str, Any], limits: Limits, view: RunView | None
) -> NodeResult:
    """The agent's runtime is a coding-agent CLI (ADR-116, addendum 2): the model key and the git token are resolved like every secret
    (so the result is masked for them), then the prompt goes to the CLI in a job of the runner (``engine/external_runner.py``)."""
    run_view = view or RunView()
    settings = frozen.get("settings") or {}
    # the key of a provider that is maintained in the application is read here like every secret (as an internal agent's is) and goes to the relay, never to the job
    provider = frozen.get("provider")
    maintained_secret = provider.get("secret_name") if isinstance(provider, dict) else None
    names = [
        n for n in (settings.get("ext_secret"), settings.get("git_secret"), maintained_secret) if n
    ]
    if (
        run_view.dry_run
    ):  # it clones, may push and spends tokens: a dry run says what it would have done
        what = external_runner.dry_run_text(node)
        return NodeResult(
            "pass",
            reason=f"Dry run: would have {what}",
            data={"dry_run": True, "would_have": what},
        )

    async def run(values: dict[str, str]) -> NodeResult:
        return await external_runner.run_external_node(
            node,
            run_view,
            values,
            runtime=limits.runtime,
            operator=operator_limits(limits),
            local=isinstance(limits.runtime, LocalRuntime),
            comments=limits.comments,
            credential_settings=limits.credential_settings,
            protected=limits.protected_branches,
            relay_socket=limits.relay_socket,
            relay_grace_seconds=limits.relay_deadline_grace_seconds,
        )

    return await _with_secrets(list(dict.fromkeys(names)), limits, run)


register_executor(NodeKind.CODE, _code)
register_executor(NodeKind.SCRIPT, _script)
register_executor(NodeKind.HTTP, _http)
register_executor(NodeKind.TIMER, _timer, by_outcome=False)
register_executor(NodeKind.IF, _if, by_outcome=False)
register_executor(NodeKind.SWITCH, _switch, by_outcome=False)
register_executor(NodeKind.AGENT, _agent)
register_executor(NodeKind.SET, _set)
register_executor(NodeKind.POSTGRES, _postgres)
register_executor(NodeKind.SQLITE, _sqlite)
register_executor(NodeKind.GITHUB, _github)
register_executor(NodeKind.ARTIFACT, _artifact)
register_executor(NodeKind.CONTEXT, _context)
register_executor(NodeKind.WORKBENCH, _workbench)
register_executor(NodeKind.SPLIT_LIST, _split_list)
register_executor(NodeKind.JOIN_LIST, _join_list)
register_executor(NodeKind.FOR_EACH, _for_each, by_outcome=False)
register_executor(NodeKind.REPEAT, _repeat, by_outcome=False)
register_executor(NodeKind.WAIT_CHILDREN, _wait_children)
