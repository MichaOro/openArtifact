"""In the browser: the Runtimes tab of Settings > Personal and the runtime of an agent (ADR-116, addendum 2).

The test server has no runner (``OPENARTIFACT_CODE_RUNTIME=unsandboxed``), so the page's own answer is "cannot install here, and why". The
buttons that need a runner are tested against a faked ``/api/settings/runtimes``: the page only shows what the server says, and the
server's side (the pinned version, one install at a time) is tested in ``tests/test_runtimes_api.py``.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from playwright.sync_api import Page, Route, expect

from tests.agent_support import FakeLlm
from tests.e2e.helpers import add_setting, choose_agent, eventually, pick_node
from tests.e2e.test_agents import _agent, _option, _provider, _tab, agents_url, api, llm, signed_in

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
    page.goto(f"{agents_url}/settings/personal#runtimes")
    section = page.locator("[data-runtimes-panel]")
    expect(page.get_by_role("tab", name="Runtimes")).to_have_attribute("aria-selected", "true")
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
    page.goto(f"{agents_url}/settings/personal#runtimes")
    claude = page.locator('[data-runtime="claude_code"]')
    install = claude.locator("[data-install]")
    expect(install).to_have_text("Install")
    expect(install).to_be_enabled()
    expect(page.locator('[data-runtime="opencode"] [data-install]')).to_have_text(
        "Up to date: 1.19.6"
    )
    expect(page.locator('[data-runtime="opencode"] [data-install]')).to_be_disabled()
    install.click()
    expect(page.locator("[data-alert]")).to_contain_text("Done: version 2.1.326 is in use.")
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
    page.goto(f"{agents_url}/settings/personal#runtimes")
    claude = page.locator('[data-runtime="claude_code"]')
    expect(claude).to_contain_text("Installed 2.1.300, update available: 2.1.326")
    expect(claude.locator("[data-install]")).to_have_text("Update to 2.1.326")
    claude.locator("[data-install]").click()
    expect(page.locator("[data-alert]")).to_contain_text(
        "Failed: The signature of the manifest does not match"
    )
    expect(claude.locator("[data-install]")).to_have_text("Update to 2.1.326")


def test_a_row_that_cannot_install_names_the_setting_and_its_button_is_off(
    signed_in: Page, agents_url: str
) -> None:
    page = signed_in
    blocked = {"can_install": False, "reason": "network off", "reason_code": "network_off"}
    _fake(page, [_row("claude_code", **blocked), _row("opencode", **blocked)])
    page.goto(f"{agents_url}/settings/personal#runtimes")
    claude = page.locator('[data-runtime="claude_code"]')
    expect(claude.locator("[data-install]")).to_be_disabled()
    expect(claude.locator("[data-reason]")).to_contain_text(
        "OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED=true"
    )


def test_the_runtimes_tab_is_the_fourth_tab_of_the_personal_page_after_the_execution_tab(
    signed_in: Page, agents_url: str
) -> None:
    page = signed_in
    _fake(page, [_row("claude_code"), _row("opencode")])
    page.goto(f"{agents_url}/settings/personal")
    tabs = page.locator("[data-st-tabs]").get_by_role("tab")
    expect(tabs).to_have_text(["General", "Data storage", "Execution", "Runtimes", "Assistant"])
    expect(tabs.nth(0)).to_have_attribute("aria-selected", "true")
    tabs.nth(2).focus()
    page.keyboard.press("ArrowRight")  # the keys of the shared tabs reach it
    expect(tabs.nth(3)).to_have_attribute("aria-selected", "true")
    assert page.url.endswith("#runtimes")
    expect(page.locator("[data-runtime]")).to_have_count(2)
    page.reload()  # the address opens the same tab again
    expect(page.get_by_role("tab", name="Runtimes")).to_have_attribute("aria-selected", "true")
    expect(page.locator("#st-panel-runtimes")).to_be_visible()
    page.get_by_role(
        "tab", name="Execution"
    ).click()  # the other tabs are unaffected: the limits show, the runtimes do not
    expect(page.locator("[data-run-limits]")).to_be_visible()
    expect(page.locator("[data-runtime-list]")).to_be_hidden()


def test_someone_who_may_not_read_the_runtimes_has_no_tab_and_the_page_still_works(
    signed_in: Page, agents_url: str
) -> None:
    page = signed_in
    page.route(
        "**/api/settings/runtimes**",
        lambda route: route.fulfill(status=403, json={"detail": "Forbidden"}),
    )
    page.goto(f"{agents_url}/settings/personal#runtimes")  # a link to the tab opens General
    expect(page.locator("[data-st-tabs]").get_by_role("tab")).to_have_text(
        ["General", "Data storage", "Execution", "Assistant"]
    )
    expect(page.get_by_role("tab", name="General")).to_have_attribute("aria-selected", "true")
    expect(page.get_by_label("Mark resolved references")).to_be_visible()
    expect(page.locator("#st-panel-runtimes")).to_be_hidden()


def test_a_row_with_a_reason_keeps_a_tooltip_on_its_focusable_disabled_button(
    signed_in: Page, agents_url: str
) -> None:
    page = signed_in
    blocked = {"can_install": False, "reason": "network off", "reason_code": "network_off"}
    _fake(
        page,
        [
            _row("claude_code", **blocked),
            _row("opencode", installed="1.19.6", state="up_to_date", can_install=False),
        ],
    )
    page.goto(f"{agents_url}/settings/personal#runtimes")
    claude = page.locator('[data-runtime="claude_code"]')
    install = claude.locator("[data-install]")
    expect(install).to_have_attribute("aria-disabled", "true")
    install.focus()  # still focusable, and the keyboard focus shows the reason
    expect(page.get_by_role("tooltip")).to_contain_text("The network for agents is off")
    expect(claude.locator("[data-reason]")).to_contain_text("The network for agents is off")
    expect(claude.locator(".card-label")).to_have_attribute("data-state", "not_installed")
    # an up-to-date row is off without a reason: a plain disabled button, no tooltip, no line
    done = page.locator('[data-runtime="opencode"]')
    expect(done.locator("[data-install]")).to_be_disabled()
    expect(done.locator("[data-reason]")).to_have_count(0)
    expect(done.locator(".card-label")).to_have_attribute("data-state", "up_to_date")
    expect(done.locator(".card-label")).to_have_text("Installed 1.19.6")


def test_while_an_install_runs_the_row_is_busy_and_a_second_order_says_busy(
    signed_in: Page, agents_url: str
) -> None:
    page = signed_in
    held: list[Route] = []
    row = _row("claude_code")

    def handle(route: Route) -> None:
        if route.request.method == "GET":
            route.fulfill(json=[row, _row("opencode")])
        elif route.request.url.endswith("/claude_code/install"):
            held.append(route)  # the install is on its way until the test answers it
        else:
            route.fulfill(status=409, json={"detail": "busy"})

    page.route("**/api/settings/runtimes**", handle)
    page.goto(f"{agents_url}/settings/personal#runtimes")
    claude = page.locator('[data-runtime="claude_code"]')
    claude.locator("[data-install]").click()
    install = claude.locator("[data-install]")
    expect(install).to_have_text("Installing...")
    expect(install).to_have_attribute("aria-busy", "true")
    expect(install).to_have_attribute("aria-disabled", "true")
    page.locator('[data-runtime="opencode"] [data-install]').click()
    expect(page.locator("[data-alert]")).to_contain_text("Another install is running")
    expect(claude.locator("[data-install]")).to_have_text("Install")  # the row is read again
    assert len(held) == 1
    held[0].abort()


def test_a_provider_of_a_gateway_brings_the_setting_for_its_address_and_the_agent_keeps_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """ADR-116, update of 2026-12-13: the provider says it needs the operator's own gateway, so the address setting is there, and it is saved."""
    agent = api.post(
        "/api/agents", json={"name": "Gateway", "draft": {"user_prompt": "Fix it"}}
    ).json()
    page = signed_in
    _fake(page, [_row("claude_code"), _row("opencode")])
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _option(editor, "limits")
    _tab(editor, "Runtime & Limits")
    editor.get_by_label("Runtime", exact=True).select_option("opencode")
    provider = editor.get_by_label("Provider", exact=True)
    expect(
        provider.locator("option", has_text="OpenAI-compatible (your own gateway)")
    ).to_have_count(1)
    expect(editor.get_by_label("Model server (gateway)", exact=True)).to_have_count(0)
    provider.select_option("openai-compatible")
    gateway = editor.get_by_label("Model server (gateway)", exact=True)
    expect(
        gateway
    ).to_be_visible()  # the provider cannot run without it: it is there, nobody has to add it
    gateway.fill("http://litellm:4000/v1")
    editor.get_by_role("combobox", name="Model", exact=True).fill(
        "ai-hub/deepseek-v4-flash-sovereign"
    )
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["runtime"], stored["ext_provider"], stored["ext_gateway"], stored["model"]) == (
        "opencode",
        "openai-compatible",
        "http://litellm:4000/v1",
        "ai-hub/deepseek-v4-flash-sovereign",
    )
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    expect(editor.get_by_label("Provider", exact=True)).to_have_value("openai-compatible")
    expect(editor.get_by_label("Model server (gateway)", exact=True)).to_have_value(
        "http://litellm:4000/v1"
    )
    # Claude Code has the bearer form of the key as its own provider, and it needs the address, too
    editor.get_by_label("Runtime", exact=True).select_option("claude_code")
    editor.get_by_label("Provider", exact=True).select_option("anthropic-bearer")
    expect(editor.get_by_label("Model server (gateway)", exact=True)).to_be_visible()


