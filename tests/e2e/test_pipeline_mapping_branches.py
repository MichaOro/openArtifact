"""In the browser: the branch nodes of a pipeline in the Mapping tab (static/js/editor/mapping-targets-model.js, mapping-picker.js, canvas.js, ADR-169).

An If, a Switch and a Timer of a pipeline (ADR-168) stand in a stage and on the line between the stages. They take part in the mapping like any node: the result of an If or a Switch
(`output`, `data`) is a value with an anchor, the conditions of an If and the conditions of the rules of a Switch are places, and a line joins two nodes of one stage or a node of a stage
and one outside. A reference to such a result is not marked. Nothing here is stored but the settings the picker writes.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.test_mapping_create import ALERT, PICKER, UNDO, _drag, _patches, _place
from tests.e2e.test_mapping_remove import DETAILS, _node_config, _select
from tests.e2e.test_mapping_tab import LINE, _card, _line
from tests.e2e.test_pipeline_mapping_create import _action, _data, _stored
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    if_config,
    kind_of,
    link,
    node,
    switch_config,
    switch_rule,
)

BADGE = ".ge-broken"


def _place_in(api: httpx.Client, pipeline: dict[str, Any], node_id: str, **fields: Any) -> None:
    api.patch(f"{graph_url(pipeline)}/nodes/{node_id}", json=fields).raise_for_status()


def _open(page: Page, base_url: str, pipeline: dict[str, Any]) -> None:
    page.set_viewport_size({"width": 1700, "height": 900})
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    expect(page.locator(".ge-node--stage").first).to_be_visible()
    page.click("[data-zoom-fit]")
    page.get_by_role("tab", name="Mapping").click()
    expect(page.get_by_role("tab", name="Mapping")).to_have_attribute("aria-selected", "true")


def _inside(api: httpx.Client) -> tuple[dict[str, Any], dict[str, str]]:
    """Stage 1 holds Write -> Decide (an If) -> Read; Stage 2 holds Answer. Write declares ``greeting``, Read and Answer take ``who``, Read declares ``reply``.
    The If's condition and the inputs hold no reference. Returns the pipeline and the ids by name."""
    pipeline = build_pipeline(api, stages=2, name="Branched flow")
    (first, write), (second, answer) = pipeline["stages"]
    read = node(api, pipeline, "action", stage_id=first["id"], x=560, y=60)
    decide = node(
        api, pipeline, "if", name="Decide", stage_id=first["id"], x=270, y=48, config=if_config("")
    )
    link(api, pipeline, write, _action(api, "Write", outputs=["greeting"]))
    link(api, pipeline, read, _action(api, "Read", inputs=["who"], outputs=["reply"]))
    link(api, pipeline, answer, _action(api, "Answer", inputs=["who"]))
    for edge in api.get(graph_url(pipeline)).json()["edges"]:
        if (
            edge["source_id"] == write["id"]
        ):  # Write no longer leaves the stage: it goes through the If
            api.delete(f"{graph_url(pipeline)}/edges/{edge['id']}").raise_for_status()
    connect(api, pipeline, write, "pass", decide, "in")
    connect(api, pipeline, decide, "pass", read, "in")
    connect(api, pipeline, decide, "not_pass", first, "end")
    connect(api, pipeline, read, "pass", first, "end")
    complete = kind_of(api, pipeline, "complete")
    _place_in(api, pipeline, first["id"], x=40, y=40, width=820, height=240)
    _place_in(api, pipeline, second["id"], x=900, y=40, width=300, height=240)
    _place_in(api, pipeline, complete["id"], x=1240, y=110)
    return pipeline, {
        "Write": write["id"],
        "Decide": decide["id"],
        "Read": read["id"],
        "Answer": answer["id"],
    }


def _checked(page: Page) -> Any:
    """The answer of the check for the references: the tab asks for it a moment after a change (300 ms), so a mark that would come is there when this returns."""
    return page.expect_response(lambda r: "scope=references" in r.url)


