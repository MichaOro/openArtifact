"""The egress proxy of agent jobs (compose profile ``egress``, ADR-116), against real containers.

The proxy and the networks come from ``deploy/docker-compose.yml`` itself (a copy of ``deploy/`` started with ``docker compose
--profile egress``), so what is tested is the file as shipped. The jobs are agent jobs of a real runner on the internal network, with the
proxy variables the runner gives them. Three things are tested one by one:

* a target on the list is reached, through the proxy, by a job;
* a target that is not on the list, an address of the Docker host and the internet without the proxy are not;
* the one entry of the list that opens the host (a model server on it) opens that port and no other.

Needs the Docker CLI with the compose plugin besides the daemon and the images of ``conftest.py``; the proxy's image (pinned by digest in
the compose file) is pulled by compose when it is not there. Without them the tests are skipped, or fail with ``OA_REQUIRE_SANDBOX=1``.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import os
import shutil
import socket
import subprocess
import threading
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from openartifact.runtime.docker_api import DockerClient
from openartifact.runtime.runner import Runner
from tests.sandbox.conftest import AGENT_IMAGE, DOCKER_SOCKET, PREFIX
from tests.sandbox.test_agent_jobs import _report, _run

ROOT = Path(__file__).resolve().parents[2]
PROXY_URL = "http://egress-proxy:3128"
HOST_ANSWER = "the service of the host"

pytestmark = pytest.mark.skipif(
    not AGENT_IMAGE, reason="the egress tests need OA_TEST_AGENT_IMAGE (and OA_TEST_SANDBOX_IMAGE)"
)

#: What every probe job has in front of it: the proxy as the runner gave it, and three ways to ask for something.
PRELUDE = r"""
import json, os, socket, urllib.error, urllib.request


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=20) as answer:
            return [answer.status, answer.read(300).decode(errors="replace")]
    except urllib.error.HTTPError as error:
        return [error.code, ""]
    except Exception as error:
        return ["error", type(error).__name__]


def direct(host, port):
    probe = socket.socket()
    probe.settimeout(6)
    try:
        probe.connect((host, port))
        return "connected"
    except OSError as error:
        return f"{type(error).__name__} {error.errno}"
    finally:
        probe.close()


def connect_through_the_proxy(target):
    host, _, port = os.environ["https_proxy"].removeprefix("http://").partition(":")
    probe = socket.create_connection((host, int(port)), timeout=20)
    probe.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
    status = probe.recv(200).decode(errors="replace").splitlines()[0]
    probe.close()
    return status