def _enabled_model(api: httpx.Client, provider: dict[str, Any]) -> str:
    """Enable the first model the provider lists (a new provider has none enabled) and return its id."""
    model = provider["models"][0]
    api.patch(
        f"/api/providers/{provider['id']}/models/{model['id']}", json={"enabled": True}
    ).raise_for_status()
    return str(model["model_id"])


def test_the_model_source_of_opencode_is_a_provider_maintained_in_the_application_and_the_agent_keeps_it(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    """ADR-184, 5.2: the editor offers one choice, Model source. A maintained provider shows the providers of the application and then their enabled models,
    and none of the own connection's fields; the agent stores ``provider_id`` and the model and nothing of the own connection, and shows it again."""
    provider = _provider(api, llm)
    model = _enabled_model(api, provider)
    agent = api.post(
        "/api/agents", json={"name": "Maintained", "draft": {"user_prompt": "Fix it"}}
    ).json()
    page = signed_in
    _fake(page, [_row("claude_code"), _row("opencode")])
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _option(editor, "limits")
    _tab(editor, "Runtime & Limits")
    source = editor.get_by_label("Model source", exact=True)
    expect(source).to_be_hidden()  # the internal runtime has no model source
    editor.get_by_label("Runtime", exact=True).select_option("opencode")
    expect(source.locator("option")).to_have_text(
        ["Maintained provider", "Own connection", "OpenCode's free models"]
    )
    expect(source).to_have_value(
        "own"
    )  # as before: the own connection is what a switch to a runtime starts with
    expect(editor.get_by_label("Secret of the model key", exact=True)).to_be_visible()
    source.select_option("maintained")
    # the settings of the own connection are gone and are not offered; the provider of the application and its enabled model are
    expect(editor.get_by_label("Secret of the model key", exact=True)).to_have_count(0)
    expect(editor.get_by_label("Model server (gateway)", exact=True)).to_have_count(0)
    editor.locator('[data-settings="runtime"] [data-settings-add]').click()
    offered = page.get_by_role("menuitem").all_inner_texts()
    assert not [
        text for text in offered if re.match(r"^(Secret of the model key|Model server)", text)
    ]
    page.keyboard.press("Escape")
    providers = editor.get_by_label("Provider", exact=True)
    expect(providers.locator("option")).to_have_text(["Choose a provider", "Local"])
    providers.select_option(label="Local")
    box = editor.get_by_role("combobox", name="Model", exact=True)
    box.press("ArrowDown")  # the list of every choice
    suggestions = page.get_by_role("listbox", name="Model", exact=True).get_by_role("option")
    expect(suggestions).to_have_text([model])  # the enabled models of the provider
    suggestions.first.click()
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["runtime"], stored["provider_id"], stored["model"]) == (
        "opencode",
        provider["id"],
        model,
    )
    assert [stored[key] for key in ("ext_provider", "ext_secret", "ext_gateway")] == [None] * 3
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    expect(editor.get_by_label("Model source", exact=True)).to_have_value("maintained")
    expect(editor.get_by_label("Provider", exact=True)).to_have_value(provider["id"])
    expect(editor.get_by_role("combobox", name="Model", exact=True)).to_have_value(model)
    expect(editor.get_by_label("Secret of the model key", exact=True)).to_have_count(0)
    # back to the own connection: the provider goes with the choice, and the saved agent has none of it
    editor.get_by_label("Model source", exact=True).select_option("own")
    expect(editor.get_by_label("Secret of the model key", exact=True)).to_be_visible()
    expect(editor.get_by_label("Provider", exact=True)).to_have_value("opencode")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["provider_id"], stored["ext_provider"]) == (None, "opencode")


