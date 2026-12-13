"""A reference the editor suggests is always one the application accepts: in every place that offers suggestions, the first node result the
list offers is taken, the node is saved, and then (1) the stored text names the node by its id, (2) the publish check finds nothing malformed
and (3) the field shows the node's name again after a reload (ADR-082, update of 2026-12-06). A new place that offers suggestions but forgets the one
conversion fails here."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import eventually
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    if_config,
    kind_of,
    link,
    node,
    post,
    switch_config,
    switch_rule,
)

UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
PRODUCER = "Producer"
SOURCE = "Fetch data"  # a name with a space: the way it is written in a reference is what the test is about
MENU = ".popover--suggest"
MODAL = "#node-modal"
WINDOW = "#node-window"


@dataclass
class Place:
    """One place that offers suggestions: the kind of the node, its starting config, and where the field is and what it stores."""

    name: str
    kind: str
    key: str  # the setting that holds the text
    config: dict[str, Any] = field(default_factory=dict)
    window: bool = False  # the kind opens the node window (Done saves) and not the inspector (leaving the field saves)
    locate: Callable[[Locator], Locator] | None = (
        None  # the field inside the window, when it is not the setting's own control
    )
    purpose: str = "pipeline"  # the kind of action that holds the node (a SQLite node only lives in a guard action)
    before: str = (
        ""  # what stands in the field in front of the reference (a URL takes none in its host)
    )
    after: str = ""  # what is typed behind the reference (the end of a JSON text)
    fixed: bool = False  # the node is the action's own (its Output): it is not added
    at: tuple[int, int] = (
        30,
        5,
    )  # where on the card the double click lands (a stage's handle may lie over a corner)
    by_menu: bool = False  # a double click opens the definition (an action in a pipeline): the settings are in the context menu
    agent: bool = False  # the node runs an agent: its config gets the id of one the test makes


def _plain(place: Place) -> Callable[[Locator], Locator]:
    return place.locate or (
        lambda dialog: dialog.locator(f'[data-focus-key="setting-{place.key}"]')
    )


PLACES = [
    Place("http url", "http", "url", before="http://example.test/"),
    Place("http headers", "http", "headers"),
    Place("http body", "http", "body"),
    Place(
        "switch value",
        "switch",
        "rules",
        switch_config(switch_rule("Gold", "x", "equals", "x")),
        window=True,
        locate=lambda window: window.locator("[data-switch-rule] [data-rb-key^='left-']").first,
    ),  # ADR-167: the rules of a Switch are the only place it takes references; the value of the first condition...
    Place(
        "switch case",
        "switch",
        "rules",
        switch_config(switch_rule("Gold", "x", "equals", "x")),
        window=True,
        locate=lambda window: window.locator("[data-switch-rule] [data-rb-key^='right-']").first,
    ),  # ...and the text it is compared with
    Place("github repository", "github", "repository", {"repository": "o/r"}),
    Place("artifact text", "artifact", "text", {"operation": "Add comment"}),
    Place("for each list", "for_each", "list"),
    Place("postgres values", "postgres", "values"),
    Place("sqlite values", "sqlite", "values", purpose="guard"),
    Place("join list", "join_list", "list"),
    Place("split list", "split_list", "source"),
    Place("repeat metric", "repeat", "metric", {"metric": "x"}),
    Place(
        "workbench content",
        "workbench",
        "source",
        {"operation": "Add", "file_name": "a.md", "source": "x"},
    ),
    Place(
        "workbench file name", "workbench", "file_name", {"operation": "Add", "file_name": "a.md"}
    ),
    Place(
        "if conditions, the value",
        "if",
        "conditions",
        window=True,
        locate=lambda window: window.locator("[data-rb-key^='left-']").first,
    ),
    Place(
        "if conditions, the compared text",
        "if",
        "conditions",
        window=True,
        locate=lambda window: window.locator("[data-rb-key^='right-']").first,
    ),
    Place(
        "edit fields row",
        "set",
        "fields",
        {"fields": "x = y"},
        window=True,
        locate=lambda window: window.locator(".fr .sf__row .sf__extra").first,
    ),
    Place(
        "edit fields json",
        "set",
        "json",
        {"mode": "json", "json": "{}"},
        window=True,
        locate=lambda window: window.get_by_role("textbox", name="JSON", exact=True),
        before='{"a": "',
        after='"}',
    ),
    Place(
        "edit fields markdown",
        "set",
        "markdown",
        {"mode": "markdown", "markdown_name": "text", "markdown": "x"},
        window=True,
        locate=lambda window: window.get_by_role("textbox", name="Text", exact=True),
    ),
    Place(
        "artifact change",
        "artifact",
        "changes",
        {"operation": "Update artifact", "changes": [{"change": "title", "value": "x"}]},
        locate=lambda dialog: dialog.locator(".ge-change__value input").first,
    ),
    Place(
        "output value",
        "output",
        "outputs",
        {"outputs": [{"name": "answer", "type": "text", "value": "x"}]},
        fixed=True,
        locate=lambda dialog: dialog.locator(".sf__extra").first,
    ),
    Place(
        "agent input",
        "agent",
        "inputs",
        agent=True,
        locate=lambda dialog: dialog.locator("[data-focus-key='agent-input-ticket']"),
    ),
]


def _graph(
    api: httpx.Client, place: Place
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Trigger -> Fetch data (a Code node, leaves a result) -> the node under test."""
    action = post(api, "/api/actions", name="Suggested", purpose=place.purpose)
    trigger = kind_of(api, action, "trigger")
    source = node(
        api,
        action,
        "code",
        name=SOURCE,
        config={"language": "python", "code": "print('x')"},
    )
    config = dict(place.config)
    if place.agent:
        made = api.post(
            "/api/agents",
            json={
                "name": "Helper",
                "draft": {
                    "user_prompt": "Analyse: ${input.ticket}",
                    "inputs": [{"name": "ticket", "required": True}],
                },
            },
        ).json()
        agent = api.post(f"/api/agents/{made['id']}/publish").json()["agent"]
        config["agent_id"] = agent["id"]
    if place.fixed:
        target = kind_of(api, action, place.kind)
        api.patch(
            f"{graph_url(action)}/nodes/{target['id']}", json={"config": config}
        ).raise_for_status()
        connect(api, action, trigger, "out", source, "in")
        connect(api, action, source, "pass", target, "pass")
    else:
        target = node(api, action, place.kind, name="Target", config=config)
        connect(api, action, trigger, "out", source, "in")
        connect(api, action, source, "pass", target, "in")
    return action, source, target


