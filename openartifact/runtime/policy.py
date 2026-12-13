"""The one execution policy (ADR-113, section 6.1): what a job of a node may do, decided in one place for every kind of node.

:func:`policy_for` takes the kind of the node, the node's own settings and the operator's limits and permissions, and returns an
:class:`ExecutionPolicy` or raises :class:`PolicyError`. A node only ever *asks* (a language, a timeout, network, a workspace); the
operator's settings decide what may be granted. Execute Command, the Execute Command Tool and a future Code Node differ only in
their :class:`Profile` (defaults), never in a check of their own.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from openartifact.runtime.protocol import LANGUAGES, WORKSPACE_NAME, JobLimits, WorkspaceRequest


class PolicyError(Exception):
    """The job may not run as asked; ``kind`` is the error kind of the failed node (ADR-112)."""

    def __init__(self, message: str, kind: Literal["invalid_input", "permission_denied"]) -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind


@dataclass(frozen=True)
class OperatorLimits:
    """The operator's side: the limits of every job (``OPENARTIFACT_CODE_*``) and what nodes may ask for at all."""

    memory_mb: int = 512
    processes: int = 64
    file_mb: int = 64
    open_files: int = 256
    cpus: float = 1.0
    #: The ceiling of a job's output (each stream); a node may set less (ADR-075).
    output_bytes: int = 65536
    #: Whether a node may ask for network access (``OPENARTIFACT_CODE_NETWORK_ALLOWED``); the runner must offer a network too.
    network_allowed: bool = False
    #: Whether an external agent's job may ask for network access (``OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED``, ADR-116); it
    #: is a switch of its own: the one of code nodes does not open the network of agents and the other way round.
    external_network_allowed: bool = False


@dataclass(frozen=True)
class Profile:
    """What a kind of node runs by default."""

    kind: str
    default_language: str
    default_timeout: int
    max_timeout: int = 600
    #: Whether the node has an output limit of its own (``output_limit_bytes``).
    own_output_limit: bool = False
    #: Where the job runs (:data:`~openartifact.runtime.protocol.JobKind`). Only ``code`` takes a language and a workspace of the node.
    job_kind: Literal["code", "agent", "install", "script"] = "code"
    #: The most processes and threads a job of this kind gets, whatever the operator allows (0: no ceiling of its own).
    ceiling_processes: int = 0
    #: The least a job of this kind gets of each limit (the operator's own may be higher; the runner's ceilings still apply): the CLI
    #: needs more memory and a longer output than a command does.
    floor_memory_mb: int = 0
    floor_processes: int = 0
    floor_file_mb: int = 0
    floor_open_files: int = 0
    floor_output_bytes: int = 0


PROFILES: dict[str, Profile] = {
    "code": Profile("code", "sh", 30, own_output_limit=True),
    "code_tool": Profile("code_tool", "python", 30),
    # the syntax check of a code setting: the application's own program reads the text and never runs it; a short job of its own
    "syntax_check": Profile("syntax_check", "python", 10, max_timeout=30),
    # the Code node (ADR-118): Python only, no network, no workspace, no secret; no shell, so a few processes are enough
    "script": Profile(
        "script", "python", 30, own_output_limit=True, job_kind="script", ceiling_processes=16
    ),
    # an external coding agent (ADR-116): the job script is the application's own, written in Python
    "external_agent": Profile(
        "external_agent",
        "python",
        900,
        max_timeout=3600,
        job_kind="agent",
        floor_memory_mb=2048,
        floor_processes=256,
        floor_file_mb=256,
        floor_open_files=1024,
        floor_output_bytes=1_048_576,
    ),
    # the install job: the runner runs its own installer; the binary is 400 MB, so one file may be that large
    "external_install": Profile(
        "external_install",
        "python",
        300,
        max_timeout=900,
        job_kind="install",
        floor_memory_mb=512,
        floor_file_mb=1024,
        floor_output_bytes=65536,
    ),
}


