"""What an adapter of an external coding-agent CLI is, and what every adapter returns (ADR-116).

An adapter does two things and nothing else: from a task (a prompt, a model, options) it **builds** the job (the program, its
order, the environment and the limits), and from the job's outcome it **parses** the result. It never starts anything itself; the
runner does. Secrets are not part of the task: they are handed to :meth:`CliAdapter.build` and leave it only as the job's
environment, which reaches the job over stdin (ADR-113).
"""

from __future__ import annotations

import functools
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from openartifact.agents.external import job_script
from openartifact.runtime.protocol import RELAY_MOUNT, JobOutcome

#: The names of the job's secrets in its environment: what ``job_script`` reads.
MODEL_KEY_ENV = "AGENT_MODEL_KEY"
GIT_TOKEN_ENV = "AGENT_GIT_TOKEN"
#: Where the tools volume is mounted in an agent job, and the CLI a pointer of the installer leads to.
TOOLS_ROOT = "/tools"
REPOSITORY_DIRECTORY = "/workspace/repo"
WORKSPACE_DIRECTORY = "/workspace"
BRANCH_PREFIX = "openartifact/run-"
#: What a branch name is, in words: the rule of the job (``job_script.is_branch_name``), said wherever a name the user gave is refused.
BRANCH_NAME_RULE = (
    "a branch name such as export-csv: it starts with a letter or digit, has only letters, digits, dots, underscores, "
    "slashes and dashes (at most 101 characters), has no .. and does not end in .lock or /"
)
#: The port of the bridge in an agent job that uses the relay (ADR-184, section 5.4): on ``127.0.0.1`` of the job's own network, so that only the job's
#: own processes reach it. The one place that names it; the CLI's address of the model server is built from it. Above the well-known ports and below the
#: range Linux hands out to outgoing connections (from 32768), so that nothing of the job holds it when the bridge starts.
RELAY_PORT = 18484
#: Where the relay's socket is in the job: in the volume the runner mounts read-only at :data:`~openartifact.runtime.protocol.RELAY_MOUNT`. The name of the
#: file is the one the application's relay gives its socket by default (the directory of ``OPENARTIFACT_RELAY_SOCKET`` is the volume).
RELAY_SOCKET = f"{RELAY_MOUNT}/relay.sock"
URL_PATTERN = re.compile(r"https?://[A-Za-z0-9._-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~%/-]*)?")


class AdapterError(ValueError):
    """The task cannot be turned into a job; the message is safe to show."""


@dataclass(frozen=True)
class GitTarget:
    """A repository to clone, and the branch the run works on (new, or one that is continued). The token is not here: it is a secret."""

    url: str
    base: str = "main"
    branch: str = ""
    #: The user gave ``branch`` (ADR-183), the engine did not make it up: the job looks at the remote first, refuses its default branch,
    #: continues a branch that is there, and pushes so that it can only add to what the run started from.
    named: bool = False
    #: What the job does with a named branch that is not in the repository: ``create`` it from the base branch, or ``fail``.
    missing: str = "create"
    #: The branch the work goes back to (ADR-183): the job clones the whole history, fetches it into ``origin/TARGET`` and says how the branch
    #: stands to it. Empty: none. Never pushed to.
    target: str = ""
    #: Merge the target into the working branch before the CLI starts (ADR-183, increment 3): a clean merge is committed by the job, a conflicted one is
    #: left in progress for the CLI, and nothing is pushed while a conflict is left. Needs a target, a named branch and a run that pushes.
    bring_in: bool = False
    #: The branch names the operator protects (``OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES``): a run never works on one of them.
    protected: tuple[str, ...] = ()
    user_name: str = "OpenArtifact"
    user_email: str = "agent@openartifact.invalid"
    commit_message: str = "Changes by an external coding agent"
    push: bool = True
    username: str = "x-access-token"
    #: The one host the token may be asked for in the job (``token_host.py``); the askpass helper answers for no other. Empty: no check
    #: (a run without a token has none to send).
    token_host: str = ""


