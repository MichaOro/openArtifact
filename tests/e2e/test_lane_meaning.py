"""What a lane means, what it gives a card and the progress of a parent in the browser (ADR-109, card #185): the rule editor offers the three lane
actions and saves them; a card dragged into a done lane comes out with its state; a parent shows "3 of 5" and, once every child is done, the check mark
that moves it into the done lane with one click (and never earlier, never with a child archived from a lane that is not done); with two done lanes the check mark asks where."""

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
    dialog.get_by_label("Then").select_option("labels")
    dialog.get_by_role("radiogroup", name="Shipped").get_by_label("Add").check()
    dialog.get_by_role("button", name="Done", exact=True).click()

    rows = dialog.locator(".rl-row__summary").all_inner_texts()
    assert rows == [
        "Always: Lane meaning: Done",
        "Always: Set the state: Closed",
        "Always: Labels: + Shipped, all others stay",
    ]
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).not_to_be_visible()

    saved = board.api.get("/api/lanes/done/rules").json()["rules"]
    assert [(r["actions"][0]["action"], r["actions"][0]["params"]) for r in saved] == [
        ("phase", {"phase": "done"}),
        ("set_state", {"state": closed}),
        ("labels", {"labels": {shipped: "add"}, "others": "keep"}),
    ]
    lanes = {lane["title"]: lane["meaning"] for lane in board.api.get("/api/lanes").json()}
    assert lanes["Done"] == "done"


def _lane_dialog(board: Board):  # type: ignore[no-untyped-def]
    board.open()
    board.lane("done").locator("[data-lane-menu]").click()
    board.page.get_by_role("menuitem", name="Settings").click()
    dialog = board.page.locator("#card-rules-modal")
    expect(dialog).to_be_visible()
    return dialog


def test_a_labels_action_without_an_effect_cannot_be_saved_and_removing_all_the_others_is_one(
    board: Board,
) -> None:
    _label(board, "Shipped")
    dialog = _lane_dialog(board)
    dialog.get_by_role("button", name="Add rule").click()
    dialog.get_by_label("Then").select_option("labels")
    expect(dialog.get_by_role("button", name="Save")).to_be_disabled()
    expect(dialog.locator("[data-form-error]")).to_contain_text("This rule has no effect")
    dialog.get_by_role("radiogroup", name="All other labels").get_by_label("Remove").check()
    expect(dialog.get_by_role("button", name="Save")).to_be_enabled()
    expect(dialog.locator("[data-form-error]")).to_be_empty()
    dialog.get_by_role("button", name="Done", exact=True).click()
    assert dialog.locator(".rl-row__summary").all_inner_texts() == [
        "Always: Labels: All labels are removed"
    ]
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).not_to_be_visible()
    saved = board.api.get("/api/lanes/done/rules").json()["rules"]
    assert [r["actions"] for r in saved] == [
        [{"action": "labels", "params": {"labels": {}, "others": "remove"}}]
    ]


def test_the_labels_matrix_saves_and_opens_again_with_every_choice(board: Board) -> None:
    shipped, bug, _other = _label(board, "Shipped"), _label(board, "Bug"), _label(board, "Other")
    dialog = _lane_dialog(board)
    dialog.get_by_role("button", name="Add rule").click()
    dialog.get_by_label("Then").select_option("labels")
    rows = dialog.locator("[data-label-row]")
    expect(rows).to_have_count(3)
    for name in ("Shipped", "Bug", "Other"):
        expect(
            dialog.get_by_role("radiogroup", name=name, exact=True).get_by_label("Keep")
        ).to_be_checked()
    dialog.get_by_role("radiogroup", name="Shipped").get_by_label("Add").check()
    dialog.get_by_role("radiogroup", name="Bug").get_by_label("Remove").check()
    dialog.get_by_role("button", name="Done", exact=True).click()
    assert dialog.locator(".rl-row__summary").all_inner_texts() == [
        "Always: Labels: + Shipped, \u2212 Bug, all others stay"
    ]
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).not_to_be_visible()
    saved = board.api.get("/api/lanes/done/rules").json()["rules"]
    assert [r["actions"] for r in saved] == [
        [
            {
                "action": "labels",
                "params": {"labels": {shipped: "add", bug: "remove"}, "others": "keep"},
            }
        ]
    ]

    dialog = _lane_dialog(board)
    dialog.get_by_role("button", name="Open Rule 1").click()
    expect(dialog.get_by_role("radiogroup", name="Shipped").get_by_label("Add")).to_be_checked()
    expect(dialog.get_by_role("radiogroup", name="Bug").get_by_label("Remove")).to_be_checked()
    expect(
        dialog.get_by_role("radiogroup", name="Other", exact=True).get_by_label("Keep")
    ).to_be_checked()
    expect(
        dialog.get_by_role("radiogroup", name="All other labels").get_by_label("Keep")
    ).to_be_checked()


