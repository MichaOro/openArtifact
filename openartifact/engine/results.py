"""What an execution node returns: the outcome and the text, numbers and data behind it.

The **result contract** (ADR-072): whatever the kind, the run context holds for every node that ran the same core, so a later node can ask
any of them the same questions: ``success`` (true when the outcome is ``pass``: the engine sets it, a kind does not have to), ``outcome``
(``pass`` or ``fail``), ``reason``, ``output``, ``data`` (the extras of the kind), ``attempts`` (how many tries it took, 1 without *Retry
on fail*) and ``duration_ms`` (wall time of the step, waits between tries included). ``exit_code`` stays where a kind has one.

A failed node also names its failure by ``error_kind`` (ADR-112): a keyword of ``engine/error_kinds.py`` that a condition can read as text;
empty on a success, never empty on a failure (a failure that names none is ``unknown``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from openartifact.engine.error_kinds import ErrorKind

#: The fixed name of the file an agent hands on when its answer is longer than the run context keeps (``engine/agent_output.py``, card #434).
AGENT_OUTPUT_FILE = "output.md"
#: The fixed names of the files that hold the prompts of an agent step, as sent (``engine/agent_prompt_files.py``).
AGENT_PROMPT_FILES = ("system_prompt.md", "user_prompt.md")

#: Longest ``reason`` kept; reasons are text for people, never the input of anything.
REASON_MAX_CHARS = 1000


@dataclass(frozen=True)
class FileLimits:
    """What the files of a node and of an execution may be (ADR-119); the defaults are the instance's (``OPENARTIFACT_RUN_FILES_*``)."""

    #: Files in one result, bytes of one file, bytes of all files of one node, bytes of all files of one execution.
    max_files: int = 50
    max_file_bytes: int = 1024 * 1024
    max_node_bytes: int = 5 * 1024 * 1024
    max_execution_bytes: int = 50 * 1024 * 1024
    #: The bytes of the input files one Code node may open.
    max_input_bytes: int = 2 * 1024 * 1024


@dataclass(frozen=True)
class ResultFile:
    """A text file a node made (ADR-118): a path inside the run's working folder and its content, both already checked by the application.

    The engine's runner takes the files of a result into the carrier of the execution (``engine/run_files.py``, ADR-119), where later nodes
    read them for as long as the execution runs. They are never in the run context (limited to 64 KiB); the context holds only their paths,
    sizes and checksums (``data["files"]``)."""

    path: str
    content: str


@dataclass
class NodeResult:
    """The result of one execution node: ``outcome`` is the port it leaves by (On Pass / On Fail)."""

    outcome: Literal["pass", "fail"]
    exit_code: int | None = None
    output: str = ""
    reason: str | None = None
    data: dict[str, Any] | None = None
    duration: float = 0.0
    #: Variables the node sets in the run context (a Code node's ``"vars"``); only a passing node's count.
    variables: dict[str, Any] | None = None
    #: The output the node leaves by, for kinds that choose it themselves (If, Switch); ``None``: by outcome.
    port: str | None = None
    #: The node ends the action here as passed: nothing follows and that is no dead end (a Switch with the fallback *None*, ADR-167).
    ends_action: bool = False
    #: What only the step shows (an agent's prompts and attempts): stored with the step, never copied
    #: into the run context.
    detail: dict[str, Any] | None = None
    #: How many tries the node took (*Retry on fail*, ADR-072): the engine sets it; 1 for a node that ran once.
    attempts: int = 1
    #: Why the node failed, as a keyword of ``engine/error_kinds.py`` (ADR-112): empty on a success; a failure that names none is ``unknown``.
    error_kind: str = ""
    #: Wall time of the step in milliseconds, all tries and the waits between them: the engine measures it (a kind need not).
    duration_ms: int | None = None
    #: How many bytes of ``output`` the run context keeps for later nodes (the step keeps all); ``None``: the context's own limit for a node
    #: (4 KiB). The Build Context node asks for the size of its package (ADR-078).
    keep_bytes: int | None = None
    #: Results of other nodes that this node produced while it ran, to be stored in the run context under their own names: the documents
    #: an agent handed over through its Hand Over Tools (ADR-080), as ``(the tool node, its result)``. Never stored as steps.
    recorded: list[tuple[dict[str, Any], NodeResult]] = field(default_factory=list)
    #: The text files the node made (a Code node, ADR-118); see :class:`ResultFile`. Not stored with the step and not part of the run context.
    files: list[ResultFile] = field(default_factory=list)

    @property
    def success(self) -> bool:
        """The node succeeded: the one boolean a later node asks (``${(Node).success}``); derived from ``outcome``, never set apart."""
        return self.outcome == "pass"

    def __post_init__(self) -> None:
        if self.reason is not None:
            self.reason = self.reason[:REASON_MAX_CHARS]
        if self.outcome == "fail" and not self.error_kind:
            self.error_kind = "unknown"
        elif self.outcome == "pass":
            self.error_kind = ""


def failed(reason: str, *, kind: ErrorKind, **extra: Any) -> NodeResult:
    """A failed result with a reason and the keyword of its failure (ADR-112); a node that could not even start fails like this."""
    return NodeResult("fail", reason=reason, error_kind=kind, **extra)
