"""In the browser: a mapping goes into a part of a setting, and an Output field is made by it (static/js/editor/mapping-targets-model.js, mapping-text-model.js, mapping-picker.js, ADR-161).

The places of a node are not only whole texts: the inputs of an agent and the fields of Edit Fields are rows of ``name = value``, an If node has two values for each condition, an
Artifact node a value for each change, a Code node takes files on lines, an Output a value for each field and a new field. A drag from a node to one of these opens the same picker, and
nothing is written before Map; then one request holds the one setting, the reference is put where the server's own split of the row finds the place, and the change can be undone.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.test_agent_node_mapping import _action
from tests.e2e.test_agents import _agent, _provider, agents_url, api, llm, signed_in
from tests.e2e.test_mapping_create import (
    ALERT,
    LINE,
    PICKER,
    UNDO,
    _config,
    _drag,
    _patches,
    _place,
    _value,
)
from tests.e2e.test_mapping_tab import _card, _line
from tests.helpers import connect, graph_url, kind_of, node

__all__ = [
    "agents_url",
    "api",
    "llm",
    "signed_in",
]  # the fixtures of the agent browser tests, used by name

MAP = {"name": "Map", "exact": True}


def _open(
    page: Page,
    agents_url: str,
    api: httpx.Client,
    kind: str,
    config: dict[str, Any] | None = None,
    extra: tuple[str, str, dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Trigger -> "Get comments" -> "Fetch" -> "Ask" (a node of ``kind`` with ``config``) -> Output, in a row, the Mapping tab shown. ``extra`` adds one more node
    ``(kind, name, config)`` between Fetch and Ask. Returns the action and the ids by name."""
    action = _action(api, kind, **(config or {}))
    nodes = api.get(graph_url(action)).json()["nodes"]
    if extra:
        added = node(api, action, extra[0], name=extra[1], config=extra[2])
        nodes.append(added)
    ids = {n["name"]: n["id"] for n in nodes}
    for index, each in enumerate(nodes):
        api.patch(
            f"{graph_url(action)}/nodes/{each['id']}", json={"x": 40 + (index % 6) * 300, "y": 120}
        ).raise_for_status()
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    return action, ids


def _ref(ids: dict[str, str], name: str, path: str) -> str:
    return f"${{node:{ids[name]}.{path}}}"


def _result(page: Page) -> Locator:
    return page.locator(f"{PICKER} .mp__result-text")


def _map(page: Page) -> None:
    page.locator(PICKER).get_by_role("button", **MAP).click()  # type: ignore[arg-type]
    expect(page.locator(PICKER)).to_be_hidden()


def _stored(page: Page, api: httpx.Client, action: dict[str, Any], node_id: str, key: str) -> Any:
    """What the node stores under `key` once the change that was asked for (an Undo is a request of its own) has been saved: two readings in a row that agree."""
    last: Any = object()
    for _ in range(40):
        now = _config(api, action, node_id).get(key)
        if now == last:
            return now
        last = now
        page.wait_for_timeout(150)
    return last


def _agent_with_inputs(api: httpx.Client, llm: Any) -> dict[str, Any]:
    _provider(api, llm)
    return _agent(
        api,
        user_prompt="Comments: ${input.comments} Tone: ${input.tone} Card: ${input.card}",
        inputs=[
            {"name": "comments", "type": "string", "required": False, "description": "The thread"},
            {"name": "tone", "type": "string", "required": False},
            {"name": "card", "source": "artifact", "part": "body"},
        ],
    )


