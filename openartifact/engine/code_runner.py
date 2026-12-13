"""Runs the text of a Code node as a child process, bounded in time, output and resources.

The code is written to a fresh private directory under the system temp directory (together with
``context.json``, the run context, read-only; it goes with the directory) and run with
``sh`` or the application's own Python (``-I``, isolated). The environment holds ``PATH``, ``LANG``,
``HOME``, the secrets the node asked for (``NAME=value``) and one random marker
(``OPENARTIFACT_CODE_RUN``, see ``code_registry``); never an application setting: the API token and the
secret key stay with the application. The child leads its own process group so that a timeout or a
stopped run ends it together with everything it started.

Hardening, applied by a small Python wrapper that sets the limits and then replaces itself by the real
process (so no ``preexec_fn`` in a threaded program): ``RLIMIT_CPU`` (timeout plus a margin),
``RLIMIT_AS`` (memory), ``RLIMIT_NPROC`` (processes added; the kernel counts per user, so the limit is
the user's current count plus the setting, and root is exempt), ``RLIMIT_FSIZE``, ``RLIMIT_NOFILE`` and no
core files. If a limit cannot be applied the node fails instead of running unlimited. Where the
``resource`` module does not exist the code runs without limits and the result's reason says so.
``PR_SET_PDEATHSIG`` makes the kernel kill the direct child if the application is killed hard; what
the code started in the background is cleaned up by the next start (``code_registry``).

The application process is made non-dumpable before the first child starts (``security.
protect_process_memory``), so the code cannot read the token and secret key from ``/proc/<ppid>/environ``.
The database file stays readable to it (same user); stored credentials are encrypted with a key derived
from the secret key. In open mode (no API token) Code nodes do not run unless
``OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN`` is on (see ``executors``).

NOT covered, whatever the limits: there is no network namespace (the code can reach every address the
application can, including the metadata and internal services that HTTP nodes refuse), no filesystem
isolation (it reads and writes what the application's user can) and it runs as the application's own
user. Memory and process limits are per process / per user, not a cgroup. The switch
``OPENARTIFACT_CODE_NODES_ENABLED`` stays the way to forbid Code nodes. The children belong to this
process: on a graceful shutdown they are ended with their runs.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import signal
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openartifact.engine import code_registry
from openartifact.engine.context import FULL_OUTPUT_LIMIT_CHARS, ContextError, check_vars
from openartifact.engine.limits import current as limits_in_effect
from openartifact.engine.results import NodeResult, failed
from openartifact.runtime import protocol
from openartifact.runtime.base import ExecutionRuntime, Job
from openartifact.runtime.protocol import JobOutcome, StreamOutput, refusal
from openartifact.security import protect_process_memory

try:
    import resource
except ImportError:  # not a Unix: no limits can be applied
    resource = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

KILL_GRACE_SECONDS = 2.0
#: How often the exit of the process is looked at.
EXIT_POLL_SECONDS = 0.02
#: How long to wait for the pipes to close after the process ended (a background child may hold them).
DRAIN_SECONDS = 1.0
#: The tail of stdout always kept, so the last line (the result protocol) survives truncation: the runner's own (``runtime.protocol.TAIL_BYTES``,
#: ADR-178), so the application and the runner of one image keep the same; it holds the longest result line (data up to MAX_DATA_JSON_CHARS, vars 32 KiB).
TAIL_BYTES = protocol.TAIL_BYTES
#: The most ``data`` may be as JSON text (ADR-142, addendum 2026-12-12): as much as the whole output of a node, so a few fields of the standard length
#: (100,000 characters each) fit. The run context does not limit it: a node's data that does not fit the context is shed from it and read whole from the
#: step (ADR-174, addendum 4). The value at the default size: the node reads the whole output in effect, ``limits.current().full_output_chars`` (a value
#: kept whole and 64 KiB; in a run the size the execution froze, ADR-178).
MAX_DATA_JSON_CHARS = FULL_OUTPUT_LIMIT_CHARS
TRUNCATED_MARK = "[output truncated]"
#: CPU time a process may use beyond the wall-clock timeout before the kernel ends it.
CPU_MARGIN_SECONDS = 5
#: The file in the node's working directory that holds the run context (JSON, written before the start).
CONTEXT_FILE = "context.json"
#: The wrapper exits with this code, after this first line on stderr, when a limit cannot be applied.
LIMIT_FAILED_CODE = 125
LIMIT_FAILED_MARK = "OPENARTIFACT_LIMITS:"
NO_LIMITS_NOTE = "Resource limits are not available on this platform; the code ran without them"
_MEMORY_SIGNS = ("MemoryError", "Cannot allocate memory", "out of memory", "std::bad_alloc")

_WRAPPER = f"""
import json, os, sys
spec = json.loads(sys.argv[1])
def fail(text):
    sys.stderr.write("{LIMIT_FAILED_MARK} " + text + "\\n")
    os._exit({LIMIT_FAILED_CODE})
