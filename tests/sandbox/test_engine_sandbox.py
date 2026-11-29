"""The application runs Execute Command through the sandbox (ADR-113), end to end: pipeline, engine, policy, runner, container.

The chain the review reproduced (N-03): a job without any secret writes a token into the SQLite file and reads a stored
credential through the API. In the sandbox the file is not there; and a secret the node does name reaches the job but comes
back masked.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.runtime.runner import Runner, RunnerSettings
from tests.helpers import build_pipeline, make_task, wait_for_run
from tests.sandbox.conftest import DOCKER_SOCKET, IMAGE
from tests.test_execution_nodes import _definition, _start, _use, _work

TOKEN = "sandbox-e2e-token-0123456789abcdef"
KEY = "sandbox-e2e-key-fedcba9876543210ab"
STORED = "stored-credential-value-ab12cd34"


@pytest.fixture
def threaded_runner(short_dir: Path, scope: str) -> Generator[Runner, None, None]:
    """A runner on a loop of its own thread: the test client blocks the test's thread while a run goes on."""
    settings = RunnerSettings(
        socket=short_dir / "e2e.sock", docker_socket=DOCKER_SOCKET, image=IMAGE, scope=scope
    )
    runner = Runner(settings)
    loop = asyncio.new_event_loop()
    ready = threading.Event()

    def serve() -> None:
        asyncio.set_event_loop(loop)
        loop.run_until_complete(runner.start())
        ready.set()
        loop.run_forever()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    assert ready.wait(30)
    yield runner
    asyncio.run_coroutine_threadsafe(runner.stop(), loop).result(30)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(10)
    loop.run_until_complete(loop.shutdown_asyncgens())
    loop.close()


@pytest.fixture
def sandboxed(
    migrated_settings: Settings, threaded_runner: Runner
) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={
            "api_token": TOKEN,
            "secret_key": KEY,
            "code_runtime": "sandbox",
            "code_runner_socket": threaded_runner.settings.socket,
        }
    )
    with TestClient(_create_app(settings), headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        yield client


def _run(client: TestClient, code: str, **config: Any) -> dict[str, Any]:
    pipeline, task = build_pipeline(client, stages=1), make_task(client)
    _use(client, pipeline, _definition(client, "code", code=code, **config))
    _start(client, pipeline, task)
    run = (
        wait_for_run(client, task, "done", timeout=60)
        if config.get("expect", "done") == "done"
        else None
    )
    return _work(run)[0] if run else {}


def test_the_chain_of_n03_ends_at_the_first_step_the_database_is_not_there(
    sandboxed: TestClient, migrated_settings: Settings
) -> None:
    assert sandboxed.put("/api/secrets/STORED_X", json={"value": STORED}).status_code == 201
    database = migrated_settings.data_dir / migrated_settings.database_filename
    code = f"""
import json, os
print(json.dumps({{"db": os.path.exists({str(database)!r}), "data": os.path.exists("/data/openartifact.db"),
                  "dir": os.path.exists({str(database.parent)!r})}}))
"""
    result = _run(sandboxed, code, language="python")
    assert result["outcome"] == "pass", result
    assert result["output"].strip() == '{"db": false, "data": false, "dir": false}'


def test_a_named_secret_reaches_the_job_and_comes_back_masked(sandboxed: TestClient) -> None:
    assert sandboxed.put("/api/secrets/API_KEY", json={"value": STORED}).status_code == 201
    result = _run(sandboxed, 'echo "key=$API_KEY"; echo "len=${#API_KEY}"', secrets="API_KEY")
    assert result["outcome"] == "pass", result
    assert result["output"].splitlines() == ["key=***", f"len={len(STORED)}"]


def test_a_job_without_the_secret_in_its_list_does_not_get_it(sandboxed: TestClient) -> None:
    assert sandboxed.put("/api/secrets/API_KEY", json={"value": STORED}).status_code == 201
    result = _run(sandboxed, 'echo "key=[${API_KEY:-}]"; env | sort | cut -d= -f1 | tr "\\n" " "')
    assert result["outcome"] == "pass", result
    assert result["output"].splitlines() == ["key=[]", "HOME LANG PATH PWD "]
