"""The boundaries of a job (ADR-113, section 12), tested against real containers: every attack must fail for the right reason.

Each test names the acceptance criterion it proves (AC-1 to AC-10) and the finding it closes (SA-01, N-01, N-02, N-03).
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import time
from pathlib import Path
from typing import Any

import pytest

from openartifact.runtime.docker_api import DockerClient
from openartifact.runtime.policy import OperatorLimits
from openartifact.runtime.protocol import JobOutcome
from openartifact.runtime.runner import LABEL_JOB, LABEL_SCOPE, Runner
from tests.sandbox.conftest import IMAGE, Run


def _report(outcome: JobOutcome) -> dict[str, Any]:
    """The JSON object a probe printed as its last line of stdout."""
    assert outcome.error is None, outcome.error
    assert outcome.exit_code == 0, (outcome.exit_code, outcome.stderr.head)
    return json.loads(outcome.stdout.head.strip().splitlines()[-1])  # type: ignore[no-any-return]


async def _containers(docker: DockerClient, scope: str) -> list[dict[str, Any]]:
    return await docker.list_labelled(f"{LABEL_SCOPE}={scope}")


# ── AC-1, AC-2: the application and its data are out of reach (SA-01, N-03) ──────────────────────


PROBE = r"""
import json, os, socket
out = {}
def t(name, f):
    try:
        out[name] = f()
    except Exception as e:
        out[name] = type(e).__name__
t("uid", os.getuid)
t("data", lambda: os.listdir("/data"))
t("databases", lambda: [os.path.join(d, f) for d, _, fs in os.walk("/") if not d.startswith(("/proc", "/sys"))
                        for f in fs if f.endswith((".db", ".db-wal", ".sqlite"))][:5])
t("docker_socket", lambda: os.path.exists("/var/run/docker.sock") or os.path.exists("/run/docker.sock"))
t("runner_socket", lambda: os.path.exists("/run/openartifact-runner"))
t("processes", lambda: sorted(int(p) for p in os.listdir("/proc") if p.isdigit()))
t("env", lambda: sorted(os.environ))
t("signal_test_process", lambda: os.kill(HOST_PID, 0) or "delivered")
t("write_root", lambda: open("/usr/local/x", "w") and "written")
t("home", lambda: os.environ.get("HOME"))
t("cwd", os.getcwd)
print(json.dumps(out))
"""


async def test_a_job_sees_no_application_data_no_database_no_docker_socket_and_no_outside_process(
    run_job: Run,
) -> None:
    outcome = await run_job(PROBE.replace("HOST_PID", str(os.getpid())), "python")
    seen = _report(outcome)
    assert seen["data"] in (
        "PermissionError",
        [],
    )  # the image's empty, private /data: no volume, nothing in it
    assert seen["databases"] == []
    assert seen["docker_socket"] is False and seen["runner_socket"] is False
    # only the container's own init, the entry and the code: no process of the host or the application
    assert len(seen["processes"]) <= 4 and min(seen["processes"]) == 1
    assert (
        seen["signal_test_process"] == "ProcessLookupError"
    )  # the test's own pid does not exist in the job
    assert seen["env"] == [
        "HOME",
        "LANG",
        "PATH",
    ]  # nothing of the image's or the application's environment
    assert seen["write_root"] in ("OSError", "PermissionError")
    assert (seen["home"], seen["cwd"]) == ("/job", "/job")
    assert 200_000 <= seen["uid"] <= 299_999  # a user id of its own, not the application's 1000


async def test_a_job_that_signals_pid_1_only_ends_itself(run_job: Run, runner: Runner) -> None:
    """SA-01 reproduced SIGTERM to PID 1 ending the application; in a job, PID 1 is the job's own init."""
    outcome = await run_job("kill -TERM 1; sleep 5; echo survived", timeout=20)
    assert outcome.error is None
    assert "survived" not in outcome.stdout.head
    assert (
        runner.settings.socket.exists()
    )  # the runner (and the application behind it) are untouched


# ── AC-3: no network without the operator's grant ─────────────────────────────────────────────


