"""In the browser: the Mapping tab of the pipeline editor (static/js/editor/view-tabs.js, canvas.js, mapping-lines-model.js).

A pipeline's editor has the two tabs of an action's editor, Definition and Mapping. In Mapping the references that exist in the settings of the nodes are lines: the values
an action or a pipeline node takes for its inputs (`input_values`) and the values of the Complete. A line is selected, its details are read, a reference is removed and the
change undone and done again, as in an action. The lines run from a node of one stage to a node of another stage over the frames of the stages; a stage is a frame and no card.
An If or a Timer in the pipeline changes nothing of that. Nothing of the tab is stored.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import arrange, centre
from tests.e2e.test_mapping_remove import (
    ALERT,
    DETAILS,
    REDO,
    UNDO,
    _node_config,
    _patches,
    _select,
)
from tests.e2e.test_mapping_tab import LINE, TABS, _card, _line, _storage
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    if_config,
    kind_of,
    link,
    node,
    post,
)


def _writer(api: httpx.Client, name: str) -> dict[str, Any]:
    """An action definition whose Output declares the value ``greeting``."""
    writer = post(api, "/api/actions", name=name)
    api.patch(
        f"{graph_url(writer)}/nodes/{kind_of(api, writer, 'output')['id']}",
        json={"config": {"outputs": [{"name": "greeting", "type": "text", "value": "Hello"}]}},
    ).raise_for_status()
    return writer


def _reader(api: httpx.Client, name: str) -> dict[str, Any]:
    """An action definition that takes the input ``who`` and declares the value ``reply``."""
    reader = post(api, "/api/actions", name=name)
    api.patch(
        f"{graph_url(reader)}/nodes/{kind_of(api, reader, 'trigger')['id']}",
        json={"config": {"inputs": [{"name": "who", "type": "text", "required": False}]}},
    ).raise_for_status()
    api.patch(
        f"{graph_url(reader)}/nodes/{kind_of(api, reader, 'output')['id']}",
        json={
            "config": {"outputs": [{"name": "reply", "type": "text", "value": "Re: ${input.who}"}]}
        },
    ).raise_for_status()
    return reader


def _pipeline(api: httpx.Client) -> tuple[dict[str, Any], dict[str, str]]:
    """Trigger -> Stage 1 [Write] -> Stage 2 [Read] -> Stage 3 [Answer] -> Complete, with these references:
    Read takes ``who`` from Write; Answer takes ``who`` from Write and from Read (two references of one line, one of them over a whole stage); the Complete takes ``final`` from
    Answer. A placed action is shown by the name of its definition, so the three definitions are called Write, Read and Answer. Returns the pipeline and the ids of the nodes
    by name."""
    writer, reader, answerer = _writer(api, "Write"), _reader(api, "Read"), _reader(api, "Answer")
    pipeline = build_pipeline(api, stages=3, name="Mapped flow")
    (_, write), (_, read), (_, answer) = pipeline["stages"]
    ids = {"Write": write["id"], "Read": read["id"], "Answer": answer["id"]}
    base = graph_url(pipeline)
    for placed, definition in ((write, writer), (read, reader), (answer, answerer)):
        link(api, pipeline, placed, definition)
    api.patch(
        f"{base}/nodes/{read['id']}",
        json={"config": {"input_values": {"who": f"${{node:{write['id']}.data.greeting}}"}}},
    ).raise_for_status()
    api.patch(
        f"{base}/nodes/{answer['id']}",
        json={
            "config": {
                "input_values": {
                    "who": f"${{node:{write['id']}.data.greeting}} and ${{node:{read['id']}.data.reply}}"
                }
            }
        },
    ).raise_for_status()
    complete = kind_of(api, pipeline, "complete")
    api.patch(
        f"{base}/nodes/{complete['id']}",
        json={
            "config": {
                "outputs": [
                    {
                        "name": "final",
                        "type": "text",
                        "value": f"${{node:{answer['id']}.data.reply}}",
                    }
                ]
            }
        },
    ).raise_for_status()
    ids["Complete"] = complete["id"]
    arrange(api, pipeline)
    # Answer sits lower in its stage: the line from Write does not run along the line from Write to Read, which is how a pipeline of one action in each stage is drawn
    api.patch(f"{base}/nodes/{answer['id']}", json={"y": 110}).raise_for_status()
    return pipeline, ids


def _open(page: Page, base_url: str, pipeline: dict[str, Any]) -> None:
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    expect(page.locator(".ge-node--stage").first).to_be_visible()
    page.click("[data-zoom-fit]")


def _mapping(page: Page) -> None:
    page.get_by_role("tab", name="Mapping").click()
    expect(page.get_by_role("tab", name="Mapping")).to_have_attribute("aria-selected", "true")


def test_a_pipeline_editor_has_the_two_tabs_that_switch_with_the_keyboard_and_opens_on_definition(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, _ = _pipeline(api)
    _open(page, base_url, pipeline)
    tabs = page.locator(TABS)
    expect(tabs).to_have_attribute("role", "tablist")
    expect(tabs).to_have_accessible_name("View of the graph")
    expect(tabs.get_by_role("tab")).to_have_text(["Definition", "Mapping"])
    definition, mapping = (
        tabs.get_by_role("tab", name="Definition"),
        tabs.get_by_role("tab", name="Mapping"),
    )
    expect(definition).to_have_attribute("aria-selected", "true")
    expect(mapping).to_have_attribute("aria-selected", "false")
    expect(page.get_by_role("tabpanel")).to_be_visible()
    expect(page.locator(LINE)).to_have_count(0)
    before = _storage(page)
    definition.focus()
    page.keyboard.press("ArrowRight")
    expect(mapping).to_have_attribute("aria-selected", "true")
    expect(page.get_by_role("tabpanel")).to_have_accessible_name("Mapping")
    page.keyboard.press("Home")
    expect(definition).to_have_attribute("aria-selected", "true")
    page.keyboard.press("End")
    expect(mapping).to_have_attribute("aria-selected", "true")
    assert _storage(page) == before  # nothing of the view is kept in the browser
    # a reload opens on Definition again
    page.reload()
    expect(page.locator(".ge-node--stage").first).to_be_visible()
    expect(page.locator(TABS).get_by_role("tab", name="Definition")).to_have_attribute(
        "aria-selected", "true"
    )
    expect(page.locator(LINE)).to_have_count(0)
    expect(page.locator("[data-mapping-history]")).to_be_hidden()


def test_the_references_of_the_nodes_are_lines_across_the_frames_of_the_stages_and_a_stage_is_no_card(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _pipeline(api)
    _open(page, base_url, pipeline)
    status = page.locator("[data-view-status]")
    # the tab asks the server's check for its verdict on the references of the pipeline, as it does for an action
    with page.expect_response(lambda r: "scope=references" in r.url) as asked:
        _mapping(page)
    assert asked.value.status == 200
    assert f"/api/pipelines/{pipeline['id']}/check" in asked.value.url
    # Write -> Read, Write -> Answer, Read -> Answer and Answer -> Complete: four lines
    expect(page.locator(LINE)).to_have_count(4)
    expect(status).to_contain_text("Mapping view: 4 lines")
    for source, target, label in (
        ("Write", "Read", "greeting"),
        ("Write", "Answer", "greeting"),
        ("Read", "Answer", "reply"),
        ("Answer", "Complete", "reply"),
    ):
        line = _line(page, source, target, ids)
        expect(line, f"{source} -> {target}").to_have_count(1)
        expect(line).to_have_attribute("data-mapping-label", label)
    # the line over the whole second stage joins the card of the first stage and the card of the third; the frame is no card of the mapping
    title = _line(page, "Write", "Answer", ids).locator("title").text_content() or ""
    assert "Write → Answer" in title
    assert "${node:Write.data.greeting}" in title
    # the frames of the stages are not greyed as a card with no mapping is, and no stage has an anchor or a mark of its own
    expect(page.locator(".ge-node--stage.is-unmapped")).to_have_count(0)
    expect(
        page.locator(".ge-node--stage .ge-stage__header .ge-anchor, .ge-node--stage > .ge-anchor")
    ).to_have_count(0)
    # the Trigger has no mapping and is grey; the cards that are on a line keep their colour
    expect(page.locator(".ge-node--trigger")).to_have_class(re.compile(r"is-unmapped"))
    for name in ("Write", "Read", "Answer"):
        expect(_card(page, name)).not_to_have_class(re.compile(r"is-unmapped"))
    expect(_card(page, "Read")).to_have_accessible_description("mapped with: Write, Answer")
    # the lines run behind the cards: the pointer reaches the card, not the line under it
    for name in ("Write", "Read", "Answer"):
        x, y = centre(_card(page, name))
        top = page.evaluate(
            "([x, y]) => document.elementFromPoint(x, y).closest('.ge-node')?.getAttribute('aria-label')",
            [x, y],
        )
        assert top is not None and top.endswith(f": {name}"), (name, top)
    # a line starts at the side of the card whose data is used and ends at the side of the card that uses it, inside the frames of both stages
    ends = (
        _line(page, "Write", "Read", ids)
        .locator(".ge-mapline__line")
        .evaluate(
            """e => {
            const at = (p) => ({x: p.x, y: p.y});
            return {from: at(e.getPointAtLength(0)), to: at(e.getPointAtLength(e.getTotalLength())), marker: e.getAttribute('marker-end')};
        }"""
        )
    )
    assert ends["marker"] == "url(#ge-arrow-mapping)"
    assert (
        ends["to"]["x"] > ends["from"]["x"]
    )  # the data goes to the right, from stage 1 to stage 2
    # Definition shows none of it
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator(LINE)).to_have_count(0)
    expect(page.locator(".ge-node.is-unmapped")).to_have_count(0)


def test_in_mapping_the_connections_of_the_flow_and_the_ports_are_inert_and_in_definition_they_work(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, _ = _pipeline(api)
    _open(page, base_url, pipeline)
    edges = api.get(graph_url(pipeline)).json()["edges"]
    _mapping(page)
    expect(page.locator(".ge-edge").first).to_have_css("opacity", re.compile(r"^0?\.\d+$"))
    expect(page.locator(".ge-edge__hit").first).to_have_css("pointer-events", "none")
    port = page.locator(".ge-node--stage .ge-port").first
    expect(port).to_have_css("pointer-events", "none")
    # a drag from a port of a stage draws no connection and makes none
    x, y = centre(page.locator(".ge-node--trigger .ge-port[data-direction='output']"))
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 90, y + 40, steps=5)
    expect(page.locator(".ge-edge__line--draft")).to_have_count(0)
    page.mouse.up()
    assert api.get(graph_url(pipeline)).json()["edges"] == edges
    # a selected connection cannot be deleted from Mapping: the keys change nothing
    page.locator("[data-viewport]").focus()
    page.keyboard.press("Delete")
    assert api.get(graph_url(pipeline)).json()["edges"] == edges
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator(".ge-node--stage .ge-port").first).to_have_css("pointer-events", "auto")
    expect(page.locator(".ge-edge")).to_have_count(len(edges))


def test_a_line_is_selected_its_details_name_the_node_the_setting_and_the_reference_and_close_lets_go(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _pipeline(api)
    _open(page, base_url, pipeline)
    _mapping(page)
    _select(page, ids, "Read", "Answer")
    details = page.locator(DETAILS)
    rows = details.locator("li")
    expect(rows).to_have_count(1)
    expect(rows.locator("code")).to_have_text("${node:Read.data.reply}")
    expect(details).to_contain_text("in Answer, setting Inputs")
    expect(_line(page, "Read", "Answer", ids)).to_have_class(re.compile(r"is-selected"))
    page.get_by_role("button", name="Close the mapping details").click()
    expect(details).to_be_hidden()
    expect(page.locator(".ge-mapline.is-selected")).to_have_count(0)
    # the Complete: the value of an output field of the pipeline
    _select(page, ids, "Answer", "Complete")
    expect(page.locator(f"{DETAILS} li code")).to_have_text("${node:Answer.data.reply}")
    expect(page.locator(DETAILS)).to_contain_text("in Complete, setting Outputs")


def test_remove_takes_one_reference_out_of_the_input_of_an_action_and_undo_and_redo_bring_it_back_and_again(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _pipeline(api)
    _open(page, base_url, pipeline)
    _mapping(page)
    expect(page.locator("[data-mapping-history]")).to_be_visible()
    expect(page.locator(UNDO)).to_be_disabled()
    graph_before = api.get(graph_url(pipeline)).json()
    original = _node_config(api, pipeline, ids["Answer"])["input_values"]["who"]
    patches = _patches(page)
    _select(page, ids, "Write", "Answer")
    rows = page.locator(f"{DETAILS} li")
    expect(rows).to_have_count(1)
    rows.get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text("Removed ${node:Write.data.greeting} from Answer")
    # one request, holding the one setting that holds the reference (the whole object of the inputs), the words around it as they were (the server trims the text)
    assert len(patches) == 1
    sent = json.loads(patches[0].post_data or "{}")
    kept = f"and ${{node:{ids['Read']}.data.reply}}"
    assert sent == {"config": {"input_values": {"who": kept}}}, sent
    stored = _node_config(api, pipeline, ids["Answer"])["input_values"]["who"]
    assert stored == kept
    expect(_line(page, "Write", "Answer", ids)).to_have_count(0)
    expect(page.locator(LINE)).to_have_count(3)
    # the nodes and the connections of the flow are as they were
    graph_after = api.get(graph_url(pipeline)).json()
    assert graph_after["edges"] == graph_before["edges"]
    assert [(n["id"], n["name"], n["x"], n["y"], n["stage_id"]) for n in graph_after["nodes"]] == [
        (n["id"], n["name"], n["x"], n["y"], n["stage_id"]) for n in graph_before["nodes"]
    ]
    # undo puts the reference back, redo takes it out again, undo once more
    expect(page.locator(UNDO)).to_be_enabled()
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone")
    assert _node_config(api, pipeline, ids["Answer"])["input_values"]["who"] == original
    expect(page.locator(LINE)).to_have_count(4)
    expect(page.locator(REDO)).to_be_enabled()
    page.locator(REDO).click()
    expect(page.locator(LINE)).to_have_count(3)
    assert _node_config(api, pipeline, ids["Answer"])["input_values"]["who"] == stored
    page.keyboard.press("Control+z")
    expect(page.locator(LINE)).to_have_count(4)
    assert _node_config(api, pipeline, ids["Answer"])["input_values"]["who"] == original


def test_a_drop_on_an_action_node_and_the_edit_of_its_input_say_that_the_value_is_written_in_its_window(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The places of the inputs of an action or pipeline node follow in a later step; until then the tab says where the value is written and writes nothing."""
    pipeline, ids = _pipeline(api)
    _open(page, base_url, pipeline)
    _mapping(page)
    before = api.get(graph_url(pipeline)).json()["nodes"]
    start = centre(page.locator(f'.ge-node[data-node-id="{ids["Write"]}"] .ge-anchor'))
    end = centre(_card(page, "Read"))
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*end, steps=8)
    page.mouse.up()
    expect(page.locator(ALERT)).to_contain_text(
        "The values of Read are written in its window for now (Inputs)."
    )
    expect(page.locator("[data-mapping-picker]")).to_be_hidden()
    # the Edit of a reference in an input opens the picker on it, and its note says the same instead of "takes no references"
    _select(page, ids, "Write", "Answer")
    page.locator(f"{DETAILS} li").get_by_role("button", name="Edit").click()
    note = page.locator("[data-mapping-picker]")
    expect(note).to_contain_text("The values of Answer are written in its window for now (Inputs).")
    expect(note).not_to_contain_text("takes no references")
    expect(note.get_by_role("button", name="Change")).to_be_disabled()
    note.get_by_role("button", name="Cancel").click()
    assert api.get(graph_url(pipeline)).json()["nodes"] == before


