"""The boundaries of an external agent's job (ADR-116), against real containers.

Four properties are tested one by one, because a test for one proves nothing about another: a job writes its own workspace and
nothing else (this file's first tests), the tools are read-only, two jobs on the agents network do not reach each other, and the key
is nowhere but in the CLI's environment. NOT tested, because it is not achieved (ADR-116 section 4): that a job cannot reach the
Docker host's services or the internet.

The ping at the end is the whole path with the real Claude Code, installed by a real install job (signature and SHA256 checked
against downloads.claude.ai) and talking to a stand-in of the model server in a container of the test.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from pathlib import Path
from typing import Any

import pytest

from openartifact.agents.external import job_script
from openartifact.agents.external.adapter import (
    RELAY_PORT,
    AgentTask,
    job_config,
    job_program,
    relay_order,
)
from openartifact.agents.external.claude_code import ClaudeCodeAdapter
from openartifact.agents.external.service import ExternalAgents
from openartifact.runtime.base import Job
from openartifact.runtime.docker_api import DockerClient
from openartifact.runtime.policy import OperatorLimits, policy_for
from openartifact.runtime.protocol import JobOutcome
from openartifact.runtime.runner import LABEL_SCOPE, Runner, RunnerSettings
from openartifact.runtime.sandbox import SandboxRuntime
from tests.sandbox.conftest import AGENT_IMAGE, DOCKER_SOCKET, IMAGE, PREFIX

VERSION = "2.1.326"
KEY = "sk-ant-api03-FAKEKEYFORTHEMOCKSERVER0123456789"
OPEN = OperatorLimits(external_network_allowed=True)
ICC_OPTION = "com.docker.network.bridge.enable_icc"


# ── what the tests set up in Docker: a tools volume, two networks, a stand-in of the model server ──


class Environment:
    def __init__(self) -> None:
        self.tag = f"{PREFIX}-{uuid.uuid4().hex[:8]}"
        self.volume = f"{self.tag}-tools"
        self.separate_network = f"{self.tag}-agents"  # enable_icc false: the network of compose
        self.open_network = (
            f"{self.tag}-open"  # an ordinary bridge: the stand-in of the model server is in it
        )
        self.mock = f"{self.tag}-model"
        self.mock_address = ""
        self.scope = f"{self.tag}-scope"
        self.docker = DockerClient(DOCKER_SOCKET)


async def _create_environment(env: Environment) -> None:
    docker = env.docker
    await docker.call("POST", "/volumes/create", body={"Name": env.volume}, expect=(201,))
    # what the compose service agent-image does: mount the volume once, so that it takes the mode (1777) of /tools in the image
    helper = await docker.create(
        {
            "Image": AGENT_IMAGE,
            "Entrypoint": ["true"],
            "HostConfig": {"Binds": [f"{env.volume}:/tools"], "NetworkMode": "none"},
        }
    )
    try:
        await docker.start(helper)
        await docker.wait(helper)
    finally:
        await docker.remove(helper)
    await docker.call(
        "POST",
        "/networks/create",
        body={"Name": env.separate_network, "Driver": "bridge", "Options": {ICC_OPTION: "false"}},
        expect=(201,),
    )
    await docker.call(
        "POST",
        "/networks/create",
        body={"Name": env.open_network, "Driver": "bridge"},
        expect=(201,),
    )
    source = (Path(__file__).parent / "model_mock.py").read_text()
    created = await docker.call(
        "POST", "/containers/create", query={"name": env.mock},
        body={"Image": AGENT_IMAGE, "Cmd": ["python", "-I", "-c", source], "User": "65534:65534",
              "HostConfig": {"NetworkMode": env.open_network, "ReadonlyRootfs": True, "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges:true"]}},
        expect=(201,),
    )  # fmt: skip
    await docker.start(created["Id"])
    env.mock_address = (await docker.inspect(created["Id"]))["NetworkSettings"]["Networks"][
        env.open_network
    ]["IPAddress"]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:  # wait for the stand-in to listen
        with contextlib.suppress(OSError):
            socket.create_connection((env.mock_address, 8080), timeout=1).close()
            return
        await asyncio.sleep(0.2)
    raise AssertionError("the stand-in of the model server did not start")


async def _remove_environment(env: Environment) -> None:
    docker = env.docker
    with contextlib.suppress(Exception):
        await docker.call(
            "DELETE", f"/containers/{env.mock}", query={"force": "1", "v": "1"}, expect=(204, 404)
        )
    for network in (env.separate_network, env.open_network):
        with contextlib.suppress(Exception):
            await docker.call("DELETE", f"/networks/{network}", expect=(204, 404))
    with contextlib.suppress(Exception):
        await docker.call("DELETE", f"/volumes/{env.volume}", expect=(204, 404))


async def _install(env: Environment) -> None:
    """A real install job: the agent image, the tools volume read-write, the open network (the download needs the internet)."""
    socket_dir = Path(f"/tmp/{env.tag}")
    socket_dir.mkdir(exist_ok=True)
    settings = RunnerSettings(
        socket=socket_dir / "r.sock",
        docker_socket=DOCKER_SOCKET,
        image=IMAGE,
        scope=env.scope,
        agent_image=AGENT_IMAGE,
        tools_volume=env.volume,
        agent_network=env.open_network,
    )
    runner = Runner(settings)
    await runner.start()
    try:
        report = await ExternalAgents(SandboxRuntime(settings.socket), OPEN).install(
            "claude-code", VERSION
        )
    finally:
        await runner.stop()
        for leftover in socket_dir.iterdir():
            leftover.unlink()
        socket_dir.rmdir()
    assert report.ok, report.error
    assert (report.active, report.previous) == (VERSION, None)


@pytest.fixture(scope="module")
def tools() -> Generator[Environment, None, None]:
    env = Environment()
    try:
        asyncio.run(_create_environment(env))
        asyncio.run(_install(env))
        yield env
    finally:
        asyncio.run(_remove_environment(env))


@pytest.fixture
async def agent_runner(tools: Environment, make_runner: Callable[..., Awaitable[Runner]]) -> Runner:
    return await make_runner(
        agent_image=AGENT_IMAGE, tools_volume=tools.volume, agent_network=tools.open_network
    )


async def _run(
    runner: Runner,
    code: str,
    *,
    kind: str = "external_agent",
    network: bool = False,
    timeout: int = 60,
    env: dict[str, str] | None = None,
    context: str | None = None,
    relay: bool = False,
) -> JobOutcome:
    config: dict[str, Any] = {"timeout_seconds": timeout, "network": network}
    if relay:
        config["relay"] = True
    policy = policy_for(kind, config, OPEN)
    return await SandboxRuntime(runner.settings.socket).run(
        Job(policy, code, context, env or {}, "test")
    )


def _report(outcome: JobOutcome) -> Any:
    assert outcome.error is None, outcome.error
    assert outcome.exit_code == 0, (outcome.exit_code, outcome.stderr.head)
    return json.loads(outcome.stdout.head.strip().splitlines()[-1])


# ── the workspace ────────────────────────────────────────────────────

WORKSPACE_PROBE = """
import json, os, stat
print(json.dumps({"uid": os.getuid(), "mode": oct(stat.S_IMODE(os.stat("/workspace").st_mode)), "before": sorted(os.listdir("/workspace")),
                  "home": os.environ["HOME"], "cwd": os.getcwd()}))
