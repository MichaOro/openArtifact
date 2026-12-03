"""The (i) of the Code node's field Code opens a help overlay instead of a tooltip (ADR-118 add.): a click opens it, Escape and the Close button
close it and the focus goes back to the (i). Another field's (i) is still a tooltip."""

from __future__ import annotations

import httpx
from playwright.sync_api import Page, expect


def _open_code_dialog(page: Page, base_url: str, api: httpx.Client) -> None:
    definition = api.post("/api/actions", json={"name": "Help overlay"}).json()
    page.goto(f"{base_url}/actions/{definition['slug']}")
    page.click("[data-add-menu]")
    page.fill(".ge-add__search", "Code")
    page.click("[data-add=script]")
    page.locator(".ge-node--script").dblclick(position={"x": 30, "y": 5})
    expect(page.locator("#node-modal")).to_be_visible()


def test_the_i_of_the_code_field_opens_the_help_and_gives_the_focus_back(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open_code_dialog(page, base_url, api)
    opener = page.locator('#node-modal button.info-tip[data-about="Code"]')
    expect(opener).to_have_count(1)
    expect(opener).to_have_attribute("aria-label", "Show help for Code")
    expect(opener).to_have_attribute("aria-haspopup", "dialog")
    help_window = page.locator("#help-modal")
    expect(help_window).to_be_hidden()
    # not a hover tip: hovering opens nothing
    opener.hover()
    expect(help_window).to_be_hidden()

    opener.click()
    expect(help_window).to_be_visible()
    expect(help_window.get_by_role("heading", name="Writing the code")).to_be_visible()
    for heading in (
        "What the script sees",
        "What it hands back",
        "Files",
        "Allowed imports",
        "Limits",
    ):
        expect(help_window.get_by_role("heading", name=heading, exact=True)).to_be_visible()
    expect(help_window.locator(".help-doc__module", has_text="json").first).to_be_visible()
    expect(help_window.locator(".help-doc__module", has_text="subprocess")).to_have_count(0)
    # the focus is in the overlay (the Close button)
    expect(help_window.get_by_role("button", name="Close", exact=True)).to_be_focused()

    page.keyboard.press("Escape")
    expect(help_window).to_be_hidden()
    expect(page.locator("#node-modal")).to_be_visible()  # only the overlay closed
    expect(opener).to_be_focused()

    opener.press("Enter")  # by keyboard too
    expect(help_window).to_be_visible()
    help_window.get_by_role("button", name="Close", exact=True).click()
    expect(help_window).to_be_hidden()
    expect(opener).to_be_focused()


def test_another_field_keeps_its_tooltip(page: Page, base_url: str, api: httpx.Client) -> None:
    _open_code_dialog(page, base_url, api)
    other = page.locator("#node-modal button.info-tip:not([data-help-doc])").first
    expect(other).to_have_attribute(
        "data-tip-id", "info-tip-1"
    )  # the hover tip of the shared component
    expect(other).not_to_have_attribute("aria-haspopup", "dialog")
    expect(page.locator("#help-modal")).to_be_hidden()
