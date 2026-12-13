"""The syntax check of the code in a node's setting: one checker per language, in a register.

A checker never parses an untrusted text in the application's own process. It runs a small fixed program of its own as a job of the sandbox
(the runner of ADR-113): the text is the job's data (``context.json``), never part of the program, and the program only *reads* it, Python through
``compile`` (nothing is executed) and a shell text through ``sh -n``. The answer is one JSON line that is checked here, never trusted. Without
the runner nothing is checked, and that is said (``not_checked``): it is no error of the text.

The register :data:`CHECKERS` maps a language (the value of the node's language setting, or the fixed language of a kind that has none) to its checker,
an ``async (text, sandbox) -> SyntaxResult``. A manifest names the language of a code setting (``syntax:``, ``graph/manifest.py``); a new language is one
entry here (:func:`register`, or the slot of the kinds, ``graph/kind_slots.py``) and needs no change of the core.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from openartifact.engine.limits import content_chars, content_named, content_too_long
from openartifact.runtime.base import ExecutionRuntime, Job
from openartifact.runtime.policy import OperatorLimits, PolicyError, policy_for
from openartifact.runtime.protocol import JobOutcome
from openartifact.schemas_common import BODY_MAX_LENGTH

logger = logging.getLogger(__name__)

#: The longest text a code setting holds (the ``max_length`` of the settings of type ``code``) at the default sizes: a code text is a content text,
#: and the check reads the length in effect (``limits.content_chars()``, ADR-178 addendum 3).
MAX_TEXT_CHARS = BODY_MAX_LENGTH
#: The longest message of a result: what a checker said is cut here.
MAX_MESSAGE_CHARS = 300
#: The kind of node the policy of the job is made for (``runtime/policy.py``).
JOB_KIND = "syntax_check"

Status = Literal["ok", "error", "not_checked"]


@dataclass(frozen=True)
class SyntaxJobs:
    """Where syntax checks run: the runtime of the application and what the operator allows every job. The check before publishing gets one."""

    runtime: ExecutionRuntime
    operator: OperatorLimits


class SyntaxRefusedError(ValueError):
    """The text or the language cannot be checked at all (a text too long, a NUL character, no checker for the language): the caller's mistake,
    not a result about the text."""


@dataclass(frozen=True)
class SyntaxResult:
    """What a check found: ``ok`` (no syntax problem), ``error`` (a problem: ``line``, ``column`` when the checker knows them, and the reason) or
    ``not_checked`` (it could not be checked, ``message`` says why). Lines and columns count from 1; the end of the range is the checker's if it has one."""

    status: Status
    language: str
    message: str | None = None
    line: int | None = None
    column: int | None = None
    end_line: int | None = None
    end_column: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "language": self.language,
            "line": self.line,
            "column": self.column,
            "end_line": self.end_line,
            "end_column": self.end_column,
            "message": self.message,
        }


class Sandbox:
    """What a checker may do: run its fixed program on the text in a job of the sandbox. One object per check."""

    def __init__(self, runtime: ExecutionRuntime, operator: OperatorLimits, language: str) -> None:
        self.runtime = runtime
        self.operator = operator
        self.language = language

    def _not_checked(self, message: str) -> SyntaxResult:
        return SyntaxResult("not_checked", self.language, message=message[:MAX_MESSAGE_CHARS])

    async def run(self, program: str, text: str) -> dict[str, Any] | SyntaxResult:
        """The answer of ``program`` (the last line of its output, a JSON object) for ``text``, or the ``not_checked`` result when the job did not
        answer: the runner is not reachable, it timed out or it answered with something else."""
        if self.runtime.name != "sandbox":
            return self._not_checked(
                "The syntax check needs the runner (OPENARTIFACT_CODE_RUNTIME=sandbox): the text is never read in the application itself"
            )
        try:
            policy = policy_for(JOB_KIND, {}, self.operator)
        except PolicyError as error:
            return self._not_checked(error.message)
        job = Job(policy, program, json.dumps({"text": text}))
        outcome: JobOutcome = await self.runtime.run(job)
        if outcome.error is not None:
            return self._not_checked(outcome.error)
        if outcome.timed_out:
            return self._not_checked("The check took too long and was stopped")
        if outcome.exit_code != 0:
            return self._not_checked("The checker did not finish")
        lines = [line for line in outcome.stdout.head.splitlines() if line.strip()]
        try:
            answer = json.loads(lines[-1]) if lines else None
        except ValueError:
            answer = None
        if not isinstance(answer, dict) or not isinstance(answer.get("ok"), bool):
            return self._not_checked("The checker gave an answer that cannot be read")
        return answer

    def result_of(self, answer: dict[str, Any], text: str) -> SyntaxResult:
        """The :class:`SyntaxResult` of a checker's answer: ``ok``, or the position (only what the text can have) and the reason."""
        if answer["ok"]:
            return SyntaxResult("ok", self.language)
        for key in ("line", "column", "end_line", "end_column"):
            if answer.get(key) is not None and (
                isinstance(answer[key], bool) or not isinstance(answer[key], int)
            ):
                return self._not_checked("The checker gave an answer that cannot be read")
        if answer.get("message") is not None and not isinstance(answer["message"], str):
            return self._not_checked("The checker gave an answer that cannot be read")
        lines = text.count("\n") + 1
        line = _count(answer.get("line"), lines + 1)
        most = content_chars() + 1  # the longest text a code setting holds now
        column = _count(answer.get("column"), most) if line is not None else None
        end_line = _count(answer.get("end_line"), lines + 1) if line is not None else None
        end_column = _count(answer.get("end_column"), most) if end_line is not None else None
        message = answer.get("message")
        return SyntaxResult(
            "error",
            self.language,
            message=message[:MAX_MESSAGE_CHARS]
            if isinstance(message, str) and message
            else "Syntax error",
            line=line,
            column=column,
            end_line=end_line,
            end_column=end_column,
        )


