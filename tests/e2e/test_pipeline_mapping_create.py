"""In the browser: a mapping is made, edited, moved and undone in the Mapping tab of the pipeline editor (static/js/editor/mapping-targets-model.js, mapping-picker.js, mapping-edit.js, ADR-169).

A drag from an action or pipeline node that declares outputs onto an action or pipeline node opens the picker with one place for each input the definition of the target declares (the
version that runs); Map writes the one setting `input_values`, with the reference as the text of that one input and the other inputs as they were. Edit and move work between inputs, between
nodes and into the values of the Complete; one Undo takes a change back whole. A node that declares no input says so in words and offers no place. When the contract of a placed action
changes while the picker is open, the picker closes. Nothing here is stored but the setting.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import arrange, centre
from tests.e2e.test_mapping_create import ALERT, PICKER, UNDO, _drag, _patches, _place
from tests.e2e.test_mapping_remove import DETAILS, REDO, _node_config, _select
from tests.e2e.test_mapping_tab import LINE, _card, _line
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    node,
    post,
)

CHANGE = {"name": "Change", "exact": True}


def _action(
    api: httpx.Client, name: str, *, inputs: Sequence[str] = (), outputs: Sequence[str] = ()
) -> dict[str, Any]:
    """An action definition that declares the given inputs on its Trigger and the given outputs on its Output."""
    definition = post(api, "/api/actions", name=name)
    if inputs:
        api.patch(
            f"{graph_url(definition)}/nodes/{kind_of(api, definition, 'trigger')['id']}",
            json={
                "config": {
                    "inputs": [
                        {
                            "name": each,
                            "type": "text",
                            "required": False,
                            "description": f"The {each}",
                        }
                        for each in inputs
                    ]
                }
            },
        ).raise_for_status()
    if outputs:
        api.patch(
            f"{graph_url(definition)}/nodes/{kind_of(api, definition, 'output')['id']}",
            json={
                "config": {
                    "outputs": [{"name": each, "type": "text", "value": "x"} for each in outputs]
                }
            },
        ).raise_for_status()
    return definition


def _flow(api: httpx.Client, *definitions: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Trigger -> a stage for each definition (one placed action in it) -> Complete, whose one field, ``final``, has no value. Returns the pipeline and the ids by the name of the definition."""
    pipeline = build_pipeline(api, stages=len(definitions), name="Mapped flow")
    ids: dict[str, str] = {}
    for (_, placed), definition in zip(pipeline["stages"], definitions, strict=True):
        link(api, pipeline, placed, definition)
        ids[definition["name"]] = placed["id"]
    complete = kind_of(api, pipeline, "complete")
    api.patch(
        f"{graph_url(pipeline)}/nodes/{complete['id']}",
        json={"config": {"outputs": [{"name": "final", "type": "text"}]}},
    ).raise_for_status()
    ids["Complete"] = complete["id"]
    arrange(api, pipeline)
    return pipeline, ids


def _open(page: Page, base_url: str, pipeline: dict[str, Any]) -> None:
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    expect(page.locator(".ge-node--stage").first).to_be_visible()
    page.click("[data-zoom-fit]")
    page.get_by_role("tab", name="Mapping").click()
    expect(page.get_by_role("tab", name="Mapping")).to_have_attribute("aria-selected", "true")


def _data(page: Page, name: str) -> Locator:
    """The row of an output of the placed action in the picker: the outputs are below ``data``, which the search opens."""
    page.locator(PICKER).get_by_label("Search the values of this node").fill(name)
    row = page.locator(f'{PICKER} [role="treeitem"][aria-label^="{name},"]')
    expect(row).to_have_count(1)
    return row


def _ref(ids: dict[str, str], name: str, value: str) -> str:
    return f"${{node:{ids[name]}.data.{value}}}"


def _stored(page: Page, api: httpx.Client, pipeline: dict[str, Any], node_id: str, key: str) -> Any:
    """What the node stores under `key` once the last change (an Undo is a request of its own) has been saved: two readings in a row that agree."""
    last: Any = object()
    for _ in range(40):
        now = _node_config(api, pipeline, node_id).get(key)
        if now == last:
            return now
        last = now
        page.wait_for_timeout(150)
    return last


def _set(api: httpx.Client, pipeline: dict[str, Any], node_id: str, config: dict[str, Any]) -> None:
    api.patch(f"{graph_url(pipeline)}/nodes/{node_id}", json={"config": config}).raise_for_status()