open("/workspace/mine.txt", "w").write("written by the job")
os.makedirs("/workspace/repo/.git")
open("/tmp/ok", "w").write("tmp is writable")
"""


async def test_an_agent_job_writes_its_own_workspace_as_a_random_user_and_the_next_job_finds_it_empty(
    agent_runner: Runner, docker: DockerClient
) -> None:
    first = _report(await _run(agent_runner, WORKSPACE_PROBE, timeout=30))
    assert (
        200_000 <= first["uid"] <= 299_999
    )  # not the owner of the image's /workspace, yet it can write there (mode 1777)
    assert first["mode"] == "0o1777" and first["before"] == [] and first["home"] == "/job"
    second = _report(await _run(agent_runner, WORKSPACE_PROBE, timeout=30))
    assert second["before"] == []  # a volume of its own: nothing of the first job is there


async def test_the_workspace_volume_goes_with_the_container(
    agent_runner: Runner, docker: DockerClient, scope: str
) -> None:
    code = "import time; open('/workspace/x', 'w').write('x'); time.sleep(30)"
    task = asyncio.create_task(_run(agent_runner, code, timeout=60))
    volume = ""
    for _ in range(100):
        found = await docker.list_labelled(f"{LABEL_SCOPE}={scope}")
        if found:
            mounts = (await docker.inspect(found[0]["Id"]))["Mounts"]
            volume = next((m["Name"] for m in mounts if m["Destination"] == "/workspace"), "")
            if volume:
                break
        await asyncio.sleep(0.1)
    assert volume, "the job had no volume at /workspace"
    assert await docker.call("GET", f"/volumes/{volume}", expect=(200,))  # there while the job runs
    task.cancel()  # the application goes away: the runner removes the container as soon as it sees the end of the connection
    with contextlib.suppress(asyncio.CancelledError):
        await task
    for _ in range(100):
        if not await docker.list_labelled(f"{LABEL_SCOPE}={scope}"):
            break
        await asyncio.sleep(0.2)
    assert await docker.list_labelled(f"{LABEL_SCOPE}={scope}") == []
    assert (
        await docker.call("GET", f"/volumes/{volume}", expect=(404,)) is not None
    )  # the volume went with it (docker rm -v)


async def test_a_host_directory_is_not_the_workspace_of_an_agent_job(agent_runner: Runner) -> None:
    probe = "import json,os; print(json.dumps(sorted(os.listdir('/workspace'))))"
    assert _report(await _run(agent_runner, probe)) == []


# ── the tools ────────────────────────────────────────────────────────

TOOLS_PROBE = """
import json, os
out = {"version_dirs": sorted(os.listdir("/tools/claude-code/versions")), "current": os.readlink("/tools/claude-code/current"), "uid": os.getuid()}
try:
    open("/tools/x", "w").close()
    out["create"] = "written"
