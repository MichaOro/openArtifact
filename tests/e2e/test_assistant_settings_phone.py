"""In the browser: the assistant panel on every page of Settings at the width of a phone (card 285, ADR-125 addendum).

The panel must be visible when it is open and the close control must close it, on each page of the Settings section, with the navigation
expanded or collapsed, opened before the page loaded (the tab remembers it) or by a tap after.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_agents import agents_url, signed_in

__all__ = ["agents_url", "signed_in"]

PANEL = "#assistant-panel"
ENTRY = "[data-panel-toggle='assistant']"
SCREENS = Path(os.environ.get("OPENARTIFACT_SCREENS", ""))
PAGES = ["/settings/providers", "/settings/credentials", "/settings/personal"]


@pytest.fixture
def browser_context_args(browser_context_args: dict[str, Any]) -> dict[str, Any]:
    """An iPhone 11 (414 x 896, touch, mobile)."""
    return {
        **browser_context_args,
        "viewport": {"width": 414, "height": 896},
        "device_scale_factor": 2,
        "has_touch": True,
        "is_mobile": True,
    }


def _shot(page: Page, name: str) -> None:
    if SCREENS.name:
        SCREENS.mkdir(parents=True, exist_ok=True)
        page.wait_for_timeout(400)
        page.screenshot(path=str(SCREENS / f"{name}.png"))


def _check_close(page: Page, errors: list[str], label: str) -> None:
    expect(page.locator(PANEL), label).to_be_visible()
    box = page.locator(PANEL).bounding_box()
    assert box is not None
    assert (box["x"], box["y"], box["width"]) == (0, 0, 414), f"{label}: {box}"
    close = page.locator("[data-assistant-close]")
    point = close.bounding_box()
    assert point is not None
    hit = page.evaluate(
        "([x, y]) => document.elementFromPoint(x, y)?.closest('[data-assistant-close]') !== null",
        [point["x"] + point["width"] / 2, point["y"] + point["height"] / 2],
    )
    assert hit, f"{label}: the close control is covered"
    close.tap()
    expect(page.locator(PANEL), label).to_be_hidden()
    assert errors == [], f"{label}: {errors}"


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("sidebar", ["collapsed", "expanded"])
@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("before", [True, False], ids=["open-before", "tap-after"])
def test_the_panel_shows_and_closes_on_every_settings_page(
    signed_in: Page, agents_url: str, path: str, sidebar: str, theme: str, before: bool
) -> None:
    page = signed_in
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
    page.emulate_media(color_scheme=theme)  # type: ignore[arg-type]
    page.goto(f"{agents_url}/")
    page.evaluate(
        "(s) => { localStorage.setItem('openartifact-sidebar', s); sessionStorage.setItem('oa.assistant.open', '0'); }",
        sidebar,
    )
    if before:
        page.evaluate("() => sessionStorage.setItem('oa.assistant.open', '1')")
    page.goto(f"{agents_url}{path}")
    expect(page.locator(f"{PANEL}[data-ready]")).to_be_attached()
    if not before:
        page.locator(ENTRY).tap()
    name = f"{path.rsplit('/', 1)[1]}-{theme}-{sidebar}-{'before' if before else 'tap'}"
    _shot(page, f"285-{name}")
    _check_close(page, errors, name)


def test_the_shell_panel_is_the_only_element_that_claims_the_panel_attribute(
    signed_in: Page, agents_url: str
) -> None:
    """Card 285: the Assistant tab of Personal carried the shell's attribute and came first in the page, so panel.js bound to it."""
    page = signed_in
    page.goto(f"{agents_url}/settings/personal")
    expect(page.locator("[data-assistant-panel]")).to_have_count(1)
    expect(page.locator("[data-assistant-panel]")).to_have_id("assistant-panel")
