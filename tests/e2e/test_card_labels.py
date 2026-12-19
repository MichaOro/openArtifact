"""The card labels in the browser (ADR-098): the Labels area of the board's settings, the rail's field with its picker that stays open, the chips of
a card, a rule *Label has ...*, the rule action that is now called a *mark*, and the question before a label that cards carry is deleted."""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, Route, expect

from tests.e2e.helpers import Board, eventually


def _add(api: httpx.Client, name: str, tone: str = "neutral", show: bool = False) -> dict[str, Any]:
    reply = api.post("/api/board/labels", json={"name": name, "tone": tone, "show_on_card": show})
    reply.raise_for_status()
    return next(x for x in reply.json()["labels"] if x["name"] == name)


def _settings(page: Page) -> Locator:
    page.locator("[data-board-menu]").click()
    page.get_by_role("menuitem", name="Settings").click()
    dialog = page.locator("#card-rules-modal")
    expect(dialog).to_be_visible()
    return dialog


def _when(label_id: str, op: str = "has") -> dict[str, Any]:
    condition = {"type": "condition", "field": "label", "op": op, "value": [label_id]}
    return {"type": "group", "mode": "all", "items": [condition]}


def test_the_labels_area_adds_a_label_and_a_label_on_cards_asks_before_it_goes(
    board: Board,
) -> None:
    used = _add(board.api, "Used", "blue")
    board.create("Carrier", "backlog", labels=[used["id"]])
    board.open()
    dialog = _settings(board.page)
    assert dialog.get_by_role("tab").all_inner_texts() == [
        "Rules",
        "Status",
        "Labels",
        "Sorting",
        "Lane header",  # ADR-115
    ], "a third area next to the rules and the status"
    dialog.get_by_role("tab", name="Labels").click()
    expect(dialog.locator(".lb-row")).to_have_count(1)

    dialog.locator("[data-label-add]").fill("Idea")
    dialog.get_by_role("button", name="Add", exact=True).click()
    expect(dialog.locator(".lb-row")).to_have_count(2)
    eventually(
        lambda: [x["name"] for x in board.api.get("/api/board/labels").json()["labels"]],
        ["Used", "Idea"],
    )

    row = dialog.locator(".lb-row", has_text="Used")
    expect(row).to_contain_text("1 card")
    row.locator("[data-delete-label]").click()
    expect(row.locator("[data-label-confirm]")).to_contain_text("is on 1 card")
    # nothing has changed yet: the question comes first
    assert [x["name"] for x in board.api.get("/api/board/labels").json()["labels"]] == [
        "Used",
        "Idea",
    ]
    row.locator("[data-label-confirm-yes]").click()
    expect(dialog.locator(".lb-row")).to_have_count(1)
    eventually(lambda: board.stored()["Carrier"]["labels"], [])


def test_a_label_that_a_rule_asks_for_cannot_be_deleted_and_says_so(board: Board) -> None:
    asked = _add(board.api, "Asked")
    rule = {"action": "colour", "when": _when(asked["id"]), "params": {"tone": "green"}}
    board.api.put("/api/board/rules", json={"rules": [rule]}).raise_for_status()
    board.open()
    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Labels").click()
    bin_ = dialog.locator(".lb-row", has_text="Asked").locator("[data-delete-label]")
    expect(bin_).to_be_disabled()
    assert "1 rule" in (bin_.get_attribute("title") or "")