except OSError as error:
    out["create"] = type(error).__name__ + ":" + str(error.errno)
for name in ("/tools/claude-code/current/claude", "/tools/claude-code/status.json"):
    try:
        open(name, "a").close()
        out[name] = "written"
    except OSError as error:
        out[name] = type(error).__name__
out["mount"] = [line.split()[5] for line in open("/proc/self/mountinfo") if line.split()[4] == "/tools"]
print(json.dumps(out))
"""


async def test_the_tools_are_read_only_in_an_agent_job_and_the_installed_cli_is_there(
    agent_runner: Runner,
) -> None:
    seen = _report(await _run(agent_runner, TOOLS_PROBE))
    assert seen["version_dirs"] == [VERSION] and seen["current"] == f"versions/{VERSION}"
    assert (
        seen["create"] == "OSError:30"
    )  # EROFS: a new file in a directory of mode 1777, which only a read-only mount refuses
    assert len(seen["mount"]) == 1 and "ro" in seen["mount"][0].split(",")
    for name in ("/tools/claude-code/current/claude", "/tools/claude-code/status.json"):
        assert seen[name] != "written", name


async def test_the_installed_cli_runs_from_the_read_only_volume_and_says_its_version(
    agent_runner: Runner, tools: Environment
) -> None:
    found = await ExternalAgents(SandboxRuntime(agent_runner.settings.socket), OPEN).tools()
    assert found.error is None and found.mounted is True
    cli = found.clis["claude-code"]
    assert (cli.active, cli.previous, cli.versions) == (VERSION, None, (VERSION,))
    assert cli.binary_version is not None and cli.binary_version.startswith(VERSION)


async def test_the_install_job_is_the_only_one_that_writes_the_tools_and_installing_again_changes_nothing(
    agent_runner: Runner,
) -> None:
    again = await ExternalAgents(SandboxRuntime(agent_runner.settings.socket), OPEN).install(
        "claude-code", VERSION
    )
    assert again.ok and (again.active, again.versions) == (VERSION, (VERSION,))


async def test_an_install_job_refuses_orders_other_than_its_own_and_runs_no_code_of_the_request(
    agent_runner: Runner,
) -> None:
    outcome = await _run(
        agent_runner,
        "import os; open('/tools/pwned', 'w').write('x')",
        kind="external_install",
        network=True,
        env={
            "INSTALL_CLI": "claude-code",
            "INSTALL_VERSION": "stable",
            "INSTALL_ACTION": "install",
        },
    )
    assert outcome.error_kind == "invalid_input"
    listed = _report(
        await _run(agent_runner, "import json,os; print(json.dumps(sorted(os.listdir('/tools'))))")
    )
    assert listed == ["claude-code"]


async def test_the_helper_and_the_tools_of_the_agent_image_are_where_the_job_script_expects_them(
    agent_runner: Runner,
) -> None:
    code = """
