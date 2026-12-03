"""Uploading a text file in the Workbench window of a card (card #368): the button and the drop, the group "Manual upload", a taken name asks for another
one in a dialog and nothing is overwritten, a PDF is refused with its reason, a file the user uploaded can be removed after a confirmation (a file a node
wrote has no removal)."""

from __future__ import annotations

import httpx
from playwright.sync_api import FilePayload, Locator, Page, expect

from tests.e2e.helpers import Board

DROP = """([name, text]) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([text], name, { type: "text/markdown" }));
    const zone = document.querySelector("[data-wb-drop]");
    for (const type of ["dragenter", "dragover", "drop"]) {
        zone.dispatchEvent(new DragEvent(type, { dataTransfer: transfer, bubbles: true, cancelable: true }));
    }
}"""


def _window(board: Board, title: str) -> Locator:
    board.open().open_card(title).root.locator('[data-card-action="workbench"]').click()
    window = board.page.locator("#workbench-modal")
    expect(window).to_be_visible()
    return window


def _picked(window: Locator, name: str, text: str) -> FilePayload:
    return {"name": name, "mimeType": "text/plain", "buffer": text.encode("utf-8")}


def test_a_file_is_uploaded_by_the_button_and_by_dropping_and_listed_in_manual_upload(
    board: Board, api: httpx.Client
) -> None:
    task = board.create("Upload target")
    window = _window(board, "Upload target")
    page: Page = board.page
    expect(window.locator("[data-wb-empty]")).to_be_visible()
    expect(window.get_by_role("button", name="Upload")).to_be_visible()
    # the button opens the file chooser: here the input gets the file straight
    window.locator("[data-wb-input]").set_input_files(
        _picked(window, "Plan.md", "# Plan\nÜber alles")
    )
    group = window.locator(".workbench__group")
    expect(group).to_have_count(1)
    expect(group.locator(".workbench__toggle")).to_contain_text("Manual upload")
    expect(group.locator(".workbench__group-count")).to_have_text("1 file · 18 B")
    expect(group.locator("[data-file]")).to_have_text(["Plan.md"])
    expect(window.locator("[data-wb-empty]")).to_be_hidden()
    expect(window.locator("[data-wb-summary]")).to_have_text("1 file · 18 B")
    # the file opens as plain text like any other
    group.locator('[data-file][data-path="Plan.md"]').click()
    expect(window.locator("[data-wb-text]")).to_have_text("# Plan\nÜber alles")
    # dropping files on the window uploads them too; while they are over it the window says so
    page.evaluate(DROP, ["dropped.md", "dropped text"])
    expect(group.locator("[data-file]")).to_have_text(["dropped.md", "Plan.md"])
    expect(window.locator("[data-wb-drop]")).not_to_have_class("is-dropping")
    uploads = api.get(f"/api/tasks/{task['id']}/workbench").json()["uploads"]
    assert sorted(f["path"] for f in uploads) == ["Plan.md", "dropped.md"]
    assert api.get(f"/api/tasks/{task['id']}/executions").json()["items"] == []


def test_a_taken_name_opens_the_dialog_to_rename_and_nothing_is_overwritten(
    board: Board, api: httpx.Client
) -> None:
    task = board.create("Taken name")
    window = _window(board, "Taken name")
    page = board.page
    window.locator("[data-wb-input]").set_input_files(_picked(window, "Plan.md", "first"))
    expect(window.locator(".workbench__group [data-file]")).to_have_text(["Plan.md"])
    # the same name, in another case: the dialog opens with the free name offered and the reason
    window.locator("[data-wb-input]").set_input_files(_picked(window, "PLAN.MD", "second"))
    rename = page.locator("#rename-upload-modal")
    expect(rename).to_be_visible()
    expect(rename.locator(".modal__title")).to_have_text("Choose another name")
    name = rename.get_by_label("File name")
    expect(name).to_have_value("PLAN-1.MD")
    expect(rename.locator("[data-form-error]")).to_contain_text("is in the Workbench already")
    # taken again: the dialog stays and says why; nothing is lost
    name.fill("plan.md")
    rename.get_by_role("button", name="Upload").click()
    expect(rename.locator("[data-form-error]")).to_contain_text(
        "'plan.md' is in the Workbench already"
    )
    expect(rename).to_be_visible()
    name.fill("Plan v2.md")
    name.press("Enter")
    expect(rename).to_be_hidden()
    expect(window.locator(".workbench__group [data-file]")).to_have_text(["Plan v2.md", "Plan.md"])
    texts = {
        f["path"]: api.get(f"/api/tasks/{task['id']}/workbench/{f['id']}").json()["text"]
        for f in api.get(f"/api/tasks/{task['id']}/workbench").json()["uploads"]
    }
    assert texts == {"Plan.md": "first", "Plan v2.md": "second"}
    # cancelling the dialog skips the file and says so
    window.locator("[data-wb-input]").set_input_files(_picked(window, "plan.md", "third"))
    expect(rename).to_be_visible()
    rename.get_by_role("button", name="Cancel").click()
    expect(rename).to_be_hidden()
    expect(window.locator("[data-wb-upload-error]")).to_contain_text("plan.md was not uploaded")
    assert len(api.get(f"/api/tasks/{task['id']}/workbench").json()["uploads"]) == 2