def test_a_drag_onto_an_action_node_offers_its_inputs_and_map_writes_that_one_input_and_undo_takes_it_back(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _flow(
        api,
        _action(api, "Write", outputs=["greeting", "farewell"]),
        _action(api, "Read", inputs=["who", "note"]),
    )
    _set(api, pipeline, ids["Read"], {"input_values": {"note": "kept"}})
    _open(page, base_url, pipeline)
    expect(page.locator(LINE)).to_have_count(0)
    edges = api.get(graph_url(pipeline)).json()["edges"]
    patches = _patches(page)
    _drag(page, "Write", "Read")
    picker = page.locator(PICKER)
    expect(picker).to_be_visible()
    expect(picker.get_by_role("heading", name="Value from Write")).to_be_visible()
    expect(picker.get_by_role("heading", name="Goes into Read")).to_be_visible()
    # the places are the inputs the definition declares, with the description of each and what the node holds now
    expect(picker.locator('[role="option"]')).to_have_count(2)
    expect(_place(page, "who")).to_contain_text("empty")
    expect(_place(page, "who")).to_contain_text("The who")
    expect(_place(page, "note")).to_contain_text("has text")
    expect(picker.get_by_role("button", name="Map", exact=True)).to_be_disabled()
    _data(page, "greeting").click()
    _place(page, "who").click()
    expect(picker.locator(".mp__result-text")).to_have_text("${node:Write.data.greeting}")
    page.wait_for_timeout(300)
    assert patches == []  # nothing is written before Map
    picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker).to_be_hidden()
    expect(_line(page, "Write", "Read", ids)).to_have_count(1)
    # one request, one setting; the input that has text is as it was
    assert len(patches) == 1
    assert json.loads(patches[0].post_data or "{}") == {
        "config": {"input_values": {"note": "kept", "who": _ref(ids, "Write", "greeting")}}
    }
    assert _node_config(api, pipeline, ids["Read"])["input_values"] == {
        "note": "kept",
        "who": _ref(ids, "Write", "greeting"),
    }
    assert api.get(graph_url(pipeline)).json()["edges"] == edges
    expect(page.locator(ALERT)).to_contain_text("into Read, setting Inputs: who")
    # a second value into an input that has text is appended after it
    _drag(page, "Write", "Read")
    _data(page, "farewell").click()
    _place(page, "who").click()
    expect(picker.locator(".mp__result")).to_contain_text("added at the end")
    picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker).to_be_hidden()
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {
        "note": "kept",
        "who": f"{_ref(ids, 'Write', 'greeting')}{_ref(ids, 'Write', 'farewell')}",
    }
    # two Undo take both back, the stored text of the other input is the one that was; an Undo is a request, a click while one
    # runs is not taken, and its notice comes once it is saved: the second click and the read of the server wait for it
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone: Mapped ${node:Write.data.farewell}")
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone: Mapped ${node:Write.data.greeting}")
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {"note": "kept"}
    expect(page.locator(LINE)).to_have_count(0)