def test_the_dialog_sets_two_labels_in_a_picker_that_stays_open_and_the_card_shows_them(
    board: Board,
) -> None:
    _add(board.api, "Bug", "red", show=True)
    _add(board.api, "Review", "yellow", show=True)
    board.create("Chosen", "backlog")
    board.create("Plain", "backlog")
    board.open()
    expect(board.card("Chosen").locator(".task-card__tags")).to_be_hidden()

    dialog = board.open_card("Chosen")
    expect(dialog.rail("labels")).to_contain_text("None")
    dialog.rail("labels").click()
    picker = dialog.root.locator(".label-picker:not([hidden])")
    picker.get_by_role("option", name="Bug").click()
    picker.get_by_role("option", name="Review").click()
    expect(picker).to_be_visible()  # it stays open: a card carries any number of labels
    expect(picker.locator("[data-checked='true']")).to_have_count(2)
    expect(dialog.rail("labels")).to_contain_text("Bug, Review")
    chips = board.card("Chosen").locator(".task-card__tags .card-tag")
    expect(chips).to_have_text(["Bug", "Review"])  # the order of the label list
    expect(board.card("Plain").locator(".task-card__tags")).to_be_hidden()
    eventually(lambda: [x["name"] for x in board.stored()["Chosen"]["labels"]], ["Bug", "Review"])

    picker.get_by_role("option", name="Bug").click()  # switched off again
    expect(chips).to_have_text(["Review"])
    board.page.keyboard.press("Escape")
    expect(picker).to_be_hidden()
    expect(dialog.root).to_be_visible()  # Escape closed the picker only, not the card

    dialog.tab("history").click()
    expect(dialog.root.locator("[data-history]")).to_contain_text("put the label “Bug” on the card")
    expect(dialog.root.locator("[data-history]")).to_contain_text(
        "put the label “Review” on the card"
    )
    expect(dialog.root.locator("[data-history]")).to_contain_text("took the label “Bug” off")


def test_a_label_chosen_while_the_one_before_is_still_being_saved_is_kept(
    board: Board,
) -> None:
    """A click in the picker sends the card's whole set of labels. Sent while the save before it was still on its way, the two answers could come
    in either order and the later one undid the other (CI run 47314314748: the card kept only Bug). The answer to the first click is held until
    the second click is made."""
    _add(board.api, "Bug", "red", show=True)
    _add(board.api, "Review", "yellow", show=True)
    board.create("Chosen", "backlog")
    board.open()
    dialog = board.open_card("Chosen")
    dialog.rail("labels").click()
    picker = dialog.root.locator(".label-picker:not([hidden])")
    held: list[Route] = []

    def hold_the_first(route: Route) -> None:
        asked = route.request.post_data_json if route.request.method == "PATCH" else None
        if not held and isinstance(asked, dict) and "labels" in asked:
            held.append(route)
        else:
            route.continue_()

    board.page.route(re.compile(r".*/api/tasks/[^/?]+$"), hold_the_first)
    picker.get_by_role("option", name="Bug").click()
    eventually(lambda: bool(held), True, page=board.page)  # the first save is on its way and held
    picker.get_by_role("option", name="Review").click()
    expect(picker.locator("[data-checked='true']")).to_have_count(2)
    for route in held:
        route.continue_()
    chips = board.card("Chosen").locator(".task-card__tags .card-tag")
    expect(chips).to_have_text(["Bug", "Review"])
    expect(dialog.rail("labels")).to_contain_text("Bug, Review")
    eventually(lambda: [x["name"] for x in board.stored()["Chosen"]["labels"]], ["Bug", "Review"])


