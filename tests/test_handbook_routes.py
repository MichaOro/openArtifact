"""The routes of the handbook sync (card #283): browser only (a Bearer header is refused with 403), the sync against a local fake server,
one sync at a time (409), the audit entries, the settings with their checks, and that nothing but this POST starts a sync."""

from __future__ import annotations

import ast
import threading
from collections.abc import Generator, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.board_tool_names import BOARD_TOOLS
from openartifact.app import _create_app
from openartifact.assistant import config as assistant_config
from openartifact.config import Settings
from openartifact.handbook import store
from tests.agent_support import HEADERS, SECURE, TOKEN
from tests.handbook_sync_support import FakeCodeload, archive, fake_codeload, page, pages

URL = "/api/settings/handbook"
REFUSED = "The assistant is only available from the application window."


@pytest.fixture
def codeload() -> Iterator[FakeCodeload]:
    with fake_codeload(archive(pages())) as server:
        yield server


@pytest.fixture
def browser(
    migrated_settings: Settings, codeload: FakeCodeload
) -> Generator[TestClient, None, None]:
    """A signed-in browser: the session cookie, no Authorization header; the archive comes from the fake server on this machine."""
    settings = migrated_settings.model_copy(update={**SECURE, "handbook_test_base": codeload.base})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        del client.headers["Authorization"]
        signed = client.post("/login", data={"token": TOKEN, "next": "/"}, follow_redirects=False)
        assert signed.status_code == 303 and "oa_session" in client.cookies
        yield client


def audit(client: TestClient, action: str) -> list[dict[str, Any]]:
    response = client.get("/api/security-events", params={"limit": 200})
    assert response.status_code == 200, response.text
    body = response.json()
    rows = body["items"] if isinstance(body, dict) else body
    return [row for row in rows if row["action"] == action]


def test_before_the_first_update_nothing_is_loaded(browser: TestClient) -> None:
    state = browser.get(URL).json()
    assert state == {
        "repository": "MichaOro/openArtifact",
        "ref": "main",
        "loaded": False,
        "pages": 0,
        "source_version": None,
        "source_ref": None,
        "fetched_at": None,
        "last_result": None,
    }


def test_the_first_sync_loads_the_pages_and_the_state_survives_a_reload(
    browser: TestClient, codeload: FakeCodeload
) -> None:
    result = browser.post(f"{URL}/sync")
    assert result.status_code == 200, result.text
    body = result.json()
    assert (body["status"], body["pages"], body["source_version"], body["error"]) == (
        "updated",
        3,
        "0.2.0",
        None,
    )
    assert "etag" not in body
    state = browser.get(URL).json()
    assert (state["loaded"], state["pages"], state["source_version"], state["source_ref"]) == (
        True,
        3,
        "0.2.0",
        "main",
    )
    assert state["last_result"]["status"] == "updated"
    # the assistant's tool reads it
    found = store.default_handbook()
    assert found is not None and [p.id for p, _ in found.search("zebra")] == ["getting-started"]
    assert codeload.requests == [("/MichaOro/openArtifact/tar.gz/refs/heads/main", None)]


def test_the_second_sync_sends_the_etag_and_is_up_to_date(
    browser: TestClient, codeload: FakeCodeload
) -> None:
    browser.post(f"{URL}/sync")
    again = browser.post(f"{URL}/sync").json()
    assert (again["status"], again["pages"]) == ("up_to_date", 3)
    assert codeload.requests[1][1] == codeload.etag
    assert browser.get(URL).json()["last_result"]["status"] == "up_to_date"
    # a changed branch: a new ETag and a new set
    codeload.body = archive(pages({"extra.md": page("extra", "Extra", "More.", 3)}, "0.3.0"))
    codeload.etag = '"v2"'
    changed = browser.post(f"{URL}/sync").json()
    assert (changed["status"], changed["pages"], changed["source_version"]) == (
        "updated",
        4,
        "0.3.0",
    )
    assert browser.post(f"{URL}/sync").json()["status"] == "up_to_date"


def test_a_failed_sync_is_a_200_with_the_reason_and_keeps_the_old_set(
    browser: TestClient, codeload: FakeCodeload
) -> None:
    browser.post(f"{URL}/sync")
    codeload.body = archive({**pages(), "bad.md": "---\nid: bad\n---\n"})
    codeload.etag = '"v2"'
    failed = browser.post(f"{URL}/sync")
    assert failed.status_code == 200
    assert failed.json()["status"] == "failed" and "bad.md" in failed.json()["error"]
    state = browser.get(URL).json()
    assert (state["loaded"], state["pages"], state["source_version"]) == (True, 3, "0.2.0")
    assert state["last_result"]["status"] == "failed"
    codeload.status = 404
    gone = browser.post(f"{URL}/sync").json()
    assert gone["status"] == "failed" and "not found" in gone["error"]
    assert browser.get(URL).json()["pages"] == 3


