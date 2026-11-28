"""The yes/no question in the browser (ADR-105): the Artifact node's *Ask yes or no* ends its run and writes a question, the card shows the "waiting for
you" chip, the reply button opens a small window with Reject and Approve (no rail, no Pipeline, Stage or Action), and the decision starts a NEW run of the same
pipeline after the node: Approve takes one branch, Reject the other, the nodes before the question do not run again. A pipeline that no longer has the node
refuses the decision and the question stays open."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, start, wait_executions
from tests.helpers import graph_url
from tests.test_approval import _review_pipeline


def _comments(api: httpx.Client, task: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = api.get(f"/api/tasks/{task['id']}/comments").json()
    return found


def _chip(board: Board, title: str) -> Any:
    return board.card(title).locator('[data-chip-kind="question"]')


def _window(page: Page) -> Any:
    return page.locator("#approval-modal")


def _open_reply(board: Board) -> tuple[Any, Any]:
    """The artifact dialog on its Comments tab and the approval window opened by the reply button of the yes/no question."""
    dialog = board.open_card("Item").open_comments()
    reply = dialog.comments.locator('.comment[data-comment-kind="question"] [data-comment-reply]')
    expect(reply).to_be_visible()
    reply.click()
    window = _window(board.page)
    expect(window).to_be_visible()
    return dialog, window


def _asked(board: Board, api: httpx.Client) -> tuple[dict[str, Any], dict[str, Any]]:
    task = board.create("Item")
    api.post(f"/api/tasks/{task['id']}/comments", json={"body": "seed note"}).raise_for_status()
    pipeline = _review_pipeline(api)
    start(api, task, pipeline)
    wait_executions(api, task, ["done"])
    return task, pipeline


def test_the_window_has_reject_and_approve_and_no_target_and_approving_takes_the_yes_branch(
    board: Board, api: httpx.Client
) -> None:
    task, _ = _asked(board, api)
    names = [c["body"] for c in _comments(api, task) if c["kind"] == "comment"]
    assert names == ["seed note"], (
        "the run ended at the question: B, C and the second stage did not run"
    )
    board.open()
    expect(_chip(board, "Item")).to_have_text("waiting for you")
    dialog, window = _open_reply(board)
    expect(window.locator("[data-markdown-view]")).to_contain_text("Ship Item?")
    expect(window.locator(".card-nav")).to_have_count(
        0
    )  # no Pipeline, Stage or Action: the run goes on in the pipeline that asked
    expect(window.locator("[data-card-field]")).to_have_count(0)
    approve = window.locator("[data-submit]")
    reject = window.locator("[data-submit-secondary]")
    expect(approve).to_have_text("Approve")
    expect(reject).to_have_text("Reject")
    expect(approve).to_be_enabled()  # the note is optional: both buttons work at once
    expect(reject).to_be_enabled()
    window.locator('textarea[data-field-key="text"]').fill("ship it")
    approve.click()
    expect(window).to_be_hidden()
    wait_executions(api, task, ["done", "done"])
    expect(_chip(board, "Item")).to_have_count(0)  # decided: the chip goes
    comments = _comments(api, task)
    bodies = [c["body"] for c in comments if c["kind"] == "comment"]
    assert (
        any(b.startswith("B ran.") for b in bodies) and "C ran" not in bodies and "D ran" in bodies
    )
    assert "seed note" in next(b for b in bodies if b.startswith("B ran.")), (
        "B read the result of the node before the question, put back by the answer"
    )
    answer = next(c for c in comments if c["kind"] == "answer")
    assert (answer["decision"], answer["body"]) == ("approved", "ship it")
    expect(
        dialog.comments.locator('.comment[data-comment-kind="answer"] [data-comment-tag]')
    ).to_have_text("Approved")
    expect(dialog.comments.locator("[data-comment-reply]:visible")).to_have_count(0)


def test_rejecting_takes_the_other_branch(board: Board, api: httpx.Client) -> None:
    task, _ = _asked(board, api)
    _, window = _open_reply(board.open())
    window.locator("[data-submit-secondary]").click()
    expect(window).to_be_hidden()
    wait_executions(api, task, ["done", "done"])
    comments = _comments(api, task)
    bodies = [c["body"] for c in comments if c["kind"] == "comment"]
    assert "C ran" in bodies and not any(b.startswith("B ran.") for b in bodies)
    answer = next(c for c in comments if c["kind"] == "answer")
    assert (answer["decision"], answer["body"]) == ("rejected", "Rejected")


def test_a_pipeline_without_the_node_refuses_the_decision_and_the_question_stays_open(
    board: Board, api: httpx.Client
) -> None:
    task, pipeline = _asked(board, api)
    graph = api.get(graph_url(pipeline)).json()
    action = next(n for n in graph["nodes"] if n["id"] == pipeline["stages"][0][1]["id"])
    used = action["definition_id"]
    asking = next(n for n in api.get(f"/api/actions/{used}").json()["nodes"] if n["name"] == "Ask")
    api.delete(f"/api/actions/{used}/nodes/{asking['id']}").raise_for_status()
    board.open()
    _, window = _open_reply(board)
    window.locator("[data-submit]").click()
    expect(window.locator("[data-form-error]")).to_contain_text("no longer has the node")
    expect(window).to_be_visible()  # the window stays with the reason
    kinds = [c["kind"] for c in _comments(api, task)]
    assert kinds == ["comment", "question"], "nothing was stored"
    expect(_chip(board, "Item")).to_have_text("waiting for you")