import json, subprocess
def run(*args, **env):
    done = subprocess.run(args, capture_output=True, text=True, env={"PATH": "/usr/local/bin:/usr/bin:/bin", **env})
    return [done.returncode, done.stdout.strip()[:80]]
print(json.dumps({"askpass_user": run("/usr/local/bin/oa-git-askpass", "Username for 'https://x'"),
                  "askpass_token": run("/usr/local/bin/oa-git-askpass", "Password for 'https://x'", GIT_TOKEN="tok123"),
                  "git": run("git", "--version"), "gpgv": run("gpgv", "--version"), "node": run("sh", "-c", "command -v node || echo none")}))
"""
    seen = _report(await _run(agent_runner, code))
    assert seen["askpass_user"] == [0, "x-access-token"] and seen["askpass_token"] == [0, "tok123"]
    assert seen["git"][0] == 0 and seen["gpgv"][0] == 0 and seen["node"][1] == "none"


# ── the time limit ───────────────────────────────────────────────────


async def test_an_agent_job_ends_at_its_hard_time_limit_and_leaves_no_container(
    agent_runner: Runner, docker: DockerClient, scope: str
) -> None:
    started = time.monotonic()
    outcome = await _run(agent_runner, "import time; time.sleep(120)", timeout=3)
    assert outcome.timed_out is True and time.monotonic() - started < 30
    assert await docker.list_labelled(f"{LABEL_SCOPE}={scope}") == []


async def test_an_agent_job_cannot_make_the_runner_wait_longer_than_the_agent_ceiling(
    tools: Environment, make_runner: Callable[..., Awaitable[Runner]]
) -> None:
    short = await make_runner(
        agent_image=AGENT_IMAGE,
        tools_volume=tools.volume,
        agent_network=tools.open_network,
        agent_timeout_max_seconds=2,
    )
    started = time.monotonic()
    outcome = await _run(short, "import time; time.sleep(60)", timeout=3000)
    assert outcome.timed_out is True and time.monotonic() - started < 20


# ── the secrets in the process ───────────────────────────────────────

DUMPABLE_PROBE = """
import ctypes, json, os, subprocess
os.environ.pop("AGENT_PROBE", None)
before = subprocess.run(["sh", "-c", "cat /proc/$PPID/environ | tr '\\\\0' '\\\\n' | grep -c AGENT_PROBE"], capture_output=True, text=True)
libc = ctypes.CDLL(None, use_errno=True)
assert libc.prctl(4, 0, 0, 0, 0) == 0
after = subprocess.run(["sh", "-c", "cat /proc/$PPID/environ 2>/dev/null | tr '\\\\0' '\\\\n' | grep -c AGENT_PROBE; echo rc=$?"], capture_output=True, text=True)
print(json.dumps({"before": before.stdout.strip(), "after": after.stdout.strip()}))
"""


async def test_a_job_that_makes_itself_non_dumpable_hides_its_environment_from_its_children_in_the_hardened_container(
    agent_runner: Runner,
) -> None:
    seen = _report(await _run(agent_runner, DUMPABLE_PROBE, env={"AGENT_PROBE": "secret-value"}))
    assert (
        seen["before"] == "1"
    )  # the children of a plain job can read the secret in the parent's environment
    assert seen["after"].splitlines()[0] == "0"  # and after PR_SET_DUMPABLE=0 they cannot


# ── two agent jobs ───────────────────────────────────────────────────

LISTENER = """
import json, socket, time
server = socket.socket(); server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("0.0.0.0", 9000)); server.listen(4); server.settimeout(12)
got = []
end = time.monotonic() + 12
while time.monotonic() < end:
    try:
        client, peer = server.accept()
        got.append(peer[0]); client.close()
    except OSError:
        break
