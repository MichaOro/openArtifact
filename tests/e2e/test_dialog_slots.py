"""The slots of the artifact dialog, the card rules and the artifact fields in the browser (ADR-131, addendum 29): a tab and a field type of another
distribution run and draw; an installation whose layout file hides hidable parts gets dialogs without console errors and without those parts, with
the rest of them working."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import _serve
from tests.e2e.test_board_slots import make_cards, watch, with_example  # noqa: F401


@pytest.fixture
def trimmed(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """A server whose layout file hides the labels and the notes of a save in the dialog and four tabs of the card rules."""
    layout = tmp_path_factory.mktemp("layout") / "layout.yaml"
    layout.write_text(
        "hide:\n"
        "  openartifact.artifact-dialog.sections: [labels, warning]\n"
        "  openartifact.card-rules.tabs: [states, labels, sorting, header]\n"
    )
    yield from _serve(tmp_path_factory.mktemp("data-dialog-trimmed"), layout=str(layout))


def test_a_tab_and_a_field_type_of_another_distribution_work(
    page: Page,
    with_example: str,  # noqa: F811
) -> None:
    make_cards(with_example, 1)
    problems = watch(page)
    page.goto(with_example)
    page.locator(".board .task-card").first.click()
    dialog = page.locator("#create-task-modal")
    expect(dialog).to_be_visible()
    tabs = dialog.locator("[data-tabs] [role=tab]")
    expect(tabs).to_have_text(
        [re.compile(word) for word in ("Details", "Comments", "History", "Notes")]
    )  # a tab may carry a count
    tabs.filter(has_text="Notes").click()
    panel = dialog.locator("#artifact-panel-notes")
    expect(panel).to_be_visible()
    expect(panel.locator("[data-notes-line]")).to_have_text(
        "Notes of #1: none"
    )  # the module's function got the card
    tabs.filter(has_text="History").click()  # the built-in tabs still work after a foreign one
    expect(dialog.locator("[data-history]")).to_be_visible()
    page.keyboard.press("Escape")
    # the field type is offered after the built-in ones, and choosing it gives a number field with the preset
    page.locator("[data-board-menu]").click()
    page.get_by_role("menuitem", name="Artifact fields").click()
    page.locator("[data-add-first]").click()
    select = page.locator("#fields-modal select").first
    expect(select.locator("option")).to_have_text(
        ["Text", "Number", "Yes / no", "Single select", "Multi select", "Percent (0 to 100)"]
    )
    select.select_option("notes-percent")
    expect(select).to_have_value("number")
    assert problems == []


def test_hidden_parts_leave_working_dialogs_without_console_errors(
    page: Page,
    trimmed: str,
) -> None:
    make_cards(trimmed, 1)
    problems = watch(page)
    page.goto(trimmed)
    page.locator(".board .task-card").first.click()
    dialog = page.locator("#create-task-modal")
    expect(dialog).to_be_visible()
    expect(dialog.locator("[data-view-labels]")).to_have_count(0)
    expect(dialog.locator("[data-view-warning]")).to_have_count(0)
    expect(dialog.locator("[data-view-title]")).to_have_text("Card 1")
    dialog.locator("[data-view-edit]").click()  # the edit still saves without the hidden parts
    dialog.locator("#create-task-modal-field-title").fill("Card one")
    dialog.locator("[data-submit]").click()
    expect(dialog.locator("[data-view-title]")).to_have_text("Card one")
    page.keyboard.press("Escape")
    page.locator("[data-board-menu]").click()
    page.get_by_role("menuitem", name="Settings").click()
    rules = page.locator("#card-rules-modal")
    expect(rules).to_be_visible()
    expect(rules.locator("[data-cr-tabs] [role=tab]")).to_have_text(["Rules"])
    expect(rules.locator("#cr-panel-rules")).to_be_visible()
    assert problems == []
