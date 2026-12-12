"""A link to one file of a card's Workbench (card #578, ADR-123 and ADR-077 addenda) in the browser: "Copy link" copies a Markdown link, the link in a
comment or in the text of a card opens the Workbench on that file in the same window (also an old download address), a file or card that is gone is a
notice with OK and the window stays where it was, a persisted file's link outlives its execution, and the address typed in the address bar opens the
board, the card and the file."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import Board, Dialog, eventually, start, wait_executions
from tests.e2e.test_workbench import HELLO, _keeping_pipeline

GONE_FILE = (
    "This file is no longer available. The possible reasons: its execution was deleted, the file was removed, "
    "or the Workbench of an archived card was cleaned up."
)
GONE_CARD = "This file is no longer available: its card does not exist any more (it was deleted)."


def _kept_card(
    board: Board, api: httpx.Client, title: str, pipeline: dict[str, Any] | None = None
) -> tuple[dict[str, Any], dict[str, str]]:
    """A card whose run kept hello.txt and notes/two.md: the card and the ids of its files by path."""
    pipeline = pipeline or _keeping_pipeline(api)
    task = board.create(title)
    start(api, task, pipeline)
    wait_executions(api, task, ["done"])
    listed = api.get(f"/api/tasks/{task['id']}/workbench").json()
    files = {f["path"]: f["id"] for f in listed["executions"][0]["files"]}
    return task, files


def _execution_id(api: httpx.Client, task: dict[str, Any]) -> str:
    return str(api.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]["id"])


def _window(page: Page) -> Locator:
    return page.locator("#workbench-modal")


def _expect_open_on(page: Page, path: str, text: str) -> None:
    """The Workbench window is open on the file: its name, its text, its row marked."""
    window = _window(page)
    expect(window).to_be_visible()
    expect(window.locator("[data-wb-name]")).to_have_text(path)
    expect(window.locator("[data-wb-text]")).to_have_text(text)
    expect(window.locator(f'[data-file][data-path="{path}"]')).to_have_attribute(
        "aria-current", "true"
    )


def _notice(page: Page) -> Locator:
    return page.locator("#delete-upload-modal")


def _expect_notice(page: Page, message: str) -> None:
    notice = _notice(page)
    expect(notice).to_be_visible()
    expect(notice.locator(".modal__title")).to_have_text("File no longer available")
    expect(notice.locator("[data-confirm-message]")).to_have_text(message)
    expect(notice.locator("[data-confirm]")).to_be_hidden()  # a notice: nothing to confirm, only OK
    expect(_window(page)).to_be_hidden()


def _acknowledge(page: Page) -> None:
    _notice(page).get_by_role("button", name="OK", exact=True).click()
    expect(_notice(page)).to_be_hidden()


def _comment(api: httpx.Client, task: dict[str, Any], body: str) -> None:
    response = api.post(f"/api/tasks/{task['id']}/comments", json={"body": body})
    assert response.status_code == 201, response.text


def test_copy_link_pasted_into_a_comment_opens_the_workbench_on_the_file_in_this_window(
    board: Board, api: httpx.Client, base_url: str
) -> None:
    task, files = _kept_card(board, api, "Linked")
    page = board.page
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=base_url)
    dialog = board.open().open_card("Linked")
    dialog.root.locator('[data-card-action="workbench"]').click()
    window = _window(page)
    expect(window.locator("[data-row]")).to_have_count(2)  # the rows are loaded before one is read
    # "Copy link" is the first entry of the row, before Download
    row = window.locator("[data-row]").filter(has=page.locator('[data-path="hello.txt"]'))
    assert [e.get_attribute("data-file-tool") for e in row.locator(".workbench__tools > *").all()][
        :2
    ] == ["link", "download"]
    window.get_by_role("button", name="Copy link: hello.txt").click()
    link = f"[hello.txt]({base_url}/artifacts/{task['number']}/workbench/{files['hello.txt']})"
    # the rows are drawn again when an event of the card's executions comes in: the clipboard says what was copied
    eventually(lambda: page.evaluate("navigator.clipboard.readText()"), link)
    # the open file has it beside its Download too, with the path of a file in a folder, and says "Copied" with the tick of the copy button
    window.locator('[data-file][data-path="notes/two.md"]').click()
    expect(window.locator("[data-wb-name]")).to_have_text("notes/two.md")
    head = window.locator(".workbench__file-actions .workbench__copy-link")
    expect(head).to_have_attribute("aria-label", "Copy link")
    head.click()
    expect(head).to_have_attribute("data-state", "copied")
    expect(head).to_have_attribute("aria-label", "Copied")
    assert page.evaluate("navigator.clipboard.readText()") == (
        f"[notes/two.md]({base_url}/artifacts/{task['number']}/workbench/{files['notes/two.md']})"
    )
    window.get_by_role("button", name="Close", exact=True).click()
    expect(window).to_be_hidden()
    # pasted into a comment, it is a link with the Workbench's icon; a click opens the window on the file, the page stays
    dialog.open_comments()
    dialog.write_comment(f"See {link}")
    anchor = dialog.comments.locator("a.md-link--workbench")
    expect(anchor).to_have_text("hello.txt")
    expect(anchor).not_to_have_attribute("target", "_blank")
    address = page.url
    anchor.click()
    _expect_open_on(page, "hello.txt", HELLO)
    assert page.url == address and len(page.context.pages) == 1, "no new tab, no other page"
    expect(dialog.root).to_be_visible()  # the card's window stays below


def test_an_old_download_address_and_a_link_to_another_card_open_the_workbench(
    board: Board, api: httpx.Client
) -> None:
    owner, files = _kept_card(board, api, "Has the file")
    body = (
        f"Old: [the download](/api/tasks/{owner['id']}/workbench/{files['hello.txt']}/download)\n\n"
        f"Other card: [two](/artifacts/{owner['number']}/workbench/{files['notes/two.md']})"
    )
    board.create("Points at it", body=body)
    page = board.page
    dialog = board.open().open_card("Points at it")
    old = dialog.view_body.locator("a.md-link--workbench", has_text="the download")
    expect(old).to_have_attribute(
        "href", f"/artifacts/{owner['id']}/workbench/{files['hello.txt']}"
    )
    old.click()
    _expect_open_on(page, "hello.txt", HELLO)
    assert len(page.context.pages) == 1
    _window(page).get_by_role("button", name="Close", exact=True).click()
    dialog.view_body.locator("a.md-link--workbench", has_text="two").click()
    _expect_open_on(
        page, "notes/two.md", "# Two\n<b>not html</b>"
    )  # the Workbench of the other card
    expect(dialog.view_title).to_have_text("Points at it")


def test_a_file_or_a_card_that_is_gone_is_a_notice_and_ok_leaves_the_card_open(
    board: Board, api: httpx.Client
) -> None:
    pipeline = _keeping_pipeline(api)
    task, files = _kept_card(board, api, "Lost file", pipeline)
    other, other_files = _kept_card(board, api, "Lost card", pipeline)
    _comment(api, task, f"[mine](/artifacts/{task['number']}/workbench/{files['hello.txt']})")
    _comment(
        api, task, f"[theirs](/artifacts/{other['number']}/workbench/{other_files['hello.txt']})"
    )
    execution = _execution_id(api, task)
    assert api.delete(f"/api/tasks/{task['id']}/executions/{execution}").status_code in (200, 204)
    assert api.delete(f"/api/tasks/{other['id']}").status_code in (200, 204)
    page = board.page
    dialog = board.open().open_card("Lost file").open_comments()
    expect(dialog.comment_items).to_have_count(2)
    dialog.comments.locator("a.md-link--workbench", has_text="mine").click()
    _expect_notice(page, GONE_FILE)
    _acknowledge(page)
    expect(dialog.root).to_be_visible()
    expect(dialog.view_title).to_have_text("Lost file")
    dialog.comments.locator("a.md-link--workbench", has_text="theirs").click()
    _expect_notice(page, GONE_CARD)
    _acknowledge(page)
    expect(dialog.root).to_be_visible()


def test_the_link_of_a_persisted_file_outlives_its_execution(
    board: Board, api: httpx.Client
) -> None:
    task, files = _kept_card(board, api, "Kept for good")
    persisted = api.post(f"/api/tasks/{task['id']}/workbench/{files['hello.txt']}/persist")
    assert persisted.status_code == 200, persisted.text
    _comment(api, task, f"[kept](/artifacts/{task['number']}/workbench/{files['hello.txt']})")
    execution = _execution_id(api, task)
    assert api.delete(f"/api/tasks/{task['id']}/executions/{execution}").status_code in (200, 204)
    page = board.page
    dialog = board.open().open_card("Kept for good").open_comments()
    dialog.comments.locator("a.md-link--workbench", has_text="kept").click()
    _expect_open_on(page, "hello.txt", HELLO)
    expect(
        _window(page).locator(".workbench__group", has=page.locator('[data-path="hello.txt"]'))
    ).to_contain_text("Persisted")


def test_the_address_in_the_address_bar_opens_the_board_the_card_and_the_file(
    board: Board, api: httpx.Client, base_url: str
) -> None:
    task, files = _kept_card(board, api, "By address")
    page = board.page
    page.goto(f"{base_url}/artifacts/{task['number']}/workbench/{files['notes/two.md']}")
    dialog = board.open_card_state()
    expect(dialog.number).to_have_text(f"#{task['number']}")
    _expect_open_on(page, "notes/two.md", "# Two\n<b>not html</b>")
    # an archived card opens read only, as from the archive, with its Workbench on the file
    assert api.post(f"/api/tasks/{task['id']}/archive").status_code == 200
    page.goto(f"{base_url}/artifacts/{task['number']}/workbench/{files['hello.txt']}")
    dialog = Dialog(page)
    expect(dialog.root).to_have_attribute("data-readonly", "")
    _expect_open_on(page, "hello.txt", HELLO)
    # a card that is gone: the board and the notice, nothing else opens
    gone = board.create("Deleted")
    assert api.delete(f"/api/tasks/{gone['id']}").status_code in (200, 204)
    page.goto(f"{base_url}/artifacts/{gone['number']}/workbench/{files['hello.txt']}")
    _expect_notice(page, GONE_CARD)
    _acknowledge(page)
    expect(dialog.root).to_be_hidden()
    expect(page.locator(".lane")).to_have_count(3)
