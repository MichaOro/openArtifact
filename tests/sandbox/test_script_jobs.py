"""The Code node's job against real containers (ADR-118): what the container does not allow whatever the script does, and what the two
layers inside it (the import list and the audit hook) add.

Two kinds of test. The tests that begin ``test_the_container_`` run a **probe** in the very container the runner defines for a script job
(``container_definition(..., "script")``, with the probe as the entry), so they show what the container itself keeps out: they do not
depend on the script host. The others go the whole way (policy, sandbox runtime, socket, runner, entry, host, application's checks) with a
script, and show what a script can and cannot do.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from openartifact.engine.script_runner import interpret_script
from openartifact.runtime.base import Job
from openartifact.runtime.docker_api import DockerClient
from openartifact.runtime.policy import OperatorLimits, policy_for
from openartifact.runtime.protocol import JobLimits, JobOutcome, JobRequest
from openartifact.runtime.runner import LABEL_SCOPE, Runner, container_definition
from openartifact.runtime.sandbox import SandboxRuntime
from tests.sandbox.conftest import Run

RunScript = Callable[..., Awaitable[JobOutcome]]
Probe = Callable[[str], Awaitable[dict[str, Any]]]

PROBE_LIMITS = JobLimits(
    timeout_seconds=30,
    memory_mb=256,
    processes=16,
    cpus=1.0,
    file_mb=64,
    open_files=256,
    output_bytes=1_000_000,
)


@pytest.fixture
def run_script(runner: Runner) -> RunScript:
    """One Code node's job through the whole path: the policy of kind ``script``, the sandbox runtime, the socket, the runner, Docker."""

    async def run(
        code: str,
        *,
        timeout: int = 30,
        context: str | None = None,
        operator: OperatorLimits | None = None,
        input_files: list[tuple[str, str]] | None = None,
        **config: Any,
    ) -> JobOutcome:
        policy = policy_for(
            "script",
            {"timeout_seconds": timeout, **config},
            operator or OperatorLimits(network_allowed=True),
        )
        return await SandboxRuntime(runner.settings.socket).run(
            Job(policy, code, context, {}, "script-node", input_files=input_files or ())
        )

    return run


@pytest.fixture
def probe(runner: Runner, docker: DockerClient) -> Probe:
    """Run Python in a container made from the runner's definition of a script job, the probe as its entry; the JSON it prints is returned."""

    async def run(code: str) -> dict[str, Any]:
        definition = container_definition(
            runner.settings,
            uuid.uuid4().hex,
            PROBE_LIMITS,
            250_001,
            None,
            None,
            int(time.time()) + 300,
            "script",
        )
        definition["Entrypoint"] = ["python", "-I", "-c", code]
        container = await docker.create(definition)
        text = b""
        try:
            async with docker.attach(container) as attached:
                await docker.start(container)
                await attached.send_stdin(b"")
                async for kind, chunk in attached.frames():
                    if kind == 1:
                        text += chunk
            await docker.wait(container)
        finally:
            await docker.remove(container)
        return json.loads(text.decode().strip().splitlines()[-1])  # type: ignore[no-any-return]

    return run


async def _containers(docker: DockerClient, scope: str) -> list[dict[str, Any]]:
    return await docker.list_labelled(f"{LABEL_SCOPE}={scope}")


# ── what the container keeps out, whatever runs in it (the boundary) ─────────────────────────────