@dataclass(frozen=True)
class AgentTask:
    """What to run: the prompt, the model and the options that are not secret."""

    prompt: str
    model: str | None = None
    #: ``None``: no limit of turns, the CLI is started without ``--max-turns``. Only the author of the agent sets one; the job's time limit is the guard.
    max_turns: int | None = None
    #: ``--bare``: no hooks, MCP servers, plugins or CLAUDE.md of the repository. The safe default: a repository's own settings run
    #: with the model key in the environment. Off only for a repository the operator trusts (ADR-116).
    bare: bool = True
    #: The model server (a gateway); ``None``: the CLI's own default.
    base_url: str | None = None
    #: The provider the agent chose (``ext_provider``), where it changes what the adapter builds: the form of Claude Code's key and the custom
    #: provider of OpenCode for a gateway (ADR-116, update of 2026-12-13). ``None``: what the model says (OpenCode) or the adapter's default.
    provider: str | None = None
    git: GitTarget | None = None
    #: The hard time limit of the job in seconds (the runner has a ceiling of its own).
    timeout_seconds: int = 900
    #: The run's model calls go through the application's relay (ADR-184): the job asks the runner for the relay's volume (``config``'s ``relay``) and its
    #: order has the block ``relay`` that makes the job script start the bridge on ``127.0.0.1:RELAY_PORT`` before the CLI. It carries no token and no address:
    #: what the CLI is told to call (:func:`relay_address`) is the adapter's matter, and the model key handed to ``build`` is the run's token. A run whose model
    #: server is the relay (OpenCode with the provider ``openai-compatible``) has no ``base_url`` of its own: the adapter refuses one.
    relay: bool = False


def relay_address() -> str:
    """The address of the bridge in the job as a CLI is told it: the model server of a run that goes through the relay (ADR-184, 5.4). An adapter adds its
    CLI's own path (OpenCode ``/v1``); no token and no key is part of it."""
    return f"http://127.0.0.1:{RELAY_PORT}"


def relay_order() -> dict[str, Any]:
    """The block ``relay`` of an order whose run uses the relay: where the job script listens, and the socket it copies to."""
    return {"port": RELAY_PORT, "socket": RELAY_SOCKET}


def job_config(task: AgentTask) -> dict[str, Any]:
    """The policy settings of the job of ``task``: its time limit, the network every CLI run needs (git and the CLI's own start-up), and the relay when
    the run uses it."""
    config: dict[str, Any] = {"timeout_seconds": task.timeout_seconds, "network": True}
    if task.relay:
        config["relay"] = True
    return config


@dataclass(frozen=True)
class JobSpec:
    """The job an adapter builds: the policy settings, the program, the order (the run context) and the environment."""

    config: Mapping[str, Any]
    code: str
    context_json: str
    #: ``AGENT_MODEL_KEY`` and ``AGENT_GIT_TOKEN``: the values of the secrets by their names in the job.
    env: Mapping[str, str]


@dataclass(frozen=True)
class GitResult:
    """What the job did with the repository."""

    branch: str
    base: str | None = None
    pushed: bool = False
    #: The commit the run started from: the tip of the branch it continued, or the base branch's commit for a branch it made. ``None``: the job
    #: did not say (it stopped before the clone).
    started_from: str | None = None
    #: The run made the branch on the remote: it pushed, and the branch was not there before.
    created: bool = False
    commit: str | None = None
    #: The commit that was pushed; ``None`` when nothing was.
    head: str | None = None
    changed_files: tuple[str, ...] = ()
    diffstat: str = ""
    reason: str | None = None
    #: The target the run was given and the commit it was at when the job fetched it (ADR-183); ``None``: no target.
    target: str | None = None
    target_head: str | None = None
    #: How the working branch stands to ``target_head``: it contains it (delivery would be a fast-forward), and how many commits it has that the target
    #: lacks (``ahead``) and the target has that it lacks (``behind``). ``None``: not known (no target, or the job could not say).
    target_contained: bool | None = None
    ahead: int | None = None
    behind: int | None = None
    #: What became of the merge of the target (``bring_in``): ``not_asked``, ``up_to_date``, ``merged``, ``conflicts_resolved``, ``conflicts_left`` or
    #: ``aborted`` (ADR-183 6.8); ``None``: no target. ``conflicts``: the files that conflicted (at most 50), the ones still in conflict for ``conflicts_left``.
    merged: str | None = None
    conflicts: tuple[str, ...] = ()


@dataclass(frozen=True)
class AgentResult:
    """How an external agent's run ended: small, the same for every CLI. ``is_error`` is the CLI's own verdict (its result event),
    not the exit status of the job; a run that printed no verdict is an error with ``error`` saying why."""

    text: str = ""
    is_error: bool = True
    subtype: str | None = None
    num_turns: int | None = None
    cost_usd: float | None = None
    usage: Mapping[str, Any] = field(default_factory=dict)
    cli_version: str | None = None
    model: str | None = None
    permission_denials: tuple[str, ...] = ()
    git: GitResult | None = None
    exit_code: int | None = None
    duration: float = 0.0
    #: Why there is no verdict (the job did not run, timed out, the CLI is not installed ...); ``None`` when the CLI gave one.
    error: str | None = None
    error_kind: str | None = None
    timed_out: bool = False
    #: A failed run only (:func:`cli_output_end`): the end of what the CLI printed, cleaned and masked; ``""`` for a run that went well.
    cli_output_end: str = ""