def _open(
    page: Page,
    target: dict[str, Any],
    window: bool,
    by_menu: bool = False,
    at: tuple[int, int] = (30, 5),
) -> Locator:
    card = page.locator(f'.ge-node[data-node-id="{target["id"]}"]')
    if by_menu:
        card.click(button="right", position={"x": at[0], "y": at[1]})
        page.get_by_role("menuitem", name="Settings").click()
    else:
        card.dblclick(position={"x": at[0], "y": at[1]})
    dialog = page.locator(WINDOW if window else MODAL)
    expect(dialog).to_be_visible()
    return dialog


def _take_first_node_result(
    page: Page, field: Locator, label: str, before: str = "", after: str = ""
) -> str:
    """Type `${node:`, take the first node the list offers and then its first field: the way a user inserts a result."""
    field.click()
    field.fill(f"{before}${{node:")
    menu = page.locator(MENU)
    expect(menu).to_be_visible()
    expect(menu.locator("[role=option]").first).to_contain_text(label)
    page.keyboard.press("Enter")  # the node
    expect(menu.locator("[role=option]").first).to_contain_text(
        re.compile(r"\)\.[a-z]")
    )  # now it lists the fields of that node
    page.keyboard.press("Enter")  # its first field
    expect(menu).to_have_count(0)
    if after:
        field.press("End")
        page.keyboard.type(after)
    return field.input_value()


def _stored(api: httpx.Client, graph: dict[str, Any], target: dict[str, Any]) -> str:
    """Every text of the target's config, as one text (a place's stored value may be a tree)."""
    config = next(n for n in api.get(graph_url(graph)).json()["nodes"] if n["id"] == target["id"])[
        "config"
    ]
    return repr(config)


def _the_suggestion_is_stored_valid_and_shown_by_name(
    page: Page,
    api: httpx.Client,
    graph: dict[str, Any],
    source: dict[str, Any],
    target: dict[str, Any],
    place: Place,
    reload_url: str,
    label: str = SOURCE,
) -> None:
    """The three things the contract says, for the field of ``place`` on the open editor of ``graph``."""
    sent: list[
        str
    ] = []  # what the page sends: the server turns a name into the id too, but the page must not rely on it
    page.on("request", lambda r: sent.append(r.post_data or "") if r.method == "PATCH" else None)
    dialog = _open(page, target, place.window, place.by_menu, place.at)
    field_ = _plain(place)(dialog)
    typed = _take_first_node_result(page, field_, label, place.before, place.after)
    assert typed.startswith(f"{place.before}${{node:{label}."), typed
    if place.window:
        dialog.get_by_role("button", name="Done").click()
        expect(dialog).to_be_hidden()
    else:
        field_.press("Tab")  # leaving the field saves it
    try:
        eventually(lambda: f"node:{source['id']}." in _stored(api, graph, target), True, page=page)
    except AssertionError:
        shown = f"field={field_.input_value()!r} errors={dialog.locator('.field__error').all_inner_texts()}"
        raise AssertionError(f"stored: {_stored(api, graph, target)} {shown}") from None
    assert not re.search(r"\$\{node:[^0-9a-f]", _stored(api, graph, target)), _stored(
        api, graph, target
    )
    carrying = [body for body in sent if "${node:" in body]
    assert carrying, "the save was sent"
    assert all(re.search(rf"\$\{{node:{source['id']}\.", body) for body in carrying), carrying
    assert not any(f"${{node:{label}." in body for body in carrying), (
        carrying
    )  # the page sent the id, not the name it showed
    found = api.get(f"{graph_url(graph)}/check").json()["findings"]
    assert [f for f in found if f["code"] == "reference_malformed"] == [], found
    page.goto(reload_url)
    dialog = _open(page, target, place.window, place.by_menu, place.at)
    expect(_plain(place)(dialog)).to_have_value(
        re.compile(rf"^{re.escape(place.before)}\$\{{node:{re.escape(label)}\.")
    )