def test_delete_on_a_line_with_one_reference_empties_the_input_and_the_server_drops_it_and_undo_puts_it_back(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _pipeline(api)
    _open(page, base_url, pipeline)
    _mapping(page)
    original = _node_config(api, pipeline, ids["Read"])["input_values"]
    assert original == {"who": f"${{node:{ids['Write']}.data.greeting}}"}
    # (the line of Write to Read starts where the line of Write to Answer does: the pointer finds the other, so the keyboard takes this one)
    line = _line(page, "Write", "Read", ids)
    line.focus()
    page.keyboard.press("Delete")
    expect(page.locator(ALERT)).to_contain_text("Removed ${node:Write.data.greeting} from Read")
    expect(line).to_have_count(0)
    assert _node_config(api, pipeline, ids["Read"]).get("input_values") in ({}, None)
    page.keyboard.press("Control+z")
    expect(page.locator(LINE)).to_have_count(4)
    assert _node_config(api, pipeline, ids["Read"])["input_values"] == original


def test_remove_in_the_value_of_the_complete_and_undo(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _pipeline(api)
    _open(page, base_url, pipeline)
    _mapping(page)
    before = _node_config(api, pipeline, ids["Complete"])["outputs"]
    _select(page, ids, "Answer", "Complete")
    page.locator(f"{DETAILS} li").get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text("Removed ${node:Answer.data.reply} from")
    expect(_line(page, "Answer", "Complete", ids)).to_have_count(0)
    after = _node_config(api, pipeline, ids["Complete"])["outputs"]
    assert [(o["name"], o["type"], o.get("value", "")) for o in after] == [("final", "text", "")]
    page.locator(UNDO).click()
    expect(_line(page, "Answer", "Complete", ids)).to_have_count(1)
    assert _node_config(api, pipeline, ids["Complete"])["outputs"] == before


def test_undo_and_redo_belong_to_mapping_and_a_reload_forgets_them(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _pipeline(api)
    _open(page, base_url, pipeline)
    _mapping(page)
    _select(page, ids, "Read", "Answer")
    page.locator(f"{DETAILS} li").get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text("Removed")
    expect(page.locator(UNDO)).to_be_enabled()
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator("[data-mapping-history]")).to_be_hidden()
    page.locator("[data-viewport]").focus()
    page.keyboard.press("Control+z")  # no undo outside Mapping: the reference stays out
    assert ids["Read"] not in _node_config(api, pipeline, ids["Answer"])["input_values"]["who"]
    page.reload()
    expect(page.locator(".ge-node--stage").first).to_be_visible()
    _mapping(page)
    expect(page.locator(UNDO)).to_be_disabled()


def test_an_if_in_a_stage_and_a_timer_between_the_stages_leave_the_editor_usable_in_both_tabs(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The kinds of ADR-168 stand in a stage and on the line between the stages. This step reads and draws the references that exist; the nodes stay as they are."""
    pipeline, ids = _pipeline(api)
    base = graph_url(pipeline)
    graph = api.get(base).json()
    stage_one, stage_two = (
        next(n for n in graph["nodes"] if n["kind"] == "stage" and n["name"] == f"Stage {i}")
        for i in (1, 2)
    )
    # an If after Read, in stage 2, whose condition asks for a value of Write; a Timer between stage 1 and stage 2
    decide = node(
        api,
        pipeline,
        "if",
        name="Decide",
        stage_id=stage_two["id"],
        x=250,
        y=48,
        config=if_config(f"${{node:{ids['Write']}.data.greeting}}", "equals", "Hello"),
    )
    pause = node(api, pipeline, "timer", name="Pause", seconds=1)
    ids.update({"Decide": decide["id"], "Pause": pause["id"]})
    for edge in graph["edges"]:
        wired = (edge["source_id"], edge["source_port"], edge["target_id"], edge["target_port"])
        if wired in (
            (stage_one["id"], "end", stage_two["id"], "start"),
            (ids["Read"], "pass", stage_two["id"], "end"),
        ):
            api.delete(f"{base}/edges/{edge['id']}").raise_for_status()
    connect(api, pipeline, stage_one, "end", pause, "in")
    connect(api, pipeline, pause, "out", stage_two, "start")
    connect(api, pipeline, {"id": ids["Read"], "kind": "action"}, "pass", decide, "in")
    connect(api, pipeline, decide, "pass", stage_two, "end")
    connect(api, pipeline, decide, "not_pass", stage_two, "end")
    arrange(api, pipeline)
    # the wider second stage holds the If; what lies to its right moves over
    moved = api.get(base).json()["nodes"]
    api.patch(f"{base}/nodes/{stage_two['id']}", json={"width": 560}).raise_for_status()
    for each in moved:
        if each["stage_id"] is None and each["x"] > stage_two["x"]:
            api.patch(f"{base}/nodes/{each['id']}", json={"x": each["x"] + 200}).raise_for_status()
    api.patch(f"{base}/nodes/{pause['id']}", json={"x": 40, "y": 330}).raise_for_status()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    _open(page, base_url, pipeline)
    expect(page.locator(".ge-node--if")).to_have_count(1)
    expect(page.locator(".ge-node--timer")).to_have_count(1)
    flow = page.locator(".ge-edge").count()
    _mapping(page)
    # the references that exist are lines, the If's one included; the Timer has none and is grey
    expect(page.locator(LINE)).to_have_count(5)
    expect(_line(page, "Write", "Decide", ids)).to_have_count(1)
    expect(page.locator(".ge-node--timer")).to_have_class(re.compile(r"is-unmapped"))
    expect(page.locator(".ge-edge")).to_have_count(flow)
    # a line of the stages is selected and its details are read with the If and the Timer in the graph
    _select(page, ids, "Answer", "Complete")
    expect(page.locator(f"{DETAILS} li code")).to_have_text("${node:Answer.data.reply}")
    page.get_by_role("button", name="Close the mapping details").click()
    # a card of a stage is still moved and the line follows it
    line = _line(page, "Write", "Read", ids).locator(".ge-mapline__line")
    d = line.get_attribute("d")
    x, y = centre(_card(page, "Read"))
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 10, y + 30, steps=6)
    page.mouse.up()
    expect(line).not_to_have_attribute("d", d or "")
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator(LINE)).to_have_count(0)
    expect(page.locator(".ge-node.is-unmapped")).to_have_count(0)
    expect(page.locator(".ge-node--if")).to_be_visible()
    expect(page.locator(".ge-node--timer")).to_be_visible()
    assert errors == []
