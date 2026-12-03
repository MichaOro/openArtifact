"""Fixtures for the browser tests: a real server on a free port, a clean board per test."""

from __future__ import annotations

import os
import socket
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.e2e.helpers import Board
from tests.e2e.reset import Fingerprint, reset_server

BACKEND_DIR = Path(__file__).resolve().parents[2]
SECURED_TOKEN = "e2e-access-token-" + "x" * 24


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Everything below tests/e2e is an e2e test (excluded from the default run)."""
    for item in items:
        if "tests/e2e" in item.nodeid:
            item.add_marker(pytest.mark.e2e)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _serve(data_dir: Path, **settings: str) -> Iterator[str]:
    """Migrate a database in ``data_dir`` and serve the application from it on a free port.

    The environment is the shell's without any ``OPENARTIFACT_*`` variable, plus ``settings``.
    """
    port = _free_port()
    env = {
        **{k: v for k, v in os.environ.items() if not k.upper().startswith("OPENARTIFACT_")},
        "OPENARTIFACT_DATA_DIR": str(data_dir),
        "OPENARTIFACT_HOST": "127.0.0.1",
        "OPENARTIFACT_PORT": str(port),
        "OPENARTIFACT_CODE_NODES_ENABLED": "true",  # off by default (ADR-075); the test servers run Execute Command nodes
        "OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN": "true",  # the open-mode test servers run Execute Command nodes
        # the browser tests test the pages, not the isolation: the code runs as a child (the sandbox's tests: tests/sandbox)
        "OPENARTIFACT_CODE_RUNTIME": "unsandboxed",
        **{f"OPENARTIFACT_{k.upper()}": v for k, v in settings.items()},
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=env,
        check=True,
        capture_output=True,
    )
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "openartifact.app:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--timeout-graceful-shutdown",
            "1",
            "--log-level",
            "warning",
        ],
        cwd=BACKEND_DIR,
        env=env,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{url}/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            raise RuntimeError("the application did not start")
        # The test servers run with settings that the start reports on purpose (an unsandboxed runtime, ...): their window (card #295) would
        # cover every page. The tests of the window itself set the findings unseen again (tests/e2e/test_startup_findings_overlay.py).
        with sqlite3.connect(data_dir / "openartifact.db", timeout=20) as conn:
            conn.execute(
                "UPDATE startup_findings SET acknowledged_at = last_seen_at WHERE acknowledged_at IS NULL"
            )
        yield url
    finally:
        server.terminate()
        server.wait(timeout=10)


@pytest.fixture(scope="session")
def base_data_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The data directory of the application without an access token (a test that must leave what a crash leaves behind opens its database)."""
    return tmp_path_factory.mktemp("data")


@pytest.fixture(scope="session")
def base_url(base_data_dir: Path) -> Iterator[str]:
    """The application without an access token."""
    yield from _serve(base_data_dir)


@pytest.fixture
def database(base_url: str, base_data_dir: Path) -> Path:
    """The database file of the application without an access token (the server runs; SQLite takes a second writer for a moment)."""
    return base_data_dir / "openartifact.db"


@pytest.fixture(scope="session")
def secured_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """A second application with an access token (``SECURED_TOKEN``) and its own database."""
    yield from _serve(
        tmp_path_factory.mktemp("secured"), api_token=SECURED_TOKEN, secret_key="k" * 40
    )


@pytest.fixture
def browser_context_args(browser_context_args: dict[str, Any]) -> dict[str, Any]:
    """Light theme, desktop size, no stored UI state."""
    return {
        **browser_context_args,
        "viewport": {"width": 1280, "height": 800},
        "color_scheme": "light",
    }


#: Per server (its URL): what ``reset.fingerprint`` returned after the last complete reset, the base of the next reset (``tests/e2e/reset.py``).
_CLEAN: dict[str, Fingerprint] = {}


@pytest.fixture
def api(base_url: str, base_data_dir: Path) -> Iterator[httpx.Client]:
    """REST client; the server is emptied before each test: runs stopped, artifacts, pipelines and
    action definitions, guards, agents and artifact fields deleted, the lanes back to the three defaults (the server lives for the whole session).

    A part of the server that the last test left as the reset before had left it is not emptied again (``tests/e2e/reset.py``)."""
    # ``verify=False``: the server is plain http on 127.0.0.1, and building the client's TLS context (it reads the certificate bundle) takes
    # 18 ms of the 157 that the reset cost before this change; no request of the client ever uses it.
    with httpx.Client(base_url=base_url, verify=False) as client:
        clean = _CLEAN.pop(base_url, None)  # not known again until this reset has run to its end
        _CLEAN[base_url], _ = reset_server(client, base_data_dir / "openartifact.db", clean)
        yield client


@pytest.fixture
def board(page: Any, base_url: str, api: httpx.Client) -> Board:
    """The board page object, opened on an empty board."""
    return Board(page, base_url, api)