print(json.dumps({"connections": got}))
"""

CONNECTOR = """
import json, socket
try:
    socket.create_connection(("{address}", 9000), timeout=4).close(); result = "connected"
except OSError as error:
    result = type(error).__name__
print(json.dumps({{"result": result}}))
"""


async def _two_jobs(
    make_runner: Callable[..., Awaitable[Runner]],
    docker: DockerClient,
    scope: str,
    tools: Environment,
    network: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A job that listens, and a second one that connects to it by its address. Both are agent jobs on ``network``."""
    runner = await make_runner(
        agent_image=AGENT_IMAGE, tools_volume=tools.volume, agent_network=network
    )
    listener = asyncio.create_task(_run(runner, LISTENER, network=True, timeout=40))
    address = ""
    for _ in range(100):
        for found in await docker.list_labelled(f"{LABEL_SCOPE}={scope}"):
            networks = (await docker.inspect(found["Id"]))["NetworkSettings"]["Networks"]
            address = networks.get(network, {}).get("IPAddress", "")
        if address:
            break
        await asyncio.sleep(0.1)
    assert address, "the listening job has no address on the network"
    await asyncio.sleep(2)  # it is listening
    connector = _report(
        await _run(runner, CONNECTOR.format(address=address), network=True, timeout=30)
    )
    return connector, _report(await listener)


async def test_two_agent_jobs_on_the_agents_network_do_not_reach_each_other(
    tools: Environment,
    make_runner: Callable[..., Awaitable[Runner]],
    docker: DockerClient,
    scope: str,
) -> None:
    connector, listener = await _two_jobs(make_runner, docker, scope, tools, tools.separate_network)
    assert connector["result"] in (
        "TimeoutError",
        "ConnectionRefusedError",
        "OSError",
        "BlockingIOError",
    ), connector
    assert connector["result"] != "connected" and listener["connections"] == []


async def test_the_same_two_jobs_on_an_ordinary_network_do_reach_each_other_so_the_test_above_proves_the_option(
    tools: Environment,
    make_runner: Callable[..., Awaitable[Runner]],
    docker: DockerClient,
    scope: str,
) -> None:
    connector, listener = await _two_jobs(make_runner, docker, scope, tools, tools.open_network)
    assert connector["result"] == "connected" and len(listener["connections"]) == 1


async def test_a_job_that_does_not_ask_for_network_has_none_even_though_the_runner_offers_one(
    agent_runner: Runner,
) -> None:
    code = "import json, socket; print(json.dumps(sorted(n for _, n in socket.if_nameindex())))"
    assert _report(await _run(agent_runner, code, network=False)) == ["lo"]
    assert "eth0" in _report(await _run(agent_runner, code, network=True))


# ── the whole path: the real CLI, the stand-in of the model server ───────────────────────────────


async def _watch_the_container(docker: DockerClient, scope: str, seen: list[str]) -> None:
    """While a job runs: what Docker knows of its container (its environment, its command) is recorded."""
    while True:
        for found in await docker.list_labelled(f"{LABEL_SCOPE}={scope}"):
            with contextlib.suppress(Exception):
                seen.append(json.dumps(await docker.inspect(found["Id"])))
        await asyncio.sleep(0.05)


