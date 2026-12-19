"""The job and its outcome, as the application sends it and the runner answers (ADR-113, section 6.3).

One Unix-socket connection per job: the application writes one JSON line (:class:`JobRequest`), the runner answers with one
JSON line (:class:`JobOutcome`). The lifetime of the job is the connection's: when the application closes it, the runner
removes the job's container. Both sides validate what they read with these models; neither trusts the other's sizes or types.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from openartifact.runtime import file_paths

VERSION: Literal[1] = 1
#: Largest request line: the code (up to :data:`MAX_CODE_CHARS`), the run context (the card, the inputs up to the operator's
#: ``OPENARTIFACT_RUN_INPUTS_MAX_BYTES``, the stored context 64 KiB and what is put back of the whole data; ADR-142, second pass) and the secrets of the
#: job. 32 MiB hold it at the largest sizes a user can set (ADR-178: a whole value of 2 MiB, content of 250,000 characters, 23.1 MB with inputs of 8 MiB);
#: ``engine/limits.check`` refuses sizes that would not fit with the operator's inputs.
MAX_REQUEST_BYTES = 32 * 1024 * 1024
#: Largest answer line: two outputs at their highest limit plus their tails, as JSON text.
MAX_OUTCOME_BYTES = 160 * 1024 * 1024
#: The tail of stdout always kept, so the last line (the result protocol) survives truncation. It holds the longest result line: ``data`` up to
#: a whole output (``RunLimits.full_output_chars``, at most 2 MiB and 64 KiB at the largest size a user can set) as JSON and ``vars`` up to 32 KiB, and
#: the answer of an external coding agent (a content text of 250,000 characters as escaped JSON, 3 MB; ADR-178). A line that did not fit lost its ``data``,
#: ``vars`` and an ``ok: false`` without a word. The application's own copy (``engine/code_runner.TAIL_BYTES``) is this one.
TAIL_BYTES = 4 * 1024 * 1024
#: The longest code of a job, in characters: the most a content text can be (``engine/limits.CONTENT_MAX_CHARS_MAX``, ADR-178).
MAX_CODE_CHARS = 250_000
#: The languages a job may be written in, and the interpreter the job's entry starts for each.
LANGUAGES = ("sh", "python")
WORKSPACE_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
#: The kinds of job (ADR-116): ``code`` runs in the application's image; ``agent`` in the agent image with the tools volume read-only
#: and a workspace volume of its own; ``install`` in the agent image with the tools volume read-write, running the runner's own installer.
#: ``script`` (ADR-118) is the Code node's job: Python only, in the application's image, with no network, no workspace and no secrets at all.
JobKind = Literal["code", "agent", "install", "script"]
#: The most a script job may hand back as its result (the JSON text the script's ``result`` becomes): 50 files of 1 MiB would not fit
#: otherwise. The application checks the content itself; this is only the bound of the channel.
RESULT_MAX_BYTES = 16 * 1024 * 1024
#: Names a workspace of an agent job's card or run (later a volume per card); a name, never a path.
WORKSPACE_KEY = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
#: Where the runner mounts the relay's volume (read-only) in an agent job that asks for it (ADR-184, section 5.4). Fixed: a request carries the
#: flag :attr:`JobRequest.relay`, never a path. The application's adapters and the job script (which imports nothing of the application and has its
#: own copy of this text; a test holds them together) say where the socket is by it.
RELAY_MOUNT = "/relay"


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


class InputFile(_Strict):
    """A text file a Code node's script finds in ``in/`` of its working directory (ADR-119): a relative path by the rules of ``file_paths`` and its
    text. It names no place outside that folder; the runner's entry puts it there."""

    path: str = Field(min_length=1, max_length=file_paths.MAX_PATH_CHARS)
    content: str = Field(max_length=file_paths.MAX_INPUT_BYTES)

    @model_validator(mode="after")
    def _plain(self) -> InputFile:
        try:
            file_paths.check_path(self.path)
        except file_paths.FilePathError as error:
            raise ValueError(str(error)) from None
        if "\x00" in self.content:
            raise ValueError("an input file is text: it holds a NUL character")
        return self


class JobRequest(_Strict):
    """One job: what runs, with what, under which limits. Never a path, an image or a container option."""

    version: Literal[1] = VERSION
    job_id: str = Field(pattern=r"[0-9a-f]{32}")
    language: Literal["sh", "python"]
    code: str = Field(min_length=1, max_length=MAX_CODE_CHARS)
    context_json: str | None = Field(default=None, max_length=MAX_REQUEST_BYTES)
    #: A Code node's input files (ADR-119): at most :data:`file_paths.MAX_INPUT_FILES`, :data:`file_paths.MAX_INPUT_BYTES` together; a script job only.
    input_files: list[InputFile] = Field(
        default_factory=list, max_length=file_paths.MAX_INPUT_FILES
    )
    env: dict[str, str] = Field(default_factory=dict)
    limits: JobLimits
    network: bool = False
    workspace: WorkspaceRequest | None = None
    #: What runs where (ADR-116). The kind chooses among fixed container definitions of the runner; it carries no option of its own.
    kind: JobKind = "code"
    #: The key of an agent job's workspace (a card, a run). Today every agent job gets a volume of its own; the key is carried so
    #: that a volume per card can come without a change of this protocol.
    workspace_key: str | None = Field(
        default=None, pattern=f"^{WORKSPACE_KEY.pattern}$"
    )  # anchored: pydantic only searches
    #: The job reaches the application's relay for model calls (ADR-184): the runner adds its named volume, read-only, at :data:`RELAY_MOUNT`. A flag, never
    #: a path or a volume name; an agent job only, and only where the operator gave the runner the volume (the runner refuses otherwise, with the reason).
    relay: bool = False

    @model_validator(mode="after")
    def _kind_fits(self) -> JobRequest:
        if self.kind != "code" and self.workspace is not None:
            raise ValueError(
                "a host workspace is for code jobs only; an agent job has a volume of its own"
            )
        if self.kind == "script" and self.language != "python":
            raise ValueError("a script job is Python only")
        if self.input_files:
            if self.kind != "script":
                raise ValueError("input files are for script jobs only")
            if (
                sum(len(item.content.encode("utf-8", "replace")) for item in self.input_files)
                > file_paths.MAX_INPUT_BYTES
            ):
                raise ValueError(
                    f"the input files are more than {file_paths.MAX_INPUT_BYTES // (1024 * 1024)} MiB together"
                )
            try:
                file_paths.check_distinct([item.path for item in self.input_files])
            except file_paths.FilePathError as error:
                raise ValueError(str(error)) from None
        if self.workspace_key is not None and self.kind != "agent":
            raise ValueError("workspace_key is for agent jobs only")
        return self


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
    #: The OOM killer ended a process of the job: Docker's ``OOMKilled``, or the count the entry reported before the container ended.
    out_of_memory: bool = False
    duration: float = Field(default=0.0, ge=0)
    #: Said in the step's reason (``unsandboxed``: the code ran without isolation).
    note: str | None = None
    #: A script job only (ADR-118): what the script handed back as its result, a JSON text the entry wrote on a channel of its own. The
    #: application parses and checks it; the runner only carries it.
    result: str | None = Field(default=None, max_length=RESULT_MAX_BYTES)


def refusal(
    message: str,
    kind: Literal["invalid_input", "permission_denied", "unavailable", "refused", "unknown"],
) -> JobOutcome:
    return JobOutcome(error=message[:500], error_kind=kind)
