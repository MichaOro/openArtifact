"""OpenCode in an agent job (ADR-116), against real containers.

A real install job downloads OpenCode at the version pinned in the installer (so the pin is proved against the real release asset),
the CLI then runs in agent jobs as the runner makes them: a random user id with no passwd entry, a read-only root, no capabilities,
``HOME`` on a tmpfs, ``/tmp`` and ``/job`` ``noexec``. The model is a stand-in of the Anthropic API in a container of the test (provider
``anthropic`` with its ``baseURL`` set by the adapter), so nothing here depends on a service of the internet but GitHub's download.

The last test calls OpenCode's real **free** model. It is skipped unless ``OA_LIVE_OPENCODE=1``: CI never depends on that service.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Awaitable, Callable, Generator
from pathlib import Path

import pytest

from openartifact.agents.external.adapter import AgentTask
from openartifact.agents.external.opencode import DEFAULT_MODEL, OpenCodeAdapter
from openartifact.agents.external.service import ExternalAgents
from openartifact.runtime.base import Job
from openartifact.runtime.installer import OPENCODE_PINS
from openartifact.runtime.policy import policy_for
from openartifact.runtime.runner import Runner, RunnerSettings
from openartifact.runtime.sandbox import SandboxRuntime
from tests.sandbox.conftest import AGENT_IMAGE, DOCKER_SOCKET, IMAGE
from tests.sandbox.test_agent_jobs import (
    OPEN,
    Environment,
    _create_environment,
    _http_get,
    _remove_environment,
    _run,
)

VERSION = next(iter(OPENCODE_PINS))
KEY = "sk-ant-api03-FAKEKEYFORTHEMOCKSERVER0123456789"
PROMPT = "Reply with the single word pong"


async def _install(env: Environment) -> None:
    """A real install job of OpenCode: the agent image, the tools volume read-write, the open network (the download needs it)."""
    socket_dir = Path(f"/tmp/{env.tag}-oc")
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
            "opencode", VERSION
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


async def test_the_pinned_binary_is_installed_and_says_its_version_as_a_random_user_from_the_read_only_volume(
    agent_runner: Runner,
) -> None:
    found = await ExternalAgents(SandboxRuntime(agent_runner.settings.socket), OPEN).tools()
    assert found.error is None and found.mounted is True
    cli = found.clis["opencode"]
    assert (cli.active, cli.previous, cli.versions) == (VERSION, None, (VERSION,))
    assert cli.binary_version == VERSION


async def test_installing_again_changes_nothing_and_a_version_that_is_not_pinned_is_refused(
    agent_runner: Runner,
) -> None:
    agents = ExternalAgents(SandboxRuntime(agent_runner.settings.socket), OPEN)
    again = await agents.install("opencode", VERSION)
    assert again.ok and (again.active, again.versions) == (VERSION, (VERSION,))
    refused = await agents.install("opencode", "9.9.9")
    assert (
        refused.ok is False
        and refused.error is not None
        and "not a pinned version" in refused.error
    )
    still = await agents.tools()
    assert still.clis["opencode"].active == VERSION


async def test_opencode_answers_through_the_runner_and_the_key_is_only_in_the_cli(
    agent_runner: Runner, tools: Environment
) -> None:
    adapter = OpenCodeAdapter()
    task = AgentTask(
        PROMPT,
        model="anthropic/claude-sonnet-5-5",
        base_url=f"http://{tools.mock}:8080/v1",
        timeout_seconds=120,
    )
    spec = adapter.build(task, model_key=KEY)
    policy = policy_for("external_agent", spec.config, OPEN)
    raw = await SandboxRuntime(agent_runner.settings.socket).run(
        Job(policy, spec.code, spec.context_json, dict(spec.env), "ping")
    )
    result = adapter.parse(raw)
    assert result.error is None, (result.error, raw.stderr.head[-500:], raw.stdout.head[-800:])
    assert result.is_error is False and result.text == "pong"
    assert result.cli_version == VERSION and result.num_turns == 1
    seen = await asyncio.to_thread(lambda: json.loads(_http_get(tools.mock_address, "/__seen")))
    assert any(request["x-api-key"] == KEY for request in seen), seen  # the CLI had the key
    for text in (raw.stdout.head, raw.stdout.tail, raw.stderr.head, raw.stderr.tail):
        assert KEY not in text


# OpenCode 1.19.6 retries a refused connection with a growing pause (5 retries, 2 s doubling) and prints its one error event only
# after the last one: about 150 s measured (CI and the development machine alike). The job limit must lie beyond that, or the end
# is the time limit ("timeout") and not the reason; the limit of pytest-timeout (120 s elsewhere) with it.
@pytest.mark.timeout(330)
async def test_a_model_server_that_cannot_be_reached_is_an_error_event_and_an_error_result(
    agent_runner: Runner, tools: Environment
) -> None:
    adapter = OpenCodeAdapter()
    task = AgentTask(
        PROMPT,
        model="anthropic/claude-sonnet-5-5",
        base_url=f"http://{tools.mock}:9/v1",  # nothing listens there
        timeout_seconds=300,
    )
    spec = adapter.build(task, model_key=KEY)
    policy = policy_for("external_agent", spec.config, OPEN)
    raw = await SandboxRuntime(agent_runner.settings.socket).run(
        Job(policy, spec.code, spec.context_json, dict(spec.env), "ping")
    )
    result = adapter.parse(raw)
    assert result.is_error is True and result.error_kind == "cli_error", (
        result,
        raw.stdout.head[-500:],
    )
    # the reason, not a silent wait
    assert result.error is not None and "Cannot connect" in result.error, result.error
    assert result.cli_version == VERSION and KEY not in repr(result)


async def test_the_job_conditions_are_the_ones_the_proof_of_the_cli_was_made_under(
    agent_runner: Runner,
) -> None:
    code = """
