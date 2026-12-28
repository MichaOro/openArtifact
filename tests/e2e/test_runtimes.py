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
    """Answer the runtimes endpoint with ``rows``; a POST is recorded and answered by ``on_post(runtime, path)``.

    Like the server, the status after an order says what the order left: the row of that runtime is the one the POST answered.
    So a read that the page makes late (the stream opens: ``onOpen`` reads again) cannot undo the outcome."""
    posts: list[str] = []
    current = list(rows)

    def handle(route: Route) -> None:
        request = route.request
        if request.method == "GET":
            route.fulfill(json=current)
            return
        posts.append(request.url.split("/api/settings/runtimes/")[1])
        answer = on_post(request.url)
        current[:] = [
            answer["runtime"] if r["runtime"] == answer["runtime"]["runtime"] else r
            for r in current
        ]
        route.fulfill(json=answer)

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


def _hold_the_stream(page: Page) -> list[Route]:
    """Hold the event stream back until the test releases it (`_release`): the page reads the status again when the stream opens."""
    held: list[Route] = []
    page.route("**/api/events*", lambda route: held.append(route))
    return held


def _release(page: Page, held: list[Route]) -> None:
    """Let the stream open. The page re-reads once its forms are built (``onOpen`` does nothing before), so they are the named state."""
    expect(page.locator('[data-form="general"] [data-field-key]').first).to_be_attached()
    eventually(lambda: bool(held), True, page=page)
    for route in held:
        route.continue_()


def _failing_status(page: Page) -> tuple[dict[str, bool], list[int]]:
    """The runtimes status fails (500) until ``answers["failing"]`` is cleared; ``answered`` gets one entry per answer sent."""
    answers = {"failing": True}
    answered: list[int] = []

    def handle(route: Route) -> None:
        if answers["failing"]:
            route.fulfill(status=500, json={"detail": "boom"})
        else:
            route.fulfill(json=[_row("claude_code"), _row("opencode")])
        answered.append(1)

    page.route("**/api/settings/runtimes**", handle)
    return answers, answered


def test_a_status_that_cannot_be_read_says_so_in_the_tab_and_offers_to_try_again(
    signed_in: Page, agents_url: str
) -> None:
    """The page reads the status again when the event stream opens (a change between the first read and the open would be missed). The
    stream is held back until the status has failed twice, so a status that succeeds only afterwards cannot replace the error by itself
    before the click."""
    page = signed_in
    held = _hold_the_stream(page)
    answers, answered = _failing_status(page)
    page.goto(f"{agents_url}/settings/personal#runtimes")
    panel = page.locator("[data-runtimes-panel]")
    expect(panel.get_by_role("alert")).to_have_text("The runtimes could not be read.")
    assert len(answered) == 1
    _release(page, held)
    eventually(
        lambda: len(answered) == 2, True, page=page
    )  # the second read is answered (it fails as well)
    expect(panel.get_by_role("alert")).to_have_text(
        "The runtimes could not be read."
    )  # a re-read that fails keeps the error
    expect(panel.get_by_role("button", name="Try again")).to_have_count(1)
    answers["failing"] = False
    panel.get_by_role("button", name="Try again").click()
    expect(panel.locator("[data-runtime]")).to_have_count(2)
    expect(panel.get_by_role("alert")).to_have_count(0)
    assert len(answered) == 3


def test_a_status_that_could_not_be_read_is_read_again_when_the_stream_opens_and_replaces_the_error(
    signed_in: Page, agents_url: str
) -> None:
    page = signed_in
    held = _hold_the_stream(page)
    answers, answered = _failing_status(page)
    page.goto(f"{agents_url}/settings/personal#runtimes")
    panel = page.locator("[data-runtimes-panel]")
    expect(panel.get_by_role("alert")).to_have_text("The runtimes could not be read.")
    answers["failing"] = False
    _release(page, held)  # the stream opens: the page reads the status again, no click
    expect(panel.locator("[data-runtime]")).to_have_count(2)
    expect(panel.get_by_role("alert")).to_have_count(0)
    expect(panel.get_by_role("button", name="Try again")).to_have_count(0)
    assert len(answered) == 2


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


