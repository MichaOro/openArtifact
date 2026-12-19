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
import signal
import stat
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest

from openartifact.runtime import job_entry
from openartifact.runtime import runner as runner_module
from openartifact.runtime.docker_api import DockerError
from openartifact.runtime.protocol import MAX_REQUEST_BYTES, JobLimits, JobOutcome, JobRequest
from openartifact.runtime.runner import (
    LABEL_DEADLINE,
    LABEL_SCOPE,
    MAX_WAITING,
    Runner,
    RunnerSettings,
)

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


async def test_an_oom_kill_the_entry_counted_is_reported_when_docker_does_not_say_so() -> None:
    """Docker's ``OOMKilled`` comes by an event of its own, after ``wait`` at times: in a CI run of 2026-12-19 a job ended with exit 137
    and signal 9, and the flag was not set when the runner asked. The count of the entry is read before the container ends."""
    stderr = f"dying\n\n{job_entry.OOM_KILLS_MARK} 1\n\n{job_entry.SIGNAL_MARK} 9\n"
    docker = FakeDocker([(2, stderr.encode())])
    docker.exit_code = 137
    outcome = await _runner(docker).run(_request())
    assert (outcome.out_of_memory, outcome.signal, outcome.stderr.head) == (True, 9, "dying\n")


async def test_an_oom_kill_of_another_process_of_the_job_is_reported_without_a_signal_mark() -> (
    None
):
    """The process the entry started lived on (a shell whose program the OOM killer ended): the count is then the last line."""
    docker = FakeDocker([(2, f"Killed\n\n{job_entry.OOM_KILLS_MARK} 1\n".encode())])
    docker.exit_code = 137
    outcome = await _runner(docker).run(_request())
    assert (outcome.out_of_memory, outcome.signal, outcome.stderr.head) == (True, None, "Killed\n")


async def test_a_kill_neither_the_entry_nor_docker_counted_is_no_end_for_memory() -> None:
    docker = FakeDocker([(2, f"\n{job_entry.SIGNAL_MARK} 9\n".encode())])
    docker.exit_code = 137
    outcome = await _runner(docker).run(_request())
    assert (outcome.out_of_memory, outcome.signal, outcome.stderr.head) == (False, 9, "")


async def test_a_script_job_keeps_its_result_when_the_entry_counted_an_oom_kill() -> None:
    channel = (
        f'\n{job_entry.RESULT_MARK}{{"ok": true}}\n'
        f"\n{job_entry.OOM_KILLS_MARK} 1\n\n{job_entry.SIGNAL_MARK} 9\n"
    )
    docker = FakeDocker([(2, channel.encode())])
    docker.exit_code = 137
    outcome = await _runner(docker).run(_request(kind="script", language="python", env={}))
    assert (outcome.out_of_memory, outcome.signal, outcome.result) == (True, 9, '{"ok": true}')
    assert outcome.stderr.head == ""


def test_the_entry_and_the_runner_name_the_same_marks() -> None:
    assert job_entry.OOM_KILLS_MARK == runner_module.OOM_KILLS_MARK
    assert job_entry.SIGNAL_MARK == runner_module.SIGNAL_MARK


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


#: The signals the entry hands to the code in their default form (``job_entry.main``, ``_run_script``). Python ignores them: a write to a connection the other
#: side closed is an error the code handles, not the end of the process.
ENTRY_SIGNALS = (signal.SIGPIPE, signal.SIGXFSZ)


def _handlers() -> dict[signal.Signals, Any]:
    return {number: signal.getsignal(number) for number in ENTRY_SIGNALS}


@contextlib.contextmanager
def _signals_kept() -> Iterator[None]:
    """What the entry does to the signals of this process is undone afterwards: each handler is what it was before."""
    before = _handlers()
    try:
        yield
    finally:
        for number, handler in before.items():
            if (
                handler is not None
            ):  # (a handler that was not set from Python cannot be set again from it)
                signal.signal(number, handler)


def _raw_entry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, job: dict[str, Any] | bytes) -> int:
    monkeypatch.setattr(job_entry, "JOB_DIRECTORY", str(tmp_path))
    raw = job if isinstance(job, bytes) else json.dumps(job).encode()
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw)))
    return job_entry.main()