import json, os, pwd
try:
    pwd.getpwuid(os.getuid()); named = True
except KeyError:
    named = False
print(json.dumps({"uid": os.getuid(), "named": named, "home": os.environ["HOME"], "root_ro": not os.access("/usr", os.W_OK),
                  "tmp_noexec": any(l.split()[4] == "/tmp" and "noexec" in l.split(" - ")[0].split()[5] for l in open("/proc/self/mountinfo"))}))
"""
    outcome = await _run(agent_runner, code)
    seen = json.loads(outcome.stdout.head.strip().splitlines()[-1])
    assert seen["uid"] >= 100_000 and seen["named"] is False and seen["home"] == "/job"
    assert seen["root_ro"] is True and seen["tmp_noexec"] is True


@pytest.mark.skipif(
    os.environ.get("OA_LIVE_OPENCODE") != "1",
    reason="calls OpenCode's real free model over the internet; set OA_LIVE_OPENCODE=1",
)
async def test_live_the_free_model_of_opencode_answers_pong_without_any_key(
    agent_runner: Runner,
) -> None:
    adapter = OpenCodeAdapter()
    spec = adapter.build(AgentTask(PROMPT, timeout_seconds=150), model_key="")
    assert dict(spec.env) == {}  # no key, no account: nothing secret goes into the job
    policy = policy_for("external_agent", spec.config, OPEN)
    raw = await SandboxRuntime(agent_runner.settings.socket).run(
        Job(policy, spec.code, spec.context_json, {}, "ping")
    )
    result = adapter.parse(raw)
    assert result.error is None, (result.error, raw.stderr.head[-500:], raw.stdout.head[-800:])
    assert result.is_error is False and "pong" in result.text.lower()
    assert result.cli_version == VERSION and DEFAULT_MODEL.startswith("opencode/")


@pytest.fixture(autouse=True)
def _runners_are_stopped_and_nothing_is_left(runner: Runner) -> None:
    """The ``runner`` fixture stops every runner a test made and fails the test when a container of its scope is left."""