def test_a_row_drawn_again_under_the_focused_button_keeps_the_focus_and_one_tooltip(
    signed_in: Page, agents_url: str
) -> None:
    """The event stream opens (or opens again) after a person has tabbed to the button: the status is read again and the rows are
    drawn again. The page holds the stream back with ``page.route`` until the button has the focus, which is the order that
    run 50548265112 of the merge train hit by chance."""
    page = signed_in
    held = _hold_the_stream(page)
    blocked = {"can_install": False, "reason": "network off", "reason_code": "network_off"}
    reads: list[int] = []

    def handle(route: Route) -> None:
        reads.append(1)
        route.fulfill(json=[_row("claude_code", **blocked)])

    page.route("**/api/settings/runtimes**", handle)
    page.goto(f"{agents_url}/settings/personal#runtimes")
    # the page reads the status again on an open stream only once its forms are built: wait for them, they are the named state
    expect(page.locator('[data-form="general"] [data-field-key]').first).to_be_attached()
    install = page.locator('[data-runtime="claude_code"] [data-install]')
    expect(install).to_have_attribute("aria-disabled", "true")
    install.focus()
    expect(page.get_by_role("tooltip")).to_contain_text("The network for agents is off")
    eventually(lambda: bool(held), True, page=page)
    assert len(reads) == 1
    for route in held:
        route.continue_()  # the stream opens: the page reads the status again and draws the rows again
    eventually(lambda: len(reads) > 1, True, page=page)
    expect(page.get_by_role("tooltip")).to_have_count(1)
    expect(page.get_by_role("tooltip")).to_contain_text("The network for agents is off")
    expect(install).to_be_focused()


def test_while_an_install_runs_the_row_is_busy_and_a_second_order_says_busy(
    signed_in: Page, agents_url: str
) -> None:
    page = signed_in
    held: list[Route] = []
    reads: list[int] = []
    running: list[str] = []  # the install the server runs now (empty before the order arrives)

    def rows() -> list[dict[str, Any]]:
        # like the server (`RuntimeManager.status`): while an install runs its row says so and no order can be given
        busy = bool(running)
        return [
            _row(key, installing=running == [key], can_install=not busy)
            for key in ("claude_code", "opencode")
        ]

    def handle(route: Route) -> None:
        if route.request.method == "GET":
            reads.append(1)
            route.fulfill(json=rows())
        elif route.request.url.endswith("/claude_code/install"):
            running.append("claude_code")
            held.append(route)  # the install is on its way until the test answers it
        else:
            route.fulfill(status=409, json={"detail": "busy"})

    stream = _hold_the_stream(page)
    page.route("**/api/settings/runtimes**", handle)
    page.goto(f"{agents_url}/settings/personal#runtimes")
    claude = page.locator('[data-runtime="claude_code"]')
    install = claude.locator("[data-install]")
    other = page.locator('[data-runtime="opencode"] [data-install]')
    expect(install).to_have_text("Install")
    install.click()
    expect(install).to_have_text("Installing...")
    expect(install).to_have_attribute("aria-busy", "true")
    expect(install).to_have_attribute("aria-disabled", "true")
    assert len(held) == 1
    # the page has not read that an install runs (the stream is held): the other row still takes an order, and the server says busy
    other.click()
    expect(page.locator("[data-alert]")).to_contain_text("Another install is running")
    expect(other).to_be_disabled()  # the row is read again and says an install runs
    expect(install).to_have_text(
        "Installing..."
    )  # the server says this row installs: the read keeps it busy
    # the stream opens during the install: the page reads the status again and keeps the row busy
    before = len(reads)
    _release(page, stream)
    eventually(lambda: len(reads) > before, True, page=page)
    expect(install).to_have_text("Installing...")
    expect(install).to_have_attribute("aria-busy", "true")
    held[0].abort()


def _enabled_model(api: httpx.Client, provider: dict[str, Any]) -> str:
    """Enable the first model the provider lists (a new provider has none enabled) and return its id."""
    model = provider["models"][0]
    api.patch(
        f"/api/providers/{provider['id']}/models/{model['id']}", json={"enabled": True}
    ).raise_for_status()
    return str(model["model_id"])


def _open_runtime_tab(
    page: Page, agents_url: str, agent: dict[str, Any], *, internal: bool = True
) -> Any:
    _fake(page, [_row("claude_code"), _row("opencode")])
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    if internal:
        _option(editor, "limits")
    _tab(editor, "Runtime & Limits")
    return editor


