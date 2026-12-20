"""The pipeline editor and the action editor do not read the providers at start: ``/api/providers`` (the model tables of every provider) is
read when an agent inspector first draws, once (static/js/editor/agent-inspector.js). The card names of a graph need the agents list alone."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import add_setting
from tests.e2e.test_agent_node_mapping import _action, _free_agent
from tests.e2e.test_agents import _provider, agents_url, api, llm, signed_in
from tests.helpers import graph_url, node, post

__all__ = [
    "agents_url",
    "api",
    "llm",
    "signed_in",
]  # the fixtures of the agent browser tests, used by name


def _watch(page: Page) -> list[str]:
    paths: list[str] = []
    page.on(
        "request",
        lambda r: (
            paths.append(r.url.split("?")[0])
            if r.url.split("?")[0].endswith("/api/providers")
            else None
        ),
    )
    return paths


def test_the_action_editor_reads_no_providers_until_an_agent_inspector_opens(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    provider = _provider(api, llm)
    agent = _free_agent(api)
    action = _action(api, agent_id=agent["id"])
    asked = _watch(signed_in)
    signed_in.goto(f"{agents_url}/actions/{action['slug']}")
    card = signed_in.locator('.ge-node[aria-label$=": Ask"]')
    expect(card).to_be_visible()
    expect(card).to_contain_text("Triage")  # the agent's name came from the agents list
    assert asked == []
    card.dblclick(position={"x": 30, "y": 5})
    dialog = signed_in.locator("#node-modal")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_label("Agent", exact=True)).to_have_value(agent["id"])
    # the override of the provider offers the providers as choices
    add_setting(signed_in, "Provider")
    override = dialog.locator('.ov[data-setting="provider_id"]')
    expect(override.locator("option", has_text=provider["name"])).to_be_attached()
    assert len(asked) == 1


def test_the_pipeline_editor_reads_no_providers_at_start(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    _provider(api, llm)
    pipeline = post(api, "/api/pipelines", name="Flow")
    node(api, pipeline, "stage", name="Stage")
    assert api.get(graph_url(pipeline)).status_code == 200
    asked = _watch(signed_in)
    signed_in.goto(f"{agents_url}/pipelines/{pipeline['slug']}")
    expect(signed_in.locator(".ge-node--stage")).to_be_visible()
    assert asked == []