def test_the_event_of_an_earlier_label_save_does_not_take_back_a_later_choice(
    board: Board,
) -> None:
    """While a label save of a card waits for the one before it, the event of the earlier save (task.updated) carried the earlier set into the dialog,
    and the next click started from that set: the label chosen in between was lost. The first save is held, the server does it only after the second
    click and its answer is held, so the card on the board shows Bug by that save's event before the third click."""
    _add(board.api, "Bug", "red", show=True)
    _add(board.api, "Review", "yellow", show=True)
    _add(board.api, "Docs", "blue", show=True)
    board.create("Chosen", "backlog")
    board.open()
    dialog = board.open_card("Chosen")
    dialog.rail("labels").click()
    picker = dialog.root.locator(".label-picker:not([hidden])")
    held: list[Route] = []

    def hold_the_first(route: Route) -> None:
        asked = route.request.post_data_json if route.request.method == "PATCH" else None
        if not held and isinstance(asked, dict) and "labels" in asked:
            held.append(route)
        else:
            route.continue_()

    board.page.route(re.compile(r".*/api/tasks/[^/?]+$"), hold_the_first)
    picker.get_by_role("option", name="Bug").click()
    eventually(
        lambda: bool(held), True, page=board.page
    )  # the first save is held, the server has not seen it
    picker.get_by_role("option", name="Review").click()
    expect(picker.locator("[data-checked='true']")).to_have_count(2)
    answer = held[0].fetch()  # the server does the first save now; its answer stays held
    chips = board.card("Chosen").locator(".task-card__tags .card-tag")
    expect(chips).to_have_text(["Bug"])  # the event of the first save has come
    picker.get_by_role("option", name="Docs").click()
    held[0].fulfill(response=answer)
    expect(chips).to_have_text(["Bug", "Docs", "Review"])  # the card sorts its chips by name
    expect(dialog.rail("labels")).to_contain_text("Bug, Review, Docs")  # the board's order
    eventually(
        lambda: sorted(x["name"] for x in board.stored()["Chosen"]["labels"]),
        ["Bug", "Docs", "Review"],
    )


def test_a_rule_label_has_colours_the_cards_and_the_old_label_action_is_a_mark(
    board: Board,
) -> None:
    bug = _add(board.api, "Bug", "red", show=True)
    board.create("In", "backlog", labels=[bug["id"]])
    board.create("Out", "backlog")
    rules = [
        {
            "action": "colour",
            "when": _when(bug["id"]),
            "params": {"tone": "green", "mode": "border"},
        },
        {
            "action": "label",
            "when": _when(bug["id"], "has_not"),
            "params": {"text": "no bug", "tone": "blue"},
        },
    ]
    board.api.put("/api/board/rules", json={"rules": rules}).raise_for_status()
    board.open()
    expect(board.card("In")).to_have_attribute("data-colour-tone", "green")
    expect(board.card("Out")).not_to_have_attribute("data-colour-tone", "green")
    expect(board.card("Out").locator(".task-card__labels .card-label")).to_have_text("no bug")
    expect(board.card("Out").locator(".task-card__tags")).to_be_hidden()

    dialog = _settings(board.page)
    summaries = dialog.locator(".rl-row__summary")
    expect(summaries.nth(0)).to_have_text("Colour cards where Label has Bug.")
    expect(summaries.nth(1)).to_have_text("Mark cards where Label does not have Bug.")
    board.api.put("/api/board/labels/Bug", json={"name": "Defect"}).raise_for_status()
    board.page.reload()
    dialog = _settings(board.page)
    expect(dialog.locator(".rl-row__summary").nth(0)).to_have_text(
        "Colour cards where Label has Defect."
    )


def _names(dialog: Locator) -> list[str]:
    return dialog.locator(".lb-row .lb-row__name").all_inner_texts()


def test_show_on_card_decides_which_labels_are_chips_and_the_dialog_shows_all(board: Board) -> None:
    bug = _add(board.api, "Bug", "red")  # made now: the box is off
    idea = _add(board.api, "Idea", "green", show=True)
    board.create("Both", "backlog", labels=[bug["id"], idea["id"]])
    board.open()
    chips = board.card("Both").locator(".task-card__tags .card-tag")
    expect(chips).to_have_text(["Idea"])  # Bug has the box off

    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Labels").click()
    box = dialog.locator(".lb-row", has_text="Bug").locator(".lb-row__show")
    expect(box.locator("input")).not_to_be_checked()
    box.click()
    eventually(
        lambda: [x["show_on_card"] for x in board.api.get("/api/board/labels").json()["labels"]],
        [True, True],
    )
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(chips).to_have_text(["Bug", "Idea"])

    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Labels").click()
    dialog.locator(".lb-row", has_text="Idea").locator(".lb-row__show").click()
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(chips).to_have_text(["Bug"])

    # every box off: no chips at all, and still both labels in the dialog's rail
    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Labels").click()
    dialog.locator(".lb-row", has_text="Bug").locator(".lb-row__show").click()
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(board.card("Both").locator(".task-card__tags")).to_be_hidden()
    card = board.open_card("Both")
    expect(card.rail("labels")).to_contain_text("Bug, Idea")


