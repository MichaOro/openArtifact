"""In the browser: the Runtimes section of Settings > Run limits and the runtime of an agent (ADR-116, addendum 2).

The test server has no runner (``OPENARTIFACT_CODE_RUNTIME=unsandboxed``), so the page's own answer is "cannot install here, and why". The
buttons that need a runner are tested against a faked ``/api/settings/runtimes``: the page only shows what the server says, and the
server's side (the pinned version, one install at a time) is tested in ``tests/test_runtimes_api.py``.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
from playwright.sync_api import Page, Route, expect

from tests.e2e.helpers import add_setting, eventually, pick_node
from tests.e2e.test_agents import _agent, _option, _tab, agents_url, api, llm, signed_in

__all__ = ["agents_url", "api", "llm", "signed_in"]


def _row(runtime: str, **extra: Any) -> dict[str, Any]:
    labels = {
        "claude_code": ("Claude Code", "claude-code", "2.1.326"),
        "opencode": ("OpenCode", "opencode", "1.19.6"),
    }
    label, cli, pinned = labels[runtime]
    return {
        "runtime": runtime,
        "label": label,
        "cli": cli,
        "installed": None,
        "previous": None,
        "pinned": pinned,
        "state": "not_installed",
        "can_install": True,
        "reason": None,
        "reason_code": None,
        "can_rollback": False,
        "installing": False,
        **extra,
    }


def _fake(page: Page, rows: list[dict[str, Any]], *, on_post: Any = None) -> list[str]:
    """Answer the runtimes endpoint with ``rows``; a POST is recorded and answered by ``on_post(runtime, path)``."""
    posts: list[str] = []

    def handle(route: Route) -> None:
        request = route.request
        if request.method == "GET":
            route.fulfill(json=rows)
            return
        posts.append(request.url.split("/api/settings/runtimes/")[1])
        route.fulfill(json=on_post(request.url))

    page.route("**/api/settings/runtimes**", handle)
    return posts


def test_without_a_runner_the_rows_say_why_nothing_can_be_installed(
    signed_in: Page, agents_url: str
) -> None:
    page = signed_in
    page.goto(f"{agents_url}/settings/run-limits")
    section = page.locator("[data-runtimes]")
    expect(section.get_by_role("heading", name="Runtimes")).to_be_visible()
    expect(section.locator("[data-runtime]")).to_have_count(2)
    claude = section.locator('[data-runtime="claude_code"]')
    expect(claude).to_contain_text("Not installed")
    expect(claude.locator("[data-install]")).to_be_disabled()
    expect(claude.locator("[data-reason]")).to_contain_text("OPENARTIFACT_CODE_RUNTIME")
    expect(section.locator('[data-runtime="opencode"] [data-rollback]')).to_have_count(0)


def test_the_install_button_follows_the_pinned_version_and_the_outcome_is_shown(
    signed_in: Page, agents_url: str
) -> None:
    page = signed_in
    done = _row(
        "claude_code",
        installed="2.1.326",
        state="up_to_date",
        can_install=False,
        previous="2.1.300",
        can_rollback=True,
    )
    posts = _fake(
        page,
        [
            _row("claude_code"),
            _row("opencode", installed="1.19.6", state="up_to_date", can_install=False),
        ],
        on_post=lambda url: {"ok": True, "error": None, "runtime": done},
    )
    page.goto(f"{agents_url}/settings/run-limits")
    claude = page.locator('[data-runtime="claude_code"]')
    install = claude.locator("[data-install]")
    expect(install).to_have_text("Install")
    expect(install).to_be_enabled()
    expect(page.locator('[data-runtime="opencode"] [data-install]')).to_have_text(
        "Up to date: 1.19.6"
    )
    expect(page.locator('[data-runtime="opencode"] [data-install]')).to_be_disabled()
    install.click()
    expect(claude.locator("[data-outcome]")).to_have_text("Done: version 2.1.326 is in use.")
    assert posts == ["claude_code/install"]
    expect(install).to_have_text("Up to date: 2.1.326")
    expect(install).to_be_disabled()
    expect(claude.locator("[data-rollback]")).to_have_text("Back to previous version 2.1.300")
    expect(claude.locator("[data-rollback]")).to_be_enabled()


def test_an_older_installed_version_offers_the_update_and_a_failed_install_shows_its_reason(
    signed_in: Page, agents_url: str
) -> None:
    page = signed_in
    old = _row("claude_code", installed="2.1.300", state="update_available")
    failure = {"ok": False, "error": "The signature of the manifest does not match", "runtime": old}
    _fake(page, [old, _row("opencode")], on_post=lambda url: failure)
    page.goto(f"{agents_url}/settings/run-limits")
    claude = page.locator('[data-runtime="claude_code"]')
    expect(claude).to_contain_text("Installed 2.1.300, update available: 2.1.326")
    expect(claude.locator("[data-install]")).to_have_text("Update to 2.1.326")
    claude.locator("[data-install]").click()
    expect(claude.locator("[data-outcome]")).to_have_text(
        "Failed: The signature of the manifest does not match"
    )
    expect(claude.locator("[data-install]")).to_have_text("Update to 2.1.326")


def test_a_row_that_cannot_install_names_the_setting_and_its_button_is_off(
    signed_in: Page, agents_url: str
) -> None:
    page = signed_in
    blocked = {"can_install": False, "reason": "network off", "reason_code": "network_off"}
    _fake(page, [_row("claude_code", **blocked), _row("opencode", **blocked)])
    page.goto(f"{agents_url}/settings/run-limits")
    claude = page.locator('[data-runtime="claude_code"]')
    expect(claude.locator("[data-install]")).to_be_disabled()
    expect(claude.locator("[data-reason]")).to_contain_text(
        "OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED=true"
    )


def test_an_agent_with_the_runtime_claude_code_is_saved_without_the_settings_of_the_internal_one(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    agent = api.post(
        "/api/agents", json={"name": "Coder", "draft": {"user_prompt": "Fix it"}}
    ).json()
    page = signed_in
    _fake(page, [_row("claude_code"), _row("opencode")])
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _option(editor, "limits")
    _tab(editor, "Runtime & Limits")
    runtime = editor.get_by_label("Runtime", exact=True)
    expect(runtime).to_have_value("internal")
    expect(editor.locator('[data-settings="model"]')).to_be_visible()
    runtime.select_option("claude_code")
    # the card of the internal provider and limits goes, the external settings every run needs are there at once
    expect(editor.locator('[data-settings="model"]')).to_be_hidden()
    expect(editor.locator('[data-settings="limits"]')).to_be_hidden()
    expect(editor.get_by_label("Provider", exact=True)).to_be_visible()
    expect(editor.get_by_label("Secret of the model key", exact=True)).to_be_visible()
    # Claude Code is not installed: the notice says so and links to the settings page
    notice = editor.locator("[data-runtime-notice]")
    expect(notice).to_contain_text("Claude Code is not installed yet.")
    expect(notice.get_by_role("link", name="Install it in Settings")).to_have_attribute(
        "href", "/settings/run-limits"
    )
    editor.get_by_label("Provider", exact=True).select_option("anthropic")
    editor.get_by_role("combobox", name="Model", exact=True).fill("sonnet")
    editor.get_by_label("Secret of the model key", exact=True).select_option("")
    editor.locator('[data-settings="runtime"] [data-settings-add]').click()
    page.get_by_role("menuitem", name="Push the new branch").click()
    editor.get_by_label("Push the new branch", exact=True).select_option("no")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["runtime"], stored["ext_provider"], stored["model"], stored["push"]) == (
        "claude_code",
        "anthropic",
        "sonnet",
        False,
    )
    assert (
        stored["provider_id"] is None
        and stored["temperature"] is None
        and stored["max_iterations"] is None
    )
    assert api.get("/api/agents").json()[0]["runtime"] == "claude_code"
    page.reload()
    editor = page.locator("[data-agent-editor]")
    expect(
        editor.locator("[data-ag-tabs]").get_by_role("tab", name="Runtime & Limits")
    ).to_be_visible()  # an external runtime needs no switch
    _tab(editor, "Runtime & Limits")
    expect(editor.get_by_label("Runtime", exact=True)).to_have_value("claude_code")
    expect(editor.get_by_label("Provider", exact=True)).to_have_value("anthropic")


def test_an_update_available_is_no_notice_and_the_publish_says_what_is_missing(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    agent = api.post(
        "/api/agents",
        json={
            "name": "Free",
            "draft": {
                "user_prompt": "Say pong",
                "runtime": "opencode",
                "ext_provider": "opencode",
                "push": False,
            },
        },
    ).json()
    page = signed_in
    _fake(
        page, [_row("claude_code"), _row("opencode", installed="1.19.0", state="update_available")]
    )
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    expect(editor.get_by_label("Runtime", exact=True)).to_have_value("opencode")
    expect(
        editor.locator("[data-runtime-notice]")
    ).to_be_hidden()  # an update is no warning, only "not installed" is
    # the free model of OpenCode needs no secret: the draft can be published as it is
    assert api.get(f"/api/agents/{agent['id']}").json()["problems"] == []
    editor.locator("[data-publish]").click()
    expect(editor.locator("[data-fact-version]")).to_contain_text("v1")
    published = json.loads(json.dumps(api.get(f"/api/agents/{agent['id']}").json()["published"]))
    assert published["runtime"] == "opencode" and published["ext_secret"] is None


def test_a_node_overrides_the_runtime_and_a_setting_of_the_external_one_through_its_settings_window(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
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

    expect(inspector.locator('.ov[data-setting="runtime"]')).to_have_count(
        0
    )  # the agent's own runtime is inherited
    add_setting(page, "Runtime")
    runtime = inspector.locator('.ov[data-setting="runtime"]')
    runtime.get_by_label("Runtime", exact=True).select_option("opencode")
    eventually(lambda: stored().get("runtime"), "opencode")
    expect(runtime).to_have_attribute("data-state", "overridden")
    expect(runtime.locator(".ov__value")).to_contain_text("internal")
    # an external setting of the node is an override like any other (what must fit is checked when a run freezes the node, test_agent_runtimes.py)
    add_setting(page, "Repository")
    repo = inspector.locator('.ov[data-setting="repo"]')
    repo.get_by_label("Repository", exact=True).fill("https://github.com/acme/site")
    repo.get_by_label("Repository", exact=True).press("Enter")
    eventually(lambda: stored().get("repo"), "https://github.com/acme/site")