def _provider_select(editor: Any) -> Any:
    """The Provider select of the runtime card, the first choice after the runtime (ADR-184, 5.2)."""
    return editor.locator("[data-model-source-select]")


def _anthropic_provider(api: httpx.Client, llm: FakeLlm, name: str = "Gateway") -> dict[str, Any]:
    """A provider that also states the Anthropic Messages interface (the form an Anthropic API provider takes: x-api-key)."""
    api.put("/api/secrets/GATEWAY_KEY", json={"value": "sk-gateway-0123456789"}).raise_for_status()
    created = api.post(
        "/api/providers",
        json={
            "kind": "openai_compatible",
            "name": name,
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
    return created.json()  # type: ignore[no-any-return]


def test_an_agent_that_still_has_an_own_connection_shows_and_keeps_it_but_the_form_is_no_longer_offered(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """ADR-184, increment 8: the own connection is no choice of the editor, but a stored agent that uses it is shown as it is, saved unchanged, and runs as before."""
    agent = api.post(
        "/api/agents",
        json={
            "name": "Gateway",
            "draft": {
                "user_prompt": "Fix it",
                "runtime": "opencode",
                "ext_provider": "openai-compatible",
                "ext_gateway": "http://litellm:4000/v1",
                "model": "ai-hub/deepseek-v4-flash-sovereign",
            },
        },
    ).json()
    page = signed_in
    editor = _open_runtime_tab(page, agents_url, agent, internal=False)
    providers = _provider_select(editor)
    expect(providers).to_have_value("@own")
    expect(editor.get_by_label("Model server (gateway)", exact=True)).to_have_value(
        "http://litellm:4000/v1"
    )
    # Save draft is off while nothing changed: a change of the prompt is saved, and the own connection with it as it is
    _tab(editor, "Prompts")
    editor.get_by_label("User prompt").fill("Fix it again")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (
        stored["user_prompt"],
        stored["ext_provider"],
        stored["ext_gateway"],
        stored["provider_id"],
    ) == ("Fix it again", "openai-compatible", "http://litellm:4000/v1", None)
    # leaving it for the free models drops the form, and the own connection is not offered again
    _tab(editor, "Runtime & Limits")
    providers.select_option(label="OpenCode's free models")
    expect(editor.get_by_label("Model server (gateway)", exact=True)).to_have_count(0)
    expect(providers.locator("option", has_text="Own connection")).to_have_count(0)


def test_a_new_external_agent_starts_with_the_provider_choice_and_has_no_own_connection_form(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    """ADR-184, increment 8: the provider is the first choice after the runtime. The list holds the providers kept in the application and, for OpenCode only,
    its free models; the agent stores ``provider_id`` and the model and nothing of an own connection, and shows it again."""
    provider = _provider(api, llm)
    model = _enabled_model(api, provider)
    agent = api.post(
        "/api/agents", json={"name": "Maintained", "draft": {"user_prompt": "Fix it"}}
    ).json()
    page = signed_in
    editor = _open_runtime_tab(page, agents_url, agent)
    providers = _provider_select(editor)
    expect(providers).to_be_hidden()  # the internal runtime has no provider choice of this card
    editor.get_by_label("Runtime", exact=True).select_option("opencode")
    expect(providers.locator("option")).to_have_text(
        ["Choose a provider", "Local", "OpenCode's free models"]
    )
    expect(providers).to_have_value("")
    for label in ("Secret of the model key", "Model server (gateway)"):
        expect(editor.get_by_label(label, exact=True)).to_have_count(0)
    editor.locator('[data-settings="runtime"] [data-settings-add]').click()
    offered = page.get_by_role("menuitem").all_inner_texts()
    assert not [
        text for text in offered if re.match(r"^(Secret of the model key|Model server)", text)
    ]
    page.keyboard.press("Escape")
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
    expect(_provider_select(editor)).to_have_value(provider["id"])
    expect(editor.get_by_role("combobox", name="Model", exact=True)).to_have_value(model)
    expect(editor.get_by_label("Secret of the model key", exact=True)).to_have_count(0)


def test_claude_code_lists_every_provider_and_shows_one_without_the_anthropic_interface_disabled(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    """ADR-184, increment 8: Claude Code speaks the Anthropic Messages interface. A provider that offers it can be chosen; one that does not is shown disabled with the
    missing interface named, not hidden. Claude Code has no free models of its own."""
    openai_only = _provider(api, llm)
    _enabled_model(api, openai_only)
    agent = api.post(
        "/api/agents", json={"name": "Claude", "draft": {"user_prompt": "Fix it"}}
    ).json()
    page = signed_in
    editor = _open_runtime_tab(page, agents_url, agent)
    editor.get_by_label("Runtime", exact=True).select_option("claude_code")
    providers = _provider_select(editor)
    # the one provider offers OpenAI chat only: it is there, disabled, and the first entry says what to add
    expect(providers.locator("option")).to_have_text(
        [
            "No provider fits yet: add one under LLM providers that offers Anthropic Messages, or add that interface to one",
            re.compile(r"^Local \(Anthropic Messages interface missing: add it in the provider"),
        ]
    )
    expect(providers.locator("option", has_text="Local")).to_be_disabled()
    gateway = _anthropic_provider(api, llm)
    model = _enabled_model(api, gateway)
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _option(editor, "limits")  # (the draft is still the internal agent: the tab needs its switch)
    _tab(editor, "Runtime & Limits")
    editor.get_by_label("Runtime", exact=True).select_option("claude_code")
    providers = _provider_select(editor)
    expect(providers.locator("option")).to_have_count(3)
    expect(providers.locator("option", has_text="Gateway")).to_be_enabled()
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
    expect(_provider_select(editor)).to_have_value(gateway["id"])
    expect(editor.get_by_role("combobox", name="Model", exact=True)).to_have_value(model)


def test_opencodes_free_models_are_an_entry_of_the_provider_list_with_no_secret_or_address(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    agent = api.post(
        "/api/agents", json={"name": "Free", "draft": {"user_prompt": "Fix it"}}
    ).json()
    page = signed_in
    editor = _open_runtime_tab(page, agents_url, agent)
    editor.get_by_label("Runtime", exact=True).select_option("opencode")
    _provider_select(editor).select_option(label="OpenCode's free models")
    for label in ("Secret of the model key", "Model server (gateway)"):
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
    expect(_provider_select(editor)).to_have_value("@free")


def test_an_agent_with_the_runtime_claude_code_is_saved_without_the_settings_of_the_internal_one(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    gateway = _anthropic_provider(api, llm)
    agent = api.post(
        "/api/agents", json={"name": "Coder", "draft": {"user_prompt": "Fix it"}}
    ).json()
    page = signed_in
    editor = _open_runtime_tab(page, agents_url, agent)
    runtime = editor.get_by_label("Runtime", exact=True)
    expect(runtime).to_have_value("internal")
    expect(editor.locator('[data-settings="model"]')).to_be_visible()
    runtime.select_option("claude_code")
    # the card of the internal provider and limits goes, the provider is the first choice
    expect(editor.locator('[data-settings="model"]')).to_be_hidden()
    expect(editor.locator('[data-settings="limits"]')).to_be_hidden()
    expect(_provider_select(editor)).to_be_visible()
    expect(editor.get_by_label("Secret of the model key", exact=True)).to_have_count(0)
    # Claude Code is not installed: the notice says so and links to the settings page
    notice = editor.locator("[data-runtime-notice]")
    expect(notice).to_contain_text("Claude Code is not installed yet.")
    expect(notice.get_by_role("link", name="Install it in Settings")).to_have_attribute(
        "href", "/settings/personal#runtimes"
    )
    _provider_select(editor).select_option(label="Gateway")
    editor.get_by_role("combobox", name="Model", exact=True).fill("sonnet")
    editor.locator('[data-settings="runtime"] [data-settings-add]').click()
    page.get_by_role("menuitem", name="Push the new branch").click()
    editor.get_by_label("Push the new branch", exact=True).select_option("no")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["runtime"], stored["provider_id"], stored["model"], stored["push"]) == (
        "claude_code",
        gateway["id"],
        "sonnet",
        False,
    )
    assert (
        stored["ext_provider"] is None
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
    expect(_provider_select(editor)).to_have_value(gateway["id"])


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
