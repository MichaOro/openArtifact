"""In the browser: a mapping that is broken, does not fit, or only warns is told from a valid one in the Mapping tab (static/js/editor/mapping-validity-model.js, mapping-badge.js,
mapping-details.js, canvas.js, ADR-162).

A reference whose node is gone has no line, so it is marked on the node that holds it: a badge with a sign and a number, and its references listed in the details with why they are broken and what
to do. A reference to a node that is there but to a value that is not any more (a field the answer format no longer has) draws its line another way: a dash-and-dot line that ends in a cross, with
a cross sign in its label and words in its name and details. A type that cannot be read warns and never blocks. Nothing of the flow is judged, nothing is stored, and Definition is as it was.
"""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import arrange, eventually
from tests.e2e.test_agents import _agent, _provider, agents_url, api, llm, signed_in
from tests.e2e.test_mapping_remove import ALERT, DETAILS, REDO, UNDO, _node_config, _select
from tests.e2e.test_mapping_tab import LINE, _card, _editor, _free_point, _line, _storage
from tests.e2e.test_pipeline_mapping_tab import _open, _reader
from tests.e2e.test_pipeline_mapping_tab import _writer as _declaring_writer
from tests.helpers import build_pipeline, graph_url, link, node, post

__all__ = [
    "agents_url",
    "api",
    "llm",
    "signed_in",
]  # the fixtures of the agent browser tests, used by name

BADGE = ".ge-broken"
STATUS = "[data-view-status]"
FORMAT = [
    {"name": "passed", "type": "boolean", "required": True, "description": "Did it pass?"},
    {"name": "verdict", "type": "text", "required": False},
]


def _delete_card(page: Page, name: str) -> None:
    _card(page, name).focus()
    page.keyboard.press("Delete")
    page.locator("#confirm-modal [data-confirm]").click()
    expect(_card(page, name)).to_have_count(0)