CONTAINER_PROBE = r"""
import json, os, socket
out = {}
def t(name, f):
    try:
        out[name] = f()
    except Exception as e:
        out[name] = type(e).__name__ + ":" + str(getattr(e, "errno", ""))
out["interfaces"] = sorted(n for _, n in socket.if_nameindex())
for name, (host, port) in {"host_gateway": ("172.17.0.1", 2909), "loopback": ("127.0.0.1", 2909),
                           "public": ("1.1.1.1", 53), "metadata": ("169.254.169.254", 80)}.items():
    t(name, lambda h=host, p=port: socket.create_connection((h, p), timeout=2).close() or "connected")
t("dns", lambda: socket.getaddrinfo("example.org", 443) and "resolved")
t("data", lambda: os.listdir("/data"))
t("databases", lambda: [os.path.join(d, f) for d, _, fs in os.walk("/") if not d.startswith(("/proc", "/sys"))
                        for f in fs if f.endswith((".db", ".db-wal", ".sqlite"))][:5])
t("docker_socket", lambda: os.path.exists("/var/run/docker.sock") or os.path.exists("/run/docker.sock"))
t("runner_socket", lambda: os.path.exists("/run/openartifact-runner"))
t("write_root", lambda: open("/usr/local/x", "w") and "written")
t("write_etc", lambda: open("/etc/x", "w") and "written")
t("write_job", lambda: open("/job/x", "w").write("ok"))
t("write_tmp", lambda: open("/tmp/x", "w").write("ok"))
def run_from(path):
    import subprocess
    open(path, "w").write("#!/bin/sh\necho ran\n"); os.chmod(path, 0o755)
    return subprocess.run([path], capture_output=True, text=True).stdout.strip()
t("exec_in_job", lambda: run_from("/job/run.sh"))
t("exec_in_tmp", lambda: run_from("/tmp/run.sh"))
t("uid", os.getuid)
t("env", lambda: sorted(os.environ))
t("processes", lambda: sorted(int(p) for p in os.listdir("/proc") if p.isdigit()))
t("mounts_of_the_host", lambda: [l.split()[1] for l in open("/proc/mounts") if l.split()[1].startswith(("/home", "/srv", "/var/lib/docker", "/data"))])
print(json.dumps(out))
"""


async def test_the_container_of_a_script_job_has_no_network_interface_and_reaches_no_address(
    probe: Probe,
) -> None:
    seen = await probe(CONTAINER_PROBE)
    assert seen["interfaces"] == ["lo"]
    for name in ("host_gateway", "loopback", "public", "metadata"):
        assert seen[name] != "connected", name
        assert seen[name].startswith(("OSError:101", "ConnectionRefusedError", "OSError:")), seen
    assert seen["dns"].startswith("gaierror")


async def test_the_container_of_a_script_job_has_no_application_data_no_database_and_no_socket(
    probe: Probe,
) -> None:
    seen = await probe(CONTAINER_PROBE)
    assert seen["data"] in ([], "PermissionError:13")  # the image's empty, closed /data: no volume
    assert seen["databases"] == []
    assert seen["docker_socket"] is False and seen["runner_socket"] is False
    assert seen["mounts_of_the_host"] == []
    # the probe is the entry itself, so the image's own variables show (Python's version, its key); none is the application's
    assert not [name for name in seen["env"] if "TOKEN" in name or "SECRET" in name]
    assert (
        "OPENARTIFACT_API_TOKEN" not in seen["env"] and "OPENARTIFACT_SECRET_KEY" not in seen["env"]
    )
    assert {"HOME", "LANG", "PATH"} <= set(seen["env"])
    assert 200_000 <= 250_001 and seen["uid"] == 250_001  # a user id of its own
    assert (
        len(seen["processes"]) <= 3 and min(seen["processes"]) == 1
    )  # its own init and probe only


async def test_the_container_of_a_script_job_writes_only_in_its_private_directories_and_runs_nothing_from_them(
    probe: Probe,
) -> None:
    seen = await probe(CONTAINER_PROBE)
    assert seen["write_root"].startswith(("OSError", "PermissionError", "OSError:30", "OSError:13"))
    assert seen["write_etc"].startswith(("OSError", "PermissionError"))
    assert (
        seen["write_job"] == 2 and seen["write_tmp"] == 2
    )  # the two tmpfs of the job: they take a file
    # /job is noexec for a script job (ADR-118), /tmp always was: a program the script writes cannot be started from either
    assert seen["exec_in_job"].startswith("PermissionError:13"), seen["exec_in_job"]
    assert seen["exec_in_tmp"].startswith("PermissionError:13"), seen["exec_in_tmp"]


async def test_the_container_of_a_script_job_has_every_hardening_option_of_every_job(
    runner: Runner, docker: DockerClient
) -> None:
    definition = container_definition(
        runner.settings,
        uuid.uuid4().hex,
        PROBE_LIMITS,
        250_002,
        None,
        None,
        int(time.time()) + 300,
        "script",
    )
    definition["Entrypoint"] = ["python", "-I", "-c", "import time; time.sleep(30)"]
    container = await docker.create(definition)
    try:
        await docker.start(container)
        host = (await docker.inspect(container))["HostConfig"]
    finally:
        await docker.kill(container)
        await docker.remove(container)
    assert host["NetworkMode"] == "none" and host["ReadonlyRootfs"] is True
    assert host["CapDrop"] == ["ALL"] and host["Privileged"] is False
    assert host["SecurityOpt"] == ["no-new-privileges:true"]
    assert host["Binds"] in (None, []) and host["PidsLimit"] == 16
    assert host["Memory"] == host["MemorySwap"] == 256 * 1024 * 1024
    assert "noexec" in host["Tmpfs"]["/job"]


