"""Fixtures of the tests against real job containers (ADR-113).

They need a Docker daemon and an image with this checkout's ``openartifact.runtime.job_entry``:
``OA_TEST_SANDBOX_IMAGE=openartifact:test`` (CI builds it first). Without the variable the tests are skipped; with
``OA_REQUIRE_SANDBOX=1`` they fail instead, so a CI job cannot pass by skipping the boundary tests.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine, Generator
from pathlib import Path
from typing import Any

import pytest

from openartifact.runtime.base import Job
from openartifact.runtime.docker_api import DockerClient
from openartifact.runtime.policy import OperatorLimits, policy_for
from openartifact.runtime.protocol import JobOutcome
from openartifact.runtime.runner import LABEL_SCOPE, Runner, RunnerSettings
from openartifact.runtime.sandbox import SandboxRuntime

IMAGE = os.environ.get("OA_TEST_SANDBOX_IMAGE", "")
#: The agent image of ADR-116 (``docker build --target agent``): the tests of external agents need it besides the image above.
AGENT_IMAGE = os.environ.get("OA_TEST_AGENT_IMAGE", "")
#: The start of the name of every Docker object a test creates (networks, volumes, containers of its own), so that they can be told apart.
PREFIX = os.environ.get("OA_TEST_DOCKER_PREFIX", "oa-test")
DOCKER_SOCKET = os.environ.get("OA_TEST_DOCKER_SOCKET", "/var/run/docker.sock")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if IMAGE and Path(DOCKER_SOCKET).exists():
        return
    reason = "the sandbox tests need OA_TEST_SANDBOX_IMAGE and a Docker daemon"
    here = str(Path(__file__).parent)
    mine = [item for item in items if str(item.fspath).startswith(here)]
    if mine and os.environ.get("OA_REQUIRE_SANDBOX") == "1":
        raise pytest.UsageError(f"{reason} (OA_REQUIRE_SANDBOX=1: they may not be skipped)")
    for item in mine:
        item.add_marker(pytest.mark.skip(reason=reason))


def pytest_collection_finish(session: pytest.Session) -> None:
    """The tests of external agents also need the agent image; without it they are skipped, or with OA_REQUIRE_SANDBOX=1 they fail."""
    if AGENT_IMAGE or not (IMAGE and Path(DOCKER_SOCKET).exists()):
        return
    agent_tests = [item for item in session.items if item.fspath.basename == "test_agent_jobs.py"]
    if agent_tests and os.environ.get("OA_REQUIRE_SANDBOX") == "1":
        raise pytest.UsageError(
            "the agent job tests need OA_TEST_AGENT_IMAGE (OA_REQUIRE_SANDBOX=1: they may not be skipped)"
        )
    for item in agent_tests:
        item.add_marker(pytest.mark.skip(reason="the agent job tests need OA_TEST_AGENT_IMAGE"))


@pytest.fixture
def short_dir() -> Generator[Path, None, None]:
    """A directory with a short path: a Unix socket path has at most 107 bytes."""
    path = Path(tempfile.mkdtemp(prefix="oa-rt-", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def workspace_dir() -> Generator[Path, None, None]:
    """A host directory a test gives to the runner as a workspace (owned by the user who runs the tests)."""
    path = Path(tempfile.mkdtemp(prefix="oa-ws-", dir="/tmp"))
    path.chmod(0o755)
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def scope() -> str:
    return f"{PREFIX}-{uuid.uuid4().hex[:10]}"


@pytest.fixture
def docker() -> DockerClient:
    return DockerClient(DOCKER_SOCKET)


@pytest.fixture
def make_runner(
    short_dir: Path, scope: str, docker: DockerClient
) -> Callable[..., Awaitable[Runner]]:
    started: list[Runner] = []

    async def make(**changes: Any) -> Runner:
        settings = RunnerSettings(
            socket=short_dir / f"r{len(started)}.sock",
            docker_socket=DOCKER_SOCKET,
            image=IMAGE,
            scope=scope,
            **changes,
        )
        runner = Runner(settings)
        await runner.start()
        started.append(runner)
        return runner

    make.started = started  # type: ignore[attr-defined]
    return make


@pytest.fixture
async def runner(
    make_runner: Callable[..., Awaitable[Runner]], docker: DockerClient, scope: str
) -> AsyncGenerator[Runner, None]:
    """A runner of its own scope; after the test no container of that scope may be left."""
    found = await make_runner()
    yield found
    for each in make_runner.started:  # type: ignore[attr-defined]
        await each.stop()
    left = await docker.list_labelled(f"{LABEL_SCOPE}={scope}")
    assert left == [], f"job containers were left behind: {[c.get('Id', '')[:12] for c in left]}"


Run = Callable[..., Coroutine[Any, Any, JobOutcome]]


@pytest.fixture
def no_oom_flag(runner: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    """Docker's ``OOMKilled`` is never set when the runner asks: its event comes on a way of its own, and in a CI run of 2026-12-19 it
    had not come when the runner asked right after the end (exit 137, signal 9, ``out_of_memory`` false). Here that is so every time."""
    inspect = runner.docker.inspect

    async def without_the_flag(container: str) -> dict[str, Any]:
        found = await inspect(container)
        return {**found, "State": {**(found.get("State") or {}), "OOMKilled": False}}

    monkeypatch.setattr(runner.docker, "inspect", without_the_flag)


@pytest.fixture
def run_job(runner: Runner) -> Run:
    """Run one job through the whole path: the policy, the sandbox runtime, the socket, the runner, Docker."""

    async def run(
        code: str,
        language: str = "sh",
        *,
        env: dict[str, str] | None = None,
        timeout: int = 30,
        context: str | None = None,
        operator: OperatorLimits | None = None,
        socket: Path | None = None,
        **config: Any,
    ) -> JobOutcome:
        policy = policy_for(
            "code",
            {"language": language, "timeout_seconds": timeout, **config},
            operator or OperatorLimits(network_allowed=True),
            tuple(env or {}),
        )
        runtime = SandboxRuntime(socket or runner.settings.socket)
        return await runtime.run(Job(policy, code, context, env or {}, "test-node"))

    return run