async def test_the_real_cli_answers_pong_through_the_runner_and_the_key_is_nowhere_but_in_the_cli(
    agent_runner: Runner, tools: Environment, docker: DockerClient, scope: str
) -> None:
    adapter = ClaudeCodeAdapter()
    task = AgentTask(
        "Reply with the single word pong",
        base_url=f"http://{tools.mock}:8080",
        model="claude-sonnet-4-5",
        max_turns=3,
        timeout_seconds=120,
    )
    spec = adapter.build(task, model_key=KEY)
    policy = policy_for("external_agent", spec.config, OPEN)
    inspected: list[str] = []
    watcher = asyncio.create_task(_watch_the_container(docker, scope, inspected))
    try:
        raw = await SandboxRuntime(agent_runner.settings.socket).run(
            Job(policy, spec.code, spec.context_json, dict(spec.env), "ping")
        )
    finally:
        watcher.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watcher
    result = adapter.parse(raw)
    assert result.error is None, (result.error, raw.stderr.head[-500:], raw.stdout.head[-500:])
    assert result.is_error is False and "pong" in result.text.lower()
    assert result.cli_version == VERSION  # the version of the CLI is in the result of every run
    assert result.model == "claude-sonnet-4-5" and result.num_turns == 1
    # the key reached the model server (so the CLI had it) ...
    seen = await asyncio.to_thread(lambda: json.loads(_http_get(tools.mock_address, "/__seen")))
    assert any(request["x-api-key"] == KEY for request in seen), seen
    # ... and is in no output of the job, no argument, and nothing Docker knows of the container
    for text in (raw.stdout.head, raw.stdout.tail, raw.stderr.head, raw.stderr.tail):
        assert KEY not in text
    assert inspected, "the container was never seen"
    assert all(KEY not in each for each in inspected)
    assert all(
        '"LogConfig": {"Type": "none"'
        in each.replace('"LogConfig":{"Type":"none"', '"LogConfig": {"Type": "none"')
        for each in inspected
    )


def _http_get(address: str, path: str) -> str:
    import urllib.request

    with urllib.request.urlopen(f"http://{address}:8080{path}", timeout=5) as response:
        return str(response.read().decode())


async def test_the_service_masks_the_key_in_what_it_returns_even_if_the_cli_prints_it(
    agent_runner: Runner, tools: Environment
) -> None:
    """A job that prints its own environment is the worst a CLI could do: the service still masks every form of the key."""

    class Echoing:
        name = "echo"

        def build(self, task: AgentTask, *, model_key: str, git_token: str | None = None) -> Any:
            from openartifact.agents.external.adapter import JobSpec

            return JobSpec(
                {"timeout_seconds": 30, "network": False},
                'import os; print(\'OA-LAST {"type":"result","is_error":false,"result":"\' + os.environ[\'AGENT_MODEL_KEY\'] + \'"}\')',
                "{}",
                {"AGENT_MODEL_KEY": model_key},
            )

        def parse(self, outcome: JobOutcome) -> Any:
            return ClaudeCodeAdapter().parse(outcome)

    result = await ExternalAgents(SandboxRuntime(agent_runner.settings.socket), OPEN).run(
        Echoing(), AgentTask("x"), model_key=KEY
    )
    assert result.is_error is False and KEY not in repr(result) and "***" in result.text


# ── the relay (ADR-184, increment 3): a job reaches a socket in a named volume through a read-only mount ─────────────────────────
#
# What is real: the runner, Docker, the named volumes, the read-only bind, the job script with its bridge, a random user id. What is a stand-in: the relay,
# a small server in a container of the test that makes the socket in the volume (the relay of the application is another increment). The test needs
# no network, no install of a CLI and nothing of the application's own Docker objects: its volumes and its container are named with the test prefix.

RELAY_STANDIN = """
import os, socket, threading, time
path = "/relay/relay.sock"
server = socket.socket(socket.AF_UNIX)
server.bind(path)
os.chmod(path, 0o666)  # what the relay's server does: a job's user id is random
server.listen(16)

def serve(connection):
    with connection:
        while True:
            data = connection.recv(65536)
            if not data:
                return
            if data == b"stream":
                connection.sendall(b"piece one")
                if connection.recv(65536) == b"go":  # the second piece only after the client has the first
                    connection.sendall(b"piece two")
            else:
                connection.sendall(b"relay: " + data)

while True:
    connection, _ = server.accept()
    threading.Thread(target=serve, args=(connection,), daemon=True).start()
"""

#: What the job's CLI does here: look at the mount, and talk to the socket through the bridge on 127.0.0.1 the job script started.
RELAY_PROBE = """
import json, os, socket, stat
out = {"uid": os.getuid()}
info = os.stat("/relay/relay.sock")
out["is_socket"] = stat.S_ISSOCK(info.st_mode)
out["owner"] = info.st_uid
try:
    open("/relay/written", "w").close()
    out["write"] = "written"
except OSError as error:
    out["write"] = error.errno  # 30: the mount is read-only
out["mount"] = [line.split()[5] for line in open("/proc/self/mountinfo") if line.split()[4] == "/relay"]
connection = socket.create_connection(("127.0.0.1", @PORT@), timeout=15)
connection.sendall(b"hello relay")
out["echo"] = connection.recv(65536).decode()
connection.sendall(b"stream")
out["first"] = connection.recv(65536).decode()
connection.sendall(b"go")
out["second"] = connection.recv(65536).decode()
print(json.dumps({"type": "result", "is_error": False, "result": json.dumps(out)}))
""".replace("@PORT@", str(RELAY_PORT))


