"""The slots of the graph editor in the browser (ADR-131, addendum 26): a button of another distribution in the toolbar and a block in the settings
window of a node, and an installation whose layout file hides the Dry run and Mock registers, the observe mode and three entries of the menu of a node
and gets an editor without console errors, whose zoom, publication mark and menu still work."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from playwright.sync_api import ConsoleMessage, Page, expect

from tests.e2e.conftest import BACKEND_DIR, _serve
from tests.e2e.helpers import pick_node

EXAMPLE = BACKEND_DIR / "examples" / "notes-distribution"


@pytest.fixture
def with_example(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """A server that has the example distribution: its source path and a minimal entry-point record are on the server's path."""
    info = tmp_path_factory.mktemp("site") / "openartifact_notes_example-0.1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: openartifact-notes-example\nVersion: 0.1.0\n"
    )
    (info / "entry_points.txt").write_text(
        "[openartifact.distributions]\nnotes = openartifact_notes_example:distribution\n"
    )
    monkeypatch.setenv("PYTHONPATH", f"{info.parent}:{EXAMPLE}")
    yield from _serve(tmp_path_factory.mktemp("data-editor-example"))


@pytest.fixture
def trimmed(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """A server whose layout file hides what the editor's slots allow to hide."""
    layout = tmp_path_factory.mktemp("layout") / "layout.yaml"
    layout.write_text(
        "hide:\n"
        "  openartifact.editor.tabs: [dry-run, mock, observe]\n"
        "  openartifact.editor.canvas-menu: [copy, cut, duplicate]\n"
        "  openartifact.editor.toolbar: [zoom-label, back]\n"
    )
    yield from _serve(tmp_path_factory.mktemp("data-editor-trimmed"), layout=str(layout))


def watch(page: Page) -> list[str]:
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))

    def on_console(message: ConsoleMessage) -> None:
        if message.type == "error":
            problems.append(message.text)

    page.on("console", on_console)
    return problems


def _action(url: str) -> dict[str, Any]:
    made = httpx.post(f"{url}/api/actions", json={"name": "Triage"})
    made.raise_for_status()
    found: dict[str, Any] = made.json()
    return found


def test_a_button_and_a_block_of_another_distribution_work_in_the_editor(
    page: Page, with_example: str
) -> None:
    problems = watch(page)
    definition = _action(with_example)
    page.goto(f"{with_example}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    button = page.locator("[data-notes-tool]")
    expect(button).to_be_visible()
    expect(button).to_have_text("Notes")
    # between the mark of the publication and the spacer, as the order says
    marks = page.locator(".ge-bar > *").evaluate_all(
        "els => els.map(e => e.hasAttribute('data-publication') ? 'publication' : e.hasAttribute('data-notes-tool') ? 'notes' : e.className === 'ge-bar__spacer' ? 'spacer' : '')"
    )
    kept = [m for m in marks if m]
    assert kept == ["publication", "notes", "spacer"]
    button.click()
    expect(page.locator(".ge-editor")).to_have_attribute("data-notes-tool", "Triage")
    # the block in the settings window of a node (a Code node opens the inspector)
    page.click("[data-add-menu]")
    pick_node(page, "code")
    page.locator(".ge-node--code").dblclick(position={"x": 30, "y": 5})
    expect(page.locator("#node-modal")).to_be_visible()
    expect(page.locator("#node-modal [data-notes-panel]")).to_contain_text("none")
    assert problems == []


def test_hidden_parts_leave_an_editor_without_console_errors_that_still_works(
    page: Page, trimmed: str
) -> None:
    problems = watch(page)
    definition = _action(trimmed)
    page.goto(f"{trimmed}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    expect(page.locator("#page-modules")).to_have_count(1)  # a hidden part is a delta
    # the toolbar: the label and the way back are gone, the other zoom buttons and the publication mark are there
    expect(page.locator("[data-zoom-label]")).to_have_count(0)
    expect(page.locator("[data-back]")).to_have_count(0)
    expect(page.locator(".ge-bar__state")).to_be_visible()
    page.locator("[data-zoom-in]").click()
    page.locator("[data-zoom-fit]").click()
    # the menu of a node has no Copy, Cut and Duplicate; Rename, Edit and Delete are there, and the editor's own entry for the mapping explorer
    page.click("[data-add-menu]")
    pick_node(page, "code")
    node = page.locator(".ge-node--code")
    node.hover(position={"x": 30, "y": 5})
    node.get_by_role("button", name="More actions").click()
    expect(page.get_by_role("menu").get_by_role("menuitem")).to_have_text(
        ["EditEnter", "Mapping explorer", "RenameF2", "Guard", "DeleteDel"]
    )
    page.keyboard.press("Escape")
    # the window of a node has no Mock register (a Code node leaves a result)
    node.dblclick(position={"x": 30, "y": 5})
    expect(page.locator("#node-modal")).to_be_visible()
    expect(page.locator("#node-modal").get_by_role("tab")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator("[data-mock-pin]")).to_have_count(0)
    # the Trigger of a pipeline has no Dry run register and the canvas has no eye
    pipeline = httpx.post(f"{trimmed}/api/pipelines", json={"name": "Flow"})
    pipeline.raise_for_status()
    page.goto(f"{trimmed}/pipelines/{pipeline.json()['slug']}")
    page.locator(".ge-node--trigger").dblclick(position={"x": 20, "y": 5})
    expect(page.locator("#node-modal")).to_be_visible()
    expect(page.locator("#node-modal").get_by_role("tab", name="Dry run")).to_have_count(0)
    expect(page.locator("[data-status-entry='observe']")).to_have_count(0)
    assert problems == []
