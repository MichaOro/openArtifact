"""What a lane means, what it gives a card and the progress of a parent in the browser (ADR-109, card #185): the rule editor offers the three lane
actions and saves them; a card dragged into a done lane comes out with its state; a parent shows "3 of 5" and, once every child is done, the check mark
that moves it into the done lane with one click (and never earlier, never with an archived child); with two done lanes the check mark asks where."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, eventually

NO_CONDITION: dict[str, Any] = {"type": "group", "mode": "all", "items": []}


def _state(board: Board, name: str) -> str:
    board.api.post("/api/board/states", json={"name": name}).raise_for_status()
    states = board.api.get("/api/board/states").json()["states"]
    return str(next(s for s in states if s["name"] == name)["id"])


def _label(board: Board, name: str) -> str:
    board.api.post("/api/board/labels", json={"name": name}).raise_for_status()
    labels = board.api.get("/api/board/labels").json()["labels"]
    return str(next(x for x in labels if x["name"] == name)["id"])


def _done_lane(board: Board, lane: str = "done") -> None:
    rules = [{"action": "phase", "when": NO_CONDITION, "params": {"phase": "done"}}]
    board.api.put(f"/api/lanes/{lane}/rules", json={"rules": rules}).raise_for_status()


def _family(board: Board, done: int, total: int = 5) -> dict[str, Any]:
    """A parent with ``total`` children, the first ``done`` of them in the done lane."""
    parent = board.create("Epic", "backlog")
    for number in range(total):
        board.create(
            f"Child {number + 1}", "done" if number < done else "backlog", parent_id=parent["id"]
        )
    return parent


def _check(board: Board, title: str = "Epic"):  # type: ignore[no-untyped-def]
    return board.card(title).locator("[data-done-task]")


def test_the_rule_editor_offers_the_three_lane_actions_and_saves_their_settings(
    board: Board,
) -> None:
    closed, shipped = _state(board, "Closed"), _label(board, "Shipped")
    board.open()
    board.lane("done").locator("[data-lane-menu]").click()
    board.page.get_by_role("menuitem", name="Settings").click()
    dialog = board.page.locator("#card-rules-modal")
    expect(dialog).to_be_visible()

    dialog.get_by_role("button", name="Add rule").click()
    dialog.get_by_label("Then").select_option("phase")
    dialog.get_by_label("This lane means").select_option("done")
    dialog.get_by_role("button", name="Done", exact=True).click()

    dialog.get_by_role("button", name="Add rule").click()
    dialog.get_by_label("Then").select_option("set_state")
    dialog.locator("[data-rule-editor]").get_by_label("Status", exact=True).select_option(closed)
    dialog.get_by_role("button", name="Done", exact=True).click()

    dialog.get_by_role("button", name="Add rule").click()
    dialog.get_by_label("Then").select_option("add_labels")
    dialog.get_by_role("checkbox", name="Shipped").check()
    dialog.get_by_role("button", name="Done", exact=True).click()

    rows = dialog.locator(".rl-row__summary").all_inner_texts()
    assert rows == [
        "Always: Lane meaning: Done",
        "Always: Set the state: Closed",
        "Always: Put labels on the card: Shipped",
    ]
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).not_to_be_visible()

    saved = board.api.get("/api/lanes/done/rules").json()["rules"]
    assert [(r["action"], r["params"]) for r in saved] == [
        ("phase", {"phase": "done"}),
        ("set_state", {"state": closed}),
        ("add_labels", {"labels": [shipped]}),
    ]
    lanes = {lane["status"]: lane["meaning"] for lane in board.api.get("/api/lanes").json()}
    assert lanes["done"] == "done"


def test_a_rule_that_puts_labels_on_cards_cannot_be_saved_before_a_label_is_chosen(
    board: Board,
) -> None:
    _label(board, "Shipped")
    board.open()
    board.lane("done").locator("[data-lane-menu]").click()
    board.page.get_by_role("menuitem", name="Settings").click()
    dialog = board.page.locator("#card-rules-modal")
    dialog.get_by_role("button", name="Add rule").click()
    dialog.get_by_label("Then").select_option("add_labels")
    expect(
        dialog.get_by_role("button", name="Save")
    ).to_be_disabled()  # no label chosen: the server would refuse it
    expect(dialog.locator("[data-form-error]")).to_contain_text("Choose at least one label")
    dialog.get_by_role("checkbox", name="Shipped").check()
    expect(dialog.get_by_role("button", name="Save")).to_be_enabled()


def test_a_card_dragged_into_the_lane_comes_out_with_its_state_and_labels(board: Board) -> None:
    closed, shipped = _state(board, "Closed"), _label(board, "Shipped")
    rules = [
        {"action": "set_state", "when": NO_CONDITION, "params": {"state": closed}},
        {"action": "add_labels", "when": NO_CONDITION, "params": {"labels": [shipped]}},
    ]
    board.api.put("/api/lanes/done/rules", json={"rules": rules}).raise_for_status()
    board.create("Mine", "backlog")
    board.open()
    board.drag(board.card("Mine"), board.lane("done"))
    eventually(lambda: board.stored()["Mine"]["status"], "done")
    eventually(lambda: board.stored()["Mine"]["state_name"], "Closed")
    assert [x["name"] for x in board.stored()["Mine"]["labels"]] == ["Shipped"]
    history = board.api.get(f"/api/tasks/{board.stored()['Mine']['id']}/activity").json()["items"]
    assert ("state", "lane rule") in [(e["kind"], e["actor_name"]) for e in history]


def test_a_parent_shows_how_many_of_its_children_are_done(board: Board) -> None:
    _done_lane(board)
    _family(board, done=3)
    board.open()
    progress = board.card("Epic").locator("[data-progress]")
    expect(progress).to_be_visible()
    expect(progress.locator("[data-progress-text]")).to_have_text("3 of 5")
    bar = progress.locator("progress")
    expect(bar).to_have_attribute("aria-label", "3 of 5 child cards are done")
    assert bar.evaluate("e => [e.value, e.max]") == [3, 5]
    expect(
        board.card("Child 1").locator("[data-progress]")
    ).to_be_hidden()  # a card without children draws none


def test_the_progress_follows_a_child_that_moves_while_the_page_is_open(board: Board) -> None:
    _done_lane(board)
    _family(board, done=2, total=3)
    board.open()
    text = board.card("Epic").locator("[data-progress-text]")
    expect(text).to_have_text("2 of 3")
    board.patch(board.stored()["Child 3"], status="done")  # another client moves the third child
    expect(text).to_have_text("3 of 3")
    board.patch(board.stored()["Child 1"], status="backlog")
    expect(text).to_have_text("2 of 3")


def test_the_check_mark_appears_when_every_child_is_done_and_one_click_moves_the_parent(
    board: Board, page: Page
) -> None:
    _done_lane(board)
    _family(board, done=4)
    board.open()
    expect(_check(board)).to_be_hidden()  # one child is still elsewhere
    board.patch(board.stored()["Child 5"], status="done")
    expect(_check(board)).to_be_visible()
    expect(_check(board)).to_have_attribute("title", "Mark as done")
    _check(board).click()  # one click, and the card does not open
    eventually(lambda: board.stored()["Epic"]["status"], "done")
    expect(page.locator("#create-task-modal")).to_be_hidden()
    expect(page.locator("[data-modal-open], dialog[open]")).to_have_count(0)
    expect(board.lane("done").locator(".task-card__title", has_text="Epic")).to_be_visible()
    expect(_check(board)).to_be_hidden()  # it is done now: no check mark


def test_the_check_mark_can_be_used_from_the_keyboard(board: Board) -> None:
    _done_lane(board)
    _family(board, done=5)
    board.open()
    _check(board).focus()
    board.page.keyboard.press("Enter")
    eventually(lambda: board.stored()["Epic"]["status"], "done")


def test_no_check_mark_when_a_child_is_in_the_archive(board: Board) -> None:
    """Archiving says "not worked on any more", not "finished": a parent with an archived child is not complete (card #185)."""
    _done_lane(board)
    _family(board, done=5)
    board.api.post(f"/api/tasks/{board.stored()['Child 5']['id']}/archive").raise_for_status()
    board.open()
    progress = board.card("Epic").locator("[data-progress-text]")
    expect(progress).to_have_text("4 of 5")
    expect(_check(board)).to_be_hidden()


def test_no_check_mark_while_the_board_has_no_done_lane(board: Board) -> None:
    _family(board, done=0, total=2)
    for child in ("Child 1", "Child 2"):
        board.patch(board.stored()[child], status="done")
    board.open()
    expect(board.card("Epic").locator("[data-progress-text]")).to_have_text("0 of 2")
    expect(_check(board)).to_be_hidden()


def test_with_two_done_lanes_the_check_mark_asks_where_the_parent_goes(board: Board) -> None:
    board.api.post("/api/lanes", json={"title": "Dropped"}).raise_for_status()
    _done_lane(board, "done")
    _done_lane(board, "dropped")
    parent = board.create("Epic", "backlog")
    board.create("Child 1", "done", parent_id=parent["id"])
    board.create("Child 2", "dropped", parent_id=parent["id"])
    board.open_with_lanes(4)
    expect(board.card("Epic").locator("[data-progress-text]")).to_have_text("2 of 2")
    _check(board).click()
    menu = board.page.get_by_role("menu")
    expect(menu.get_by_role("menuitem")).to_have_text(["Done", "Dropped"])
    menu.get_by_role("menuitem", name="Dropped").click()
    eventually(lambda: board.stored()["Epic"]["status"], "dropped")
