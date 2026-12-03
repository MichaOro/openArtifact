"""The Comments tab of the artifact dialog (ADR-055): writing, editing, deleting, who wrote what, live updates and the
link from a run's comment to its execution."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import expect

from tests.e2e.helpers import Board, Dialog, start, wait_executions
from tests.helpers import build_definition, build_pipeline, connect, kind_of, link, node


def _comment(api: httpx.Client, task: dict[str, Any], body: str, **extra: Any) -> dict[str, Any]:
    response = api.post(f"/api/tasks/{task['id']}/comments", json={"body": body, **extra})
    response.raise_for_status()
    made: dict[str, Any] = response.json()
    return made


REPORT_END = "END-OF-THE-REPORT"
REPORT = (
    "# Report\n\n"
    + "\n\n".join(
        f"Paragraph {n}: **bold** and `code` as written, with some more words to fill the line."
        for n in range(1, 330)
    )
    + f"\n\n{REPORT_END}"
)  # about 33 000 characters of Markdown


RUN_TEXT = (
    " ".join(f"word{n}" for n in range(1, 260)) + " END-OF-THE-RUN-TEXT"
)  # one line of about 2 000 characters: the most a node setting holds


def _open(board: Board) -> Dialog:
    return board.open().open_card("Item").open_comments()


def test_the_tab_starts_empty_and_a_comment_is_written_with_ctrl_enter(board: Board) -> None:
    task = board.create("Item")
    dialog = _open(board)
    expect(dialog.comments.locator("[data-comments-empty]")).to_be_visible()
    send = dialog.comment_send
    expect(send).to_have_attribute("aria-disabled", "true")
    box = dialog.comments.locator("[data-comments-input]")
    box.fill("first line\nsecond line")
    expect(send).to_have_attribute("aria-disabled", "false")
    box.press("Control+Enter")
    expect(dialog.comment_items).to_have_count(1)
    item = dialog.comment_items.first
    expect(item.locator("[data-comment-author]")).to_have_text("You")
    avatar = item.locator(".avatar")
    expect(avatar).to_have_attribute("aria-label", "User")
    expect(avatar).to_have_attribute("data-kind", "user")
    expect(avatar).to_have_text("")  # the kind is the icon, not a word
    expect(item.locator(".history-chip")).to_have_count(0)
    # the line break is kept; the text is not markup
    expect(item.locator("[data-comment-body]")).to_have_text("first line\nsecond line")
    expect(box).to_have_value("")
    expect(dialog.tab("comments").locator("[data-comments-count]")).to_have_text("1")
    stored = board.api.get(f"/api/tasks/{task['id']}/comments").json()
    assert [c["body"] for c in stored] == ["first line\nsecond line"]


def test_html_in_a_comment_is_shown_as_text(board: Board) -> None:
    task = board.create("Item")
    _comment(board.api, task, "<b>bold</b> <img src=x onerror=alert(1)>")
    dialog = _open(board)
    body = dialog.comment_items.first.locator("[data-comment-body]")
    expect(body).to_have_text("<b>bold</b> <img src=x onerror=alert(1)>")
    expect(body.locator("b, img")).to_have_count(0)


def test_comments_are_oldest_first_and_the_view_ends_at_the_newest(
    board: Board,
) -> None:
    task = board.create("Item")
    _comment(board.api, task, "one")
    for i in range(2, 31):
        _comment(board.api, task, f"comment {i}")
    dialog = _open(board)
    expect(dialog.comment_items).to_have_count(
        10
    )  # the newest ten; the older ones are behind "Show 20 older comments"
    expect(dialog.comment_items.first.locator("[data-comment-body]")).to_have_text("comment 21")
    expect(dialog.comment_items.last.locator("[data-comment-body]")).to_have_text("comment 30")
    board.page.wait_for_function(
        "() => { const e = document.querySelector('[data-comments-scroll]');"
        " return e.scrollHeight > e.clientHeight && e.scrollHeight - e.scrollTop - e.clientHeight < 8; }"
    )  # it overflows and ends at the newest one
    dialog.comments_fold.click()
    expect(dialog.comment_items).to_have_count(30)  # all of them, still oldest first
    expect(dialog.comment_items.first.locator("[data-comment-body]")).to_have_text("one")
    expect(dialog.comment_items.last.locator("[data-comment-body]")).to_have_text("comment 30")


def test_a_comment_is_edited_in_place_and_says_edited(board: Board) -> None:
    task = board.create("Item")
    _comment(board.api, task, "draft")
    dialog = _open(board)
    item = dialog.comment_items.first
    expect(item.locator("[data-comment-edited]")).to_be_hidden()
    item.locator("[data-comment-more]").click()
    board.page.get_by_role("menuitem", name="Edit").click()
    area = item.locator("[data-comment-edit-input]")
    expect(area).to_be_focused()
    area.fill("final text")
    item.get_by_role("button", name="Save").click()
    expect(item.locator("[data-comment-body]")).to_have_text("final text")
    expect(item.locator("[data-comment-edited]")).to_be_visible()
    assert board.api.get(f"/api/tasks/{task['id']}/comments").json()[0]["body"] == "final text"


def test_escape_cancels_an_edit_without_closing_the_dialog(board: Board) -> None:
    task = board.create("Item")
    _comment(board.api, task, "keep me")
    dialog = _open(board)
    item = dialog.comment_items.first
    item.locator("[data-comment-more]").click()
    board.page.get_by_role("menuitem", name="Edit").click()
    item.locator("[data-comment-edit-input]").fill("changed but not saved")
    board.page.keyboard.press("Escape")
    expect(dialog.root).to_be_visible()
    expect(item.locator("[data-comment-body]")).to_have_text("keep me")


def test_a_comment_is_deleted_after_a_confirmation(board: Board) -> None:
    task = board.create("Item")
    _comment(board.api, task, "gone soon")
    _comment(board.api, task, "stays")
    dialog = _open(board)
    dialog.comment_items.first.locator("[data-comment-more]").click()
    board.page.get_by_role("menuitem", name="Delete").click()
    confirm = board.page.locator("#delete-comment-modal")
    expect(confirm).to_contain_text("the comment of You")
    confirm.locator("[data-confirm]").click()
    expect(dialog.comment_items).to_have_count(1)
    expect(dialog.comment_items.first.locator("[data-comment-body]")).to_have_text("stays")
    assert [c["body"] for c in board.api.get(f"/api/tasks/{task['id']}/comments").json()] == [
        "stays"
    ]


def test_a_comment_from_another_client_appears_changes_and_disappears_live(board: Board) -> None:
    task = board.create("Item")
    dialog = _open(board)
    made = _comment(board.api, task, "from a script")
    expect(dialog.comment_items).to_have_count(1)
    board.api.patch(
        f"/api/tasks/{task['id']}/comments/{made['id']}", json={"body": "changed by a script"}
    ).raise_for_status()
    expect(dialog.comment_items.first.locator("[data-comment-body]")).to_have_text(
        "changed by a script"
    )
    expect(dialog.comment_items.first.locator("[data-comment-edited]")).to_be_visible()
    board.api.delete(f"/api/tasks/{task['id']}/comments/{made['id']}").raise_for_status()
    expect(dialog.comment_items).to_have_count(0)
    expect(dialog.comments.locator("[data-comments-empty]")).to_be_visible()


def test_a_comment_of_another_artifact_does_not_show(board: Board) -> None:
    task, other = board.create("Item"), board.create("Other")
    dialog = _open(board)
    _comment(board.api, other, "not for this one")
    _comment(board.api, task, "for this one")
    expect(dialog.comment_items).to_have_count(1)
    expect(dialog.comment_items.first.locator("[data-comment-body]")).to_have_text("for this one")


def test_only_the_own_comments_offer_edit_and_delete_a_run_comment_or_an_answer_offers_none(
    board: Board,
) -> None:
    """The writer edits and deletes (ADR-055 addendum): a comment of the user has Edit and Delete; the comment a node wrote and an answer have no menu at all."""
    task = board.create("Item")
    pipeline = build_pipeline(board.api, stages=1)
    definition = build_definition(board.api, "Say", output=None, fail_enabled=True)
    trigger, output = (
        kind_of(board.api, definition, "trigger"),
        kind_of(board.api, definition, "output"),
    )
    writer = node(
        board.api, definition, "artifact", name="Reviewer",
        config={"operation": "Add comment", "text": "Reviewed by the pipeline"},
    )  # fmt: skip
    connect(board.api, definition, trigger, "out", writer, "in")
    connect(board.api, definition, writer, "pass", output, "pass")
    connect(board.api, definition, writer, "fail", output, "fail")
    link(board.api, pipeline, pipeline["stages"][0][1], definition)
    start(board.api, task, pipeline)
    wait_executions(board.api, task, ["done"])
    _comment(board.api, task, "my own note")
    dialog = _open(board)
    run_item = dialog.comment_items.filter(has_text="Reviewed by the pipeline")
    mine = dialog.comment_items.filter(has_text="my own note")
    expect(
        run_item.locator("[data-comment-more]")
    ).to_be_hidden()  # not the user's to edit or to delete
    mine.locator("[data-comment-more]").click()
    expect(board.page.get_by_role("menuitem", name="Edit")).to_be_visible()
    expect(board.page.get_by_role("menuitem", name="Delete")).to_be_visible()
    # the server refuses the same edit too, whatever the page offers
    run_id = next(
        c["id"]
        for c in board.api.get(f"/api/tasks/{task['id']}/comments").json()
        if c["author_kind"] == "run"
    )
    refused = board.api.patch(f"/api/tasks/{task['id']}/comments/{run_id}", json={"body": "x"})
    assert refused.status_code == 403
    assert refused.json()["code"] == "not_editable"
    gone = board.api.delete(f"/api/tasks/{task['id']}/comments/{run_id}")
    assert gone.status_code == 403
    assert gone.json()["code"] == "not_deletable"


def test_a_comment_written_by_a_run_links_to_its_execution(board: Board) -> None:
    task = board.create("Item")
    pipeline = build_pipeline(board.api, stages=1)
    definition = build_definition(board.api, "Say", output=None, fail_enabled=True)
    trigger, output = (
        kind_of(board.api, definition, "trigger"),
        kind_of(board.api, definition, "output"),
    )
    writer = node(
        board.api, definition, "artifact", name="Reviewer",
        config={"operation": "Add comment", "text": "Reviewed by the pipeline"},
    )  # fmt: skip
    connect(board.api, definition, trigger, "out", writer, "in")
    connect(board.api, definition, writer, "pass", output, "pass")
    connect(board.api, definition, writer, "fail", output, "fail")
    link(board.api, pipeline, pipeline["stages"][0][1], definition)
    start(board.api, task, pipeline)
    wait_executions(board.api, task, ["done"])
    dialog = _open(board)
    item = dialog.comment_items.first
    expect(item.locator("[data-comment-author]")).to_have_text("Reviewer")
    expect(item.locator(".avatar")).to_have_attribute("aria-label", "Run")
    expect(item.locator(".avatar")).to_have_attribute("data-kind", "run")
    anchor = item.locator("[data-comment-run]")
    expect(anchor).to_be_visible()
    execution = board.api.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    expect(anchor).to_have_attribute(
        "href",
        # the link names where it came from, so the execution page's Back button returns to this card (ADR-089)
        f"/artifacts/{task['number']}/executions/{execution['id']}?from=card:{task['number']}",
    )


def _allow_clipboard(board: Board, base_url: str) -> None:
    board.page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=base_url)


def test_a_long_comment_is_shown_cut_and_copies_and_expands_with_the_text_as_written(
    board: Board, base_url: str
) -> None:
    """Card #446: copy and the reader window for a long comment, the text as written (not the rendered Markdown)."""
    task = board.create("Item")
    _comment(board.api, task, REPORT)
    _allow_clipboard(board, base_url)
    dialog = _open(board)
    item = dialog.comment_items.first
    body = item.locator("[data-comment-body]")
    copy = item.get_by_role("button", name="Copy")
    expand = item.get_by_role("button", name="Expand")
    expect(copy).to_be_visible()
    expect(expand).to_be_visible()
    # cut: the comment is a few lines high, not a wall of 33 000 characters
    height = body.evaluate("(el) => el.getBoundingClientRect().height")
    line = body.evaluate("(el) => parseFloat(getComputedStyle(el).lineHeight)")
    assert height <= 13 * line, (height, line)
    copy.click()
    assert (
        board.page.evaluate("navigator.clipboard.readText()") == REPORT
    )  # all of it, with its Markdown signs
    expand.click()
    reader = board.page.locator("#reader-modal")
    expect(reader).to_be_visible()
    expect(reader.locator("[data-reader-body]")).to_contain_text(REPORT_END)  # the whole text
    expect(reader.get_by_role("button", name="Expand")).to_have_count(0)
    board.page.evaluate("navigator.clipboard.writeText('')")
    reader.get_by_role("button", name="Copy").click()
    assert board.page.evaluate("navigator.clipboard.readText()") == REPORT
    board.page.keyboard.press("Escape")
    expect(reader).to_be_hidden()
    expect(dialog.comment_items).to_have_count(1)  # Escape closed the reader only