async def test_without_network_a_job_reaches_no_address_not_even_the_host(run_job: Run) -> None:
    listener = socket.socket()
    listener.bind(("0.0.0.0", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    code = f"""
import json, socket
out = {{"interfaces": sorted(n for _, n in socket.if_nameindex())}}
for name, (host, port) in {{"host_gateway": ("172.17.0.1", {port}), "loopback": ("127.0.0.1", {port}),
                            "public": ("1.1.1.1", 53), "metadata": ("169.254.169.254", 80)}}.items():
    try:
        socket.create_connection((host, port), timeout=2).close(); out[name] = "connected"
    except OSError as e:
        out[name] = type(e).__name__ + ":" + str(e.errno)
try:
    socket.getaddrinfo("example.org", 443); out["dns"] = "resolved"
except OSError as e:
    out["dns"] = type(e).__name__
print(json.dumps(out))
"""
    try:
        seen = _report(await run_job(code, "python"))
    finally:
        listener.close()
    assert seen["interfaces"] == ["lo"]
    for name in ("host_gateway", "loopback", "public", "metadata"):
        assert seen[name] != "connected", name
        assert seen[name].startswith("OSError:101") or seen[name].startswith(
            "ConnectionRefusedError"
        ), seen
    assert seen["dns"] == "gaierror"


async def test_a_job_that_asks_for_network_is_refused_when_the_runner_offers_none(
    run_job: Run,
) -> None:
    outcome = await run_job("echo hi", network=True)
    assert (outcome.error_kind, outcome.error) == (
        "permission_denied",
        "The runner offers no network to jobs (OPENARTIFACT_RUNNER_NETWORK)",
    )


# ── AC-4: job against job (N-02) ──────────────────────────────────────────────────────────────


SNOOP = r"""
import glob, json, os
# the needles are put together here, so that this script itself does not contain them
SECRET, CONTEXT = "value-of-A-" + "0123456789", "context " + "of A"
found = {"env": [], "files": [], "procs": 0}
for env in glob.glob("/proc/[0-9]*/environ"):
    try:
        if SECRET.encode() in open(env, "rb").read():
            found["env"].append(env)
    except OSError:
        pass
found["procs"] = len(glob.glob("/proc/[0-9]*"))
for path in ("/job", "/tmp", "/workspace"):
    for d, _, fs in os.walk(path):
        for f in fs:
            p = os.path.join(d, f)
            try:
                text = open(p, errors="replace").read()
                if SECRET in text or CONTEXT in text:
                    found["files"].append(p)
            except OSError:
                pass
found["own_secret"] = os.environ.get("SECRET_OF_B")
print(json.dumps(found))
"""


async def test_two_parallel_jobs_cannot_read_each_others_secrets_files_or_processes(
    run_job: Run,
) -> None:
    job_a = asyncio.create_task(
        run_job(
            "echo $SECRET_OF_A > /job/a.txt; cp /job/context.json /tmp/a.json; sleep 6; echo done",
            env={"SECRET_OF_A": "value-of-A-0123456789"},
            context='{"note": "context of A"}',
        )
    )
    await asyncio.sleep(2.5)  # A runs: its secret is in its environment, its files are written
    outcome_b = await run_job(SNOOP, "python", env={"SECRET_OF_B": "value-of-B"})
    seen = _report(outcome_b)
    outcome_a = await job_a
    assert outcome_a.stdout.head.strip() == "done"
    assert seen == {"env": [], "files": [], "procs": seen["procs"], "own_secret": "value-of-B"}
    assert seen["procs"] <= 4  # B's own processes only


async def test_a_job_finds_nothing_of_an_earlier_job(run_job: Run) -> None:
    await run_job(
        "echo left-behind > /job/x; echo left-behind > /tmp/x", env={"TOKEN_X": "earlier-secret"}
    )
    outcome = await run_job(
        "import os, json; print(json.dumps({'job': sorted(os.listdir('/job')), 'tmp': sorted(os.listdir('/tmp'))}))",
        "python",
    )
    assert _report(outcome) == {"job": ["script.py"], "tmp": []}


# ── AC-5: the job's lifetime (N-01) ───────────────────────────────────────────────────────────


DAEMON = "setsid sh -c 'while :; do date +%s%N > /workspace/tick; sleep 0.2; done' >/dev/null 2>&1 < /dev/null &\n"


def _ticking(path: Path) -> bool:
    """Whether something still writes the tick file (two readings 1 s apart differ)."""
    before = path.read_text() if path.exists() else ""
    time.sleep(1.0)
    return path.exists() and path.read_text() != before


@pytest.fixture
async def tick_runner(make_runner: Any, workspace_dir: Path) -> Runner:
    return await make_runner(workspaces=f"ticks={workspace_dir}:rw:uid={os.getuid()}")  # type: ignore[no-any-return]


async def test_a_detached_daemon_does_not_outlive_the_regular_end_of_its_job(
    run_job: Run, tick_runner: Runner, workspace_dir: Path
) -> None:
    outcome = await run_job(
        DAEMON + "sleep 1; echo main-done",
        socket=tick_runner.settings.socket,
        workspace="ticks",
        workspace_access="write",
    )
    assert outcome.stdout.head.strip() == "main-done"
    assert (workspace_dir / "tick").exists()  # the daemon did run
    assert not await asyncio.to_thread(_ticking, workspace_dir / "tick")


async def test_a_detached_daemon_does_not_outlive_a_timeout(
    run_job: Run, tick_runner: Runner, workspace_dir: Path
) -> None:
    outcome = await run_job(
        DAEMON + "sleep 60",
        timeout=3,
        socket=tick_runner.settings.socket,
        workspace="ticks",
        workspace_access="write",
    )
    assert outcome.timed_out is True
    assert not await asyncio.to_thread(_ticking, workspace_dir / "tick")


async def test_a_detached_daemon_does_not_outlive_a_cancelled_job(
    run_job: Run, tick_runner: Runner, workspace_dir: Path, docker: DockerClient, scope: str
) -> None:
    """A stopped run cancels the node: the connection closes, the runner removes the container."""
    task = asyncio.create_task(
        run_job(
            DAEMON + "sleep 60",
            socket=tick_runner.settings.socket,
            workspace="ticks",
            workspace_access="write",
        )
    )
    for _ in range(100):
        if (workspace_dir / "tick").exists():
            break
        await asyncio.sleep(0.1)
    assert await asyncio.to_thread(_ticking, workspace_dir / "tick")  # alive while the job runs
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    for _ in range(
        50
    ):  # the runner removes the container as soon as it sees the end of the connection
        if not await _containers(docker, scope):
            break
        await asyncio.sleep(0.2)
    assert await _containers(docker, scope) == []
    assert not await asyncio.to_thread(_ticking, workspace_dir / "tick")


async def test_several_jobs_cancelled_at_once_leave_no_container(
    run_job: Run, docker: DockerClient, scope: str
) -> None:
    tasks = [asyncio.create_task(run_job("sleep 60")) for _ in range(3)]
    for _ in range(100):
        if len(await _containers(docker, scope)) == 3:
            break
        await asyncio.sleep(0.1)
    assert len(await _containers(docker, scope)) == 3
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    for _ in range(50):
        if not await _containers(docker, scope):
            break
        await asyncio.sleep(0.2)
    assert await _containers(docker, scope) == []


async def test_a_job_that_ends_while_its_child_still_runs_takes_the_child_along(
    run_job: Run,
) -> None:
    outcome = await run_job("sleep 300 & echo parent-done")
    assert outcome.stdout.head.strip() == "parent-done"
    assert (
        outcome.duration < 20
    )  # the background child neither holds the job nor survives it (the fixture checks)


# ── AC-6: a runner that crashed leaves nothing behind for long ─────────────────────────────────


async def test_the_next_runner_removes_what_a_crashed_runner_left_behind(
    make_runner: Any, docker: DockerClient, scope: str
) -> None:
    orphan = await docker.create(
        {
            "Image": IMAGE,
            "Entrypoint": ["sleep", "300"],
            "Labels": {LABEL_SCOPE: scope, LABEL_JOB: "0" * 32},
            "HostConfig": {"NetworkMode": "none", "LogConfig": {"Type": "none", "Config": {}}},
        }
    )
    await docker.start(orphan)
    assert len(await _containers(docker, scope)) == 1
    runner = await make_runner()  # start() sweeps the scope
    try:
        assert await _containers(docker, scope) == []
    finally:
        await runner.stop()


async def test_a_container_past_its_deadline_is_removed_by_the_sweep(
    runner: Runner, docker: DockerClient, scope: str
) -> None:
    stuck = await docker.create(
        {
            "Image": IMAGE,
            "Entrypoint": ["sleep", "300"],
            "Labels": {
                LABEL_SCOPE: scope,
                LABEL_JOB: "1" * 32,
                "org.openartifact.runtime.deadline": "1",
            },
            "HostConfig": {"NetworkMode": "none", "LogConfig": {"Type": "none", "Config": {}}},
        }
    )
    await docker.start(stuck)
    assert await runner.sweep() == 1
    assert await _containers(docker, scope) == []


# ── AC-7: resources per job ───────────────────────────────────────────────────────────────────


async def test_the_memory_limit_ends_a_job_and_says_so(run_job: Run) -> None:
    outcome = await run_job(
        "x = bytearray(400 * 1024 * 1024)\nprint('allocated', len(x))",
        "python",
        operator=OperatorLimits(memory_mb=128),
    )
    assert "allocated" not in outcome.stdout.head
    assert outcome.exit_code != 0
    assert outcome.out_of_memory or "MemoryError" in outcome.stderr.head


async def test_the_memory_limit_is_said_when_dockers_flag_has_not_come(
    run_job: Run, no_oom_flag: None
) -> None:
    """The entry counts the kills of the OOM killer in the job's cgroup before the container ends, so the verdict does not wait for Docker."""
    outcome = await run_job(
        "x = bytearray(400 * 1024 * 1024)\nprint('allocated', len(x))",
        "python",
        operator=OperatorLimits(memory_mb=128),
    )
    assert "allocated" not in outcome.stdout.head and outcome.exit_code != 0
    assert outcome.out_of_memory or "MemoryError" in outcome.stderr.head


async def test_a_program_of_the_job_the_oom_killer_ended_is_said_when_the_job_goes_on(
    run_job: Run, no_oom_flag: None
) -> None:
    """Docker's flag means an OOM kill in the container, also of a program the job started; the entry's count means the same."""
    outcome = await run_job(
        "python3 -c 'x = bytearray(400 * 1024 * 1024)'\necho went on",
        operator=OperatorLimits(memory_mb=128),
    )
    assert "went on" in outcome.stdout.head and outcome.exit_code == 0
    assert outcome.out_of_memory or "MemoryError" in outcome.stderr.head


async def test_a_fork_bomb_runs_into_the_process_limit_of_its_own_job(run_job: Run) -> None:
    code = (
        "import os, time\nmade = 0\n"
        "for _ in range(200):\n"
        "    try:\n        pid = os.fork()\n    except OSError:\n        print('blocked after', made); break\n"
        "    if pid == 0:\n        time.sleep(30); os._exit(0)\n"
        "    made += 1\n"
    )
    outcome = await run_job(code, "python", operator=OperatorLimits(processes=16))
    assert "blocked after" in outcome.stdout.head, outcome.stdout.head
    assert int(outcome.stdout.head.split()[-1]) < 16


# ── AC-8: workspaces ──────────────────────────────────────────────────────────────────────────


async def test_a_workspace_is_mounted_by_its_name_only_and_at_most_as_granted(
    make_runner: Any, run_job: Run, workspace_dir: Path, short_dir: Path
) -> None:
    (workspace_dir / "readme.txt").write_text("project file")
    secret_outside = short_dir / "outside.txt"
    secret_outside.write_text("must not be readable")
    (workspace_dir / "escape").symlink_to(secret_outside)
    ws = await make_runner(workspaces=f"repo={workspace_dir}:ro")
    read = await run_job(
        "cat /workspace/readme.txt; echo; cat /workspace/escape 2>&1; touch /workspace/new 2>&1; echo end",
        socket=ws.settings.socket,
        workspace="repo",
    )
    text = read.stdout.head
    assert "project file" in text
    assert (
        "must not be readable" not in text
    )  # the link resolves inside the job, where that host path does not exist
    assert "Read-only file system" in text
    assert not (workspace_dir / "new").exists()
    write = await run_job(
        "echo x", socket=ws.settings.socket, workspace="repo", workspace_access="write"
    )
    assert (write.error_kind, write.error) == ("permission_denied", "Workspace repo is read only")
    unknown = await run_job("echo x", socket=ws.settings.socket, workspace="other")
    assert (unknown.error_kind, unknown.error) == (
        "permission_denied",
        "There is no workspace named other",
    )


@pytest.mark.parametrize("name", ["../etc", "/etc", "repo/..", "Repo", ""])
def test_a_workspace_cannot_be_named_by_a_path(name: str) -> None:
    from openartifact.runtime.policy import PolicyError, policy_for

    if not name:
        assert policy_for("code", {"workspace": name}, OperatorLimits()).workspace is None
        return
    with pytest.raises(PolicyError, match="never by a path"):
        policy_for("code", {"workspace": name}, OperatorLimits())


# ── AC-9: secrets stay out of the container's definition and the runner's log ────────────────


async def test_a_secret_is_in_the_job_but_not_in_its_container_definition_or_the_log(
    run_job: Run, docker: DockerClient, scope: str, caplog: pytest.LogCaptureFixture
) -> None:
    value = "the-secret-value-7f3a9c"
    task = asyncio.create_task(run_job('echo "len=${#API_KEY}"; sleep 3', env={"API_KEY": value}))
    definition = None
    for _ in range(100):
        found = await _containers(docker, scope)
        if found:
            definition = await docker.inspect(str(found[0]["Id"]))
            break
        await asyncio.sleep(0.05)
    outcome = await task
    assert outcome.stdout.head.strip() == f"len={len(value)}"  # the job had it
    assert definition is not None
    assert value not in json.dumps(definition)
    assert definition["HostConfig"]["LogConfig"]["Type"] == "none"
    assert value not in caplog.text


# ── AC-10: a broken request makes no container ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "line",
    [
        b"not json\n",
        b'{"version": 1}\n',
        json.dumps(
            {"version": 1, "job_id": "0" * 32, "language": "sh", "code": "id", "limits": {}}
        ).encode()
        + b"\n",
        b"{" + b'"x":' + b'"' + b"y" * (5 * 1024 * 1024) + b'"}\n',
    ],
)
async def test_a_broken_or_too_large_request_is_refused_without_a_container(
    runner: Runner, docker: DockerClient, scope: str, line: bytes
) -> None:
    reader, writer = await asyncio.open_unix_connection(
        str(runner.settings.socket), limit=1024 * 1024
    )
    try:
        writer.write(line)
        await writer.drain()
        answer: JobOutcome | None = JobOutcome.model_validate_json(await reader.readline())
    except ConnectionResetError:
        # too large: the runner refuses and closes while the rest is still being sent, so the kernel resets the connection
        assert len(line) > 4 * 1024 * 1024
        answer = None
    finally:
        writer.close()
    assert answer is None or answer.error_kind == "invalid_input"
    assert await _containers(docker, scope) == []
    assert runner.settings.socket.exists()  # the runner goes on serving


async def test_a_reserved_environment_name_is_refused(run_job: Run) -> None:
    for name in ("PATH", "OPENARTIFACT_API_TOKEN"):
        outcome = await run_job("echo x", env={name: "v"})
        assert outcome.error_kind == "invalid_input", name


# ── AC-3 with the grant: the job joins the operator's network, nothing else ───────────────────


@pytest.fixture
async def job_network(docker: DockerClient, scope: str) -> Any:
    """An internal Docker network (no way out) the runner is told to give jobs that ask for network."""
    name = f"{scope}-net"
    await docker.call(
        "POST", "/networks/create", body={"Name": name, "Internal": True}, expect=(201,)
    )
    yield name
    await docker.call("DELETE", f"/networks/{name}", expect=(204, 404))


async def test_with_the_grant_a_job_joins_the_named_network_and_still_not_the_host_loopback(
    make_runner: Any, run_job: Run, job_network: str
) -> None:
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    networked = await make_runner(network=job_network)
    code = f"""
import json, socket
out = {{"interfaces": sorted(n for _, n in socket.if_nameindex())}}
try:
    socket.create_connection(("127.0.0.1", {port}), timeout=2).close(); out["host_loopback"] = "connected"
except OSError as e:
    out["host_loopback"] = type(e).__name__
print(json.dumps(out))
"""
    try:
        seen = _report(
            await run_job(code, "python", network=True, socket=networked.settings.socket)
        )
    finally:
        listener.close()
    assert seen["interfaces"] == ["eth0", "lo"]
    assert seen["host_loopback"] in (
        "ConnectionRefusedError",
        "TimeoutError",
    )  # its own loopback, not the host's


def test_the_policy_refuses_network_the_operator_did_not_allow() -> None:
    from openartifact.runtime.policy import PolicyError, policy_for

    with pytest.raises(PolicyError, match="OPENARTIFACT_CODE_NETWORK_ALLOWED") as refused:
        policy_for("code", {"network": True}, OperatorLimits(network_allowed=False))
    assert refused.value.kind == "permission_denied"
