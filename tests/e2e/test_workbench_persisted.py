"""Persisting a file of a run in the Workbench window of a card (card #631, ADR-179): the action Persist moves a file into the group "Persisted" with
the line of where it came from, the file stays when its execution is deleted and still downloads; "persist all" takes every file of an execution; a
later run that writes the same name gets the counter; a persisted file is removed after a confirmation."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Locator, expect

from tests.e2e.helpers import Board, start, wait_executions
from tests.e2e.test_workbench import HELLO, _keeping_pipeline


def _window(board: Board, title: str) -> Locator:
    board.open().open_card(title).root.locator('[data-card-action="workbench"]').click()
    window = board.page.locator("#workbench-modal")
    expect(window).to_be_visible()
    return window


def _group(window: Locator, title: str) -> Locator:
    return window.locator(".workbench__group").filter(
        has=window.page.locator(".workbench__toggle", has_text=title)
    )


def _workbench(api: httpx.Client, task: dict[str, Any]) -> dict[str, Any]:
    return api.get(f"/api/tasks/{task['id']}/workbench").json()  # type: ignore[no-any-return]


def test_a_persisted_file_moves_to_its_group_outlives_its_execution_and_downloads(
    board: Board, api: httpx.Client, tmp_path: Any
) -> None:
    pipeline = _keeping_pipeline(api)
    task = board.create("Persist one")
    start(api, task, pipeline)
    wait_executions(api, task, ["done"])
    window = _window(board, "Persist one")
    page = board.page
    run = _group(window, "Execution #1")
    expect(run.locator("[data-file]")).to_have_text(["two.md", "hello.txt"])
    # the actions of a run's file: copy link (card #578), download and persist, in that order, no removal
    row = run.locator("[data-row]").filter(has=page.locator('[data-path="hello.txt"]'))
    expect(row.locator(".workbench__tools > *")).to_have_count(3)
    assert [
        e.get_attribute("data-file-tool") for e in row.locator(".workbench__tools > *").all()
    ] == [
        "link",
        "download",
        "persist",
    ]
    expect(window.locator("[data-remove]")).to_have_count(0)
    window.get_by_role("button", name="Persist: hello.txt").click()
    kept = _group(window, "Persisted")
    expect(kept.locator("[data-file]")).to_have_text(["hello.txt"])
    expect(kept.locator(".workbench__origin")).to_contain_text(
        "From execution #1 · Keep hello · persisted"
    )
    expect(run.locator("[data-file]")).to_have_text(["two.md"])
    # a persisted file has copy link, download and remove, no persist
    kept_row = kept.locator("[data-row]")
    assert [
        e.get_attribute("data-file-tool") for e in kept_row.locator(".workbench__tools > *").all()
    ] == [
        "link",
        "download",
        "remove",
    ]
    # the execution is deleted: the window reads again, the persisted file stays, the other file goes with it
    execution = api.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]["id"]
    assert api.delete(f"/api/tasks/{task['id']}/executions/{execution}").status_code in (200, 204)
    expect(window.locator(".workbench__toggle", has_text="Execution #1")).to_have_count(0)
    expect(kept.locator("[data-file]")).to_have_text(["hello.txt"])
    kept.locator('[data-file][data-path="hello.txt"]').click()
    expect(window.locator("[data-wb-text]")).to_have_text(HELLO)
    with page.expect_download() as download:
        kept_row.locator(".workbench__download").click()
    assert download.value.suggested_filename == "hello.txt"
    path = tmp_path / "hello.txt"
    download.value.save_as(path)
    assert path.read_text(encoding="utf-8") == HELLO
    listed = _workbench(api, task)
    assert listed["executions"] == [] and [f["path"] for f in listed["persisted"]] == ["hello.txt"]


def test_persist_all_takes_every_file_and_a_later_run_numbers_the_name(
    board: Board, api: httpx.Client
) -> None:
    pipeline = _keeping_pipeline(api)
    task = board.create("Persist all")
    start(api, task, pipeline)
    wait_executions(api, task, ["done"])
    window = _window(board, "Persist all")
    execution = api.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]["id"]
    window.locator(f'[data-persist-all="{execution}"]').click()
    kept = _group(window, "Persisted")
    expect(kept.locator("[data-file]")).to_have_text(["two.md", "hello.txt"])
    expect(window.locator(".workbench__toggle", has_text="Execution #1")).to_have_count(0)
    # a later run writes the same names: it gets the counter, the persisted files stay as they are
    start(api, task, pipeline)
    wait_executions(api, task, ["done", "done"])
    later = _group(window, "Execution #2")
    expect(later.locator("[data-file]")).to_have_text(["two-1.md", "hello-1.txt"])
    expect(kept.locator("[data-file]")).to_have_text(["two.md", "hello.txt"])
    listed = _workbench(api, task)
    assert sorted(f["path"] for f in listed["persisted"]) == ["hello.txt", "notes/two.md"]


def test_a_persisted_file_is_removed_after_a_confirmation(board: Board, api: httpx.Client) -> None:
    pipeline = _keeping_pipeline(api)
    task = board.create("Remove persisted")
    start(api, task, pipeline)
    wait_executions(api, task, ["done"])
    window = _window(board, "Remove persisted")
    page = board.page
    window.get_by_role("button", name="Persist: hello.txt").click()
    kept = _group(window, "Persisted")
    expect(kept.locator("[data-file]")).to_have_text(["hello.txt"])
    window.get_by_role("button", name="Remove: hello.txt").click()
    confirm = page.locator("#delete-upload-modal")
    expect(confirm).to_be_visible()
    expect(confirm.locator(".modal__title")).to_have_text("Remove persisted file")
    expect(confirm.locator("[data-confirm-message]")).to_contain_text("hello.txt")
    confirm.get_by_role("button", name="Cancel").click()
    expect(confirm).to_be_hidden()
    assert len(_workbench(api, task)["persisted"]) == 1
    window.get_by_role("button", name="Remove: hello.txt").click()
    confirm.get_by_role("button", name="Remove", exact=True).click()
    expect(confirm).to_be_hidden()
    expect(window.locator(".workbench__toggle", has_text="Persisted")).to_have_count(0)
    assert _workbench(api, task)["persisted"] == []
    # the upload's dialog keeps its own title
    window.locator("[data-wb-input]").set_input_files(
        {"name": "up.txt", "mimeType": "text/plain", "buffer": b"u"}
    )
    window.get_by_role("button", name="Remove: up.txt").click()
    expect(confirm.locator(".modal__title")).to_have_text("Remove uploaded file")
    confirm.get_by_role("button", name="Cancel").click()