if os.getppid() != spec["ppid"]:
    os._exit(1)
try:
    import resource
    for name, (soft, hard) in spec["rlimits"].items():
        number = getattr(resource, name)
        _, current = resource.getrlimit(number)
        if current != resource.RLIM_INFINITY:
            hard = min(hard, current)
            soft = min(soft, hard)
        resource.setrlimit(number, (soft, hard))
except Exception as error:
    fail(type(error).__name__ + ": " + str(error))
import signal
for name in ("SIGPIPE", "SIGXFSZ"):  # Python ignores these; the code must get the defaults
    signal.signal(getattr(signal, name), signal.SIG_DFL)
try:
    import ctypes
    ctypes.CDLL(None).prctl(1, signal.SIGKILL)
except Exception:
    pass
argv = sys.argv[2:]
os.execvp(argv[0], argv)
"""


@dataclass(frozen=True)
class CodeLimits:
    """What a Code node's process may use (see the ``code_*_limit`` settings)."""

    memory_mb: int = 512
    processes: int = 64
    file_mb: int = 64
    open_files: int = 256


class _Stream:
    """Collects one pipe: the first ``limit`` bytes, the last ``TAIL_BYTES`` and whether it was cut."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.head = bytearray()
        self.tail = b""
        self.cut = False

    async def read(self, reader: asyncio.StreamReader) -> None:
        while chunk := await reader.read(65536):
            room = self.limit - len(self.head)
            if room > 0:
                self.head += chunk[:room]
            if len(chunk) > max(room, 0):
                self.cut = True
            self.tail = (self.tail + chunk)[-TAIL_BYTES:]

    def text(self) -> str:
        text = self.head.decode("utf-8", errors="replace")
        return f"{text}\n{TRUNCATED_MARK}" if self.cut else text


def _environment(home: str, extra: Mapping[str, str], marker: str) -> dict[str, str]:
    return {
        **extra,
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "HOME": home,
        code_registry.MARKER_VARIABLE: marker,
    }


def _user_tasks() -> int:
    """Processes and threads of this user (what ``RLIMIT_NPROC`` counts); 0 if ``/proc`` is missing."""
    uid = os.getuid()
    own = str(os.getpid())
    total = 0
    with contextlib.suppress(OSError):
        for item in os.scandir("/proc"):
            if item.name == own:  # a non-dumpable process may not show our uid: count it by hand
                total += len(os.listdir("/proc/self/task"))
            elif item.name.isdigit():
                with contextlib.suppress(OSError):
                    if item.stat().st_uid == uid:
                        total += len(os.listdir(f"{item.path}/task"))
    return total


def _rlimits(limits: CodeLimits, timeout_seconds: int, baseline_tasks: int) -> dict[str, list[int]]:
    cpu = max(1, timeout_seconds + CPU_MARGIN_SECONDS)
    megabyte = 1024 * 1024
    return {
        "RLIMIT_CPU": [cpu, cpu + 1],  # SIGXCPU first, SIGKILL a second later
        "RLIMIT_AS": [limits.memory_mb * megabyte] * 2,
        "RLIMIT_NPROC": [baseline_tasks + limits.processes] * 2,
        "RLIMIT_FSIZE": [limits.file_mb * megabyte] * 2,
        "RLIMIT_NOFILE": [limits.open_files] * 2,
        "RLIMIT_CORE": [0, 0],
    }


def _kill_group(pid: int, sig: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, sig)


def _protocol(tail: str) -> dict[str, Any] | None:
    """The result protocol: the last non-empty line of stdout is a JSON object with a boolean ``ok``."""
    lines = [line for line in tail.splitlines() if line.strip()]
    if not lines:
        return None
    try:
        value = json.loads(lines[-1])
    except ValueError:
        return None
    if isinstance(value, dict) and isinstance(value.get("ok"), bool):
        return value
    return None


def _text(stream: StreamOutput) -> str:
    return f"{stream.head}\n{TRUNCATED_MARK}" if stream.cut else stream.head


def _combine(stdout: StreamOutput, stderr: StreamOutput) -> str:
    out = _text(stdout)
    err = _text(stderr)
    if not err:
        return out
    return f"{out}{'' if out.endswith(chr(10)) or not out else chr(10)}[stderr]\n{err}"


def _noted(result: NodeResult, note: str | None) -> NodeResult:
    """Say in the reason what the runtime noted (only the local one does: no limits could be applied on this platform)."""
    if note:
        result.reason = f"{result.reason}. {note}" if result.reason else note
        result.__post_init__()
    return result


def _exit_reason(code: int, output: str, limits: CodeLimits) -> str:
    """Why a process ended with a nonzero ``code``; names the resource limit when it is the likely cause."""
    if code < 0:
        if -code == signal.SIGXCPU:
            return "CPU time limit exceeded"
        if -code == signal.SIGXFSZ:
            return f"File size limit exceeded ({limits.file_mb} MiB)"
        return f"Killed by signal {-code}"
    if "File too large" in output:
        return f"Exit code {code} (file size limit of {limits.file_mb} MiB exceeded?)"
    if any(sign in output for sign in _MEMORY_SIGNS):
        return f"Exit code {code} (memory limit of {limits.memory_mb} MiB exceeded?)"
    return f"Exit code {code}"


async def _exited(process: asyncio.subprocess.Process) -> None:
    """Return when the process has exited, whatever still holds its pipes open.

    ``Process.wait()`` also waits until the pipes are closed, so a background child that keeps stdout
    (``sleep 300 &`` without a redirect) would hold the node until the timeout although the shell is
    long done. ``returncode`` is set the moment the process exits.
    """
    while process.returncode is None:
        await asyncio.sleep(EXIT_POLL_SECONDS)


async def run_code(
    language: str,
    code: str,
    timeout_seconds: int,
    output_limit_bytes: int,
    *,
    env: Mapping[str, str] | None = None,
    limits: CodeLimits | None = None,
    node_id: str = "",
    context_json: str | None = None,
) -> NodeResult:
    """Run ``code`` (``sh`` or ``python``) as a child of this process and return how it ended: the local runtime, no isolation.

    Passes on exit code 0 (unless the result protocol says ``ok: false``). Fails on any other exit
    code, on a timeout ("Timeout after N s"), on a resource limit that stops it and when the code is
    empty. ``context_json`` becomes the read-only file ``context.json`` in the working directory
    (a temporary file: it is removed with the directory). ``env`` (the secrets the node asked for) is
    added to the environment. The child and everything in its process group are killed on a timeout and when
    this task is cancelled; a process that leaves the group is not (ADR-113: only the sandbox ends it).
    """
    limits = limits or CodeLimits()
    if not code.strip():
        return failed("The code is empty", kind="invalid_input")
    outcome = await _run_process(
        language,
        code,
        timeout_seconds,
        output_limit_bytes,
        env=env or {},
        limits=limits,
        node_id=node_id,
        context_json=context_json,
    )
    return interpret(outcome, timeout_seconds, limits.memory_mb, limits.file_mb)


def interpret(
    outcome: JobOutcome, timeout_seconds: int, memory_mb: int, file_mb: int
) -> NodeResult:
    """The node result of a job's outcome, the same for every runtime (ADR-113): exit code, result protocol, error kinds."""
    if outcome.error is not None:
        return failed(outcome.error, kind=outcome.error_kind or "unknown")
    output = _combine(outcome.stdout, outcome.stderr)
    limits = CodeLimits(memory_mb=memory_mb, file_mb=file_mb)
    if outcome.timed_out:
        return _noted(
            NodeResult(
                "fail",
                exit_code=outcome.exit_code,
                output=output,
                reason=f"Timeout after {timeout_seconds} s",
                error_kind="timeout",
                duration=outcome.duration,
            ),
            outcome.note,
        )
    code_returned = -outcome.signal if outcome.signal else outcome.exit_code
    if code_returned is None:
        return failed("The code did not report how it ended", kind="unknown")
    report = _protocol(outcome.stdout.tail)
    reason = report.get("reason") if report else None
    data = report.get("data") if report else None
    if not isinstance(reason, str):
        reason = None
    most = limits_in_effect().full_output_chars
    too_long = isinstance(data, dict) and len(json.dumps(data)) > most
    if not isinstance(data, dict) or too_long:
        data = None
    said = f"'data' is longer than {most} characters as JSON: put long text in the output"
    if too_long and code_returned == 0 and not (report and report["ok"] is False):
        # never left out without a word: a node that would pass fails and says why
        return _noted(
            NodeResult(
                "fail",
                0,
                output,
                f"The result of the code does not fit: {said}",
                None,
                outcome.duration,
                error_kind="invalid_input",
            ),
            outcome.note,
        )
    if outcome.out_of_memory:
        reason = f"Memory limit of {memory_mb} MiB exceeded"
    if code_returned != 0:
        if reason is None:
            reason = _exit_reason(code_returned, output, limits)
        reason = f"{reason} ({said}; it was left out)" if too_long else reason
        return _noted(
            NodeResult(
                "fail",
                code_returned,
                output,
                reason,
                data,
                outcome.duration,
                error_kind="script_failed",
            ),
            outcome.note,
        )
    if report is not None and report["ok"] is False:
        why = reason or "The code reported ok: false"
        return _noted(
            NodeResult(
                "fail",
                0,
                output,
                f"{why} ({said}; it was left out)" if too_long else why,
                data,
                outcome.duration,
                error_kind="script_failed",
            ),
            outcome.note,
        )
    variables = None
    if report is not None and "vars" in report:
        try:
            variables = check_vars(report["vars"])
        except ContextError as error:
            return _noted(
                NodeResult(
                    "fail",
                    0,
                    output,
                    f"Invalid vars: {error}",
                    data,
                    outcome.duration,
                    error_kind="invalid_input",
                ),
                outcome.note,
            )
    result = NodeResult("pass", 0, output, None, data, outcome.duration)
    result.variables = variables
    return _noted(result, outcome.note)