def _entry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, job: dict[str, Any] | bytes) -> int:
    """The entry of a job, run in this process; the signals of the process are as they were when it returns."""
    with _signals_kept():
        return _raw_entry(monkeypatch, tmp_path, job)


@pytest.fixture
def ignoring_signals() -> Iterator[None]:
    """What Python starts with: SIGPIPE and SIGXFSZ ignored. The handlers the test found are put back."""
    with _signals_kept():
        for number in ENTRY_SIGNALS:
            signal.signal(number, signal.SIG_IGN)
        yield


def _signal_job(kind: str) -> dict[str, Any]:
    return {"language": "sh", "code": "true"} if kind == "code" else _script("pass")


@pytest.mark.parametrize("kind", ["code", "script"])
def test_the_entry_gives_the_code_the_default_signals_in_this_process_too(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    script_job: Path,
    ignoring_signals: None,
    kind: str,
) -> None:
    """The premise of the next test: the entry changes the signals of the process that runs it, so that a test that runs it in this process has something to undo."""
    _raw_entry(monkeypatch, tmp_path, _signal_job(kind))
    assert _handlers() == dict.fromkeys(ENTRY_SIGNALS, signal.SIG_DFL)


@pytest.mark.parametrize("kind", ["code", "script"])
def test_the_entry_run_in_this_process_leaves_the_signal_handlers_as_they_were(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    script_job: Path,
    ignoring_signals: None,
    kind: str,
) -> None:
    """The entry gives the code the default signals. Run in this process it must not leave them behind: with SIGPIPE at its default, the first reset connection of a
    later test (``tests/test_external_job_relay.py``) ended the whole test run with the signal, exit status 141."""
    assert _entry(monkeypatch, tmp_path, _signal_job(kind)) == 0
    assert _handlers() == dict.fromkeys(ENTRY_SIGNALS, signal.SIG_IGN), (
        "the entry left the signals of the code behind"
    )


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


PROXY_NAMES = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy")
SHOW_ENVIRONMENT = "env | cut -d= -f1 | sort | tr '\\n' ' '"


@pytest.mark.parametrize(
    ("kind", "shown"),
    [
        ("agent", "HOME HTTPS_PROXY LANG NO_PROXY PATH PWD http_proxy no_proxy "),
        ("install", "HOME HTTPS_PROXY LANG NO_PROXY PATH PWD http_proxy no_proxy "),
        ("code", "HOME LANG PATH PWD "),
    ],
)
def test_the_entry_hands_the_proxy_of_the_container_to_the_job_of_an_agent_or_install_kind_only(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    kind: str,
    shown: str,
) -> None:
    for name in (
        "HTTPS_PROXY",
        "NO_PROXY",
        "http_proxy",
        "no_proxy",
    ):  # the runner sets what it sets
        monkeypatch.setenv(name, f"value-of-{name}")
    monkeypatch.setenv("OPENARTIFACT_API_TOKEN", "must-not-reach-the-code")
    code = _entry(monkeypatch, tmp_path, {"language": "sh", "code": SHOW_ENVIRONMENT, "kind": kind})
    assert code == 0
    assert capfd.readouterr().out == shown


def test_the_entry_the_job_script_and_the_runner_name_the_same_proxy_variables() -> None:
    from openartifact.agents.external import job_script
    from openartifact.runtime import runner

    assert tuple(job_entry.PROXY_VARIABLES) == PROXY_NAMES
    assert tuple(job_script.PROXY_VARIABLES) == PROXY_NAMES
    assert tuple(runner.PROXY_VARIABLES) == PROXY_NAMES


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


def _cgroup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, kills: int, path: str = "/") -> Path:
    """The entry's cgroup in ``tmp_path``: the list names ``path`` (cgroup v2), its ``memory.events`` counts ``kills``."""
    (tmp_path / "cgroup-list").write_text(f"0::{path}\n")
    place = tmp_path / "cgroup" / path.lstrip("/")
    place.mkdir(parents=True, exist_ok=True)
    events = place / "memory.events"
    events.write_text(f"low 0\nhigh 0\nmax 27\noom 1\noom_kill {kills}\noom_group_kill 0\n")
    monkeypatch.setattr(job_entry, "CGROUP_LIST", str(tmp_path / "cgroup-list"))
    monkeypatch.setattr(job_entry, "CGROUP_ROOT", str(tmp_path / "cgroup"))
    return events


