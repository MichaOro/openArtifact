"""How the result of an earlier node reaches an agent node, clicked through like the owner did (2026-11-29, ADR-114): an action with a Trigger
input, an Artifact node that reads the comments ("Get comments"), an HTTP node and then the Agent node. The results of nodes are offered
wherever the manifest takes references (the Inputs of an agent node, a Set or an HTTP node); an agent's prompt takes only the artifact and
the agent's own inputs, so a result enters through the input mapping and is used there as ``${input.NAME}``."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.edit_fields_rows import rows
from tests.e2e.helpers import add_setting
from tests.e2e.test_agents import _agent, _provider, agents_url, api, llm, signed_in
from tests.helpers import connect, graph_url, kind_of, node

__all__ = [
    "agents_url",
    "api",
    "llm",
    "signed_in",
]  # the fixtures of the agent browser tests, used by name

MENU = ".popover--suggest"
DIALOG = "#node-modal"
WINDOW = "#node-window"  # what an Edit Fields node opens, with its own registers


def _heads(page: Page, field: Locator, text: str) -> list[str]:
    """What the list offers after `text` was typed into `field` (the first line of each option; [] when no list is drawn)."""
    field.fill(text)
    try:
        expect(page.locator(MENU)).to_be_visible(timeout=1500)
    except AssertionError:
        return []
    return [o.split("\n")[0] for o in page.locator(MENU).locator("[role=option]").all_inner_texts()]


def _action(api: httpx.Client, kind: str = "agent", **config: Any) -> dict[str, Any]:
    """Trigger (input `who`) -> Artifact "Get comments" -> HTTP "Fetch" -> the node under test "Ask" (an Agent node unless `kind` says
    otherwise) -> Output."""
    action = api.post("/api/actions", json={"name": "Map"}).json()
    trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    api.patch(
        f"{graph_url(action)}/nodes/{trigger['id']}",
        json={"config": {"inputs": [{"name": "who", "type": "text", "required": False}]}},
    ).raise_for_status()
    for edge in api.get(graph_url(action)).json()["edges"]:
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    get = node(api, action, "artifact", name="Get comments", config={"operation": "Get comments"})
    fetch = node(api, action, "http", name="Fetch", config={"url": "http://example.test/a"})
    ask = node(api, action, kind, name="Ask", config=config)
    connect(api, action, trigger, "out", get, "in")
    connect(api, action, get, "pass", fetch, "in")
    connect(api, action, fetch, "pass", ask, "in")
    connect(api, action, ask, "pass", output, "pass")
    return dict(action)


def _open_ask(page: Page, agents_url: str, action: dict[str, Any], window: str = DIALOG) -> Locator:
    page.goto(f"{agents_url}/actions/{action['slug']}")
    page.locator('.ge-node[aria-label$=": Ask"]').dblclick(position={"x": 30, "y": 5})
    dialog = page.locator(window)
    expect(dialog).to_be_visible()
    return dialog


def _free_agent(api: httpx.Client) -> dict[str, Any]:
    """An agent with one input a node maps (not taken from the artifact)."""
    return _agent(
        api,
        user_prompt="Comments: ${input.comments}",
        inputs=[{"name": "comments", "type": "string", "required": False}],
    )


def test_the_inputs_of_an_agent_node_offer_the_results_of_the_nodes_before_it(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    """The owner's suspicion 'outputs are not mappable' does not hold: the field of an agent's free input offers the Artifact node
    "Get comments" (its text, its data `comments`) and the HTTP node, the same fields as every other node."""
    _provider(api, llm)
    action = _action(api, agent_id=_free_agent(api)["id"])
    dialog = _open_ask(signed_in, agents_url, action)
    field = dialog.get_by_label("Value for ${input.comments}", exact=True)
    expect(field).to_be_visible()
    assert (
        _heads(signed_in, field, "${")
        == [
            "card.",
            "now",  # the time of the evaluation (card #448): an agent takes it through its inputs mapping
            "input.",
            "(Get comments).",
            "(Fetch).",
        ]
    )
    comments = _heads(signed_in, field, "${(Get comments).")
    assert {
        "(Get comments).output",
        "(Get comments).success",
        "(Get comments).data.comments",
    } <= set(comments)
    assert "(Fetch).output" in _heads(signed_in, field, "${(Fetch).")


def test_a_set_node_and_an_http_node_offer_the_results_of_the_artifact_node_too(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    for kind, label in (("set", "Fields"), ("http", "URL")):
        action = _action(api, kind=kind)
        dialog = _open_ask(signed_in, agents_url, action, WINDOW if kind == "set" else DIALOG)
        field = (
            rows(dialog).first.locator(".sf__extra")
            if kind == "set"
            else dialog.get_by_label(label, exact=True)
        )
        comments = _heads(signed_in, field, "${(Get comments).")
        assert {"(Get comments).output", "(Get comments).data.comments"} <= set(comments), kind
        api.delete(f"/api/actions/{action['id']}")


def _owner_agent(api: httpx.Client) -> dict[str, Any]:
    """The owner's agent 'zusammenfasser': its inputs title and body both come from the artifact."""
    agent = _agent(
        api,
        user_prompt="Summarise ${card.title}",
        inputs=[
            {"name": "title", "source": "artifact", "part": "title"},
            {"name": "body", "source": "artifact", "part": "body"},
        ],
    )
    api.patch(f"/api/agents/{agent['id']}", json={"name": "zusammenfasser"}).raise_for_status()
    return agent