def test_the_model_source_of_claude_code_lists_only_the_providers_that_offer_the_anthropic_interface_and_the_agent_keeps_it(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    """ADR-184, increment 5: Claude Code uses a provider maintained in the application too, and the editor lists the providers that offer the interface it speaks,
    the Anthropic Messages interface, not the ones that only offer OpenAI chat. Claude Code has no free models of its own: two sources."""
    openai_only = _provider(api, llm)
    _enabled_model(api, openai_only)
    agent = api.post(
        "/api/agents", json={"name": "Claude", "draft": {"user_prompt": "Fix it"}}
    ).json()
    page = signed_in
    _fake(page, [_row("claude_code"), _row("opencode")])
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _option(editor, "limits")
    _tab(editor, "Runtime & Limits")
    editor.get_by_label("Runtime", exact=True).select_option("claude_code")
    source = editor.get_by_label("Model source", exact=True)
    expect(source.locator("option")).to_have_text(["Maintained provider", "Own connection"])
    expect(source).to_have_value(
        "own"
    )  # a switch of the runtime starts with the own connection, as before
    expect(editor.get_by_label("Provider", exact=True)).to_have_value("anthropic")
    source.select_option("maintained")
    expect(editor.get_by_label("Secret of the model key", exact=True)).to_have_count(0)
    expect(editor.get_by_label("Model server (gateway)", exact=True)).to_have_count(0)
    # the one provider of the application offers OpenAI chat only: none fits, and the note says what to add
    providers = editor.get_by_label("Provider", exact=True)
    expect(providers.locator("option")).to_have_text(
        [
            "No provider fits yet: add one under LLM providers that offers Anthropic Messages, or add that interface to one"
        ]
    )
    # a provider that states the Anthropic Messages interface is listed, and the one without it is not
    api.put("/api/secrets/GATEWAY_KEY", json={"value": "sk-gateway-0123456789"}).raise_for_status()
    created = api.post(
        "/api/providers",
        json={
            "kind": "openai_compatible",
            "name": "Gateway",
            "base_url": llm.url(),
            "secret_name": "GATEWAY_KEY",
            "allow_http": True,
            "default_model": "small",
            "interfaces": {
                "anthropic_messages": {"base_url": llm.base(), "key_header": "x-api-key"}
            },
        },
    )
    assert created.status_code == 201, created.text
    gateway = created.json()
    model = _enabled_model(api, gateway)
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _option(editor, "limits")  # (the draft is still the internal agent: the tab needs its switch)
    _tab(editor, "Runtime & Limits")
    editor.get_by_label("Runtime", exact=True).select_option("claude_code")
    editor.get_by_label("Model source", exact=True).select_option("maintained")
    providers = editor.get_by_label("Provider", exact=True)
    expect(providers.locator("option")).to_have_text(["Choose a provider", "Gateway"])
    providers.select_option(label="Gateway")
    box = editor.get_by_role("combobox", name="Model", exact=True)
    box.press("ArrowDown")
    suggestions = page.get_by_role("listbox", name="Model", exact=True).get_by_role("option")
    expect(suggestions).to_have_text([model])  # the enabled models of that provider
    suggestions.first.click()
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["runtime"], stored["provider_id"], stored["model"]) == (
        "claude_code",
        gateway["id"],
        model,
    )
    assert [stored[key] for key in ("ext_provider", "ext_secret", "ext_gateway")] == [None] * 3
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    expect(editor.get_by_label("Runtime", exact=True)).to_have_value("claude_code")
    expect(editor.get_by_label("Model source", exact=True)).to_have_value("maintained")
    expect(editor.get_by_label("Provider", exact=True)).to_have_value(gateway["id"])
    expect(editor.get_by_role("combobox", name="Model", exact=True)).to_have_value(model)
    expect(editor.get_by_label("Secret of the model key", exact=True)).to_have_count(0)
    # back to the own connection: the provider goes with the choice
    editor.get_by_label("Model source", exact=True).select_option("own")
    expect(editor.get_by_label("Provider", exact=True)).to_have_value("anthropic")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["provider_id"], stored["ext_provider"]) == (None, "anthropic")


