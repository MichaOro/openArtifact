"""``openartifact external``: the operator's commands for external coding agents (ADR-116), without a UI.

* ``external status``: whether the runner answers, whether the agent image is on the Docker host, what the tools volume holds and
  which version of the CLI is active.
* ``external install claude-code|opencode [--version X]``: an install job puts a fixed version into the tools volume (Claude Code:
  signed manifest and SHA256; OpenCode: the SHA256 pinned in the installer). The version is the setting
  ``OPENARTIFACT_EXTERNAL_CLAUDE_CODE_VERSION`` or ``..._OPENCODE_VERSION`` unless named.
* ``external ping claude-code --secret NAME [--base-url URL] [--model M]`` and ``external ping opencode [--model M] [--secret NAME]``:
  runs a minimal prompt through the whole path (runner, agent job, CLI, model server) and prints the answer, the CLI's version and
  whether it is an error. OpenCode's default model is a free one that needs no key, so ``--secret`` is optional for it. The model key
  is read from the stored credentials by NAME (ADR-102); it is never a command-line argument.

They run inside the application's container, which has the runner's socket::

    docker compose exec openartifact openartifact external status
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from openartifact import database
from openartifact.agents.external.adapter import AgentTask, CliAdapter
from openartifact.agents.external.claude_code import ClaudeCodeAdapter
from openartifact.agents.external.opencode import DEFAULT_MODEL as OPENCODE_DEFAULT_MODEL
from openartifact.agents.external.opencode import OpenCodeAdapter
from openartifact.agents.external.service import ExternalAgents
from openartifact.config import Settings
from openartifact.credentials.refs import NAME_PATTERN
from openartifact.credentials.store import SecretResolveError, SecretStore
from openartifact.runtime.base import ExecutionRuntime
from openartifact.runtime.installer import VERSION_PATTERN
from openartifact.runtime.policy import OperatorLimits
from openartifact.runtime.sandbox import SandboxRuntime

PING_PROMPT = "Reply with the single word pong"
ADAPTERS: dict[str, CliAdapter] = {
    "claude-code": ClaudeCodeAdapter(),
    "opencode": OpenCodeAdapter(),
}
#: The model a ping uses when none is named; ``None``: the CLI's own default.
DEFAULT_MODELS: dict[str, str | None] = {"claude-code": None, "opencode": OPENCODE_DEFAULT_MODEL}


def _usage(message: str) -> str:
    """The usage error as it is shown: an unrecognized value may be a key typed in the wrong place, so it is never echoed."""
    if message.startswith("unrecognized arguments"):
        return "unrecognized arguments (their values are not repeated)"
    return message


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise _UsageError(_usage(message))


class _UsageError(Exception):
    pass


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="openartifact external", add_help=True, exit_on_error=False)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    commands.add_parser("status", help="the runner, the agent image, the tools volume")
    install = commands.add_parser(
        "install", help="install a fixed version of a CLI into the tools volume"
    )
    install.add_argument("cli", choices=sorted(ADAPTERS))
    install.add_argument(
        "--version",
        help="a fixed version such as 2.1.326 (default: OPENARTIFACT_EXTERNAL_<CLI>_VERSION)",
    )
    ping = commands.add_parser("ping", help="run a minimal prompt through a CLI in an agent job")
    ping.add_argument("cli", choices=sorted(ADAPTERS))
    ping.add_argument(
        "--secret",
        help="NAME of the stored credential that holds the model key (required for claude-code; "
        "opencode's free models need none)",
    )
    ping.add_argument("--base-url", help="the model server (a gateway); default: the CLI's own")
    ping.add_argument(
        "--model",
        help="the model, for example claude-sonnet-4-5; for opencode provider/name "
        f"(default {OPENCODE_DEFAULT_MODEL})",
    )
    return parser


def operator_limits(settings: Settings) -> OperatorLimits:
    """What the operator allows every job; for the agents also the switch of their network."""
    return OperatorLimits(
        memory_mb=settings.code_memory_limit_mb,
        processes=settings.code_process_limit,
        file_mb=settings.code_file_size_limit_mb,
        open_files=settings.code_open_files_limit,
        cpus=settings.code_cpu_limit,
        output_bytes=settings.code_output_limit_bytes,
        network_allowed=settings.code_network_allowed,
        external_network_allowed=settings.external_agents_network_allowed,
    )


async def runner_reachable(socket: Path) -> bool:
    """Whether something answers at the runner's socket."""
    try:
        _, writer = await asyncio.open_unix_connection(str(socket))
    except OSError:
        return False
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
    return True


async def stored_secret(settings: Settings, name: str) -> str:
    """The value of the stored credential ``name`` (the credential service of ADR-102); :class:`SecretResolveError` when it is not usable."""
    database.build_engine(settings)
    try:
        return (await SecretStore(database.new_session, settings).resolve([name]))[name]
    finally:
        await database.dispose_engine()


def _yes(flag: bool) -> str:
    return "yes" if flag else "no"


