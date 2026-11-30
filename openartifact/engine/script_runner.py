"""The Code node (ADR-118): runs Python in a job of the sandbox and turns what the script handed back into a node result.

The script is untrusted and its result is checked here, never in the container: the container's host only carries it. The script sets
``result`` to an object with

* ``output`` (text, optional): the node's output; without it the output is what the script printed,
* ``data`` (an object, optional): small structured values for later nodes (``${(Code).data.key}``); at most
  :data:`MAX_DATA_JSON_CHARS` characters as JSON, and never the key ``files`` (the application sets it),
* ``files`` (a list of ``{"path": ..., "content": ...}``, optional): text files, up to :data:`MAX_FILES`, :data:`MAX_FILE_BYTES` each and
  :data:`MAX_TOTAL_BYTES` together, each path relative and inside the run's work folder.

The checked files are on :attr:`NodeResult.files` (the seam for the work folder of an execution, card #232, which is not built); the run
context gets only their paths, sizes and checksums in ``data["files"]``. The step's ``detail`` shows each file's path, size, checksum and a
shortened excerpt (:func:`files_detail`) until that folder exists.

Where the files come from, two ways and one rule: a script that sets ``result["files"]`` (an empty list is a statement too) gets exactly
those; one that does not gets what it left in its working directory, which the host collects after a successful run (``work_files`` of the
envelope) and which this module checks again by the same rules (:func:`check_collected`), every violation named.
"""

from __future__ import annotations

import hashlib
import json
import logging
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from openartifact.engine.code_runner import (
    TRUNCATED_MARK,
    CodeLimits,
    _exit_reason,
    _noted,
    _text,
)
from openartifact.engine.results import NodeResult, ResultFile, failed
from openartifact.runtime.base import ExecutionRuntime, Job
from openartifact.runtime.protocol import JobOutcome

logger = logging.getLogger(__name__)

MAX_FILES = 50
MAX_FILE_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 5 * 1024 * 1024
MAX_PATH_CHARS = 200
MAX_SEGMENT_CHARS = 100
MAX_PATH_DEPTH = 8
#: What of a segment's characters is allowed besides letters and digits (of any language: Prüfbericht.md is a good name).
PATH_PUNCTUATION = frozenset("._- ")
#: The most ``data`` may be as JSON text: the run context that carries it is limited to 64 KiB for all nodes together.
MAX_DATA_JSON_CHARS = 16384
#: What the step shows of each file (the step's detail, never the run context) and of all files together, in characters.
DETAIL_EXCERPT_CHARS = 2048
DETAIL_TOTAL_CHARS = 64 * 1024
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
    """The path of a file as the script gave it, or :class:`ScriptResultError`: relative, plain segments, no ``..``, limited in length."""
    if not isinstance(path, str) or not path:
        raise ScriptResultError("A file needs a path that is text")
    if len(path) > MAX_PATH_CHARS:
        raise ScriptResultError(
            f"The path '{path[:40]}...' is longer than {MAX_PATH_CHARS} characters"
        )
    shown = path[:80]
    if path.startswith("/") or path.startswith("\\") or (len(path) > 1 and path[1] == ":"):
        raise ScriptResultError(
            f"The path '{shown}' is absolute: a file's path is relative to the work folder"
        )
    if "\\" in path:
        raise ScriptResultError(f"The path '{shown}' holds a backslash: use / between folders")
    segments = path.split("/")
    if len(segments) > MAX_PATH_DEPTH:
        raise ScriptResultError(
            f"The path '{shown}' is nested deeper than {MAX_PATH_DEPTH} folders"
        )
    for segment in segments:
        if segment in ("", ".", ".."):
            raise ScriptResultError(
                f"The path '{shown}' has an empty, '.' or '..' part: only plain names are allowed"
            )
        if len(segment) > MAX_SEGMENT_CHARS:
            raise ScriptResultError(
                f"A part of the path '{shown}' is longer than {MAX_SEGMENT_CHARS} characters"
            )
        if segment != segment.lstrip(" ").rstrip(" .") or segment != unicodedata.normalize(
            "NFC", segment
        ):
            raise ScriptResultError(
                f"A part of the path '{shown}' starts with a space or ends with a space or a dot, or is not in normalised form"
            )
        for char in segment:
            if not (char.isalnum() or char in PATH_PUNCTUATION):
                raise ScriptResultError(
                    f"The path '{shown}' holds a character that is not allowed (letters, digits, . _ - and space are)"
                )
    return path


class _FileChecker:
    """The state of checking a list of files one by one: the total size and the paths seen so far (case-folded)."""

    def __init__(self) -> None:
        self.total = 0
        self.seen: dict[str, str] = {}

    def add(self, item: Any) -> ResultFile:
        """The checked file, or :class:`ScriptResultError`; a file that fails is not counted."""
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
        if size > MAX_FILE_BYTES:
            raise ScriptResultError(
                f"The file '{path}' is {size} bytes, more than the {MAX_FILE_BYTES // 1024} KiB a file may have"
            )
        if self.total + size > MAX_TOTAL_BYTES:
            raise ScriptResultError(
                f"The files together are more than the {MAX_TOTAL_BYTES // (1024 * 1024)} MiB a result may have"
            )
        folded = path.casefold()
        if folded in self.seen:
            raise ScriptResultError(
                f"The path '{path}' is used twice (case does not tell paths apart)"
            )
        for other in self.seen:  # a file and a folder of the same name cannot both exist
            if other.startswith(folded + "/") or folded.startswith(other + "/"):
                raise ScriptResultError(f"The path '{path}' is both a file and a folder")
        self.total += size
        self.seen[folded] = path
        return ResultFile(path, content)


