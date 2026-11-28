"""A secret typed into a node is a warning in the publish dialog, never an error, and the owner can still publish (ADR-101)."""

from __future__ import annotations

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import eventually
from tests.helpers import graph_url, node, post

GITHUB = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"


def test_a_token_in_an_http_node_is_a_warning_in_the_publish_dialog_and_publishing_stays_possible(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = post(api, "/api/actions", name="Leaky call")
    node(
        api,
        action,
        "http",
        name="Caller",
        config={"url": "http://example.test/", "headers": f"Authorization: Bearer {GITHUB}"},
    )
    page.goto(f"{base_url}/actions")
    page.locator(".mg-card", has_text="Leaky call").click()
    panel = page.locator(".mg__panel")
    panel.get_by_role("tab", name="Versions").click()
    panel.get_by_role("button", name="Publish", exact=True).click()
    dialog = page.locator("#confirm-modal")
    expect(dialog).to_contain_text("0 error(s)")
    items = dialog.locator("[data-confirm-items] li")
    expect(items).to_have_count(
        2
    )  # the header line is a bearer token, and the token itself has the shape of a GitHub token
    expect(
        items.filter(has_text="Caller: a text looks like a GitHub token written in plain text")
    ).to_have_count(1)
    expect(
        items.filter(has_text="Caller: a text looks like a bearer token written in plain text")
    ).to_have_count(1)
    expect(dialog).not_to_contain_text(GITHUB)
    expect(dialog).not_to_contain_text(GITHUB[:8])
    dialog.get_by_role("button", name="Cancel").click()
    assert (
        api.get(graph_url(action)).json()["graph"]["published_version"] is None
    )  # nothing was published
    panel.get_by_role("button", name="Publish", exact=True).click()
    dialog.get_by_role("button", name="Publish anyway").click()
    eventually(lambda: api.get(graph_url(action)).json()["graph"]["published_version"], 1)