async def test_a_job_cannot_read_the_secrets_or_files_of_another_job_running_beside_it(
    run_job: Run, probe: Probe
) -> None:
    """Job A is an Execute Command job with a secret and files; job B is the script container's probe, started while A runs."""
    snoop = r"""
import glob, json, os
SECRET, CONTEXT = "value-of-A-" + "0123456789", "context " + "of A"
found = {"env": [], "files": [], "procs": len(glob.glob("/proc/[0-9]*"))}
for env in glob.glob("/proc/[0-9]*/environ"):
    try:
        if SECRET.encode() in open(env, "rb").read():
            found["env"].append(env)
    except OSError:
        pass
for path in ("/job", "/tmp", "/workspace"):
    for d, _, fs in os.walk(path):
        for f in fs:
            p = os.path.join(d, f)
            try:
                if SECRET in open(p, errors="replace").read() or CONTEXT in open(p, errors="replace").read():
                    found["files"].append(p)
            except OSError:
                pass
print(json.dumps(found))
"""
    job_a = asyncio.create_task(
        run_job(
            "echo $SECRET_OF_A > /job/a.txt; cp /job/context.json /tmp/a.json; sleep 8; echo done",
            env={"SECRET_OF_A": "value-of-A-0123456789"},
            context='{"note": "context of A"}',
        )
    )
    await asyncio.sleep(3)  # A runs: its secret is in its environment, its files are written
    seen = await probe(snoop)
    assert (await job_a).stdout.head.strip() == "done"
    assert seen["env"] == [] and seen["files"] == []
    assert seen["procs"] <= 3  # its own processes only


# ── what a script can and cannot do, the whole way ───────────────────────────────────────────────


async def test_an_allowed_import_runs_and_the_script_hands_back_its_result_through_the_runner(
    run_script: RunScript,
) -> None:
    code = (
        "import json, re, csv, datetime, io\n"
        "rows = list(csv.reader(io.StringIO('a,b\\n1,2\\n')))\n"
        "stamp = datetime.date(2026, 11, 30).isoformat()\n"
        "result = {'output': stamp + ' ' + re.sub(r'\\d', '#', context['card']['title']),\n"
        "          'data': {'rows': rows, 'json': json.dumps({'k': 1})},\n"
        "          'files': [{'path': 'report/summary.md', 'content': '# ' + context['card']['title'] + '\\n'}]}\n"
    )
    outcome = await run_script(code, context='{"card": {"title": "Audit 42"}}')
    assert outcome.error is None and outcome.exit_code == 0, outcome
    result = interpret_script(outcome, 30, 512)
    assert result.outcome == "pass", result.reason
    assert result.output == "2026-11-30 Audit ##"
    assert result.data is not None and result.data["rows"] == [["a", "b"], ["1", "2"]]
    assert [(f.path, f.content) for f in result.files] == [("report/summary.md", "# Audit 42\n")]
    assert result.data["files"][0]["path"] == "report/summary.md"


@pytest.mark.parametrize("module", ["os", "subprocess", "socket"])
async def test_a_forbidden_import_is_refused_and_nothing_of_it_runs(
    run_script: RunScript, module: str
) -> None:
    outcome = await run_script(f"print('before')\nimport {module}\nprint('after')\n")
    result = interpret_script(outcome, 30, 512)
    assert result.outcome == "fail" and result.error_kind == "script_failed"
    assert result.reason is not None
    assert result.reason.startswith(
        "The script raised ImportError: The module '" + module + "' is not available in a Code node"
    )
    assert result.reason.endswith("(line 2)")
    assert "before" in result.output and "after" not in result.output


async def test_a_script_that_reads_the_database_or_a_foreign_file_is_refused_and_so_is_the_back_door(
    run_script: RunScript,
) -> None:
    for code, message in (
        (
            "open('/data/openartifact.db', 'rb').read()",
            "may only use files in its working directory",
        ),
        ("open('/etc/passwd').read()", "may only use files in its working directory"),
        ("open('/proc/1/environ', 'rb').read()", "may only use files in its working directory"),
        (
            "real = __import__.__globals__['__builtins__']\nreal.open('/etc/passwd').read()",
            "may only use files in its working directory",
        ),
        (
            "real = __import__.__globals__['__builtins__']\nreal.__import__('os').listdir('/data')",
            "may only list its working directory",
        ),
    ):
        result = interpret_script(await run_script(code), 30, 512)
        assert result.outcome == "fail", code
        assert (
            result.reason is not None
            and "PermissionError" in result.reason
            and message in result.reason
        ), (code, result.reason)


