"""The door a version was published through is kept (``published_via``) and shown as "Published by" (ADR-099): the browser (``user``),
the API and MCP each leave their own name on the version they publish."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from tests.helpers import graph_url
from tests.test_mcp import _call as mcp_call
from tests.test_observe_api import _on, _pipeline

TOKEN = "published-by-token-" + "x" * 30
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def _door_of_first_version(api: TestClient, pipeline: dict[str, Any]) -> str:
    versions = api.get(f"{graph_url(pipeline)}/versions").json()
    assert [v["number"] for v in versions] == [1], versions
    return str(versions[0]["published_via"])


def test_a_version_carries_the_door_it_was_published_through(api: TestClient) -> None:
    by_browser, by_api, by_mcp = _pipeline(api), _pipeline(api), _pipeline(api)
    # The door is named by what authenticated the call (ADR-126 add. 1): a signed-in browser has the session cookie and no
    # Authorization header; a call with the token, as the client sends it by default, is the API.
    signed_in = api.post("/login", data={"token": TOKEN, "next": "/"}, follow_redirects=False)
    assert signed_in.status_code == 303 and "oa_session" in api.cookies
    bearer = api.headers.pop("Authorization")
    try:
        published = api.post(f"{graph_url(by_browser)}/publish", json={"acknowledge": True})
    finally:
        api.headers["Authorization"] = bearer
    assert published.status_code in (200, 201), published.text
    _on(api, by_api, "/api/v1")
    failed, read = mcp_call(
        api, "set_observe_mode", pipeline=by_mcp["id"], enabled=True, publish=True
    )
    assert not failed, read
    assert _door_of_first_version(api, by_browser) == "user"
    assert _door_of_first_version(api, by_api) == "api"
    assert _door_of_first_version(api, by_mcp) == "mcp", (
        "the observe tool of MCP published, so MCP is the door (it was 'api' before)"
    )