def test_a_short_comment_has_no_expand_control(board: Board) -> None:
    task = board.create("Item")
    _comment(board.api, task, "line one\nline two\nline three")
    item = _open(board).comment_items.first
    expect(item.locator("[data-comment-body]")).to_have_text("line one\nline two\nline three")
    expect(item.get_by_role("button", name="Copy")).to_be_visible()  # more than one line: copy
    expect(item.get_by_role("button", name="Expand")).to_be_hidden()  # but it is whole in its room


def test_a_long_comment_of_a_run_is_copied_and_expanded_like_any_other(
    board: Board, base_url: str
) -> None:
    task = board.create("Item")
    pipeline = build_pipeline(board.api, stages=1)
    definition = build_definition(board.api, "Say", output=None, fail_enabled=True)
    trigger, output = (
        kind_of(board.api, definition, "trigger"),
        kind_of(board.api, definition, "output"),
    )
    writer = node(
        board.api, definition, "artifact", name="Reviewer",
        config={"operation": "Add comment", "text": RUN_TEXT},
    )  # fmt: skip
    connect(board.api, definition, trigger, "out", writer, "in")
    connect(board.api, definition, writer, "pass", output, "pass")
    connect(board.api, definition, writer, "fail", output, "fail")
    link(board.api, pipeline, pipeline["stages"][0][1], definition)
    start(board.api, task, pipeline)
    wait_executions(board.api, task, ["done"])
    _allow_clipboard(board, base_url)
    item = _open(board).comment_items.first
    expect(item.locator(".avatar")).to_have_attribute("data-kind", "run")
    item.get_by_role("button", name="Copy").click()
    assert board.page.evaluate("navigator.clipboard.readText()") == RUN_TEXT
    item.get_by_role("button", name="Expand").click()
    expect(board.page.locator("#reader-modal [data-reader-body]")).to_contain_text(
        "END-OF-THE-RUN-TEXT"
    )