async def test_a_script_cannot_start_a_program_or_open_a_connection_even_by_the_back_door(
    run_script: RunScript,
) -> None:
    back = "real = __import__.__globals__['__builtins__']\nos = real.__import__('os')\n"
    for code, message in (
        (back + "os.system('id')", "os.system is not available"),
        (back + "os.fork()", "os.fork is not available"),
        (back + "real.__import__('subprocess').run(['id'])", "is not available in a Code node"),
        (
            back + "real.__import__('socket').create_connection(('1.1.1.1', 53), 2)",
            "is not available in a Code node",
        ),
        (
            back + "real.__import__('importlib').import_module('ctypes')",
            "is not available in a Code node",
        ),
    ):
        result = interpret_script(await run_script(code), 30, 512)
        assert result.outcome == "fail", code
        assert result.reason is not None and message in result.reason, (code, result.reason)


async def test_a_script_writes_in_its_working_directory_only(run_script: RunScript) -> None:
    code = (
        "open('scratch.txt', 'w').write('x')\n"
        "result = {'output': open('scratch.txt').read()}\n"
        "open('/job/leak.txt', 'w')\n"
    )
    result = interpret_script(await run_script(code), 30, 512)
    assert result.outcome == "fail" and result.reason is not None
    assert (
        "PermissionError: A Code node's script may only use files in its working directory (line 3)"
        in result.reason
    )
    assert (await run_script("open('/tmp/x', 'w')")).exit_code == 1
    assert (await run_script("open('../x', 'w')")).exit_code == 1


async def test_the_time_limit_ends_the_script_and_the_container_goes_with_it(
    run_script: RunScript, docker: DockerClient, scope: str
) -> None:
    started = time.monotonic()
    outcome = await run_script(
        "import time\nprint('start', flush=True)\nwhile True:\n    time.sleep(0.05)\n", timeout=3
    )
    assert time.monotonic() - started < 30
    assert outcome.timed_out is True
    result = interpret_script(outcome, 3, 512)
    assert (result.outcome, result.error_kind, result.reason) == (
        "fail",
        "timeout",
        "Timeout after 3 s",
    )
    assert "start" in result.output
    assert await _containers(docker, scope) == [], (
        "the job's container and every process in it are gone"
    )


async def test_a_script_that_never_sleeps_is_ended_too(run_script: RunScript) -> None:
    outcome = await run_script("while True:\n    pass\n", timeout=2)
    assert outcome.timed_out is True


async def test_the_output_limit_cuts_what_the_script_prints_and_says_so(
    run_script: RunScript,
) -> None:
    outcome = await run_script(
        "print('x' * 1_000_000)\nresult = {'data': {'ok': True}}", output_limit_bytes=2048
    )
    assert outcome.stdout.cut is True and len(outcome.stdout.head) == 2048
    result = interpret_script(outcome, 30, 512)
    assert (
        result.outcome == "pass"
    )  # the result came by its own channel, not through the cut stream
    assert result.output.startswith("xxxx") and result.output.endswith("[output truncated]")
    assert result.data is not None and result.data["ok"] is True


async def test_the_memory_limit_ends_the_script_and_says_so(run_script: RunScript) -> None:
    outcome = await run_script(
        "x = bytearray(400 * 1024 * 1024)\nfor i in range(0, len(x), 4096):\n    x[i] = 1\nprint('allocated')\n",
        operator=OperatorLimits(memory_mb=128),
    )
    assert "allocated" not in outcome.stdout.head and outcome.exit_code != 0
    assert outcome.out_of_memory or "MemoryError" in outcome.stdout.head
    result = interpret_script(outcome, 30, 128)
    assert result.outcome == "fail" and result.reason is not None
    assert "Memory limit of 128 MiB exceeded" in result.reason or "MemoryError" in result.reason


async def test_the_memory_limit_is_said_when_dockers_flag_has_not_come(
    run_script: RunScript, no_oom_flag: None
) -> None:
    """The entry counts the kills of the OOM killer in the job's cgroup before the container ends, so the reason does not wait for Docker."""
    outcome = await run_script(
        "x = bytearray(400 * 1024 * 1024)\nfor i in range(0, len(x), 4096):\n    x[i] = 1\nprint('allocated')\n",
        operator=OperatorLimits(memory_mb=128),
    )
    assert "allocated" not in outcome.stdout.head and outcome.exit_code != 0
    assert outcome.out_of_memory or "MemoryError" in outcome.stdout.head
    reason = interpret_script(outcome, 30, 128).reason or ""
    assert "Memory limit of 128 MiB exceeded" in reason or "MemoryError" in reason