def _count(value: Any, most: int) -> int | None:
    """A position as the checker gave it: a whole number from 1 to ``most``, else ``None`` (not shown)."""
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= most:
        return None
    return value


#: A checker: the text and the sandbox to run in, the result about the text.
Checker = Callable[[str, Sandbox], Awaitable[SyntaxResult]]

#: Python is compiled (``compile`` builds the code and never runs it); a text that cannot be compiled is reported with the compiler's position.
_PYTHON_PROGRAM = """\
import json
text = json.load(open("context.json", encoding="utf-8"))["text"]
try:
    compile(text, "<code>", "exec", dont_inherit=True)
    answer = {"ok": True}
except SyntaxError as error:
    answer = {"ok": False, "line": error.lineno, "column": error.offset, "end_line": error.end_lineno,
              "end_column": error.end_offset, "message": error.msg}
except (ValueError, RecursionError, MemoryError) as error:
    answer = {"ok": False, "message": "The text cannot be compiled (" + type(error).__name__ + ")"}
print(json.dumps(answer))
"""

#: A shell text is written to a file and read by ``sh -n`` (parse, do not run); the shell names the line, not the column.
_SH_PROGRAM = """\
import json, re, subprocess
text = json.load(open("context.json", encoding="utf-8"))["text"]
with open("check.sh", "w", encoding="utf-8") as file:
    file.write(text)
done = subprocess.run(["sh", "-n", "check.sh"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False,
                      env={"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"})
if done.returncode == 0:
    answer = {"ok": True}
else:
    first = (done.stderr.strip().splitlines() or [""])[0]
    found = re.match(r"^[^:]*: (?:line )?(\\d+): (.*)$", first)
    answer = {"ok": False, "line": int(found[1]) if found else None, "message": found[2] if found else (first or "Syntax error")}
print(json.dumps(answer))
"""


def program_checker(program: str, language: str) -> Checker:
    """A checker made of a fixed Python ``program``: it reads ``{"text": ...}`` from ``context.json`` and prints one JSON line, ``{"ok": true}`` or
    ``{"ok": false, "message": ..., "line": ..., "column": ..., "end_line": ..., "end_column": ...}`` (the positions are optional)."""

    async def check(text: str, sandbox: Sandbox) -> SyntaxResult:
        answer = await sandbox.run(program, text)
        return answer if isinstance(answer, SyntaxResult) else sandbox.result_of(answer, text)

    check.__qualname__ = f"{language}_checker"
    return check


#: The register: language -> checker.
CHECKERS: dict[str, Checker] = {
    "python": program_checker(_PYTHON_PROGRAM, "python"),
    "sh": program_checker(_SH_PROGRAM, "sh"),
}


def register(language: str, checker: Checker) -> None:
    """Add the checker of a language; a language has one."""
    if language in CHECKERS:
        raise ValueError(f"the language '{language}' already has a syntax checker")
    CHECKERS[language] = checker


def languages() -> tuple[str, ...]:
    """The languages that have a checker, in order."""
    return tuple(sorted(CHECKERS))


async def check_syntax(
    language: str,
    text: str,
    runtime: ExecutionRuntime,
    operator: OperatorLimits,
    *,
    limit: int | None = None,
) -> SyntaxResult:
    """Check ``text`` as ``language`` in the sandbox. :class:`SyntaxRefusedError` when the language has no checker, the text is longer than ``limit`` or holds
    a NUL character; an empty text has no problems. Anything else that goes wrong is a ``not_checked`` result, never an error of the text."""
    checker = CHECKERS.get(language)
    if checker is None:
        raise SyntaxRefusedError(
            f"there is no syntax checker for '{language[:40]}' (languages: {', '.join(languages())})"
        )
    if limit is None:
        if content_too_long(len(text)):
            raise SyntaxRefusedError(
                f"the text is longer than {content_chars()} characters ({content_named()})"
            )
    elif len(text) > limit:
        raise SyntaxRefusedError(f"the text is longer than {limit} characters")
    if "\x00" in text:
        raise SyntaxRefusedError("the text holds a NUL character: it is not text")
    if not text.strip():
        return SyntaxResult("ok", language)
    try:
        return await checker(text, Sandbox(runtime, operator, language))
    except (
        Exception
    ):  # a checker of another distribution that breaks is a check that did not happen
        logger.exception("the syntax checker for %s failed", language)
        return SyntaxResult("not_checked", language, message="The checker failed")
