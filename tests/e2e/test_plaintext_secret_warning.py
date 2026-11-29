"""A secret typed into a node (ADR-101, ADR-102): the field refuses a token shape as soon as it is left; a stored credential's value in a text is a
notice in the publish dialog that cannot be confirmed (nothing to publish anyway); a bearer line is only a warning and publishing stays possible."""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import SECURED_TOKEN
from tests.e2e.helpers import eventually
from tests.helpers import graph_url, node, post

GITHUB = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
STORED = "Zx9-stored-VALUE-4711"
BEARER_ONLY = "abcdef0123456789abcdef"


@pytest.fixture
def secured(secured_url: str) -> Iterator[httpx.Client]:
    """Secrets need an access token and a key: the secured server, emptied of actions before each test."""
    headers = {"Authorization": f"Bearer {SECURED_TOKEN}"}
    with httpx.Client(base_url=secured_url, headers=headers) as client:
        for graph in client.get("/api/actions").json():
            client.delete(f"/api/actions/{graph['id']}")
        yield client


def _stored(api: httpx.Client, action: dict[str, object]) -> dict[str, object]:
    nodes = api.get(graph_url(action)).json()["nodes"]
    config: dict[str, object] = next(n for n in nodes if n["kind"] == "http")["config"]
    return config


def test_a_token_typed_into_a_field_is_refused_when_the_field_is_left_and_never_stored(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = post(api, "/api/actions", name="Typed token")
    node(api, action, "http", name="Caller", config={"url": "http://example.test/"})
    page.goto(f"{base_url}/actions/{action['slug']}")
    page.locator(".ge-node--http").dblclick(position={"x": 30, "y": 5})
    headers = page.locator(".ge-inspector").get_by_label("Headers", exact=True)
    headers.fill(f"X-Key: {GITHUB}")
    headers.blur()  # a text is saved when the field is left (persist-policy.js)
    error = page.locator(".ge-inspector .field__error:not([hidden])")
    expect(error).to_contain_text("looks like a GitHub token written in plain text")
    expect(error).to_contain_text("credential store")
    expect(error).not_to_contain_text(GITHUB)
    assert "headers" not in _stored(api, action) or GITHUB not in str(_stored(api, action))
    headers.fill("X-Key: ${secret:SERVICE_KEY}")  # what is asked for
    headers.blur()
    eventually(lambda: _stored(api, action).get("headers"), "X-Key: ${secret:SERVICE_KEY}")


def test_the_value_of_a_stored_credential_in_a_text_blocks_the_publication_and_names_the_node(
    page: Page, secured_url: str, secured: httpx.Client
) -> None:
    secured.put("/api/secrets/SERVICE_KEY", json={"value": STORED}).raise_for_status()
    action = post(secured, "/api/actions", name="Leaky call")
    node(
        secured,
        action,
        "http",
        name="Caller",
        config={"url": "http://example.test/", "body": f'{{"key": "{STORED}"}}'},
    )
    page.goto(f"{secured_url}/actions")
    page.fill("#token", SECURED_TOKEN)
    page.click("button[type=submit]")
    page.locator(".mg-card", has_text="Leaky call").click()
    panel = page.locator(".mg__panel")
    panel.get_by_role("tab", name="Versions").click()
    panel.get_by_role("button", name="Publish", exact=True).click()
    dialog = page.locator("#confirm-modal")
    expect(dialog).to_contain_text("A secret is written in plain text")
    expect(dialog.locator("[data-confirm-items] li")).to_have_count(1)
    expect(dialog.locator("[data-confirm-items] li")).to_contain_text(
        "Caller: the field 'body' contains the value of the credential 'SERVICE_KEY'"
    )
    expect(dialog).not_to_contain_text(STORED)
    expect(dialog.get_by_role("button", name="Publish anyway")).to_be_hidden()  # nothing to confirm
    dialog.get_by_role("button", name="Cancel").click()
    assert (
        secured.get(graph_url(action)).json()["graph"]["published_version"] is None
    )  # nothing published
    # the server refuses it as well, whatever is acknowledged
    refused = secured.post(f"/api/actions/{action['id']}/publish", json={"acknowledge": True})
    assert refused.status_code == 409 and refused.json()["code"] == "secret_in_plaintext"


def test_a_bearer_line_is_only_a_warning_and_publishing_over_it_stays_possible(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = post(api, "/api/actions", name="Bearer call")
    node(
        api,
        action,
        "http",
        name="Caller",
        config={"url": "http://example.test/", "headers": f"Authorization: Bearer {BEARER_ONLY}"},
    )
    page.goto(f"{base_url}/actions")
    page.locator(".mg-card", has_text="Bearer call").click()
    panel = page.locator(".mg__panel")
    panel.get_by_role("tab", name="Versions").click()
    panel.get_by_role("button", name="Publish", exact=True).click()
    dialog = page.locator("#confirm-modal")
    expect(dialog).to_contain_text("0 error(s)")
    items = dialog.locator("[data-confirm-items] li")
    expect(items).to_have_count(1)
    expect(
        items.filter(
            has_text="Caller: the field 'headers' looks like a bearer token written in plain text"
        )
    ).to_have_count(1)
    expect(dialog).not_to_contain_text(BEARER_ONLY)
    dialog.get_by_role("button", name="Publish anyway").click()
    eventually(lambda: api.get(graph_url(action)).json()["graph"]["published_version"], 1)