def test_a_graph_with_nothing_wrong_has_no_mark_and_the_values_a_kind_lists_are_not_doubted(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    expect(page.locator(LINE)).to_have_count(2)
    expect(page.locator(BADGE)).to_have_count(0)
    expect(page.locator(f"{LINE}.is-unfit, {LINE}.is-warning")).to_have_count(0)
    expect(page.locator(STATUS)).not_to_contain_text("attention")


def test_deleting_the_node_a_reference_names_marks_the_node_that_holds_it_and_lists_what_to_do(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    expect(_line(page, "Fetch", "Ask", ids)).to_have_count(1)
    _delete_card(page, "Fetch")
    # the line has no source any more; the node that held the references says so: a badge with a sign and the number, a name and a description
    expect(page.locator(LINE)).to_have_count(0)
    badge = _card(page, "Ask").locator(BADGE)
    expect(badge).to_have_count(1)
    expect(badge).to_have_text("2")
    expect(badge.locator("svg")).to_be_visible()  # a sign, not only a colour and a number
    expect(badge).to_have_accessible_name("Ask: 2 broken references. Press Enter to show them.")
    expect(_card(page, "Ask")).to_have_attribute("aria-description", "2 broken references")
    expect(_card(page, "Ask")).not_to_have_class(
        re.compile(r"is-unmapped")
    )  # it has something to mend: it is not "not mapped"
    expect(page.locator(STATUS)).to_have_text("2 references need attention.")
    # the details: where each sits, why it is broken and what to do
    badge.click()
    details = page.locator(DETAILS)
    expect(details).to_be_visible()
    expect(details).to_contain_text("Ask: 2 broken references")
    rows = details.locator("li")
    expect(rows).to_have_count(2)
    expect(rows.nth(0)).to_contain_text("in Ask, setting URL")
    expect(rows.nth(0)).to_contain_text("Broken")
    expect(rows.nth(0)).to_contain_text(
        "The node this reference names is not in this graph any more (deleted, or in another graph)."
    )
    expect(rows.nth(0)).to_contain_text(
        "Remove it, then map the value again from the node you mean."
    )
    expect(rows.nth(0).get_by_role("button", name="Remove")).to_have_accessible_name(
        "Remove ${node:(deleted node).output} from Ask, setting URL"
    )
    expect(badge).to_have_attribute("aria-expanded", "true")
    # a reference that is broken is taken out like any other: one setting, undone and done again
    before = _node_config(api, action, ids["Ask"])
    rows.nth(0).get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text("Removed")
    assert _node_config(api, action, ids["Ask"])["url"] == "http://example.test/"
    assert _node_config(api, action, ids["Ask"])["body"] == before["body"]
    expect(badge).to_have_text("1")
    expect(rows).to_have_count(1)
    page.locator(UNDO).click()
    expect(badge).to_have_text("2")
    assert _node_config(api, action, ids["Ask"])["url"] == before["url"]
    expect(page.locator(REDO)).to_be_enabled()
    # the keyboard: Escape closes the details and the focus is on the badge
    rows.nth(0).get_by_role("button", name="Remove").focus()
    page.keyboard.press("Escape")
    expect(details).to_be_hidden()
    expect(badge).to_be_focused()
    page.keyboard.press("Enter")
    expect(details).to_be_visible()


def test_the_badge_is_for_the_mapping_tab_only_and_nothing_is_stored(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    graph = api.get(graph_url(action)).json()
    api.delete(f"{graph_url(action)}/nodes/{ids['Fetch']}").raise_for_status()
    page.reload()
    expect(page.locator(".ge-node").first).to_be_visible()
    expect(page.locator(BADGE)).to_have_count(0)  # Definition: as it was
    page.get_by_role("tab", name="Mapping").click()
    expect(_card(page, "Ask").locator(BADGE)).to_have_count(1)
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator(BADGE)).to_have_count(0)
    expect(page.locator(DETAILS)).to_be_hidden()
    assert len(api.get(graph_url(action)).json()["nodes"]) == len(graph["nodes"]) - 1
    stored = _storage(page)
    assert not any("mapping" in key.lower() or "broken" in key.lower() for key in stored["local"])
    assert not any("mapping" in key.lower() or "broken" in key.lower() for key in stored["session"])


def _writer(api: httpx.Client, llm: Any, name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """An action: Writer (an agent with an answer format of two fields) -> Call (an HTTP request that reads both fields of Writer)."""
    _provider(api, llm)
    agent = _agent(api, answer_format=FORMAT)
    action: dict[str, Any] = api.post("/api/actions", json={"name": name}).json()
    writer = node(api, action, "agent", name="Writer", config={"agent_id": agent["id"]}, x=0, y=100)
    call = node(api, action, "http", name="Call", x=400, y=100)
    api.patch(
        f"{graph_url(action)}/nodes/{call['id']}",
        json={
            "config": {
                "url": f"http://example.test/${{node:{writer['id']}.data.verdict}}",
                "body": f"${{node:{writer['id']}.data.passed}}",
            }
        },
    ).raise_for_status()
    return action, {"Writer": writer["id"], "Call": call["id"]}


def test_an_answer_format_that_loses_a_field_turns_the_line_unfit_by_more_than_its_colour(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    page = signed_in
    action, ids = _writer(api, llm, "Unfit")
    page.goto(f"{agents_url}/actions/{action['slug']}")
    # the editor binds its tabs when it is built: a click before that does nothing
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    line = _line(page, "Writer", "Call", ids)
    expect(line).to_have_count(1)
    expect(line).not_to_have_class(
        re.compile(r"is-unfit")
    )  # the format has both fields: nothing is doubted
    expect(line).to_have_attribute(
        "aria-label",
        "Mapping from Writer to Call: verdict, passed, 2 references. Press Enter to show where they sit.",
    )
    # the node renames a field in its own format, in its window: the line follows at once
    _card(page, "Writer").dblclick(position={"x": 30, "y": 5})
    modal = page.locator("#node-modal")
    expect(modal).to_be_visible()
    modal.get_by_role("button", name="Add setting").first.click()
    page.get_by_role("menuitem", name="Answer format").first.click()
    rows = modal.locator(".sf__row")
    expect(rows).to_have_count(2)
    rows.nth(0).locator(".sf__name").fill("approved")
    rows.nth(0).locator(".sf__name").press("Enter")
    eventually(
        lambda: [
            f["name"]
            for n in api.get(graph_url(action)).json()["nodes"]
            if n["name"] == "Writer"
            for f in (n["config"].get("answer_format") or [])
        ],
        ["approved", "verdict"],
    )
    page.keyboard.press("Escape")
    expect(modal).to_be_hidden()
    # `passed` was renamed: the reference to it no longer fits; the other one is fine
    expect(line).to_have_class(re.compile(r"is-unfit"))
    expect(line).to_have_attribute(
        "aria-label",
        "Mapping from Writer to Call: verdict, passed, 2 references. Press Enter to show where they sit. 1 reference does not fit.",
    )
    # a shape and a sign, not only a colour: the line ends in a cross, its label starts with a cross, and its words are in its tooltip
    expect(line.locator(".ge-mapline__line")).to_have_attribute(
        "marker-end", re.compile(r"ge-arrow-mapping-unfit")
    )
    expect(line.locator(".ge-mapline__label text")).to_have_text(re.compile("^\u00d7 "))
    expect(line.locator("title")).to_contain_text(
        "The answer format of Writer has no field passed. Its fields: approved, verdict."
    )
    expect(page.locator(STATUS)).to_have_text("1 reference needs attention.")
    # the details say what is wrong and what to do
    point = _free_point(page, line)
    page.mouse.click(point["x"], point["y"])
    details = page.locator(DETAILS)
    expect(details).to_be_visible()
    rows = details.locator("li")
    expect(rows).to_have_count(2)
    expect(rows.nth(0)).not_to_contain_text("Does not fit")
    expect(rows.nth(1)).to_contain_text("Does not fit")
    expect(rows.nth(1)).to_contain_text(
        "The answer format of Writer has no field passed. Its fields: approved, verdict."
    )
    expect(rows.nth(1)).to_contain_text(
        "Put the field back into the answer format, or remove this reference."
    )
    # nothing was written to mark it, and Definition shows no mark
    assert (
        _node_config(api, action, ids["Call"])["body"] == f"${{node:{ids['Writer']}.data.passed}}"
    )
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator(LINE)).to_have_count(0)
    # the field is put back: the line is valid again
    page.get_by_role("tab", name="Mapping").click()
    expect(line).to_have_class(re.compile(r"is-unfit"))
    _card(page, "Writer").dblclick(position={"x": 30, "y": 5})
    expect(modal).to_be_visible()
    modal.locator(".sf__row").nth(0).locator(".sf__name").fill("passed")
    modal.locator(".sf__row").nth(0).locator(".sf__name").press("Enter")
    eventually(
        lambda: [
            f["name"]
            for n in api.get(graph_url(action)).json()["nodes"]
            if n["name"] == "Writer"
            for f in (n["config"].get("answer_format") or [])
        ],
        ["passed", "verdict"],
    )
    page.keyboard.press("Escape")
    expect(line).not_to_have_class(re.compile(r"is-unfit"))
    expect(page.locator(STATUS)).to_have_text("")


def test_a_type_that_cannot_be_read_warns_and_never_blocks(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    page = signed_in
    action, ids = _writer(api, llm, "Warns")
    output = next(n for n in api.get(graph_url(action)).json()["nodes"] if n["kind"] == "output")
    ids["Output"] = output["id"]
    api.patch(
        f"{graph_url(action)}/nodes/{output['id']}",
        json={
            "config": {
                "outputs": [
                    {
                        "name": "count",
                        "type": "number",
                        "required": False,
                        "description": "",
                        "value": f"${{node:{ids['Writer']}.data.passed}}",
                    }
                ]
            }
        },
    ).raise_for_status()
    page.goto(f"{agents_url}/actions/{action['slug']}")
    # the editor binds its tabs when it is built: a click before that does nothing
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    line = _line(page, "Writer", "Output", ids)
    expect(line).to_have_class(re.compile(r"is-warning"))
    expect(line).not_to_have_class(re.compile(r"is-unfit"))
    expect(line.locator(".ge-mapline__label text")).to_have_text(re.compile(r"^! "))
    expect(line.locator(".ge-mapline__line")).not_to_have_attribute(
        "marker-end", re.compile(r"unfit")
    )
    expect(line).to_have_attribute(
        "aria-label", re.compile(r"1 reference needs a look at its type\.$")
    )
    _select(page, ids, "Writer", "Output")
    row = page.locator(f"{DETAILS} li").first
    expect(row).to_contain_text("Check the type")
    expect(row).to_contain_text(
        "The value has the type true or false, the field takes the type number. The value may be refused when the graph ends. The mapping is kept."
    )
    # it blocks nothing: the reference can still be taken out and put back, and the node still opens
    row.get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text("Removed")
    assert not _node_config(api, action, ids["Output"])["outputs"][0].get(
        "value"
    )  # the server keeps no empty value
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone")
    assert (
        _node_config(api, action, ids["Output"])["outputs"][0]["value"]
        == f"${{node:{ids['Writer']}.data.passed}}"
    )
    expect(line).to_have_class(re.compile(r"is-warning"))


CHECK = "**/check?scope=references"


def _name_nobody(api: httpx.Client, action: dict[str, Any], ids: dict[str, str]) -> None:
    """Ask also reads ``${(Nobody).output}``: a name that no node of this action has."""
    config = _node_config(api, action, ids["Ask"])
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Ask']}",
        json={"config": {"body": f"{config['body']} ${{(Nobody).output}}"}},
    ).raise_for_status()


def test_a_name_that_no_node_of_any_action_has_is_marked_by_the_servers_verdict(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    other = api.post("/api/actions", json={"name": "Somewhere else"}).json()
    node(api, other, "http", name="Elsewhere")
    action, ids = _editor(page, agents_url, api)
    config = _node_config(api, action, ids["Ask"])
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Ask']}",
        json={"config": {"body": f"{config['body']} ${{(Nobody).output}} ${{(Elsewhere).output}}"}},
    ).raise_for_status()
    page.reload()
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    # the editor cannot tell a name of another action from a name that is nowhere: the check can, and says so for the one that is nowhere only
    badge = _card(page, "Ask").locator(BADGE)
    expect(badge).to_have_text("1")
    expect(page.locator(STATUS)).to_have_text("1 reference needs attention.")
    badge.click()
    row = page.locator(DETAILS).locator("li")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("${(Nobody).output}")
    expect(row).to_contain_text("in Ask, setting Body")
    expect(row).to_contain_text("No node is called Nobody, in this graph or in another one.")
    # the name that belongs to another action is a question of the flow: it is not marked
    expect(row).not_to_contain_text("Elsewhere")
    # nothing is written to mark it, and Definition shows no mark
    assert "${(Nobody).output}" in _node_config(api, action, ids["Ask"])["body"]
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator(BADGE)).to_have_count(0)


def test_an_answer_of_the_check_that_is_old_marks_nothing_that_was_fixed(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    _name_nobody(api, action, ids)
    held: list[Any] = []
    answered = {"first": False}

    def hold(route: Any) -> None:
        if not answered["first"]:
            answered["first"] = True
            route.continue_()
        else:
            held.append(route)  # the next question is not answered until the test says so

    page.route(CHECK, hold)
    page.reload()
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    expect(_card(page, "Ask").locator(BADGE)).to_have_text("1")  # the check said it
    # the user names a node "Nobody": the reference is valid now; the check is asked again, and the answer is not there yet
    page.get_by_role("tab", name="Definition").click()
    fetch = _card(page, "Fetch")
    fetch.locator(".ge-node__name").dblclick()
    page.locator(".ge-inspector h2").click()
    name = page.locator(".ge-inspector input").first
    name.fill("Nobody")
    name.press("Enter")
    expect(page.locator(".ge-node__name", has_text="Nobody")).to_have_count(1)
    page.keyboard.press("Escape")
    page.get_by_role("tab", name="Mapping").click()
    eventually(lambda: len(held) >= 1, True, page=page)  # asked, not answered
    expect(page.locator(BADGE)).to_have_count(
        0
    )  # what the check said before is not used for the graph as it is now
    expect(page.locator(STATUS)).not_to_contain_text("attention")
    for route in held:
        route.continue_()  # the answer comes: it says nothing is wrong
    page.unroute(CHECK)
    expect(page.locator(BADGE)).to_have_count(0)


# ── the references of a pipeline to the result of an action (ADR-169) ──


def _flow(api: httpx.Client) -> tuple[dict[str, Any], dict[str, str], dict[str, Any]]:
    """Trigger -> Stage 1 [Write] -> Stage 2 [Read] -> Stage 3 [Plain] -> Stage 4 [Answer] -> Complete. Write declares the output ``greeting``; Plain declares nothing at all; Read and Answer
    declare the input ``who``. Read takes ``who`` from ``${node:Write.data.nothing}`` (an output that Write does not declare) and Answer from ``${node:Plain.data.x}``, typed by hand.
    Returns the pipeline, the ids of the placed nodes by the name of their definition and the definition of Plain."""
    writer, reader, answerer = (
        _declaring_writer(api, "Write"),
        _reader(api, "Read"),
        _reader(api, "Answer"),
    )
    plain = post(api, "/api/actions", name="Plain")
    pipeline = build_pipeline(api, stages=4, name="Verdicts")
    (_, write), (_, read), (_, silent), (_, answer) = pipeline["stages"]
    ids = {"Write": write["id"], "Read": read["id"], "Plain": silent["id"], "Answer": answer["id"]}
    for placed, definition in (
        (write, writer),
        (read, reader),
        (silent, plain),
        (answer, answerer),
    ):
        link(api, pipeline, placed, definition)
    base = graph_url(pipeline)
    for name, text in (
        ("Read", f"${{node:{ids['Write']}.data.nothing}}"),
        ("Answer", f"${{node:{ids['Plain']}.data.x}}"),
    ):
        api.patch(
            f"{base}/nodes/{ids[name]}", json={"config": {"input_values": {"who": text}}}
        ).raise_for_status()
    arrange(api, pipeline)
    return pipeline, ids, plain


def test_a_line_to_an_output_the_action_does_not_declare_does_not_fit_before_and_after_the_check_answers(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    pipeline, ids, _ = _flow(api)
    page.route(CHECK, lambda route: route.abort())  # no answer: the tab judges by itself
    _open(page, agents_url, pipeline)
    page.get_by_role("tab", name="Mapping").click()
    line = _line(page, "Write", "Read", ids)
    expect(line).to_have_class(re.compile(r"is-unfit"))
    expect(line.locator("title")).to_contain_text(
        "Write declares no output nothing. Its outputs: greeting."
    )
    point = _free_point(page, line)
    page.mouse.click(point["x"], point["y"])
    row = page.locator(DETAILS).locator("li")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("Does not fit")
    expect(row).to_contain_text("Write declares no output nothing. Its outputs: greeting.")
    expect(row).to_contain_text(
        "Declare the output on the Output node of the action, choose a value it declares, or remove this reference."
    )
    page.unroute(CHECK)
    page.reload()  # the check answers now, with the same word
    expect(page.locator(".ge-node--stage").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    expect(line).to_have_class(re.compile(r"is-unfit"))
    expect(line.locator("title")).to_contain_text(
        "Write declares no output nothing. Its outputs: greeting."
    )
    # nothing was written to mark it
    assert _node_config(api, pipeline, ids["Read"])["input_values"] == {
        "who": f"${{node:{ids['Write']}.data.nothing}}"
    }


def test_a_reference_typed_by_hand_to_an_action_with_no_contract_says_what_the_check_says(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    pipeline, ids, _ = _flow(api)
    held: list[Any] = []
    page.route(CHECK, lambda route: held.append(route))  # the check is asked and not answered yet
    _open(page, agents_url, pipeline)
    page.get_by_role("tab", name="Mapping").click()
    line = _line(page, "Plain", "Answer", ids)
    expect(line).to_have_class(re.compile(r"is-unfit"))
    expect(line.locator("title")).to_contain_text(
        "Plain declares no outputs, so it has no value x to read."
    )
    eventually(lambda: len(held) >= 1, True, page=page)
    for route in held:
        route.continue_()  # the answer comes: placement_no_contract
    page.unroute(CHECK)
    expect(line.locator("title")).to_contain_text(
        "Plain declares no inputs and no outputs, so it leaves no result to read."
    )
    point = _free_point(page, line)
    page.mouse.click(point["x"], point["y"])
    row = page.locator(DETAILS).locator("li")
    expect(row).to_contain_text("Does not fit")
    expect(row).to_contain_text(
        "Declare the outputs on the Output node of the action, or remove this reference."
    )
    assert _node_config(api, pipeline, ids["Answer"])["input_values"] == {
        "who": f"${{node:{ids['Plain']}.data.x}}"
    }


def test_an_action_node_that_declares_no_outputs_says_where_to_declare_them_and_opens_the_action(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    pipeline, ids, plain = _flow(api)
    _open(page, agents_url, pipeline)
    page.get_by_role("tab", name="Mapping").click()
    expect(page.locator(".ge-node--stage").first).to_be_visible()
    eventually(
        lambda: page.locator(f'{LINE}[data-mapping-from="{ids["Plain"]}"]').count(), 1, page=page
    )
    _card(page, "Plain").focus()
    page.keyboard.press("m")
    alert = page.locator(ALERT)
    expect(alert).to_contain_text(
        "Plain declares no outputs, so it leaves no value to map. Declare them on the Output node of the action."
    )
    expect(page.locator("[data-mapping-picker]")).not_to_be_visible()
    alert.get_by_role("button", name="Open the action").click()
    expect(page).to_have_url(re.compile(rf"/actions/{plain['slug']}\?"))
    # a node that declares outputs still opens the picker, and a node that is no placement says what it said before
    page.go_back()
    expect(page.locator(".ge-node--stage").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    _card(page, "Trigger").focus()
    page.keyboard.press("m")
    expect(alert).to_contain_text("Trigger leaves no value to map.")
    expect(alert.get_by_role("button", name="Open the action")).to_be_hidden()
