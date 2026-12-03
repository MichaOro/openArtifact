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

from tests.e2e.helpers import LANE_IDS, Board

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


DEFAULT_LANES = (("backlog", "Backlog"), ("in_progress", "In Progress"), ("done", "Done"))


def _reset_lanes(client: httpx.Client) -> None:
    """Delete the lanes a test added, restore deleted default lanes (at the end), their titles and the normal style.

    The default lanes are known by their ids (``LANE_IDS``: the handle a test uses, the key they were made from -> the id): a lane is a lane of
    its id and its title only (ADR-090, addendum 2), the key is in no answer."""
    lanes = client.get("/api/lanes").json()
    if not LANE_IDS:  # the server of the session starts with the three defaults, in this order
        LANE_IDS.update(
            {key: lane["id"] for (key, _), lane in zip(DEFAULT_LANES, lanes, strict=True)}
        )
    for lane in lanes:
        if lane["id"] not in LANE_IDS.values():
            client.delete(f"/api/lanes/{lane['id']}").raise_for_status()
    for key, title in DEFAULT_LANES:
        if LANE_IDS[key] not in {lane["id"] for lane in client.get("/api/lanes").json()}:
            made = client.post("/api/lanes", json={"title": title}).json()
            LANE_IDS[key] = next(lane["id"] for lane in made if lane["title"] == title)
    lanes = client.get("/api/lanes").json()
    for lane in lanes:
        if lane["style"] != "normal":
            client.put(f"/api/lanes/{lane['id']}", json={"style": "normal"}).raise_for_status()
        # a lane folded to a strip (ADR-115) is kept on the server: the next test would start with it
        if lane.get("collapsed"):
            client.put(f"/api/lanes/{lane['id']}", json={"collapsed": False}).raise_for_status()
    wanted = [(LANE_IDS[key], title) for key, title in DEFAULT_LANES]
    if [(lane["id"], lane["title"]) for lane in lanes] != wanted:
        for key, _ in DEFAULT_LANES:  # through temporary titles: the defaults may be swapped
            client.put(f"/api/lanes/{LANE_IDS[key]}", json={"title": f"~{key}"}).raise_for_status()
        for key, title in DEFAULT_LANES:
            client.put(f"/api/lanes/{LANE_IDS[key]}", json={"title": title}).raise_for_status()
    # the order too (a test may have moved a lane, ADR-092): the three defaults first, in their order
    ids_now = [lane["id"] for lane in client.get("/api/lanes").json()]
    if ids_now != [LANE_IDS[key] for key, _ in DEFAULT_LANES]:
        client.post(
            "/api/lanes/order", json={"lanes": [LANE_IDS[key] for key, _ in DEFAULT_LANES]}
        ).raise_for_status()


def _reset_states(client: httpx.Client) -> None:
    """The card state (ADR-097) back to what a board starts with: one value, ``Open``, and the title ``Status`` (the cards and the rules
    that used the other values are gone by now)."""
    listed = client.get("/api/board/states").json()
    default = next(state for state in listed["states"] if state["is_default"])
    for state in listed["states"]:
        if state["id"] != default["id"]:
            client.delete(f"/api/board/states/{state['id']}").raise_for_status()
    if default["name"] != "Open" or default["tone"] != "neutral" or default["show_on_card"]:
        client.put(
            f"/api/board/states/{default['id']}",
            json={"name": "Open", "tone": "neutral", "show_on_card": False},
        ).raise_for_status()
    if listed["title"] != "Status":
        client.put("/api/board/states/title", json={"title": "Status"}).raise_for_status()


def _reset_labels(client: httpx.Client) -> None:
    """The card labels (ADR-098) back to what a board starts with: none (the cards and the rules that used them are gone by now)."""
    for label in client.get("/api/board/labels").json()["labels"]:
        client.delete(
            f"/api/board/labels/{label['id']}", params={"confirm": "true"}
        ).raise_for_status()


@pytest.fixture
def api(base_url: str) -> Iterator[httpx.Client]:
    """REST client; the server is emptied before each test: runs stopped, artifacts, pipelines and
    action definitions, guards, agents and artifact fields deleted, the lanes back to the three defaults (the server lives for the whole session)."""
    with httpx.Client(base_url=base_url) as client:
        # the card rules (ADR-071) first: they mark cards, and a rule that archives or deletes would act on what is left
        client.put("/api/board/rules", json={"rules": []}).raise_for_status()
        for lane in client.get("/api/lanes").json():
            client.put(f"/api/lanes/{lane['id']}/rules", json={"rules": []}).raise_for_status()
        for task in client.get("/api/tasks", params={"archived": "include"}).json():
            if task.get("archived_at"):
                client.post(
                    f"/api/tasks/{task['id']}/unarchive"
                ).raise_for_status()  # an archived card is read-only
            client.post(f"/api/tasks/{task['id']}/run/stop")  # 409 when nothing runs
            assert (
                client.delete(f"/api/tasks/{task['id']}").status_code == 204
            )  # a card's pin (ADR-108) goes with the card
        client.put("/api/artifact-fields", json={"fields": []}).raise_for_status()
        client.put(
            "/api/settings/personal",
            json={
                "board_view": "classic",
                "board_groups_open": "closed",
                "max_parallel_executions": None,
            },
        ).raise_for_status()  # a test may have switched the view (ADR-095) or set the limit (ADR-100)
        client.put(
            "/api/board/sort", json={"default": {"mode": "manual", "criteria": []}, "lanes": []}
        ).raise_for_status()  # the sort rules (ADR-107): no lane is sorted
        client.put(
            "/api/board/lane-header", json={"default": {}, "lanes": []}
        ).raise_for_status()  # what the lane headers show (ADR-115): everything, as before
        _reset_lanes(client)
        _reset_states(client)
        _reset_labels(client)
        for path in ("/api/pipelines", "/api/actions"):
            for graph in client.get(path).json():
                assert client.delete(f"{path}/{graph['id']}").status_code == 204
        for guard in client.get("/api/guards").json():  # their attachments went with the pipelines
            assert client.delete(f"/api/guards/{guard['id']}").status_code == 204
        # agents last: one is refused while an agent node refers to it, and the actions are gone now. Several files
        # create an agent of the same name, which a test after them in the same worker could not create again (409).
        for agent in client.get("/api/agents").json():
            assert client.delete(f"/api/agents/{agent['id']}").status_code == 204
        yield client


@pytest.fixture
def board(page: Any, base_url: str, api: httpx.Client) -> Board:
    """The board page object, opened on an empty board."""
    return Board(page, base_url, api)
