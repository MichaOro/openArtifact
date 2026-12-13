"""The Workbench in the browser (card #241): the node in the editor (its operations and the settings each one shows) and the explorer at the card (the
storage entry of the rail, the files by execution, the text of one file, the download, the note that the content is untrusted)."""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, eventually, pick_node, start, wait_executions
from tests.helpers import build_definition, build_pipeline, connect, graph_url, kind_of, link, node

HELLO = "Hello World"


def test_the_node_offers_four_operations_and_shows_only_the_settings_of_the_chosen_one(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition = api.post("/api/actions", json={"name": "Bench UI"}).json()
    page.goto(f"{base_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "workbench")
    card = page.locator(".ge-node--workbench")
    expect(card).to_be_visible()
    expect(card).to_contain_text(
        "List"
    )  # the caption of a node that was just made: the safe operation
    card.dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    expect(dialog).to_be_visible()
    operation = dialog.get_by_label("Operation", exact=True)
    expect(operation).to_have_value("List")
    assert operation.locator("option").all_inner_texts() == ["Add", "Remove", "List", "Read"]
    expect(dialog.get_by_label("File name")).to_have_count(0)  # List needs no name
    expect(dialog.get_by_label("Content")).to_have_count(0)
    operation.select_option(label="Add")
    expect(dialog.get_by_label("File name")).to_be_visible()
    expect(dialog.get_by_label("Content")).to_be_visible()
    overwrite = dialog.get_by_role("switch", name="Overwrite")
    expect(overwrite).to_have_attribute(
        "aria-checked", "false"
    )  # a taken name gets -1, -2: nothing is replaced by itself
    dialog.get_by_label("File name").fill("notes/hello.txt")
    dialog.get_by_label("File name").press("Enter")
    content = dialog.get_by_label("Content")
    content.fill("Hello ${card.title}")
    content.press("Control+Enter")

    # each field is saved by its own request: the name is stored long before the content is, so all three are waited for
    def written() -> tuple[object, object, object]:
        saved = _config(api, definition)
        return saved.get("operation"), saved.get("file_name"), saved.get("source")

    eventually(written, ("Add", "notes/hello.txt", "Hello ${card.title}"))
    stored = _config(api, definition)
    assert (stored["operation"], stored["source"]) == ("Add", "Hello ${card.title}")
    assert not stored.get("overwrite")
    expect(card).to_contain_text("Add · notes/hello.txt")
    operation.select_option(label="Read")
    expect(dialog.get_by_label("File name")).to_be_visible()
    expect(dialog.get_by_label("Content")).to_have_count(0)  # Read only needs the name
    expect(dialog.get_by_role("switch", name="Overwrite")).to_have_count(0)


def _config(api: httpx.Client, definition: Any) -> dict[str, Any]:
    nodes = api.get(graph_url(definition)).json()["nodes"]
    return next(n["config"] for n in nodes if n["kind"] == "workbench")


def _keeping_pipeline(api: httpx.Client) -> dict[str, Any]:
    """A pipeline whose action keeps hello.txt and notes/two.md in the Workbench of the card (the text is a setting: no runner is needed)."""
    pipeline = build_pipeline(api, stages=1, name="Keep flow", stage_name="Keep stage")
    definition = build_definition(api, "Keep", output=None)
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    first = node(
        api,
        definition,
        "workbench",
        name="Keep hello",
        config={"operation": "Add", "file_name": "hello.txt", "source": HELLO},
    )
    second = node(
        api,
        definition,
        "workbench",
        name="Keep two",
        config={
            "operation": "Add",
            "file_name": "notes/two.md",
            "source": "# Two\n<b>not html</b>",
        },
    )
    connect(api, definition, trigger, "out", first, "in")
    connect(api, definition, first, "pass", second, "in")
    connect(api, definition, second, "pass", output, "pass")
    link(api, pipeline, pipeline["stages"][0][1], definition)
    return pipeline


def test_the_explorer_shows_the_files_by_execution_opens_one_as_text_and_downloads_it(
    board: Board, api: httpx.Client, tmp_path: Any
) -> None:
    pipeline = _keeping_pipeline(api)
    task = board.create("Kept files")
    start(api, task, pipeline)
    wait_executions(api, task, ["done"])
    start(api, task, pipeline)  # a second run: its files get -1 because the names are taken
    wait_executions(api, task, ["done", "done"])
    start(api, task, pipeline)  # a third: -2
    wait_executions(api, task, ["done", "done", "done"])
    dialog = board.open().open_card("Kept files")
    page = board.page
    entry = dialog.root.locator('[data-card-action="workbench"]')
    expect(entry).to_be_visible()
    entry.click()
    window = page.locator("#workbench-modal")
    expect(window).to_be_visible()
    expect(window.locator(".modal__title")).to_have_text("Workbench")
    # ONE table with one header row; each execution is a group row (the newest first)
    expect(window.get_by_role("table")).to_have_count(1)
    expect(window.get_by_role("columnheader")).to_have_text(
        ["File name", "Size", "Type", "Written", "Modified", "Actions"]
    )
    groups = window.locator(".workbench__group")
    expect(groups).to_have_count(3)
    expect(window.locator("[data-remove]")).to_have_count(
        0
    )  # a file a node wrote cannot be removed here
    toggles = window.locator(".workbench__toggle")
    expect(toggles.nth(0)).to_contain_text("Execution #3")
    expect(toggles.nth(1)).to_contain_text("Execution #2")
    expect(toggles.nth(2)).to_contain_text("Execution #1")
    for index in range(3):
        expect(toggles.nth(index).locator(".history-chip")).to_have_text(
            "Done"
        )  # the status badge of the history
        expect(toggles.nth(index).locator(".workbench__group-count")).to_have_text("2 files · 32 B")
    # the footer counts everything; the newest group is open, the others folded and their files hidden
    expect(window.locator("[data-wb-summary]")).to_have_text("3 executions · 6 files · 96 B")
    assert [t.get_attribute("aria-expanded") for t in toggles.all()] == ["true", "false", "false"]
    newest = groups.nth(0)
    expect(newest.locator("[data-file]")).to_have_text(
        ["two-2.md", "hello-2.txt"]
    )  # a taken name is numbered, nothing is replaced
    expect(newest.locator(".workbench__folder")).to_have_text("notes")
    expect(groups.nth(1).locator("[data-file]").first).to_be_hidden()
    expect(groups.nth(2).locator("[data-file]").first).to_be_hidden()
    row = newest.get_by_role("row").filter(has=page.locator('[data-path="hello-2.txt"]'))
    expect(row.get_by_role("cell")).to_have_count(6)
    expect(row.get_by_role("cell").nth(1)).to_have_text("11 B")
    expect(row.get_by_role("cell").nth(2)).to_have_text("txt")
    # the row shows that it is clickable: a pointer and a tint under the mouse
    expect(row).to_have_css("cursor", "pointer")
    normal = row.evaluate("e => getComputedStyle(e).backgroundColor")
    row.hover()
    eventually(lambda: row.evaluate("e => getComputedStyle(e).backgroundColor") != normal, True)
    # a click opens the oldest group, Enter on the focused toggle folds it again
    first = groups.nth(2)
    toggles.nth(2).click()
    expect(toggles.nth(2)).to_have_attribute("aria-expanded", "true")
    expect(first.locator('[data-file][data-path="hello.txt"]')).to_be_visible()
    expect(first.locator('[data-file][data-path="notes/two.md"]')).to_be_visible()
    toggles.nth(2).focus()
    toggles.nth(2).press("Enter")
    expect(toggles.nth(2)).to_have_attribute("aria-expanded", "false")
    expect(first.locator('[data-file][data-path="hello.txt"]')).to_be_hidden()
    toggles.nth(2).press("Space")
    expect(toggles.nth(2)).to_have_attribute("aria-expanded", "true")
    expect(window.locator("[data-wb-pick]")).to_be_visible()
    expect(window.locator("[data-wb-file]")).to_be_hidden()
    expect(window.locator('[data-file][aria-current="true"]')).to_have_count(0)
    # the keyboard opens a file: focus the name, press Enter; the file is marked as the open one
    two = first.locator('[data-file][data-path="notes/two.md"]')
    two.focus()
    two.press("Enter")
    expect(window.locator("[data-wb-text]")).to_have_text("# Two\n<b>not html</b>")
    expect(two).to_have_attribute("aria-current", "true")
    expect(two.locator("xpath=ancestor::tr")).to_have_class(re.compile(r"is-selected"))
    # the row, not only its name, opens a file; only the open one is marked
    first.locator("[data-row]").filter(has=page.locator('[data-path="hello.txt"]')).locator(
        "td"
    ).nth(3).click()
    expect(window.locator("[data-wb-text]")).to_have_text(HELLO)
    expect(window.locator('[data-file][aria-current="true"]')).to_have_count(1)
    expect(window.locator("tr.is-selected")).to_have_count(1)
    first.locator('[data-file][data-path="hello.txt"]').click()
    toggles.nth(0).click()  # folding another group leaves the open file and its mark alone
    expect(toggles.nth(0)).to_have_attribute("aria-expanded", "false")
    expect(newest.locator("[data-file]").first).to_be_hidden()
    expect(window.locator("tr.is-selected")).to_have_count(1)
    expect(first.locator("tr.is-selected")).to_have_count(1)
    toggles.nth(0).click()
    expect(newest.locator("[data-file]").first).to_be_visible()
    expect(window.locator("[data-wb-name]")).to_have_text("hello.txt")
    expect(window.locator("[data-wb-text]")).to_have_text(HELLO)
    expect(window.locator("[data-wb-meta]")).to_contain_text("Keep hello")
    expect(window.locator("[data-wb-file] .workbench__note")).to_contain_text("untrusted")
    with page.expect_download() as download:
        window.locator("[data-wb-download]").click()
    assert download.value.suggested_filename == "hello.txt"
    path = tmp_path / "hello.txt"
    download.value.save_as(path)
    assert path.read_text(encoding="utf-8") == HELLO
    # a file is plain text: markup in it is shown as it is and never becomes an element
    first.locator('[data-file][data-path="notes/two.md"]').click()
    expect(window.locator("[data-wb-text]")).to_have_text("# Two\n<b>not html</b>")
    expect(window.locator("[data-wb-text] b")).to_have_count(0)
    window.get_by_role("button", name="Close", exact=True).click()
    expect(window).to_be_hidden()
    expect(dialog.root).to_be_visible()  # the card's window is still there under it


def test_a_card_without_files_says_so_and_the_explorer_writes_nothing(
    board: Board, api: httpx.Client
) -> None:
    task = board.create("Nothing kept")
    dialog = board.open().open_card("Nothing kept")
    dialog.root.locator('[data-card-action="workbench"]').click()
    window = board.page.locator("#workbench-modal")
    expect(window.locator("[data-wb-empty]")).to_be_visible()
    expect(window.locator("[data-wb-empty]")).to_contain_text("No files are kept yet")
    expect(window.locator(".workbench__group")).to_have_count(0)
    expect(window.get_by_role("button", name="Delete")).to_have_count(
        0
    )  # read only: nothing to delete or edit here
    assert api.get(f"/api/tasks/{task['id']}/workbench").json() == {
        "executions": [],
        "uploads": [],
        "persisted": [],
        "files": 0,
        "bytes": 0,
    }