def check_files(raw: Any) -> list[ResultFile]:
    """The files of a result, checked: a list of ``{"path", "content"}``; :class:`ScriptResultError` names the first thing wrong."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ScriptResultError("'files' must be a list of {path, content}")
    if len(raw) > MAX_FILES:
        raise ScriptResultError(
            f"A result may have at most {MAX_FILES} files (this one has {len(raw)})"
        )
    checker = _FileChecker()
    return [checker.add(item) for item in raw]


#: How many violations of the files in the working directory the reason lists (the rest is counted).
MAX_PROBLEMS_SHOWN = 10


def check_collected(raw: Any) -> list[ResultFile]:
    """The files the host found in the script's working directory, checked with the rules of ``result["files"]`` (the host's own checks
    are none the application relies on). ``raw`` is ``{"files": [...], "problems": [...]}``; every violation is listed, not only the first:
    :class:`ScriptResultError` carries them all. ``None`` (the host sent nothing): no files."""
    if raw is None:
        return []
    if (
        not isinstance(raw, dict)
        or set(raw) != {"files", "problems"}
        or not isinstance(raw["files"], list)
        or not isinstance(raw["problems"], list)
    ):
        raise ScriptResultError("The files of the working directory came back in an unknown shape")
    problems = [str(item)[:300] for item in raw["problems"]]
    found: list[ResultFile] = []
    if len(raw["files"]) > MAX_FILES:
        problems.append(
            f"More than {MAX_FILES} files are in the working directory (at most {MAX_FILES} are taken)"
        )
    else:
        checker = _FileChecker()
        for item in raw["files"]:
            try:
                found.append(checker.add(item))
            except ScriptResultError as error:
                problems.append(str(error))
    if problems:
        shown = "; ".join(
            f"({n}) {text}" for n, text in enumerate(problems[:MAX_PROBLEMS_SHOWN], 1)
        )
        more = (
            f"; and {len(problems) - MAX_PROBLEMS_SHOWN} more"
            if len(problems) > MAX_PROBLEMS_SHOWN
            else ""
        )
        raise ScriptResultError(
            "The files in the working directory do not fit "
            "(delete what is not a result, or give 'files' in the result): " + shown + more
        )
    return found


def parse_result(raw: Any, collected: Any = None) -> ScriptResult:
    """The contract: an object with ``output``, ``data`` and ``files`` (all optional), nothing else.

    Where the files come from: a result that has the key ``files`` (an empty list too) gives exactly those and nothing of ``collected``;
    otherwise the files the host found in the working directory are taken (``collected``, checked by :func:`check_collected`)."""
    if raw is None:
        return ScriptResult(None, {}, check_collected(collected))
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
    if len(json.dumps(data, ensure_ascii=False)) > MAX_DATA_JSON_CHARS:
        raise ScriptResultError(
            f"'data' is longer than {MAX_DATA_JSON_CHARS} characters as JSON: put long text in a file or in 'output'"
        )
    files = check_files(raw["files"]) if "files" in raw else check_collected(collected)
    return ScriptResult(output, data, files)


def files_detail(files: list[ResultFile]) -> dict[str, Any] | None:
    """What the step shows of the files (until the work folder of card #232 exists): path, size, checksum and a shortened excerpt of each.

    Only the step's ``detail`` holds it: the run context gets the listing without the text. The excerpts are cut to
    :data:`DETAIL_EXCERPT_CHARS` each and :data:`DETAIL_TOTAL_CHARS` together, and a cut says how long the text is. ``None``: no files.
    """
    if not files:
        return None
    left = DETAIL_TOTAL_CHARS
    shown: list[dict[str, Any]] = []
    for item in files:
        raw = item.content.encode("utf-8")
        take = min(DETAIL_EXCERPT_CHARS, left)
        excerpt = item.content[:take]
        left -= len(excerpt)
        if len(excerpt) < len(item.content):
            excerpt += f"\n[shortened, {len(item.content)} characters in total]"
        shown.append(
            {
                "path": item.path,
                "size": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "excerpt": excerpt,
            }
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


def interpret_script(outcome: JobOutcome, timeout_seconds: int, memory_mb: int) -> NodeResult:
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
        checked = parse_result(envelope.get("result"), envelope.get("work_files"))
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


async def execute_script(
    job: Job,
    runtime: ExecutionRuntime,
    output_limit: int,
    audit: Callable[..., Awaitable[None]] | None = None,
) -> NodeResult:
    """Run one script job on ``runtime`` and interpret its outcome. The sandbox only: another runtime refuses it."""
    if not job.code.strip():
        return failed("The code is empty", kind="invalid_input")
    limits = job.policy.limits
    outcome = await runtime.run(job)
    result = interpret_script(outcome, limits.timeout_seconds, limits.memory_mb)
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
