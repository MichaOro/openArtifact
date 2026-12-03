"""Where a setting takes its text from (ADR-116, addendum 3): the repository and the base branch of an external agent are chosen as none, a fixed
value or a card field, in the agent editor and in the node's settings window. A card field is stored as ``${card.NAME}``; what is stored today
(an address, a reference typed by hand) reads back as the right choice."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import add_setting, eventually, pick_node
from tests.e2e.test_agents import _add_setting, _agent, _tab, agents_url, api, llm, signed_in

__all__ = ["agents_url", "api", "llm", "signed_in"]

FIELDS = [
    {"name": "repository", "label": "Repository", "kind": "text", "max_length": 200},
    {"name": "mco", "label": "MCO", "kind": "text", "max_length": 100},
]


def test_the_agent_editor_stores_a_card_field_as_a_reference_and_reads_it_back(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    api.put("/api/artifact-fields", json={"fields": FIELDS}).raise_for_status()
    agent = api.post(
        "/api/agents",
        json={
            "name": "Coder",
            "draft": {
                "user_prompt": "Review it",
                "runtime": "claude_code",
                "ext_provider": "anthropic",
            },
        },
    ).json()
    page = signed_in
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    _add_setting(editor, "runtime", "Repository")
    repository = editor.locator('[data-setting="repo"]')
    expect(repository.get_by_label("Source of Repository")).to_have_value("none")
    repository.get_by_label("Source of Repository").select_option("card")
    options = repository.get_by_label("Card field for Repository").locator("option")
    expect(options).to_have_text(["Choose a field", "Repository (repository)", "MCO (mco)"])
    repository.get_by_label("Card field for Repository").select_option("mco")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    assert api.get(f"/api/agents/{agent['id']}").json()["draft"]["repo"] == "${card.mco}"

    page.reload()
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    repository = editor.locator('[data-setting="repo"]')
    expect(repository.get_by_label("Source of Repository")).to_have_value("card")
    expect(repository.get_by_label("Card field for Repository")).to_have_value("mco")


def test_a_fixed_address_and_a_reference_typed_by_hand_read_back_as_a_fixed_value(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    api.put("/api/artifact-fields", json={"fields": FIELDS}).raise_for_status()
    agent = api.post(
        "/api/agents",
        json={
            "name": "Coder",
            "draft": {
                "user_prompt": "Review it",
                "runtime": "claude_code",
                "ext_provider": "anthropic",
                "repo": "https://github.com/${card.mco}/site",
                "base": "release",
                "push": False,
            },
        },
    ).json()
    page = signed_in
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    repository = editor.locator('[data-setting="repo"]')
    expect(repository.get_by_label("Source of Repository")).to_have_value("fixed")
    expect(repository.get_by_label("Repository", exact=True)).to_have_value(
        "https://github.com/${card.mco}/site"
    )
    base = editor.locator('[data-setting="base"]')
    expect(base.get_by_label("Source of Base branch")).to_have_value("fixed")
    # switching to none stores nothing for the setting
    repository.get_by_label("Source of Repository").select_option("none")
    expect(repository.get_by_label("Repository", exact=True)).to_be_hidden()
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    assert api.get(f"/api/agents/{agent['id']}").json()["draft"]["repo"] is None


def test_a_node_stores_a_card_field_for_its_repository_through_its_settings_window(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    api.put("/api/artifact-fields", json={"fields": FIELDS}).raise_for_status()
    agent = _agent(api, user_prompt="Fix it", inputs=[])
    action = api.post("/api/actions", json={"name": "Code it"}).json()
    page = signed_in
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "agent")
    page.locator(".ge-node--agent").dblclick(position={"x": 30, "y": 5})
    inspector = page.locator(".ge-inspector")
    inspector.get_by_label("Agent", exact=True).select_option(agent["id"])

    def stored() -> dict[str, Any]:
        nodes = api.get(f"/api/actions/{action['id']}").json()["nodes"]
        return next(n for n in nodes if n["kind"] == "agent")["config"]  # type: ignore[no-any-return]

    add_setting(page, "Repository")
    repo = inspector.locator('.ov[data-setting="repo"]')
    repo.get_by_label("Source of Repository").select_option("card")
    repo.get_by_label("Card field for Repository").select_option("repository")
    eventually(lambda: stored().get("repo"), "${card.repository}")
    expect(repo).to_have_attribute("data-state", "overridden")
