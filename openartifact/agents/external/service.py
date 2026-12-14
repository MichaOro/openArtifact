"""Runs an external agent's job, installs its CLI and reads the tools volume, all through the runtime (ADR-116).

Nothing here starts a container: a :class:`~openartifact.runtime.base.Job` goes to an
:class:`~openartifact.runtime.base.ExecutionRuntime` (in the application: the runner, over its socket) and an outcome comes back. What
comes back is masked for every secret of the job before anything is read from it.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from openartifact.agents.external.adapter import AgentResult, AgentTask, CliAdapter, cli_output_end
from openartifact.credentials.refs import git_header_values, mask_text
from openartifact.logging_config import masked_in_logs
from openartifact.runtime.base import ExecutionRuntime, Job
from openartifact.runtime.installer import RESULT_MARK as INSTALL_MARK
from openartifact.runtime.policy import ExecutionPolicy, OperatorLimits, PolicyError, policy_for
from openartifact.runtime.protocol import JobOutcome, StreamOutput

#: What an install job's request carries as its code: the runner does not read it; it runs its own installer.
INSTALL_PLACEHOLDER = "# the runner runs the installer of this application"
TOOLS_MARK = "OA-TOOLS "
#: The program of the job that reads the tools volume: a constant, run as an agent job (read-only, no network).
TOOLS_PROGRAM = """\
import json, os, subprocess

root = "/tools"
found = {"mounted": os.path.isdir(root), "entries": [], "clis": {}}
if found["mounted"]:
    found["entries"] = sorted(os.listdir(root))
