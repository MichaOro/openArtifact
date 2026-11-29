"""The execution runtime without Docker (ADR-113): the container definition, the runner's checks, the policy and the client.

The boundaries themselves are tested against real containers in ``tests/sandbox``; these tests hold the invariants that
make them hold, in every run of the suite.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from openartifact.runtime.base import Job
from openartifact.runtime.policy import OperatorLimits, PolicyError, policy_for
from openartifact.runtime.protocol import JobLimits, JobOutcome, JobRequest, StreamOutput
from openartifact.runtime.runner import (
    Runner,
    RunnerSettings,
    Workspace,
    _RefusedError,
    _take_signal,
    container_definition,
    parse_workspaces,
)
from openartifact.runtime.sandbox import SandboxRuntime

LIMITS = JobLimits(
    timeout_seconds=30,
    memory_mb=256,
    processes=32,
    cpus=1.0,
    file_mb=8,
    open_files=64,
    output_bytes=4096,
)


def _settings(**changes: Any) -> RunnerSettings:
    return RunnerSettings(image="openartifact:test", _env_file=None, **changes)  # type: ignore[call-arg]


# ── the container definition ─────────────────────────────────────────


def test_a_job_container_has_every_hardening_option_and_no_network_or_mount_by_default() -> None:
    found = container_definition(_settings(), "a" * 32, LIMITS, 234_567, None, None, 1_900_000_000)
    host = found["HostConfig"]
    assert host["NetworkMode"] == "none" and found["NetworkDisabled"] is True
    assert host["ReadonlyRootfs"] is True and host["Privileged"] is False and host["Init"] is True
    assert host["CapDrop"] == ["ALL"] and host["SecurityOpt"] == ["no-new-privileges:true"]
    assert host["IpcMode"] == "private" and host["PidMode"] == "" and host["UsernsMode"] == ""
    assert host["Binds"] == [] and "Mounts" not in host and "Devices" not in host
    assert host["Memory"] == host["MemorySwap"] == 256 * 1024 * 1024
    assert (host["PidsLimit"], host["NanoCpus"]) == (32, 1_000_000_000)
    assert host["LogConfig"]["Type"] == "none"
    assert (
        host["Tmpfs"]["/job"].startswith("rw,nosuid,nodev,")
        and "mode=0700,uid=234567,gid=234567" in host["Tmpfs"]["/job"]
    )
    assert "noexec" in host["Tmpfs"]["/tmp"]
    assert found["User"] == "234567:234567"
    assert found["Env"] == ["PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8", "HOME=/job"]
    assert found["Entrypoint"] == ["python", "-I", "-m", "openartifact.runtime.job_entry"]
    assert found["Image"] == "openartifact:test"
    # nothing of the job (code, context, secrets) is in the definition: they go to stdin
    assert set(found) == {
        "Image", "Entrypoint", "Cmd", "User", "WorkingDir", "Env", "Hostname", "AttachStdin", "AttachStdout",
        "AttachStderr", "OpenStdin", "StdinOnce", "Tty", "NetworkDisabled", "Labels", "HostConfig",
    }  # fmt: skip


def test_a_granted_workspace_is_the_only_bind_and_takes_its_mode() -> None:
    place = Workspace("repo", "/srv/repo", "write", 1000)
    read = container_definition(_settings(), "b" * 32, LIMITS, 1000, None, (place, "read"), 1)
    write = container_definition(
        _settings(), "b" * 32, LIMITS, 1000, "jobs-net", (place, "write"), 1
    )
    assert read["HostConfig"]["Binds"] == ["/srv/repo:/workspace:ro"]
    assert write["HostConfig"]["Binds"] == ["/srv/repo:/workspace:rw"]
    assert (write["HostConfig"]["NetworkMode"], write["NetworkDisabled"]) == ("jobs-net", False)


# ── the operator's workspaces ────────────────────────────────────────


def test_workspaces_are_parsed_with_their_mode_and_owner() -> None:
    found = parse_workspaces("repo=/srv/repo:ro; site=/srv/site:rw:uid=1000;")
    assert found == {
        "repo": Workspace("repo", "/srv/repo", "read", None),
        "site": Workspace("site", "/srv/site", "write", 1000),
    }


@pytest.mark.parametrize(
    "text",
    [
        "repo=srv/repo:ro",  # relative
        "repo=/srv/../etc:ro",  # climbs
        "repo=/:rw",  # the whole host
        "repo=/srv//repo:ro",  # not normalised
        "Repo=/srv/repo:ro",  # name
        "repo=/srv/repo:rwx",  # mode
        "repo=/srv/repo:rw:uid=0",  # root inside the job
        "repo=/srv/repo",  # no mode
        "repo=/a:ro;repo=/b:ro",  # twice
    ],
)
def test_a_malformed_workspace_stops_the_runner_from_starting(text: str) -> None:
    with pytest.raises(ValueError):
        parse_workspaces(text)


# ── the runner's checks of a request ─────────────────────────────────


def _request(**changes: Any) -> JobRequest:
    base: dict[str, Any] = {"job_id": "c" * 32, "language": "sh", "code": "id", "limits": LIMITS}
    return JobRequest(**{**base, **changes})


def test_the_runner_lowers_every_limit_to_its_ceiling() -> None:
    runner = Runner(
        _settings(
            memory_max_mb=64,
            processes_max=8,
            cpus_max=0.5,
            timeout_max_seconds=10,
            output_max_bytes=2048,
        )
    )
    limits, network, workspace = runner.check(_request())
    assert (limits.memory_mb, limits.processes, limits.cpus, limits.timeout_seconds, limits.output_bytes) == (
        64, 8, 0.5, 10, 2048,
    )  # fmt: skip
    assert (network, workspace) == (None, None)


@pytest.mark.parametrize(
    ("changes", "kind", "message"),
    [
        (
            {"network": True},
            "permission_denied",
            "The runner offers no network to jobs (OPENARTIFACT_RUNNER_NETWORK)",
        ),
        (
            {"workspace": {"name": "nope", "access": "read"}},
            "permission_denied",
            "There is no workspace named nope",
        ),
        (
            {"workspace": {"name": "repo", "access": "write"}},
            "permission_denied",
            "Workspace repo is read only",
        ),
        (
            {"env": {"PATH": "/evil"}},
            "invalid_input",
            "'PATH' cannot be an environment variable of a job",
        ),
        (
            {"env": {"OPENARTIFACT_API_TOKEN": "x"}},
            "invalid_input",
            "'OPENARTIFACT_API_TOKEN' cannot be an environment variable of a job",
        ),
        (
            {"env": {"lower": "x"}},
            "invalid_input",
            "'lower' cannot be an environment variable of a job",
        ),
        (
            {"env": {"OK": "a\x00b"}},
            "invalid_input",
            "A value of the job's environment holds a NUL character",
        ),
    ],
)
def test_the_runner_refuses_what_it_does_not_offer(
    changes: dict[str, Any], kind: str, message: str
) -> None:
    runner = Runner(_settings(workspaces="repo=/srv/repo:ro"))
    with pytest.raises(_RefusedError) as refused:
        runner.check(_request(**changes))
    assert (refused.value.kind, refused.value.message) == (kind, message)


def test_a_request_cannot_carry_an_option_of_its_own() -> None:
    """The protocol has no field for an image, a path, a mount or a container option: such a field is refused."""
    raw = {"job_id": "d" * 32, "language": "sh", "code": "id", "limits": LIMITS.model_dump()}
    extra: dict[str, Any]
    for extra in (
        {"image": "alpine"},
        {"binds": ["/:/host"]},
        {"privileged": True},
        {"HostConfig": {}},
    ):
        with pytest.raises(ValueError):
            JobRequest.model_validate_json(json.dumps({**raw, **extra}))


def test_a_runner_without_an_image_does_not_start() -> None:
    with pytest.raises(ValueError, match="OPENARTIFACT_RUNNER_IMAGE"):
        Runner(RunnerSettings(_env_file=None))  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("stderr", "expected", "number"),
    [
        ("boom\n\nOPENARTIFACT_SIGNAL: 9\n", "boom\n", 9),
        ("\nOPENARTIFACT_SIGNAL: 15\n", "", 15),
        ("plain error\n", "plain error\n", None),
        ("OPENARTIFACT_SIGNAL: x\n", "OPENARTIFACT_SIGNAL: x\n", None),
    ],
)
def test_the_signal_line_of_the_entry_is_read_and_removed(
    stderr: str, expected: str, number: int | None
) -> None:
    stream, found = _take_signal(StreamOutput(head=stderr, tail=stderr))
    assert (stream.head, found) == (expected, number)


# ── the policy ───────────────────────────────────────────────────────


def test_the_policy_is_the_same_for_the_node_and_its_tool_but_their_defaults() -> None:
    operator = OperatorLimits(memory_mb=300, processes=20, output_bytes=5000)
    node = policy_for("code", {}, operator, ("KEY",))
    tool = policy_for("code_tool", {}, operator)
    assert (node.language, tool.language) == ("sh", "python")
    assert node.limits.model_dump() | {"output_bytes": 0} == tool.limits.model_dump() | {
        "output_bytes": 0
    }
    assert (node.limits.memory_mb, node.limits.processes, node.secret_names) == (300, 20, ("KEY",))
    assert node.network is False and node.workspace is None


def test_a_node_lowers_its_output_limit_but_never_raises_it() -> None:
    operator = OperatorLimits(output_bytes=5000)
    assert policy_for("code", {"output_limit_bytes": 2000}, operator).limits.output_bytes == 2000
    assert policy_for("code", {"output_limit_bytes": 99999}, operator).limits.output_bytes == 5000
    assert (
        policy_for("code_tool", {"output_limit_bytes": 2000}, operator).limits.output_bytes == 5000
    )


@pytest.mark.parametrize(
    ("kind", "config", "message"),
    [
        ("http", {}, "A http node cannot run code"),
        ("code", {"language": "ruby"}, "The language 'ruby' cannot run here"),
        ("code", {"timeout_seconds": 0}, "The timeout must be 1 to 600 seconds"),
        ("code", {"timeout_seconds": 601}, "The timeout must be 1 to 600 seconds"),
        (
            "code",
            {"workspace": "repo", "workspace_access": "admin"},
            "The workspace access is read or write",
        ),
    ],
)
def test_the_policy_refuses_what_a_node_cannot_ask_for(
    kind: str, config: dict[str, Any], message: str
) -> None:
    with pytest.raises(PolicyError, match=message):
        policy_for(kind, config, OperatorLimits())


# ── the application's client against a runner that misbehaves ────────


async def _serve(
    path: Path, answer: bytes | None, seen: list[bytes], closed: asyncio.Event
) -> asyncio.AbstractServer:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        seen.append(await reader.readline())
        if answer is not None:
            writer.write(answer)
            await writer.drain()
            writer.close()
            return
        await reader.read()  # wait until the application goes away
        closed.set()
        writer.close()

    return await asyncio.start_unix_server(handle, path=str(path))


def _job(**config: Any) -> Job:
    policy = policy_for("code", {"timeout_seconds": 1, **config}, OperatorLimits())
    return Job(policy, "echo hi", None, {"API_KEY": "v"}, "n1")


@pytest.mark.parametrize(
    ("answer", "kind", "start"),
    [
        (b"not json\n", "unknown", "The sandbox runner answered in a way that cannot be read"),
        (
            b'{"version": 1, "exit_code": "zero"}\n',
            "unknown",
            "The sandbox runner answered in a way that cannot be read",
        ),
        (b"", "unavailable", "The sandbox runner ended the connection without an answer"),
    ],
)
async def test_an_answer_the_runner_should_not_give_is_a_failed_job(
    tmp_path: Path, answer: bytes, kind: str, start: str
) -> None:
    path = Path("/tmp") / f"oa-c-{tmp_path.name[-20:]}.sock"
    seen: list[bytes] = []
    server = await _serve(path, answer, seen, asyncio.Event())
    try:
        outcome = await SandboxRuntime(path).run(_job())
    finally:
        server.close()
        path.unlink(missing_ok=True)
    assert outcome.error_kind == kind and (outcome.error or "").startswith(start)
    sent = JobRequest.model_validate_json(seen[0])
    assert (sent.env, sent.code, sent.limits.timeout_seconds) == ({"API_KEY": "v"}, "echo hi", 1)


async def test_a_cancelled_job_closes_its_connection_so_the_runner_ends_it(tmp_path: Path) -> None:
    path = Path("/tmp") / f"oa-k-{tmp_path.name[-20:]}.sock"
    closed = asyncio.Event()
    server = await _serve(path, None, [], closed)
    try:
        task = asyncio.create_task(SandboxRuntime(path).run(_job(timeout_seconds=60)))
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(closed.wait(), 5)
    finally:
        server.close()
        path.unlink(missing_ok=True)


async def test_no_runner_is_a_failed_job_never_a_local_run(tmp_path: Path) -> None:
    outcome = await SandboxRuntime(tmp_path / "missing.sock").run(_job())
    assert outcome.error_kind == "unavailable"
    assert outcome == JobOutcome(error=outcome.error, error_kind="unavailable")


@pytest.mark.parametrize(
    "text",
    [
        "site=/srv/site:rw;sub=/srv/site/sub:rw:uid=1000",  # a job on site could swap sub for a symlink to anywhere
        "sub=/srv/site/sub:ro;site=/srv/site:rw",
        "a=/srv/x:ro;b=/srv/x:rw",
        "docker=/var/run:rw",
        "sock=/var/lib/docker/volumes:ro",
        "etc=/etc:ro",
        "proc=/proc/1:ro",
    ],
)
def test_overlapping_workspaces_and_system_directories_are_refused(text: str) -> None:
    """The independent review: Docker resolves a symlink in a bind source, so one workspace may not lie in another."""
    with pytest.raises(ValueError, match=r"overlap|directory of the system"):
        parse_workspaces(text)


async def test_beyond_its_places_and_queue_the_runner_refuses_before_reading(
    tmp_path: Path,
) -> None:
    from openartifact.runtime import runner as runner_module

    path = Path("/tmp") / f"oa-q-{tmp_path.name[-20:]}.sock"
    runner = Runner(_settings(socket=path, max_parallel=1))
    runner._connections = 1 + runner_module.MAX_WAITING  # as if that many were served or waiting
    server = await asyncio.start_unix_server(runner.handle, path=str(path))
    try:
        reader, writer = await asyncio.open_unix_connection(str(path))
        answer = JobOutcome.model_validate_json(await reader.readline())
        writer.close()
    finally:
        server.close()
        path.unlink(missing_ok=True)
    assert (answer.error_kind, answer.error) == (
        "unavailable",
        "The runner has too many jobs waiting; try again later",
    )
