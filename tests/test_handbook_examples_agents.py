"""The chapter 11 of the handbook (``agents*.md`` and ``node-agent.md``): its front matter follows the contract, and the examples and messages
the pages state are what the application does, with a fake model (a small OpenAI-compatible server that answers from a script; no real model, no
network). The settings and outputs are read from the blocks of the pages (``text setting=NAME.key``, ``text expected=NAME``)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents import runtimes
from openartifact.agents import schemas as agent_schemas
from openartifact.agents.client import _STATUS_TEXT
from openartifact.agents.freeze import tools_problem
from openartifact.agents.resolve import freeze
from openartifact.agents.schemas import AgentConfig
from openartifact.engine import external_runner
from openartifact.engine.error_kinds import ERROR_KINDS
from openartifact.graph import field_schema
from tests.agent_support import HEADERS, FakeLlm, completion, make_agent, make_provider, put_secret
from tests.handbook_examples import Block, check_page, parse_blocks, split_front_matter
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    link,
    node,
    post,
    wait_for_run,
)
from tests.test_agent_tools_run import tool_answer
from tests.test_for_each import _empty, api, llm

__all__ = ["api", "llm"]  # the fixtures of the For Each tests, used by name

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
PAGES = {
    "agents": 1100,
    "node-agent": 1105,
    "agents-definitions": 1110,
    "agents-inputs": 1120,
    "agents-answer": 1130,
    "agents-loop": 1140,
    "agents-run": 1150,
    "agents-external": 1160,
    "agents-external-target": 1165,
    "agents-external-gateway": 1166,
    "agents-mistakes": 1190,
}
#: The version a page was added in; the pages of the first version are all the others.
SINCE = {"agents-external-target": "0.7.0", "agents-external-gateway": "0.7.0"}
TEXTS = {
    name: split_front_matter((HANDBOOK / f"{name}.md").read_text(encoding="utf-8"))[1]
    for name in PAGES
}
BLOCKS: dict[str, list[Block]] = {name: parse_blocks(text) for name, text in TEXTS.items()}
BOARD = ("openartifact_tool", {"tools_mode": "selected", "tool_names": "get_artifact"})


def block(page: str, **attrs: str) -> Block:
    (found,) = [b for b in BLOCKS[page] if all(b.attrs.get(k) == v for k, v in attrs.items())]
    return found


def expected(page: str, name: str) -> str:
    """The text of the block ``expected=NAME`` of the page."""
    return block(page, expected=name).text.strip("\n")


def setting(page: str, name: str) -> str:
    """The text of the block ``setting=NAME`` of the page (``NAME`` holds the node and the key)."""
    return block(page, setting=name).text.strip("\n")


def data_of(page: str, name: str) -> Any:
    """The JSON of the block ``expected-data=NAME`` of the page."""
    return json.loads(block(page, **{"expected-data": name}).text)


@pytest.mark.parametrize("name", list(PAGES))
def test_the_front_matter_follows_the_contract_of_the_handbook(name: str) -> None:
    meta = check_page(HANDBOOK / f"{name}.md")
    assert (meta["id"], meta["order"], meta["since"]) == (
        name,
        PAGES[name],
        SINCE.get(name, "0.1.0"),
    )


# ── building and running ─────────────────────────────────────────────


class Played:
    """One run of the action ``Trigger -> [before] -> Ask -> [after] -> Output`` on a card."""

    def __init__(self, client: TestClient, run: dict[str, Any], task: dict[str, Any]) -> None:
        self.client, self.run, self.task = client, run, task
        self.action: dict[str, Any] = {}
        self.pipeline: dict[str, Any] = {}
        self.ask_node: dict[str, Any] = {}
        self.ask = next(s for s in run["node_results"] if s["kind"] == "agent")
        url = f"/api/tasks/{task['id']}/executions/{run['execution_id']}"
        self.detail: dict[str, Any] = client.get(f"{url}/steps/{self.ask['id']}").json()["detail"]
        self.execution = client.get(url).json()

    @property
    def calls(self) -> list[dict[str, Any]]:
        return [c for turn in self.detail["turns"] for c in turn["tool_calls"]]

    def step(self, name: str) -> dict[str, Any]:
        return next(s for s in self.run["node_results"] if s["node_name"] == name)


def play(
    client: TestClient,
    agent: dict[str, Any],
    config: dict[str, Any] | None = None,
    *,
    status: str = "done",
    title: str = "Release plan",
    body: str = "Check issues 1 and 2.",
    tool: tuple[str, dict[str, Any]] | None = None,
    before: list[tuple[str, str, dict[str, Any]]] | None = None,
    after: list[tuple[str, str, dict[str, Any]]] | None = None,
    action_name: str = "Answer",
    dry_run: bool = False,
    ask_name: str = "Ask",
) -> Played:
    """Build the action and run it on a new card. ``before`` and ``after`` are ``(name, kind, config)`` of nodes in the chain."""
    action, trigger, output = _empty(client, action_name)
    ask = node(
        client, action, "agent", name=ask_name, config={"agent_id": agent["id"], **(config or {})}
    )
    chain = [(n, node(client, action, k, name=n, config=c)) for n, k, c in (before or [])]
    chain.append((ask_name, ask))
    chain += [(n, node(client, action, k, name=n, config=c)) for n, k, c in (after or [])]
    previous, port = trigger, "out"
    for _, current in chain:
        connect(client, action, previous, port, current, "in")
        previous, port = current, "pass"
    connect(client, action, previous, port, output, "pass")
    if tool:
        board = node(client, action, tool[0], name="Board", config=tool[1], x=100, y=300)
        connect(client, action, board, "tool", ask, "tools")
    pipeline = build_pipeline(client, stages=1, name=f"{action_name} flow")
    link(client, pipeline, pipeline["stages"][0][1], action)
    task = post(client, "/api/tasks", title=title, body=body, status="backlog")
    extra = {"dry_run": True} if dry_run else {}
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], **extra)
    done = wait_for_run(client, task, status, timeout=30)
    played = Played(client, done, task)
    played.action, played.pipeline, played.ask_node = action, pipeline, ask
    return played


def prompt_sent(llm: FakeLlm, index: int = 0) -> str:
    return str(llm.completions()[index]["json"]["messages"][-1]["content"])


def i18n() -> dict[str, str]:
    path = ROOT / "openartifact" / "i18n" / "locales" / "en.json"
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


# ── the agents page and the editor ───────────────────────────────────


def test_the_names_and_limits_of_an_agent_are_the_ones_of_the_page(api: TestClient) -> None:
    page = "agents-definitions"
    made = api.post(
        "/api/agents", json={"name": "Triage", "draft": {"user_prompt": "x"}}, headers=HEADERS
    )
    assert made.status_code == 201
    twice = api.post("/api/agents", json={"name": "Triage"}, headers=HEADERS)
    assert (twice.status_code, twice.json()["detail"]) == (409, expected(page, "err-name-twice"))
    assert agent_schemas.MAX_AGENTS == 500 and "`At most 500 agents`" in TEXTS[page]
    assert (agent_schemas.NAME_MAX, agent_schemas.DESCRIPTION_MAX) == (100, 2000)
    assert api.post("/api/agents", json={"name": "n" * 101}, headers=HEADERS).status_code == 422
    assert (
        api.post(
            "/api/agents", json={"name": "d", "description": "d" * 2001}, headers=HEADERS
        ).status_code
        == 422
    )
    assert agent_schemas.MAX_INPUTS == 30
    assert "the application stores up to 100,000" in TEXTS[page]
    assert agent_schemas.PROMPT_MAX_CHARS == 100_000
    template = (ROOT / "openartifact/templates/regions/agent_editor/prompts_panel.html").read_text()
    # the two prompt fields take the limit of the schema (the page said 20000 before the limit was raised to 100,000); since ADR-178 addendum 4
    # they are content texts the browser counts against the content length in effect, with no maxlength that would cut a paste
    assert template.count("data-content-text") == 2, "the two prompt fields of the editor"
    assert "maxlength" not in template


def test_publishing_refuses_what_the_page_lists_and_a_version_never_changes(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "agents-definitions"
    make_provider(api, llm)
    made = api.post(
        "/api/agents", json={"name": "E", "draft": {"user_prompt": ""}}, headers=HEADERS
    )
    ref = made.json()["id"]

    def refused() -> list[str]:
        response = api.post(f"/api/agents/{ref}/publish", headers=HEADERS)
        assert response.status_code == 422, response.text
        return str(response.json()["detail"]).split("\n")

    assert refused() == [expected(page, "err-publish-empty")]
    draft = {"user_prompt": "Hi ${input.zzz}", "system_prompt_enabled": True, "system_prompt": " "}
    assert api.put(f"/api/agents/{ref}/draft", json=draft, headers=HEADERS).status_code == 200
    assert refused() == [
        expected(page, "err-publish-unknown-input"),
        expected(page, "err-publish-system-empty"),
    ]
    for form in ("${node.Keep.output}", "${var.x}", "${loop.item}", "${secret:K}"):
        api.put(f"/api/agents/{ref}/draft", json={"user_prompt": f"T {form}"}, headers=HEADERS)
        assert refused() and "is not allowed" in refused()[0], form
    api.put(f"/api/agents/{ref}/draft", json={"user_prompt": "Hi", "model": "zzz"}, headers=HEADERS)
    assert refused() == ['Model "zzz" is not enabled for provider "Local"']
    api.put(f"/api/agents/{ref}/draft", json={"user_prompt": "Hi"}, headers=HEADERS)
    first = api.post(f"/api/agents/{ref}/publish", headers=HEADERS).json()["agent"]
    assert first["published_number"] == 1, "an agent without provider and model can be published"
    api.put(f"/api/agents/{ref}/draft", json={"user_prompt": "Hi again"}, headers=HEADERS)
    assert (
        api.post(f"/api/agents/{ref}/publish", headers=HEADERS).json()["agent"]["published_number"]
        == 2
    )
    again = api.post(f"/api/agents/{ref}/versions/1/republish", headers=HEADERS).json()["agent"]
    assert again["published_number"] == 3, "publishing an old version again makes a new one"
    versions = api.get(f"/api/agents/{ref}/versions", headers=HEADERS).json()
    assert [v["number"] for v in versions] == [3, 2, 1]
    read = api.get(f"/api/agents/{ref}/versions/1", headers=HEADERS).json()
    assert read["config"]["user_prompt"] == "Hi", "a version is never changed"
    api.put(f"/api/agents/{ref}/draft", json={"user_prompt": "Unpublished"}, headers=HEADERS)
    discarded = api.post(f"/api/agents/{ref}/draft/discard", headers=HEADERS)
    assert discarded.status_code == 200 and discarded.json()["draft_changed"] is False


def test_a_run_uses_the_published_version_and_an_inactive_agent_fails_its_nodes(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "agents-definitions"
    make_provider(api, llm)
    agent = make_agent(api, "Triage", user_prompt="Version one", inputs=[])
    api.put(
        f"/api/agents/{agent['id']}/draft", json={"user_prompt": "Only a draft"}, headers=HEADERS
    )
    played = play(api, agent)
    assert prompt_sent(llm) == "Version one", "the draft changes nothing a run uses"
    assert played.ask["data"]["agent_version"] == 1
    api.patch(f"/api/agents/{agent['id']}", json={"active": False}, headers=HEADERS)
    inactive = play(api, agent, status="failed")
    assert inactive.ask["reason"] == expected(page, "err-inactive")
    assert len(llm.completions()) == 1, "nothing was asked of the model"
    # an agent a node refers to cannot be deleted; the message names the places
    refused = api.delete(f"/api/agents/{agent['id']}", headers=HEADERS)
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("2 agent nodes refer to this agent: ")
    only = make_agent(api, "Only", user_prompt="x", inputs=[])
    play(api, only, action_name="Answer")
    single = api.delete(f"/api/agents/{only['id']}", headers=HEADERS).json()["detail"]
    assert single == expected(page, "err-delete-used")


def test_the_quick_test_sends_nothing_to_a_model(api: TestClient, llm: FakeLlm) -> None:
    make_provider(api, llm)
    agent = make_agent(
        api, "Q", user_prompt="Hello ${input.who}", inputs=[{"name": "who", "required": True}]
    )
    llm.hits.clear()
    preview = api.post(
        f"/api/agents/{agent['id']}/preview", json={"values": {"who": "Ann"}}, headers=HEADERS
    ).json()
    assert preview["user_prompt"] == "Hello Ann" and llm.completions() == []
    pending = api.post(f"/api/agents/{agent['id']}/preview", json={}, headers=HEADERS).json()
    assert (pending["inputs"][0]["state"], pending["inputs"][0]["error"]) == (
        "error",
        "required input 'who' is not mapped",
    ), "an input without an example value is listed as missing"


def test_the_labels_of_the_editor_are_the_ones_the_page_names() -> None:
    en = i18n()
    shown = set(en.values())
    for label in (
        "New agent", "Save draft", "Discard draft", "Publish", "Publish again", "Options",
        "System prompt", "Inputs", "Runtime & Limits", "Quick test", "Run preview", "Prompts",
        "Versions & use", "Status & info", "Active", "Inactive", "Not published", "Draft has changes",
        "Search agents", "Overview", "Usage", "Versions", "Changes", "Used by", "Remove reference",
        "Changed, newest first", "What publishing would refuse", "Version", "Draft", "Created", "Updated",
        "Edit name and description", "Add input", "Open", "Comes from", "Answer format",
    ):  # fmt: skip
        assert label in shown, label
    assert en["agents.editor_page.draft_saved_nothing_published_yet"] in TEXTS["agents-definitions"]
    assert "differs from the published version 2" in TEXTS["agents-definitions"]
    assert en["agents.editor_page.draft_saved_differs_from_published"].startswith(
        "The draft is saved and differs"
    )
    assert en["agents.editor_page.draft_equals_published_version_published"].startswith(
        "The draft equals"
    )
    assert en["agents.list_page.refers.other"].startswith("{count} agent nodes refer")
    assert en["agents.model.used_by.other"] == "Used by {count} nodes"
    template = (ROOT / "openartifact/templates/agents.html").read_text()
    assert "page.agents" in template
    nav = (ROOT / "openartifact/distribution.py").read_text()
    assert (
        'NavLinkEntry("agents", "agent", "/agents")' in nav
        and '("pipeline", NavLinkEntry("agents"' in nav
    )


# ── the Agent node ───────────────────────────────────────────────────


def test_the_example_of_the_agent_node_page_is_what_the_application_does(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "node-agent"
    make_provider(api, llm)
    agent = make_agent(
        api,
        "Summarise",
        user_prompt=setting(page, "node-agent.agent.user_prompt"),
        inputs=[{"name": "card", "required": True}],
    )
    llm.script = [(200, completion(expected(page, "node-agent-output")))]
    played = play(api, agent, {"inputs": setting(page, "node-agent.Ask.inputs")})
    assert prompt_sent(llm) == expected(page, "node-agent-prompt")
    assert played.ask["output"] == expected(page, "node-agent-output")
    data = dict(played.ask["data"])
    assert data.pop("agent_id") == agent["id"]
    assert (data.pop("max_iterations"), data.pop("limit_reached")) == (1, None)
    assert data == data_of(page, "node-agent-data")
    assert played.execution["context"]["nodes"]["Ask"]["data"]["model"] == "small"
    shape = block(page, example="node-agent").text.split("\n")
    assert [line for line in shape if line] == ["Trigger.out -> Ask.in", "Ask.pass -> Output.pass"]


def test_a_node_that_cannot_run_fails_with_the_reasons_of_the_page(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "node-agent"
    make_provider(api, llm)
    nothing = play(api, {"id": ""}, status="failed")
    assert nothing.ask["reason"] == expected(page, "err-no-agent")
    draft_only = make_agent(api, "Draft only", publish=False, user_prompt="x", inputs=[])
    unpublished = play(api, draft_only, status="failed")
    assert unpublished.ask["reason"] == expected(page, "err-not-published")
    assert (unpublished.ask["error_kind"], llm.completions()) == ("invalid_input", [])
    stale = play(api, {"id": "no-such-agent"}, status="failed", action_name="Stale")
    assert stale.ask["reason"] == "The agent of this node no longer exists"


def test_a_node_overrides_what_it_sets_and_follows_the_agent_for_the_rest(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "node-agent"
    provider = make_provider(api, llm)
    large = next(m for m in provider["models"] if m["model_id"] == "large")
    api.patch(f"/api/providers/{provider['id']}/models/{large['id']}", json={"enabled": True})
    agent = make_agent(api, "A", user_prompt="Agent wording", inputs=[], temperature=0.1)
    played = play(api, agent, {"model": "large", "user_prompt": "Node wording"})
    sent = llm.completions()[0]["json"]
    assert (sent["model"], sent["temperature"]) == ("large", 0.1), (
        "the model is the node's, the rest the agent's"
    )
    assert prompt_sent(llm) == "Node wording"
    assert set(played.detail["overrides"]) == {"model", "user_prompt"}
    # the agent is published again: what the node does not override follows
    api.put(
        f"/api/agents/{agent['id']}/draft",
        json={"user_prompt": "x", "temperature": 0.9},
        headers=HEADERS,
    )
    api.post(f"/api/agents/{agent['id']}/publish", headers=HEADERS)
    url = f"{graph_url(played.action)}/nodes/{played.ask_node['id']}"  # the same node, its override reset (null)
    reset = api.patch(url, json={"config": {"user_prompt": None, "model": None}})
    assert reset.status_code == 200
    llm.hits.clear()
    post(api, f"/api/tasks/{played.task['id']}/run", pipeline_id=played.pipeline["id"])
    wait_for_run(
        api,
        played.task,
        "done",
        where=lambda r: r["execution_id"] != played.run["execution_id"],
        timeout=30,
    )
    sent = llm.completions()[0]["json"]
    assert (sent["model"], sent["temperature"], sent["messages"][-1]["content"]) == (
        "small",
        0.9,
        "x",
    )
    text = TEXTS[page]
    assert "`null` resets it" in text and "Reset all N overrides" in text
    en = i18n()
    for label in ("Inherited", "Overridden", "Choose an agent", "Open agent", "Add setting"):
        assert label in set(en.values()), label
    assert en["editor.settings_layout.reset_all_length_overrides"] == "Reset all {length} overrides"
    assert en["editor.agent_inspector.agent_inactive_node_will_fail"] in text
    assert en["editor.agent_inspector.nothing_published_yet_node_will"] in text


def test_the_limits_of_the_node_page(api: TestClient, llm: FakeLlm) -> None:
    from openartifact.agents.render import MAPPING_MAX_LINES

    agent = make_agent(api, "M", user_prompt="x", inputs=[])
    action, _, _ = _empty(api, "Lines")
    made = node(api, action, "agent", name="Ask", config={"agent_id": agent["id"]})
    lines = "\n".join(f"i{n} = 1" for n in range(MAPPING_MAX_LINES + 1))
    refused = api.patch(
        f"{graph_url(action)}/nodes/{made['id']}", json={"config": {"inputs": lines}}
    )
    assert (refused.status_code, MAPPING_MAX_LINES) == (422, 30)
    assert (
        refused.json()["detail"] == "At most 30 inputs"
        and "`At most 30 inputs`" in TEXTS["node-agent"]
    )


# ── inputs ───────────────────────────────────────────────────────────


def classify(api: TestClient) -> dict[str, Any]:
    return make_agent(
        api,
        "Classify",
        user_prompt=setting("agents-inputs", "agents-inputs.agent.user_prompt"),
        inputs=[
            {"name": "ticket", "required": True},
            {"name": "tone", "default": "plain"},
            {"name": "card", "source": "artifact", "part": "title"},
        ],
    )


def test_the_example_of_the_inputs_page_fills_every_input_from_where_the_page_says(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "agents-inputs"
    make_provider(api, llm)
    agent = classify(api)
    before = [("Fetch", "set", {"fields": setting(page, "agents-inputs.Fetch.fields")})]
    played = play(api, agent, {"inputs": setting(page, "agents-inputs.Ask.inputs")}, before=before)
    assert prompt_sent(llm) == expected(page, "agents-inputs-prompt")
    states = [[i["name"], i["state"], i["value"]] for i in played.detail["inputs"]]
    assert states == data_of(page, "agents-inputs-states")
    shape = [line for line in block(page, example="agents-inputs").text.split("\n") if line]
    assert shape == ["Trigger.out -> Fetch.in", "Fetch.pass -> Ask.in", "Ask.pass -> Output.pass"]
    failed = play(api, agent, {"inputs": ""}, status="failed", before=before)
    assert failed.ask["reason"] == expected(page, "err-not-mapped")


def test_every_message_of_the_inputs_page_is_what_a_node_says(
    api: TestClient, llm: FakeLlm
) -> None:
    page = TEXTS["agents-inputs"]
    make_provider(api, llm)
    agent = make_agent(
        api,
        "Typed",
        user_prompt="${input.ticket} ${input.n} ${input.flag}",
        inputs=[
            {"name": "ticket", "required": True},
            {"name": "n", "type": "number"},
            {"name": "flag", "type": "boolean"},
        ],
    )
    cases = {
        "ticket = x\nn = abc": "input 'n' is not a number",
        "ticket = x\nflag = maybe": "input 'flag' is neither true nor false",
        "ticket =": "required input 'ticket' is empty",
        "ticket = x\nzz = 1": "input 'zz' is not declared by the agent",
        "": "required input 'ticket' is not mapped",
    }
    for inputs, reason in cases.items():
        played = play(api, agent, {"inputs": inputs}, status="failed")
        assert (played.ask["reason"], played.ask["error_kind"]) == (reason, "invalid_input")
    assert llm.completions() == [], "no request goes to the model"
    for fragment in (
        "`required input 'ticket' is not mapped`",
        "`required input 'ticket' is empty`",
        "`input 'n' is not a number`",
        "`input 'n' is neither true nor false`",
        "`input 'zz' is not declared by the agent`",
    ):
        assert fragment in page, fragment
    action, _, _ = _empty(api, "Mapping")
    made = node(api, action, "agent", name="Ask", config={"agent_id": agent["id"]})
    url = f"{graph_url(action)}/nodes/{made['id']}"
    for text, message in (
        ("ticket x", "Line 1 is not 'name = value'"),
        ("ticket = a\nticket = b", "Input 'ticket' is mapped twice"),
        (
            "ticket = ${secret:K}",
            "${secret:NAME} cannot be an input of an agent: the value would be sent to the provider",
        ),
        ("\n".join(f"i{i} = 1" for i in range(31)), "At most 30 inputs"),
    ):
        refused = api.patch(url, json={"config": {"inputs": text}})
        assert (refused.status_code, refused.json()["detail"]) == (422, message)
    for fragment in (
        "`Line 2 is not 'name = value'`",
        "`Input 'ticket' is mapped twice`",
        "`${secret:NAME} cannot be an input of an agent: the value would be sent to the provider`",
        "`At most 30 inputs`",
    ):
        assert fragment in page, fragment


def test_an_input_of_the_artifact_has_the_parts_of_the_page_and_a_run_without_a_card_fails(
    api: TestClient, llm: FakeLlm
) -> None:
    page = TEXTS["agents-inputs"]
    make_provider(api, llm)
    sent: dict[str, str] = {}
    numbers: dict[str, int] = {}
    for part in ("title", "body", "title_body", "number"):
        agent = make_agent(
            api,
            f"Part {part}",
            user_prompt="[${input.x}]",
            inputs=[{"name": "x", "source": "artifact", "part": part}],
        )
        played = play(api, agent, action_name=f"P {part}")
        sent[part] = prompt_sent(llm, len(llm.completions()) - 1)
        numbers[part] = played.task["number"]
    assert sent == {
        "title": "[Release plan]",
        "body": "[Check issues 1 and 2.]",
        "title_body": f"[#{numbers['title_body']} Release plan\n\nCheck issues 1 and 2.]",
        "number": f"[{numbers['number']}]",
    }
    assert "this agent needs an artifact, but the run has none" in page
    from openartifact.agents.artifact_inputs import NO_ARTIFACT

    assert NO_ARTIFACT == "this agent needs an artifact, but the run has none"
    en = i18n()
    for label in ("Title", "Body", "Title and body", "Number", "Comments", "Required", "Optional"):
        assert label in set(en.values()), label
    assert "Input card is mapped but no prompt uses it: the agent does not receive it" in page


def test_a_mapped_input_that_no_prompt_uses_is_warned_about_when_the_node_is_saved(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    agent = make_agent(api, "Blind", user_prompt="No inputs here", inputs=[{"name": "card"}])
    action, _, _ = _empty(api, "Warn")
    made = node(api, action, "agent", name="Ask", config={"agent_id": agent["id"]})
    saved = api.patch(
        f"{graph_url(action)}/nodes/{made['id']}",
        json={"config": {"inputs": "card = ${card.title}"}},
    )
    assert saved.json()["warnings"] == [
        "Input card is mapped but no prompt uses it: the agent does not receive it"
    ]


# ── the answer ───────────────────────────────────────────────────────

GOOD = {"passed": True, "verdict": "ship", "reasons": ["clear", "short"]}


def judge(api: TestClient, **extra: Any) -> dict[str, Any]:
    page = "agents-answer"
    return make_agent(
        api,
        "Judge",
        user_prompt="Judge the text of the card and report your verdict.",
        inputs=[],
        answer_format=json.loads(setting(page, "agents-answer.Judge.answer_format")),
        **extra,
    )


def test_the_answer_format_example_leaves_fields_as_data_and_the_document_as_output(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "agents-answer"
    make_provider(api, llm)
    llm.script = [(200, tool_answer(("c1", "report_result", GOOD)))]
    after = [("Use", "set", {"fields": setting(page, "agents-answer.Use.fields")})]
    played = play(api, judge(api), after=after, ask_name="Judge")
    (request,) = llm.completions()
    assert [t["function"]["name"] for t in request["json"]["tools"]] == ["report_result"]
    assert played.ask["output"] == expected(page, "answer-output")
    data = played.ask["data"]
    assert {k: data[k] for k in ("passed", "reasons", "verdict")} == data_of(page, "answer-fields")
    assert (data["repaired"], data["answer_calls"]) == (False, 1)
    assert played.execution["context"]["vars"]["line"] == expected(page, "answer-line")


def test_a_refused_report_is_corrected_once_and_a_second_refusal_fails_the_node(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "agents-answer"
    make_provider(api, llm)
    agent = judge(api)
    llm.script = [
        (200, tool_answer(("c1", "report_result", {"passed": "yes"}))),
        (200, tool_answer(("c2", "report_result", GOOD))),
    ]
    played = play(api, agent)
    assert llm.completions()[1]["json"]["messages"][-1]["content"] == expected(
        page, "answer-refusal"
    ).replace(
        "'passed' must be true or false; 'verdict' is required",
        "'passed' must be true or false; 'verdict' is required",
    )
    assert (played.ask["data"]["repaired"], played.ask["data"]["answer_calls"]) == (True, 2)
    llm.script = [
        (200, tool_answer(("c1", "report_result", {"passed": "yes"}))),
        (200, tool_answer(("c2", "report_result", {"passed": "no"}))),
    ]
    twice = play(api, agent, status="failed")
    assert (twice.ask["reason"], twice.ask["error_kind"]) == (
        expected(page, "err-result-invalid"),
        "result_invalid",
    )
    llm.script = [(200, completion("It passes.")), (200, completion("Really, it passes."))]
    text = play(api, agent, status="failed")
    assert (text.ask["reason"], text.ask["error_kind"]) == (
        expected(page, "err-result-missing"),
        "result_missing",
    )
    assert {"result_invalid", "result_missing"} <= set(ERROR_KINDS)


def test_a_long_field_becomes_a_file_of_the_node_and_a_text_beyond_the_limit_is_refused(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "agents-answer"
    make_provider(api, llm)
    agent = make_agent(
        api,
        "Long",
        user_prompt="Write",
        inputs=[],
        answer_format=[{"name": "summary", "type": "text"}, {"name": "ok", "type": "boolean"}],
    )
    llm.script = [(200, tool_answer(("c1", "report_result", {"summary": "x" * 30000, "ok": True})))]
    played = play(api, agent)
    assert played.ask["data"]["summary"] == data_of(page, "answer-spill")
    assert [(f["path"], f["size"]) for f in played.ask["data"]["files"]] == [
        ("answer_summary.md", 30000),
        ("output.md", 30033),
    ]
    # output.md: the output is the whole document, so over 4 KiB it is a file too (ADR-175)
    assert played.ask["reason"] == expected(page, "note-spill")
    assert "`${node:Ask.file:answer_summary.md}`" in TEXTS[page]
    lists = make_agent(
        api,
        "Lists",
        user_prompt="Write",
        inputs=[],
        answer_format=[{"name": "items", "type": "list"}],
    )
    llm.script = [(200, tool_answer(("c1", "report_result", {"items": ["y" * 1000] * 30})))]
    listed = play(api, lists, action_name="Lists")
    assert listed.ask["data"]["items"]["spilled_to_file"] == "answer_items.json"
    assert "`answer_NAME.json`" in TEXTS[page]
    problem = field_schema.validate(
        [{"name": "summary", "type": "text"}], {"summary": "x" * 100_001}
    )
    assert problem == ["'summary' is longer than 100000 characters"]
    assert field_schema.MAX_TEXT_CHARS == 100_000 and field_schema.MAX_FIELDS == 30
    assert "`'summary' is longer than 100000 characters`" in TEXTS[page]
    assert set(field_schema.RESERVED_NAMES["agent_data"]) == {
        "agent_id", "agent_version", "provider", "model", "usage", "finish_reason",
        "attempts", "status", "iterations", "tools", "repaired", "answer_calls",
        "max_iterations", "limit_reached", "fallback", "fallback_used",
    }  # fmt: skip
    for name in field_schema.RESERVED_NAMES["agent_data"]:
        assert f"`{name}`" in TEXTS[page], name


def test_an_empty_answer_format_on_the_node_switches_the_format_of_the_agent_off(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    llm.script = [(200, completion("Plain text"))]
    played = play(api, judge(api), {"answer_format": []})
    assert played.ask["output"] == "Plain text"
    assert "tools" not in llm.completions()[0]["json"]


def test_an_answer_cut_by_the_token_limit_passes_with_the_note_of_the_page(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    llm.script = [(200, completion("cut", finish="length"))]
    played = play(api, make_agent(api, "Cut", user_prompt="x", inputs=[]))
    assert played.ask["outcome"] == "pass" and played.ask["data"]["finish_reason"] == "length"
    note = "the model stopped at its token limit, the answer may be incomplete"
    assert played.ask["reason"] == f"Note: {note}" and note in TEXTS["agents-answer"]
    assert (
        "Note: the model stopped" in TEXTS["llm-providers-errors"]
        if "llm-providers-errors" in TEXTS
        else True
    )


def test_a_question_can_be_the_answer_and_an_artifact_node_puts_it_on_the_card(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    agent = make_agent(
        api,
        "Asker",
        user_prompt="What do you need to know?",
        inputs=[],
        answer_format=[{"name": "question", "type": "text", "required": True}],
    )
    llm.script = [(200, tool_answer(("c1", "report_result", {"question": "Which release?"})))]
    after = [
        (
            "Ask the card",
            "artifact",
            {"resource": "Comment", "operation": "Ask the user", "text": "${(Ask).data.question}"},
        )
    ]
    played = play(api, agent, after=after)
    comments = api.get(f"/api/tasks/{played.task['id']}/comments").json()
    assert [(c["kind"], c["body"]) for c in comments] == [("question", "Which release?")]
    assert (
        "Ask the user" in TEXTS["agents-answer"]
        and "${(Ask).data.question}" in TEXTS["agents-answer"]
    )


# ── the loop ─────────────────────────────────────────────────────────


def reader(api: TestClient, name: str = "Reader", **settings: Any) -> dict[str, Any]:
    return make_agent(
        api,
        name,
        user_prompt="Read the card with get_artifact and tell me its title.",
        inputs=[],
        **settings,
    )


def heavy(call_id: str) -> dict[str, Any]:
    """A request that used 1,100 tokens and asks for a tool."""
    body = tool_answer((call_id, "get_artifact", {"artifact": "1"}))
    body["usage"] = {"prompt_tokens": 900, "completion_tokens": 200, "total_tokens": 1100}
    return body


def test_a_token_budget_with_fail_stops_the_run_with_the_page_s_reason(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "agents-loop"
    make_provider(api, llm)
    llm.script = [(200, heavy("c1")), (200, completion("never asked"))]
    agent = reader(api, token_budget=1000, on_limit="fail")
    played = play(api, agent, status="failed", tool=BOARD)
    assert (played.ask["reason"], played.ask["error_kind"]) == (
        expected(page, "err-budget"),
        "budget_tokens",
    )
    assert len(llm.completions()) == 1
    # the same limit with the default On limit asks once more, without tools, and passes with a note
    llm.script = [(200, heavy("c1")), (200, completion("Title: Release plan"))]
    llm.hits.clear()
    wrapped = play(api, reader(api, "Wrapper", token_budget=1000), tool=BOARD)
    assert len(llm.completions()) == 2 and "tools" not in llm.completions()[1]["json"]
    assert wrapped.ask["output"] == "Title: Release plan"
    assert (wrapped.ask["reason"] or "").startswith(
        "Note: the token budget of 1000 tokens was reached"
    )


def test_the_same_call_again_and_again_is_noted_and_then_ends_the_loop(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "agents-loop"
    make_provider(api, llm)
    same = [(200, tool_answer((f"c{n}", "get_artifact", {"artifact": "1"}))) for n in range(10)]
    llm.script = list(same)
    played = play(api, reader(api, on_limit="fail"), status="failed", tool=BOARD)
    assert (played.ask["reason"], played.ask["error_kind"]) == (
        expected(page, "err-stalled"),
        "stalled",
    )
    assert len(llm.completions()) == 8
    third = llm.completions()[3]["json"]["messages"]
    note = "[System note: You have made exactly this call 3 times in this run; the result has not changed.]"
    assert note in third[-1]["content"] and note in TEXTS[page]
    llm.script = [*same[:8], (200, completion("Done from what I found"))]
    llm.hits.clear()
    wrapped = play(api, reader(api, "Wrapper"), tool=BOARD)
    assert wrapped.ask["output"] == "Done from what I found"
    assert wrapped.ask["reason"] == expected(page, "note-stalled")
    assert wrapped.ask["error_kind"] == ""


def test_an_iteration_limit_with_fail_names_its_kind_and_a_stop_ends_the_wait(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    llm.script = [
        (200, tool_answer((f"c{n}", "get_artifact", {"artifact": "1"}))) for n in range(3)
    ]
    played = play(api, reader(api, max_iterations=2, on_limit="fail"), status="failed", tool=BOARD)
    assert (played.ask["reason"], played.ask["error_kind"]) == (
        "The limit of 2 iterations was reached",
        "iterations_limit",
    )
    assert len(llm.completions()) == 2
    text = TEXTS["agents-loop"]
    for fragment in (
        "`The limit of 2 iterations was reached`",
        "`The token budget of 1000 tokens was reached`",
        "`The time limit of 1 s was reached`",
        "`iterations_limit`", "`budget_tokens`", "`budget_time`", "`stalled`",
    ):  # fmt: skip
        assert fragment in text, fragment
    assert {"iterations_limit", "budget_tokens", "budget_time", "stalled"} <= set(ERROR_KINDS)


async def test_a_time_limit_with_fail_names_budget_time() -> None:
    from tests.test_agent_loop import Recorder, _asks
    from tests.test_agent_on_limit import _run
    from tests.test_agent_runtime import OK, Scripted

    script = Scripted(_asks(("c1", "weather", "{}")), OK)
    result = await _run(script, Recorder(3.0), total_timeout_seconds=1, on_limit="fail")
    assert (result.reason, result.error_kind) == (
        "The time limit of 1 s was reached",
        "budget_time",
    )


def test_a_failing_tool_does_not_fail_the_node_and_several_calls_of_one_answer_all_run(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    llm.script = [
        (
            200,
            tool_answer(
                ("c1", "get_artifact", {"artifact": "1"}),
                ("c2", "get_artifact", {"artifact": "999"}),
            ),
        ),
        (200, completion("Card 1 exists, card 999 does not.")),
    ]
    played = play(api, reader(api), tool=BOARD)
    assert [(c["tool"], c["error"]) for c in played.calls] == [
        ("get_artifact", False),
        ("get_artifact", True),
    ]
    assert played.calls[1]["result"] == "Error: Artifact not found"
    assert played.ask["outcome"] == "pass" and played.ask["data"]["iterations"] == 2
    assert "Error: the tool NAME did not answer within N s" in TEXTS["agents-loop"]
    from openartifact.agents.loop import STALL_AFTER, TOOL_CALL_SECONDS

    assert (STALL_AFTER, TOOL_CALL_SECONDS) == (8, 300.0)


def test_a_stop_ends_a_run_that_waits_for_its_model(api: TestClient, llm: FakeLlm) -> None:
    from tests.helpers import wait_until

    make_provider(api, llm)
    agent = make_agent(api, "Slow", user_prompt="x", inputs=[])
    llm.script = [(503, {"error": {"message": "down"}})] * 3
    action, trigger, output = _empty(api, "Stoppable")
    ask = node(api, action, "agent", name="Ask", config={"agent_id": agent["id"]})
    connect(api, action, trigger, "out", ask, "in")
    connect(api, action, ask, "pass", output, "pass")
    pipeline = build_pipeline(api, stages=1, name="Stoppable flow")
    link(api, pipeline, pipeline["stages"][0][1], action)
    task = post(api, "/api/tasks", title="Stop me", body="", status="backlog")
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_until(lambda: len(llm.completions()), lambda n: n >= 1)
    stopped = api.post(f"/api/tasks/{task['id']}/run/stop")
    assert (stopped.status_code, stopped.json()["status"]) == (200, "stopped")
    assert len(llm.completions()) == 1, "nothing was asked after the stop"


# ── what the execution shows ─────────────────────────────────────────


def test_the_step_of_a_run_with_a_tool_has_the_keys_the_page_lists(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "agents-run"
    make_provider(api, llm)
    llm.script = [
        (200, tool_answer(("c1", "get_artifact", {"artifact": "1"}))),
        (200, completion("The card is about a plan.")),
    ]
    played = play(api, reader(api), tool=BOARD)
    detail = played.detail
    assert {
        "agent", "provider", "model", "overrides", "settings", "inputs", "system_prompt",
        "user_prompt", "attempts", "usage", "finish_reason", "duration_ms", "turns",
    } <= set(detail)  # fmt: skip
    call = played.calls[0]
    assert sorted(call) == data_of(page, "turn-keys")
    first, second = detail["turns"]
    assert {"started_at", "text", "finish_reason", "tool_calls", "attempts", "tokens"} <= set(first)
    assert second["text"] == "The card is about a plan." and first["finish_reason"] == "tool_calls"
    assert call["error"] is False and call["node_name"] == "Board"
    (summary,) = played.ask["data"]["tools"]
    assert {k: v for k, v in summary.items() if k != "node"} == data_of(page, "tools-data")[0]
    assert not [k for k in played.ask["data"] if "cost" in k or "price" in k]
    assert detail["user_prompt"] == "Read the card with get_artifact and tell me its title."
    # the detail is read from the step alone; the list of steps carries none
    assert played.ask["detail"] is None
    assert all(s["detail"] is None for s in played.execution["steps"])


def test_the_trace_lines_and_the_labels_of_the_step_are_the_ones_the_page_names() -> None:
    en = i18n()
    shown = set(en.values())
    for label in (
        "User prompt as sent", "System prompt as sent", "Inputs", "Tool calls", "Arguments", "Result",
        "Attempts", "Took", "Then waited", "Show more rounds", "Trace", "Source", "Value",
        "Request (prompts, inputs, attempts)",
    ):  # fmt: skip
        assert label in shown or any(label in text for text in shown), label
    assert en["execution.trace.split"] == "Prompt, estimated: {parts}"
    assert en["execution.trace.part_fixed"] == "fixed {count}"
    assert en["execution.trace.part_tools"] == "tools {count}"
    assert en["execution.trace.part_history"] == "history {count}"
    assert en["execution.trace.part_results"] == "results {count}"
    assert en["execution.trace.part_cut"] == "{count} cut"
    assert en["execution.trace.cached"] == "cached {count}"


def test_a_cached_number_is_shown_only_when_the_provider_says_it_and_prompt_files_on_request(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    body = completion("fine")
    body["usage"]["prompt_tokens_details"] = {"cached_tokens": 5}
    llm.script = [(200, body), (200, completion("again"))]
    cached = play(api, make_agent(api, "Cached", user_prompt="x", inputs=[]))
    assert cached.detail["turns"][0]["cached_tokens"] == 5
    plain = play(api, make_agent(api, "Plain", user_prompt="x", inputs=[]), action_name="Plain")
    assert "cached_tokens" not in plain.detail["turns"][0], "never a 0 the provider did not say"
    assert i18n()["execution.trace.cached_total"] == "cached {count} ({percent}%)"
    assert "OpenArtifact does not switch caching on" in TEXTS["agents-run"]
    # the prompts are files of the node only when another node reads them
    llm.script = [(200, completion("fine"))]
    after = [("Copy", "set", {"fields": "prompt = ${node:Ask.file:user_prompt.md}"})]
    copied = play(
        api,
        make_agent(api, "Files", user_prompt="Hello files", inputs=[]),
        after=after,
        action_name="Files",
    )
    assert copied.execution["context"]["vars"]["prompt"] == "Hello files"
    assert "user_prompt.md" in TEXTS["agents-run"] and "system_prompt.md" in TEXTS["agents-run"]
    assert not cached.ask["data"].get("files"), "no other node read a file: none was made"


# ── external coding agents ───────────────────────────────────────────

CLAUDE: dict[str, Any] = {
    "runtime": "claude_code",
    "ext_provider": "anthropic",
    "ext_secret": "ANTHROPIC_KEY",
    "model": "sonnet",
    "repo": "https://github.com/acme/site",
    "git_secret": "GITHUB_TOKEN",
}


def external(api: TestClient, name: str = "Coder", **fields: Any) -> dict[str, Any]:
    made = api.post(
        "/api/agents",
        json={
            "name": name,
            "draft": {"user_prompt": "Fix ${input.what}", "inputs": [{"name": "what"}]},
        },
        headers=HEADERS,
    ).json()
    saved = api.put(
        f"/api/agents/{made['id']}/draft",
        json={"user_prompt": "Fix ${input.what}", "inputs": [{"name": "what"}], **fields},
        headers=HEADERS,
    )
    assert saved.status_code == 200, saved.text
    return made  # type: ignore[no-any-return]


def test_what_an_external_agent_needs_is_asked_when_publishing(api: TestClient) -> None:
    page = "agents-external"
    needs = runtimes.runtime_problems({"runtime": "claude_code"}, complete=True)
    assert "\n".join(needs) == expected(page, "err-external-incomplete")
    assert runtimes.runtime_problems({**CLAUDE, "git_secret": None}, complete=True) == [
        expected(page, "err-external-git")
    ]
    bare = external(api, runtime="claude_code")
    refused = api.post(f"/api/agents/{bare['id']}/publish", headers=HEADERS)
    assert refused.status_code == 422 and refused.json()["detail"].split("\n")[:3] == needs
    done = external(api, "Done", **CLAUDE)
    assert (
        api.post(f"/api/agents/{done['id']}/publish", headers=HEADERS).json()["agent"]["runtime"]
        == "claude_code"
    )


async def test_the_messages_and_the_data_of_the_branch_a_user_names_are_the_ones_of_the_page() -> (
    None
):
    from openartifact.agents.external import job_script
    from openartifact.agents.external.adapter import AgentResult, GitResult
    from openartifact.agents.external.branch_holder import BranchBusyError, BranchHolder
    from openartifact.engine.context import NodeIndex, RunContext, RunView
    from openartifact.engine.executors import _agent
    from tests.test_external_node import _limits, _node
    from tests.test_external_service import StandIn

    page = "agents-external"
    text = TEXTS[page]
    # saving and publishing: a fixed value, and a name that is the base
    named = {**CLAUDE, "branch": "a b"}
    assert runtimes.runtime_problems(named) == [expected(page, "err-branch-name")]
    assert runtimes.runtime_problems({**CLAUDE, "branch": "main"}) == [
        expected(page, "err-branch-base")
    ]
    # the step, with a name from a card field
    runtime = StandIn()
    settings = {"repo": "https://github.com/acme/site", "git_secret": "GITHUB_TOKEN", "push": None}
    view = RunView(RunContext({"vars": {"ticket": "T"}, "card": {"slug": "a b"}}), NodeIndex())
    failed = await _agent(_node({**settings, "branch": "${card.slug}"}), _limits(runtime), view)
    assert (failed.outcome, failed.reason) == ("fail", expected(page, "err-branch-name-run"))
    view = RunView(RunContext({"vars": {"ticket": "T"}, "card": {"slug": "main"}}), NodeIndex())
    failed = await _agent(_node({**settings, "branch": "${card.slug}"}), _limits(runtime), view)
    assert (failed.outcome, failed.reason) == ("fail", expected(page, "err-branch-base"))
    # a step that fails when the branch is missing needs a branch
    fail = {**settings, "branch_missing": "fail"}
    view = RunView(RunContext({"vars": {"ticket": "T"}, "card": {"slug": ""}}), NodeIndex())
    failed = await _agent(_node({**fail, "branch": "${card.slug}"}), _limits(runtime), view)
    assert (failed.outcome, failed.reason) == ("fail", expected(page, "err-branch-fail-empty"))
    failed = await _agent(_node(fail), _limits(runtime), view)
    assert (failed.outcome, failed.reason) == ("fail", expected(page, "err-branch-fail-unset"))
    assert runtime.jobs == []  # nothing was cloned
    # what the job says
    assert job_script.default_message("main") == expected(page, "err-branch-default")
    assert job_script.missing_message("export-csv") == expected(page, "err-branch-missing")
    assert job_script.changed_message("export-csv") == expected(page, "err-branch-changed")
    assert job_script.appeared_message("export-csv") == expected(page, "err-branch-appeared")
    assert job_script.rewritten_message("export-csv") == expected(page, "err-branch-rewritten")
    # what the holder says
    clock = iter([0.0, 4 * 60.0 + 5])
    holder = BranchHolder(lambda: next(clock))
    holder.take("https://github.com/acme/site", "export-csv", step="Code")
    with pytest.raises(BranchBusyError) as busy:
        holder.take("https://github.com/acme/site", "export-csv", step="Fix")
    assert str(busy.value) == expected(page, "err-branch-held")
    # the dry run
    dry = RunView(RunContext({"vars": {"ticket": "T"}}), NodeIndex(), dry_run=True)
    result = await _agent(_node({**settings, "branch": "export-csv"}), _limits(runtime), dry)
    assert result.reason == expected(page, "dry-external-branch")
    result = await _agent(
        _node({**settings, "branch": "export-csv", "branch_missing": "fail"}), _limits(runtime), dry
    )
    assert result.reason == expected(page, "dry-external-branch-fail")
    # the data: the keys the page names are the ones of the git result
    git = external_runner._data(
        {"agent_id": "a"}, AgentResult(git=GitResult(branch="export-csv")), "claude_code"
    )["git"]
    line = next(x for x in text.splitlines() if x.startswith("- `git`:"))
    assert sorted(re.findall(r"`([a-z_]+)`", line.split(":", 1)[1])) == sorted(git)
    # the rules, in the words the page states them
    assert "**A run leaves only what it pushes at its end.**" in text
    assert "sees only the pushed state of the branch on the remote" in text
    assert "A branch that **exists** is **continued**" in text
    assert (
        "**Create it from the base branch** (the default)" in text and "**Fail the step**" in text
    )
    assert "`branch_missing`" in text and "**One run at a time.**" in text


async def test_the_messages_and_the_data_of_the_target_of_a_branch_are_the_ones_of_the_page() -> (
    None
):
    from openartifact.agents.external import job_script
    from openartifact.agents.external.adapter import AgentResult, GitResult
    from openartifact.agents.external.claude_code import ClaudeCodeAdapter
    from openartifact.engine.context import NodeIndex, RunContext, RunView
    from openartifact.engine.executors import _agent
    from openartifact.runtime.protocol import JobOutcome, StreamOutput
    from tests.test_external_node import _limits, _node
    from tests.test_external_service import StandIn

    page = "agents-external-target"
    text = TEXTS[page]
    # saving and publishing
    assert runtimes.runtime_problems({**CLAUDE, "target": "a b"}) == [
        expected(page, "err-target-name")
    ]
    assert runtimes.runtime_problems(
        {**CLAUDE, "branch": "export-csv", "target": "export-csv"}
    ) == [expected(page, "err-target-self")]
    bare = {**CLAUDE, "repo": None, "git_secret": None, "push": False, "target": "main"}
    assert runtimes.runtime_problems(bare, complete=True) == [expected(page, "err-target-repo")]
    # the step, with a target from a card field
    runtime = StandIn()
    settings = {"repo": "https://github.com/acme/site", "git_secret": "GITHUB_TOKEN", "push": None}
    view = RunView(RunContext({"vars": {"ticket": "T"}, "card": {"t": "a b"}}), NodeIndex())
    failed = await _agent(_node({**settings, "target": "${card.t}"}), _limits(runtime), view)
    assert (failed.outcome, failed.reason) == ("fail", expected(page, "err-target-name-run"))
    assert runtime.jobs == []
    # what the job and the engine say
    assert job_script.target_missing_message("integration") == expected(page, "err-target-missing")
    assert job_script.protected_message("release") == expected(page, "err-branch-protected")
    unprotected = RunView(
        RunContext({"vars": {"ticket": "T"}, "card": {"b": "release"}}), NodeIndex()
    )
    failed = await _agent(
        _node({**settings, "branch": "${card.b}"}),
        _limits(runtime, protected_branches=("release",)),
        unprotected,
    )
    assert (
        failed.reason == expected(page, "err-branch-protected") and failed.error_kind == "refused"
    )
    # a target that disappears between the clone and the fetch: the step the adapter names
    gone = JobOutcome(
        exit_code=11,
        stdout=StreamOutput(
            head='OA-STEP {"step":"fetch","ok":false,"error":"fatal: no remote ref"}\n', tail=""
        ),
    )
    refused = ClaudeCodeAdapter().parse(gone)
    assert refused.error is not None and refused.error.startswith("The fetch step failed:")
    assert "`The fetch step failed:`" in text
    # the dry run
    dry = RunView(RunContext({"vars": {"ticket": "T"}}), NodeIndex(), dry_run=True)
    result = await _agent(
        _node({**settings, "branch": "export-csv", "target": "integration"}), _limits(runtime), dry
    )
    assert result.reason == expected(page, "dry-external-target")
    # the data: the keys the page names are the ones the step has
    git = external_runner._data(
        {"agent_id": "a"}, AgentResult(git=GitResult(branch="b")), "claude_code"
    )["git"]
    for key in ("target", "target_head", "target_contained", "ahead", "behind"):
        assert key in git and f"`{key}`" in text, key
    external = next(x for x in TEXTS["agents-external"].splitlines() if x.startswith("- `git`:"))
    assert sorted(re.findall(r"`([a-z_]+)`", external.split(":", 1)[1])) == sorted(git)
    # the rules, in the words the page states them
    assert "never changes the target; it only reads it" in text
    assert "The run pushes one branch, its own working branch, and never the target." in text
    assert "git diff origin/integration/export...HEAD" in text


async def test_the_messages_and_the_words_of_bringing_the_target_in_are_the_ones_of_the_page() -> (
    None
):
    from openartifact.agents.external import job_script
    from openartifact.agents.external.adapter import MERGED
    from openartifact.engine.context import NodeIndex, RunContext, RunView
    from openartifact.engine.executors import _agent
    from tests.test_external_node import _limits, _node
    from tests.test_external_service import StandIn

    page = "agents-external-target"
    text = TEXTS[page]
    # saving and publishing: what the setting needs
    base = {**CLAUDE, "bring_in": True}
    assert runtimes.runtime_problems({**base, "branch": "export-csv"}, complete=True) == [
        expected(page, "err-bring-in-target")
    ]
    assert runtimes.runtime_problems({**base, "target": "integration"}, complete=True) == [
        expected(page, "err-bring-in-branch")
    ]
    assert runtimes.runtime_problems(
        {**base, "target": "integration", "branch": "export-csv", "push": False}
    ) == [expected(page, "err-bring-in-push")]
    # what the job says
    assert job_script.unresolved_message("integration", "export-csv", ["export.py"]) == expected(
        page, "err-merge-unresolved"
    )
    assert job_script.merge_failed_message(
        "integration", "export-csv", "fatal: refusing to merge unrelated histories"
    ) == expected(page, "err-merge-unrelated")
    assert job_script.merge_failed_message(
        "integration", "export-csv", "the setting core.editor is not one a clone makes"
    ) == expected(page, "err-merge-config")
    # the dry run
    runtime = StandIn()
    settings = {"repo": "https://github.com/acme/site", "git_secret": "GITHUB_TOKEN", "push": None}
    dry = RunView(RunContext({"vars": {"ticket": "T"}}), NodeIndex(), dry_run=True)
    node = _node({**settings, "branch": "export-csv", "target": "integration", "bring_in": True})
    result = await _agent(node, _limits(runtime), dry)
    assert result.reason == expected(page, "dry-external-bring-in") and runtime.jobs == []
    # the values of `merged`: the table of the page lists exactly the ones the job can say
    table = re.findall(r"^\| `([a-z_]+)` \|", text, re.MULTILINE)
    assert table[0] == "merged" and table[1:] == list(
        MERGED
    )  # (the first is the head of the table)
    # the rules, in the words the page states them
    assert "**The application adds nothing to your prompt.**" in text
    assert "**nothing is committed or pushed**" in text
    assert "`conflicts_truncated`" in text and "at most 50" in text
    assert "Merge branch 'TARGET' into BRANCH" in text
    assert job_script.CONFLICT_PATHS == 50


def test_a_setting_of_the_other_runtime_is_refused_with_its_name(api: TestClient) -> None:
    page = "agents-external"
    with pytest.raises(ValueError, match="temperature is a setting of the internal runtime"):
        AgentConfig(**{**CLAUDE, "temperature": 1.0})
    assert expected(page, "err-external-internal-setting").startswith("temperature is a setting")
    problems = runtimes.runtime_problems({"runtime": "claude_code", "temperature": 1.0})
    assert problems == [expected(page, "err-external-internal-setting")]
    assert runtimes.runtime_problems({"runtime": "internal", "max_turns": 5}) == [
        expected(page, "err-internal-external-setting")
    ]
    saved = api.put(
        f"/api/agents/{external(api)['id']}/draft",
        json={"user_prompt": "x", **CLAUDE, "max_iterations": 3},
        headers=HEADERS,
    )
    assert saved.status_code == 422
    assert (
        "max_iterations is a setting of the internal runtime and does not apply to Claude Code"
        in saved.text
    )


def test_a_tool_node_on_an_external_agent_fails_the_node_with_the_message_of_the_page() -> None:
    from tests.test_agent_runtimes import _agent

    frozen = freeze(_agent({"user_prompt": "x"}), {"agent_id": "a1", **CLAUDE}, {})
    frozen["tools"] = [{"node_id": "t1", "name": "Search"}]
    assert tools_problem(frozen) == expected("agents-external", "err-external-tools")


def test_an_external_agent_on_an_instance_without_a_runner_says_so_and_a_dry_run_says_what_it_would_do(
    api: TestClient,
) -> None:
    page = "agents-external"
    put_secret(api, "ANTHROPIC_KEY", "sk-ant-api03-test-key-0123456789")
    put_secret(api, "GITHUB_TOKEN", "ghp_" + "a" * 36)
    agent = external(api, "Runner", **CLAUDE)
    api.post(f"/api/agents/{agent['id']}/publish", headers=HEADERS)
    failed = play(api, agent, {"inputs": "what = the bug"}, status="failed")
    assert failed.ask["reason"] == expected(page, "err-no-runner")
    dry = play(api, agent, {"inputs": "what = the bug"}, dry_run=True, action_name="Dry")
    assert dry.ask["reason"] == expected(page, "dry-external")
    assert dry.ask["data"]["dry_run"] is True


def test_the_data_the_page_lists_and_the_choices_of_the_editor_are_the_ones_of_the_code(
    api: TestClient,
) -> None:
    page = "agents-external"
    frozen = {"agent_id": "a", "version": 1, "settings": {"model": "sonnet"}}
    data = external_runner._data(frozen, None, "claude_code")
    assert sorted(data) == data_of(page, "external-data-keys")
    assert "openartifact/run-" in TEXTS[page]
    from openartifact.agents.external.adapter import BRANCH_PREFIX

    assert BRANCH_PREFIX == "openartifact/run-"
    catalog = api.get("/api/agents/runtime-catalog").json()["runtimes"]
    kinds = {k["key"]: [p["key"] for p in k["providers"]] for k in catalog}
    assert (
        kinds
        == {  # ADR-116, update of 2026-12-13: the two providers of a gateway are the last of their runtime
            "internal": [],
            "claude_code": ["anthropic", "anthropic-bearer"],
            "opencode": ["opencode", "openrouter", "anthropic", "openai", "openai-compatible"],
        }
    )
    for runtime, providers in kinds.items():
        for provider in providers[-1:] if runtime != "internal" else []:
            assert f"`{provider}`" in TEXTS[page], provider
    assert runtimes.LABELS == {
        "internal": "OpenArtifact",
        "claude_code": "Claude Code",
        "opencode": "OpenCode",
    }
    manifest = (ROOT / "openartifact/graph/nodes/agent.yaml").read_text()
    assert "maximum: 200" in manifest and "maximum: 3600" in manifest
    lowered = TEXTS[page].lower()
    assert "at most 200 turns" in lowered and "at most 3600 seconds" in lowered
    en = i18n()
    for key in (
        "agents.runtime.not_installed_notice",
        "agents.runtime.settings_link",
        "agents.runtime.push",
        "agents.runtime.bare",
    ):
        assert en[key].split("{")[0].strip(" .") in TEXTS[page], key
    assert expected(page, "err-no-runner") == external_runner.NO_RUNNER


# ── your own gateway (ADR-116, update of 2026-12-13) ─────────────────

GATEWAY_PAGE = "agents-external-gateway"


def test_the_gateway_examples_are_agents_the_application_accepts_and_the_config_is_the_one_it_builds() -> (
    None
):
    from openartifact.agents.external.adapter import AgentTask
    from openartifact.agents.external.claude_code import ClaudeCodeAdapter
    from openartifact.agents.external.opencode import OpenCodeAdapter

    for page in ("agents-external", GATEWAY_PAGE):
        settings = json.loads(block(page, expected="gateway-opencode-settings").text)
        assert AgentConfig(**settings).ext_provider == "openai-compatible"
        assert runtimes.runtime_problems(settings, complete=True) == []
    opencode = json.loads(block(GATEWAY_PAGE, expected="gateway-opencode-settings").text)
    spec = OpenCodeAdapter().build(
        AgentTask(
            "p",
            model=opencode["model"],
            base_url=opencode["ext_gateway"],
            provider=opencode["ext_provider"],
        ),
        model_key="sk-key-that-is-not-in-the-config",
    )
    order = json.loads(spec.context_json)
    built = json.loads(order["cli"]["env"]["OPENCODE_CONFIG_CONTENT"])["provider"]
    assert built == json.loads(block(GATEWAY_PAGE, expected="gateway-opencode-config").text)
    assert "sk-key-that-is-not-in-the-config" not in json.dumps(order)
    claude = json.loads(block(GATEWAY_PAGE, expected="gateway-claude-settings").text)
    assert AgentConfig(**claude).ext_provider == "anthropic-bearer"
    assert runtimes.runtime_problems(claude, complete=True) == []
    sent = ClaudeCodeAdapter().build(
        AgentTask(
            "p",
            model=claude["model"],
            base_url=claude["ext_gateway"],
            provider=claude["ext_provider"],
        ),
        model_key="k",
    )
    cli = json.loads(sent.context_json)["cli"]
    assert cli["env"]["ANTHROPIC_BASE_URL"] == claude["ext_gateway"]
    assert cli["key_env"] == "ANTHROPIC_AUTH_TOKEN" and "anthropic-bearer" in TEXTS[GATEWAY_PAGE]


def test_what_the_gateway_page_says_each_provider_sends_and_needs_is_what_the_code_does() -> None:
    text = TEXTS[GATEWAY_PAGE]
    assert (
        runtimes.PROVIDERS["claude_code"]["anthropic"] == "ANTHROPIC_API_KEY"
        and "`x-api-key`" in text
    )
    assert runtimes.PROVIDERS["claude_code"]["anthropic-bearer"] == "ANTHROPIC_AUTH_TOKEN"
    assert "`Authorization`" in text
    assert runtimes.PROVIDERS["opencode"]["openai-compatible"] == "OPENARTIFACT_GATEWAY_KEY"
    assert "{env:OPENARTIFACT_GATEWAY_KEY}" in text
    assert all(runtimes.GATEWAY_PROVIDERS[r] for r in runtimes.EXTERNAL_RUNTIMES)
    for provider in ("anthropic-bearer", "openai-compatible"):
        assert provider in text and provider in TEXTS["agents-external"]
    en = i18n()
    assert "OpenAI-compatible" in en["agents.runtime.provider_openai_compatible"]
    assert "Anthropic interface, bearer token" in en["agents.runtime.provider_anthropic_bearer"]
    for word in (
        en["agents.runtime.provider_openai_compatible"],
        en["agents.runtime.provider_anthropic_bearer"],
    ):
        assert word.split(" (")[0].lower().replace(",", "") in text.lower().replace(",", ""), word


def test_the_messages_of_the_gateway_page_are_the_ones_the_application_gives(
    api: TestClient,
) -> None:
    from tests.test_external_node import GATEWAY_MODEL, _limits, _node
    from tests.test_external_service import StandIn

    lacking: dict[str, Any] = {
        "runtime": "opencode",
        "ext_provider": "openai-compatible",
        "push": False,
    }
    assert "\n".join(runtimes.runtime_problems(lacking, complete=True)) == expected(
        GATEWAY_PAGE, "err-gateway-missing"
    )
    with pytest.raises(
        ValueError,
        match="The model at the gateway is a name such as ai-hub/model-name, without spaces",
    ) as refused:
        AgentConfig(**{**lacking, "model": "ai hub/x"})
    assert expected(GATEWAY_PAGE, "err-gateway-model") in str(refused.value)
    problems = runtimes.runtime_problems(
        {"runtime": "opencode", "ext_provider": "openai-compatible", "model": "a b"}
    )
    assert problems == [expected(GATEWAY_PAGE, "err-gateway-model")]
    import asyncio

    from openartifact.engine.context import RunView
    from openartifact.engine.executors import _agent
    from tests.test_external_node import VIEW

    node = _node(
        {
            "runtime": "opencode",
            "ext_provider": "openai-compatible",
            "ext_gateway": "http://litellm:4000/v1",
            "model": GATEWAY_MODEL,
            "ext_secret": "ANTHROPIC_KEY",
        }
    )
    dry = RunView(VIEW.context, VIEW.index, dry_run=True)
    result = asyncio.run(_agent(node, _limits(StandIn()), dry))
    assert result.reason == expected(GATEWAY_PAGE, "dry-gateway")


# ── OpenCode through a provider that is maintained in the application (ADR-184, increment 4) ──


def test_the_maintained_provider_example_is_an_agent_the_application_accepts_and_the_config_is_the_one_it_builds() -> (
    None
):
    from openartifact.agents.external.adapter import AgentTask
    from openartifact.agents.external.opencode import OpenCodeAdapter
    from tests.test_external_maintained_provider import _agent_of, _provider

    settings = json.loads(block(GATEWAY_PAGE, expected="maintained-opencode-settings").text)
    config = AgentConfig(**settings)
    assert config.provider_id == settings["provider_id"] and config.ext_provider is None
    assert runtimes.runtime_problems(settings, complete=True) == []
    # the application freezes the provider and the interface of OpenCode with the agent ...
    provider = _provider(settings["provider_id"], settings["model"])
    frozen = freeze(_agent_of(settings), {"agent_id": "a1"}, {provider.id: provider})
    assert (frozen["settings"]["provider_id"], frozen["interface"]) == (provider.id, "openai_chat")
    assert (
        frozen["provider"]["name"] == "LiteLLM" and frozen["settings"]["model"] == settings["model"]
    )
    # ... and gives OpenCode the configuration of the page, with the token of the run as the only key
    token = "oar_" + "T" * 43
    spec = OpenCodeAdapter().build(
        AgentTask(
            "p",
            model=settings["model"],
            provider=runtimes.RELAY_PROVIDER["opencode"],
            relay=True,
        ),
        model_key=token,
    )
    order = json.loads(spec.context_json)
    built = json.loads(order["cli"]["env"]["OPENCODE_CONFIG_CONTENT"])
    page = json.loads(block(GATEWAY_PAGE, expected="maintained-opencode-config").text)
    assert {key: built[key] for key in page} == page
    assert token not in json.dumps(order) and "litellm" not in json.dumps(order)
    assert (
        order["cli"]["env"].get("OPENARTIFACT_GATEWAY_KEY") is None
    )  # the key variable is set by the job script from the token, not by the order


def test_the_messages_of_the_maintained_provider_are_the_ones_the_application_gives() -> None:
    import asyncio

    from tests.test_external_maintained_provider import _limits, _node
    from tests.test_external_service import StandIn

    settings = json.loads(block(GATEWAY_PAGE, expected="maintained-opencode-settings").text)
    both = {**settings, "ext_gateway": "http://litellm:4000/v1"}
    assert runtimes.runtime_problems(both) == [expected(GATEWAY_PAGE, "err-maintained-exclusive")]
    assert expected(GATEWAY_PAGE, "err-maintained-relay-off") == external_runner.RELAY_OFF
    from openartifact.engine.context import RunView
    from openartifact.engine.executors import _agent
    from tests.test_external_node import VIEW

    dry = RunView(VIEW.context, VIEW.index, dry_run=True)
    result = asyncio.run(_agent(_node(), _limits(StandIn()), dry))
    assert result.reason == expected(GATEWAY_PAGE, "dry-maintained")


def test_the_claude_code_example_is_an_agent_the_application_accepts_and_the_environment_is_the_one_it_builds() -> (
    None
):
    from openartifact.agents.external.adapter import AgentTask
    from openartifact.agents.external.claude_code import ClaudeCodeAdapter
    from tests.test_external_maintained_provider import _agent_of, _provider

    settings = json.loads(block(GATEWAY_PAGE, expected="maintained-claude-settings").text)
    config = AgentConfig(**settings)
    assert config.provider_id == settings["provider_id"] and config.ext_provider is None
    assert runtimes.runtime_problems(settings, complete=True) == []
    # the application freezes the provider and the interface of Claude Code with the agent: the Anthropic Messages interface the provider states ...
    messages = {
        "anthropic_messages": {"base_url": "http://litellm:4000", "key_header": "x-api-key"}
    }
    provider = _provider(settings["provider_id"], settings["model"], interfaces=messages)
    frozen = freeze(_agent_of(settings), {"agent_id": "a1"}, {provider.id: provider})
    assert frozen["error"] is None, frozen["error"]
    assert (frozen["settings"]["provider_id"], frozen["interface"]) == (
        provider.id,
        "anthropic_messages",
    )
    # ... and gives Claude Code the environment of the page, with the token of the run as the only key
    token = "oar_" + "T" * 43
    spec = ClaudeCodeAdapter().build(
        AgentTask(
            "p",
            model=settings["model"],
            provider=runtimes.RELAY_PROVIDER["claude_code"],
            relay=True,
        ),
        model_key=token,
    )
    order = json.loads(spec.context_json)
    env = order["cli"]["env"]
    page = json.loads(block(GATEWAY_PAGE, expected="maintained-claude-env").text)
    assert {key: env[key] for key in page} == page
    # nothing else of the environment names a model or a server: what is left is what every run of Claude Code has
    assert set(env) - set(page) == {
        "DISABLE_AUTOUPDATER",
        "DISABLE_UPDATES",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
    }
    # the token is the bearer credential and the other variable is not set; the page says both
    assert order["cli"]["key_env"] == "ANTHROPIC_AUTH_TOKEN" and "ANTHROPIC_API_KEY" not in env
    text = TEXTS[GATEWAY_PAGE]
    assert "`ANTHROPIC_AUTH_TOKEN`" in text and "`ANTHROPIC_API_KEY` is not set" in text
    assert token not in json.dumps(order) and "litellm" not in json.dumps(order)


def test_the_messages_of_the_claude_code_provider_are_the_ones_the_application_gives() -> None:
    import asyncio

    from openartifact.engine.context import RunView
    from openartifact.engine.executors import _agent
    from tests.test_external_maintained_provider import (
        MAINTAINED,
        PROVIDERS,
        _claude_node,
        _frozen,
        _limits,
    )
    from tests.test_external_node import VIEW
    from tests.test_external_service import StandIn

    settings = json.loads(block(GATEWAY_PAGE, expected="maintained-claude-settings").text)
    # a provider that offers OpenAI chat only, named LiteLLM as on the page
    only_openai = {"p1": PROVIDERS["p1"]}
    refused = _frozen({"runtime": "claude_code", "model": settings["model"]}, providers=only_openai)
    assert refused["error"] == expected(GATEWAY_PAGE, "err-maintained-claude-interface")
    assert settings["model"] == MAINTAINED["model"]
    dry = RunView(VIEW.context, VIEW.index, dry_run=True)
    result = asyncio.run(_agent(_claude_node(), _limits(StandIn(), ""), dry))
    assert result.reason == expected(GATEWAY_PAGE, "dry-maintained-claude")


def test_the_relay_example_is_what_the_step_of_a_run_through_the_relay_holds() -> None:
    """The step of the page: the provider of the run and the counters the owner of the tokens kept, as the engine writes them into the detail."""
    import asyncio
    import shutil
    import socket
    import tempfile

    from openartifact.engine.context import RunView
    from openartifact.engine.executors import _agent
    from openartifact.relay import tokens
    from tests.test_external_maintained_provider import (
        MAINTAINED,
        MODEL,
        PONG,
        VERSION,
        _agent_of,
        _limits,
        _provider,
    )
    from tests.test_external_node import VIEW
    from tests.test_external_service import StandIn, _ok

    page = json.loads(block(GATEWAY_PAGE, expected="relay-step-detail").text)
    pid = page["provider"]["id"]
    config = {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"}
    node = {
        "id": "n1node-0000-0000",
        "name": "Code",
        "kind": "agent",
        "config": config,
        "agent": freeze(
            _agent_of({**MAINTAINED, "provider_id": pid}), config, {pid: _provider(pid, MODEL)}
        ),
    }

    class TheRunOfThePage(StandIn):
        async def run(self, job: Any) -> Any:
            self.jobs.append(job)
            owner = tokens.registry
            record = owner.lookup(job.env["AGENT_MODEL_KEY"])
            assert record is not None
            counted = page["relay"]
            limits = {
                "per_token_in_flight": 4,
                "total_in_flight": 16,
                "per_minute": 120,
                "per_run": 5000,
            }
            for _ in range(counted["requests"]):
                assert owner.admit(record, **limits) is None
                owner.finish(record)
            owner.count_in(record, counted["bytes_in"])
            owner.count_out(record, counted["bytes_out"])
            for _ in range(counted["refused"]):
                owner.refuse(record, limit=20)
            return _ok(VERSION + PONG)

    folder = tempfile.mkdtemp(
        prefix="oa-hb-", dir="/tmp"
    )  # a short path: a Unix socket path has at most 107 bytes
    try:
        with socket.socket(socket.AF_UNIX) as made:  # what the application makes when it starts
            made.bind(f"{folder}/relay.sock")
            view = RunView(
                VIEW.context, VIEW.index, execution_id="11111111-aaaa-bbbb-cccc-000000000001"
            )
            result = asyncio.run(
                _agent(node, _limits(TheRunOfThePage(), f"{folder}/relay.sock"), view)
            )
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    assert result.outcome == "pass", result.reason
    assert {key: (result.detail or {})[key] for key in page} == page
    # the page says what the line is made of: numbers only
    assert set(page["relay"]) == {"requests", "refused", "bytes_in", "bytes_out"}
    assert not [k for k in page["relay"] if not isinstance(page["relay"][k], int)]
    text = TEXTS[GATEWAY_PAGE]
    assert (
        "`relay.refused`" in text and "20 times" in text
    )  # the security event and the revocation of 5.3
    from openartifact.relay.tokens import MAX_REFUSALS

    assert MAX_REFUSALS == 20


# ── the messages and the chapter ─────────────────────────────────────

PLACEHOLDER = re.compile(r"(?<![A-Za-z])(?:NAME|N|M|P|X|HOST)(?![A-Za-z])|\.\.\.")


def source_text() -> str:
    """Everything the application can say: its Python, manifests, templates, scripts and language file."""
    parts = []
    for folder in ("openartifact", "openartifact_core"):
        for path in (ROOT / folder).rglob("*"):
            if path.suffix in {".py", ".yaml", ".json", ".js", ".html"} and path.is_file():
                parts.append(path.read_text(encoding="utf-8", errors="ignore"))
    return "\n".join(parts)


def table_messages(text: str) -> list[str]:
    """The first column of the tables of the page: the messages, written in backticks."""
    found = []
    for line in text.split("\n"):
        if line.startswith("| `"):
            cell = line.split("|")[1].strip()
            found += [m for m in cell.split("`")[1::2] if m not in {",", "or"}]
    return found


def test_every_message_the_mistakes_page_lists_is_said_by_the_application_or_proven_on_a_page() -> (
    None
):
    page = TEXTS["agents-mistakes"]
    proven = "\n".join(
        b.text
        for path in sorted(HANDBOOK.glob("*.md"))
        for b in parse_blocks(split_front_matter(path.read_text(encoding="utf-8"))[1])
        if "expected" in b.attrs or "expected-error" in b.attrs
    )  # the outputs that the tests of the pages ran
    code = source_text()
    messages = table_messages(page)
    assert len(messages) >= 20
    for message in messages:
        if message.startswith(
            "HTTP "
        ):  # the texts of the statuses are proven in the tests of the provider chapter
            status = int(message.split()[1].rstrip(":"))
            assert status in _STATUS_TEXT or status == 429, message
            continue
        pieces = [p.strip(" :'\"()").removeprefix("Note: ") for p in PLACEHOLDER.split(message)]
        pattern = ".+?".join(re.escape(p) for p in pieces if p)
        literal = max(pieces, key=len)
        assert len(literal) >= 8, message
        assert re.search(pattern, proven) or literal in code, (message, pattern)


def test_every_limit_of_the_limits_table_is_a_limit_of_the_code() -> None:
    from openartifact.agents.loop import TOOL_CALL_SECONDS
    from openartifact.engine.context import NODE_OUTPUT_LIMIT_BYTES
    from openartifact.engine.results import FileLimits

    page = TEXTS["agents-mistakes"]
    assert agent_schemas.MAX_AGENTS == 500 and "| Agents | 500 |" in page
    assert (agent_schemas.NAME_MAX, agent_schemas.DESCRIPTION_MAX) == (100, 2000)
    assert agent_schemas.MAX_INPUTS == 30 and field_schema.MAX_FIELDS == 30
    assert NODE_OUTPUT_LIMIT_BYTES == 4096 and "| Output kept in the run context | 4 KiB " in page
    assert FileLimits.max_file_bytes == 1024 * 1024 and "up to 1 MiB" in page
    assert TOOL_CALL_SECONDS == 300.0
    manifest = (ROOT / "openartifact/graph/nodes/agent.yaml").read_text()
    for fragment in (
        "maximum: 500",
        "maximum: 1800",
        "minimum: 1000",
        "maximum: 10000000",
        "maximum: 4",
        "maximum: 300",
        "maximum: 200",
        "maximum: 3600",
    ):
        assert fragment in manifest, fragment


def test_the_chapter_page_names_every_page_of_the_chapter_and_the_index_lists_them() -> None:
    chapter = TEXTS["agents"]
    for name in PAGES:
        if name != "agents":
            assert f"({name}.md)" in chapter, name
    index = (HANDBOOK / "index.md").read_text(encoding="utf-8")
    section = index.split("## 11 Agents and artificial intelligence")[1].split("\n## ")[0]
    for name in PAGES:
        assert f"({name}.md)" in section, name
    # the index lists only the link; the chapter page describes the page
    for line in section.strip().split("\n"):
        assert re.fullmatch(r"- \[[^\]]+\]\([a-z0-9-]+\.md\)", line), line
    task_index = (HANDBOOK / "task-index.md").read_text(encoding="utf-8")
    assert "[Agents and artificial intelligence](agents.md)" in task_index