@pytest.mark.parametrize("place", PLACES, ids=lambda p: p.name)
def test_the_first_node_result_a_field_suggests_is_stored_valid_and_shown_by_name(
    page: Page, base_url: str, api: httpx.Client, place: Place
) -> None:
    action, source, target = _graph(api, place)
    url = f"{base_url}/actions/{action['slug']}"
    page.goto(url)
    _the_suggestion_is_stored_valid_and_shown_by_name(page, api, action, source, target, place, url)


@pytest.mark.parametrize(
    "which", ["mapping of an action node", "value of an output of the pipeline"]
)
def test_a_pipeline_names_the_outputs_of_the_actions_before_it_in_its_mappings(
    page: Page, base_url: str, api: httpx.Client, which: str
) -> None:
    """In a pipeline the results come from the actions before: the second action's input, and an output of the pipeline, name a declared
    output of the first action."""
    producer = post(api, "/api/actions", name=PRODUCER)
    api.patch(
        f"{graph_url(producer)}/nodes/{kind_of(api, producer, 'output')['id']}",
        json={"config": {"outputs": [{"name": "answer", "type": "text", "value": "x"}]}},
    ).raise_for_status()
    consumer = post(api, "/api/actions", name="Consumer")
    api.patch(
        f"{graph_url(consumer)}/nodes/{kind_of(api, consumer, 'trigger')['id']}",
        json={"config": {"inputs": [{"name": "who", "type": "text", "required": False}]}},
    ).raise_for_status()
    pipeline = build_pipeline(api, stages=2, name="Mapped")
    first, second = pipeline["stages"][0][1], pipeline["stages"][1][1]
    link(api, pipeline, first, producer)
    link(api, pipeline, second, consumer)
    if which == "mapping of an action node":
        place = Place(
            "mapping",
            "action",
            "input_values",
            by_menu=True,
            locate=lambda dialog: dialog.get_by_label(re.compile(r"^who")),
        )
        target = second
    else:
        target = kind_of(api, pipeline, "complete")
        api.patch(
            f"{graph_url(pipeline)}/nodes/{target['id']}",
            json={"config": {"outputs": [{"name": "result", "type": "text", "value": "x"}]}},
        ).raise_for_status()
        place = Place(
            "complete",
            "complete",
            "outputs",
            at=(120, 50),
            locate=lambda dialog: dialog.locator(".sf__extra").first,
        )
    url = f"{base_url}/pipelines/{pipeline['slug']}"
    page.goto(url)
    _the_suggestion_is_stored_valid_and_shown_by_name(
        page, api, pipeline, first, target, place, url, PRODUCER
    )


def test_the_conditions_window_shows_names_never_ids_and_a_save_keeps_a_node_that_is_gone(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    gone = "99999999-9999-4999-8999-999999999999"
    place = Place("if", "if", "conditions")
    action, source, target = _graph(api, place)
    api.patch(
        f"{graph_url(action)}/nodes/{target['id']}",
        json={
            "config": if_config(
                f"${{node:{source['id']}.output}}", "equals", f"${{node:{gone}.output}}"
            )
        },
    ).raise_for_status()
    page.goto(f"{base_url}/actions/{action['slug']}")
    window = _open(page, target, window=True)
    left, right = (
        window.locator("[data-rb-key^='left-']").first,
        window.locator("[data-rb-key^='right-']").first,
    )
    expect(left).to_have_value(f"${{node:{SOURCE}.output}}")
    expect(right).to_have_value("${node:(deleted node).output}")
    assert not re.search(UUID, window.inner_text() + left.input_value() + right.input_value())
    left.fill(f"${{node:{SOURCE}.data.x}}")  # a change, so that Done saves the tree
    window.get_by_role("button", name="Done").click()
    expect(window).to_be_hidden()
    item = next(n for n in api.get(graph_url(action)).json()["nodes"] if n["id"] == target["id"])[
        "config"
    ]["conditions"]["items"][0]
    assert item["left"] == f"${{node:{source['id']}.data.x}}"
    assert item["right"] == f"${{node:{gone}.output}}", (
        "a reference to a node that is gone is not destroyed by a save"
    )
