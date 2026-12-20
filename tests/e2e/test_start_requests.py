"""What the pages ask for when they start: the board asks for its cards once (the stream that opens next does not ask again), and the editor asks for
its graph while the node kinds are still on their way."""

from __future__ import annotations

import re
from urllib.parse import urlparse

import httpx
from playwright.sync_api import Page, Route, expect

from tests.e2e.helpers import Board, eventually
from tests.helpers import connect, graph_url, kind_of, node, post


def test_the_board_asks_for_its_cards_and_settings_once_at_start(board: Board) -> None:
    board.create("First card")
    asked: list[str] = []
    board.page.on("request", lambda request: asked.append(urlparse(request.url).path))
    board.open()
    expect(board.card("First card")).to_be_visible()
    # the stream has opened once the page asks for what only that first open asks for
    eventually(lambda: "/api/board/lane-header" in asked, True, page=board.page)
    # nothing is awaited for a request that must NOT come: a second ask of the start would have been sent within this time
    board.page.wait_for_timeout(1000)
    for path in ("/api/tasks", "/api/board/states", "/api/board/labels", "/api/board/sort"):
        assert asked.count(path) == 1, f"{path} was asked for {asked.count(path)} times at start"


def test_the_editor_asks_for_its_graph_while_the_node_kinds_are_on_their_way(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = api.post("/api/actions", json={"name": "Early"}).json()
    held: list[Route] = []
    page.route("**/api/node-types/overlay", lambda route: held.append(route))
    asked: list[str] = []
    page.on("request", lambda request: asked.append(urlparse(request.url).path))
    page.goto(f"{base_url}/actions/{action['slug']}", wait_until="commit")
    # the kinds are held back: the graph is asked for anyway (a start that waits for the kinds never gets here)
    eventually(lambda: f"/api/actions/{action['id']}" in asked, True, page=page)
    assert len(held) == 1, "the request of the node kinds was held back"
    held[0].continue_()
    expect(page.locator(".ge-node--trigger")).to_be_visible()
    assert asked.count(f"/api/actions/{action['id']}") == 1, (
        "the graph is asked for once, not again by the editor's first load"
    )


def test_the_editor_draws_the_graph_before_the_contracts_of_its_actions_have_come(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition = post(api, "/api/actions", name="Greet")
    api.patch(
        f"{graph_url(definition)}/nodes/{kind_of(api, definition, 'trigger')['id']}",
        json={"config": {"inputs": [{"name": "who", "type": "text", "required": True}]}},
    ).raise_for_status()
    pipeline = post(api, "/api/pipelines", name="Flow")
    stage = node(api, pipeline, "stage", name="Stage")
    connect(api, pipeline, kind_of(api, pipeline, "trigger"), "out", stage, "start")
    placed = node(api, pipeline, "action", stage_id=stage["id"], x=24, y=48)
    api.patch(
        f"{graph_url(pipeline)}/nodes/{placed['id']}", json={"definition_id": definition["id"]}
    ).raise_for_status()
    held: list[Route] = []
    page.route("**/api/pipelines/*/contracts", lambda route: held.append(route))
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    # the contracts (one request for all the actions of the graph) only feed the lists of the inputs window: the nodes are there while they are on their way
    expect(page.locator(f'.ge-node[data-node-id="{placed["id"]}"]')).to_be_visible()
    eventually(lambda: len(held), 1, page=page)
    held[0].continue_()
    page.locator(f'.ge-node[data-node-id="{placed["id"]}"]').click(
        button="right", position={"x": 30, "y": 5}
    )
    page.get_by_role("menuitem", name="Settings").click()
    expect(page.locator("#node-modal").get_by_label(re.compile(r"^who"))).to_be_visible()