async def _status(settings: Settings, agents: ExternalAgents, out: TextIO) -> int:
    socket = settings.code_runner_socket
    reachable = await runner_reachable(socket)
    out.write(f"runner: {'reachable' if reachable else 'NOT reachable'} ({socket})\n")
    out.write(f"configured version: {settings.external_claude_code_version}\n")
    out.write(f"configured version (opencode): {settings.external_opencode_version}\n")
    out.write(
        f"agent network allowed by the operator: {_yes(settings.external_agents_network_allowed)}\n"
    )
    if not reachable:
        out.write(
            "The runner is the service with the Docker socket: start it with the compose file (docker compose up -d).\n"
        )
        return 1
    tools = await agents.tools()
    if tools.error is not None:
        missing = "not on this Docker host" in tools.error
        out.write(f"agent image: {'MISSING' if missing else 'unknown'}\n")
        out.write(f"tools volume: not read ({tools.error})\n")
        if missing:
            out.write(
                "Pull or build the agent image: docker compose up -d (the agent-image service pulls it).\n"
            )
        return 1
    out.write("agent image: present\n")
    out.write(f"tools volume: {'mounted' if tools.mounted else 'NOT mounted'}\n")
    if not tools.clis:
        out.write(
            "installed: nothing yet; run: openartifact external install claude-code | opencode\n"
        )
    for name, cli in sorted(tools.clis.items()):
        line = f"{name}: active {cli.active or '-'}, previous {cli.previous or '-'}, installed {', '.join(cli.versions) or '-'}"
        out.write(
            line + (f", binary says {cli.binary_version}" if cli.binary_version else "") + "\n"
        )
    return 0


async def _install(
    settings: Settings,
    agents: ExternalAgents,
    cli: str,
    version: str | None,
    out: TextIO,
    err: TextIO,
) -> int:
    chosen = version or (
        settings.external_opencode_version
        if cli == "opencode"
        else settings.external_claude_code_version
    )
    report = await agents.install(cli, chosen)
    if not report.ok:
        err.write(f"install {cli} {chosen}: {report.error}\n")
        return 1
    out.write(
        f"installed {cli}: active {report.active}, previous {report.previous or '-'}, kept {', '.join(report.versions)}\n"
    )
    return 0


async def _ping(
    settings: Settings,
    agents: ExternalAgents,
    cli: str,
    secret: str | None,
    base_url: str | None,
    model: str | None,
    out: TextIO,
    err: TextIO,
) -> int:
    key = ""
    if secret is not None:
        try:
            key = await stored_secret(settings, secret)
        except SecretResolveError as error:
            err.write(f"ping: {error}\n")
            return 1
    chosen = model or DEFAULT_MODELS[cli]
    task = AgentTask(
        PING_PROMPT, model=chosen, base_url=base_url, max_turns=3, bare=True, timeout_seconds=180
    )
    result = await agents.run(ADAPTERS[cli], task, model_key=key)
    out.write(f"result: {result.text.strip()}\n")
    out.write(f"cli version: {result.cli_version or 'unknown'}\n")
    out.write(f"model: {result.model or chosen or 'unknown'}\n")
    out.write(f"is_error: {'true' if result.is_error else 'false'}\n")
    if result.num_turns is not None:
        out.write(f"turns: {result.num_turns}, cost_usd: {result.cost_usd}\n")
    if result.is_error:
        err.write(f"ping failed: {result.error or result.subtype or 'the CLI reported an error'}\n")
        return 1
    return 0


def main(
    arguments: Sequence[str],
    settings: Settings,
    *,
    runtime: ExecutionRuntime | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    """Run one ``external`` command; its exit status (0 done, 1 failed, 2 wrong use). ``runtime`` is for tests."""
    out, err = out or sys.stdout, err or sys.stderr
    try:
        args = _parser().parse_args(list(arguments))
    except _UsageError as error:
        err.write(f"openartifact external: {error}\n")
        return 2
    except argparse.ArgumentError as error:  # newer argparse (3.12.8+) raises this itself with exit_on_error=False, not via error()
        err.write(f"openartifact external: {_usage(str(error))}\n")
        return 2
    except SystemExit as stop:  # --help
        return int(stop.code or 0) if isinstance(stop.code, int) else 0
    if (
        args.command == "install"
        and args.version is not None
        and VERSION_PATTERN.fullmatch(args.version) is None
    ):
        err.write(
            "openartifact external: only a fixed version such as 2.1.326 can be installed, never a channel or a path\n"
        )
        return 2
    if args.command == "ping" and args.cli == "claude-code" and args.secret is None:
        err.write(
            "openartifact external: ping claude-code needs --secret NAME (the stored model key)\n"
        )
        return 2
    if args.command == "ping" and args.secret is not None and not _valid_name(args.secret):
        err.write(
            "openartifact external: --secret is the NAME of a stored credential (capitals, digits, underscores), not a key\n"
        )
        return 2
    agents = ExternalAgents(
        runtime or SandboxRuntime(settings.code_runner_socket), operator_limits(settings)
    )
    if args.command == "status":
        return asyncio.run(_status(settings, agents, out))
    if args.command == "install":
        return asyncio.run(_install(settings, agents, args.cli, args.version, out, err))
    return asyncio.run(
        _ping(settings, agents, args.cli, args.secret, args.base_url, args.model, out, err)
    )


def _valid_name(name: str) -> bool:
    import re

    return re.fullmatch(NAME_PATTERN, name) is not None