def test_a_pdf_and_a_binary_file_are_refused_with_the_reason_and_a_good_one_goes_on(
    board: Board, api: httpx.Client
) -> None:
    task = board.create("Refusals")
    window = _window(board, "Refusals")
    window.locator("[data-wb-input]").set_input_files(
        [
            FilePayload(name="report.pdf", mimeType="application/pdf", buffer=b"%PDF-1.7\n1 0 obj"),
            FilePayload(name="blob.txt", mimeType="text/plain", buffer=b"abc\x00def"),
            FilePayload(name="ok.txt", mimeType="text/plain", buffer=b"fine"),
        ]
    )
    error = window.locator("[data-wb-upload-error]")
    expect(error).to_be_visible()
    expect(error).to_contain_text("report.pdf was not uploaded")
    expect(error).to_contain_text("binary file; only text files are accepted")
    expect(error).to_contain_text("blob.txt was not uploaded")
    expect(window.locator(".workbench__group [data-file]")).to_have_text(["ok.txt"])
    assert [f["path"] for f in api.get(f"/api/tasks/{task['id']}/workbench").json()["uploads"]] == [
        "ok.txt"
    ]
    # the next upload clears the old message
    window.locator("[data-wb-input]").set_input_files(
        {"name": "two.txt", "mimeType": "text/plain", "buffer": b"2"}
    )
    expect(error).to_be_hidden()


def test_a_file_the_user_uploaded_is_removed_after_a_confirmation(
    board: Board, api: httpx.Client
) -> None:
    task = board.create("Remove upload")
    window = _window(board, "Remove upload")
    page = board.page
    window.locator("[data-wb-input]").set_input_files(
        [
            FilePayload(name="keep.txt", mimeType="text/plain", buffer=b"k"),
            FilePayload(name="drop.txt", mimeType="text/plain", buffer=b"d"),
        ]
    )
    expect(window.locator(".workbench__group [data-file]")).to_have_text(["drop.txt", "keep.txt"])
    window.get_by_role("button", name="Remove: drop.txt").click()
    confirm = page.locator("#delete-upload-modal")
    expect(confirm).to_be_visible()
    expect(confirm.locator("[data-confirm-message]")).to_contain_text("drop.txt")
    confirm.get_by_role("button", name="Cancel").click()
    expect(confirm).to_be_hidden()
    assert len(api.get(f"/api/tasks/{task['id']}/workbench").json()["uploads"]) == 2
    window.get_by_role("button", name="Remove: drop.txt").click()
    confirm.get_by_role("button", name="Remove", exact=True).click()
    expect(confirm).to_be_hidden()
    expect(window.locator(".workbench__group [data-file]")).to_have_text(["keep.txt"])
    assert [f["path"] for f in api.get(f"/api/tasks/{task['id']}/workbench").json()["uploads"]] == [
        "keep.txt"
    ]
    # the name is free again
    window.locator("[data-wb-input]").set_input_files(
        {"name": "drop.txt", "mimeType": "text/plain", "buffer": b"again"}
    )
    expect(window.locator(".workbench__group [data-file]")).to_have_text(["drop.txt", "keep.txt"])
