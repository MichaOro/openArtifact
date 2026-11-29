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


@dataclass(frozen=True)
class Profile:
    """What a kind of node runs by default."""

    kind: str
    default_language: str
    default_timeout: int
    max_timeout: int = 600
    #: Whether the node has an output limit of its own (``output_limit_bytes``).
    own_output_limit: bool = False


PROFILES: dict[str, Profile] = {
    "code": Profile("code", "sh", 30, own_output_limit=True),
    "code_tool": Profile("code_tool", "python", 30),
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
    language = str(config.get("language") or profile.default_language)
    if language not in LANGUAGES:
        raise PolicyError(f"The language '{language[:20]}' cannot run here", "invalid_input")
    timeout = _integer(config.get("timeout_seconds"), profile.default_timeout)
    if not 1 <= timeout <= profile.max_timeout:
        raise PolicyError(
            f"The timeout must be 1 to {profile.max_timeout} seconds", "invalid_input"
        )
    output = operator.output_bytes
    own = config.get("output_limit_bytes") if profile.own_output_limit else None
    if isinstance(own, int) and not isinstance(own, bool) and own > 0:
        output = min(own, operator.output_bytes)
    network = config.get("network") is True
    if network and not operator.network_allowed:
        raise PolicyError(
            "This node asks for network access, which the instance does not allow "
            "(OPENARTIFACT_CODE_NETWORK_ALLOWED)",
            "permission_denied",
        )
    workspace = None
    name = str(config.get("workspace") or "").strip()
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
            memory_mb=operator.memory_mb,
            processes=operator.processes,
            cpus=float(operator.cpus),
            file_mb=operator.file_mb,
            open_files=operator.open_files,
            output_bytes=max(1, output),
        ),
        network=network,
        workspace=workspace,
        secret_names=tuple(secret_names),
    )