def test_a_second_then_row_is_added_ordered_and_removed_and_all_actions_are_saved(
    board: Board,
) -> None:
    closed, shipped = _state(board, "Closed"), _label(board, "Shipped")
    dialog = _lane_dialog(board)
    dialog.get_by_role("button", name="Add rule").click()
    rows = dialog.locator("[data-action-row]")
    expect(rows).to_have_count(1)
    expect(
        dialog.locator("[data-remove-action]")
    ).to_be_disabled()  # a rule keeps at least one action
    dialog.get_by_label("Then, action 1").select_option("set_state")
    dialog.locator("[data-rule-editor]").get_by_label("Status", exact=True).select_option(closed)
    dialog.locator("[data-add-action]").click()
    expect(rows).to_have_count(2)
    second = dialog.get_by_label("Then, action 2")
    assert "Set the state" not in [
        o.strip() for o in second.locator("option:not([disabled])").all_inner_texts()
    ], "an action that may appear once is not offered again"
    second.select_option("labels")
    dialog.get_by_role("radiogroup", name="Shipped").get_by_label("Add").check()
    dialog.get_by_role("button", name="Done", exact=True).click()
    assert dialog.locator(".rl-row__summary").all_inner_texts() == [
        "Always: Set the state: Closed; Labels: + Shipped, all others stay"
    ]
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).not_to_be_visible()
    saved = board.api.get("/api/lanes/done/rules").json()["rules"]
    assert [a["action"] for a in saved[0]["actions"]] == ["set_state", "labels"]
    assert saved[0]["actions"][1]["params"] == {"labels": {shipped: "add"}, "others": "keep"}

    # move the labels up, and take the first row away again
    dialog = _lane_dialog(board)
    dialog.get_by_role("button", name="Open Rule 1").click()
    dialog.locator("[data-action-row]").nth(1).get_by_role("button", name="Move Labels up").click()
    expect(dialog.get_by_label("Then, action 1")).to_have_value("labels")
    dialog.locator("[data-action-row]").nth(1).locator("[data-remove-action]").click()
    expect(dialog.locator("[data-action-row]")).to_have_count(1)
    dialog.get_by_role("button", name="Done", exact=True).click()
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).not_to_be_visible()
    saved = board.api.get("/api/lanes/done/rules").json()["rules"]
    assert [a["action"] for a in saved[0]["actions"]] == ["labels"]


def test_the_then_button_goes_away_at_six_actions(board: Board) -> None:
    dialog = _lane_dialog(board)
    dialog.get_by_role("button", name="Add rule").click()
    add = dialog.locator("[data-add-action]")
    for _ in range(5):
        add.click()
    expect(dialog.locator("[data-action-row]")).to_have_count(6)
    expect(add).to_be_hidden()


def test_a_lane_rule_with_nested_all_and_any_conditions_saves_and_opens_again(
    board: Board,
) -> None:
    dialog = _lane_dialog(board)
    dialog.get_by_role("button", name="Add rule").click()
    dialog.get_by_label("When the rule applies").select_option("when")
    dialog.get_by_role("button", name="Add condition").click()
    dialog.get_by_label("Field").select_option(label="Title")
    dialog.get_by_role("textbox").last.fill("alpha")
    dialog.get_by_role("button", name="Add group").click()
    inner = dialog.locator(".rb-group .rb-group")
    inner.get_by_role("button", name="Add condition").click()
    inner.get_by_label("Field").select_option(label="Title")
    inner.get_by_role("textbox").fill("beta")
    expect(inner.get_by_label("All or any of the conditions")).to_have_value("any")
    dialog.get_by_role("button", name="Done", exact=True).click()
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).not_to_be_visible()

    when = board.api.get("/api/lanes/done/rules").json()["rules"][0]["when"]
    assert when["mode"] == "all"
    assert [i["type"] for i in when["items"]] == ["condition", "group"]
    assert when["items"][0]["value"] == "alpha"
    assert when["items"][1]["mode"] == "any"
    assert [c["value"] for c in when["items"][1]["items"]] == ["beta"]

    dialog = _lane_dialog(board)
    summary = dialog.locator(".rl-row__summary").inner_text()
    assert "alpha" in summary and "beta" in summary
    dialog.locator(".rl-row").first.get_by_role("button", name="Open Rule 1").click()
    expect(dialog.locator(".rb-group .rb-group").get_by_role("textbox")).to_have_value("beta")