def test_opencodes_free_models_are_a_model_source_with_no_provider_secret_or_address(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    agent = api.post(
        "/api/agents", json={"name": "Free", "draft": {"user_prompt": "Fix it"}}
    ).json()
    page = signed_in
    _fake(page, [_row("claude_code"), _row("opencode")])
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _option(editor, "limits")
    _tab(editor, "Runtime & Limits")
    editor.get_by_label("Runtime", exact=True).select_option("opencode")
    editor.get_by_label("Model source", exact=True).select_option("free")
    for label in ("Provider", "Secret of the model key", "Model server (gateway)"):
        expect(editor.get_by_label(label, exact=True)).to_have_count(0)
    free = editor.get_by_role("combobox", name="Model", exact=True)
    expect(free).to_have_value(
        re.compile(r"^opencode/.+-free$")
    )  # the first free model is the start
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["runtime"], stored["ext_provider"], stored["provider_id"]) == (
        "opencode",
        "opencode",
        None,
    )
    assert (stored["ext_secret"], stored["ext_gateway"]) == (None, None)
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    expect(editor.get_by_label("Model source", exact=True)).to_have_value("free")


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
        "href", "/settings/personal#runtimes"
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


def test_the_setting_if_the_branch_does_not_exist_is_offered_only_with_a_branch_and_goes_with_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """ADR-183, increment 2: a setting that says what a missing Branch means has no meaning without a Branch."""
    agent = api.post(
        "/api/agents",
        json={
            "name": "Coder",
            "draft": {
                "user_prompt": "Fix it",
                "runtime": "claude_code",
                "ext_provider": "anthropic",
                "repo": "https://github.com/acme/site",
            },
        },
    ).json()
    page = signed_in
    _fake(page, [_row("claude_code", installed="2.1.326", state="up_to_date"), _row("opencode")])
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    add = editor.locator('[data-settings="runtime"] [data-settings-add]')
    missing = "If the branch does not exist"
    add.click()
    expect(page.get_by_role("menuitem", name=re.compile("^Branch ")).first).to_be_visible()
    expect(page.get_by_role("menuitem", name=re.compile(f"^{missing}"))).to_have_count(0)
    page.get_by_role("menuitem", name=re.compile("^Branch ")).click()
    branch = editor.locator('[data-setting="branch"]')
    branch.get_by_label("Source of Branch").select_option("fixed")
    branch.get_by_label("Branch", exact=True).fill("export-csv")
    add.click()
    page.get_by_role("menuitem", name=re.compile(f"^{missing}")).click()
    editor.get_by_label(missing, exact=True).select_option("fail")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["branch"], stored["branch_missing"]) == ("export-csv", "fail")
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    expect(editor.get_by_label(missing, exact=True)).to_have_value("fail")
    # the Branch goes: what said what its absence means goes with it, and the draft keeps neither
    editor.get_by_role("button", name="Remove Branch", exact=True).click()
    expect(editor.locator('[data-setting="branch_missing"]')).to_have_count(0)
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["branch"], stored["branch_missing"]) == (None, None)