def test_the_inputs_an_agent_declares_are_the_places_of_an_agent_node_one_row_each_and_a_value_goes_into_its_row(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    page = signed_in
    agent = _agent_with_inputs(api, llm)
    action, ids = _open(
        page, agents_url, api, "agent", {"agent_id": agent["id"], "inputs": "tone = formal"}
    )
    patches = _patches(page)
    _drag(page, "Fetch", "Ask")
    picker = page.locator(PICKER)
    # a place for each input the node maps, in the words of the agent; the one the artifact fixes is none
    for name, state in (("comments", "empty"), ("tone", "has text")):
        expect(_place(page, name)).to_be_visible()
        expect(_place(page, name)).to_contain_text("Inputs")
        expect(_place(page, name)).to_contain_text(state)
    expect(_place(page, "comments")).to_contain_text("The thread")
    expect(picker.locator('[role="option"][aria-label^="card"]')).to_have_count(0)
    _value(page, "output").click()
    _place(page, "comments").click()
    expect(picker.locator(".mp__result")).to_contain_text(
        "Result in Ask, setting Inputs: comments:"
    )
    expect(_result(page)).to_have_text("comments = ${node:Fetch.output}")
    page.wait_for_timeout(300)
    assert patches == []  # nothing is written before Map
    _map(page)
    # one request holds the one setting; the row is written where the server's split finds it, the other row is not touched
    assert len(patches) == 1
    wanted = f"tone = formal\ncomments = {_ref(ids, 'Fetch', 'output')}"
    assert json.loads(patches[0].post_data or "{}") == {"config": {"inputs": wanted}}
    assert _config(api, action, ids["Ask"])["inputs"] == wanted
    expect(_line(page, "Fetch", "Ask", ids)).to_have_count(1)
    expect(page.locator(ALERT)).to_contain_text(
        "Mapped ${node:Fetch.output} into Ask, setting Inputs: comments."
    )
    # a second value goes to the end of the same row, and the row that was there stays
    _drag(page, "Get comments", "Ask")
    _value(page, "output").click()
    _place(page, "comments").click()
    expect(_result(page)).to_have_text("comments = ${node:Fetch.output}${node:Get comments.output}")
    expect(picker).to_contain_text("added at the end")
    _map(page)
    again = _config(api, action, ids["Ask"])["inputs"]
    assert again == f"{wanted}{_ref(ids, 'Get comments', 'output')}"
    # Undo takes the last one back, and then the first: the setting is what it was
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone: Mapped ${node:Get comments.output}")
    assert _stored(page, api, action, ids["Ask"], "inputs") == wanted
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone: Mapped ${node:Fetch.output}")
    assert _stored(page, api, action, ids["Ask"], "inputs") == "tone = formal"
    expect(page.locator(LINE)).to_have_count(0)


def test_an_edit_fields_node_takes_a_value_into_a_row_or_into_a_new_one_with_the_name_the_user_gives(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _open(
        page,
        agents_url,
        api,
        "set",
        {"mode": "mapping", "fields": "priority: string = high\nfetch_output = 1"},
    )
    _drag(page, "Fetch", "Ask")
    picker = page.locator(PICKER)
    expect(_place(page, "priority")).to_contain_text("has text")
    expect(_place(page, "+ New field")).to_be_visible()
    _value(page, "output").click()
    _place(page, "+ New field").click()
    # the name is suggested from the node and the value (numbered, as the name is taken), and is the user's to change
    name = picker.get_by_label("Name of the new field")
    expect(name).to_have_value("fetch_output_2")
    expect(_result(page)).to_have_text("fetch_output_2 = ${node:Fetch.output}")
    name.fill("Agent.output")
    expect(name).to_have_attribute("aria-invalid", "true")
    expect(picker).to_contain_text("A name is lowercase letters, digits and _")
    expect(picker.get_by_role("button", **MAP)).to_be_disabled()  # type: ignore[arg-type]
    name.fill("priority")
    expect(picker).to_contain_text("A field with this name is there already")
    expect(picker.get_by_role("button", **MAP)).to_be_disabled()  # type: ignore[arg-type]
    name.fill("answer")
    expect(_result(page)).to_have_text("answer = ${node:Fetch.output}")
    expect(picker.get_by_role("button", **MAP)).to_be_enabled()  # type: ignore[arg-type]
    _map(page)
    fields = _config(api, action, ids["Ask"])["fields"]
    assert (
        fields
        == f"priority: string = high\nfetch_output = 1\nanswer = {_ref(ids, 'Fetch', 'output')}"
    )
    # a row that has a value takes the reference at the end of that value; its type stays
    _drag(page, "Get comments", "Ask")
    _value(page, "output").click()
    _place(page, "priority").click()
    _map(page)
    assert _config(api, action, ids["Ask"])["fields"].splitlines()[0] == (
        f"priority: string = high{_ref(ids, 'Get comments', 'output')}"
    )


def test_edit_fields_in_json_mode_is_not_a_target_and_the_drop_says_why(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, _ = _open(page, agents_url, api, "set", {"mode": "json", "json": '{"a": 1}'})
    patches = _patches(page)
    graph = api.get(graph_url(action)).json()
    _drag(page, "Fetch", "Ask")
    expect(page.locator(ALERT)).to_contain_text(
        "The only text of Ask that takes references is code."
    )
    expect(page.locator(PICKER)).to_be_hidden()
    page.wait_for_timeout(300)
    assert patches == []
    assert api.get(graph_url(action)).json() == graph


def test_an_if_node_takes_a_value_into_the_left_or_the_right_of_a_condition_and_not_where_nothing_is_compared(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    tree = {
        "type": "group",
        "mode": "all",
        "items": [
            {
                "type": "condition",
                "value_type": "string",
                "operator": "equals",
                "left": "",
                "right": "ok",
            },
            {
                "type": "condition",
                "value_type": "string",
                "operator": "is empty",
                "left": "",
                "right": "",
            },
        ],
    }
    action, ids = _open(page, agents_url, api, "if", {"conditions": tree})
    patches = _patches(page)
    _drag(page, "Fetch", "Ask")
    picker = page.locator(PICKER)
    for label in (
        "Condition 1: left value",
        "Condition 1: right value",
        "Condition 2: left value",
        "Condition 2: right value",
    ):
        expect(_place(page, label)).to_be_visible()
        expect(_place(page, label)).to_contain_text("Conditions")
    # an operator that compares nothing on the right has no value to map into, and says so
    unary = _place(page, "Condition 2: right value")
    expect(unary).to_have_attribute("aria-disabled", "true")
    expect(unary).to_contain_text("This operator compares nothing on the right")
    _value(page, "output").click()
    unary.click(force=True)  # a place that is not available is reached and read, never chosen
    expect(picker.get_by_role("button", **MAP)).to_be_disabled()  # type: ignore[arg-type]
    _place(page, "Condition 1: right value").click()
    expect(_result(page)).to_have_text("ok${node:Fetch.output}")
    _place(page, "Condition 1: left value").click()
    expect(_result(page)).to_have_text("${node:Fetch.output}")
    assert patches == []
    _map(page)
    assert len(patches) == 1
    stored = _config(api, action, ids["Ask"])["conditions"]
    assert stored["items"][0]["left"] == _ref(ids, "Fetch", "output")
    assert stored["items"][0]["right"] == "ok"
    assert stored["items"][1] == tree["items"][1]
    expect(_line(page, "Fetch", "Ask", ids)).to_have_count(1)
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text(
        "Undone"
    )  # the history awaits its writes and says so once they are answered
    assert _stored(page, api, action, ids["Ask"], "conditions")["items"][0]["left"] == ""


def test_an_artifact_node_takes_a_value_into_the_value_of_a_change_and_not_into_a_change_that_has_none(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    changes = [
        {"change": "state", "value": ""},
        {"change": "field", "field": "priority", "value": "high"},
        {"change": "archive"},
    ]
    action, ids = _open(
        page, agents_url, api, "artifact", {"operation": "Update artifact", "changes": changes}
    )
    _drag(page, "Fetch", "Ask")
    picker = page.locator(PICKER)
    expect(_place(page, "1. Set state")).to_contain_text("empty")
    expect(_place(page, "2. Set field: priority")).to_contain_text("has text")
    expect(picker.locator('[role="option"][aria-label^="3."]')).to_have_count(
        0
    )  # Archive has no value
    _value(page, "output").click()
    _place(page, "2. Set field: priority").click()
    expect(_result(page)).to_have_text("high${node:Fetch.output}")
    _map(page)
    stored = _config(api, action, ids["Ask"])["changes"]
    assert stored[1] == {
        "change": "field",
        "field": "priority",
        "value": f"high{_ref(ids, 'Fetch', 'output')}",
    }
    assert stored[0]["value"] == "" and stored[2]["change"] == "archive"
    expect(_line(page, "Fetch", "Ask", ids)).to_have_count(1)
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text(
        "Undone"
    )  # the history awaits its writes and says so once they are answered
    assert _stored(page, api, action, ids["Ask"], "changes")[1]["value"] == "high"


def test_a_code_node_takes_a_file_on_a_new_line_and_nothing_else(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    # Edit Fields leaves its values as files when they are too big: it is a node that leaves files by its kind
    action, ids = _open(
        page,
        agents_url,
        api,
        "script",
        {"code": "print(1)"},
        extra=("set", "Shape", {"mode": "mapping", "fields": "a = 1"}),
    )
    patches = _patches(page)
    _drag(page, "Shape", "Ask")
    picker = page.locator(PICKER)
    expect(_place(page, "+ Add a file")).to_contain_text("Input files")
    _value(page, "output").click()
    _place(page, "+ Add a file").click()
    # a text is no file: the place says so before anything is written, and Map stays off
    expect(_place(page, "+ Add a file")).to_have_class(re.compile(r"is-unfit"))
    expect(picker).to_contain_text("This place takes a file only")
    expect(picker.get_by_role("button", **MAP)).to_be_disabled()  # type: ignore[arg-type]
    _value(page, "file:").click()
    _value(page, "json.json").click()
    expect(_result(page)).to_have_text("${node:Shape.file:json.json}")
    expect(picker).to_contain_text("A new line is added at the end")
    expect(_place(page, "+ Add a file")).not_to_have_class(re.compile(r"is-unfit"))
    assert patches == []
    _map(page)
    file = f"${{node:{ids['Shape']}.file:json.json}}"
    assert _config(api, action, ids["Ask"])["input_files"] == file
    # a second file is a second line; the one that was there stays
    _drag(page, "Shape", "Ask")
    _value(page, "file:").click()
    _value(page, "text.md").click()
    _place(page, "+ Add a file").click()
    _map(page)
    assert (
        _config(api, action, ids["Ask"])["input_files"]
        == f"{file}\n${{node:{ids['Shape']}.file:text.md}}"
    )
    # the server refuses the same file twice: the picker shows why and keeps the choice, nothing is lost
    _drag(page, "Shape", "Ask")
    _value(page, "file:").click()
    _value(page, "text.md").click()
    _place(page, "+ Add a file").click()
    picker.get_by_role("button", **MAP).click()  # type: ignore[arg-type]
    expect(picker.get_by_role("alert")).to_contain_text("The change was not saved")
    expect(picker).to_be_visible()
    expect(_value(page, "text.md")).to_have_attribute("aria-selected", "true")
    page.keyboard.press("Escape")
    assert _config(api, action, ids["Ask"])["input_files"].count("\n") == 1


def test_an_output_takes_a_value_into_the_value_of_a_field_it_has(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _open(page, agents_url, api, "http")
    output = kind_of(api, action, "output")
    outputs = [
        {"name": "review", "type": "text", "required": False, "description": "", "value": ""},
        {
            "name": "score",
            "type": "number",
            "required": False,
            "description": "How good",
            "value": "1",
        },
    ]
    api.patch(
        f"{graph_url(action)}/nodes/{output['id']}", json={"config": {"outputs": outputs}}
    ).raise_for_status()
    page.reload()
    # the editor binds its tabs when it is built: a click before that does nothing
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    expect(_card(page, "Output")).to_be_visible()
    _drag(page, "Fetch", "Output")
    expect(_place(page, "review")).to_contain_text("Outputs")
    expect(_place(page, "score")).to_contain_text("How good")
    expect(_place(page, "+ New output field")).to_be_visible()
    _value(page, "exit_code").click()
    _place(page, "score").click()
    expect(_result(page)).to_have_text("1${node:Fetch.exit_code}")
    _map(page)
    stored = _config(api, action, output["id"])["outputs"]
    assert [f["name"] for f in stored] == ["review", "score"]
    assert stored[1]["value"] == f"1{_ref(ids, 'Fetch', 'exit_code')}"
    assert stored[0] == {
        "name": "review",
        "type": "text",
        "required": False,
        "description": "",
    }  # the server leaves an empty value out
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text(
        "Undone"
    )  # the history awaits its writes and says so once they are answered
    assert _stored(page, api, action, output["id"], "outputs")[1]["value"] == "1"
    # the first mapping into a field that has no value yet
    _drag(page, "Fetch", "Output")
    _value(page, "output").click()
    _place(page, "review").click()
    expect(_result(page)).to_have_text("${node:Fetch.output}")
    _map(page)
    assert _config(api, action, output["id"])["outputs"][0]["value"] == _ref(ids, "Fetch", "output")


def test_a_new_output_field_is_made_with_a_name_from_the_node_and_the_value_in_one_change_that_one_undo_takes_back(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _open(page, agents_url, api, "http")
    output = kind_of(api, action, "output")
    assert _config(api, action, output["id"]).get("outputs", []) == []  # an Output with no field
    patches = _patches(page)
    edges = api.get(graph_url(action)).json()["edges"]
    # the Output is a target although it has no field: the new field is the place
    _drag(page, "Fetch", "Output")
    picker = page.locator(PICKER)
    expect(picker.locator('[role="option"]')).to_have_count(1)
    expect(_place(page, "+ New output field")).to_contain_text("Outputs")
    _value(page, "data").click()  # a branch is no value
    _value(page, "output").click()
    _place(page, "+ New output field").click()
    name = picker.get_by_label("Name of the new field")
    expect(name).to_have_value("fetch_output")
    expect(_result(page)).to_have_text("fetch_output = ${node:Fetch.output}")
    # the preview says that the contract of the action changes
    expect(picker.locator(".mp__result-head")).to_have_text("New output field in Output:")
    expect(picker.locator(".mp__result-note")).to_contain_text("changes what this graph hands back")
    name.fill("answer")
    page.wait_for_timeout(300)
    assert patches == []
    _map(page)
    assert len(patches) == 1
    sent = json.loads(patches[0].post_data or "{}")["config"]
    assert list(sent) == ["outputs"] and len(sent["outputs"]) == 1
    expected = {
        "name": "answer",
        "type": "text",
        "required": False,
        "description": "Fetch.output",
        "value": _ref(ids, "Fetch", "output"),
    }
    assert _config(api, action, output["id"])["outputs"] == [expected]
    assert api.get(graph_url(action)).json()["edges"] == edges  # no connection of the flow
    expect(page.locator(ALERT)).to_contain_text(
        "Mapped ${node:Fetch.output} into Output as the new output field answer."
    )
    expect(_line(page, "Fetch", "Output", ids)).to_have_count(1)
    # one entry of the history: one Undo takes the field away again, one Redo makes it again; each is a request, and its
    # notice comes once it is saved: the server is read after it
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone")
    assert _stored(page, api, action, output["id"], "outputs") in (None, [])
    expect(_line(page, "Fetch", "Output", ids)).to_have_count(0)
    page.locator("[data-mapping-redo]").click()
    expect(page.locator(ALERT)).to_contain_text("Done again")
    assert _stored(page, api, action, output["id"], "outputs") == [expected]
    # the second mapping of the same value gets the next name; a number keeps its type
    _drag(page, "Fetch", "Output")
    _value(page, "exit_code").click()
    _place(page, "+ New output field").click()
    expect(picker.get_by_label("Name of the new field")).to_have_value("fetch_exit_code")
    _map(page)
    again = _config(api, action, output["id"])["outputs"]
    assert [(f["name"], f["type"]) for f in again] == [
        ("answer", "text"),
        ("fetch_exit_code", "number"),
    ]
    _drag(page, "Fetch", "Output")
    _value(page, "output").click()
    _place(page, "+ New output field").click()
    expect(picker.get_by_label("Name of the new field")).to_have_value("fetch_output")
    page.keyboard.press("Escape")


def test_a_new_output_field_is_part_of_the_contract_a_second_graph_reads_when_the_action_runs_its_draft_and_after_publishing_otherwise(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    # an action that was never published runs its draft: what another graph reads of it is the draft
    action = api.post("/api/actions", json={"name": "Hands back"}).json()
    shape = node(api, action, "set", name="Shape", config={"mode": "mapping", "fields": "a = 1"})
    trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for edge in api.get(graph_url(action)).json()["edges"]:
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    connect(api, action, trigger, "out", shape, "in")
    connect(api, action, shape, "pass", output, "pass")
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()

    def contract() -> dict[str, Any]:
        found: dict[str, Any] = api.get(f"{graph_url(action)}/contract").json()
        return found

    assert contract()["outputs"] == []
    _drag(page, "Shape", "Output")
    _value(page, "output").click()
    _place(page, "+ New output field").click()
    _map(page)
    after = contract()
    assert [o["name"] for o in after["outputs"]] == ["shape_output"]
    assert after["outputs"][0]["description"] == "Shape.output"
    assert after["running"] == "draft"
    # once published, the contract that runs is the published one: the next field waits for the next publication
    api.post(f"{graph_url(action)}/publish", json={"acknowledge": True}).raise_for_status()
    assert [o["name"] for o in contract()["outputs"]] == ["shape_output"]
    page.wait_for_timeout(
        2500
    )  # the editor takes the publication as a change from outside and loads it again
    _drag(page, "Shape", "Output")
    _value(page, "exit_code").click()
    _place(page, "+ New output field").click()
    expect(page.locator(PICKER).locator(".mp__result-note")).to_contain_text(
        "once the graph is published"
    )  # one text for an action and a pipeline (ADR-169, step 1)
    _map(page)
    waiting = contract()
    assert [o["name"] for o in waiting["outputs"]] == ["shape_output"]
    assert waiting["draft_changed"] is True
    api.post(f"{graph_url(action)}/publish", json={"acknowledge": True}).raise_for_status()
    assert [o["name"] for o in contract()["outputs"]] == ["shape_output", "shape_exit_code"]


def test_an_output_with_the_most_fields_offers_no_new_one_and_a_name_that_is_long_is_cut(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _open(page, agents_url, api, "http")
    output = kind_of(api, action, "output")
    full = [
        {"name": f"f{n}", "type": "text", "required": False, "description": "", "value": ""}
        for n in range(30)
    ]
    api.patch(
        f"{graph_url(action)}/nodes/{output['id']}", json={"config": {"outputs": full}}
    ).raise_for_status()
    page.reload()
    # the editor binds its tabs when it is built: a click before that does nothing
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    _drag(page, "Fetch", "Output")
    picker = page.locator(PICKER)
    new = _place(page, "+ New output field")
    expect(new).to_have_attribute("aria-disabled", "true")
    expect(new).to_contain_text("has the most fields it can have (30)")
    _value(page, "output").click()
    new.click(force=True)  # not available: it stays unchosen
    expect(picker.get_by_role("button", **MAP)).to_be_disabled()  # type: ignore[arg-type]
    _place(page, "f3").click()  # the fields it has stay places
    expect(picker.get_by_role("button", **MAP)).to_be_enabled()  # type: ignore[arg-type]
    page.keyboard.press("Escape")
    # a node with a long name: the name of the field is cut to 32 characters and keeps what is mapped
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Fetch']}",
        json={"name": "A very long name of a node in a real graph"},
    ).raise_for_status()
    api.patch(
        f"{graph_url(action)}/nodes/{output['id']}", json={"config": {"outputs": []}}
    ).raise_for_status()
    page.reload()
    # the editor binds its tabs when it is built: a click before that does nothing
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    _drag(page, "A very long name of a node in a real graph", "Output")
    _value(page, "output").click()
    _place(page, "+ New output field").click()
    expect(picker.get_by_label("Name of the new field")).to_have_value(
        "a_very_long_name_of_a_nod_output"
    )
    _map(page)
    assert (
        _config(api, action, output["id"])["outputs"][0]["name"]
        == "a_very_long_name_of_a_nod_output"
    )
    assert _config(api, action, output["id"])["outputs"][0]["description"] == (
        "A very long name of a node in a real graph.output"
    )