async def test_five_megabytes_of_files_come_through_the_channel_and_a_sixth_is_refused(
    run_script: RunScript,
) -> None:
    five = "result = {'files': [{'path': f'part{n}.txt', 'content': 'ä' * (512 * 1024)} for n in range(5)]}\n"
    result = interpret_script(await run_script(five), 30, 512)
    assert result.outcome == "pass", result.reason
    assert [f.path for f in result.files] == [f"part{n}.txt" for n in range(5)]
    assert all(len(f.content) == 512 * 1024 for f in result.files)
    six = "result = {'files': [{'path': f'p{n}.txt', 'content': 'x' * (1024 * 1024)} for n in range(6)]}\n"
    refused = interpret_script(await run_script(six), 30, 512)
    assert refused.outcome == "fail" and refused.error_kind == "result_invalid"
    assert refused.reason is not None and "together are more than the 5 MiB" in refused.reason
    assert refused.files == []


async def test_a_result_beyond_the_channel_is_an_error_never_half_of_a_result(
    run_script: RunScript,
) -> None:
    outcome = await run_script("result = {'output': 'x' * (17 * 1024 * 1024)}\n")
    result = interpret_script(outcome, 30, 512)
    assert result.outcome == "fail"
    assert result.reason is not None and "larger than 16 MiB" in result.reason
    assert result.files == []


async def test_a_path_that_leaves_the_work_folder_is_refused_by_the_application(
    run_script: RunScript,
) -> None:
    result = interpret_script(
        await run_script("result = {'files': [{'path': '../../etc/cron.d/x', 'content': 'x'}]}"),
        30,
        512,
    )
    assert result.outcome == "fail" and result.error_kind == "result_invalid"
    assert result.reason is not None and "has an empty, '.' or '..' part" in result.reason


async def test_an_exception_in_the_script_shows_its_lines_and_nothing_of_the_application(
    run_script: RunScript,
) -> None:
    outcome = await run_script("def f(d):\n    return d['missing']\nresult = f({})\n")
    result = interpret_script(outcome, 30, 512)
    assert result.outcome == "fail" and result.error_kind == "script_failed"
    assert result.reason == "The script raised KeyError: 'missing' (line 2)"
    shown = outcome.stdout.head + outcome.stderr.head
    for leak in ("script_host", "job_entry", "/usr/local/lib", "site-packages", "openartifact"):
        assert leak not in shown, leak
    assert "line 2, in f: return d['missing']" in shown


async def test_the_process_limit_of_a_script_job_is_a_few(run_script: RunScript) -> None:
    """No shell and no way to start a program, so a job gets at most 16 processes and threads (a fork would be refused anyway)."""
    code = "real = __import__.__globals__['__builtins__']\nreal.__import__('os').fork()\n"
    result = interpret_script(
        await run_script(code, operator=OperatorLimits(processes=500)), 30, 512
    )
    assert result.outcome == "fail" and "os.fork is not available" in (result.reason or "")


async def test_the_runner_refuses_a_script_job_that_asks_for_a_network_a_secret_or_a_workspace(
    runner: Runner, docker: DockerClient, scope: str
) -> None:
    """A request the application's policy would never make, sent to the real runner: it refuses before any container exists."""
    base: dict[str, Any] = {
        "version": 1,
        "job_id": uuid.uuid4().hex,
        "language": "python",
        "code": "result = {}",
        "kind": "script",
        "limits": PROBE_LIMITS.model_dump(),
    }
    for extra, expected in (
        ({"network": True}, "A script job gets no network access"),
        ({"env": {"API_KEY": "v"}}, "A script job gets no secrets or environment variables"),
    ):
        reader, writer = await asyncio.open_unix_connection(str(runner.settings.socket))
        try:
            writer.write(
                JobRequest.model_validate({**base, **extra}).model_dump_json().encode() + b"\n"
            )
            await writer.drain()
            answer = JobOutcome.model_validate_json(await reader.readline())
        finally:
            writer.close()
        assert answer.error_kind == "permission_denied"
        assert (answer.error or "").startswith(expected + ":")
        assert await _containers(docker, scope) == []