def test_an_if_in_a_stage_has_an_anchor_and_its_conditions_and_result_can_be_mapped_in_the_stage_and_out_of_it(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _inside(api)
    greeting = f"${{node:{ids['Write']}.data.greeting}}"
    _open(page, base_url, pipeline)
    # the nodes that leave a value have an anchor: the If does, Answer leaves none
    for name in ("Write", "Decide", "Read"):
        expect(_card(page, name).locator(".ge-anchor")).to_have_count(1)
    expect(_card(page, "Answer").locator(".ge-anchor")).to_have_count(0)
    patches = _patches(page)
    # a value of Write into the condition of the If: the places are its two sides
    _drag(page, "Write", "Decide")
    picker = page.locator(PICKER)
    expect(picker).to_be_visible()
    expect(picker.get_by_role("heading", name="Goes into Decide")).to_be_visible()
    expect(_place(page, "Condition 1: left value")).to_be_visible()
    expect(_place(page, "Condition 1: right value")).to_be_visible()
    _data(page, "greeting").click()
    _place(page, "Condition 1: left value").click()
    picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker).to_be_hidden()
    expect(_line(page, "Write", "Decide", ids)).to_have_count(1)
    (patch,) = patches
    written = json.loads(patch.post_data or "{}")["config"]["conditions"]
    assert written["items"][0]["left"] == greeting
    assert _node_config(api, pipeline, ids["Decide"])["conditions"]["items"][0]["left"] == greeting
    # the result of the If into the input of the action behind it, in the same stage
    _drag(page, "Decide", "Read")
    expect(picker.get_by_role("heading", name="Value from Decide")).to_be_visible()
    picker.get_by_label("Search the values of this node").fill("output")
    page.locator(f'{PICKER} [role="treeitem"][aria-label^="output,"]').first.click()
    _place(page, "who").click()
    with _checked(page):
        picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker).to_be_hidden()
    expect(_line(page, "Decide", "Read", ids)).to_have_count(1)
    assert _stored(page, api, pipeline, ids["Read"], "input_values") == {
        "who": f"${{node:{ids['Decide']}.output}}"
    }
    # into an action of the other stage: a line over the frame
    _drag(page, "Decide", "Answer")
    page.locator(f'{PICKER} [role="treeitem"][aria-label^="output,"]').first.click()
    _place(page, "who").click()
    with _checked(page):
        picker.get_by_role("button", name="Map", exact=True).click()
    expect(_line(page, "Decide", "Answer", ids)).to_have_count(1)
    # a reference to the result of a branch node is no broken reference and does not stand out as one that does not fit
    page.wait_for_timeout(500)
    expect(page.locator(BADGE)).to_have_count(0)
    expect(page.locator(f"{LINE}.is-unfit")).to_have_count(0)
    # the line is selected, read and taken out again; Undo brings it back
    _select(page, ids, "Decide", "Read")
    expect(page.locator(DETAILS)).to_contain_text("Decide")
    page.locator(DETAILS).get_by_role("button", name="Remove").first.click()
    expect(_line(page, "Decide", "Read", ids)).to_have_count(0)
    page.locator(UNDO).click()
    expect(_line(page, "Decide", "Read", ids)).to_have_count(1)


def _on_the_line(api: httpx.Client) -> tuple[dict[str, Any], dict[str, str]]:
    """Stage 1 holds Write; the line goes on through Route (a Switch, whose first rule is named Gold) to Stage 2, which holds Answer; Complete.
    Write declares ``greeting``; Answer takes ``who``."""
    pipeline = build_pipeline(api, stages=2, name="Routed flow")
    (first, write), (second, answer) = pipeline["stages"]
    link(api, pipeline, write, _action(api, "Write", outputs=["greeting"]))
    link(api, pipeline, answer, _action(api, "Answer", inputs=["who"]))
    route = node(
        api,
        pipeline,
        "switch",
        name="Route",
        x=480,
        y=110,
        config=switch_config(switch_rule("Gold", "", "equals", "gold"), fallback="none"),
    )
    for edge in api.get(graph_url(pipeline)).json()["edges"]:
        if edge["source_id"] == first["id"] and edge["source_port"] == "end":
            api.delete(f"{graph_url(pipeline)}/edges/{edge['id']}").raise_for_status()
    connect(api, pipeline, first, "end", route, "in")
    connect(api, pipeline, route, "case_1", second, "start")
    complete = kind_of(api, pipeline, "complete")
    _place_in(api, pipeline, first["id"], x=40, y=40, width=360, height=240)
    _place_in(api, pipeline, second["id"], x=800, y=40, width=360, height=240)
    _place_in(api, pipeline, complete["id"], x=1240, y=110)
    return pipeline, {"Write": write["id"], "Route": route["id"], "Answer": answer["id"]}