"""


class HostService:
    """A service on the machine that runs the tests, on every address: what an agent job must not reach but a listed entry may."""

    def __init__(self) -> None:
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                body = HOST_ANSWER.encode()
                self.send_response(200)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("0.0.0.0", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> HostService:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()


class Egress:
    def __init__(self) -> None:
        self.tag = f"{PREFIX}-{uuid.uuid4().hex[:8]}"
        self.network = f"{self.tag}-agents"
        self.target = (
            f"{self.tag}-target"  # a model server's stand-in, outside the internal network
        )
        self.inward = f"{self.tag}-inward"  # on the list without a port, and at a private address
        self.nowhere = f"{self.tag}-nowhere"  # on the list without a port, and not there at all
        self.volume = f"{self.tag}-tools"
        self.scope = f"{self.tag}-scope"
        self.workdir = Path()
        self.docker = DockerClient(DOCKER_SOCKET)
        self.host_port = 0
        self.other_host_port = 0
        self.bridge_gateway = ""
        self.first_address = (
            ""  # where the host would be on an ordinary network: the first address of the subnet
        )
        self.internet = False

    def compose(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "OPENARTIFACT_EGRESS_NETWORK": self.network,
            "OPENARTIFACT_EGRESS_ALLOW_FILE": str(self.workdir / "allow.txt"),
        }
        return subprocess.run(
            [
                "docker",
                "compose",
                "-p",
                self.tag,
                "-f",
                str(self.workdir / "deploy" / "docker-compose.yml"),
                "--profile",
                "egress",
                *args,
            ],
            env=env,
            capture_output=True,
            text=True,
            check=check,
            timeout=240,
        )


def _needs_compose() -> str | None:
    if shutil.which("docker") is None:
        return "the Docker CLI is not installed"
    done = subprocess.run(["docker", "compose", "version"], capture_output=True, check=False)
    return None if done.returncode == 0 else "the Docker compose plugin is not installed"


def _can_reach_github() -> bool:
    try:
        socket.create_connection(("github.com", 443), timeout=5).close()
    except OSError:
        return False
    return True


async def _create(env: Egress) -> None:
    docker = env.docker
    await docker.call("POST", "/volumes/create", body={"Name": env.volume}, expect=(201,))
    bridge = await docker.call("GET", "/networks/bridge", expect=(200,))
    env.bridge_gateway = bridge["IPAM"]["Config"][0]["Gateway"]
    network = await docker.call("GET", f"/networks/{env.network}", expect=(200,))
    env.first_address = str(
        next(ipaddress.ip_network(network["IPAM"]["Config"][0]["Subnet"]).hosts())
    )
    out = f"{env.tag}_egress-out"
    # the stand-in of a model server, on the proxy's way out and never on the internal network; the alias is a second name for it
    source = (Path(__file__).parent / "model_mock.py").read_text()
    made = await docker.call(
        "POST",
        "/containers/create",
        query={"name": env.target},
        body={
            "Image": AGENT_IMAGE,
            "Cmd": ["python", "-I", "-c", source],
            "User": "65534:65534",
            "HostConfig": {
                "NetworkMode": out,
                "ReadonlyRootfs": True,
                "CapDrop": ["ALL"],
                "SecurityOpt": ["no-new-privileges:true"],
                "Memory": 128 * 1024 * 1024,
            },
            "NetworkingConfig": {
                "EndpointsConfig": {out: {"Aliases": [env.inward]}},
            },
        },
        expect=(201,),
    )
    await docker.start(made["Id"])


async def _remove(env: Egress) -> None:
    docker = env.docker
    with contextlib.suppress(Exception):
        await docker.call(
            "DELETE", f"/containers/{env.target}", query={"force": "1", "v": "1"}, expect=(204, 404)
        )
    with contextlib.suppress(Exception):
        await docker.call("DELETE", f"/volumes/{env.volume}", expect=(204, 404))


@pytest.fixture(scope="module")
def egress(tmp_path_factory: pytest.TempPathFactory) -> Generator[Egress, None, None]:
    missing = _needs_compose()
    if missing:
        if os.environ.get("OA_REQUIRE_SANDBOX") == "1":
            pytest.fail(f"{missing} (OA_REQUIRE_SANDBOX=1: the egress tests may not be skipped)")
        pytest.skip(f"the egress tests need Docker with compose: {missing}")
    env = Egress()
    env.workdir = tmp_path_factory.mktemp("egress")
    shutil.copytree(ROOT / "deploy", env.workdir / "deploy", ignore=shutil.ignore_patterns(".env"))
    (env.workdir / "deploy" / ".env").write_text(
        ""
    )  # the compose file reads one; the proxy needs nothing of it
    env.internet = _can_reach_github()
    with HostService() as host, HostService() as other:
        env.host_port, env.other_host_port = host.port, other.port
        (env.workdir / "allow.txt").write_text(
            f"github.com\n{env.target}:8080\nhost.docker.internal:{host.port}\n{env.inward}\n{env.nowhere}\n",
            encoding="utf-8",
        )
        try:
            env.compose("up", "-d", "egress-proxy")
            asyncio.run(_create(env))
            yield env
        finally:
            asyncio.run(_remove(env))  # first: a network with a container in it cannot be removed
            env.compose("down", "-v", "--remove-orphans", check=False)


@pytest.fixture
async def egress_runner(
    egress: Egress, make_runner: Callable[..., Awaitable[Runner]]
) -> AsyncGenerator[Runner, None]:
    runner = await make_runner(
        agent_image=AGENT_IMAGE,
        tools_volume=egress.volume,
        agent_network=egress.network,
        agent_proxy=PROXY_URL,
    )
    yield runner
    await runner.stop()


async def _probe(runner: Runner, body: str) -> Any:
    return _report(await _run(runner, PRELUDE + body, network=True, timeout=120))


# ── what is on the list is reached ───────────────────────────────────


async def test_a_target_on_the_list_is_reached_through_the_proxy(
    egress_runner: Runner, egress: Egress
) -> None:
    report = await _probe(egress_runner, f"print(json.dumps(get('http://{egress.target}:8080/')))")
    assert report[0] == 200, report  # the stand-in answers every GET of the model server


async def test_a_name_on_the_list_is_tunnelled_on_port_443(
    egress_runner: Runner, egress: Egress
) -> None:
    if not egress.internet:
        pytest.skip("github.com:443 cannot be reached from this machine")
    report = await _probe(
        egress_runner, "print(json.dumps(connect_through_the_proxy('github.com:443')))"
    )
    assert " 200 " in report, report


async def test_the_one_entry_for_the_host_opens_that_port_of_the_host(
    egress_runner: Runner, egress: Egress
) -> None:
    report = await _probe(
        egress_runner,
        f"print(json.dumps(get('http://host.docker.internal:{egress.host_port}/')))",
    )
    assert report == [200, HOST_ANSWER]


# ── what is not on the list is not ───────────────────────────────────


async def test_a_target_that_is_not_on_the_list_is_refused_by_the_proxy(
    egress_runner: Runner, egress: Egress
) -> None:
    report = await _probe(
        egress_runner,
        f"""print(json.dumps({{
    "unlisted name": connect_through_the_proxy("example.com:443"),
    "listed name, another port": connect_through_the_proxy("github.com:22"),
    "listed target, another port": get("http://{egress.target}:9090/")[0],
    "listed host service, another port": get("http://host.docker.internal:{egress.other_host_port}/")[0],
}}))""",
    )
    assert report["unlisted name"].split()[1] == "403", report
    assert report["listed name, another port"].split()[1] == "403", report
    assert report["listed target, another port"] == 403, report
    assert report["listed host service, another port"] == 403, report


async def test_a_listed_name_without_a_port_is_refused_when_it_points_inwards(
    egress_runner: Runner, egress: Egress
) -> None:
    """A name that resolves to a private address cannot be used to get in; the name that does not resolve at all is another answer."""
    report = await _probe(
        egress_runner,
        f"""print(json.dumps({{
    "inward": connect_through_the_proxy("{egress.inward}:443"),
    "nowhere": connect_through_the_proxy("{egress.nowhere}:443"),
}}))""",
    )
    assert report["inward"].split()[1] == "403", report
    assert report["nowhere"].split()[1] != "403", (
        report
    )  # the proxy tried (and could not resolve it)


async def test_a_job_reaches_no_address_of_the_host_and_no_address_of_the_internet_without_the_proxy(
    egress_runner: Runner, egress: Egress
) -> None:
    """The service of the host listens on every address, so a connection that fails fails because of the network and not the service."""
    report = await _probe(
        egress_runner,
        f"""