def test_the_target_is_a_setting_of_its_own_saved_with_the_draft_and_gone_with_its_bin(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """ADR-183, increment 3: the branch the work goes back to; it needs no Branch, and says where its value comes from like the others."""
    agent = api.post(
        "/api/agents",
        json={
            "name": "Reader",
            "draft": {
                "user_prompt": "Read the difference",
                "runtime": "claude_code",
                "ext_provider": "anthropic",
                "repo": "https://github.com/acme/site",
            },
        },
    ).json()
    page = signed_in
    _fake(page, [_row("claude_code", installed="2.1.326", state="up_to_date"), _row("opencode")])
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    add = editor.locator('[data-settings="runtime"] [data-settings-add]')
    add.click()
    page.get_by_role("menuitem", name=re.compile("^Target ")).click()
    target = editor.locator('[data-setting="target"]')
    target.get_by_label("Source of Target").select_option("fixed")
    target.get_by_label("Target", exact=True).fill("integration/export")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert stored["target"] == "integration/export" and stored["branch"] is None
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    expect(editor.get_by_label("Target", exact=True)).to_have_value("integration/export")
    editor.get_by_role("button", name="Remove Target", exact=True).click()
    expect(editor.locator('[data-setting="target"]')).to_have_count(0)
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    assert api.get(f"/api/agents/{agent['id']}").json()["draft"]["target"] is None


def test_bringing_the_target_in_is_offered_with_a_target_only_saved_with_the_draft_and_goes_with_the_target(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """ADR-183, increment 3: a merge needs a target to merge; the setting is not offered without one, and goes when the target does."""
    agent = api.post(
        "/api/agents",
        json={
            "name": "Merger",
            "draft": {
                "user_prompt": "Resolve the conflicts",
                "runtime": "claude_code",
                "ext_provider": "anthropic",
                "repo": "https://github.com/acme/site",
            },
        },
    ).json()
    page = signed_in
    _fake(page, [_row("claude_code", installed="2.1.326", state="up_to_date"), _row("opencode")])
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    add = editor.locator('[data-settings="runtime"] [data-settings-add]')
    add.click()
    expect(
        page.get_by_role("menuitem", name=re.compile("^Bring in the target first"))
    ).to_have_count(0)
    page.get_by_role("menuitem", name=re.compile("^Target ")).click()
    target = editor.locator('[data-setting="target"]')
    target.get_by_label("Source of Target").select_option("fixed")
    target.get_by_label("Target", exact=True).fill("integration/export")
    add.click()
    page.get_by_role("menuitem", name=re.compile("^Bring in the target first")).click()
    expect(editor.get_by_label("Bring in the target first", exact=True)).to_have_value("yes")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["target"], stored["bring_in"]) == ("integration/export", True)
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    expect(editor.get_by_label("Bring in the target first", exact=True)).to_have_value("yes")
    # the Target goes: what only makes sense with it goes too, and the draft keeps neither
    editor.get_by_role("button", name="Remove Target", exact=True).click()
    expect(editor.locator('[data-setting="bring_in"]')).to_have_count(0)
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["target"], stored["bring_in"]) == (None, None)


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
    choose_agent(page, agent["id"])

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
    repo.get_by_label("Source of Repository").select_option(
        "fixed"
    )  # the text is typed after choosing "A fixed value"
    repo.get_by_label("Repository", exact=True).fill("https://github.com/acme/site")
    repo.get_by_label("Repository", exact=True).press("Enter")
    eventually(lambda: stored().get("repo"), "https://github.com/acme/site")