def test_a_switch_between_the_stages_has_an_anchor_its_rules_are_places_and_its_result_maps_into_a_stage(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _on_the_line(api)
    _open(page, base_url, pipeline)
    expect(_card(page, "Route").locator(".ge-anchor")).to_have_count(1)
    # a value of Write into the condition of the first rule: the place names the rule and the condition
    _drag(page, "Write", "Route")
    picker = page.locator(PICKER)
    expect(picker).to_be_visible()
    expect(_place(page, "Rule 1 (Gold), condition 1: left value")).to_be_visible()
    expect(_place(page, "Rule 1 (Gold), condition 1: right value")).to_be_visible()
    _data(page, "greeting").click()
    _place(page, "Rule 1 (Gold), condition 1: left value").click()
    picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker).to_be_hidden()
    expect(_line(page, "Write", "Route", ids)).to_have_count(1)
    (rule,) = _stored(page, api, pipeline, ids["Route"], "rules")
    assert rule["name"] == "Gold"
    assert rule["conditions"]["items"][0]["left"] == f"${{node:{ids['Write']}.data.greeting}}"
    # the result of the Switch, which stands outside every stage, into the input of an action in a stage
    _drag(page, "Route", "Answer")
    expect(picker.get_by_role("heading", name="Value from Route")).to_be_visible()
    picker.get_by_label("Search the values of this node").fill("output")
    page.locator(f'{PICKER} [role="treeitem"][aria-label^="output,"]').first.click()
    _place(page, "who").click()
    with _checked(page):
        picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker).to_be_hidden()
    expect(_line(page, "Route", "Answer", ids)).to_have_count(1)
    assert _stored(page, api, pipeline, ids["Answer"], "input_values") == {
        "who": f"${{node:{ids['Route']}.output}}"
    }
    page.wait_for_timeout(500)
    expect(page.locator(BADGE)).to_have_count(0)
    expect(page.locator(f"{LINE}.is-unfit")).to_have_count(0)
    # the line is read and the reference taken out
    _select(page, ids, "Route", "Answer")
    page.locator(DETAILS).get_by_role("button", name="Remove").first.click()
    expect(_line(page, "Route", "Answer", ids)).to_have_count(0)
    assert _stored(page, api, pipeline, ids["Answer"], "input_values") == {}


def test_a_timer_between_the_stages_has_no_place_says_so_and_its_values_are_the_ones_every_result_has(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """A Timer leaves no content (its `output` and `data` are empty), only what every result has; it takes no reference in its one setting, the seconds."""
    pipeline, ids = _inside(api)
    graph = api.get(graph_url(pipeline)).json()
    first, second = (
        next(n for n in graph["nodes"] if n["kind"] == "stage" and n["name"] == f"Stage {i}")
        for i in (1, 2)
    )
    pause = node(api, pipeline, "timer", name="Pause", seconds=3, x=420, y=330)
    for edge in graph["edges"]:
        if (edge["source_id"], edge["source_port"], edge["target_id"]) == (
            first["id"],
            "end",
            second["id"],
        ):
            api.delete(f"{graph_url(pipeline)}/edges/{edge['id']}").raise_for_status()
    connect(api, pipeline, first, "end", pause, "in")
    connect(api, pipeline, pause, "out", second, "start")
    ids["Pause"] = pause["id"]
    before = api.get(graph_url(pipeline)).json()["nodes"]
    _open(page, base_url, pipeline)
    patches = _patches(page)
    # a drag onto the Timer says that it takes nothing, in words, and writes nothing
    _drag(page, "Write", "Pause")
    expect(page.locator(ALERT)).to_contain_text("Pause takes no references in its settings.")
    expect(page.locator(PICKER)).to_be_hidden()
    # a drag out of it opens the picker: the text of the value says that it is empty
    _drag(page, "Pause", "Answer")
    picker = page.locator(PICKER)
    expect(picker.get_by_role("heading", name="Value from Pause")).to_be_visible()
    picker.get_by_label("Search the values of this node").fill("output")
    row = page.locator(f'{PICKER} [role="treeitem"][aria-label^="output,"]').first
    expect(row).to_contain_text("Empty: the node only waits.")
    page.locator(PICKER).get_by_role("button", name="Cancel").click()
    expect(picker).to_be_hidden()
    assert patches == []
    assert api.get(graph_url(pipeline)).json()["nodes"] == before