def test_edit_changes_the_value_and_moves_the_reference_to_another_input_another_node_and_the_complete(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _flow(
        api,
        _action(api, "Write", outputs=["greeting", "farewell"]),
        _action(api, "Read", inputs=["who", "note"]),
        _action(api, "Third", inputs=["topic"]),
    )
    greeting = _ref(ids, "Write", "greeting")
    _set(api, pipeline, ids["Read"], {"input_values": {"who": greeting}})
    _open(page, base_url, pipeline)
    picker = page.locator(PICKER)
    patches = _patches(page)

    def edit() -> None:
        _select(page, ids, "Write", "Read")
        page.locator(f"{DETAILS} li").nth(0).get_by_role("button", name="Edit").click()
        expect(picker).to_be_visible()

    def change() -> None:
        picker.get_by_role("button", **CHANGE).click()  # type: ignore[arg-type]
        expect(picker).to_be_hidden()

    # the picker opens on the value and the input of the reference
    edit()
    expect(_place(page, "who")).to_have_attribute("aria-selected", "true")
    expect(_place(page, "who")).to_contain_text("current place")
    expect(_data(page, "greeting")).to_have_attribute("aria-selected", "true")
    # another value, the same input: the reference is replaced where it stands, in one request
    _data(page, "farewell").click()
    change()
    assert [json.loads(p.post_data or "{}") for p in patches] == [
        {"config": {"input_values": {"who": _ref(ids, "Write", "farewell")}}}
    ]
    page.locator(UNDO).click()
    # the notice comes once the Undo is saved (the history awaits its requests): the server is read after it
    expect(page.locator(ALERT)).to_contain_text("Undone")
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {"who": greeting}
    # the same value in another input of the node: one request, and the server drops the input that was emptied
    patches.clear()
    edit()
    _place(page, "note").click()
    expect(picker.locator(".mp__preview-where").nth(0)).to_have_text(
        "Put into Read, setting Inputs: note:"
    )
    change()
    assert len(patches) == 1
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {"note": greeting}
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone")
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {"who": greeting}
    # into an input of another action: that node is written first, then the old input is emptied
    patches.clear()
    edit()
    picker.locator("select").nth(1).select_option(ids["Third"])
    _place(page, "topic").click()
    change()
    assert [p.url.rsplit("/", 1)[-1] for p in patches] == [ids["Third"], ids["Read"]]
    assert _stored(page, api, pipeline, ids["Third"], "input_values") == {"topic": greeting}
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {}
    expect(_line(page, "Write", "Third", ids)).to_be_focused()
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone")
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {"who": greeting}
    assert _stored(page, api, pipeline, ids["Third"], "input_values") == {}
    page.locator(REDO).click()
    expect(page.locator(ALERT)).to_contain_text("Done again")
    assert _stored(page, api, pipeline, ids["Third"], "input_values") == {"topic": greeting}
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {}
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone")
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {"who": greeting}
    # from the input of an action into the value of the Complete
    patches.clear()
    edit()
    picker.locator("select").nth(1).select_option(ids["Complete"])
    _place(page, "final").click()
    change()
    assert [p.url.rsplit("/", 1)[-1] for p in patches] == [ids["Complete"], ids["Read"]]
    (field,) = _stored(page, api, pipeline, ids["Complete"], "outputs")
    assert (field["name"], field["value"]) == ("final", greeting)
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {}
    expect(_line(page, "Write", "Complete", ids)).to_have_count(1)
    expect(_line(page, "Write", "Read", ids)).to_have_count(0)
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone")
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {"who": greeting}
    (field,) = _stored(page, api, pipeline, ids["Complete"], "outputs")
    assert field.get("value", "") == ""
    expect(_line(page, "Write", "Read", ids)).to_have_count(1)


def test_a_value_is_mapped_into_the_inputs_of_a_pipeline_node(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    called = post(api, "/api/pipelines", name="Callee")
    api.patch(
        f"{graph_url(called)}/nodes/{kind_of(api, called, 'trigger')['id']}",
        json={"config": {"inputs": [{"name": "topic", "type": "text", "required": False}]}},
    ).raise_for_status()
    pipeline, ids = _flow(api, _action(api, "Write", outputs=["greeting"]))
    call = node(api, pipeline, "pipeline")
    stage = pipeline["stages"][0][0]
    complete = kind_of(api, pipeline, "complete")
    for edge in api.get(graph_url(pipeline)).json()["edges"]:
        if edge["source_id"] == stage["id"] and edge["target_id"] == complete["id"]:
            api.delete(f"{graph_url(pipeline)}/edges/{edge['id']}").raise_for_status()
    connect(api, pipeline, stage, "end", call, "in")
    connect(api, pipeline, call, "out", complete, "in")
    link(api, pipeline, call, called)
    ids["Callee"] = call["id"]
    arrange(api, pipeline)
    _open(page, base_url, pipeline)
    _drag(page, "Write", "Callee")
    picker = page.locator(PICKER)
    expect(picker.get_by_role("heading", name="Goes into Callee")).to_be_visible()
    expect(picker.locator('[role="option"]')).to_have_count(1)
    _data(page, "greeting").click()
    _place(page, "topic").click()
    picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker).to_be_hidden()
    assert _stored(page, api, pipeline, ids["Callee"], "input_values") == {
        "topic": _ref(ids, "Write", "greeting")
    }
    expect(_line(page, "Write", "Callee", ids)).to_have_count(1)


def test_a_node_that_declares_no_input_says_so_in_words_and_offers_no_place(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, _ = _flow(
        api,
        _action(api, "Write", outputs=["greeting"]),
        _action(api, "Silent", outputs=["nothing"]),
        _action(api, "Read", inputs=["who"]),
    )
    _open(page, base_url, pipeline)
    before = api.get(graph_url(pipeline)).json()["nodes"]
    patches = _patches(page)
    # while the drag is on, a node that has an input is marked and one that has none is dimmed
    x, y = centre(_card(page, "Write").locator(".ge-anchor"))
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 20, y + 80, steps=4)
    expect(_card(page, "Read")).to_have_class(re.compile(r"is-map-target"))
    expect(_card(page, "Silent")).to_have_class(re.compile(r"is-map-refused"))
    page.keyboard.press("Escape")
    page.mouse.up()
    _drag(page, "Write", "Silent")
    expect(page.locator(ALERT)).to_contain_text(
        "Silent declares no inputs, so there is nothing to map into."
    )
    expect(page.locator(PICKER)).to_be_hidden()
    # the picker opened from the key M with the node chosen afterwards says the same, and offers no place
    _card(page, "Write").focus()
    page.keyboard.press("m")
    picker = page.locator(PICKER)
    picker.get_by_label("To", exact=True).select_option(label="Read")
    expect(picker.locator('[role="option"]')).to_have_count(1)
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    assert patches == []
    assert api.get(graph_url(pipeline)).json()["nodes"] == before


def test_a_picker_that_is_open_closes_when_a_placed_action_is_published_and_the_new_input_is_a_place(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    reader = _action(api, "Read", inputs=["who"])
    api.post(f"/api/actions/{reader['id']}/publish", json={"acknowledge": True}).raise_for_status()
    pipeline, ids = _flow(api, _action(api, "Write", outputs=["greeting"]), reader)
    # the draft gets a second input; what runs has one until it is published
    trigger = kind_of(api, reader, "trigger")
    inputs = trigger["config"]["inputs"]
    api.patch(
        f"{graph_url(reader)}/nodes/{trigger['id']}",
        json={
            "config": {"inputs": [*inputs, {"name": "topic", "type": "text", "required": False}]}
        },
    ).raise_for_status()
    _open(page, base_url, pipeline)
    patches = _patches(page)
    _drag(page, "Write", "Read")
    picker = page.locator(PICKER)
    expect(picker.locator('[role="option"]')).to_have_count(1)
    _data(page, "greeting").click()
    _place(page, "who").click()
    api.post(f"/api/actions/{reader['id']}/publish", json={"acknowledge": True}).raise_for_status()
    expect(picker).to_be_hidden()  # what was chosen in it is not written
    page.wait_for_timeout(300)
    assert patches == []
    assert _node_config(api, pipeline, ids["Read"]).get("input_values", {}) == {}
    # opened again, it has the input of what runs now
    _drag(page, "Write", "Read")
    expect(picker.locator('[role="option"]')).to_have_count(2)
    expect(_place(page, "topic")).to_be_visible()
    page.keyboard.press("Escape")
    # a draft that is thrown away closes it as well
    api.patch(
        f"{graph_url(reader)}/nodes/{trigger['id']}", json={"config": {"inputs": inputs}}
    ).raise_for_status()
    _drag(page, "Write", "Read")
    expect(picker).to_be_visible()
    api.post(f"/api/actions/{reader['id']}/draft/discard").raise_for_status()
    expect(picker).to_be_hidden()


def test_an_if_and_a_timer_in_the_pipeline_do_not_get_in_the_way_of_a_mapping(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _flow(
        api,
        _action(api, "Write", outputs=["greeting"]),
        _action(api, "Read", inputs=["who"]),
    )
    base = graph_url(pipeline)
    stage_one = pipeline["stages"][0][0]
    stage_two = pipeline["stages"][1][0]
    pause = node(api, pipeline, "timer", name="Pause", seconds=1)
    for edge in api.get(base).json()["edges"]:
        if edge["source_id"] == stage_one["id"] and edge["target_id"] == stage_two["id"]:
            api.delete(f"{base}/edges/{edge['id']}").raise_for_status()
    connect(api, pipeline, stage_one, "end", pause, "in")
    connect(api, pipeline, pause, "out", stage_two, "start")
    decide = node(api, pipeline, "if", name="Decide", stage_id=stage_two["id"], x=250, y=48)
    ids.update({"Pause": pause["id"], "Decide": decide["id"]})
    arrange(api, pipeline)
    # the wider second stage holds the If; what lies to its right moves over, and the Timer stands below the row
    moved = api.get(base).json()["nodes"]
    api.patch(f"{base}/nodes/{stage_two['id']}", json={"width": 560}).raise_for_status()
    for each in moved:
        if each["stage_id"] is None and each["x"] > stage_two["x"]:
            api.patch(f"{base}/nodes/{each['id']}", json={"x": each["x"] + 200}).raise_for_status()
    api.patch(f"{base}/nodes/{pause['id']}", json={"x": 40, "y": 330}).raise_for_status()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    _open(page, base_url, pipeline)
    patches = _patches(page)
    # the Timer has no setting that takes a reference
    _drag(page, "Write", "Pause")
    expect(page.locator(ALERT)).to_contain_text("Pause takes no references in its settings.")
    expect(page.locator(PICKER)).to_be_hidden()
    # the input of Read is mapped as without them
    _drag(page, "Write", "Read")
    expect(page.locator(PICKER)).to_be_visible()
    _data(page, "greeting").click()
    _place(page, "who").click()
    page.locator(PICKER).get_by_role("button", name="Map", exact=True).click()
    expect(_line(page, "Write", "Read", ids)).to_have_count(1)
    assert len(patches) == 1
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {
        "who": _ref(ids, "Write", "greeting")
    }
    page.locator(UNDO).click()
    expect(_line(page, "Write", "Read", ids)).to_have_count(0)
    assert errors == []
