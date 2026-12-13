"""The free-text question in the browser (ADR-150): the Artifact node's *Ask the user* ends its run and writes a question, the card shows the "waiting for you"
chip, the reply button opens a small window with the answer and one button *Answer* (no rail, no Pipeline, Stage or Action), and the answer starts a NEW run of
the same pipeline that goes on from the node with the text as its result. A pipeline that no longer has the node refuses the answer and the question stays open."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, start, wait_executions
from tests.helpers import graph_url
from tests.test_ask_the_user_waits import _ask_pipeline


def _comments(api: httpx.Client, task: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = api.get(f"/api/tasks/{task['id']}/comments").json()
    return found


def _chip(board: Board, title: str) -> Any:
    return board.card(title).locator('[data-chip-kind="question"]')


def _window(page: Page) -> Any:
    return page.locator("#reply-modal")


def _open_reply(board: Board) -> tuple[Any, Any]:
    """The artifact dialog on its Comments tab and the reply window opened by the reply button of the question."""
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
    pipeline = _ask_pipeline(api)
    start(api, task, pipeline)
    wait_executions(api, task, ["done"])
    return task, pipeline


def test_the_window_has_the_answer_and_one_button_and_no_target_and_the_answer_carries_on(
    board: Board, api: httpx.Client
) -> None:
    task, _ = _asked(board, api)
    names = [c["body"] for c in _comments(api, task) if c["kind"] == "comment"]
    assert names == ["seed note"], (
        "the run ended at the question: Then and the second stage did not run"
    )
    board.open()
    expect(_chip(board, "Item")).to_have_text("waiting for you")
    dialog, window = _open_reply(board)
    expect(window.locator("[data-markdown-view]")).to_contain_text("Which way for Item?")
    expect(window.locator(".card-nav")).to_have_count(
        0
    )  # no Pipeline, Stage or Action: the run goes on in the pipeline that asked
    expect(window.locator("[data-card-field]")).to_have_count(0)
    send = window.locator("[data-submit]")
    expect(send).to_have_text("Answer")
    expect(
        window.locator("[data-submit-secondary]")
    ).to_be_hidden()  # one button, no second decision
    expect(send).to_be_disabled()  # the answer is required
    window.locator('textarea[data-field-key="text"]').fill("the second way")
    expect(send).to_be_enabled()
    send.click()
    expect(window).to_be_hidden()
    wait_executions(api, task, ["done", "done"])
    expect(_chip(board, "Item")).to_have_count(0)  # answered: the chip goes
    comments = _comments(api, task)
    bodies = [c["body"] for c in comments if c["kind"] == "comment"]
    then = next(b for b in bodies if b.startswith("Then ran."))
    assert "seed note" in then, (
        "Then read the result of the node before the question, put back by the answer"
    )
    assert "answer: the second way / text: the second way" in then
    assert "Second stage ran" in bodies, "the chain went on after the action that asked"
    answer = next(c for c in comments if c["kind"] == "answer")
    assert (answer["decision"], answer["body"]) == (None, "the second way")
    expect(
        dialog.comments.locator('.comment[data-comment-kind="answer"] [data-comment-tag]')
    ).to_have_text("Answer")
    expect(dialog.comments.locator("[data-comment-reply]:visible")).to_have_count(0)


def test_a_pipeline_without_the_node_refuses_the_answer_and_the_question_stays_open(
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
    window.locator('textarea[data-field-key="text"]').fill("go on")
    window.locator("[data-submit]").click()
    expect(window.locator("[data-form-error]")).to_contain_text("no longer has the node")
    expect(window).to_be_visible()  # the window stays with the reason and what was typed
    expect(window.locator('textarea[data-field-key="text"]')).to_have_value("go on")
    kinds = [c["kind"] for c in _comments(api, task)]
    assert kinds == ["comment", "question"], "nothing was stored"
    expect(_chip(board, "Item")).to_have_text("waiting for you")
