"""The rows of the Mapping mode in the window of an Edit Fields node, typed as the lines they stand for (``name = value`` or ``name: type = value``)."""

from __future__ import annotations

from playwright.sync_api import Locator

ROWS = ".fr .sf__row"


def rows(window: Locator) -> Locator:
    """The rows of the Mapping mode (the list is labelled *Fields*)."""
    return window.locator(ROWS)


def fill_rows(window: Locator, text: str) -> None:
    """Make the rows the lines of ``text`` (as ``fill`` makes a text field): rows are added with *Add field* or taken away with their bin, and each
    row gets its name, type and value."""
    lines = [line for line in text.split("\n") if line.strip()]
    while rows(window).count() < len(lines):
        window.get_by_role("button", name="Add field").click()
    while rows(window).count() > max(len(lines), 1):
        rows(window).last.locator(".sf__more").click()
    for index, line in enumerate(lines):
        head, _, value = line.partition("=")
        name, _, kind = head.partition(":")
        row = rows(window).nth(index)
        row.locator(".sf__name").fill(name.strip())
        if kind.strip():  # a row without a type keeps what the select shows for it
            row.locator(".sf__type").select_option(kind.strip().lower())
        row.locator(".sf__extra").fill(value.strip())
