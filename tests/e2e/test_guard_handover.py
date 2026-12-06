"""The guard consequence *Ask the user* in the browser (ADR-110, card #187): the guard editor offers it (no longer greyed as work in progress), a run that
a guard stopped shows the yes/no question on the card, Approve starts a new run that goes on with the next stage and ends done, Reject stores the answer
and starts nothing. The owner's decisions of 2026-11-28 are in ``tests/test_guard_handover.py``."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, start, wait_executions
from tests.test_guard_handover import GUARD_NAME, _handover_guard, _pipeline, attach_guard


def _stopped(board: Board, api: httpx.Client) -> dict[str, Any]:
    """A card whose run a guard stopped once the review action had passed (the question stands on the card)."""
    task = board.create("Item")
    pipeline = _pipeline(api)
    attach_guard(api, _handover_guard(api), pipeline, "action", pipeline["stages"][0][1]["id"])
    start(api, task, pipeline)
    wait_executions(api, task, ["stopped"])
    return task


def _comments(api: httpx.Client, task: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = api.get(f"/api/tasks/{task['id']}/comments").json()
    return found


def _open_reply(board: Board) -> Any:
    """The approval window opened by the reply button of the question the guard wrote."""
    dialog = board.open_card("Item").open_comments()
    reply = dialog.comments.locator('.comment[data-comment-kind="question"] [data-comment-reply]')
    expect(reply).to_be_visible()
    reply.click()
    window = board.page.locator("#approval-modal")
    expect(window).to_be_visible()
    return window


def test_the_guard_editor_offers_the_consequences_ask_the_user_and_notify_both_built(
    page: Page, base_url: str
) -> None:
    page.goto(f"{base_url}/guards")
    page.get_by_role("button", name="New guard").click()
    window = page.locator("#guard-modal")
    consequence = window.locator("[data-field-key=consequence]")
    ask = consequence.locator("option", has_text="Ask the user")
    expect(ask).to_have_text("Ask the user")  # not "Ask the user | WIP": it is built
    expect(ask).to_be_enabled()
    notify = consequence.locator("option", has_text="Notify")
    expect(notify).to_have_text("Notify")  # not "Notify | WIP" either
    expect(notify).to_be_enabled()
    consequence.select_option("notify")
    expect(consequence).to_have_value("notify")
    consequence.select_option("handover")
    expect(consequence).to_have_value("handover")


def test_the_question_of_a_guard_stands_on_the_card_and_approving_goes_on_with_the_next_stage(
    board: Board, api: httpx.Client
) -> None:
    task = _stopped(board, api)
    board.open()
    expect(board.card("Item").locator('[data-chip-kind="question"]')).to_have_text(
        "waiting for you"
    )
    window = _open_reply(board)
    # the question says who asks and names the condition that held with its limit (the owner's decision of 2026-11-28)
    expect(window.locator("[data-markdown-view]")).to_contain_text(
        f'Guard "{GUARD_NAME}" stopped the run'
    )
    expect(window.locator("[data-markdown-view]")).to_contain_text(
        "Rounds of the scope is 1 (limit: at least 1)"
    )
    expect(window.locator(".card-nav")).to_have_count(
        0
    )  # no Pipeline, Stage or Action: the run goes on where it was stopped
    window.locator("[data-submit]").click()
    expect(window).to_be_hidden()
    wait_executions(api, task, ["done", "stopped"])
    bodies = [c["body"] for c in _comments(api, task) if c["kind"] == "comment"]
    assert bodies.count("Stage two ran") == 1
    assert sum("Note ran" in b for b in bodies) == 1  # the action that had passed did not run again
    expect(board.card("Item").locator('[data-chip-kind="question"]')).to_have_count(0)


def test_rejecting_the_question_of_a_guard_starts_nothing(board: Board, api: httpx.Client) -> None:
    task = _stopped(board, api)
    board.open()
    window = _open_reply(board)
    window.locator('textarea[data-field-key="text"]').fill("not now")
    window.locator("[data-submit-secondary]").click()
    expect(window).to_be_hidden()
    answers = [c for c in _comments(api, task) if c["kind"] == "answer"]
    assert [(a["decision"], a["body"]) for a in answers] == [("rejected", "not now")]
    assert [
        e["status"] for e in api.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    ] == ["stopped"]  # no new run
    expect(board.card("Item").locator('[data-chip-kind="question"]')).to_have_count(0)
