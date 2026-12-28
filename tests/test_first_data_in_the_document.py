"""The small answers a page asks first travel with its HTML (web/first_data.py, templates/components/first_data.html): each is a
``<script type="application/json" data-first-get="URL">`` block, the answer of its own route made by the same function and dumped the same way.

One parity test per block: the block equals the JSON the route answers with, on data that makes each answer non-trivial."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.web.first_data import PAGES
from tests.helpers import make_task, post

TOKEN = "first-data-token-" + "x" * 20
ADMIN = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}
BLOCK = re.compile(r'<script type="application/json" data-first-get="([^"]*)">(.*?)</script>', re.S)

#: The pages that carry blocks, the URL of each page and the URLs it must carry (what the page asks first, see PAGES).
CARRYING = {
    "board": "/",
    "guards": "/guards",
    "personal": "/settings/personal",
    "pipelines": "/pipelines",
    "actions": "/actions",
}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=ADMIN) as c:
        yield c


def blocks(page: str) -> dict[str, Any]:
    """The blocks of a page by the URL they stand for, parsed."""
    return {html.unescape(url): json.loads(body) for url, body in BLOCK.findall(page)}


def _fill(client: TestClient) -> None:
    """Give every answer something to say: a state, a label, a sort rule, a tag, a guard action, a card, a changed personal setting."""
    made = client.post("/api/board/states", json={"name": "Shipped", "tone": "green"})
    assert made.status_code == 201, made.text
    client.post("/api/board/labels", json={"name": "Urgent", "tone": "red"}).raise_for_status()
    client.post("/api/lanes", json={"title": "Review"}).raise_for_status()
    for page in ("pipelines", "actions", "guards"):
        client.post(f"/api/tags/{page}", json={"name": f"{page} tag"}).raise_for_status()
    post(client, "/api/actions", name="A guard action", purpose="guard")
    ruled = client.put(
        "/api/board/sort",
        json={"default": {"mode": "rule", "criteria": [{"key": "title", "direction": "desc"}]}},
    )
    assert ruled.status_code == 200, ruled.text
    make_task(client, "A card")
    client.put("/api/settings/personal", json={"show_stop_switch": True}).raise_for_status()


@pytest.mark.parametrize("page", sorted(CARRYING))
def test_each_block_equals_the_answer_of_its_own_route(api: TestClient, page: str) -> None:
    _fill(api)
    found = blocks(api.get(CARRYING[page]).text)
    assert set(found) == {get.url for get in PAGES[page]}
    for url, value in found.items():
        answer = api.get(url)
        assert answer.status_code == 200, url
        assert value == answer.json(), url


@pytest.mark.parametrize("page", sorted(CARRYING))
def test_each_block_keeps_the_order_of_the_keys_of_its_route(api: TestClient, page: str) -> None:
    # the page compares a block with a later answer of the route as text: another order reads as a change (the board drew every card again)
    _fill(api)
    for url, value in blocks(api.get(CARRYING[page]).text).items():
        assert json.dumps(value) == json.dumps(api.get(url).json()), url


def test_the_blocks_are_not_empty_answers(api: TestClient) -> None:
    """The parity above would also hold for blocks that are all empty: the filled data is in them."""
    _fill(api)
    board = blocks(api.get("/").text)
    assert [s["name"] for s in board["/api/board/states"]["states"]] == ["Open", "Shipped"]
    assert [lane["title"] for lane in board["/api/lanes"]][-1] == "Review"
    assert board["/api/board/labels"]["labels"][0]["name"] == "Urgent"
    assert board["/api/settings/personal"]["show_stop_switch"] is True
    guards = blocks(api.get("/guards").text)
    assert guards["/api/tags/guards"]["tags"][0]["name"] == "guards tag"
    assert [a["name"] for a in guards["/api/actions?purpose=guard"]] == ["A guard action"]
    assert guards["/api/rules/schemas/guard"]["purpose"] == "guard"


def test_the_pages_without_first_data_carry_no_block(api: TestClient) -> None:
    for path in ("/executions", "/agents", "/settings/providers", "/settings/credentials"):
        assert blocks(api.get(path).text) == {}, path


def test_a_block_is_safe_for_a_script_element(api: TestClient) -> None:
    api.post("/api/tags/pipelines", json={"name": "</script><b>&'"}).raise_for_status()
    page = api.get("/pipelines").text
    found = BLOCK.findall(page)
    assert found
    for _url, body in found:
        for char in "<>&'":
            assert char not in body
    assert blocks(page)["/api/tags/pipelines"]["tags"][0]["name"] == "</script><b>&'"
    assert page.count("</script>") == page.count("<script")


def test_the_line_separators_are_escaped_too() -> None:
    from openartifact.web.routes import templates

    written = templates.env.from_string("{{ value|tojson }}").render(value="a\u2028b\u2029c")
    assert "\u2028" not in written and "\u2029" not in written
    assert json.loads(written) == "a\u2028b\u2029c"


def test_the_pages_that_carry_blocks_are_no_store(api: TestClient) -> None:
    for path in CARRYING.values():
        response = api.get(path)
        assert BLOCK.search(response.text), path
        assert response.headers["cache-control"] == "no-store", path


def test_no_block_without_a_sign_in_and_none_for_a_managed_token(
    migrated_settings: Settings,
) -> None:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings)) as anonymous:
        for path in CARRYING.values():
            response = anonymous.get(path, follow_redirects=False)
            assert "data-first-get" not in response.text, path
            assert response.status_code in (302, 303, 307, 401), path
        made = anonymous.post(
            "/api/credentials/internal",
            headers=ADMIN,
            json={"type": "api_access_token", "name": "CI_TOKEN", "description": ""},
        )
        assert made.status_code == 201, made.text
        page = anonymous.get("/", headers={"Authorization": f"Bearer {made.json()['token']}"})
        assert page.status_code == 200
        assert "data-first-get" not in page.text


def test_no_block_holds_a_secret(api: TestClient) -> None:
    made = api.post(
        "/api/credentials/internal",
        json={"type": "api_access_token", "name": "CI_TOKEN", "description": ""},
    )
    assert made.status_code == 201, made.text
    for path in CARRYING.values():
        page = api.get(path).text
        for secret in (TOKEN, made.json()["token"], "k" * 40):
            assert secret not in page, path


def test_a_block_that_cannot_be_read_is_left_out(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openartifact.tasks.service import ArtifactService

    async def broken(self: ArtifactService) -> Any:
        raise RuntimeError("no states today")

    monkeypatch.setattr(ArtifactService, "states", broken)
    found = blocks(api.get("/").text)
    assert "/api/board/states" not in found
    assert "/api/board/labels" in found
