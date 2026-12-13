"""Questions to the user in the browser (ADR-103): a pipeline's *Ask the user* node writes a question, the card shows a "waiting for you" chip live,
the Comments tab shows the question with a reply button. A question of the old form (written before ADR-150: it has no block, see ``_old_form``) opens the
answer window (a form manifest) that starts EMPTY, sends only when the answer and the three entries of the rail are filled, starts a new run there without moving
the card, and stays open with the reason when the start is refused. The window of a question that carries a block is tested in test_ask_the_user_waits.py."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, echo_pipeline, slow_flow, start, wait_executions
from tests.helpers import build_definition, build_pipeline, connect, kind_of, link, node

DASH = "\u2013"  # what an empty rail entry shows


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


def _old_form(database: Path) -> None:
    """Take the block away from every question, as it was before ADR-150 (an open question of such a database): it is answered with a text and a target."""
    with sqlite3.connect(database, timeout=20) as conn:
        conn.execute("UPDATE task_comments SET resume = NULL WHERE kind = 'question'")


def _question(api: httpx.Client, task: dict[str, Any]) -> dict[str, Any]:
    comments = api.get(f"/api/tasks/{task['id']}/comments").json()
    return next(c for c in comments if c["kind"] == "question")


def _chip(board: Board, title: str) -> Any:
    return board.card(title).locator('[data-chip-kind="question"]')


def _window(page: Page) -> Any:
    return page.locator("#answer-modal")


def _rail(window: Any, key: str) -> Any:
    """One of the three entries (Pipeline, Stage, Action) of the rail on the right of the answer window."""
    return window.locator(f'[data-card-field="{key}"]')


def _choose(window: Any, key: str, name: str) -> None:
    """Open the entry's list and take the option with this name (the same popover list as the artifact dialog's rail)."""
    _rail(window, key).click()
    window.locator(".popover:not([hidden]) [role=option]").filter(
        has_text=re.compile(f"^{re.escape(name)}$")
    ).click()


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
    board: Board, api: httpx.Client, database: Path
) -> None:
    task = board.create("Item")
    ask = _ask_flow(api)
    carry = echo_pipeline(api)
    start(api, task, ask)
    wait_executions(api, task, ["done"])
    _old_form(database)
    before = board.stored()["Item"]
    board.open()
    expect(_chip(board, "Item")).to_have_text(
        "waiting for you"
    )  # it is there before the answer, so its going means something
    dialog, window = _open_reply(board)
    expect(window.locator("[data-markdown-view]")).to_contain_text("Apply the change?")
    for key in ("pipeline", "stage", "action"):
        expect(_rail(window, key).locator(f"[data-{key}-value]")).to_have_text(
            DASH
        )  # nothing is preselected, not even where the card stands
    expect(window.locator(".card-nav")).to_have_attribute("data-state", "expanded")
    expect(window.locator("select[data-field-key]")).to_have_count(
        0
    )  # no longer three selects in the form
    send = window.locator("[data-submit]")
    expect(send).to_be_disabled()
    expect(send).to_contain_text("Answer and continue")
    window.locator('textarea[data-field-key="text"]').fill("Yes, apply it.")
    expect(send).to_be_disabled()
    _choose(window, "pipeline", carry["name"])
    expect(_rail(window, "pipeline").locator("[data-pipeline-value]")).to_have_text(carry["name"])
    expect(_rail(window, "stage").locator("[data-stage-value]")).to_have_text(
        DASH
    )  # the stage is the person's to choose
    _choose(window, "stage", "Echo stage")
    expect(send).to_be_disabled()
    _rail(window, "action").click()
    window.locator(".popover:not([hidden]) [role=option]").first.click()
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
    board: Board, api: httpx.Client, database: Path
) -> None:
    task = board.create("Item")
    ask = _ask_flow(api)
    carry = echo_pipeline(api)
    start(api, task, ask)
    wait_executions(api, task, ["done"])
    _old_form(database)
    _, window = _open_reply(board.open())
    window.locator('textarea[data-field-key="text"]').fill("Yes, apply it.")
    _choose(window, "pipeline", carry["name"])
    _choose(window, "stage", "Echo stage")
    _rail(window, "action").click()
    window.locator(".popover:not([hidden]) [role=option]").first.click()
    expect(window.locator("[data-submit]")).to_be_enabled()
    hold = slow_flow(
        api
    )  # the window is filled in first: the run that holds the card must still be going when the answer is sent
    start(api, task, hold)  # the card is being processed now: a start there is refused
    wait_executions(api, task, ["running", "done"])
    window.locator("[data-submit]").click()
    expect(window.locator("[data-form-error]")).to_contain_text("already being processed")
    expect(window).to_be_visible()  # the window stays, with what was typed
    expect(window.locator('textarea[data-field-key="text"]')).to_have_value("Yes, apply it.")
    kinds = [c["kind"] for c in api.get(f"/api/tasks/{task['id']}/comments").json()]
    assert kinds == ["question"], "nothing was stored"
    assert _question(api, task)["answered"] is False


def test_the_rail_of_the_answer_window_collapses_and_opens_again_and_changing_the_pipeline_clears_the_levels_below(
    board: Board, api: httpx.Client, database: Path
) -> None:
    task = board.create("Item")
    ask = _ask_flow(api)
    carry = echo_pipeline(api)
    build_pipeline(api, stages=1, name="Other flow", stage_name="Other stage")
    start(api, task, ask)
    wait_executions(api, task, ["done"])
    _old_form(database)
    _, window = _open_reply(board.open())
    rail = window.locator(".card-nav")
    toggle = rail.locator("[data-card-nav-toggle]")
    expect(rail).to_have_attribute("data-state", "expanded")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    toggle.click()
    expect(rail).to_have_attribute("data-state", "collapsed")  # like the artifact dialog's rail
    expect(toggle).to_have_attribute("aria-expanded", "false")
    toggle.click()
    expect(rail).to_have_attribute("data-state", "expanded")
    _choose(window, "pipeline", carry["name"])
    _choose(window, "stage", "Echo stage")
    _rail(window, "action").click()
    window.locator(".popover:not([hidden]) [role=option]").first.click()
    expect(_rail(window, "action").locator("[data-action-value]")).not_to_have_text(DASH)
    _choose(window, "pipeline", "Other flow")
    for key in ("stage", "action"):
        expect(_rail(window, key).locator(f"[data-{key}-value]")).to_have_text(
            DASH
        )  # a new pipeline clears the levels below
    expect(window.locator("[data-submit]")).to_be_disabled()


def _foot_geometry(rail: Any) -> dict[str, float]:
    """Where the toggle of a rail sits: its bottom edge against the bottom edge of the rail, and the gap to the last entry above it."""
    geometry: dict[str, float] = rail.evaluate(
        """rail => {
            const toggle = rail.querySelector('[data-card-nav-toggle]').getBoundingClientRect();
            const box = rail.getBoundingClientRect();
            const entries = [...rail.querySelectorAll('.card-nav__fields [data-card-field], .card-nav__fields .nav-link')]
                .filter(el => el.getBoundingClientRect().height > 0);
            const last = Math.max(...entries.map(el => el.getBoundingClientRect().bottom));
            return {toRailBottom: box.bottom - toggle.bottom, gapToLastEntry: toggle.top - last, railHeight: box.height};
        }"""
    )
    return geometry


def test_the_toggle_of_the_rail_sits_at_the_bottom_of_the_rail_in_the_answer_window_as_in_the_artifact_dialog(
    board: Board, api: httpx.Client, database: Path
) -> None:
    task = board.create("Item")
    ask = _ask_flow(api)
    start(api, task, ask)
    wait_executions(api, task, ["done"])
    _old_form(database)
    _, window = _open_reply(board.open())
    answer = _foot_geometry(window.locator(".card-nav"))
    # the toggle is at the foot of the rail, with a clear gap under the Action entry (it is not stacked right below it)
    assert answer["toRailBottom"] < 24, answer
    assert answer["gapToLastEntry"] > 40, answer
    window.locator("[data-cancel]").click()
    expect(window).to_be_hidden()
    card = _foot_geometry(board.page.locator("#create-task-modal .card-nav"))
    assert card["toRailBottom"] < 24, card  # the artifact dialog has the same relation
    assert abs(answer["toRailBottom"] - card["toRailBottom"]) < 12, (answer, card)


def test_a_long_question_is_copied_and_expanded_in_the_comments_tab_and_in_the_answer_window(
    board: Board, api: httpx.Client, base_url: str
) -> None:
    """Card #446: a question is a comment, so it has the copy and expand controls, in the tab and in the answer window."""
    long = (
        " ".join(f"word{n}" for n in range(1, 260)) + " END-OF-THE-QUESTION"
    )  # one line of about 2 000 characters: the most a node setting holds
    task = board.create("Item")
    board.open()
    start(api, task, _ask_flow(api, long))
    board.page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=base_url)
    dialog = board.open_card("Item").open_comments()
    row = dialog.comments.locator('.comment[data-comment-kind="question"]')
    row.get_by_role("button", name="Expand").click()
    reader = board.page.locator("#reader-modal")
    expect(reader.locator("[data-reader-body]")).to_contain_text("END-OF-THE-QUESTION")
    board.page.keyboard.press("Escape")
    expect(reader).to_be_hidden()
    row.get_by_role("button", name="Copy").click()
    assert board.page.evaluate("navigator.clipboard.readText()") == long
    row.locator("[data-comment-reply]").click()
    window = board.page.locator(
        "#reply-modal"
    )  # a question that carries a block (ADR-150) opens the reply window
    expect(window).to_be_visible()
    view = window.locator(".copy-host:has([data-markdown-view])")
    view.get_by_role("button", name="Copy").click()
    assert board.page.evaluate("navigator.clipboard.readText()") == long
    view.get_by_role("button", name="Expand").click()
    expect(reader.locator("[data-reader-body]")).to_contain_text("END-OF-THE-QUESTION")