@dataclass(frozen=True)
class ExecutionPolicy:
    """What one job may do. Built only by :func:`policy_for`."""

    kind: str
    language: str
    limits: JobLimits
    network: bool
    workspace: WorkspaceRequest | None
    secret_names: tuple[str, ...]
    job_kind: Literal["code", "agent", "install", "script"] = "code"
    #: The job reaches the application's relay for its model calls (ADR-184): an external agent's job only. Whether the runner offers it is the runner's
    #: decision, and it refuses a job that asks where it does not.
    relay: bool = False


def _integer(value: Any, default: int) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def policy_for(
    kind: str,
    config: Mapping[str, Any],
    operator: OperatorLimits,
    secret_names: tuple[str, ...] = (),
) -> ExecutionPolicy:
    """The policy of one job of a node of ``kind`` with its settings ``config``; :class:`PolicyError` when it may not run."""
    profile = PROFILES.get(kind)
    if profile is None:
        raise PolicyError(f"A {kind} node cannot run code", "invalid_input")
    external = profile.job_kind in ("agent", "install")
    script = profile.job_kind == "script"
    if script and secret_names:
        raise PolicyError("A Code node takes no secrets", "invalid_input")
    # the job script of an external kind is the application's own, and a Code node is Python only: the node does not choose a language
    language = (
        profile.default_language
        if external or script
        else str(config.get("language") or profile.default_language)
    )
    if language not in LANGUAGES:
        raise PolicyError(f"The language '{language[:20]}' cannot run here", "invalid_input")
    timeout = _integer(config.get("timeout_seconds"), profile.default_timeout)
    if not 1 <= timeout <= profile.max_timeout:
        raise PolicyError(
            f"The timeout must be 1 to {profile.max_timeout} seconds", "invalid_input"
        )
    output = max(operator.output_bytes, profile.floor_output_bytes)
    own = config.get("output_limit_bytes") if profile.own_output_limit else None
    if isinstance(own, int) and not isinstance(own, bool) and own > 0:
        output = min(own, operator.output_bytes)
    # a Code node has no setting for network and none is read: its jobs never have a network interface (ADR-118)
    network = config.get("network") is True and not script
    if network and not (
        operator.external_network_allowed if external else operator.network_allowed
    ):
        setting = (
            "OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED"
            if external
            else "OPENARTIFACT_CODE_NETWORK_ALLOWED"
        )
        raise PolicyError(
            f"This node asks for network access, which the instance does not allow ({setting})",
            "permission_denied",
        )
    # the relay (ADR-184) is asked for like the network and is a coding agent's alone: a Code node, a command or an install job never has it
    relay = config.get("relay") is True
    if relay and profile.job_kind != "agent":
        raise PolicyError(
            f"A {kind} node cannot use the relay: it is for the jobs of external coding agents",
            "invalid_input",
        )
    workspace = None
    name = "" if external or script else str(config.get("workspace") or "").strip()
    if name:
        if WORKSPACE_NAME.fullmatch(name) is None:
            raise PolicyError(
                "A workspace is named by the name the operator gave it (lower case, digits, - and _), never by a path",
                "invalid_input",
            )
        access = config.get("workspace_access") or "read"
        if access == "read":
            workspace = WorkspaceRequest(name=name, access="read")
        elif access == "write":
            workspace = WorkspaceRequest(name=name, access="write")
        else:
            raise PolicyError("The workspace access is read or write", "invalid_input")
    return ExecutionPolicy(
        kind=kind,
        language=language,
        limits=JobLimits(
            timeout_seconds=timeout,
            memory_mb=max(operator.memory_mb, profile.floor_memory_mb),
            processes=min(
                max(operator.processes, profile.floor_processes),
                profile.ceiling_processes or 4096,
            ),
            cpus=float(operator.cpus),
            file_mb=max(operator.file_mb, profile.floor_file_mb),
            open_files=max(operator.open_files, profile.floor_open_files),
            output_bytes=max(1, output),
        ),
        network=network,
        workspace=workspace,
        secret_names=tuple(secret_names),
        job_kind=profile.job_kind,
        relay=relay,
    )
