"""In the browser: the assistant panel of the shell (card 273, ADR-125).

One entry in the main navigation, set apart by a divider, that is a button and no page; it opens an overlay next to the navigation
that stays open from page to page, is remembered for the tab (``sessionStorage``) and closes with Escape. Without a provider and model
the panel says so and points to Personal settings.
"""

from __future__ import annotations

import httpx
from playwright.sync_api import Page, expect

from tests.agent_support import TOKEN
from tests.e2e.test_agents import _provider, agents_url, api, llm, signed_in

__all__ = ["agents_url", "api", "llm", "signed_in"]

ENTRY = "[data-panel-toggle='assistant']"
PANEL = "#assistant-panel"


def _ready(page: Page) -> None:
    """The entry answers once the script of the shell has run (it can come after the board is drawn)."""
    expect(page.locator(f"{PANEL}[data-ready]")).to_be_attached()


def _settled(page: Page) -> None:
    """The panel has stopped sliding (its place is final)."""
    page.wait_for_function(
        "() => document.querySelector('#assistant-panel').getAnimations().length === 0"
    )


def _sign_in(page: Page, url: str) -> None:
    page.goto(f"{url}/login")
    page.fill("#token", TOKEN)
    page.click("button[type=submit]")
    expect(page.locator(".lane")).to_have_count(3)
    _ready(page)


def test_the_entry_is_one_button_after_a_divider_and_opens_and_closes_the_panel(
    signed_in: Page,
) -> None:
    page = signed_in
    _ready(page)
    expect(page.locator(ENTRY)).to_have_count(1)
    entry = page.locator(ENTRY)
    assert entry.evaluate("e => e.tagName") == "BUTTON"  # no page of its own
    expect(entry).to_have_attribute("aria-controls", "assistant-panel")
    expect(entry).to_have_attribute("aria-expanded", "false")
    expect(page.get_by_role("button", name="Assistant")).to_have_count(1)
    # the divider sits right before it, in the main navigation
    assert (
        entry.evaluate("e => e.closest('li').previousElementSibling.getAttribute('role')")
        == "separator"
    )
    # no other assistant entry anywhere
    expect(page.locator("[data-panel-toggle]")).to_have_count(1)
    expect(page.locator(PANEL)).to_be_hidden()

    entry.click()
    expect(page.locator(PANEL)).to_be_visible()
    expect(entry).to_have_attribute("aria-expanded", "true")
    expect(page.locator(PANEL)).to_be_focused()
    _settled(page)
    # next to the navigation, not over it: the panel starts where the navigation ends
    sidebar = page.locator(".sidebar").bounding_box()
    box = page.locator(PANEL).bounding_box()
    assert sidebar and box
    assert box["x"] >= sidebar["x"] + sidebar["width"] - 1
    assert 440 <= box["width"] <= 450  # 28rem

    entry.click()
    expect(page.locator(PANEL)).to_be_hidden()
    expect(entry).to_have_attribute("aria-expanded", "false")


def test_the_panel_stays_open_over_navigation_and_a_reload_and_escape_closes_it(
    signed_in: Page,
) -> None:
    page = signed_in
    _ready(page)
    page.locator(ENTRY).click()
    expect(page.locator(PANEL)).to_be_visible()
    page.locator(".sidebar a.nav-link", has_text="Pipeline").click()
    page.wait_for_url("**/pipelines**")
    expect(page.locator(PANEL)).to_be_visible()
    expect(page.locator(ENTRY)).to_have_attribute("aria-expanded", "true")
    page.locator(".sidebar a.nav-link", has_text="Board").click()
    expect(page.locator(".lane")).to_have_count(3)
    _ready(page)
    expect(page.locator(PANEL)).to_be_visible()
    page.reload()
    _ready(page)
    expect(page.locator(PANEL)).to_be_visible()

    page.locator(PANEL).focus()
    page.keyboard.press("Escape")
    expect(page.locator(PANEL)).to_be_hidden()
    expect(page.locator(ENTRY)).to_be_focused()
    page.reload()
    _ready(page)
    expect(page.locator(PANEL)).to_be_hidden()  # closing is remembered for the tab


def test_it_sits_next_to_the_navigation_collapsed_and_expanded(signed_in: Page) -> None:
    page = signed_in
    _ready(page)
    page.locator(ENTRY).click()
    expanded = page.locator(".sidebar").bounding_box()
    assert expanded
    expect(page.locator(PANEL)).to_be_visible()
    _settled(page)
    before = page.locator(PANEL).bounding_box()
    assert before and before["x"] >= expanded["width"] - 1
    page.locator("[data-sidebar-toggle]").click()
    # the navigation has settled at its narrow width (4.25rem = 68px), and the panel follows it
    page.wait_for_function(
        "() => document.querySelector('.sidebar').getBoundingClientRect().width < 80"
    )
    page.wait_for_function(
        "() => Math.abs(document.querySelector('#assistant-panel').getBoundingClientRect().left - document.querySelector('.sidebar').getBoundingClientRect().width) < 1"
    )
    _settled(page)
    collapsed = page.locator(".sidebar").bounding_box()
    assert collapsed
    panel = page.locator(PANEL).bounding_box()
    assert panel
    assert panel["x"] >= collapsed["width"] - 1
    assert panel["x"] < expanded["width"] - 50  # it moved with the navigation


def test_closing_in_one_tab_does_not_touch_another(signed_in: Page, agents_url: str) -> None:
    page = signed_in
    _ready(page)
    page.locator(ENTRY).click()
    expect(page.locator(PANEL)).to_be_visible()
    other_context = page.context.browser.new_context()  # type: ignore[union-attr]
    try:
        other = other_context.new_page()
        _sign_in(other, agents_url)
        expect(other.locator(PANEL)).to_be_hidden()  # sessionStorage is the tab's own
        other.locator(ENTRY).click()
        expect(other.locator(PANEL)).to_be_visible()
        page.locator(PANEL).locator("[data-assistant-close]").click()
        expect(page.locator(PANEL)).to_be_hidden()
        expect(other.locator(PANEL)).to_be_visible()
    finally:
        other_context.close()


def test_without_a_provider_the_panel_says_so_and_links_to_personal_settings(
    signed_in: Page, api: httpx.Client
) -> None:
    page = signed_in
    _ready(page)
    page.locator(ENTRY).click()
    notice = page.locator("[data-assistant-notice]")
    expect(notice).to_be_visible()
    expect(notice).to_contain_text("The assistant has no provider and model yet.")
    page.get_by_role("link", name="Set them in Personal settings.").click()
    page.wait_for_url("**/settings/personal#assistant")
    expect(page.get_by_role("tab", name="Assistant")).to_have_attribute("aria-selected", "true")
    expect(page.locator(PANEL)).to_be_visible()  # the panel went along


def test_with_a_provider_and_model_the_body_stays_quiet(
    signed_in: Page, api: httpx.Client, llm: object
) -> None:
    _provider(api, llm)  # type: ignore[arg-type]
    page = signed_in
    _ready(page)
    page.reload()
    _ready(page)
    page.locator(ENTRY).click()
    expect(page.locator(PANEL)).to_be_visible()
    expect(page.locator("[data-assistant-notice]")).to_be_hidden()


def test_the_login_page_has_no_assistant(page: Page, agents_url: str) -> None:
    page.goto(f"{agents_url}/login")
    expect(page.locator(PANEL)).to_have_count(0)
    expect(page.locator(ENTRY)).to_have_count(0)
