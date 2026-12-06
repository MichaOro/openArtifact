"""The syntax check of a code setting: one checker per language in a register, run as a fixed job of the sandbox that only compiles
(Python) or reads (``sh -n``) the text, never runs it. The jobs here run the checker's own program in a temporary directory, the way the
runner's container does (the program is the job's script, the text is in ``context.json``)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from openartifact.engine.code_runner import LocalRuntime
from openartifact.graph import syntax_checks
from openartifact.graph.syntax_checks import (
    CHECKERS,
    SyntaxRefusedError,
    SyntaxResult,
    check_syntax,
)
from openartifact.runtime.base import Job
from openartifact.runtime.policy import OperatorLimits
from openartifact.runtime.protocol import JobOutcome, StreamOutput, refusal

OPERATOR = OperatorLimits()


class ProgramRuntime:
    """A runtime named ``sandbox`` that runs the job's program as the container does: ``python -I script.py`` in a private directory that holds
    ``context.json``. It keeps the jobs it was given."""

    name = "sandbox"

    def __init__(self) -> None:
        self.jobs: list[Job] = []

    async def run(self, job: Job) -> JobOutcome:
        self.jobs.append(job)
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "script.py").write_text(job.code, encoding="utf-8")
            Path(folder, "context.json").write_text(job.context_json or "", encoding="utf-8")
            done = subprocess.run(
                [sys.executable, "-I", "script.py"],
                cwd=folder,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        return JobOutcome(
            exit_code=done.returncode,
            stdout=StreamOutput(head=done.stdout, tail=done.stdout),
            stderr=StreamOutput(head=done.stderr, tail=done.stderr),
        )


class FixedRuntime:
    """A runtime named ``sandbox`` that answers every job with ``outcome``."""

    name = "sandbox"

    def __init__(self, outcome: JobOutcome) -> None:
        self.outcome = outcome
        self.jobs: list[Job] = []

    async def run(self, job: Job) -> JobOutcome:
        self.jobs.append(job)
        return self.outcome


def _said(text: str) -> JobOutcome:
    return JobOutcome(exit_code=0, stdout=StreamOutput(head=text, tail=text))


async def test_the_register_has_a_checker_for_python_and_for_sh() -> None:
    assert sorted(CHECKERS) == ["python", "sh"]


async def test_a_valid_python_text_has_no_syntax_problems() -> None:
    result = await check_syntax("python", "x = 1\nprint(x + 1)\n", ProgramRuntime(), OPERATOR)
    assert result == SyntaxResult("ok", "python")
    assert result.as_dict() == {
        "status": "ok",
        "language": "python",
        "line": None,
        "column": None,
        "end_line": None,
        "end_column": None,
        "message": None,
    }


async def test_a_python_syntax_error_names_its_line_column_and_reason() -> None:
    text = "import json\nvalue = 1\nif value == 1\n    print(value)\n"
    result = await check_syntax("python", text, ProgramRuntime(), OPERATOR)
    assert result.status == "error"
    assert (result.line, result.column) == (3, 14)
    assert result.message == "expected ':'"
    assert result.end_line == 3
    assert result.end_column == 15


async def test_an_indentation_error_is_found_too() -> None:
    result = await check_syntax("python", "def f():\nreturn 1\n", ProgramRuntime(), OPERATOR)
    assert result.status == "error"
    assert result.line == 2
    assert result.message == "expected an indented block after function definition on line 1"


async def test_an_error_the_compiler_finds_after_parsing_is_found_too() -> None:
    result = await check_syntax("python", "x = 1\nreturn x\n", ProgramRuntime(), OPERATOR)
    assert result.status == "error"
    assert (result.line, result.message) == (2, "'return' outside function")


async def test_python_is_compiled_and_never_run(tmp_path: Path) -> None:
    marker = tmp_path / "written"
    text = (
        f"import time\nopen({str(marker)!r}, 'w').write('x')\ntime.sleep(60)\nraise SystemExit(3)\n"
    )
    began = time.monotonic()
    result = await check_syntax("python", text, ProgramRuntime(), OPERATOR)
    assert result.status == "ok"
    assert not marker.exists()
    assert time.monotonic() - began < 20


async def test_the_text_travels_as_data_never_as_the_program() -> None:
    runtime = ProgramRuntime()
    await check_syntax("python", "print('hello')  # a marker text\n", runtime, OPERATOR)
    (job,) = runtime.jobs
    assert "a marker text" not in job.code
    assert json.loads(job.context_json or "") == {"text": "print('hello')  # a marker text\n"}


async def test_the_job_is_a_small_fixed_job_without_network_workspace_or_secrets() -> None:
    runtime = ProgramRuntime()
    await check_syntax("sh", "echo hi\n", runtime, OPERATOR)
    (job,) = runtime.jobs
    policy = job.policy
    assert policy.job_kind == "code"
    assert policy.language == "python"
    assert policy.network is False
    assert policy.workspace is None
    assert policy.secret_names == ()
    assert dict(job.env) == {}
    assert policy.limits.timeout_seconds <= 15


async def test_a_valid_sh_text_has_no_syntax_problems() -> None:
    result = await check_syntax(
        "sh", "echo a\nif true; then\n  echo b\nfi\n", ProgramRuntime(), OPERATOR
    )
    assert result == SyntaxResult("ok", "sh")


async def test_an_sh_syntax_error_names_its_line_and_reason_without_a_column() -> None:
    text = "echo a\nif true; then\n  echo b\nfi\nfi\n"
    result = await check_syntax("sh", text, ProgramRuntime(), OPERATOR)
    assert result.status == "error"
    assert (result.line, result.column) == (5, None)
    assert result.message == 'Syntax error: "fi" unexpected'


async def test_an_unfinished_sh_text_is_an_error_at_its_end(tmp_path: Path) -> None:
    result = await check_syntax("sh", "if true; then\n  echo b\n", ProgramRuntime(), OPERATOR)
    assert result.status == "error"
    assert result.message == 'Syntax error: end of file unexpected (expecting "fi")'


async def test_sh_is_read_and_never_run(tmp_path: Path) -> None:
    marker = tmp_path / "written"
    result = await check_syntax("sh", f"echo x > {marker}\nsleep 60\n", ProgramRuntime(), OPERATOR)
    assert result.status == "ok"
    assert not marker.exists()


async def test_an_empty_text_has_no_syntax_problems_and_starts_no_job() -> None:
    runtime = FixedRuntime(_said('{"ok": false}'))
    for text in ("", "  \n\t\n"):
        assert (await check_syntax("python", text, runtime, OPERATOR)).status == "ok"
    assert runtime.jobs == []


async def test_a_text_longer_than_the_limit_is_refused_before_any_job() -> None:
    runtime = FixedRuntime(_said('{"ok": true}'))
    with pytest.raises(SyntaxRefusedError, match="longer than 100000 characters"):
        await check_syntax("python", "x" * 100_001, runtime, OPERATOR)
    with pytest.raises(SyntaxRefusedError, match="longer than 10 characters"):
        await check_syntax("python", "x" * 11, runtime, OPERATOR, limit=10)
    assert runtime.jobs == []


async def test_a_text_with_a_null_byte_is_refused_before_any_job() -> None:
    runtime = FixedRuntime(_said('{"ok": true}'))
    with pytest.raises(SyntaxRefusedError, match="NUL character"):
        await check_syntax("python", "x = 1\x00\n", runtime, OPERATOR)
    assert runtime.jobs == []


async def test_an_unknown_language_is_refused_and_the_known_ones_are_named() -> None:
    runtime = FixedRuntime(_said('{"ok": true}'))
    with pytest.raises(SyntaxRefusedError, match=r"no syntax checker for 'ruby'.*python, sh"):
        await check_syntax("ruby", "puts 1", runtime, OPERATOR)
    assert runtime.jobs == []


async def test_an_unreachable_runner_is_not_checked_and_no_error() -> None:
    runtime = FixedRuntime(refusal("The sandbox runner is not reachable", "unavailable"))
    result = await check_syntax("python", "x = 1\n", runtime, OPERATOR)
    assert result.status == "not_checked"
    assert result.message == "The sandbox runner is not reachable"
    assert (result.line, result.column) == (None, None)


async def test_without_the_sandbox_nothing_is_parsed_in_the_application() -> None:
    result = await check_syntax("python", "x = (\n", LocalRuntime(), OPERATOR)
    assert result.status == "not_checked"
    assert "needs the runner" in (result.message or "")


@pytest.mark.parametrize(
    "outcome",
    [
        JobOutcome(timed_out=True, duration=10.0),
        JobOutcome(exit_code=1, stdout=StreamOutput(head="", tail="")),
        _said("not json at all"),
        _said('{"ok": "maybe"}'),
        _said('{"ok": false, "line": "three", "message": 5}'),
    ],
    ids=["timeout", "crash", "garbage", "wrong-ok", "wrong-types"],
)
async def test_an_answer_that_cannot_be_used_is_not_checked(outcome: JobOutcome) -> None:
    result = await check_syntax("python", "x = 1\n", FixedRuntime(outcome), OPERATOR)
    assert result.status == "not_checked"
    assert result.message


async def test_the_answer_is_bounded_and_never_trusted() -> None:
    answer = json.dumps({"ok": False, "line": 10**9, "column": -4, "message": "m" * 5000})
    result = await check_syntax("python", "x = 1\n", FixedRuntime(_said(answer)), OPERATOR)
    assert result.status == "error"
    assert result.line is None  # a line no text can have is not shown
    assert result.column is None
    assert len(result.message or "") <= 300


async def test_a_new_language_comes_with_one_entry_and_no_change_of_the_core() -> None:
    async def checker(text: str, sandbox: syntax_checks.Sandbox) -> SyntaxResult:
        return SyntaxResult("error", "lua", message=f"{len(text)} characters", line=1)

    try:
        syntax_checks.register("lua", checker)
        result = await check_syntax("lua", "print(1)", FixedRuntime(_said("")), OPERATOR)
        assert result.message == "8 characters"
        with pytest.raises(ValueError, match="already"):
            syntax_checks.register("lua", checker)
    finally:
        CHECKERS.pop("lua", None)