def _stream_output(stream: _Stream) -> StreamOutput:
    return StreamOutput(
        head=stream.head.decode("utf-8", errors="replace"),
        tail=stream.tail.decode("utf-8", errors="replace"),
        cut=stream.cut,
    )


async def _run_process(
    language: str,
    code: str,
    timeout_seconds: int,
    output_limit_bytes: int,
    *,
    env: Mapping[str, str],
    limits: CodeLimits,
    node_id: str,
    context_json: str | None,
) -> JobOutcome:
    """Start the code as a child of this process and collect how it ended (the raw outcome, not yet a node result)."""
    started = time.monotonic()
    note = NO_LIMITS_NOTE if resource is None else None
    protect_process_memory()  # before the first child exists: it must not read our /proc/<pid>/environ
    directory = tempfile.mkdtemp(prefix=code_registry.DIRECTORY_PREFIX)  # mode 0700
    process: asyncio.subprocess.Process | None = None
    readers: list[asyncio.Task[None]] = []
    entry: Path | None = None
    try:
        script = Path(directory) / ("script.py" if language == "python" else "script.sh")
        script.write_text(code, encoding="utf-8")
        if context_json is not None:
            context_file = Path(directory) / CONTEXT_FILE
            context_file.write_text(context_json, encoding="utf-8")
            context_file.chmod(0o400)
        argv = [sys.executable, "-I", str(script)] if language == "python" else ["sh", str(script)]
        marker = code_registry.new_marker()
        if resource is not None:
            baseline = await asyncio.to_thread(_user_tasks)
            spec = {"ppid": os.getpid(), "rlimits": _rlimits(limits, timeout_seconds, baseline)}
            argv = [sys.executable, "-I", "-c", _WRAPPER, json.dumps(spec), *argv]
        else:
            logger.warning(NO_LIMITS_NOTE)
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=directory,
                env=_environment(directory, env, marker),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
        except OSError:
            return refusal("The process could not be started", "unknown")
        assert process.stdout is not None and process.stderr is not None
        entry = code_registry.record(process.pid, node_id, marker, directory)
        stdout, stderr = _Stream(output_limit_bytes), _Stream(output_limit_bytes)
        readers += [
            asyncio.create_task(stdout.read(process.stdout)),
            asyncio.create_task(stderr.read(process.stderr)),
        ]
        timed_out = False
        try:
            await asyncio.wait_for(_exited(process), timeout_seconds)
        except TimeoutError:
            timed_out = True
            _kill_group(process.pid, signal.SIGTERM)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(_exited(process), KILL_GRACE_SECONDS)
        _kill_group(process.pid, signal.SIGKILL)  # whatever it left behind
        _, pending = await asyncio.wait(readers, timeout=DRAIN_SECONDS)
        for task in pending:
            task.cancel()
        duration = time.monotonic() - started
        code_returned = process.returncode
        if (
            not timed_out
            and resource is not None
            and code_returned == LIMIT_FAILED_CODE
            and stderr.text().startswith(LIMIT_FAILED_MARK)
        ):
            detail = stderr.text().splitlines()[0][len(LIMIT_FAILED_MARK) :].strip()
            return refusal(f"The resource limits could not be applied ({detail[:200]})", "unknown")
        return JobOutcome(
            exit_code=code_returned,
            stdout=_stream_output(stdout),
            stderr=_stream_output(stderr),
            timed_out=timed_out,
            duration=duration,
            note=note,
        )
    finally:
        # also on cancellation (the run was stopped): nothing of the node may stay alive
        code_registry.forget(entry)
        if process is not None:
            _kill_group(process.pid, signal.SIGKILL)
            if process.returncode is None:  # cancelled: reap it so that no transport is left open
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(_exited(process), KILL_GRACE_SECONDS)
        for task in readers:
            task.cancel()
        shutil.rmtree(directory, ignore_errors=True)