def _killed_for_memory(events: Path) -> type:
    """A process the OOM killer ended: the kernel counts the kill in the cgroup before it sends the signal, ``wait`` answers -9."""

    class KilledForMemory:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def wait(self) -> int:
            events.write_text(events.read_text().replace("oom_kill 0", "oom_kill 1"))
            return -9

    return KilledForMemory


@pytest.mark.parametrize("path", ["/", "/system.slice/docker-0123.scope"])
def test_the_entry_reads_the_oom_kills_of_its_own_cgroup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, path: str
) -> None:
    """``/`` in a cgroup namespace of its own (Docker's default with cgroup v2), the whole path in the namespace of the host."""
    _cgroup(monkeypatch, tmp_path, 2, path)
    assert job_entry._oom_kills() == 2


@pytest.mark.parametrize(
    "listing",
    [
        "12:memory:/docker/0123\n",  # cgroup v1: no line of cgroup v2
        "0::/../elsewhere\n",  # a cgroup that is not below the root of the namespace
        "0::/none\n",  # no memory.events
    ],
)
def test_the_entry_counts_no_oom_kill_where_it_finds_no_counter_of_its_own(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, listing: str
) -> None:
    """Then the runner has Docker's ``OOMKilled`` alone, as before."""
    _cgroup(monkeypatch, tmp_path, 3)
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "memory.events").write_text("oom_kill 3\n")
    (tmp_path / "cgroup-list").write_text(listing)
    assert job_entry._oom_kills() == 0