try:
    socket.getaddrinfo("github.com", 443)
    name = "resolved"
except socket.gaierror:
    name = "not resolved"
print(json.dumps({{
    "bridge gateway of the host": direct("{egress.bridge_gateway}", {egress.host_port}),
    "first address of the network": direct("{egress.first_address}", {egress.host_port}),
    "internet": direct("1.1.1.1", 443),
    "name": name,
    "interfaces": sorted(n for _, n in socket.if_nameindex()),
}}))""",
    )
    assert report["bridge gateway of the host"] == "OSError 101", (
        report
    )  # ENETUNREACH: there is no route
    # where Docker puts the host on an ordinary network; here the proxy has it, and it does not listen there
    assert report["first address of the network"] != "connected", report
    assert report["internet"] == "OSError 101", report
    assert report["name"] == "not resolved", report
    assert report["interfaces"] == ["eth0", "lo"], report  # the job has a network: only this one


async def test_the_network_has_no_address_of_the_host_on_it(egress: Egress) -> None:
    network = await egress.docker.call("GET", f"/networks/{egress.network}", expect=(200,))
    assert network["Internal"] is True
    assert network["Options"]["com.docker.network.bridge.gateway_mode_ipv4"] == "isolated"
    assert all("Gateway" not in config for config in network["IPAM"]["Config"]), network["IPAM"]


# ── the runner and the network ───────────────────────────────────────


async def test_with_a_proxy_the_runner_refuses_agent_jobs_on_a_network_that_is_not_internal(
    egress: Egress, make_runner: Callable[..., Awaitable[Runner]]
) -> None:
    open_network = f"{egress.tag}_egress-out"  # a network with a way out, which the proxy has
    runner = await make_runner(
        agent_image=AGENT_IMAGE,
        tools_volume=egress.volume,
        agent_network=open_network,
        agent_proxy=PROXY_URL,
    )
    try:
        outcome = await _run(runner, "print(1)", network=True)
        assert outcome.error is not None and "is not internal" in outcome.error, outcome.error
        assert (
            _report(await _run(runner, "print(1)", network=False)) == 1
        )  # a job without network is not affected
    finally:
        await runner.stop()
