"""The error kind of a node result in the browser (ADR-112): the flag on a failed step, the mock tab, the list of words in a Switch, the agent setting *On limit*.

What a keyword means and how every node maps its failures is the server's and is tested in tests/test_error_kinds.py; here are the narrow
things a person sees."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.agent_support import FakeLlm, completion
from tests.e2e.helpers import eventually, execution_of, flow_url, run_started
from tests.e2e.test_agents import (
    _add_setting,
    _agent,
    _option,
    _provider,
    _tab,
    agents_url,
    api,
    llm,
    signed_in,
)
from tests.e2e.test_dry_run_tab import DIALOG
from tests.helpers import graph_url, if_config, kind_of, node, post

__all__ = ["agents_url", "api", "llm", "signed_in"]  # the fixtures of the agent tests, used by name

FORMAT = [{"name": "passed", "type": "boolean", "required": True, "description": "Did it pass?"}]


def _branching(
    api: httpx.Client, agent: dict[str, Any], kind: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """trigger -> agent "Ask" (answer format) -> On Fail -> If "Why" (`${(Ask).error_kind}` is `kind`) -> Edit Fields "Route" -> Output.
    Returns the pipeline and the action definition."""
    from tests.helpers import build_pipeline, connect, link

    action = post(api, "/api/actions", name="Review")
    trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for edge in api.get(graph_url(action)).json()["edges"]:
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    ask = node(
        api,
        action,
        "agent",
        name="Ask",
        config={"agent_id": agent["id"], "inputs": "ticket = T-1", "answer_format": FORMAT},
    )
    why = node(
        api,
        action,
        "if",
        name="Why",
        config=if_config("${(Ask).error_kind}", "equals", kind),
    )
    matched = node(api, action, "set", name="Matched", config={"fields": "route = matched"})
    other = node(api, action, "set", name="Other", config={"fields": "route = other"})
    connect(api, action, trigger, "out", ask, "in")
    connect(api, action, ask, "pass", output, "pass")
    connect(api, action, ask, "fail", why, "in")
    connect(api, action, why, "pass", matched, "in")
    connect(api, action, why, "not_pass", other, "in")
    connect(api, action, matched, "pass", output, "pass")
    connect(api, action, other, "pass", output, "pass")
    places = {
        "Trigger": (40, 40),
        "Ask": (320, 40),
        "Why": (620, 40),
        "Matched": (320, 260),
        "Other": (620, 260),
    }
    for found in api.get(graph_url(action)).json()[
        "nodes"
    ]:  # the builders put them all at 0, 0: lay them out so none covers another
        x, y = places.get(found["name"], (940, 40))
        api.patch(
            f"{graph_url(action)}/nodes/{found['id']}", json={"x": x, "y": y}
        ).raise_for_status()
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], action)
    return pipeline, action


def test_a_failed_agent_step_shows_its_keyword_and_the_if_on_it_takes_the_way(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    """An agent that answers in text although its answer format asks for the report tool fails with `result_missing`; an If on
    `${(Ask).error_kind}` takes the way of that word (asserted by what the way set), and the step carries it as a quiet flag."""
    _provider(api, llm)
    agent = _agent(api)
    pipeline, _ = _branching(api, agent, "result_missing")
    llm.script = [(200, completion("Looks fine.")), (200, completion("Really, fine."))]
    task = api.post("/api/tasks", json={"title": "T", "status": "backlog"}).json()
    run_started(api, task, pipeline)
    run = execution_of(api, task)
    stored = api.get(f"/api/tasks/{task['id']}/executions/{run['id']}").json()
    assert stored["context"]["nodes"]["Ask"]["error_kind"] == "result_missing"
    assert stored["context"]["vars"] == {"route": "matched"}, "the If read the keyword as text"
    page = signed_in
    page.goto(f"{flow_url(agents_url, task, run)}?visit=1")
    page.locator(".ge-node--agent").first.click()
    flag = page.locator("[data-step-error-kind]:visible").first
    expect(flag).to_have_text("No result")
    expect(flag).to_have_attribute("title", "Error kind: result_missing")
    expect(page.locator("[data-step-error-kind]:visible")).to_have_count(
        1
    )  # a step that passed has none


def test_the_switch_offers_the_words_for_a_case_on_the_error_kind_only(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    """The conditions of an If are one setting with a tree since card #450 (the words come back with its dialog, card #451); the cases of a Switch are
    fields of their own and offer them as before."""
    _provider(api, llm)
    _, action = _branching(api, _agent(api), "result_missing")
    node(
        api,
        action,
        "switch",
        name="Route",
        config={"value": "${(Ask).error_kind}", "case_1": "timeout"},
        x=940,
        y=260,
    )
    page = signed_in
    page.goto(f"{agents_url}/actions/{action['slug']}")
    page.locator(".ge-node--switch").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator(DIALOG)
    expect(dialog).to_be_visible()
    value = dialog.get_by_label("Compare with").first
    value.focus()
    expect(value).to_have_attribute("list", "error-kinds-list")
    options = page.locator("#error-kinds-list option")
    expect(options).to_have_count(16)  # limit_reached, card #237
    values = [options.nth(i).get_attribute("value") for i in range(16)]
    assert {"result_missing", "result_invalid", "timeout", "not_found", "unknown"} <= set(values)
    value.fill("something_else")  # free text stays possible
    expect(value).to_have_value("something_else")
    # another comparison is no error kind: no list is joined to its value
    left = dialog.get_by_label("Value", exact=True).first
    left.fill("${(Ask).output}")
    left.blur()
    route = next(n for n in api.get(graph_url(action)).json()["nodes"] if n["name"] == "Route")

    def stored() -> Any:
        found = next(
            n for n in api.get(graph_url(action)).json()["nodes"] if n["id"] == route["id"]
        )
        return found["config"]["value"]

    eventually(stored, "${(Ask).output}")
    value.blur()
    value.focus()
    expect(value).not_to_have_attribute("list", "error-kinds-list")


def test_a_failing_mock_names_its_error_kind_and_a_passing_one_has_no_such_field(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    _provider(api, llm)
    _, action = _branching(api, _agent(api), "result_missing")
    ask = next(n for n in api.get(graph_url(action)).json()["nodes"] if n["name"] == "Ask")
    page = signed_in
    page.goto(f"{agents_url}/actions/{action['slug']}")
    page.locator(".ge-node--agent").first.dblclick(position={"x": 30, "y": 5})
    dialog = page.locator(DIALOG)
    dialog.get_by_role("tab", name="Mock").click()
    panel = dialog.locator("[data-mock-panel]")
    kind = panel.get_by_label("Error kind")
    expect(kind).to_be_hidden()  # a mock that passes has no failure to name
    panel.get_by_label("Outcome").select_option("fail")
    expect(kind).to_be_visible()

    def stored() -> Any:
        return next(n for n in api.get(graph_url(action)).json()["nodes"] if n["id"] == ask["id"])[
            "mock"
        ]

    kind.select_option(label="Timeout")
    eventually(lambda: (stored() or {}).get("error_kind"), "timeout")
    assert stored()["outcome"] == "fail"
    panel.get_by_label("Outcome").select_option("pass")
    expect(kind).to_be_hidden()
    eventually(lambda: stored()["outcome"], "pass")
    assert "error_kind" not in stored(), "a pass has no failure to name"


def test_the_agent_page_sets_on_limit_and_keeps_it_with_the_draft(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """*On limit* follows the rule of every optional setting of the agent (ADR-046, ADR-112): added and not chosen yet it is **not set** (the first choice is
    the empty "Default (Wrap up)"), so the default, today's behaviour, applies; only a chosen value is saved. The same rule tests/e2e/test_agents.py asserts for
    the number settings (an added, empty one is not stored)."""
    agent = api.post(
        "/api/agents", json={"name": "Reviewer", "draft": {"user_prompt": "Review it."}}
    ).json()
    page = signed_in
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _option(editor, "limits")
    _tab(editor, "Runtime & Limits")
    limits = editor.locator('[data-settings="limits"]')
    _add_setting(editor, "limits", "On limit")
    select = limits.get_by_label("On limit", exact=True)
    expect(select).to_have_value(
        ""
    )  # added and not chosen yet: not set, so the default (Wrap up, as today) applies
    expect(select.locator("option").first).to_have_text("Default (Wrap up)")
    select.select_option(label="Fail")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    assert api.get(f"/api/agents/{agent['id']}").json()["draft"]["on_limit"] == "fail"
    page.reload()
    _tab(editor, "Runtime & Limits")
    expect(
        editor.locator('[data-settings="limits"]').get_by_label("On limit", exact=True)
    ).to_have_value("fail")