def test_the_entry_says_how_many_processes_the_oom_killer_ended_before_its_signal_mark(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    events = _cgroup(monkeypatch, tmp_path, 0)
    monkeypatch.setattr(
        "openartifact.runtime.job_entry.subprocess.Popen", _killed_for_memory(events)
    )
    assert _entry(monkeypatch, tmp_path, {"language": "python", "code": "pass"}) == 128 + 9
    assert capfd.readouterr().err.endswith(
        f"\n{job_entry.OOM_KILLS_MARK} 1\n\n{job_entry.SIGNAL_MARK} 9\n"
    )


def test_the_entry_counts_only_the_oom_kills_while_the_job_ran(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A count the cgroup had before the job is no kill of the job (in a container it is 0; a test runs the entry in a cgroup of the host)."""
    _cgroup(monkeypatch, tmp_path, 4)
    assert _entry(monkeypatch, tmp_path, {"language": "sh", "code": "true"}) == 0
    assert job_entry.OOM_KILLS_MARK not in capfd.readouterr().err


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
    monkeypatch.setattr("openartifact.runtime.job_entry.subprocess.Popen", _Killed)
    assert _entry(monkeypatch, tmp_path, _script("pass")) == 128 + 9
    err = capfd.readouterr().err
    assert err.endswith(f"\n{job_entry.SIGNAL_MARK} 9\n") and job_entry.RESULT_MARK not in err


def test_a_script_host_the_oom_killer_ended_is_counted_before_the_signal_mark(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    script_job: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    events = _cgroup(monkeypatch, tmp_path, 0)
    monkeypatch.setattr(
        "openartifact.runtime.job_entry.subprocess.Popen", _killed_for_memory(events)
    )
    assert _entry(monkeypatch, tmp_path, _script("pass")) == 128 + 9
    assert capfd.readouterr().err.endswith(
        f"\n{job_entry.OOM_KILLS_MARK} 1\n\n{job_entry.SIGNAL_MARK} 9\n"
    )


def test_a_result_that_is_no_regular_file_is_handed_on_as_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "result.json").mkdir()
    monkeypatch.setattr(job_entry, "RESULT_FILE", str(tmp_path / "result.json"))
    assert job_entry._result_line() is None


# ── a script job through the runner, a busy runner, a sweep that fails, the start and the end ──


async def test_a_script_job_gets_its_result_from_the_channel_of_the_entry_and_not_from_its_output() -> (
    None
):
    mark = job_entry.RESULT_MARK
    docker = FakeDocker(
        [
            (1, b"printed by the script\n"),
            (2, f'noise\n{mark}old\n{mark}{{"ok": true}}\n'.encode()),
        ]
    )
    outcome = await _runner(docker).run(_request(kind="script", language="python", env={}))
    assert outcome.result == '{"ok": true}'  # the last line with the mark
    assert outcome.stdout.head == "printed by the script\n"
    assert outcome.stderr.head == "noise\n"  # the marked lines are not the script's own text


async def test_a_script_job_whose_channel_was_cut_is_told_to_have_no_result_never_a_piece(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner_module, "SCRIPT_CHANNEL_BYTES", 64)
    docker = FakeDocker([(2, f"{job_entry.RESULT_MARK}{'x' * 200}\n".encode())])
    outcome = await _runner(docker).run(_request(kind="script", language="python", env={}))
    assert outcome.result is None
    assert outcome.stderr.head == "" and outcome.exit_code == 0


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"network": True}, "network access"),
        ({"env": {"A": "b"}}, "secrets or environment variables"),
    ],
)
async def test_a_script_job_that_asks_for_more_than_its_code_is_refused_before_a_container_exists(
    changes: dict[str, Any], message: str
) -> None:
    docker = FakeDocker()
    request = _request(kind="script", language="python", **{"env": {}, **changes})
    outcome = await _runner(docker).run(request)
    assert outcome.exit_code is None and outcome.error_kind == "permission_denied"
    assert f"A script job gets no {message}" in (outcome.error or "")
    assert "create" not in docker.calls


class _Writer:
    """The connection's writer: what is written, and whether it was closed."""

    def __init__(self) -> None:
        self.data = b""
        self.closed = False

    def write(self, data: bytes) -> None:
        self.data += data

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        pass


def _reader(line: bytes) -> asyncio.StreamReader:
    reader = asyncio.StreamReader()
    reader.feed_data(line)
    reader.feed_eof()
    return reader


async def test_a_connection_beyond_the_waiting_places_is_refused_before_it_is_read() -> None:
    runner = _runner(FakeDocker(), max_parallel=1)
    runner._connections = 1 + MAX_WAITING
    writer = _Writer()
    await runner.handle(_reader(b"never read\n"), writer)  # type: ignore[arg-type]
    answer = JobOutcome.model_validate_json(writer.data)
    assert answer.exit_code is None and "too many jobs waiting" in (answer.error or "")
    assert writer.closed and runner._connections == 1 + MAX_WAITING  # the count is as it was


async def test_a_request_that_is_no_job_is_refused_in_plain_words() -> None:
    runner = _runner(FakeDocker())
    writer = _Writer()
    await runner.handle(_reader(b'{"language": "ruby"}\n'), writer)  # type: ignore[arg-type]
    assert "not a job this runner understands" in (
        JobOutcome.model_validate_json(writer.data).error or ""
    )


async def test_a_request_line_beyond_the_bound_is_refused_with_its_size() -> None:
    runner = _runner(FakeDocker())
    reader = asyncio.StreamReader(limit=10)
    reader.feed_data(b"x" * 100)  # no end of line within the limit
    writer = _Writer()
    await runner.handle(reader, writer)  # type: ignore[arg-type]
    assert f"larger than {MAX_REQUEST_BYTES} bytes" in (
        JobOutcome.model_validate_json(writer.data).error or ""
    )


async def test_a_connection_that_breaks_is_logged_and_does_not_end_the_runner(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    runner = _runner(FakeDocker())

    async def broken(reader: Any) -> JobOutcome:
        raise RuntimeError("boom")

    monkeypatch.setattr(runner, "_serve_one", broken)
    writer = _Writer()
    with caplog.at_level("ERROR", logger="openartifact.runner"):
        await runner.handle(_reader(b""), writer)  # type: ignore[arg-type]
    assert "A connection failed" in caplog.text and writer.closed and runner._connections == 0


async def test_a_container_that_cannot_be_removed_is_logged_and_stays_known_for_the_sweep(
    caplog: pytest.LogCaptureFixture,
) -> None:
    docker = FakeDocker()
    runner = _runner(docker)
    docker.fail = "remove:c9"
    runner._live.add("c9")
    with caplog.at_level("ERROR", logger="openartifact.runner"):
        await runner._remove("c9")
    assert "could not be removed" in caplog.text and "the sweep tries again" in caplog.text
    assert "c9" in runner._live


async def test_a_sweep_goes_on_past_a_container_it_cannot_remove() -> None:
    docker = FakeDocker()
    docker.listed = [
        {"Id": "stuck", "Labels": {LABEL_SCOPE: "openartifact", LABEL_DEADLINE: "1"}},
        {"Id": "old", "Labels": {LABEL_SCOPE: "openartifact", LABEL_DEADLINE: "1"}},
        {"Labels": {}},  # no id: nothing to remove
    ]
    docker.fail = "remove:stuck"
    assert await _runner(docker).sweep() == 1


async def test_the_sweep_of_every_half_minute_survives_a_daemon_that_is_not_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner_module, "SWEEP_SECONDS", 0.01)
    docker = FakeDocker()
    docker.fail = "list"
    runner = _runner(docker)
    sweeper = asyncio.create_task(runner._sweep_forever())
    for _ in range(200):
        if docker.calls.count("list") >= 2:
            break
        await asyncio.sleep(0.01)
    assert docker.calls.count("list") >= 2 and not sweeper.done()  # tried again after the failure
    sweeper.cancel()


async def test_a_ceiling_below_what_an_agent_job_needs_is_warned_about_once_at_the_start(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    runner = _runner(FakeDocker(), socket=tmp_path / "r.sock", memory_max_mb=1024)
    with caplog.at_level("INFO", logger="openartifact.runner"):
        await runner.start()
    await runner.stop()
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1
    # both settings are named: the ceiling that cuts and the operator's limit that it cuts, with the memory the kind needs
    assert "OPENARTIFACT_RUNNER_MEMORY_MAX_MB=1024" in warnings[0].getMessage()
    assert "OPENARTIFACT_CODE_MEMORY_LIMIT_MB" in warnings[0].getMessage()
    assert "2048" in warnings[0].getMessage()


@pytest.mark.parametrize("ceiling", [None, 2048, 4096])
async def test_a_ceiling_that_holds_what_an_agent_job_needs_is_not_warned_about(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, ceiling: int | None
) -> None:
    changes = (
        {} if ceiling is None else {"memory_max_mb": ceiling}
    )  # None: the default configuration
    runner = _runner(FakeDocker(), socket=tmp_path / "r.sock", **changes)
    with caplog.at_level("INFO", logger="openartifact.runner"):
        await runner.start()
    await runner.stop()
    assert [r for r in caplog.records if r.levelname == "WARNING"] == []


async def test_the_start_says_so_when_an_image_is_missing_and_lists_the_agent_setup(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    docker = FakeDocker()

    async def no_image(image: str) -> bool:
        return False

    docker.image_exists = no_image  # type: ignore[method-assign]
    runner = _runner(
        docker,
        socket=tmp_path / "r.sock",
        agent_image="agent-img",
        tools_volume="tools",
    )
    with caplog.at_level("INFO", logger="openartifact.runner"):
        await runner.start()
    try:
        assert "The image img is not on this Docker host: every job will fail" in caplog.text
        assert (
            "The agent image agent-img is not on this Docker host: agent jobs will fail"
            in caplog.text
        )
        assert "External agents: image agent-img, tools volume tools" in caplog.text
        assert "Runner listening on" in caplog.text
    finally:
        await runner.stop()


def test_the_runner_that_cannot_be_configured_does_not_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> RunnerSettings:
        raise ValueError("the socket is not a path")

    monkeypatch.setattr(runner_module, "RunnerSettings", refuse)
    with pytest.raises(SystemExit) as stopped:
        runner_module.main()
    assert stopped.value.code == 2
    assert capsys.readouterr().err == "The runner cannot start: the socket is not a path\n"


async def test_the_runner_serves_until_it_is_told_to_stop_and_then_removes_what_it_holds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    docker = FakeDocker()
    runner = _runner(docker, socket=tmp_path / "r.sock")
    handlers: dict[int, Any] = {}
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(
        loop, "add_signal_handler", lambda number, fn: handlers.update({number: fn})
    )
    monkeypatch.setattr(runner_module, "Runner", lambda settings: runner)
    served = asyncio.create_task(runner_module.serve(runner.settings))
    for _ in range(200):
        if len(handlers) == 2:
            break
        await asyncio.sleep(0.01)
    assert set(handlers) == {signal.SIGTERM, signal.SIGINT} and not served.done()
    runner._live.add("left-over")
    handlers[signal.SIGTERM]()
    await asyncio.wait_for(served, 5)
    assert "remove:left-over" in docker.calls