class CliAdapter(Protocol):
    """One CLI. ``name`` is the name of its directory in the tools volume and of its install order."""

    name: str

    def build(
        self, task: AgentTask, *, model_key: str, git_token: str | None = None
    ) -> JobSpec: ...

    def parse(self, outcome: JobOutcome) -> AgentResult: ...


#: What an agent job that the sandbox killed for its memory is told to have been: the reason, and where the operator sets the limit
#: (the job gets at least what its kind needs, a higher limit of the operator wins, the runner's ceiling cuts it).
OUT_OF_MEMORY = (
    "The job ran out of memory and was stopped: the agent used more than its memory limit "
    "(raise OPENARTIFACT_CODE_MEMORY_LIMIT_MB; the runner's ceiling is OPENARTIFACT_RUNNER_MEMORY_MAX_MB)"
)


#: What a named branch that is not in the repository may mean (the job script's own list): ``create`` it from the base branch, or ``fail``.
MISSING_CHOICES = job_script.MISSING_CHOICES
#: What the setting is called where a refusal names it, and the sentence that says what it may be (one text for the adapter, the job and the settings).
MISSING_CHOICE_RULE = "The setting If the branch does not exist is create or fail"
#: What the setting Bring in the target first needs (ADR-183): a merge is made into a branch the user named and is pushed, from a target.
BRING_IN_RULE = (
    "Bring in the target first needs a target, a branch with a name and a run that pushes"
)
#: What the job says of the merge of the target (``git.merged``, ADR-183 6.8).
MERGED = ("not_asked", "up_to_date", "merged", "conflicts_resolved", "conflicts_left", "aborted")


#: The most of the CLI's own output a failed step keeps (bytes of UTF-8): the end of it, cut on a line boundary. The runner's tail of the job is far larger.
CLI_OUTPUT_END_BYTES = 2048
#: How much of the end of a stream is looked at before the cut: the masking and the cleaning work on this much, never on the whole 4 MiB tail.
_CLI_OUTPUT_SCAN_BYTES = 64 * 1024
_JOB_MARKS = ("OA-STEP ", "OA-GIT ", "OA-LAST ")
_TERMINAL_CODES = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\r")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
#: Token forms that are masked wherever they show up, besides the values the service masks (the run's model key and git token): GitHub tokens, the relay's
#: ``oar_`` token, ``sk-`` keys, and the value after ``Authorization:``, ``Bearer`` or ``token=``-like names. There is no shared helper for forms; the service's
#: value masking is the first line, this is the second.
_TOKEN_FORMS = re.compile(
    r"(?i)(?:github_pat_|gh[pousr]_|oar_|sk-)[A-Za-z0-9_-]{8,}"
    r"|(?<=bearer )[^\s\"',]+"
    r"|(?<=authorization: )(?:basic |bearer |token )?[^\s\"',]+"
)


def cli_output_end(outcome: JobOutcome, limit: int = CLI_OUTPUT_END_BYTES) -> str:
    """The end of what the CLI printed, for a step that failed: its stderr, after the plain lines of its stdout.

    Not the job script's own lines (``OA-*``) and not the CLI's JSON events (the adapter reads those; they are large and say the same as the reason).
    Terminal colors and control characters are removed, token forms are masked, and the end is cut from the front on a line boundary to ``limit`` bytes.
    The text is foreign: it is only ever shown as text and never read as a template.
    """
    lines: list[str] = []
    for stream in (outcome.stdout, outcome.stderr):
        text = stream.tail[-_CLI_OUTPUT_SCAN_BYTES:]
        if stream.cut or len(stream.tail) > len(text):
            text = text.partition("\n")[2]  # it starts inside a line
        for line in text.splitlines():
            line = _CONTROL.sub("", _TERMINAL_CODES.sub("", line)).rstrip()
            if line and not line.startswith(_JOB_MARKS) and not line.startswith("{"):
                lines.append(_TOKEN_FORMS.sub("***", line))
    kept: list[str] = []
    size = 0
    for line in reversed(lines):
        size += len(line.encode()) + 1
        if size > limit:
            if not kept:  # one line longer than the limit: its end
                kept.append(line.encode()[-limit:].decode(errors="ignore"))
            break
        kept.append(line)
    return "\n".join(reversed(kept))


def is_branch_name(name: str) -> bool:
    """Whether ``name`` is a branch name the job accepts (the job script's own rule, so that both say the same)."""
    return job_script.is_branch_name(name)


def check_url(url: str, what: str) -> str:
    """``url`` as it is when it is a plain address without credentials; :class:`AdapterError` otherwise."""
    if URL_PATTERN.fullmatch(url) is None or "@" in url:
        raise AdapterError(f"The {what} is not a plain address without credentials")
    return url


@functools.cache
def job_program() -> str:
    """The text of the job script: the program of every agent job, read from the application's own file."""
    return Path(job_script.__file__).read_text(encoding="utf-8")
