"""Watching a card in the browser: the switch on the card and its small window of types, the box that a change of a chosen type shows (with a
click that opens the card's history), the user's own changes that show nothing, and what was missed while no page was open: a compact overview
grouped by card that stays until it is closed, a click on a card that goes to its history, and acknowledged ones that are gone."""

from __future__ import annotations

import httpx
from playwright.sync_api import expect

from tests.e2e.helpers import Board, echo_pipeline, start

HOST = "[data-notifications]"
NOTICE = "[data-notice]"
MISSED = "[data-notice-missed]"
SHIP = {
    "type": "group",
    "mode": "all",
    "items": [{"type": "condition", "field": "title", "op": "contains", "value": "ship"}],
}


def _ship_rule(board: Board) -> None:
    """A lane rule: a card of the backlog whose title says ship goes to Done (an actor that is not the user)."""
    done = board.lane_id("done")
    board.api.put(
        "/api/lanes/backlog/rules",
        json={
            "rules": [
                {
                    "name": "Ship it",
                    "when": SHIP,
                    "actions": [{"action": "move", "params": {"lane_id": done}}],
                }
            ]
        },
    ).raise_for_status()


def _watch(board: Board, task: dict, *types: str) -> None:  # type: ignore[type-arg]
    board.api.put(f"/api/tasks/{task['id']}/watch", json={"types": list(types)}).raise_for_status()


def _stream_open(board: Board) -> None:
    expect(board.page.locator(f"{HOST}[data-open]")).to_be_attached()


def _missed_total(api: httpx.Client) -> int:
    return int(api.get("/api/notifications/missed").json()["total"])


# ── the switch and its window ─────────────────────────────────────────


def test_watching_a_card_opens_a_small_window_of_types_with_the_usual_ones_chosen(
    board: Board,
) -> None:
    task = board.create("Report")
    board.open()
    dialog = board.open_card("Report")
    entry = dialog.root.locator('[data-card-action="watch"]')
    expect(entry).to_have_attribute("aria-pressed", "false")
    expect(entry.locator(".nav-link__label")).to_have_text("Watch card")
    entry.click()
    window = board.page.locator("#watch-modal")
    expect(window).to_be_visible()
    expect(window.locator(".modal__title")).to_have_text(f"Watch card #{task['number']}")
    types = window.locator("[data-watch-type]")
    expect(types).to_have_count(12)
    chosen = [
        t
        for t in window.locator("[data-watch-type] input").evaluate_all(
            "els => els.filter(e => e.checked).map(e => e.name)"
        )
    ]
    assert chosen == ["run", "lane", "comment", "archived"]
    assert (
        "rule" not in " ".join(types.all_inner_texts()).lower()
    )  # a rule that was executed hangs on the rule, not on the card
    expect(window.get_by_role("button", name="Stop watching")).to_be_hidden()
    board.page.keyboard.press("Escape")
    expect(window).to_be_hidden()
    assert (
        board.api.get(f"/api/tasks/{task['id']}/watch").json()["watching"] is False
    )  # closing is not watching


def test_the_window_saves_the_chosen_types_the_switch_shows_watching_and_the_window_can_stop_it(
    board: Board,
) -> None:
    task = board.create("Report")
    board.open()
    dialog = board.open_card("Report")
    entry = dialog.root.locator('[data-card-action="watch"]')
    entry.click()
    window = board.page.locator("#watch-modal")
    for kind in ("run", "lane", "comment", "archived"):  # none chosen: nothing to save
        window.locator(f'[data-watch-type="{kind}"] input').uncheck()
    expect(window.get_by_role("button", name="Watch", exact=True)).to_be_disabled()
    expect(window.locator("[data-form-error]")).to_have_text("Choose at least one type.")
    window.locator('[data-watch-type="state"] input').check()
    window.locator('[data-watch-type="guard"] input').check()
    window.get_by_role("button", name="Watch", exact=True).click()
    expect(window).to_be_hidden()
    expect(entry).to_have_attribute("aria-pressed", "true")
    expect(entry.locator(".nav-link__label")).to_have_text("Watching")
    assert board.api.get(f"/api/tasks/{task['id']}/watch").json()["types"] == ["state", "guard"]

    entry.click()
    expect(window.locator('[data-watch-type="state"] input')).to_be_checked()
    expect(window.locator('[data-watch-type="lane"] input')).not_to_be_checked()
    window.get_by_role("button", name="Stop watching").click()
    expect(window).to_be_hidden()
    expect(entry).to_have_attribute("aria-pressed", "false")
    assert board.api.get(f"/api/tasks/{task['id']}/watch").json()["watching"] is False


