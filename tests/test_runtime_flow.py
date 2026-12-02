"""The runner's handling of a job against a fake Docker daemon, and the job's entry in this process (ADR-113).

What the real daemon does is tested in ``tests/sandbox``; here every failure path of the runner is driven on purpose: a
timeout, a cancelled connection, a daemon that refuses, full places, the sweep of containers nobody follows.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import stat
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from openartifact.runtime import job_entry
from openartifact.runtime.docker_api import DockerError
from openartifact.runtime.protocol import JobLimits, JobOutcome, JobRequest
from openartifact.runtime.runner import LABEL_DEADLINE, LABEL_SCOPE, Runner, RunnerSettings

LIMITS = JobLimits(
    timeout_seconds=5,
    memory_mb=64,
    processes=8,
    cpus=1.0,
    file_mb=1,
    open_files=32,
    output_bytes=64,
)


class FakeAttached:
    def __init__(self, docker: FakeDocker) -> None:
        self.docker = docker

    async def send_stdin(self, data: bytes) -> None:
        self.docker.stdin = data

    async def frames(self) -> AsyncIterator[tuple[int, bytes]]:
        if self.docker.hang:
            await asyncio.sleep(3600)
        for frame in self.docker.output:
            yield frame


class FakeDocker:
    """What the runner calls of the daemon, recorded; ``fail`` names a call that raises."""

    def __init__(
        self, output: list[tuple[int, bytes]] | None = None, *, hang: bool = False
    ) -> None:
        self.output = output or [(1, b"hello\n")]
        self.hang = hang
        self.calls: list[str] = []
        self.definitions: list[dict[str, Any]] = []
        self.stdin = b""
        self.fail: str | None = None
        self.exit_code = 0
        self.oom = False
        self.listed: list[dict[str, Any]] = []
        self.started = asyncio.Event()

    def _record(self, name: str) -> None:
        self.calls.append(name)
        if self.fail == name:
            raise DockerError(f"{name} refused", 500)

    async def create(self, definition: dict[str, Any]) -> str:
        self._record("create")
        self.definitions.append(definition)
        return f"c{len(self.definitions)}"

    @contextlib.asynccontextmanager
    async def attach(self, container: str) -> AsyncIterator[FakeAttached]:
        self._record("attach")
        yield FakeAttached(self)

    async def start(self, container: str) -> None:
        self._record("start")
        self.started.set()

    async def wait(self, container: str) -> int:
        self._record("wait")
        return self.exit_code

    async def inspect(self, container: str) -> dict[str, Any]:
        self._record("inspect")
        return {"State": {"OOMKilled": self.oom}}

    async def kill(self, container: str) -> None:
        self._record("kill")

    async def remove(self, container: str) -> None:
        self._record(f"remove:{container}")

    async def list_labelled(self, label: str) -> list[dict[str, Any]]:
        self._record("list")
        return self.listed

    async def image_exists(self, image: str) -> bool:
        return True


def _runner(docker: FakeDocker, socket: Path | None = None, **changes: Any) -> Runner:
    settings = RunnerSettings(  # type: ignore[call-arg]
        image="img", socket=socket or Path("/nonexistent/r.sock"), _env_file=None, **changes
    )
    return Runner(settings, docker)  # type: ignore[arg-type]


def _request(**changes: Any) -> JobRequest:
    base: dict[str, Any] = {
        "job_id": "e" * 32,
        "language": "sh",
        "code": "echo hi",
        "env": {"API_KEY": "secret-value"},
        "context_json": '{"a": 1}',
        "limits": LIMITS,
    }
    return JobRequest(**{**base, **changes})


async def test_a_job_creates_attaches_starts_sends_waits_and_removes_in_that_order() -> None:
    docker = FakeDocker([(1, b"out\n"), (2, b"err\n")])
    outcome = await _runner(docker).run(_request())
    assert docker.calls == ["create", "attach", "start", "wait", "inspect", "remove:c1"]
    assert (outcome.exit_code, outcome.stdout.head, outcome.stderr.head, outcome.timed_out) == (
        0,
        "out\n",
        "err\n",
        False,
    )
    sent = json.loads(docker.stdin)
    assert sent == {
        "language": "sh",
        "code": "echo hi",
        "context_json": '{"a": 1}',
        "env": {"API_KEY": "secret-value"},
        # the kind (ADR-116, ADR-118) and the input files (ADR-119) are part of the documented job: the entry reads both
        "kind": "code",
        "input_files": [],
    }
    assert "secret-value" not in json.dumps(docker.definitions[0])  # the value went to stdin only


async def test_the_output_is_cut_at_the_limit_and_keeps_its_tail() -> None:
    docker = FakeDocker([(1, b"x" * 200), (1, b'\n{"ok": true}\n')])
    outcome = await _runner(docker).run(_request())
    assert outcome.stdout.cut is True and len(outcome.stdout.head) == 64
    assert outcome.stdout.tail.endswith('{"ok": true}\n')


async def test_a_signal_the_entry_reports_is_taken_from_stderr() -> None:
    docker = FakeDocker([(2, b"dying\n\nOPENARTIFACT_SIGNAL: 9\n")])
    docker.exit_code = 137
    outcome = await _runner(docker).run(_request())
    assert (outcome.signal, outcome.stderr.head) == (9, "dying\n")


async def test_an_out_of_memory_end_is_reported() -> None:
    docker = FakeDocker()
    docker.exit_code, docker.oom = 137, True
    assert (await _runner(docker).run(_request())).out_of_memory is True


async def test_a_timeout_kills_and_removes_the_container() -> None:
    docker = FakeDocker(hang=True)
    outcome = await _runner(docker).run(
        _request(limits=LIMITS.model_copy(update={"timeout_seconds": 1}))
    )
    assert outcome.timed_out is True and outcome.signal is None
    assert docker.calls == ["create", "attach", "start", "kill", "wait", "inspect", "remove:c1"]


async def test_a_cancelled_job_still_removes_its_container() -> None:
    docker = FakeDocker(hang=True)
    task = asyncio.create_task(_runner(docker).run(_request()))
    await asyncio.wait_for(docker.started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert docker.calls[-1] == "remove:c1"


@pytest.mark.parametrize("failing", ["attach", "start", "wait", "inspect"])
async def test_a_daemon_that_fails_midway_is_a_failed_job_and_the_container_is_removed(
    failing: str,
) -> None:
    docker = FakeDocker()
    docker.fail = failing
    outcome = await _runner(docker).run(_request())
    assert (outcome.error_kind, outcome.error) == ("unavailable", "The job's container failed")
    assert docker.calls[-1] == "remove:c1"


async def test_a_container_that_cannot_be_created_is_a_failed_job_with_nothing_to_remove() -> None:
    docker = FakeDocker()
    docker.fail = "create"
    outcome = await _runner(docker).run(_request())
    assert (outcome.error_kind, outcome.error) == (
        "unavailable",
        "The job's container could not be created",
    )
    assert docker.calls == ["create"]


async def test_a_job_waits_for_a_place_only_as_long_as_its_timeout() -> None:
    docker = FakeDocker(hang=True)
    runner = _runner(docker, max_parallel=1)
    first = asyncio.create_task(runner.run(_request()))
    await asyncio.wait_for(docker.started.wait(), 5)
    second = await runner.run(_request(limits=LIMITS.model_copy(update={"timeout_seconds": 1})))
    assert (second.error_kind, second.error) == (
        "unavailable",
        "Every place of the runner stayed taken for the job's whole timeout",
    )
    first.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await first


async def test_the_sweep_removes_what_is_past_its_deadline_and_at_the_start_everything() -> None:
    docker = FakeDocker()
    docker.listed = [
        {"Id": "old", "Labels": {LABEL_SCOPE: "openartifact", LABEL_DEADLINE: "1"}},
        {"Id": "new", "Labels": {LABEL_SCOPE: "openartifact", LABEL_DEADLINE: "9999999999"}},
        {"Id": "odd", "Labels": {LABEL_SCOPE: "openartifact", LABEL_DEADLINE: "soon"}},
    ]
    runner = _runner(docker)
    assert await runner.sweep() == 2
    assert [c for c in docker.calls if c.startswith("remove")] == ["remove:old", "remove:odd"]
    docker.calls.clear()
    assert await runner.sweep(everything=True) == 3


async def test_over_the_socket_a_job_is_answered_and_a_closed_connection_ends_it(
    tmp_path: Path,
) -> None:
    path = Path("/tmp") / f"oa-f-{os.getpid()}.sock"
    docker = FakeDocker()
    runner = _runner(docker, socket=path)
    await runner.start()
    try:
        reader, writer = await asyncio.open_unix_connection(str(path))
        writer.write(_request().model_dump_json().encode() + b"\n")
        await writer.drain()
        answer = JobOutcome.model_validate_json(await reader.readline())
        writer.close()
        assert answer.stdout.head == "hello\n"
        assert stat.S_IMODE(path.stat().st_mode) == 0o660

        docker.hang, docker.started = True, asyncio.Event()
        reader, writer = await asyncio.open_unix_connection(str(path))
        writer.write(_request().model_dump_json().encode() + b"\n")
        await writer.drain()
        await asyncio.wait_for(docker.started.wait(), 5)
        writer.close()  # the application goes away
        for _ in range(50):
            if docker.calls[-1] == "remove:c2":
                break
            await asyncio.sleep(0.05)
        assert docker.calls[-1] == "remove:c2"
    finally:
        await runner.stop()
        path.unlink(missing_ok=True)


# ── the entry inside the job's container ─────────────────────────────


def _entry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, job: dict[str, Any] | bytes) -> int:
    monkeypatch.setattr(job_entry, "JOB_DIRECTORY", str(tmp_path))
    raw = job if isinstance(job, bytes) else json.dumps(job).encode()
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw)))
    return job_entry.main()


def test_the_entry_writes_the_job_and_gives_the_code_only_its_own_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OPENARTIFACT_API_TOKEN", "must-not-reach-the-code")
    code = _entry(
        monkeypatch,
        tmp_path,
        {
            "language": "sh",
            "code": "env | cut -d= -f1 | sort | tr '\\n' ' '",
            "context_json": "{}",
            "env": {"KEY": "v"},
        },
    )
    assert code == 0
    assert capfd.readouterr().out == "HOME KEY LANG PATH PWD "
    assert stat.S_IMODE((tmp_path / "context.json").stat().st_mode) == 0o400
    assert (tmp_path / "script.sh").read_text().startswith("env")


def test_the_entry_reports_a_signal_on_its_last_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    code = _entry(
        monkeypatch,
        tmp_path,
        {"language": "python", "code": "import os, signal\nos.kill(os.getpid(), signal.SIGKILL)"},
    )
    assert code == 128 + 9
    assert capfd.readouterr().err.rstrip().endswith("OPENARTIFACT_SIGNAL: 9")


@pytest.mark.parametrize(
    "job",
    [
        b"not json",
        b'{"language": "ruby", "code": "x"}',
        b'{"code": "x"}',
        b"x" * (job_entry.MAX_INPUT_BYTES + 2),
    ],
)
def test_the_entry_refuses_a_job_it_cannot_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, job: bytes
) -> None:
    assert _entry(monkeypatch, tmp_path, job) == job_entry.ENTRY_FAILED
    assert not (tmp_path / "script.sh").exists() and not (tmp_path / "script.py").exists()


# ── the entry of a Code node's job (kind "script", ADR-118): the host runs the script in a working directory of its own ──


@pytest.fixture
def script_job(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The places of a job in a temporary directory: ``tmp_path/work`` is the working directory, its ``in`` the folder of the input files."""
    work = tmp_path / "work"
    monkeypatch.setattr(job_entry, "WORK_DIRECTORY", str(work))
    monkeypatch.setattr(job_entry, "RESULT_FILE", str(tmp_path / "result.json"))
    monkeypatch.setattr(job_entry.place_input_files, "__defaults__", (str(work / "in"),))
    return work


