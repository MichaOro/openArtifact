"""What the operator does with the external CLIs, shared by ``openartifact external`` and the settings page (ADR-116, addendum 2).

One place knows the adapters, the pinned (wanted) version of each CLI, the operator's limits for agent jobs, whether the runner answers
and why an install is not possible now. The commands and the endpoints both call it; neither opens a second path to Docker: every job
goes to the :class:`~openartifact.runtime.base.ExecutionRuntime` of the application.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from openartifact.agents import runtimes
from openartifact.agents.external.adapter import CliAdapter
from openartifact.agents.external.claude_code import ClaudeCodeAdapter
from openartifact.agents.external.opencode import OpenCodeAdapter
from openartifact.agents.external.service import ExternalAgents, InstallReport, ToolsStatus
from openartifact.config import Settings
from openartifact.runtime.base import ExecutionRuntime
from openartifact.runtime.policy import OperatorLimits
from openartifact.runtime.sandbox import SandboxRuntime

ADAPTERS: dict[str, CliAdapter] = {
    "claude-code": ClaudeCodeAdapter(),
    "opencode": OpenCodeAdapter(),
}
SWITCH = "OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED"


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


def pinned_version(settings: Settings, cli: str) -> str:
    """The version of ``cli`` the operator wants installed (the setting), never one from a request."""
    return (
        settings.external_opencode_version
        if cli == "opencode"
        else settings.external_claude_code_version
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


def not_installed_message(cli: str) -> str:
    """What a run says when its CLI is not in the tools volume: where to install it."""
    label = {"claude-code": "Claude Code", "opencode": "OpenCode"}.get(cli, cli)
    return f"{label} is not installed yet. Install it in Settings, Personal (Runtimes)"


@dataclass(frozen=True)
class RuntimeStatus:
    """One external runtime as the settings page shows it."""

    runtime: str
    label: str
    cli: str
    #: The version in the tools volume (the pointer ``current``), ``None``: not installed.
    installed: str | None
    previous: str | None
    #: The version the operator wants (``OPENARTIFACT_EXTERNAL_<CLI>_VERSION``).
    pinned: str
    #: ``not_installed``, ``up_to_date`` or ``update_available``.
    state: str
    #: Whether an install or a rollback can be ordered now; when not, ``reason`` says why (it names the setting).
    can_install: bool
    reason: str | None
    #: ``not_sandbox``, ``network_off``, ``runner_unreachable`` or ``tools_unreadable``; the pages say each in the user's language.
    reason_code: str | None
    can_rollback: bool
    installing: bool


class RuntimeManager:
    """Reads the tools volume and orders installs and rollbacks, one at a time."""

    def __init__(self, settings: Settings, runtime: ExecutionRuntime | None = None) -> None:
        self.settings = settings
        self.runtime = runtime or SandboxRuntime(settings.code_runner_socket)
        self._agents = ExternalAgents(self.runtime, operator_limits(settings))
        self._lock = asyncio.Lock()
        self._busy: str | None = None

    @property
    def read_tools(self) -> Callable[[], Awaitable[ToolsStatus]]:
        """The read of the tools volume (an agent job), for a caller that keeps its answer for a while."""
        return self._agents.tools

    @property
    def busy(self) -> bool:
        return self._lock.locked()

    def _blocked(self, reachable: bool) -> tuple[str, str] | None:
        """Why no install can be ordered now: ``(code, text)``; ``None``: it can."""
        if self.settings.code_runtime != "sandbox":
            return (
                "not_sandbox",
                "Installing needs the runner: OPENARTIFACT_CODE_RUNTIME is not sandbox on this instance",
            )
        if not self.settings.external_agents_network_allowed:
            return (
                "network_off",
                f"The network for agents is off: set {SWITCH}=true in the environment and restart",
            )
        if not reachable:
            return (
                "runner_unreachable",
                f"The runner is not reachable ({self.settings.code_runner_socket}): start it with the compose file",
            )
        return None

    async def status(
        self, read_tools: Callable[[], Awaitable[ToolsStatus]] | None = None
    ) -> list[RuntimeStatus]:
        """Every external runtime: what is installed, what is wanted, and whether an install is possible now.

        ``read_tools`` reads the tools volume (an agent job); the caller may hand a cached one (ADR-192). Whether an order runs now is
        always read live: ``busy`` and ``installing`` are never from the cache."""
        sandbox = self.settings.code_runtime == "sandbox"
        reachable = sandbox and await runner_reachable(self.settings.code_runner_socket)
        blocked = self._blocked(reachable)
        tools = await (read_tools or self._agents.tools)() if reachable else None
        found = []
        for key in runtimes.EXTERNAL_RUNTIMES:
            cli = runtimes.CLI_OF[key]
            status = tools.clis.get(cli) if tools is not None else None
            installed = status.active if status else None
            pinned = pinned_version(self.settings, cli)
            reason: tuple[str, str] | None = blocked
            if reason is None and tools is not None and tools.error is not None:
                reason = ("tools_unreadable", f"The tools volume could not be read: {tools.error}")
            state = (
                "not_installed"
                if installed is None
                else "up_to_date"
                if installed == pinned
                else "update_available"
            )
            found.append(
                RuntimeStatus(
                    runtime=key,
                    label=runtimes.LABELS[key],
                    cli=cli,
                    installed=installed,
                    previous=status.previous if status else None,
                    pinned=pinned,
                    state=state,
                    can_install=reason is None and state != "up_to_date" and not self.busy,
                    reason=reason[1] if reason else None,
                    reason_code=reason[0] if reason else None,
                    can_rollback=reason is None
                    and bool(status and status.previous)
                    and not self.busy,
                    installing=self.busy and self._busy == key,
                )
            )
        return found

    async def install(self, runtime: str) -> InstallReport:
        """Install the pinned version of ``runtime``'s CLI (never one named by the caller). :class:`BusyError` while an order runs."""
        return await self._order(runtime, install=True)

    async def rollback(self, runtime: str) -> InstallReport:
        """Make the previous version the active one."""
        return await self._order(runtime, install=False)

    async def _order(self, runtime: str, *, install: bool) -> InstallReport:
        if runtime not in runtimes.EXTERNAL_RUNTIMES:
            raise KeyError(runtime)
        if self._lock.locked():
            raise BusyError("An install is running: wait until it is done")
        async with self._lock:
            self._busy = runtime
            try:
                reachable = self.settings.code_runtime == "sandbox" and await runner_reachable(
                    self.settings.code_runner_socket
                )
                if blocked := self._blocked(reachable):
                    return InstallReport(ok=False, error=blocked[1])
                cli = runtimes.CLI_OF[runtime]
                if install:
                    return await self._agents.install(cli, pinned_version(self.settings, cli))
                return await self._agents.rollback(cli)
            finally:
                self._busy = None


class BusyError(Exception):
    """An install or a rollback is already running."""