def test_the_switch_is_there_again_when_the_card_is_opened_later(board: Board) -> None:
    task = board.create("Report")
    _watch(board, task, "lane")
    board.open()
    dialog = board.open_card("Report")
    expect(dialog.root.locator('[data-card-action="watch"]')).to_have_attribute(
        "aria-pressed", "true"
    )


# ── a box for a change of a chosen type ───────────────────────────────


def test_a_change_by_a_rule_of_a_chosen_type_shows_a_box_and_a_click_opens_the_history_of_the_card(
    board: Board,
) -> None:
    _ship_rule(board)
    task = board.create("Report")
    _watch(board, task, "lane")
    board.open()
    _stream_open(board)
    board.patch(task, title="Ship the report")  # the user renames it; the lane rule moves it
    box = board.page.locator(NOTICE)
    expect(box).to_have_count(1)
    expect(box).to_have_attribute("data-type", "info")
    expect(box).to_contain_text(f"Card #{task['number']} moved to")
    assert "Report" not in box.inner_text(), "nothing of the card is in the box"
    box.locator("[data-notice-text]").click()
    expect(board.page).to_have_url(f"{board.base_url}/?artifact={task['number']}&tab=history")
    dialog = board.open_card_state()
    expect(dialog.tab("history")).to_have_attribute("aria-selected", "true")
    expect(dialog.history).to_contain_text("moved")


def test_a_type_that_was_not_chosen_shows_nothing(board: Board) -> None:
    _ship_rule(board)
    task = board.create("Report")
    _watch(board, task, "comment")
    board.open()
    _stream_open(board)
    board.patch(task, title="Ship the report")
    board.expect_field("Ship the report", "status", "done")
    expect(board.page.locator(NOTICE)).to_have_count(0)
    assert _missed_total(board.api) == 0


def test_what_the_user_does_themselves_shows_nothing(board: Board) -> None:
    task = board.create("Report")
    _watch(board, task, "lane", "title")
    board.open()
    _stream_open(board)
    board.patch(task, status="done")
    board.patch(task, title="Renamed")
    board.expect_field("Renamed", "status", "done")
    expect(board.page.locator(NOTICE)).to_have_count(0)
    assert _missed_total(board.api) == 0


def test_the_end_of_a_run_of_a_watched_card_is_one_box_that_opens_the_history(board: Board) -> None:
    task = board.create("Report")
    _watch(board, task, "run")
    board.open()
    _stream_open(board)
    start(board.api, task, echo_pipeline(board.api))
    box = board.page.locator(NOTICE)
    expect(box).to_have_count(1)
    expect(box).to_contain_text(f"Execution #{task['number']} successful")
    box.locator("[data-notice-text]").click()
    expect(board.page).to_have_url(f"{board.base_url}/?artifact={task['number']}&tab=history")


def test_nothing_is_kept_while_a_page_is_open(board: Board) -> None:
    _ship_rule(board)
    task = board.create("Report")
    _watch(board, task, "lane")
    board.open()
    _stream_open(board)
    board.patch(task, title="Ship the report")
    expect(board.page.locator(NOTICE)).to_have_count(1)
    assert _missed_total(board.api) == 0


# ── what was missed while no page was open ────────────────────────────