def _script(code: str, **extra: Any) -> dict[str, Any]:
    return {"language": "python", "kind": "script", "code": code, "context_json": "{}", **extra}


def test_a_script_job_hands_the_hosts_result_on_stderr_after_the_scripts_own_output(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    script_job: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    job = _script("print('shown')\nresult = {'output': 'done'}", env={"KEY": "never reaches it"})
    assert _entry(monkeypatch, tmp_path, job) == 0
    seen = capfd.readouterr()
    assert seen.out == "shown\n"
    line = seen.err.strip().removeprefix(job_entry.RESULT_MARK)
    assert json.loads(line) == {"ok": True, "result": {"output": "done"}}
    assert script_job.is_dir()


def test_a_script_job_places_its_input_files_before_the_script_reads_them(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    script_job: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    code = "result = {'output': open('in/a/b.txt').read()}"
    job = _script(code, input_files=[{"path": "a/b.txt", "content": "from the card"}])
    assert _entry(monkeypatch, tmp_path, job) == 0
    assert '"output": "from the card"' in capfd.readouterr().err
    assert stat.S_IMODE((script_job / "in" / "a" / "b.txt").stat().st_mode) == 0o400
    assert stat.S_IMODE((script_job / "in").stat().st_mode) == 0o500


def test_a_script_job_whose_input_files_are_refused_does_not_start_the_script(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    script_job: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    job = _script("open('ran', 'w')", input_files=[{"path": "../x", "content": "no"}])
    assert _entry(monkeypatch, tmp_path, job) == job_entry.ENTRY_FAILED
    assert capfd.readouterr().err == "An input file has a path that cannot be used\n"
    assert not (script_job / "ran").exists()


def test_a_script_job_whose_input_folder_cannot_be_made_says_so_in_general_words(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    script_job: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        job_entry.place_input_files, "__defaults__", (str(tmp_path / "missing" / "in"),)
    )
    job = _script("pass", input_files=[{"path": "a.txt", "content": "A"}])
    assert _entry(monkeypatch, tmp_path, job) == job_entry.ENTRY_FAILED
    assert capfd.readouterr().err == "The input files could not be placed\n"


def test_a_script_job_whose_host_cannot_be_started_is_a_failed_job(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    script_job: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "executable", str(tmp_path / "no-python"))
    assert _entry(monkeypatch, tmp_path, _script("pass")) == job_entry.ENTRY_FAILED
    assert capfd.readouterr().err == "The code could not be started\n"


def test_a_job_whose_program_cannot_be_started_is_a_failed_job(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "executable", str(tmp_path / "no-python"))
    job = {"language": "python", "code": "pass"}
    assert _entry(monkeypatch, tmp_path, job) == job_entry.ENTRY_FAILED
    assert capfd.readouterr().err == "The code could not be started\n"


class _Killed:
    """A process a signal has ended: ``wait`` answers with the negative signal number."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def wait(self) -> int:
        return -9


def test_a_script_host_ended_by_a_signal_is_reported_with_the_signal_mark(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    script_job: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(job_entry.subprocess, "Popen", _Killed)
    assert _entry(monkeypatch, tmp_path, _script("pass")) == 128 + 9
    err = capfd.readouterr().err
    assert err.endswith(f"\n{job_entry.SIGNAL_MARK} 9\n") and job_entry.RESULT_MARK not in err


def test_a_result_that_is_no_regular_file_is_handed_on_as_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "result.json").mkdir()
    monkeypatch.setattr(job_entry, "RESULT_FILE", str(tmp_path / "result.json"))
    assert job_entry._result_line() is None