def test_the_grip_orders_the_labels_by_keyboard_and_pointer_and_the_order_stays(
    board: Board,
) -> None:
    for name in ("A", "B", "C"):
        _add(board.api, name)
    board.open()
    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Labels").click()
    grips = dialog.locator(".lb-grip")
    expect(grips).to_have_count(3)
    assert _names(dialog) == ["A", "B", "C"]
    expect(dialog.locator(".lb-row [aria-label^='Move']")).to_have_count(
        0
    )  # the arrows are gone from the row
    grips.nth(0).focus()
    board.page.keyboard.press("ArrowDown")
    eventually(
        lambda: [x["name"] for x in board.api.get("/api/board/labels").json()["labels"]],
        ["B", "A", "C"],
    )
    expect(grips.nth(1)).to_be_focused()
    grip = grips.nth(2).bounding_box()
    top = dialog.locator(".lb-row").first.bounding_box()
    assert grip and top
    mouse = board.page.mouse
    mouse.move(grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2)
    mouse.down()
    mouse.move(grip["x"] + grip["width"] / 2, top["y"] + 2, steps=12)
    mouse.up()
    eventually(
        lambda: [x["name"] for x in board.api.get("/api/board/labels").json()["labels"]],
        ["C", "B", "A"],
    )
    board.page.reload()
    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Labels").click()
    assert _names(dialog) == ["C", "B", "A"]


def test_the_status_and_the_labels_are_one_alphabetical_collection_and_the_marks_stay_apart(
    board: Board,
) -> None:
    mvp = board.api.post("/api/board/states", json={"name": "MVP", "show_on_card": True})
    mvp.raise_for_status()
    state_id = next(s["id"] for s in mvp.json()["states"] if s["name"] == "MVP")
    bug = _add(board.api, "Bug", "red", show=True)
    idea = _add(board.api, "idea", "green", show=True)
    zed = _add(board.api, "Zed", "blue", show=True)
    board.create("Mixed", "backlog", state=state_id, labels=[zed["id"], idea["id"], bug["id"]])
    board.api.put(
        "/api/board/rules",
        json={
            "rules": [
                {
                    "action": "label",
                    "when": _when(bug["id"]),
                    "params": {"text": "a mark", "tone": "yellow"},
                }
            ]
        },
    ).raise_for_status()
    board.open()
    chips = board.card("Mixed").locator(".task-card__tags li")
    # one collection, sorted by text ignoring case (Bug, idea, MVP, Zed), cut after three, and "+1" for the rest
    expect(chips).to_have_text(["Bug", "idea", "MVP", "+1"])
    expect(board.card("Mixed").locator(".task-card__tags li[data-chip-kind='state']")).to_have_text(
        "MVP"
    )
    expect(chips.nth(3)).to_have_attribute("title", "Zed")
    # the same look for the status and the labels: they are chips of one list
    kinds = chips.evaluate_all("els => els.map(e => e.className)")
    assert all("card-tag" in k for k in kinds), kinds
    # the mark of the rule stays apart, after the collection
    expect(board.card("Mixed").locator(".task-card__labels .card-label")).to_have_text("a mark")
    assert (
        board.card("Mixed")
        .locator(".task-card__tags")
        .evaluate(
            "list => list.compareDocumentPosition(list.parentElement.querySelector('.task-card__labels')) & Node.DOCUMENT_POSITION_FOLLOWING"
        )
    )
