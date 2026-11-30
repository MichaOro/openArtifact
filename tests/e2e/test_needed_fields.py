"""The card fields a pipeline needs, in the rail of the artifact dialog (ADR-116, addendum 3): the block between Pipeline and Stage lists them,
typing a value writes the card field, and Start is greyed with its reason while a required one is empty."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import expect

from tests.agent_support import make_agent
from tests.e2e.helpers import Board, eventually
from tests.test_agent_node import _flow

FIELDS = [
    {"name": "repository", "label": "Repository", "kind": "text", "max_length": 200},
    {"name": "branch", "label": "Branch", "kind": "text", "max_length": 100},
]
EXTERNAL = {
    "runtime": "claude_code",
    "ext_provider": "anthropic",
    "ext_secret": "ANTHROPIC_KEY",
    "model": "sonnet",
    "push": False,
}


def _pipeline(api: httpx.Client, **settings: Any) -> dict[str, Any]:
    api.put("/api/artifact-fields", json={"fields": FIELDS}).raise_for_status()
    return _flow(api, make_agent(api, **EXTERNAL, **settings))  # type: ignore[arg-type]


def _fields_of(board: Board, task: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = board.api.get(f"/api/tasks/{task['id']}").json()["fields"]
    return result


def test_the_block_lists_the_needed_fields_and_typing_a_value_enables_start(board: Board) -> None:
    _pipeline(board.api, repo="${card.repository}", base="${card.branch}")
    task = board.create("Review")
    board.open()
    dialog = board.open_card("Review")
    run = dialog.root.locator('[data-card-action="run"]')
    rail = dialog.root.locator("[data-card-nav]")
    block = rail.locator("[data-nav-group=needed]")
    expect(block).to_be_visible()
    # between Pipeline and Stage
    order = rail.evaluate(
        "(rail) => [...rail.querySelectorAll('[data-card-field=pipeline],[data-nav-group=needed],[data-card-field=stage]')]"
        ".map((el) => el.dataset.cardField || el.dataset.navGroup)"
    )
    assert order == ["pipeline", "needed", "stage"]

    # Start is greyed (and stays focusable) with the reason as its tooltip
    expect(run).to_have_attribute("aria-disabled", "true")
    run.hover()
    expect(dialog.root.locator("[role=tooltip]:visible")).to_have_text(
        "The card has no value for repository"
    )

    if rail.get_attribute("data-state") != "expanded":
        rail.locator("[data-card-nav-toggle]").click()
    block.locator("[data-nav-group-toggle]").click()
    items = block.locator(".card-field")
    expect(items.locator(".card-field__label")).to_have_text(
        ["Repository (required)", "Branch (optional)"]
    )
    repository = block.locator("#card-field-needed-repository")
    repository.fill("https://github.com/acme/site")
    repository.press("Enter")
    eventually(lambda: _fields_of(board, task), {"repository": "https://github.com/acme/site"})
    expect(run).to_have_attribute("aria-disabled", "false")  # the optional branch stays empty

    repository.fill("")
    repository.press("Enter")
    expect(run).to_have_attribute("aria-disabled", "true")


def test_a_pipeline_that_needs_no_field_shows_no_block_and_starts_as_before(board: Board) -> None:
    _pipeline(board.api, repo="https://github.com/acme/site")
    board.create("Review")
    board.open()
    dialog = board.open_card("Review")
    expect(dialog.root.locator("[data-nav-group=needed]")).to_be_hidden()
    expect(dialog.root.locator('[data-card-action="run"]')).to_have_attribute(
        "aria-disabled", "false"
    )


def test_a_needed_field_the_artifact_does_not_have_is_named_and_stops_the_start(
    board: Board,
) -> None:
    _pipeline(board.api, repo="${card.mco}")  # the artifact has repository and branch, not mco
    board.create("Review")
    board.open()
    dialog = board.open_card("Review")
    run = dialog.root.locator('[data-card-action="run"]')
    expect(run).to_have_attribute("aria-disabled", "true")
    run.hover()
    expect(dialog.root.locator("[role=tooltip]:visible")).to_have_text(
        "The artifact has no field mco"
    )
    rail = dialog.root.locator("[data-card-nav]")
    if rail.get_attribute("data-state") != "expanded":
        rail.locator("[data-card-nav-toggle]").click()
    rail.locator("[data-nav-group=needed] [data-nav-group-toggle]").click()
    expect(rail.locator("[data-nav-group=needed] .card-field__error")).to_contain_text(
        'The artifact has no field "mco"'
    )
