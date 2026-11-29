"""The job and its outcome, as the application sends it and the runner answers (ADR-113, section 6.3).

One Unix-socket connection per job: the application writes one JSON line (:class:`JobRequest`), the runner answers with one
JSON line (:class:`JobOutcome`). The lifetime of the job is the connection's: when the application closes it, the runner
removes the job's container. Both sides validate what they read with these models; neither trusts the other's sizes or types.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

VERSION: Literal[1] = 1
#: Largest request line: the code (20 000 characters), the run context (well under 1 MiB) and the secrets of the job.
MAX_REQUEST_BYTES = 4 * 1024 * 1024
#: Largest answer line: two outputs at their highest limit plus their tails, as JSON text.
MAX_OUTCOME_BYTES = 160 * 1024 * 1024
#: The tail of stdout always kept, so the last line (the result protocol) survives truncation.
TAIL_BYTES = 8192
#: The languages a job may be written in, and the interpreter the job's entry starts for each.
LANGUAGES = ("sh", "python")
WORKSPACE_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class JobLimits(_Strict):
    """What one job may use; the runner lowers each to its own ceiling."""

    timeout_seconds: int = Field(ge=1, le=3600)
    memory_mb: int = Field(ge=16, le=65536)
    processes: int = Field(ge=1, le=4096)
    cpus: float = Field(gt=0, le=64)
    file_mb: int = Field(ge=1, le=10240)
    open_files: int = Field(ge=16, le=65536)
    output_bytes: int = Field(ge=1, le=64 * 1024 * 1024)


class WorkspaceRequest(_Strict):
    """A workspace by the name the operator gave it to the runner, and the access the node asks for."""

    name: str = Field(pattern=WORKSPACE_NAME.pattern)
    access: Literal["read", "write"] = "read"


class JobRequest(_Strict):
    """One job: what runs, with what, under which limits. Never a path, an image or a container option."""

    version: Literal[1] = VERSION
    job_id: str = Field(pattern=r"[0-9a-f]{32}")
    language: Literal["sh", "python"]
    code: str = Field(min_length=1, max_length=200_000)
    context_json: str | None = Field(default=None, max_length=MAX_REQUEST_BYTES)
    env: dict[str, str] = Field(default_factory=dict)
    limits: JobLimits
    network: bool = False
    workspace: WorkspaceRequest | None = None


class StreamOutput(_Strict):
    """One output stream as far as it was kept: the first ``limit`` bytes, the last :data:`TAIL_BYTES` and whether it was cut."""

    head: str = ""
    tail: str = ""
    cut: bool = False


class JobOutcome(_Strict):
    """How a job ended. ``error`` set: it did not run (refused, no container); then nothing else counts."""

    version: Literal[1] = VERSION
    error: str | None = None
    error_kind: (
        Literal["invalid_input", "permission_denied", "unavailable", "refused", "unknown"] | None
    ) = None
    exit_code: int | None = None
    #: The signal that ended the code, when it was one (the entry reports it; a container's exit code cannot tell 137 apart).
    signal: int | None = None
    stdout: StreamOutput = StreamOutput()
    stderr: StreamOutput = StreamOutput()
    timed_out: bool = False
    out_of_memory: bool = False
    duration: float = Field(default=0.0, ge=0)
    #: Said in the step's reason (``unsandboxed``: the code ran without isolation).
    note: str | None = None


def refusal(
    message: str,
    kind: Literal["invalid_input", "permission_denied", "unavailable", "refused", "unknown"],
) -> JobOutcome:
    return JobOutcome(error=message[:500], error_kind=kind)
