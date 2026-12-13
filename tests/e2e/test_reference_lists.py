"""The reference list of the node settings, clicked through like a user (card #209 follow-up, ADR-114): what the one shared list offers
when `${` is typed in the settings of a node, in an action that has a Trigger input, a Set variable, an earlier node and a stored secret,
and in one that has none of these. Which field takes which references is the manifest's `references:` (`all`, `context`, `prompt`)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.conftest import SECURED_TOKEN
from tests.e2e.edit_fields_rows import fill_rows, rows
from tests.e2e.helpers import eventually, pick_node
from tests.helpers import connect, graph_url, kind_of, node, post, switch_config, switch_rule

DIALOG = "#node-modal"
WINDOW = "#node-window"  # what an Edit Fields node opens, with its own registers
MENU = ".popover--suggest"


@pytest.fixture
def secured(secured_url: str) -> Iterator[httpx.Client]:
    """Secrets need an access token and a key: the secured server, emptied of actions and secrets before each test, one secret stored."""
    headers = {"Authorization": f"Bearer {SECURED_TOKEN}"}
    with httpx.Client(base_url=secured_url, headers=headers) as client:
        for graph in client.get("/api/actions").json():
            client.delete(f"/api/actions/{graph['id']}")
        # other tests store their secrets on this server too
        for secret in client.get("/api/secrets").json():
            client.delete(f"/api/secrets/{secret['name']}").raise_for_status()
        client.put("/api/secrets/E2E_TOKEN", json={"value": "not shown"}).raise_for_status()
        yield client


def _sign_in(page: Page, secured_url: str, path: str) -> None:
    page.goto(f"{secured_url}{path}")
    page.fill("#token", SECURED_TOKEN)
    page.click("button[type=submit]")


def _action(api: httpx.Client) -> tuple[dict[str, Any], dict[str, Any]]:
    """Trigger (input `who`) -> Fetch (HTTP) -> Remember (Set: `level`) -> Send (the HTTP node under test)."""
    action = post(api, "/api/actions", name="Refs")
    trigger = kind_of(api, action, "trigger")
    api.patch(
        f"{graph_url(action)}/nodes/{trigger['id']}",
        json={"config": {"inputs": [{"name": "who", "type": "text", "required": False}]}},
    ).raise_for_status()
    fetch = node(api, action, "http", name="Fetch", config={"url": "http://example.test/a"})
    remember = node(api, action, "set", name="Remember", config={"fields": "level = high"})
    send = node(api, action, "http", name="Send", config={"url": "http://example.test/b"})
    connect(api, action, trigger, "out", fetch, "in")
    connect(api, action, fetch, "pass", remember, "in")
    connect(api, action, remember, "pass", send, "in")
    return action, send


def _open(page: Page, target: dict[str, Any], window: str = DIALOG) -> Locator:
    page.locator(f'.ge-node[data-node-id="{target["id"]}"]').dblclick(position={"x": 30, "y": 5})
    dialog = page.locator(window)
    expect(dialog).to_be_visible()
    return dialog


def _focus(page: Page, field: Locator, groups: list[str]) -> Locator:
    """Focus a field and wait until its list offers the groups of the editor: the stored secrets' names are fetched when a field gets focus
    and arrive a moment later."""
    field.click()
    eventually(lambda: _heads(page, field, "${"), groups, timeout=10, page=page)
    return field


def _heads(page: Page, field: Locator, text: str) -> list[str]:
    """What the list offers after `text` was typed into `field` (the first line of each option; [] when no list is drawn)."""
    field.fill(text)
    menu = page.locator(MENU)
    try:
        expect(menu).to_be_visible(timeout=1500)
    except AssertionError:
        return []
    return [o.split("\n")[0] for o in menu.locator("[role=option]").all_inner_texts()]


@pytest.mark.parametrize("label", ["URL", "Headers", "Body"])
def test_the_http_node_offers_the_card_inputs_variables_earlier_nodes_and_secrets(
    page: Page, secured_url: str, secured: httpx.Client, label: str
) -> None:
    """The owner's case: an HTTP node after a Trigger input, a Set variable and an earlier node offers every group, in each field."""
    action, send = _action(secured)
    _sign_in(page, secured_url, f"/actions/{action['slug']}")
    field = _focus(
        page,
        _open(page, send).get_by_label(label, exact=True),
        ["card.", "now", "input.", "var.", "secret:", "(Fetch).", "(Remember)."],
    )
    assert _heads(page, field, "${") == [
        "card.",
        "now",  # the time of the evaluation (card #448), a leaf without a group behind it
        "input.",
        "var.",
        "secret:",
        "(Fetch).",
        "(Remember).",
    ]
    # every group has its icon, drawn by the component (one look for all of them)
    _heads(page, field, "${")
    options = page.locator(MENU).locator("[role=option]")
    assert options.count() == 7
    assert page.locator(MENU).locator("[role=option] svg.popover__icon").count() == 7
    assert _heads(page, field, "${node:") == ["(Fetch).", "(Remember)."]
    assert _heads(page, field, "${(") == ["(Fetch).", "(Remember)."]
    assert _heads(page, field, "${input.") == ["input.who"]
    assert _heads(page, field, "${var.") == ["var.level"]
    assert _heads(page, field, "${secret:") == ["secret:E2E_TOKEN"]
    assert "(Fetch).output" in _heads(page, field, "${(Fetch).")
    assert "card.title" in _heads(page, field, "${card.")


