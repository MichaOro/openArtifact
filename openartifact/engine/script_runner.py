"""The Code node (ADR-118): runs Python in a job of the sandbox and turns what the script handed back into a node result.

The script is untrusted and its result is checked here, never in the container: the container's host only carries it. The script sets
``result`` to an object with

* ``output`` (text, optional): the node's output; without it the output is what the script printed,
* ``data`` (an object, optional): small structured values for later nodes (``${(Code).data.key}``); at most
  the whole output a run keeps as JSON (:data:`MAX_DATA_JSON_CHARS` characters at the default size, ADR-178), and never the key ``files`` (the application sets it),
* ``files`` (a list of ``{"path": ..., "content": ...}``, optional): text files, up to :data:`MAX_FILES`, :data:`MAX_FILE_BYTES` each and
  :data:`MAX_TOTAL_BYTES` together, each path relative and inside the run's work folder.

The checked files are on :attr:`NodeResult.files` (the seam for the work folder of an execution, card #232, which is not built); the run
context gets only their paths, sizes and checksums in ``data["files"]``. The step's ``detail`` shows each file's path, size, checksum and a
shortened excerpt (:func:`files_detail`) until that folder exists.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from openartifact.engine.code_runner import MAX_DATA_JSON_CHARS as CODE_MAX_DATA_JSON_CHARS
from openartifact.engine.code_runner import (
    TRUNCATED_MARK,
    CodeLimits,
    _exit_reason,
    _noted,
    _text,
)
from openartifact.engine.context import ContextError, RunView, parse
from openartifact.engine.limits import current as limits_in_effect
from openartifact.engine.results import FileLimits, NodeResult, ResultFile, failed
from openartifact.runtime import file_paths
from openartifact.runtime.base import ExecutionRuntime, Job
from openartifact.runtime.protocol import JobOutcome

logger = logging.getLogger(__name__)

#: The defaults of the limits of a node's files (the instance sets them, ``OPENARTIFACT_RUN_FILES_*``): see :class:`FileLimits`.
DEFAULT_FILE_LIMITS = FileLimits()
MAX_FILES = DEFAULT_FILE_LIMITS.max_files
MAX_FILE_BYTES = DEFAULT_FILE_LIMITS.max_file_bytes
MAX_TOTAL_BYTES = DEFAULT_FILE_LIMITS.max_node_bytes
#: The most ``data`` may be as JSON text: the same as the Code node's (ADR-142, addendum 2026-12-12); data that does not fit the run context is shed from it
#: and read whole from the step (ADR-174, addendum 4). The value at the default size: the node reads ``limits.current().full_output_chars`` (ADR-178).
MAX_DATA_JSON_CHARS = CODE_MAX_DATA_JSON_CHARS
RESULT_KEYS = frozenset({"output", "data", "files"})
#: The exit code the host of the script uses when it, and not the script, failed.
HOST_FAILED_CODE = 70
SCRIPT_REQUIRES_RUNNER = (
    "The Code node runs only in the sandbox: it needs the runner (OPENARTIFACT_CODE_RUNTIME=sandbox and a reachable runner, "
    "see the security guide)"
)
SCRIPTS_DISABLED_REASON = "Code nodes are switched off on this instance (OPENARTIFACT_CODE_SCRIPTS_ENABLED=false): set it to true and restart to switch them on"


class ScriptResultError(Exception):
    """The result of a script does not follow the contract; the message says which part and why (it is the node's reason)."""


@dataclass(frozen=True)
class ScriptResult:
    """A script's result after the checks."""

    output: str | None
    data: dict[str, Any]
    files: list[ResultFile]


def check_path(path: Any) -> str:
    """The path of a file as the script gave it, or :class:`ScriptResultError`: relative, plain segments, no ``..``, limited in length
    (the rules are ``runtime/file_paths.py``, the same ones that check the paths of input files)."""
    try:
        return file_paths.check_path(path)
    except file_paths.FilePathError as error:
        raise ScriptResultError(str(error)) from None


def _mib(count: int) -> str:
    """A total limit as the messages name it: whole MiB, and KiB below one MiB."""
    return f"{count // (1024 * 1024)} MiB" if count >= 1024 * 1024 else f"{count // 1024} KiB"


def check_files(raw: Any, limits: FileLimits = DEFAULT_FILE_LIMITS) -> list[ResultFile]:
    """The files of a result, checked: a list of ``{"path", "content"}``; :class:`ScriptResultError` names the first thing wrong."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ScriptResultError("'files' must be a list of {path, content}")
    if len(raw) > limits.max_files:
        raise ScriptResultError(
            f"A result may have at most {limits.max_files} files (this one has {len(raw)})"
        )
    found: list[ResultFile] = []
    seen: dict[str, str] = {}
    total = 0
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"path", "content"}:
            raise ScriptResultError("Each file is an object with exactly 'path' and 'content'")
        path = check_path(item["path"])
        content = item["content"]
        if not isinstance(content, str):
            raise ScriptResultError(
                f"The content of '{path}' is not text: version 1 takes text files only"
            )
        if "\x00" in content:
            raise ScriptResultError(
                f"The content of '{path}' holds a NUL character: it is not text"
            )
        try:
            size = len(content.encode("utf-8"))
        except UnicodeEncodeError:
            raise ScriptResultError(f"The content of '{path}' is not valid Unicode text") from None
        if size > limits.max_file_bytes:
            raise ScriptResultError(
                f"The file '{path}' is {size} bytes, more than the {limits.max_file_bytes // 1024} KiB a file may have"
            )
        total += size
        if total > limits.max_node_bytes:
            raise ScriptResultError(
                f"The files together are more than the {_mib(limits.max_node_bytes)} a result may have"
            )
        folded = path.casefold()
        if folded in seen:
            raise ScriptResultError(
                f"The path '{path}' is used twice (case does not tell paths apart)"
            )
        for other in seen:  # a file and a folder of the same name cannot both exist
            if other.startswith(folded + "/") or folded.startswith(other + "/"):
                raise ScriptResultError(f"The path '{path}' is both a file and a folder")
        seen[folded] = path
        found.append(ResultFile(path, content))
    return found


def parse_result(raw: Any, limits: FileLimits = DEFAULT_FILE_LIMITS) -> ScriptResult:
    """The contract: an object with ``output``, ``data`` and ``files`` (all optional), nothing else."""
    if raw is None:
        return ScriptResult(None, {}, [])
    if not isinstance(raw, dict):
        raise ScriptResultError("'result' must be an object with output, data and files")
    unknown = sorted(set(raw) - RESULT_KEYS)
    if unknown:
        raise ScriptResultError(
            f"'result' has the unknown key '{str(unknown[0])[:40]}': only output, data and files are known"
        )
    output = raw.get("output")
    if output is not None and not isinstance(output, str):
        raise ScriptResultError("'output' must be text")
    data = raw.get("data")
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ScriptResultError("'data' must be an object")
    if "files" in data:
        raise ScriptResultError("'data' may not have the key 'files': give the files in 'files'")
    most = limits_in_effect().full_output_chars
    if len(json.dumps(data, ensure_ascii=False)) > most:
        raise ScriptResultError(
            f"'data' is longer than {most} characters as JSON: put long text in a file or in 'output'"
        )
    return ScriptResult(output, data, check_files(raw.get("files"), limits))


def files_detail(files: list[ResultFile]) -> dict[str, Any] | None:
    """What the step shows of the files: path, size and checksum of each, never the text (ADR-119). ``None``: no files."""
    if not files:
        return None
    shown: list[dict[str, Any]] = []
    for item in files:
        raw = item.content.encode("utf-8")
        shown.append(
            {"path": item.path, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        )
    return {"files": shown}


def _envelope(outcome: JobOutcome) -> dict[str, Any] | None:
    """What the host wrote as the end of the script: ``{"ok": true, "result": ...}`` or ``{"ok": false, "error": ...}``; ``None``: none."""
    if outcome.result is None:
        return None
    try:
        value = json.loads(outcome.result)
    except ValueError:
        return None
    return value if isinstance(value, dict) and isinstance(value.get("ok"), bool) else None


def _cut(text: str, limit_bytes: int) -> str:
    raw = text.encode("utf-8")
    if len(raw) <= limit_bytes:
        return text
    return f"{raw[:limit_bytes].decode('utf-8', errors='ignore')}\n{TRUNCATED_MARK}"


def _error_reason(error: Any) -> str:
    """The reason of a script that raised, from the host's record (the exception's name, its message, the script's line)."""
    if not isinstance(error, dict):
        return "The script failed"
    kind = str(error.get("type") or "Error")[:60]
    message = str(error.get("message") or "")[:500]
    line = error.get("line")
    where = f" (line {line})" if isinstance(line, int) and not isinstance(line, bool) else ""
    return (
        f"The script raised {kind}: {message}{where}"
        if message
        else f"The script raised {kind}{where}"
    )


def interpret_script(
    outcome: JobOutcome,
    timeout_seconds: int,
    memory_mb: int,
    files: FileLimits = DEFAULT_FILE_LIMITS,
) -> NodeResult:
    """The node result of a script job's outcome."""
    if outcome.error is not None:
        return failed(outcome.error, kind=outcome.error_kind or "unknown")
    printed = _text(outcome.stdout)
    notes = _text(
        outcome.stderr
    ).strip()  # the entry's own words (it could not start, the host failed), never the script's
    limits = CodeLimits(memory_mb=memory_mb)
    if outcome.timed_out:
        return NodeResult(
            "fail",
            exit_code=outcome.exit_code,
            output=printed,
            reason=f"Timeout after {timeout_seconds} s",
            error_kind="timeout",
            duration=outcome.duration,
        )
    code_returned = -outcome.signal if outcome.signal else outcome.exit_code
    if code_returned is None:
        return failed("The script did not report how it ended", kind="unknown")
    envelope = _envelope(outcome)
    if outcome.out_of_memory:
        return NodeResult(
            "fail",
            code_returned,
            printed,
            f"Memory limit of {memory_mb} MiB exceeded",
            None,
            outcome.duration,
            error_kind="script_failed",
        )
    if code_returned != 0:
        if envelope is not None and envelope["ok"] is False:
            reason = _error_reason(envelope.get("error"))
        elif code_returned == HOST_FAILED_CODE:
            reason = "The script could not be run (the host of the script failed)"
        else:
            reason = _exit_reason(code_returned, printed, limits)
        shown = f"{printed}\n[stderr]\n{notes}" if notes else printed
        return NodeResult(
            "fail",
            code_returned,
            shown,
            reason,
            None,
            outcome.duration,
            error_kind="script_failed",
        )
    if envelope is None:
        return NodeResult(
            "fail",
            0,
            printed,
            "The script ended without handing back a result (it may have written more than the result allows)",
            None,
            outcome.duration,
            error_kind="result_missing",
        )
    if (
        envelope["ok"] is False
    ):  # the host reports a result it could not write (not JSON, too large)
        return NodeResult(
            "fail",
            0,
            printed,
            _error_reason(envelope.get("error")),
            None,
            outcome.duration,
            error_kind="result_invalid",
        )
    try:
        checked = parse_result(envelope.get("result"), files)
    except ScriptResultError as error:
        return NodeResult(
            "fail",
            0,
            printed,
            f"The result of the script does not fit: {error}",
            None,
            outcome.duration,
            error_kind="result_invalid",
        )
    listing = [
        {
            "path": item.path,
            "size": len(item.content.encode("utf-8")),
            "sha256": hashlib.sha256(item.content.encode("utf-8")).hexdigest(),
        }
        for item in checked.files
    ]
    data = {**checked.data, "files": listing}
    output = printed if checked.output is None else checked.output
    result = NodeResult("pass", 0, output, None, data, outcome.duration)
    result.files = checked.files
    result.detail = files_detail(checked.files)
    return _noted(result, outcome.note)


#: The most the request to the runner may be as JSON text for the input files (the line is bounded to 4 MiB, the code and the context take
#: the rest): control characters grow to six bytes each in it.
MAX_INPUT_JSON_BYTES = 3 * 1024 * 1024


def resolve_input_files(
    setting: Any, view: RunView, limits: FileLimits = DEFAULT_FILE_LIMITS
) -> list[tuple[str, str]]:
    """The input files of a Code node (ADR-119) as ``(path, text)``: each line of the setting names a file of another node, which the view reads
    (``${node:ID.file:PATH}``); the path is the name the line gives or the file's own. Checked as strictly as the files a script returns: plain
    relative paths, none twice, at most the limits; :class:`ScriptResultError` says which line and why (it is the node's reason)."""
    try:
        lines = file_paths.parse_input_lines(str(setting or ""))
    except file_paths.FilePathError as error:
        raise ScriptResultError(f"The input files: {error}") from None
    found: list[tuple[str, str]] = []
    total = 0
    for number, line in enumerate(lines, 1):
        try:
            ref = parse(line.reference[2:-1])
            if ref.field != "file":
                raise ContextError(f"{line.reference} is not a reference to a file")
            text = view.file_text(ref, marked=False)
        except ContextError as error:
            raise ScriptResultError(f"The input files, line {number}: {error}") from None
        path = line.name or ref.file
        size = len(text.encode("utf-8", "replace"))
        if size > limits.max_file_bytes:
            raise ScriptResultError(
                f"The input file '{path}' is {size} bytes, more than the {limits.max_file_bytes // 1024} KiB a file may have"
            )
        total += size
        if total > limits.max_input_bytes:
            raise ScriptResultError(
                f"The input files together are more than the {_mib(limits.max_input_bytes)} one Code node may open"
            )
        found.append((path, text))
    try:
        file_paths.check_distinct([path for path, _ in found])
    except file_paths.FilePathError as error:
        raise ScriptResultError(f"The input files: {error}") from None
    if len(json.dumps(found, ensure_ascii=False).encode("utf-8")) > MAX_INPUT_JSON_BYTES:
        raise ScriptResultError("The input files are too large to be sent to the runner")
    return found


async def execute_script(
    job: Job,
    runtime: ExecutionRuntime,
    output_limit: int,
    audit: Callable[..., Awaitable[None]] | None = None,
    files: FileLimits = DEFAULT_FILE_LIMITS,
) -> NodeResult:
    """Run one script job on ``runtime`` and interpret its outcome. The sandbox only: another runtime refuses it."""
    if not job.code.strip():
        return failed("The code is empty", kind="invalid_input")
    limits = job.policy.limits
    outcome = await runtime.run(job)
    result = interpret_script(outcome, limits.timeout_seconds, limits.memory_mb, files)
    if result.outcome == "pass":
        result.output = _cut(result.output, output_limit)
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
                "network": False,
                "outcome": result.outcome,
                "exit_code": result.exit_code,
                "timed_out": outcome.timed_out,
                "files": len(result.files),
            },
        )
    return result