class RelayVolumes:
    """The Docker objects of one test: the volume the stand-in makes its socket in, one with no socket in it, an empty tools volume, and the stand-in."""

    def __init__(self) -> None:
        self.tag = f"{PREFIX}-{uuid.uuid4().hex[:8]}"
        self.relay = f"{self.tag}-relay"
        self.bare = (
            f"{self.tag}-bare"  # a relay volume nobody makes a socket in: the relay is not running
        )
        self.tools = f"{self.tag}-tools"
        self.standin = f"{self.tag}-relay-standin"


@pytest.fixture
async def relay_volumes(docker: DockerClient) -> AsyncGenerator[RelayVolumes, None]:
    env = RelayVolumes()
    try:
        for name in (env.relay, env.bare, env.tools):
            await docker.call("POST", "/volumes/create", body={"Name": name}, expect=(201,))
        created = await docker.call(
            "POST",
            "/containers/create",
            query={"name": env.standin},
            body={
                "Image": AGENT_IMAGE,
                "Cmd": ["python", "-I", "-c", RELAY_STANDIN],
                # root without any capability: the volume is new, so it is root's; it makes the socket, as the application does in its own
                "User": "0:0",
                "Healthcheck": {
                    "Test": [
                        "CMD",
                        "python",
                        "-I",
                        "-c",
                        "import socket; socket.socket(socket.AF_UNIX).connect('/relay/relay.sock')",
                    ],
                    "Interval": 300_000_000,
                    "Timeout": 5_000_000_000,
                    "Retries": 3,
                },
                "HostConfig": {
                    "NetworkMode": "none",
                    "Binds": [f"{env.relay}:/relay"],
                    "ReadonlyRootfs": True,
                    "CapDrop": ["ALL"],
                    "SecurityOpt": ["no-new-privileges:true"],
                },
            },
            expect=(201,),
        )
        await docker.start(created["Id"])
        for _ in range(100):  # until the stand-in's socket accepts a connection
            state = (await docker.inspect(created["Id"]))["State"]
            if state.get("Health", {}).get("Status") == "healthy":
                break
            assert state.get("Running") is True, f"the stand-in of the relay ended: {state}"
            await asyncio.sleep(0.2)
        else:
            raise AssertionError("the stand-in of the relay did not start listening")
        yield env
    finally:
        with contextlib.suppress(Exception):
            await docker.call(
                "DELETE",
                f"/containers/{env.standin}",
                query={"force": "1", "v": "1"},
                expect=(204, 404),
            )
        for name in (env.relay, env.bare, env.tools):
            with contextlib.suppress(Exception):
                await docker.call("DELETE", f"/volumes/{name}", expect=(204, 404))


async def _job_script_with_a_relay(
    runner: Runner, cli_code: str, volume_has_socket: bool = True
) -> JobOutcome:
    """The job script of the application itself, with an order that has the relay block and a CLI that is a few lines of Python; no git, no network."""
    order = {
        "version": 1,
        "cli": {
            "argv": ["/usr/local/bin/python", "-I", "-c", cli_code],
            "env": {},
            "key_env": "",
            "stdin": "",
            "cwd": "/workspace",
        },
        "git": None,
        "echo_last": {"type": "result", "drop": []},
        "relay": relay_order(),
    }
    # no network at all (the job's network is "none", it has its loopback only): what the bridge needs is the job's own 127.0.0.1
    config = {k: v for k, v in job_config(AgentTask("x", relay=True)).items() if k != "network"}
    assert config == {"timeout_seconds": 900, "relay": True}
    policy = policy_for("external_agent", config, OPEN)
    return await SandboxRuntime(runner.settings.socket).run(
        Job(policy, job_program(), json.dumps(order), {}, "relay-test")
    )