def test_a_second_sync_while_one_runs_is_a_409(browser: TestClient, codeload: FakeCodeload) -> None:
    codeload.hold = threading.Event()
    first: dict[str, Any] = {}
    runner = threading.Thread(target=lambda: first.update(r=browser.post(f"{URL}/sync")))
    runner.start()
    assert codeload.arrived.wait(10)
    busy = browser.post(f"{URL}/sync")
    assert busy.status_code == 409
    assert busy.json()["detail"] == "A handbook update is already running."
    codeload.hold.set()
    runner.join(15)
    assert first["r"].status_code == 200 and first["r"].json()["status"] == "updated"
    assert browser.post(f"{URL}/sync").status_code == 200  # the lock is free again


def test_the_routes_refuse_a_bearer_header_and_are_not_on_the_token_api(
    browser: TestClient,
) -> None:
    for method, path, body in (
        ("GET", URL, None),
        ("PUT", URL, {"repository": "a/b", "ref": "main"}),
        ("POST", f"{URL}/sync", None),
    ):
        response = browser.request(method, path, json=body, headers=HEADERS)
        assert response.status_code == 403, (method, response.text)
        assert response.json()["detail"] == REFUSED
    for path in ("/api/v1/settings/handbook", "/api/v1/settings/handbook/sync"):
        assert browser.get(path).status_code in (404, 405)
        assert browser.post(path).status_code in (404, 405)
    assert browser.get(URL).status_code == 200  # the session cookie works
    paths = browser.get("/openapi.json").json()["paths"]
    assert [p for p in paths if "handbook" in p and p.startswith("/api/v1")] == []


def test_the_choice_is_checked_saved_and_audited(browser: TestClient) -> None:
    saved = browser.put(URL, json={"repository": "someone/else", "ref": "release/1"})
    assert saved.status_code == 200, saved.text
    assert (saved.json()["repository"], saved.json()["ref"]) == ("someone/else", "release/1")
    assert browser.get(URL).json()["repository"] == "someone/else"
    for bad in (
        {"repository": "evil.com:443/x", "ref": "main"},
        {"repository": "../x/y", "ref": "main"},
        {"repository": "a/b", "ref": "../main"},
        {"repository": "a/b", "ref": "x y"},
    ):
        refused = browser.put(URL, json=bad)
        assert refused.status_code == 422, bad
        assert "Repository" in refused.json()["detail"] or "Branch" in refused.json()["detail"]
    # a host or any other field is not a setting
    extra = {"repository": "a/b", "ref": "main", "host": "evil.com"}
    assert browser.put(URL, json=extra).status_code == 422
    assert browser.get(URL).json()["repository"] == "someone/else"  # nothing refused changed it
    outcomes = [e["outcome"] for e in audit(browser, "handbook.settings")]
    assert outcomes.count("ok") == 1 and outcomes.count("failed") == 5  # the 422s


def test_a_changed_branch_drops_the_etag_and_the_sync_is_audited(
    browser: TestClient, codeload: FakeCodeload
) -> None:
    browser.post(f"{URL}/sync")
    browser.put(URL, json={"repository": "MichaOro/openArtifact", "ref": "other"})
    browser.post(f"{URL}/sync")  # the branch "other" is not on the fake server: 404
    assert codeload.requests[-1] == ("/MichaOro/openArtifact/tar.gz/refs/heads/other", None)
    entries = audit(browser, "handbook.sync")
    assert sorted(e["outcome"] for e in entries) == ["failed", "ok"]
    assert {e["target"] for e in entries} == {
        "MichaOro/openArtifact@main",
        "MichaOro/openArtifact@other",
    }


def _imports_sync(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            in (
                "openartifact.handbook.sync",
                "openartifact.handbook",
            )
            and any(alias.name == "sync" for alias in node.names)
        ):
            return True
    return False


def test_nothing_but_the_post_route_starts_a_sync_and_no_tool_of_the_assistant_does() -> None:
    for name in (*assistant_config.allowed_tools(), *BOARD_TOOLS):
        assert "sync" not in name and "handbook" not in name, name
    root = Path(__file__).parent.parent / "openartifact"
    users = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if _imports_sync(ast.parse(path.read_text(encoding="utf-8")))
    }
    assert users == {"api/handbook_settings.py"}  # not the app's start, not a job, not a tool