for name in found["entries"]:
    home = os.path.join(root, name)
    if not os.path.isdir(home):
        continue
    status = None
    try:
        with open(os.path.join(home, "status.json"), encoding="utf-8") as file:
            status = json.load(file)
    except (OSError, ValueError):
        pass
    binary = None
    program = os.path.join(home, "current", {"claude-code": "claude", "opencode": "opencode"}.get(name, "-"))
    if name in ("claude-code", "opencode") and os.access(program, os.X_OK):
        env = {"PATH": "/usr/bin:/bin", "HOME": "/job", "DISABLE_AUTOUPDATER": "1", "DISABLE_UPDATES": "1",
               "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "OPENCODE_DISABLE_AUTOUPDATE": "1"}
        try:
            done = subprocess.run([program, "--version"], env=env, capture_output=True, text=True, timeout=30, check=False)
            binary = done.stdout.strip()[:100] or None
        except (OSError, subprocess.TimeoutExpired):
            binary = None
    found["clis"][name] = {"status": status, "binary": binary}
print("OA-TOOLS " + json.dumps(found))
"""


@dataclass(frozen=True)
class InstallReport:
    """How an install or a rollback ended."""

    ok: bool
    active: str | None = None
    previous: str | None = None
    versions: tuple[str, ...] = ()
    error: str | None = None


@dataclass(frozen=True)
class CliStatus:
    """What the tools volume holds of one CLI."""

    active: str | None = None
    previous: str | None = None
    versions: tuple[str, ...] = ()
    #: What the CLI's ``--version`` printed when the job ran it; ``None`` when there is nothing to run.
    binary_version: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True)
class ToolsStatus:
    """The tools volume as an agent job sees it. ``error``: the job did not run (no runner, no image, no volume)."""

    mounted: bool = False
    clis: Mapping[str, CliStatus] = field(default_factory=dict)
    error: str | None = None


def _last_line(stream: StreamOutput, mark: str) -> dict[str, Any] | None:
    for text in (stream.tail, stream.head):
        for line in reversed(text.splitlines()):
            if line.startswith(mark):
                try:
                    data = json.loads(line[len(mark) :])
                except ValueError:
                    return None
                return data if isinstance(data, dict) else None
    return None


def _versions(status: Mapping[str, Any]) -> tuple[str, ...]:
    installed = status.get("installed")
    if not isinstance(installed, list):
        return ()
    return tuple(str(e["version"]) for e in installed if isinstance(e, dict) and "version" in e)


class ExternalAgents:
    """The application's door to external agents."""

    def __init__(self, runtime: ExecutionRuntime, operator: OperatorLimits) -> None:
        self.runtime = runtime
        self.operator = operator

    def _policy(self, kind: str, config: Mapping[str, Any]) -> ExecutionPolicy:
        return policy_for(kind, config, self.operator)

    @staticmethod
    def _masked(outcome: JobOutcome, secrets: list[str]) -> JobOutcome:
        def stream(found: StreamOutput) -> StreamOutput:
            return StreamOutput(
                head=mask_text(found.head, secrets),
                tail=mask_text(found.tail, secrets),
                cut=found.cut,
            )

        return outcome.model_copy(
            update={
                "stdout": stream(outcome.stdout),
                "stderr": stream(outcome.stderr),
                "error": mask_text(outcome.error, secrets) if outcome.error else None,
            }
        )

    # ── a run ──────────────────────────────────────────────────────

    async def run(
        self,
        adapter: CliAdapter,
        task: AgentTask,
        *,
        model_key: str,
        git_token: str | None = None,
        node_id: str = "",
        workspace_key: str | None = None,
    ) -> AgentResult:
        """Run ``task`` with ``adapter``. Never raises for what the job did; a task that cannot run is an error result."""
        try:
            spec = adapter.build(task, model_key=model_key, git_token=git_token)
            policy = self._policy("external_agent", spec.config)
        except PolicyError as error:
            return AgentResult(error=error.message, error_kind=error.kind)
        except ValueError as error:  # AdapterError
            return AgentResult(error=str(error), error_kind="invalid_input")
        secrets = [model_key, *(git_header_values(git_token) if git_token else [])]
        job = Job(policy, spec.code, spec.context_json, dict(spec.env), node_id, workspace_key)
        with masked_in_logs(secrets):
            outcome = await self.runtime.run(job)
            masked = self._masked(outcome, secrets)
            result = adapter.parse(masked)
            if (
                result.error is not None or result.is_error
            ):  # only a failure keeps the end of the CLI's output
                result = dataclasses.replace(result, cli_output_end=cli_output_end(masked))
            return result

    # ── the CLI ────────────────────────────────────────────────────

    async def _order(self, orders: Mapping[str, str]) -> InstallReport:
        try:
            policy = self._policy("external_install", {"network": True})
        except PolicyError as error:
            return InstallReport(ok=False, error=error.message)
        outcome = await self.runtime.run(
            Job(policy, INSTALL_PLACEHOLDER, None, dict(orders), "install")
        )
        if outcome.error is not None:
            return InstallReport(ok=False, error=outcome.error)
        status = _last_line(outcome.stdout, INSTALL_MARK)
        if outcome.timed_out:
            return InstallReport(ok=False, error="The install exceeded its time limit")
        if outcome.exit_code != 0 or status is None:
            reason = (outcome.stderr.head or outcome.stderr.tail).strip().splitlines()
            return InstallReport(
                ok=False,
                error=(
                    reason[-1]
                    if reason
                    else f"The install job ended with status {outcome.exit_code}"
                )[:500],
            )
        return InstallReport(
            ok=True,
            active=status.get("active"),
            previous=status.get("previous"),
            versions=_versions(status),
        )

    async def install(self, cli: str, version: str) -> InstallReport:
        """Install ``version`` of ``cli`` (an install job, with network) and make it the active one."""
        return await self._order(
            {"INSTALL_CLI": cli, "INSTALL_VERSION": version, "INSTALL_ACTION": "install"}
        )

    async def rollback(self, cli: str) -> InstallReport:
        """Make the previous version of ``cli`` the active one."""
        return await self._order({"INSTALL_CLI": cli, "INSTALL_ACTION": "rollback"})

    async def tools(self) -> ToolsStatus:
        """What the tools volume holds, read by an agent job (read-only, no network): the status files and the binary's own version."""
        try:
            policy = self._policy("external_agent", {"timeout_seconds": 60})
        except PolicyError as error:
            return ToolsStatus(error=error.message)
        outcome = await self.runtime.run(Job(policy, TOOLS_PROGRAM, None, {}, "tools"))
        if outcome.error is not None:
            return ToolsStatus(error=outcome.error)
        found = _last_line(outcome.stdout, TOOLS_MARK)
        if found is None:
            return ToolsStatus(
                error=f"The tools could not be read (the job ended with status {outcome.exit_code})"
            )
        clis: dict[str, CliStatus] = {}
        for name, data in (found.get("clis") or {}).items():
            status = data.get("status") if isinstance(data, dict) else None
            status = status if isinstance(status, dict) else {}
            binary = data.get("binary") if isinstance(data, dict) else None
            clis[str(name)] = CliStatus(
                active=status.get("active"),
                previous=status.get("previous"),
                versions=_versions(status),
                binary_version=binary if isinstance(binary, str) else None,
                updated_at=status.get("updated_at"),
            )
        return ToolsStatus(mounted=found.get("mounted") is True, clis=clis)
