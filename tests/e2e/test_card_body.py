"""The body with its ${card.x} filled in, in the browser (ADR-064 addendum): the read view shows the finished text
with a calm marker and a toggle, Edit shows the original, the board's card shows the filled in first words, a
reference to nothing is named after the save, and an open dialog follows a field that changes."""

from __future__ import annotations

from playwright.sync_api import expect

from tests.e2e.helpers import Board, Dialog, eventually

FIELDS = [{"name": "test", "label": "Test", "kind": "text"}]
BODY = "Elias: ${card.test} in ${card.title}"


def _define(board: Board) -> None:
    board.api.put("/api/artifact-fields", json={"fields": FIELDS}).raise_for_status()


def test_the_read_view_shows_the_finished_text_and_edit_the_original(board: Board) -> None:
    _define(board)
    board.api.post(
        "/api/tasks",
        json={"title": "Leuchtturm", "body": BODY, "fields": {"test": "erwachte"}},
    ).raise_for_status()
    board.open()
    card = board.card("Leuchtturm")
    expect(card.locator(".task-card__body")).to_have_text("Elias: erwachte in Leuchtturm")
    dialog = board.open_card("Leuchtturm")
    body = dialog.root.locator("[data-view-body]")
    expect(body).to_have_text("Elias: erwachte in Leuchtturm")
    expect(dialog.root.locator("[data-view-note]")).to_have_count(
        0
    )  # no marker, no switch: Edit shows what was written
    dialog.root.locator("[data-view-edit]").click()
    expect(dialog.root.locator("[name=body]")).to_have_value(BODY)


def test_a_body_without_a_reference_has_no_marker(board: Board) -> None:
    _define(board)
    board.create("Plain", body="just words")
    board.open()
    dialog = board.open_card("Plain")
    expect(dialog.root.locator("[data-view-body]")).to_have_text("just words")


def test_saving_a_reference_to_nothing_saves_and_says_so_calmly(board: Board) -> None:
    _define(board)
    board.create("Card", body="plain")
    board.open()
    dialog = board.open_card("Card")
    dialog.root.locator("[data-view-edit]").click()
    dialog.root.locator("[name=body]").fill("see ${card.nope}")
    dialog.root.get_by_role("button", name="Save").click()
    warning = dialog.root.locator("[data-view-warning]")
    expect(warning).to_contain_text("the artifact has no field 'nope'")
    expect(dialog.root.locator("[data-view-body]")).to_have_text("see ${card.nope}")


def test_an_open_dialog_follows_the_field_it_refers_to(board: Board) -> None:
    _define(board)
    task = board.api.post(
        "/api/tasks", json={"title": "Live", "body": "now: ${card.test}", "fields": {"test": "one"}}
    ).json()
    board.open()
    dialog = board.open_card("Live")
    body = dialog.root.locator("[data-view-body]")
    expect(body).to_have_text("now: one")
    board.api.patch(f"/api/tasks/{task['id']}", json={"fields": {"test": "two"}}).raise_for_status()
    eventually(lambda: body.inner_text(), "now: two")


# ── the board's list carries the first words of a long text, the dialog reads the whole one ──

LONG = " ".join(f"w{i}" for i in range(400))  # more words than a preview shows


def test_the_board_asks_for_the_preview_and_the_card_shows_the_first_words(board: Board) -> None:
    board.create("Long", body=LONG)
    listed: list[str] = []
    board.page.on("request", lambda request: listed.append(request.url))
    board.open()
    expect(board.card("Long").locator(".task-card__body")).to_contain_text("w0 w1 w2")
    asked = [u for u in listed if u.split("?")[0].endswith("/api/tasks")]
    assert asked and all(u.endswith("/api/tasks?body=preview") for u in asked), asked
    shown = board.card("Long").locator(".task-card__body").text_content() or ""
    assert "w399" not in shown and shown.endswith("…")


def test_the_dialog_reads_the_whole_text_of_a_card_the_list_cut(board: Board) -> None:
    board.create("Long", body=LONG)
    board.open()
    dialog = board.open_card("Long")
    expect(dialog.view_body).to_contain_text("w399")
    dialog.edit()
    expect(dialog.body_input).to_have_value(LONG)


def test_saving_a_new_title_leaves_the_text_of_a_card_the_list_cut_as_it_was(board: Board) -> None:
    made = board.create("Long", body=LONG)
    board.open()
    dialog = board.open_card("Long")
    expect(dialog.view_body).to_contain_text("w399")
    dialog.edit()
    dialog.title_input.fill("Long, renamed")
    dialog.save()
    expect(dialog.view_title).to_have_text("Long, renamed")
    assert board.api.get(f"/api/tasks/{made['id']}").json()["body"] == LONG
    expect(board.card("Long, renamed").locator(".task-card__body")).to_contain_text("w0 w1 w2")


def test_a_card_whose_text_cannot_be_read_does_not_open_with_an_empty_one(board: Board) -> None:
    made = board.create("Long", body=LONG)
    board.open()
    board.page.route(
        f"**/api/tasks/{made['id']}",
        lambda route: route.abort() if route.request.method == "GET" else route.continue_(),
    )
    board.card("Long").locator(".task-card__title").click()
    expect(board.page.locator("[data-alert]")).to_be_visible()
    expect(Dialog(board.page).root).to_be_hidden()
