"""Questions to the user in the browser (ADR-103): a pipeline's *Ask the user* node writes a question, the card shows a "waiting for you" chip live,
the Comments tab shows the question with a reply button, and the answer window (a form manifest) starts EMPTY, sends only when the answer and the
three pickers are filled, starts a new run there without moving the card, and stays open with the reason when the start is refused."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, echo_pipeline, slow_flow, start, wait_executions
from tests.helpers import build_definition, build_pipeline, connect, kind_of, link, node


def _ask_flow(api: httpx.Client, text: str = "Apply the change?") -> dict[str, Any]:
    """A pipeline with one stage whose action is the Artifact node *Ask the user*."""
    pipeline = build_pipeline(api, stages=1, name="Review flow", stage_name="Review stage")
    definition = build_definition(api, "Ask", output=None, fail_enabled=True)
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    ask = node(
        api,
        definition,
        "artifact",
        name="ask",
        config={"operation": "Ask the user", "text": text},
    )
    connect(api, definition, trigger, "out", ask, "in")
    connect(api, definition, ask, "pass", output, "pass")
    connect(api, definition, ask, "fail", output, "fail")
    link(api, pipeline, pipeline["stages"][0][1], definition)
    return pipeline


def _question(api: httpx.Client, task: dict[str, Any]) -> dict[str, Any]:
    comments = api.get(f"/api/tasks/{task['id']}/comments").json()
    return next(c for c in comments if c["kind"] == "question")


def _chip(board: Board, title: str) -> Any:
    return board.card(title).locator('[data-chip-kind="question"]')


def _window(page: Page) -> Any:
    return page.locator("#answer-modal")


def _open_reply(board: Board) -> tuple[Any, Any]:
    """The artifact dialog on its Comments tab and the answer window opened by the reply button of the question."""
    dialog = board.open_card("Item").open_comments()
    reply = dialog.comments.locator('.comment[data-comment-kind="question"] [data-comment-reply]')
    expect(reply).to_be_visible()
    reply.click()
    window = _window(board.page)
    expect(window).to_be_visible()
    return dialog, window


def test_a_question_shows_the_waiting_chip_live_and_the_reply_button_in_the_comments_tab(
    board: Board, api: httpx.Client
) -> None:
    task = board.create("Item")
    ask = _ask_flow(api)
    board.open()
    expect(_chip(board, "Item")).to_have_count(0)
    start(api, task, ask)  # the run writes the question: the chip arrives by itself
    expect(_chip(board, "Item")).to_have_text("waiting for you")
    expect(_chip(board, "Item")).to_have_attribute("data-tone", "yellow")
    dialog = board.open_card("Item").open_comments()
    row = dialog.comments.locator('.comment[data-comment-kind="question"]')
    expect(row).to_contain_text("Apply the change?")
    expect(row.locator("[data-comment-tag]")).to_have_text("Question")
    reply = row.locator("[data-comment-reply]")
    expect(reply).to_have_attribute("title", "Reply")
    expect(reply.locator("svg")).to_have_count(1)


def test_the_answer_window_starts_empty_and_sends_only_when_everything_is_filled_in(
    board: Board, api: httpx.Client
) -> None:
    task = board.create("Item")
    ask = _ask_flow(api)
    carry = echo_pipeline(api)
    start(api, task, ask)
    wait_executions(api, task, ["done"])
    before = board.stored()["Item"]
    board.open()
    expect(_chip(board, "Item")).to_have_text(
        "waiting for you"
    )  # it is there before the answer, so its going means something
    dialog, window = _open_reply(board)
    expect(window.locator("[data-markdown-view]")).to_contain_text("Apply the change?")
    pickers = {
        key: window.locator(f'select[data-field-key="{key}"]')
        for key in ("pipeline", "stage", "action")
    }
    for picker in pickers.values():
        expect(picker).to_have_value("")  # nothing is preselected, not even where the card stands
    send = window.locator("[data-submit]")
    expect(send).to_be_disabled()
    expect(send).to_contain_text("Answer and continue")
    window.locator('textarea[data-field-key="text"]').fill("Yes, apply it.")
    expect(send).to_be_disabled()
    pickers["pipeline"].select_option(label=carry["name"])
    expect(pickers["stage"].locator("option")).to_have_count(2)  # "Choose …" and the stage
    pickers["stage"].select_option(label="Echo stage")
    expect(send).to_be_disabled()
    pickers["action"].select_option(index=1)
    expect(send).to_be_enabled()
    send.click()
    expect(window).to_be_hidden()
    wait_executions(api, task, ["done", "done"])
    expect(_chip(board, "Item")).to_have_count(0)  # answered: the chip goes
    after = board.stored()["Item"]
    for key in ("status", "position", "pipeline_id", "stage_id", "action_id"):
        assert after[key] == before[key], f"the card keeps its {key}"
    comments = api.get(f"/api/tasks/{task['id']}/comments").json()
    assert [(c["kind"], c["body"]) for c in comments] == [
        ("question", "Apply the change?"),
        ("answer", "Yes, apply it."),
    ]
    expect(
        dialog.comments.locator('.comment[data-comment-kind="answer"] [data-comment-tag]')
    ).to_have_text("Answer")
    expect(dialog.comments.locator("[data-comment-reply]:visible")).to_have_count(0)


def test_a_refused_start_keeps_the_window_open_with_the_reason_and_stores_nothing(
    board: Board, api: httpx.Client
) -> None:
    task = board.create("Item")
    ask = _ask_flow(api)
    carry = echo_pipeline(api)
    start(api, task, ask)
    wait_executions(api, task, ["done"])
    _, window = _open_reply(board.open())
    hold = slow_flow(api)
    start(api, task, hold)  # the card is being processed now: a start there is refused
    wait_executions(api, task, ["running", "done"])
    window.locator('textarea[data-field-key="text"]').fill("Yes, apply it.")
    window.locator('select[data-field-key="pipeline"]').select_option(label=carry["name"])
    window.locator('select[data-field-key="stage"]').select_option(label="Echo stage")
    window.locator('select[data-field-key="action"]').select_option(index=1)
    window.locator("[data-submit]").click()
    expect(window.locator("[data-form-error]")).to_contain_text("already being processed")
    expect(window).to_be_visible()  # the window stays, with what was typed
    expect(window.locator('textarea[data-field-key="text"]')).to_have_value("Yes, apply it.")
    kinds = [c["kind"] for c in api.get(f"/api/tasks/{task['id']}/comments").json()]
    assert kinds == ["question"], "nothing was stored"
    assert _question(api, task)["answered"] is False