def _override_prompt(page: Page, dialog: Locator, label: str = "User prompt") -> Locator:
    """The overridden prompt of the open agent node: the override is added through 'Add override', its field is returned."""
    add_setting(page, f"{label} · Agent: ")
    return dialog.get_by_role("textbox", name=label)


def test_the_prompt_override_of_an_agent_node_offers_the_inputs_of_that_agent_first_then_those_of_the_graph(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    """The owner's screenshot: `${input.` in the User prompt override of 'zusammenfasser' offered `who` (an input of the Trigger) where
    the prompt is resolved against the agent's own declared inputs `title` and `body` first (agents/render.py); the Trigger's input follows (it
    reaches a node's prompt too, ADR-089 addendum 1) and is called an input of the graph."""
    _provider(api, llm)
    action = _action(api, agent_id=_owner_agent(api)["id"])
    page = signed_in
    dialog = _open_ask(page, agents_url, action)
    prompt = _override_prompt(page, dialog)
    prompt.fill("${")
    expect(page.locator(MENU)).to_contain_text("Card of this run")
    options = page.locator(MENU).locator("[role=option]").all_inner_texts()
    assert [o.replace("\n", " | ") for o in options] == [
        "card. | Card of this run",
        "input. | 3 inputs of this agent and its graph",
    ]
    prompt.fill("${input.")
    expect(page.locator(MENU)).to_contain_text("input.who")
    details = page.locator(MENU).locator("[role=option]").all_inner_texts()
    assert [o.replace("\n", " | ") for o in details] == [
        "input.title | An input of this agent, taken from the artifact",
        "input.body | An input of this agent, taken from the artifact",
        "input.who | An input of this graph",
    ]
    assert _heads(page, prompt, "${(") == []


NO_INPUT = (
    "This agent has no input that can take a node result: its inputs come from the artifact, "
    "and a prompt uses them as ${input.NAME}. To pass the result of another node, "
    "add an input that takes a value to the agent."
)
HINT = "Results of other nodes: map them in Inputs, then use ${input.NAME}"


def test_an_agent_whose_inputs_all_come_from_the_artifact_says_that_there_is_nothing_to_map(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    """The owner's agent 'zusammenfasser' (title and body from the artifact) has no input a node result can go into: its node window
    says so under 'Inputs' instead of showing nothing, and an agent with a free input does not say it."""
    _provider(api, llm)
    page = signed_in
    dialog = _open_ask(page, agents_url, _action(api, agent_id=_owner_agent(api)["id"]))
    section = dialog.locator(".ag-node .ge-inspector__section", has_text="Inputs")
    expect(section).to_contain_text(NO_INPUT)
    # what the agent takes from the artifact is shown with the way to use it, and the way to add an input is a button
    expect(section).to_contain_text(
        "title: from the artifact (Title). Use ${input.title} in a prompt."
    )
    expect(section).to_contain_text(
        "body: from the artifact (Body). Use ${input.body} in a prompt."
    )
    expect(section.get_by_role("button", name="Open agent to add an input")).to_be_visible()
    page.keyboard.press("Escape")
    free = _action(api, agent_id=_free_agent(api)["id"])
    dialog = _open_ask(page, agents_url, free)
    expect(dialog.get_by_label("Value for ${input.comments}", exact=True)).to_be_visible()
    expect(dialog).not_to_contain_text(NO_INPUT)


def test_the_prompt_list_of_an_agent_node_says_where_the_results_of_other_nodes_enter(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    """A prompt takes no node result (agents/render.py): the list under `${` ends with the way in, and `${(Get comments).` typed
    in the prompt, which offers nothing, shows that line alone."""
    _provider(api, llm)
    page = signed_in
    dialog = _open_ask(page, agents_url, _action(api, agent_id=_free_agent(api)["id"]))
    prompt = _override_prompt(page, dialog)
    prompt.fill("${")
    expect(page.locator(MENU)).to_contain_text("Card of this run")
    expect(page.locator(MENU)).to_contain_text(HINT)
    prompt.fill("${(Get comments).")
    expect(page.locator(MENU)).to_contain_text(HINT)
    assert page.locator(MENU).locator("[role=option]").count() == 0
    prompt.press(
        "Enter"
    )  # a list without a choice does not swallow the key: the line break is typed
    assert prompt.input_value() == "${(Get comments).\n"