async def test_a_job_reaches_the_socket_in_the_named_volume_through_the_read_only_mount_and_the_bridge(
    relay_volumes: RelayVolumes, make_runner: Callable[..., Awaitable[Runner]]
) -> None:
    runner = await make_runner(
        agent_image=AGENT_IMAGE, tools_volume=relay_volumes.tools, relay_volume=relay_volumes.relay
    )
    outcome = await _job_script_with_a_relay(runner, RELAY_PROBE)
    assert outcome.error is None, outcome.error
    assert outcome.exit_code == 0, (
        outcome.exit_code,
        outcome.stdout.head[-800:],
        outcome.stderr.head[-800:],
    )
    last = next(
        line for line in reversed(outcome.stdout.tail.splitlines()) if line.startswith("OA-LAST ")
    )
    seen = json.loads(json.loads(last[len("OA-LAST ") :])["result"])
    # the socket is there, made by another user (root, in the stand-in's container), in a mount the job cannot write to
    assert seen["is_socket"] is True and seen["owner"] == 0
    assert 200_000 <= seen["uid"] <= 299_999  # a random user id: the socket is for everybody
    assert seen["write"] == 30  # EROFS
    assert len(seen["mount"]) == 1 and "ro" in seen["mount"][0].split(",")
    # the CLI reached it through 127.0.0.1: an answer, and a stream whose second piece waited for the first
    assert seen["echo"] == "relay: hello relay"
    assert (seen["first"], seen["second"]) == ("piece one", "piece two")
    steps = [
        json.loads(line[len("OA-STEP ") :])
        for line in outcome.stdout.head.splitlines()
        if line.startswith("OA-STEP ")
    ]
    relayed = next(step for step in steps if step["step"] == "relay")
    assert (relayed["ok"], relayed["connections"], relayed["failed"]) == (True, 1, 0)


async def test_a_job_that_does_not_ask_for_the_relay_does_not_see_the_volume_though_the_runner_has_it(
    relay_volumes: RelayVolumes, make_runner: Callable[..., Awaitable[Runner]]
) -> None:
    runner = await make_runner(
        agent_image=AGENT_IMAGE, tools_volume=relay_volumes.tools, relay_volume=relay_volumes.relay
    )
    code = "import json, os; print(json.dumps({'relay': os.path.exists('/relay'), 'tools': os.path.isdir('/tools')}))"
    assert _report(await _run(runner, code)) == {"relay": False, "tools": True}
    assert _report(await _run(runner, code, relay=True)) == {"relay": True, "tools": True}


async def test_a_runner_without_the_relay_volume_refuses_a_job_that_asks_and_makes_no_container(
    relay_volumes: RelayVolumes,
    make_runner: Callable[..., Awaitable[Runner]],
    docker: DockerClient,
    scope: str,
) -> None:
    runner = await make_runner(agent_image=AGENT_IMAGE, tools_volume=relay_volumes.tools)
    outcome = await _run(runner, "print(1)", relay=True)
    assert outcome.error_kind == "permission_denied"
    assert outcome.error is not None and "OPENARTIFACT_RUNNER_RELAY_VOLUME" in outcome.error
    assert await docker.list_labelled(f"{LABEL_SCOPE}={scope}") == []


async def test_a_relay_volume_with_no_socket_in_it_ends_the_job_before_the_cli_with_a_sentence(
    relay_volumes: RelayVolumes, make_runner: Callable[..., Awaitable[Runner]]
) -> None:
    runner = await make_runner(
        agent_image=AGENT_IMAGE, tools_volume=relay_volumes.tools, relay_volume=relay_volumes.bare
    )
    outcome = await _job_script_with_a_relay(runner, "open('/workspace/cli-ran', 'w').close()")
    assert outcome.error is None and outcome.exit_code == job_script.EXIT_RELAY, (
        outcome.exit_code,
        outcome.stdout.head[-500:],
    )
    assert (
        "The relay is not reachable: there is no socket at /relay/relay.sock" in outcome.stdout.head
    )
    assert "OA-LAST" not in outcome.stdout.head  # the CLI never ran


@pytest.fixture(autouse=True)
def _runners_are_stopped_and_nothing_is_left(runner: Runner) -> None:
    """The ``runner`` fixture stops every runner a test made and fails the test when a container of its scope is left."""