def _miss(board: Board) -> tuple[dict, dict]:  # type: ignore[type-arg]
    """Two watched cards change while no page is open: the first twice (the user takes it back to the backlog in between), the second once."""
    _ship_rule(board)
    first, second = board.create("Alpha"), board.create("Beta")
    for task in (first, second):
        _watch(board, task, "lane")
    board.page.goto("about:blank")  # no page of the application: no stream is connected
    board.patch(first, title="Ship alpha")
    board.expect_field("Ship alpha", "status", "done")
    board.patch(first, status="backlog")
    board.patch(first, title="Ship alpha again")
    board.expect_field("Ship alpha again", "status", "done")
    board.patch(second, title="Ship beta")
    board.expect_field("Ship beta", "status", "done")
    return first, second


def test_what_was_missed_appears_at_the_next_opening_grouped_by_card_and_stays_until_it_is_closed(
    board: Board,
) -> None:
    first, second = _miss(board)
    assert _missed_total(board.api) == 3
    board.open()
    box = board.page.locator(MISSED)
    expect(box).to_be_visible()
    expect(box.locator(".notice-missed__title")).to_have_text("Missed notifications")
    cards = box.locator("[data-missed-card]")
    expect(cards).to_have_count(2)
    expect(cards.nth(0)).to_have_text(f"#{second['number']}")  # the newest card first
    expect(cards.nth(1)).to_have_text(f"#{first['number']}\u00d72")
    expect(cards.nth(1)).to_have_attribute(
        "aria-label", f"Card #{first['number']}: 2 notifications (Lane changed)"
    )
    assert "Alpha" not in box.inner_text() and "Beta" not in box.inner_text(), (
        "no card text, only numbers"
    )
    expect(box).to_have_attribute("aria-live", "polite")
    board.page.wait_for_timeout(1500)
    expect(box).to_be_visible()  # it does not fade: it stays until it is closed


def test_a_click_on_a_card_of_the_overview_goes_to_its_history_and_that_card_is_not_shown_again(
    board: Board,
) -> None:
    first, second = _miss(board)
    board.open()
    board.page.locator(f'[data-missed-card="{second["number"]}"]').click()
    expect(board.page).to_have_url(f"{board.base_url}/?artifact={second['number']}&tab=history")
    dialog = board.open_card_state()
    expect(dialog.tab("history")).to_have_attribute("aria-selected", "true")
    board.page.reload()
    expect(board.page.locator(f'[data-missed-card="{first["number"]}"]')).to_be_visible()
    expect(board.page.locator(f'[data-missed-card="{second["number"]}"]')).to_have_count(0)
    assert _missed_total(board.api) == 2  # the two events of the first card are still there


def test_closing_the_overview_acknowledges_everything_and_escape_closes_it_too(
    board: Board,
) -> None:
    _miss(board)
    board.open()
    box = board.page.locator(MISSED)
    box.get_by_role("button", name="Close the missed notifications").click()
    expect(box).to_have_count(0)
    board.page.reload()
    expect(board.page.locator(f"{HOST}[data-open]")).to_be_attached()
    expect(board.page.locator(MISSED)).to_have_count(0)
    assert _missed_total(board.api) == 0

    _miss_again = board.create("Gamma")
    _watch(board, _miss_again, "lane")
    board.page.goto("about:blank")
    board.patch(_miss_again, title="Ship gamma")
    board.expect_field("Ship gamma", "status", "done")
    board.open()
    close = board.page.locator(MISSED).get_by_role("button", name="Close the missed notifications")
    close.focus()
    board.page.keyboard.press("Escape")
    expect(board.page.locator(MISSED)).to_have_count(0)
    board.page.reload()
    expect(board.page.locator(MISSED)).to_have_count(0)


def test_a_card_that_nobody_watches_leaves_nothing_to_miss(board: Board) -> None:
    _ship_rule(board)
    task = board.create("Report")
    board.page.goto("about:blank")
    board.patch(task, title="Ship the report")
    board.expect_field("Ship the report", "status", "done")
    assert _missed_total(board.api) == 0
    board.open()
    expect(board.page.locator(MISSED)).to_have_count(0)
