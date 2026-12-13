"""A card that waits for its children in the browser (ADR-182): the board shows a chip "waiting for children" live while the card waits and takes it away when
the card goes on, the card window says how far the children are in its row of labels, and the history says in words how the wake went. Everything is built
from the parts of the product: a pipeline with the node Wait for children, and a child pipeline that moves its card to a done lane and wakes the parent."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import expect

from tests.e2e.helpers import Board, eventually, start, wait_executions
from tests.helpers import build_definition, build_pipeline, connect, kind_of, link, node

TITLE = "Waits for its children: 0 of 1 are done"


def _flow(api: httpx.Client, name: str, *steps: tuple[str, str, dict[str, Any]]) -> dict[str, Any]:
    """A pipeline with one stage whose action runs the given nodes one after the other: (kind, name, config)."""
    pipeline = build_pipeline(api, stages=1, name=f"{name} flow", stage_name=f"{name} stage")
    definition = build_definition(api, name, output=None, fail_enabled=True)
    source, port = kind_of(api, definition, "trigger"), "out"
    output = kind_of(api, definition, "output")
    for kind, label, config in steps:
        made = node(api, definition, kind, name=label, config=config)
        connect(api, definition, source, port, made, "in")
        source, port = made, "pass"
    connect(api, definition, source, port, output, "pass")
    link(api, pipeline, pipeline["stages"][0][1], definition)
    return pipeline


def _chip(board: Board, title: str) -> Any:
    return board.card(title).locator('[data-chip-kind="waiting-children"]')


def _went_on(api: httpx.Client, card: dict[str, Any]) -> bool:
    """Whether the history of the card holds the entry of a wake that continued it."""
    entries = api.get(f"/api/tasks/{card['id']}/activity", params={"limit": 50}).json()["items"]
    return any(e["kind"] == "wake" and e["data"].get("outcome") == "continued" for e in entries)


def test_the_chip_follows_the_waiting_of_a_card_and_the_window_and_the_history_say_it_in_words(
    board: Board, api: httpx.Client
) -> None:
    api.put(
        "/api/lanes/done/rules", json={"rules": [{"action": "phase", "params": {"phase": "done"}}]}
    ).raise_for_status()
    parent = board.create("Parent")
    child = board.create("Kid", parent_id=parent["id"])
    waiting = _flow(
        api,
        "Wait",
        ("wait_children", "Wait", {}),
        ("artifact", "After", {"operation": "Add comment", "text": "went on"}),
    )
    finishing = _flow(
        api,
        "Finish",
        ("artifact", "Done", {"operator": "Update", "object": "Lane", "value": "done"}),
        ("artifact", "Tell", {"operator": "Wake", "object": "Parent"}),
    )
    board.open()
    expect(_chip(board, "Parent")).to_have_count(0)
    start(api, parent, waiting)  # the run parks the card: the chip arrives by itself
    expect(_chip(board, "Parent")).to_have_text("waiting for children")
    expect(_chip(board, "Parent")).to_have_attribute("data-tone", "blue")
    expect(_chip(board, "Parent")).to_have_attribute("title", TITLE)
    dialog = board.open_card("Parent")
    expect(dialog.root.locator("[data-view-labels]")).to_contain_text(TITLE)
    dialog.root.locator("[data-modal-close]").first.click()

    start(api, child, finishing)  # the child moves itself to the done lane and wakes the parent
    wait_executions(api, parent, ["done", "done"])
    # the entry of the wake is written when the start of the continuation has returned (CardWakes._noted), which the run it started need not wait for: the
    # executions can be done before it is there, and a history asked for before it is committed is a list without it
    eventually(lambda: _went_on(api, parent), True, timeout=15)
    expect(_chip(board, "Parent")).to_have_count(
        0
    )  # the card went on: the chip is gone without a reload
    texts = board.open_card("Parent").open_history().events.locator(".history-event__text")
    expect(
        texts.filter(has_text=f"went on after #{child['number']} woke it: 1 of 1 children are done")
    ).to_have_count(1)
