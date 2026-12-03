"""The runtime interface (ADR-113): one job in, one outcome out, whatever runs it."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from openartifact.runtime.policy import ExecutionPolicy
from openartifact.runtime.protocol import JobOutcome


@dataclass(frozen=True)
class Job:
    """One run of code: what the policy allows, the code, the run context and the values of the secrets the policy names."""

    policy: ExecutionPolicy
    code: str
    context_json: str | None = None
    #: The values of the job's secrets by name (the environment variables of the code); resolved by the application.
    env: Mapping[str, str] = field(default_factory=dict)
    node_id: str = ""
    #: The key of an agent job's workspace (a card, a run; ADR-116); ``None`` for every other job.
    workspace_key: str | None = None
    #: A Code node's input files as ``(path, text)`` (ADR-119); empty for every other job.
    input_files: Sequence[tuple[str, str]] = ()


class ExecutionRuntime(Protocol):
    """Where a job runs. ``run`` returns how it ended and never raises for anything the code did."""

    name: str

    async def run(self, job: Job) -> JobOutcome: ...