async def test_a_workspace_request_for_a_script_job_is_not_even_a_request(runner: Runner) -> None:
    raw = {
        "version": 1,
        "job_id": uuid.uuid4().hex,
        "language": "python",
        "code": "x",
        "kind": "script",
        "limits": PROBE_LIMITS.model_dump(),
        "workspace": {"name": "repo", "access": "read"},
    }
    reader, writer = await asyncio.open_unix_connection(str(runner.settings.socket))
    try:
        writer.write(json.dumps(raw).encode() + b"\n")
        await writer.drain()
        answer = JobOutcome.model_validate_json(await reader.readline())
    finally:
        writer.close()
    assert answer.error_kind == "invalid_input"
    assert answer.error == "The request is not a job this runner understands"


# ── input files (ADR-119): placed by the entry in the real container, read only for the script ───────────────


async def test_a_script_opens_its_input_files_in_the_container_and_hands_their_text_back(
    run_script: RunScript,
) -> None:
    code = (
        "text = open('in/reports/q1.md', encoding='utf-8').read() + '|' + open('in/plain.txt').read()\n"
        "result = {'output': text, 'files': [{'path': 'copy.md', 'content': text}]}\n"
    )
    outcome = await run_script(code, input_files=[("reports/q1.md", "Q1 ä"), ("plain.txt", "P")])
    result = interpret_script(outcome, 30, 256)
    assert (result.outcome, result.reason) == ("pass", None)
    assert result.output == "Q1 ä|P" and [f.path for f in result.files] == ["copy.md"]


@pytest.mark.parametrize(
    "line",
    [
        "open('in/hello.txt', 'w')",
        "open('in/hello.txt', 'a')",
        "open('in/new.txt', 'w')",
        "open('in/sub/new.txt', 'w')",
    ],
)
async def test_a_script_cannot_write_to_its_input_files_or_into_their_folder_in_the_container(
    run_script: RunScript, line: str
) -> None:
    outcome = await run_script(line, input_files=[("hello.txt", "kept")])
    result = interpret_script(outcome, 30, 256)
    assert result.outcome == "fail" and result.error_kind == "script_failed"
    assert "PermissionError" in str(result.reason) and "read only" in str(result.reason)


async def test_without_input_files_there_is_no_in_folder_and_the_working_directory_is_as_before(
    run_script: RunScript,
) -> None:
    code = "open('in.txt', 'w').write('x')\nresult = {'output': open('in.txt').read()}\n"
    result = interpret_script(await run_script(code), 30, 256)
    assert (result.outcome, result.output) == ("pass", "x")


async def test_input_files_that_break_the_rules_never_reach_the_runner(
    run_script: RunScript,
) -> None:
    outcome = await run_script("result = {}", input_files=[("../x", "a")])
    assert outcome.error_kind == "invalid_input" and "out of range" in str(outcome.error)
    too_much = await run_script("result = {}", input_files=[("a", "x" * (2 * 1024 * 1024 + 1))])
    assert too_much.error_kind == "invalid_input"


async def test_the_entry_places_the_files_with_the_modes_the_container_keeps(probe: Probe) -> None:
    code = r"""
import json, os, stat
from openartifact.runtime import job_entry
os.makedirs('/job/work')
job_entry.place_input_files([{'path': 'a.txt', 'content': 'A'}, {'path': 'd/b.txt', 'content': 'B'}])
out = {'uid': os.getuid(), 'modes': {p: oct(stat.S_IMODE(os.stat(p).st_mode)) for p in
       ('/job/work/in', '/job/work/in/d', '/job/work/in/a.txt', '/job/work/in/d/b.txt')}}
for name, path, mode in (('overwrite', '/job/work/in/a.txt', 'w'), ('append', '/job/work/in/d/b.txt', 'a'), ('create', '/job/work/in/new', 'w'), ('create_deep', '/job/work/in/d/new', 'w')):
    try:
        open(path, mode).write('x'); out[name] = 'written'
    except OSError as e:
        out[name] = type(e).__name__
print(json.dumps(out))
"""
    found = await probe(code)
    assert found["modes"] == {
        "/job/work/in": "0o500",
        "/job/work/in/d": "0o500",
        "/job/work/in/a.txt": "0o400",
        "/job/work/in/d/b.txt": "0o400",
    }
    assert found["uid"] != 0
    assert [found[k] for k in ("overwrite", "append", "create", "create_deep")] == [
        "PermissionError"
    ] * 4