def test_a_card_dragged_into_the_lane_comes_out_with_its_state_and_labels(board: Board) -> None:
    closed, shipped = _state(board, "Closed"), _label(board, "Shipped")
    rules = [
        {"action": "set_state", "when": NO_CONDITION, "params": {"state": closed}},
        {"action": "labels", "when": NO_CONDITION, "params": {"labels": {shipped: "add"}}},
    ]
    board.api.put("/api/lanes/done/rules", json={"rules": rules}).raise_for_status()
    board.create("Mine", "backlog")
    board.open()
    board.drag(board.card("Mine"), board.lane("done"))
    eventually(lambda: board.stored()["Mine"]["status"], board.lane_id("done"))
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
    # the label now also says where the children stand (ADR-109 add. 2, the owner's release of 2026-11-28); it began with these words before
    expect(bar).to_have_attribute(
        "aria-label",
        "3 of 5 child cards are done. Where they stand: 2 in Backlog, 3 in Done",
    )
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
    eventually(lambda: board.stored()["Epic"]["status"], board.lane_id("done"))
    expect(page.locator("#create-task-modal")).to_be_hidden()
    expect(page.locator("[data-modal-open], dialog[open]")).to_have_count(0)
    expect(board.lane("done").locator(".task-card__title", has_text="Epic")).to_be_visible()
    expect(_check(board)).to_be_hidden()  # it is done now: no check mark


def test_the_check_mark_can_be_used_from_the_keyboard(board: Board) -> None:
    _done_lane(board)
    _family(board, done=5)
    board.open()
    # which lane is done comes with the lanes, after the cards (board.js setLanes): until then
    # the check mark is hidden, takes no focus, and the Enter would be lost
    expect(_check(board)).to_be_visible()
    _check(board).focus()
    expect(_check(board)).to_be_focused()
    board.page.keyboard.press("Enter")
    eventually(lambda: board.stored()["Epic"]["status"], board.lane_id("done"))


def test_no_check_mark_when_a_child_was_archived_from_a_lane_that_is_not_done(board: Board) -> None:
    """An archived child counts as it did when it was archived (ADR-109 addendum of 2026-12-01, replacing "never done" of card #185): from a lane that
    is not done it is not done, so the parent is not complete."""
    _done_lane(board)
    _family(board, done=4)
    board.api.post(
        f"/api/tasks/{board.stored()['Child 5']['id']}/archive"
    ).raise_for_status()  # Child 5 is in the backlog
    board.open()
    progress = board.card("Epic").locator("[data-progress-text]")
    expect(progress).to_have_text("4 of 5")
    expect(_check(board)).to_be_hidden()


def test_a_child_archived_from_the_done_lane_still_counts_as_done_and_the_check_mark_is_offered(
    board: Board,
) -> None:
    """The owner's case of card #232 (a parent read "4 of 7" with all seven done): the archived child was done when it was archived (ADR-109 addendum)."""
    _done_lane(board)
    _family(board, done=5)
    board.api.post(
        f"/api/tasks/{board.stored()['Child 5']['id']}/archive"
    ).raise_for_status()  # Child 5 is in the done lane
    board.open()
    expect(board.card("Epic").locator("[data-progress-text]")).to_have_text("5 of 5")
    expect(_check(board)).to_be_visible()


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
    eventually(lambda: board.stored()["Epic"]["status"], board.lane_id("dropped"))


# ── the progress row spans the card's full content width (ADR-109, addendum) ────────────────────────────────────

PERSONAL = "/api/settings/personal"


def _edges(board: Board) -> dict[str, float]:
    """Left and right edges of the progress row, of its last visible element and of the expanded accordion of child cards, and the bar's width."""
    edges: dict[str, float] = board.card("Epic").evaluate(
        """card => {
            const box = el => el.getBoundingClientRect();
            const row = card.querySelector('[data-progress]');
            const visible = [...row.children].filter(e => !e.hidden && box(e).width > 0);
            const list = card.querySelector('[data-group-list]');
            return {
                rowLeft: box(row).left, rowRight: box(row).right, rowWidth: box(row).width,
                lastRight: box(visible[visible.length - 1]).right,
                listLeft: box(list).left, listRight: box(list).right,
                bar: box(row.querySelector('progress')).width,
            };
        }"""
    )
    return edges


