"""The open editor notices a change of its draft made elsewhere (card #255, ADR-126 addendum): another client adds a node through the API and the
editor loads it and says so; with a window open it shows the bar with "Refresh" instead; its own change says nothing."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import eventually, pick_node
from tests.helpers import node, post

NOTICE = "The draft was changed by"


def _open(page: Page, base_url: str, api: httpx.Client) -> dict[str, Any]:
    action = post(api, "/api/actions", name="Watched")
    page.goto(f"{base_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node--trigger")).to_be_visible()
    return action


def test_a_change_from_another_client_appears_and_is_announced(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = _open(page, base_url, api)
    node(api, action, "set", name="From outside", x=400, y=200, config={"fields": "a = 1"})
    expect(page.locator(".ge-node__name", has_text="From outside")).to_be_visible()
    expect(page.locator("[data-alert]")).to_contain_text(NOTICE)


def test_with_a_window_open_the_bar_offers_refresh(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = _open(page, base_url, api)
    page.locator(".ge-node--trigger .ge-node__name").dblclick()
    expect(page.locator("#node-modal")).to_be_visible()
    node(api, action, "set", name="From outside", x=400, y=200, config={"fields": "a = 1"})
    alert = page.locator("[data-alert]")
    expect(alert).to_contain_text(NOTICE)
    expect(page.locator(".ge-node__name", has_text="From outside")).to_have_count(0)
    # an open window blocks the page behind it, so the bar waits for it to close
    page.keyboard.press("Escape")
    expect(page.locator("#node-modal")).not_to_be_visible()
    alert.get_by_role("button", name="Refresh").click()
    expect(page.locator(".ge-node__name", has_text="From outside")).to_be_visible()
    expect(alert).to_be_hidden()


def test_a_change_made_in_the_editor_is_not_announced(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = _open(page, base_url, api)
    before = len(api.get(f"/api/actions/{action['id']}").json()["nodes"])
    page.click("[data-add-menu]")
    pick_node(page, "set")
    eventually(lambda: len(api.get(f"/api/actions/{action['id']}").json()["nodes"]), before + 1)
    page.wait_for_timeout(1000)  # the event of the editor's own write has reached the page by now
    expect(page.locator("[data-alert]")).to_be_hidden()