def test_nodes_added_with_the_menu_and_a_variable_typed_in_the_settings_are_offered_at_once(
    page: Page, secured_url: str, secured: httpx.Client
) -> None:
    """The same through the editor's own controls: Set and HTTP nodes added from the add menu, the Set field typed by hand, no reload."""
    action = post(secured, "/api/actions", name="Refs by hand")
    _sign_in(page, secured_url, f"/actions/{action['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    for kind in ("set", "http"):
        page.click("[data-add-menu]")
        pick_node(page, kind)
    window = _open(
        page, {"id": page.locator(".ge-node--set").get_attribute("data-node-id")}, WINDOW
    )
    fill_rows(window, "level = high")
    window.get_by_role("button", name="Done").click()  # the window saves with Done
    expect(window).to_be_hidden()
    http = {"id": page.locator(".ge-node--http").get_attribute("data-node-id")}
    url = _focus(
        page,
        _open(page, http).get_by_label("URL", exact=True),
        ["card.", "now", "var.", "secret:", "(Edit Fields)."],
    )
    assert _heads(page, url, "${") == ["card.", "now", "var.", "secret:", "(Edit Fields)."]
    assert _heads(page, url, "${var.") == ["var.level"]


def test_a_node_with_nothing_before_it_is_offered_the_card_and_the_secrets_only(
    page: Page, secured_url: str, secured: httpx.Client
) -> None:
    """A group without a candidate is not drawn: with no declared input, no variable and no node that leaves a result, `${` offers the card
    (and a stored secret) and `${node:`, `${input.`, `${var.` offer nothing. This is what an HTTP node straight after the Trigger shows."""
    action = post(secured, "/api/actions", name="Refs bare")
    trigger = kind_of(secured, action, "trigger")
    only = node(secured, action, "http", name="Only")
    connect(secured, action, trigger, "out", only, "in")
    _sign_in(page, secured_url, f"/actions/{action['slug']}")
    field = _focus(
        page, _open(page, only).get_by_label("URL", exact=True), ["card.", "now", "secret:"]
    )
    assert _heads(page, field, "${") == ["card.", "now", "secret:"]
    for typed in ("${node:", "${(", "${input.", "${var."):
        assert _heads(page, field, typed) == [], typed


#: Every field that takes references in the editor and the groups its list offers: the manifest's `references: all` adds the stored secrets,
#: `context` is the same without them (a condition or a stored query never names a secret).
CONTEXT = ["card.", "now", "input.", "var."]
ALL = [*CONTEXT, "secret:"]


def _field(page: Page, target: dict[str, Any], kind: str, key: str) -> Locator:
    """The field under test: the first row of an Edit Fields window, the labelled field of the first condition of the first rule in the window
    of a Switch (ADR-167: its rules are the only place it takes references), else the setting `key` in the settings dialog."""
    if kind == "set":
        return rows(_open(page, target, WINDOW)).first.locator(".sf__extra")
    if kind == "switch":
        row = _open(page, target, WINDOW).locator("[data-switch-rule] .rb-row--expression").first
        return row.get_by_label(key, exact=True)
    return _open(page, target, DIALOG).locator(f'[data-focus-key="setting-{key}"]')


@pytest.mark.parametrize(
    ("kind", "config", "key", "groups"),
    [
        ("http", {}, "url", ALL),
        ("set", {"fields": "x = y"}, "fields", CONTEXT),
        ("switch", switch_config(switch_rule("Gold", "x", "equals", "x")), "Value", CONTEXT),
        ("switch", switch_config(switch_rule("Gold", "x", "equals", "x")), "Compare with", CONTEXT),
        ("github", {"repository": "o/r"}, "repository", CONTEXT),
        ("postgres", {}, "values", CONTEXT),
    ],
)
def test_every_field_that_takes_references_offers_the_list_its_manifest_declares(
    page: Page,
    secured_url: str,
    secured: httpx.Client,
    kind: str,
    config: dict[str, Any],
    key: str,
    groups: list[str],
) -> None:
    action = post(secured, "/api/actions", name="Matrix")
    trigger = kind_of(secured, action, "trigger")
    secured.patch(
        f"{graph_url(action)}/nodes/{trigger['id']}",
        json={"config": {"inputs": [{"name": "who", "type": "text", "required": False}]}},
    ).raise_for_status()
    setter = node(secured, action, "set", name="Remember", config={"fields": "level = high"})
    target = node(secured, action, kind, name="Target", config=config)
    connect(secured, action, trigger, "out", setter, "in")
    connect(secured, action, setter, "pass", target, "in")
    _sign_in(page, secured_url, f"/actions/{action['slug']}")
    field = _focus(page, _field(page, target, kind, key), [*groups, "(Remember)."])
    assert _heads(page, field, "${") == [*groups, "(Remember)."]