def _grouped_family(board: Board, done: int) -> None:
    """A parent with two children, the first ``done`` of them in the done lane, in the grouped view with the accordion open."""
    _done_lane(board)
    parent = board.create("Epic", "backlog")
    board.create("Child 1", "done" if done >= 1 else "backlog", parent_id=parent["id"])
    board.create("Child 2", "done" if done >= 2 else "backlog", parent_id=parent["id"])
    board.api.put(PERSONAL, json={"board_view": "grouped"}).raise_for_status()
    board.open()
    toggle = board.card("Epic").locator("[data-group-toggle]")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")


def test_the_progress_row_ends_where_the_accordion_of_the_children_ends(board: Board) -> None:
    """The row is as wide as the child cards below it (the card's full content width): the delete button's column does not narrow it. Its
    left and right ends are the accordion's, the number is flush right, and the bar takes the width the number leaves."""
    try:
        _grouped_family(board, done=1)
        edges = _edges(board)
        assert abs(edges["rowLeft"] - edges["listLeft"]) <= 1, edges
        assert abs(edges["lastRight"] - edges["listRight"]) <= 1, edges
        assert edges["bar"] >= edges["rowWidth"] * 0.5, edges
    finally:
        board.api.put(PERSONAL, json={"board_view": "classic"})


def test_with_the_check_mark_the_bar_yields_and_the_row_keeps_its_width(board: Board) -> None:
    """The check mark is added at the right end of the row: the bar becomes shorter (not below 40 % of the row), the row and its right end
    stay where the child cards end."""
    try:
        _grouped_family(board, done=1)
        without = _edges(board)
        board.patch(board.stored()["Child 2"], status="done")
        expect(_check(board)).to_be_visible()
        with_mark = _edges(board)
        assert abs(with_mark["lastRight"] - with_mark["listRight"]) <= 1, with_mark
        assert abs(with_mark["rowRight"] - without["rowRight"]) <= 1, (without, with_mark)
        assert with_mark["bar"] < without["bar"], (without, with_mark)
        assert with_mark["bar"] >= with_mark["rowWidth"] * 0.4, with_mark
    finally:
        board.api.put(PERSONAL, json={"board_view": "classic"})


# ── where the children stand and the setting Parent progress (ADR-109 addendum 2: the owner's release of 2026-11-28) ──


def test_the_tooltip_of_the_bar_says_where_the_children_stand_and_a_screen_reader_reads_it(
    board: Board,
) -> None:
    _done_lane(board)
    parent = board.create("Epic", "backlog")
    board.create("One", "backlog", parent_id=parent["id"])
    board.create("Two", "done", parent_id=parent["id"])
    three = board.create("Three", "done", parent_id=parent["id"])
    board.api.post(f"/api/tasks/{three['id']}/archive").raise_for_status()
    board.open()
    bar = board.card("Epic").locator("[data-progress-bar]")
    expected = "2 of 3 child cards are done. Where they stand: 1 in Backlog, 1 in Done, 1 archived"  # Three was archived from the done lane: it still counts (ADR-109 addendum)
    expect(bar).to_have_attribute("title", expected)
    expect(bar).to_have_attribute("aria-label", expected)
    # the narrow card does not grow for it: the row is the one line it was
    row = board.card("Epic").locator("[data-progress]")
    assert row.evaluate("e => e.getBoundingClientRect().height") < 32


def test_the_setting_parent_progress_changes_the_row_at_once_and_survives_a_reload(
    board: Board,
) -> None:
    """Bar and number (the default), only the bar (the number stays for a screen reader), only the number; the check mark stays in every variant."""
    _done_lane(board)
    _family(board, done=5)  # every child done: the check mark is there
    try:
        board.open()
        row = board.card("Epic").locator("[data-progress]")
        bar, number, check = (
            row.locator("progress"),
            row.locator("[data-progress-text]"),
            _check(board),
        )
        expect(bar).to_be_visible()
        expect(number).to_be_visible()
        board.api.put(PERSONAL, json={"board_progress": "bar"}).raise_for_status()
        expect(number).to_have_class(
            "task-card__progress-text visually-hidden"
        )  # followed without a reload
        expect(bar).to_be_visible()
        expect(check).to_be_visible()
        board.api.put(PERSONAL, json={"board_progress": "number"}).raise_for_status()
        expect(bar).to_be_hidden()
        expect(number).to_have_class("task-card__progress-text")
        expect(check).to_be_visible()
        board.open()  # a reload: the server kept the setting
        expect(board.card("Epic").locator("[data-progress] progress")).to_be_hidden()
        row_box = board.card("Epic").locator("[data-progress]").bounding_box()
        card_box = board.card("Epic").bounding_box()
        assert row_box and card_box and row_box["width"] > card_box["width"] * 0.8, (
            "the row keeps its width"
        )
    finally:
        board.api.put(PERSONAL, json={"board_progress": "both"})