class LocalRuntime:
    """The code as a child of the application (``OPENARTIFACT_CODE_RUNTIME=unsandboxed``): rlimits and a process group, no
    isolation. It reaches the database, the network and every process of the application's user; for development and tests only
    (ADR-113, section 6.5)."""

    name = "unsandboxed"

    async def run(self, job: Job) -> JobOutcome:
        limits = job.policy.limits
        if (
            job.policy.job_kind == "script"
        ):  # a Code node never runs as a child of the application (ADR-118)
            return refusal(
                "The Code node runs only in the sandbox (OPENARTIFACT_CODE_RUNTIME=sandbox)",
                "unavailable",
            )
        if job.policy.network or job.policy.workspace is not None:
            return refusal(
                "Network and workspace grants need the sandbox runtime (OPENARTIFACT_CODE_RUNTIME=sandbox)",
                "permission_denied",
            )
        return await _run_process(
            job.policy.language,
            job.code,
            limits.timeout_seconds,
            limits.output_bytes,
            env=job.env,
            limits=CodeLimits(
                limits.memory_mb, limits.processes, limits.file_mb, limits.open_files
            ),
            node_id=job.node_id,
            context_json=job.context_json,
        )


async def execute(
    job: Job, runtime: ExecutionRuntime, audit: Callable[..., Awaitable[None]] | None = None
) -> NodeResult:
    """Run one job on ``runtime`` and interpret its outcome: the one path of Execute Command, its tool and a Code Node.

    ``audit`` writes the security event of the run (WP-06): the runtime, the language, what was granted and how it ended;
    never the code, the output or a secret's value (only how many secrets the job had)."""
    if not job.code.strip():
        return failed("The code is empty", kind="invalid_input")
    limits = job.policy.limits
    outcome = await runtime.run(job)
    result = interpret(outcome, limits.timeout_seconds, limits.memory_mb, limits.file_mb)
    if audit is not None:
        await audit(
            "code.run",
            "ok"
            if outcome.error is None
            else "refused"
            if outcome.error_kind == "permission_denied"
            else "failed",
            job.node_id,
            {
                "kind": job.policy.kind,
                "runtime": runtime.name,
                "language": job.policy.language,
                "network": job.policy.network,
                "workspace": job.policy.workspace.name if job.policy.workspace else "",
                "workspace_access": job.policy.workspace.access if job.policy.workspace else "",
                "secrets": len(job.env),
                "outcome": result.outcome,
                "exit_code": result.exit_code,
                "timed_out": outcome.timed_out,
            },
        )
    return result
