"""Agents in the browser: the providers page, the page of an agent, the agent node's inspector and the
request of an agent step. The server has an access token and a secret key (so that an API key can be
stored) and may reach the local stand-in for a provider."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from typing import Any, cast

import httpx
import pytest
from playwright.sync_api import Dialog, Locator, Page, Route, expect

from tests.agent_support import API_KEY, HEADERS, TOKEN, FakeLlm, completion, fake_llm
from tests.e2e.conftest import _serve
from tests.e2e.helpers import add_setting, eventually, pick_node
from tests.helpers import build_pipeline, connect, graph_url, kind_of, node, wait_until


@pytest.fixture(scope="module")
def agents_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    yield from _serve(
        tmp_path_factory.mktemp("agents"),
        api_token=TOKEN,
        secret_key="k" * 40,
        llm_allow_private_networks="true",  # for the tools of agents (a provider needs no setting)
    )


@pytest.fixture(scope="module")
def llm() -> Iterator[FakeLlm]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def api(agents_url: str, llm: FakeLlm) -> Iterator[httpx.Client]:
    """REST client on a server without artifacts, graphs, agents and providers."""
    llm.script.clear()
    llm.hits.clear()
    llm.messages_wants, llm.messages_status = None, 200
    with httpx.Client(base_url=agents_url, headers=HEADERS, timeout=30) as client:
        for task in client.get("/api/tasks").json():
            client.post(f"/api/tasks/{task['id']}/run/stop")
            assert client.delete(f"/api/tasks/{task['id']}").status_code == 204
        for path in ("/api/pipelines", "/api/actions", "/api/agents", "/api/providers"):
            for item in client.get(path).json():
                if path == "/api/providers":
                    client.patch(f"{path}/{item['id']}", json={"is_default": False})
                assert client.delete(f"{path}/{item['id']}").status_code == 204, path
        yield client


@pytest.fixture
def signed_in(page: Page, agents_url: str) -> Page:
    page.goto(f"{agents_url}/login")
    page.fill("#token", TOKEN)
    page.click("button[type=submit]")
    expect(page.locator(".lane")).to_have_count(3)
    return page


def _provider(api: httpx.Client, llm: FakeLlm) -> dict[str, Any]:
    api.put("/api/secrets/LLM_KEY", json={"value": API_KEY}).raise_for_status()
    body = {
        "kind": "openai_compatible",
        "name": "Local",
        "base_url": llm.url(),
        "secret_name": "LLM_KEY",
        "allow_http": True,
        "default_model": "small",
        "is_default": True,
    }
    response = api.post("/api/providers", json=body)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def _agent(api: httpx.Client, **draft: Any) -> dict[str, Any]:
    config = {
        "user_prompt": "Analyse: ${input.ticket}",
        "inputs": [{"name": "ticket", "required": True}, {"name": "tone", "default": "neutral"}],
        "temperature": 0.2,
        **draft,
    }
    agent = api.post("/api/agents", json={"name": "Triage", "draft": config}).json()
    return api.post(f"/api/agents/{agent['id']}/publish").json()["agent"]  # type: ignore[no-any-return]


# ── providers ────────────────────────────────────────────────────────


def test_a_provider_is_tested_and_saved_and_its_models_are_switched_on(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    page = signed_in
    page.goto(f"{agents_url}/settings/providers")
    expect(page.locator("[data-provider-empty]")).to_be_visible()
    expect(page.locator('.nav-link[aria-current="page"]')).to_have_text("LLM providers")
    page.click("[data-new-provider]")
    dialog = page.locator("#provider-modal")
    dialog.get_by_label("Kind").select_option("openai_compatible")
    dialog.locator("#pv-name").fill("Local")
    expect(dialog.locator("[data-http-warning]")).to_be_hidden()
    expect(dialog.locator("[data-http-confirm]")).to_be_hidden()
    dialog.get_by_label("Base URL").fill("https://llm.example/v1")
    expect(dialog.locator("[data-http-confirm]")).to_be_hidden()  # https needs no confirmation
    dialog.get_by_label("Base URL").fill(llm.url())
    expect(
        dialog.locator("[data-http-warning]")
    ).to_be_visible()  # http: a clear warning, not a refusal
    dialog.get_by_label("Secret with the API key").fill("LLM_KEY")
    dialog.get_by_label(re.compile("^API key")).fill(API_KEY)
    expect(
        dialog.locator("[data-http-confirm]")
    ).to_be_visible()  # only an http address asks for it
    dialog.get_by_text("Allow unencrypted connection (HTTP)").click()
    dialog.locator("[data-test]").click()
    steps = dialog.locator(".ag-check-step")
    expect(steps).to_have_text(
        ["✓ Secret LLM_KEY is stored", "✓ /models lists 2 models in the OpenAI format"]
    )
    assert api.get("/api/providers").json() == []  # the test saved nothing but the key
    expect(dialog.get_by_label(re.compile("^API key"))).to_have_value("")
    dialog.locator("[data-submit]").click()
    expect(dialog).to_be_hidden()
    card = page.locator(".ag-provider")
    expect(card).to_have_count(1)
    expect(card.locator(".ag-provider__name")).to_have_text("Local")
    expect(card.get_by_text("Connection tested")).to_be_visible()
    expect(card.locator(".ag-warning")).to_contain_text("The address uses http")
    expect(card).not_to_contain_text(API_KEY)
    card.locator(".ag-models > summary").click()
    rows = card.locator(".ag-model")
    expect(rows).to_have_count(2)
    card.get_by_label("Use model small").check()
    eventually(
        lambda: [
            m["model_id"] for m in api.get("/api/providers").json()[0]["models"] if m["enabled"]
        ],
        ["small"],
    )
    card = page.locator(".ag-provider")
    expect(card.locator(".ag-models")).to_have_attribute(
        "open", ""
    )  # the list stays open after the reload
    card.get_by_label("Make small the default model").click()
    eventually(lambda: api.get("/api/providers").json()[0]["default_model"], "small")
    expect(page.locator('.ag-model[data-model-id="small"]')).to_contain_text("Default")
    assert api.get("/api/secrets").json()[0]["name"] == "LLM_KEY"


def test_a_provider_that_is_not_compatible_is_not_saved(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    page = signed_in
    page.goto(f"{agents_url}/settings/providers")
    page.click("[data-new-provider]")
    dialog = page.locator("#provider-modal")
    dialog.get_by_label("Kind").select_option("openai_compatible")
    dialog.locator("#pv-name").fill("A web page")
    dialog.get_by_label("Base URL").fill(llm.url("/html"))
    dialog.get_by_text("Allow unencrypted connection (HTTP)").click()
    dialog.get_by_label(re.compile("^Models defined by hand")).fill("some-model")
    dialog.locator("[data-submit]").click()
    expect(dialog.locator("[data-form-error]")).to_contain_text("The connection test failed")
    expect(dialog).to_be_visible()
    assert api.get("/api/providers").json() == []


def test_a_second_interface_is_offered_proved_saved_and_shown_again(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    """The section Interfaces of the dialog (ADR-184): OpenAI chat is shown from the address and cannot be typed into, the address
    without /v1 is offered and put into the field only when the user chooses it, the key form is chosen, the test proves the
    interface, and the card and the dialog show it again."""
    llm.messages_wants = "x-api-key"
    page = signed_in
    page.goto(f"{agents_url}/settings/providers")
    page.click("[data-new-provider]")
    dialog = page.locator("#provider-modal")
    dialog.get_by_label("Kind").select_option("openai_compatible")
    dialog.locator("#pv-name").fill("Gateway")
    openai = dialog.get_by_label("OpenAI chat")
    messages = dialog.get_by_label(re.compile("^Anthropic Messages"))
    offer = dialog.locator("[data-offer]")
    expect(offer).to_be_hidden()  # nothing to offer before an address is typed
    expect(openai).to_have_value("")
    dialog.get_by_label("Base URL").fill(llm.url())
    expect(openai).to_have_value(llm.url())
    expect(openai).to_have_attribute("readonly", "")
    expect(messages).to_have_value("")
    expect(offer).to_have_text(f"Use {llm.base()}")  # the address without its /v1, to be confirmed
    expect(dialog.locator("[data-http-confirm]")).to_be_visible()
    offer.click()
    expect(messages).to_have_value(llm.base())
    expect(offer).to_be_hidden()  # it is in the field now
    dialog.get_by_label("Secret with the API key").fill("LLM_KEY")
    dialog.get_by_label(re.compile("^API key")).fill(API_KEY)
    dialog.get_by_text("Allow unencrypted connection (HTTP)").click()
    dialog.get_by_label("Key form for Anthropic Messages").select_option("x-api-key")
    dialog.locator("[data-test]").click()
    expect(dialog.locator(".ag-check-step")).to_have_text(
        [
            "✓ Secret LLM_KEY is stored",
            "✓ /models lists 2 models in the OpenAI format",
            '✓ A minimal request to /v1/messages with model "small" was answered in the Anthropic Messages format',
        ]
    )
    assert api.get("/api/providers").json() == []  # a test saves nothing
    dialog.locator("[data-submit]").click()
    expect(dialog).to_be_hidden()
    (stored,) = api.get("/api/providers").json()
    assert stored["interfaces"] == {
        "anthropic_messages": {"base_url": llm.base(), "key_header": "x-api-key"}
    }
    card = page.locator(".ag-provider")
    expect(card.locator("dd", has_text="OpenAI chat, Anthropic Messages")).to_be_visible()
    card.get_by_label("Edit provider Gateway").click()
    expect(messages).to_have_value(llm.base())
    expect(dialog.get_by_label("Key form for Anthropic Messages")).to_have_value("x-api-key")
    messages.fill("")  # no address, no second interface
    dialog.locator("[data-submit]").click()
    expect(dialog).to_be_hidden()
    eventually(lambda: api.get("/api/providers").json()[0]["interfaces"], {})
    expect(page.locator(".ag-provider").locator("dd", has_text="Anthropic Messages")).to_have_count(
        0
    )


def test_a_second_interface_that_is_not_accepted_is_not_saved_and_the_dialog_says_why(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    llm.messages_wants = "x-api-key"
    api.put("/api/secrets/LLM_KEY", json={"value": API_KEY}).raise_for_status()
    page = signed_in
    page.goto(f"{agents_url}/settings/providers")
    page.click("[data-new-provider]")
    dialog = page.locator("#provider-modal")
    dialog.get_by_label("Kind").select_option("openai_compatible")
    dialog.locator("#pv-name").fill("Gateway")
    dialog.get_by_label("Base URL").fill(llm.url())
    dialog.get_by_label("Secret with the API key").fill("LLM_KEY")
    dialog.get_by_text("Allow unencrypted connection (HTTP)").click()
    dialog.locator(
        "[data-offer]"
    ).click()  # the key form stays Authorization: Bearer, which this gateway refuses
    dialog.locator("[data-submit]").click()
    expect(dialog.locator("[data-form-error]")).to_contain_text(
        'try the key form "x-api-key" instead of "bearer"'
    )
    expect(dialog).to_be_visible()
    assert api.get("/api/providers").json() == []


def test_the_dialog_for_opencodes_own_service_shows_its_fixed_address_and_asks_for_no_endpoint(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """OpenCode Zen (ADR-184, 5.5): the address is shown and cannot be typed into, the dialog takes no base URL, no interfaces, no models by hand
    and has no default choice (OpenCode uses this provider, an internal agent does not), and the name it suggests follows the kind."""
    page = signed_in
    page.goto(f"{agents_url}/settings/providers")
    page.click("[data-new-provider]")
    dialog = page.locator("#provider-modal")
    name = dialog.locator("#pv-name")
    address = dialog.get_by_label("Address (fixed)")
    expect(
        address
    ).to_be_hidden()  # a new provider starts as OpenRouter, which shows no address field
    expect(name).to_have_value("OpenRouter")
    dialog.get_by_label("Kind").select_option("opencode_zen")
    expect(address).to_be_visible()
    expect(address).to_have_value("https://opencode.ai/inference/openai/v1")
    expect(address).to_have_attribute("readonly", "")
    expect(name).to_have_value("OpenCode Zen")  # the suggestion of the first kind went with it
    expect(dialog.get_by_label("Base URL")).to_be_hidden()
    expect(dialog.locator("[data-interfaces]")).to_be_hidden()
    expect(dialog.get_by_label(re.compile("^Models defined by hand"))).to_be_hidden()
    expect(dialog.locator("[data-default-choice]")).to_be_hidden()
    expect(dialog.get_by_label("Secret with the API key")).to_be_visible()
    dialog.get_by_label("Kind").select_option("openai_compatible")
    expect(address).to_be_hidden()
    expect(name).to_have_value("")  # the suggestion goes with the kind
    expect(dialog.get_by_label("Base URL")).to_be_visible()
    expect(dialog.locator("[data-default-choice]")).to_be_visible()
    dialog.get_by_label("Kind").select_option("opencode_zen")
    name.fill("My own name")
    dialog.get_by_label("Kind").select_option("openrouter")
    expect(name).to_have_value("My own name")  # what the user typed stays


@pytest.mark.slow(
    reason="starts a server of its own: the row of the provider is written into its database, no request creates this kind without the service"
)
def test_a_provider_of_opencodes_own_service_has_a_card_without_the_tools_of_an_endpoint(
    page: Page, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """The card names the kind and shows the fixed address, its list offers no model by hand, its dialog shows the address read-only without a
    default choice, and the kind is not offered again (there is one)."""
    data = tmp_path_factory.mktemp("agents-zen")
    server = _serve(data, api_token=TOKEN, secret_key="k" * 40)
    url = next(server)
    try:
        with closing(sqlite3.connect(data / "openartifact.db")) as database:
            database.execute(
                "INSERT INTO llm_providers (id, kind, name, secret_name, allow_http, is_default, interfaces, created_at, updated_at) "
                "VALUES ('zen1', 'opencode_zen', 'Zen', 'ZEN_KEY', 0, 0, '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
            database.execute(
                "INSERT INTO llm_models (id, provider_id, model_id, label, source, enabled, available, created_at, updated_at) "
                "VALUES ('m1', 'zen1', 'kimi-k3', 'Kimi K3', 'fetched', 1, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
            database.commit()
        page.goto(f"{url}/login")
        page.fill("#token", TOKEN)
        page.click("button[type=submit]")
        page.goto(f"{url}/settings/providers")
        card = page.locator(".ag-provider")
        expect(card.locator(".ag-chips")).to_contain_text("OpenCode Zen")
        expect(
            card.locator("dd", has_text="https://opencode.ai/inference/openai/v1")
        ).to_be_visible()
        expect(card.locator("dd", has_text="OpenAI chat")).to_be_visible()
        card.locator("summary").click()
        expect(card.locator(".ag-model")).to_have_count(1)
        expect(card.locator('input[placeholder="model-id"]')).to_have_count(
            0
        )  # its models come from its own list: none by hand
        expect(card.get_by_role("button", name="Add model")).to_have_count(0)
        card.get_by_label("Edit provider Zen").click()
        dialog = page.locator("#provider-modal")
        expect(dialog.get_by_label("Address (fixed)")).to_have_value(
            "https://opencode.ai/inference/openai/v1"
        )
        expect(dialog.locator("[data-default-choice]")).to_be_hidden()
        expect(dialog.get_by_label("Base URL")).to_be_hidden()
        dialog.get_by_role("button", name="Cancel").click()
        page.click("[data-new-provider]")
        expect(
            dialog.locator('#pv-kind option[value="opencode_zen"]')
        ).to_be_disabled()  # there is one
    finally:
        next(server, None)  # the end of the generator stops the server


# ── the page of an agent ─────────────────────────────────────────────


def _option(editor: Locator, key: str) -> None:
    """Flip an option of the agent editor's options panel (opened first when it is closed)."""
    panel = editor.locator("[data-options]")
    if panel.get_attribute("data-state") != "open":
        panel.locator("[data-options-toggle]").click()
    panel.locator(f'[data-option="{key}"] [role=switch]').click()


def _add_setting(editor: Locator, group: str, label: str) -> None:
    editor.locator(f'[data-settings="{group}"] [data-settings-add]').click()
    editor.page.get_by_role("menuitem", name=re.compile(rf"^{re.escape(label)}( ·|$)")).click()


def _tab(editor: Locator, name: str) -> None:
    editor.get_by_role("tab", name=name, exact=True).click()


def test_an_agent_is_written_published_previewed_and_rolled_back(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    _provider(api, llm)
    page = signed_in
    page.goto(f"{agents_url}/agents")
    page.click("[data-new-agent]")
    page.locator("#agent-modal").get_by_label("Name", exact=True).fill("Triage")
    page.locator("#agent-modal [data-submit]").click()
    expect(page).to_have_url(re.compile(r"/agents/[0-9a-f-]{36}$"))
    editor = page.locator("[data-agent-editor]")
    expect(editor.locator("[data-agent-name]")).to_have_text("Triage")
    expect(editor.locator("[data-chips]")).to_contain_text("Not published")
    _option(editor, "inputs")
    _tab(editor, "Inputs")
    editor.locator("[data-add-input]").click()
    row = editor.locator(".ag-input")
    row.get_by_label("Name", exact=True).fill("ticket")
    row.get_by_label("Required", exact=True).select_option("required")
    expect(row.get_by_label("Default")).to_be_disabled()  # a required input has no default
    _tab(editor, "Prompts")
    editor.get_by_label("User prompt").fill("Analyse: ${input.ticket} and ${input.missing}")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-problems] li")).to_have_text(
        ["User prompt: ${input.missing} is not a declared input (it declares: ticket)"]
    )
    editor.locator("[data-publish]").click()
    expect(editor.locator("[data-save-error]")).to_contain_text("is not a declared input")
    editor.get_by_label("User prompt").fill("Analyse: ${input.ticket}")
    editor.locator("[data-publish]").click()
    expect(editor.locator("[data-notice]")).to_contain_text("Published as version 1")
    expect(editor.locator("[data-chips]")).to_contain_text("v1 published")
    expect(editor.locator("[data-versions] .ag-version")).to_have_count(1)
    expect(editor.locator("[data-draft-state]")).to_have_text(
        "The draft equals the published version 1."
    )

    # the preview fills the prompt with an example and sends nothing
    llm.hits.clear()
    _option(editor, "test")
    quick = editor.locator("[data-quick-test]")
    expect(quick).to_be_visible()  # a card on the right, not a tab
    expect(quick.get_by_label("Example for ticket")).to_have_attribute(
        "placeholder", "e.g. Login fails after the update"
    )  # a grey example of what goes in
    editor.get_by_label("Example for ticket").fill("T-42")
    editor.locator("[data-preview]").click()
    result = editor.locator("[data-preview-result]")
    expect(result.get_by_label("User prompt")).to_have_text("Analyse: T-42")
    expect(result).to_contain_text("Provider: Local · Model: small")
    expect(result.get_by_label("System prompt")).to_have_count(0)  # switched off: not shown
    assert llm.hits == []

    # a second version, then back to the first: a third one with the first one's content
    _option(editor, "system_prompt")
    _tab(editor, "Prompts")
    editor.get_by_role("textbox", name="System prompt").fill("Be brief.")
    expect(editor.locator("[data-draft-state]")).to_contain_text("not saved yet")
    editor.locator("[data-publish]").click()
    expect(editor.locator("[data-notice]")).to_contain_text("Published as version 2")
    expect(editor.locator("[data-notice]")).to_contain_text(
        "Changed: Use a system prompt, System prompt."
    )
    _tab(editor, "Versions & use")
    editor.get_by_label("Publish version 1 again").click()
    page.locator("#confirm-modal [data-confirm]").click()
    expect(editor.locator("[data-notice]")).to_contain_text(
        "Version 1 is published again as version 3"
    )
    rows = editor.locator("[data-versions] .ag-version")
    expect(rows).to_have_count(3)
    expect(rows.nth(0)).to_contain_text("Rollback to version 1")
    expect(rows.nth(0)).to_contain_text("In use")
    agent = api.get("/api/agents").json()[0]
    assert agent["published_number"] == 3
    assert (
        api.get(f"/api/agents/{agent['id']}").json()["published"]["system_prompt_enabled"] is False
    )

    # inactive, and back in the list
    editor.locator("[data-active]").click()
    expect(editor.locator("[data-chips]")).to_contain_text("Inactive")
    page.goto(f"{agents_url}/agents")
    item = page.locator(".mg-card")
    expect(item.locator(".mg-card__name")).to_have_text("Triage")
    expect(item.locator(".mg-card__chips")).to_contain_text("Inactive")
    expect(item.locator(".mg-card__chips")).to_contain_text("v3 published")


# ── the node ─────────────────────────────────────────────────────────


def test_the_agent_dialog_is_wide_and_draws_its_two_areas_side_by_side(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    """The agent block fills in after the agents are fetched; the dialog must still become wide for its two areas.

    The wide state was decided when the panel was drawn, before the block had its settings, so the dialog stayed at
    its narrow width and Definition and Behaviour stood one above the other (the container query needs 44 rem).
    """
    _provider(api, llm)
    agent = _agent(api)
    action = api.post("/api/actions", json={"name": "Answer"}).json()
    page = signed_in
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "agent")
    page.locator(".ge-node--agent").dblclick(position={"x": 30, "y": 5})
    inspector = page.locator(".ge-inspector")
    inspector.get_by_label("Agent", exact=True).select_option(agent["id"])
    expect(page.locator("#node-modal [data-node-version]")).to_have_text("v1")
    # Behaviour is an area only once it has something to show: "If the node fails" is optional, so it is added here
    add_setting(page, "If the node fails")
    columns = inspector.locator(".ge-settings__column")
    expect(columns).to_have_count(2)
    definition, behaviour = (columns.nth(i).bounding_box() for i in (0, 1))
    assert definition and behaviour
    assert behaviour["x"] >= definition["x"] + definition["width"] - 1, (
        "the two areas stand side by side"
    )
    wrap = inspector.locator(".ge-settings-wrap").bounding_box()
    rem = page.evaluate("parseFloat(getComputedStyle(document.documentElement).fontSize)")
    assert wrap and wrap["width"] >= 44 * rem, (
        f"room for two columns ({wrap['width']} px, 44 rem = {44 * rem})"  # type: ignore[index]  # `wrap and` above ends the test when it is None
    )


def test_the_inspector_shows_what_is_inherited_and_what_the_node_overrides(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    _provider(api, llm)
    agent = _agent(api)
    action = api.post("/api/actions", json={"name": "Answer"}).json()
    page = signed_in
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "agent")
    card = page.locator(".ge-node--agent")
    expect(card.locator(".ge-node__kind")).to_have_text("no agent yet")
    card.dblclick(position={"x": 30, "y": 5})
    inspector = page.locator(".ge-inspector")
    inspector.get_by_label("Agent", exact=True).select_option(agent["id"])
    expect(page.locator("#node-modal [data-node-version]")).to_have_text("v1")
    expect(inspector.locator(".ag-problems li")).to_have_text(
        ["required input 'ticket' is not mapped"]
    )
    expect(card.locator(".ge-node__kind")).to_have_text("Triage")

    inspector.get_by_label("Value for ${input.ticket}").fill("${var.ticket}")
    inspector.get_by_label("Value for ${input.ticket}").press("Enter")
    expect(inspector.locator(".ag-problems")).to_have_count(0)

    def stored() -> dict[str, Any]:
        nodes = api.get(graph_url(action)).json()["nodes"]
        return next(n for n in nodes if n["kind"] == "agent")["config"]  # type: ignore[no-any-return]

    eventually(lambda: stored()["inputs"], "ticket = ${var.ticket}")

    # the prompts are not drawn while they are the agent's own; the node offers them in "Add setting" with the agent's text
    prompt = inspector.locator('.ov[data-setting="user_prompt"]')
    expect(prompt).to_have_count(0)
    add_setting(page, "User prompt · Agent: ")
    expect(prompt).to_have_attribute("data-state", "editing")
    expect(prompt.locator(".ag-chip")).to_have_text("New override")
    prompt.get_by_label("Cancel overriding User prompt").click()
    expect(prompt).to_have_count(0)  # nothing was stored

    # the model and the limits are only shown once the node overrides them; the rest waits in "Add setting"
    expect(inspector.locator('.ov[data-setting="temperature"]')).to_have_count(0)
    add_setting(page, "Temperature · Agent: 0.2")  # the menu names the value the agent supplies
    temperature = inspector.locator('.ov[data-setting="temperature"]')
    expect(temperature).to_have_attribute("data-state", "editing")
    expect(temperature.locator(".ag-chip")).to_have_text("New override")
    expect(temperature.get_by_label("Temperature", exact=True)).to_have_value(
        "0.2"
    )  # a suggestion to start from
    page.wait_for_timeout(600)
    assert (
        "temperature" not in stored() or stored()["temperature"] is None
    )  # nothing is stored for it yet

    temperature.get_by_label(
        "Cancel overriding Temperature"
    ).click()  # abandoning it leaves nothing behind
    expect(inspector.locator('.ov[data-setting="temperature"]')).to_have_count(0)
    assert stored().get("temperature") is None

    add_setting(page, "Temperature")
    temperature = inspector.locator('.ov[data-setting="temperature"]')
    temperature.get_by_label("Temperature", exact=True).fill("1.5")
    temperature.get_by_label("Temperature", exact=True).press(
        "Enter"
    )  # committing a value makes the override
    eventually(lambda: stored()["temperature"], 1.5)
    expect(temperature).to_have_attribute("data-state", "overridden")
    expect(temperature.locator(".ag-chip")).to_have_text("Overridden")
    expect(temperature.locator(".ov__value")).to_have_text("Agent: 0.2")

    # a value the agent does not set can be overridden too; the server's bounds apply
    add_setting(page, "Max tokens")
    tokens = inspector.locator('.ov[data-setting="max_tokens"]')
    expect(tokens).to_have_attribute("data-state", "editing")
    tokens.get_by_label("Max tokens", exact=True).fill("9000")
    tokens.get_by_label("Max tokens", exact=True).press("Enter")
    expect(tokens.locator(".field__error")).to_contain_text("must be 1 to 8192")
    tokens.get_by_label("Max tokens", exact=True).fill("64")
    tokens.get_by_label("Max tokens", exact=True).press("Enter")
    eventually(lambda: stored()["max_tokens"], 64)
    expect(card.locator(".ge-node__kind")).to_have_text("Triage · 2 overrides")
    page.keyboard.press("Escape")

    # a change of the agent reaches the fields the node does not override, and only those
    api.put(
        f"/api/agents/{agent['id']}/draft",
        json={**agent["draft"], "temperature": 0.9, "retries": 1},
    )
    api.post(f"/api/agents/{agent['id']}/publish").raise_for_status()
    page.reload()
    page.locator(".ge-node--agent").dblclick(position={"x": 30, "y": 5})
    inspector = page.locator(".ge-inspector")
    temperature = inspector.locator(
        '.ov[data-setting="temperature"]'
    )  # configured: shown without asking
    expect(temperature.get_by_label("Temperature", exact=True)).to_have_value("1.5")
    expect(temperature.locator(".ov__value")).to_have_text("Agent: 0.9")
    expect(inspector.locator('.ov[data-setting="retries"]')).to_have_count(0)
    inspector.get_by_role("button", name="Add setting").click()
    expect(
        page.get_by_role("menuitem", name="Retries · Agent: 1")
    ).to_be_visible()  # the new value reaches it
    page.keyboard.press("Escape")

    temperature.get_by_label("Use the agent's value for Temperature").click()
    eventually(lambda: stored()["temperature"], None)
    expect(inspector.locator('.ov[data-setting="temperature"]')).to_have_count(
        0
    )  # inherited again, so not shown
    inspector.get_by_text("Reset all 1 overrides").click()
    eventually(lambda: stored()["max_tokens"], None)
    expect(page.locator(".ge-node--agent .ge-node__kind")).to_have_text("Triage")


def test_a_long_prompt_of_the_agent_is_one_line_in_the_inspector(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    """The prompts are inherited from the agent and not drawn until the node overrides one; a prompt of thousands of
    characters is a preview of one line in the "Add setting" menu."""
    _provider(api, llm)
    long_prompt = (
        "**Primary Role**\n\nYou are the Gap Analyzer.\n\n"
        + "Check every claim against the evidence. " * 200
    )
    agent = _agent(api, system_prompt=long_prompt, system_prompt_enabled=True)
    action = api.post("/api/actions", json={"name": "Answer"}).json()
    page = signed_in
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "agent")
    page.locator(".ge-node--agent").dblclick(position={"x": 30, "y": 5})
    inspector = page.locator(".ge-inspector")
    inspector.get_by_label("Agent", exact=True).select_option(agent["id"])
    expect(page.locator("#node-modal [data-node-version]")).to_have_text("v1")
    # a prompt the node does not override is not drawn at all (nothing to see, nothing to scroll past)
    expect(inspector.locator('.ov[data-setting="system_prompt"]')).to_have_count(0)
    expect(inspector.locator('.ov[data-setting="user_prompt"]')).to_have_count(0)
    # the same in the menu that offers a setting to override
    page.locator(".ge-inspector").get_by_role("button", name="Add setting").click()
    options = page.locator("[role=menuitem], [role=option]")
    texts = [options.nth(i).inner_text() for i in range(options.count())]
    assert texts and all(len(text) < 120 for text in texts), texts
    shown = next(text for text in texts if text.startswith("System prompt"))
    assert "Agent: Primary Role" in shown and "…" in shown, shown


def test_the_request_of_an_agent_step_is_shown_with_its_attempts(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    _provider(api, llm)
    agent = _agent(api, system_prompt_enabled=True, system_prompt="Be brief.", retries=1)
    action = api.post("/api/actions", json={"name": "Answer"}).json()
    trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for edge in api.get(graph_url(action)).json()["edges"]:
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    ask = node(
        api,
        action,
        "agent",
        name="Ask",
        config={
            "agent_id": agent["id"],
            "inputs": "ticket = Login is broken",
            "request_timeout_seconds": 5,
        },
    )
    connect(api, action, trigger, "out", ask, "in")
    connect(api, action, ask, "pass", output, "pass")
    pipeline = build_pipeline(api, stages=1)
    api.patch(
        f"{graph_url(pipeline)}/nodes/{pipeline['stages'][0][1]['id']}",
        json={"definition_id": action["id"]},
    )
    llm.script = [
        (429, {"error": {"message": "slow down"}}, {"Retry-After": "0"}),
        (200, completion("Reset the password.")),
    ]
    task = api.post("/api/tasks", json={"title": "Item", "status": "backlog"}).json()
    api.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]}
    ).raise_for_status()
    run = wait_until(
        lambda: next(r for r in api.get("/api/runs").json() if r["task_id"] == task["id"]),
        lambda r: r["status"] == "done",
        timeout=30,
    )
    page = signed_in
    page.goto(f"{agents_url}/artifacts/{task['number']}/executions/{run['execution_id']}")
    page.get_by_label("Open Answer").click()  # into the action: its nodes are the steps
    page.locator("[data-node-id]", has_text="Ask").locator(".ef-path__main").click()
    step = page.locator("[data-panel-detail] .history-step")
    expect(step.locator("[data-step-facts]")).to_contain_text("Local: small")
    expect(step.locator("[data-step-facts]")).to_contain_text("18 tokens (11 in, 7 out)")
    expect(step.locator("[data-step-facts]")).to_contain_text("2 attempts")
    step.locator("[data-step-agent] > summary").click()
    detail = step.locator(".ag-detail")
    expect(detail.get_by_label("System prompt as sent")).to_have_text("Be brief.")
    expect(detail.get_by_label("User prompt as sent")).to_have_text("Analyse: Login is broken")
    expect(detail).to_contain_text("Agent: Triage (version 1)")
    expect(detail).to_contain_text("Set by the node itself: Request timeout (seconds)")
    attempts = detail.get_by_label("Attempts").locator("tbody tr")
    expect(attempts).to_have_count(2)
    expect(attempts.nth(0)).to_contain_text("HTTP 429: rate limited: slow down")
    expect(attempts.nth(1)).to_contain_text("Answered")
    inputs = detail.get_by_label("Inputs").locator("tbody tr")
    expect(inputs.nth(0)).to_contain_text("Login is broken")
    expect(inputs.nth(1)).to_contain_text("default")
    expect(page.locator("body")).not_to_contain_text(API_KEY)


def test_the_sidebar_stays_in_place_while_a_long_page_scrolls(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """The agent page is longer than a low window: the page scrolls, the navigation and the header do not."""
    agent = _agent(api)
    page = signed_in
    page.set_viewport_size({"width": 1270, "height": 420})
    page.goto(f"{agents_url}/agents/{agent['id']}")
    expect(page.locator("[data-agent-editor]")).to_be_visible()
    sidebar, header = page.locator(".sidebar"), page.locator(".app-header")
    expect(sidebar).to_be_visible()
    page.mouse.move(700, 300)
    page.mouse.wheel(0, 900)
    page.wait_for_function(  # the page really moved
        "() => window.scrollY > 0 || document.querySelector('.main').scrollTop > 0"
    )
    box, head = sidebar.bounding_box(), header.bounding_box()
    # Status & info starts level with the active area (no staircase under the tab bar)
    main_card = page.locator(".ag-card--panels").bounding_box()
    status = page.locator(".ag-status").bounding_box()
    assert main_card and status and abs(main_card["y"] - status["y"]) < 1
    assert box and head
    assert box["y"] == 0 and box["height"] == 420  # the navigation still fills the window
    assert head["y"] == 0  # and so does the header


# ── the editor's optional areas (ADR-045) ────────────────────────────


def _tabs(editor: Locator) -> list[str]:
    return [t for t in editor.locator("[data-ag-tabs] [role=tab]:visible").all_inner_texts()]


def test_a_new_agent_shows_only_the_prompts_and_the_options_switch_areas_on_and_off(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    agent = api.post("/api/agents", json={"name": "Plain"}).json()
    page = signed_in
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    expect(editor.get_by_label("User prompt")).to_be_visible()
    assert _tabs(editor) == ["Prompts", "Versions & use"]
    expect(editor.locator("[data-system-field]")).to_be_hidden()
    panel = editor.locator("[data-options]")
    expect(panel).to_have_attribute("data-state", "closed")  # closed when the page opens
    _option(editor, "system_prompt")
    expect(
        editor.get_by_role("textbox", name="System prompt")
    ).to_be_visible()  # in Prompts, no tab of its own
    _option(editor, "inputs")
    _option(editor, "limits")
    _option(editor, "test")
    assert _tabs(editor) == ["Prompts", "Inputs", "Runtime & Limits", "Versions & use"]
    expect(editor.locator("[data-quick-test]")).to_be_visible()
    expect(editor.get_by_role("tab", name="Prompts")).to_have_attribute(
        "aria-selected", "true"
    )  # no jump
    # typing survives a tab change and switching an area off and on again
    _tab(editor, "Inputs")
    editor.locator("[data-add-input]").click()
    editor.locator(".ag-input").get_by_label("Name", exact=True).fill("ticket")
    _tab(editor, "Runtime & Limits")
    _add_setting(editor, "limits", "Retries")
    editor.get_by_label("Retries", exact=True).fill("1")
    _tab(editor, "Inputs")
    expect(editor.locator(".ag-input").get_by_label("Name", exact=True)).to_have_value("ticket")
    _option(editor, "inputs")  # the tab that is shown goes: back to Prompts
    expect(editor.get_by_role("tab", name="Prompts")).to_have_attribute("aria-selected", "true")
    assert "Inputs" not in _tabs(editor)
    _option(editor, "inputs")
    _tab(editor, "Inputs")
    expect(editor.locator(".ag-input").get_by_label("Name", exact=True)).to_have_value("ticket")
    panel.locator("[data-options-toggle]").click()  # closing the panel changes nothing
    expect(panel).to_have_attribute("data-state", "closed")
    assert len(_tabs(editor)) == 4


def test_the_switches_are_kept_with_the_draft_and_quick_test_and_the_panel_are_not(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    agent = api.post("/api/agents", json={"name": "Kept"}).json()
    page = signed_in
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    editor.get_by_label("User prompt").fill("Hello")
    _option(editor, "limits")
    _option(editor, "test")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (stored["limits_enabled"], stored["inputs_enabled"]) == (True, False)
    assert "test" not in str(stored)  # Quick test is not part of the agent
    page.reload()
    editor = page.locator("[data-agent-editor]")
    expect(editor.get_by_label("User prompt")).to_have_value("Hello")
    expect(editor.locator("[data-options]")).to_have_attribute("data-state", "closed")
    assert _tabs(editor) == [
        "Prompts",
        "Runtime & Limits",
        "Versions & use",
    ]  # Quick test is off again
    # a switched-off area is kept, not deleted: Runtime & Limits off and on keeps its values
    _tab(editor, "Runtime & Limits")
    _add_setting(editor, "limits", "Retries")
    editor.get_by_label("Retries", exact=True).fill("1")
    _option(editor, "limits")
    _option(editor, "limits")
    _tab(editor, "Runtime & Limits")
    expect(editor.get_by_label("Retries", exact=True)).to_have_value("1")


# ── Runtime & Limits: optional settings (ADR-046) ──────────────────────


def test_model_and_limit_settings_are_added_removed_and_saved_as_not_set(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    _provider(api, llm)
    agent = api.post(
        "/api/agents", json={"name": "Settings", "draft": {"user_prompt": "Hi"}}
    ).json()
    page = signed_in
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _option(editor, "limits")
    _tab(editor, "Runtime & Limits")
    model, limits = (
        editor.locator('[data-settings="model"]'),
        editor.locator('[data-settings="limits"]'),
    )
    expect(model.locator(".setting")).to_have_count(0)  # nothing set
    expect(limits.locator(".settings-card__lead")).to_contain_text(
        "Defaults apply: no node time limit, 100 iterations"
    )
    # the menu offers only what is not added yet
    model.locator("[data-settings-add]").click()
    expect(page.get_by_role("menuitem")).to_have_text(
        [
            "Provider · default the default provider",
            "Model · default the provider's default model",
            "Fallback provider · default no fallback",
            "Fallback model · default no fallback",
            "Temperature · default the model's own",
            "Max tokens · default the model's own",
        ]
    )  # each with the default it overrides; the fallback model of ADR-173 is in this card too
    page.get_by_role("menuitem", name="Temperature").click()
    expect(model.get_by_label("Temperature", exact=True)).to_be_focused()
    model.locator("[data-settings-add]").click()
    expect(page.get_by_role("menuitem")).to_have_count(5)  # Temperature is added: not offered again
    page.keyboard.press("Escape")
    model.get_by_label("Temperature", exact=True).fill("0.4")
    _add_setting(editor, "model", "Model")
    expect(model.get_by_label("Model", exact=True)).to_contain_text("Default of the provider")
    model.get_by_label("Model", exact=True).select_option("small")
    _add_setting(editor, "limits", "Retries")
    expect(limits.get_by_label("Retries", exact=True)).to_have_attribute(
        "placeholder", "3"
    )  # the default, grey
    limits.get_by_label("Retries", exact=True).fill("1")
    for label in (
        "Request timeout",
        "Node time limit",
        "Max iterations",
        "Token budget",
        "Tool result limit",
        "Repeated call note after",
        "On limit",
    ):
        _add_setting(editor, "limits", label)
    expect(limits.get_by_label("Repeated call note after", exact=True)).to_have_attribute(
        "placeholder", "3"
    )  # the default, grey (card #436)
    limits.get_by_label("Repeated call note after", exact=True).fill("0")  # 0 switches the note off
    tool_result = limits.get_by_label("Tool result limit", exact=True)
    expect(tool_result).to_have_attribute("placeholder", "100000")  # the default, grey (ADR-170)
    expect(tool_result).not_to_have_attribute("max", re.compile(".*"))  # and no upper limit
    tool_result.fill("1000000")
    expect(
        limits.locator("[data-settings-add]")
    ).to_be_disabled()  # all eight are added (the two of the engine too, card #104; *On limit*, ADR-112; the note of a repeated call, card #436)
    limits.get_by_role("button", name="Remove Max iterations").click()
    expect(limits.locator("[data-settings-add]")).to_be_enabled()
    limits.get_by_role("button", name="Remove Request timeout").click()
    limits.get_by_role("button", name="Remove Node time limit").click()
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    draft = api.get(f"/api/agents/{agent['id']}").json()["draft"]
    assert (draft["temperature"], draft["model"], draft["retries"]) == (0.4, "small", 1)
    assert (draft["max_iterations"], draft["request_timeout_seconds"], draft["provider_id"]) == (
        None,
        None,
        None,
    )  # removed or never added: not set, not a default
    assert draft["repeat_hint_after"] == 0, "0 is stored: the note is off, not unset"
    assert draft["tool_result_chars"] == 1_000_000, "a million characters is accepted and stored"
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    expect(editor.locator('[data-settings="model"] .setting')).to_have_count(2)
    expect(editor.locator('[data-settings="limits"] .setting')).to_have_count(
        3
    )  # Retries, the tool result limit of a million, and the note of a repeated call stored as 0 (card #436)
    # a removed setting can be added again, empty
    editor.locator('[data-settings="limits"]').get_by_role("button", name="Remove Retries").click()
    _add_setting(editor, "limits", "Retries")
    expect(editor.get_by_label("Retries", exact=True)).to_have_value("")
    # an agent without provider and model is published: the node decides
    editor.locator('[data-settings="model"]').get_by_role("button", name="Remove Model").click()
    editor.locator("[data-publish]").click()
    expect(editor.locator("[data-notice]")).to_contain_text("Published as version 1")


def test_the_quick_test_explains_itself_in_its_name(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    agent = api.post("/api/agents", json={"name": "Hint", "draft": {"user_prompt": "Hi"}}).json()
    page = signed_in
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _option(editor, "test")
    name = editor.locator("[data-quick-test] .ag-hint")
    expect(name).to_have_text("Quick test")
    expect(name).to_have_attribute("title", re.compile("not an artifact id"))


# ── the inputs table ─────────────────────────────────────────────────


def test_the_inputs_table_has_a_required_column_and_a_description_only_when_one_is_added(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    agent = api.post(
        "/api/agents",
        json={
            "name": "Table",
            "draft": {
                "user_prompt": "${input.repo} ${input.branch}",
                "inputs": [
                    {"name": "repo", "required": True},
                    {"name": "branch", "default": "main"},
                ],
            },
        },
    ).json()
    page = signed_in
    # the column titles show in a wide panel; in a narrow one (below 52 rem) an input takes two rows and the titles go
    page.set_viewport_size({"width": 1700, "height": 900})
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Inputs")
    table = editor.locator("[data-inputs-table]")
    rows = table.locator(".ag-input")
    expect(rows).to_have_count(2)
    expect(rows.nth(0).get_by_label("Required", exact=True)).to_have_value("required")
    expect(rows.nth(0).get_by_label("Default", exact=True)).to_be_disabled()
    expect(rows.nth(1).get_by_label("Required", exact=True)).to_have_value("optional")
    expect(table.locator(".ag-inputs-head__description")).to_be_hidden()  # nobody has a description
    # the menu offers exactly the fitting action
    rows.nth(0).get_by_role("button", name="Input actions").click()
    expect(page.get_by_role("menuitem")).to_have_text(["Add description", "Remove input"])
    page.get_by_role("menuitem", name="Add description").click()
    expect(table.locator(".ag-inputs-head__description")).to_be_visible()
    rows.nth(0).get_by_label("Description", exact=True).fill("Repository name")
    rows.nth(1).get_by_role("button", name="Input actions").click()
    page.get_by_role("menuitem", name="Add description").click()
    rows.nth(1).get_by_label("Description", exact=True).fill("Branch name")
    rows.nth(0).get_by_role("button", name="Input actions").click()
    expect(page.get_by_role("menuitem")).to_have_text(["Remove description", "Remove input"])
    page.get_by_role("menuitem", name="Remove description").click()
    expect(
        table.locator(".ag-inputs-head__description")
    ).to_be_visible()  # the other one still has one
    expect(rows.nth(1).get_by_label("Description", exact=True)).to_have_value("Branch name")
    rows.nth(1).get_by_label("Required", exact=True).select_option("required")
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    inputs = api.get(f"/api/agents/{agent['id']}").json()["draft"]["inputs"]
    assert [(i["name"], i["required"], i["description"]) for i in inputs] == [
        ("repo", True, ""),
        ("branch", True, "Branch name"),
    ]
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Inputs")
    table = editor.locator("[data-inputs-table]")
    rows = table.locator(".ag-input")
    expect(rows.nth(1).get_by_label("Description", exact=True)).to_have_value("Branch name")
    rows.nth(1).get_by_role("button", name="Input actions").click()
    page.get_by_role("menuitem", name="Remove description").click()
    expect(table.locator(".ag-inputs-head__description")).to_be_hidden()  # the last one went
    rows.nth(0).get_by_role("button", name="Input actions").click()
    page.get_by_role("menuitem", name="Remove input").click()
    expect(rows).to_have_count(1)


def _input_names(rows: Locator) -> list[str]:
    return [rows.nth(i).get_by_label("Name", exact=True).input_value() for i in range(rows.count())]


def test_the_inputs_are_reordered_by_their_handle_and_the_order_is_saved(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """The handle at the left of a row is the only thing that moves it (a drag, or Arrow Up / Down on the focused handle);
    the order is a change of the draft and is what the agent stores."""
    agent = api.post(
        "/api/agents",
        json={
            "name": "Order",
            "draft": {
                "user_prompt": "${input.a} ${input.b} ${input.c}",
                "inputs": [{"name": "a"}, {"name": "b"}, {"name": "c"}],
            },
        },
    ).json()
    page = signed_in
    page.set_viewport_size({"width": 1700, "height": 900})
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Inputs")
    rows = editor.locator("[data-inputs-table] .ag-input")
    grips = editor.locator(".ag-input__grip")
    expect(grips).to_have_count(3)
    expect(grips.first).to_have_attribute("aria-label", "Drag to reorder")
    first = rows.first.bounding_box()
    handle = grips.first.bounding_box()
    name = rows.first.get_by_label("Name", exact=True).bounding_box()
    assert first and handle and name
    assert handle["x"] < name["x"], "the handle is the first thing in the row, left of the name"
    # a grip, not a button: no frame and no fill while it rests
    chrome = grips.first.evaluate(
        "e => { const s = getComputedStyle(e); return [s.borderTopColor, s.backgroundColor, s.boxShadow]; }"
    )
    assert (
        chrome[0] == "rgba(0, 0, 0, 0)" and chrome[1] == "rgba(0, 0, 0, 0)" and chrome[2] == "none"
    ), chrome
    assert _input_names(rows) == ["a", "b", "c"]
    expect(editor.locator("[data-save]")).to_be_disabled()  # nothing changed yet
    # the keyboard: the handle of "a" down one place
    grips.nth(0).focus()
    page.keyboard.press("ArrowDown")
    assert _input_names(rows) == ["b", "a", "c"]
    expect(grips.nth(1)).to_be_focused()  # the focus stays on the handle of the moved row
    expect(editor.locator("[data-inputs-live]")).to_have_text("a is now input 2 of 3")
    expect(editor.locator("[data-save]")).to_be_enabled()  # the order is a change of the draft
    # a text field of a row is still a text field: typing in it moves nothing
    rows.nth(2).get_by_label("Name", exact=True).click()
    page.keyboard.press("ArrowDown")
    assert _input_names(rows) == ["b", "a", "c"]
    # the pointer: "c" to the top
    grip = grips.nth(2).bounding_box()
    top = rows.first.bounding_box()
    assert grip and top
    mouse = page.mouse
    mouse.move(grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2)
    mouse.down()
    mouse.move(grip["x"] + grip["width"] / 2, top["y"] + 2, steps=12)
    mouse.up()
    assert _input_names(rows) == ["c", "b", "a"]
    editor.locator("[data-save]").click()
    expect(editor.locator("[data-draft-state]")).to_contain_text("The draft is saved")
    stored = api.get(f"/api/agents/{agent['id']}").json()["draft"]["inputs"]
    assert [i["name"] for i in stored] == ["c", "b", "a"]
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Inputs")
    assert _input_names(editor.locator("[data-inputs-table] .ag-input")) == ["c", "b", "a"]
    # a narrow window breaks a row into pairs: the handle stays visible inside its row and does not overlap the name
    page.set_viewport_size({"width": 700, "height": 900})
    row = editor.locator("[data-inputs-table] .ag-input").first
    expect(row.locator(".ag-input__grip")).to_be_visible()
    box, grip_box = row.bounding_box(), row.locator(".ag-input__grip").bounding_box()
    name_box = row.get_by_label("Name", exact=True).bounding_box()
    assert box and grip_box and name_box
    assert box["x"] <= grip_box["x"] and grip_box["x"] + grip_box["width"] <= name_box["x"]


# ── Versions & use (ADR-047) ─────────────────────────────────────────


def test_versions_and_use_show_where_the_agent_runs_and_a_reference_is_removed_after_asking(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    agent = _agent(api)
    actions = []
    for name in ("Triage action", "Release action"):
        action = api.post("/api/actions", json={"name": name}).json()
        node(api, action, "agent", name=f"Ask {name.split()[0]}", config={"agent_id": agent["id"]})
        actions.append(action)
    page = signed_in
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Versions & use")
    uses = editor.locator("[data-uses] .ag-use")
    expect(uses).to_have_count(2)
    expect(uses.nth(0)).to_contain_text("Agent node · Action:")
    # the two columns: Used by on the left, Versions on the right
    left = editor.locator(".ag-uses-card").bounding_box()
    right = editor.locator(".ag-versions-card").bounding_box()
    assert left and right and left["x"] < right["x"] and abs(left["y"] - right["y"]) < 1
    versions = editor.locator("[data-versions] .ag-version")
    expect(versions).to_have_count(1)
    expect(versions.first).to_contain_text("In use")
    # Cancel changes nothing
    triage = uses.filter(has_text="Triage action")
    triage.get_by_role("button", name=re.compile("Remove the reference")).click()
    dialog = page.locator("#reference-modal")
    expect(dialog.locator(".modal__title")).to_have_text("Remove agent reference?")
    expect(dialog).to_contain_text("This will remove the connection to this agent from the action:")
    expect(dialog.locator(".confirm-text__subject")).to_have_text("Triage action")
    expect(dialog).to_contain_text("future executions may fail until the node is reconfigured")
    dialog.get_by_role("button", name="Cancel").click()
    assert len(api.get(f"/api/agents/{agent['id']}/uses").json()) == 2
    # confirmed: only that reference goes
    triage.get_by_role("button", name=re.compile("Remove the reference")).click()
    dialog.locator("[data-confirm]").click()
    expect(uses).to_have_count(1)
    expect(uses.first).to_contain_text("Release action")
    assert [u["graph_name"] for u in api.get(f"/api/agents/{agent['id']}/uses").json()] == [
        "Release action"
    ]
    assert api.get(f"/api/agents/{agent['id']}").status_code == 200
    # Open goes to the action, selects the node and offers the way back
    uses.first.get_by_role("link", name=re.compile("^Open")).click()
    expect(page).to_have_url(re.compile(r"/actions/release-action"))
    expect(page.locator(".ge-node--agent.is-selected")).to_have_count(1)
    back = page.locator("[data-back]")
    expect(back).to_have_text("Back to Triage")
    back.click()
    expect(page).to_have_url(re.compile(rf"/agents/{agent['id']}$"))


def test_publish_again_makes_a_new_version_in_use_and_the_empty_states_say_so(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    fresh = api.post("/api/agents", json={"name": "Fresh", "draft": {"user_prompt": "Hi"}}).json()
    page = signed_in
    page.goto(f"{agents_url}/agents/{fresh['id']}")
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Versions & use")
    expect(editor.locator("[data-uses-empty]")).to_have_text(
        "This agent is not used by any actions yet."
    )
    expect(editor.locator("[data-versions-empty]")).to_have_text("No published versions yet.")
    api.post(f"/api/agents/{fresh['id']}/publish").raise_for_status()
    api.put(f"/api/agents/{fresh['id']}/draft", json={"user_prompt": "Hello"}).raise_for_status()
    api.post(f"/api/agents/{fresh['id']}/publish").raise_for_status()
    page.reload()
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Versions & use")
    versions = editor.locator("[data-versions] .ag-version")
    expect(versions).to_have_count(2)
    expect(versions.nth(0)).to_contain_text("In use")
    expect(versions.nth(1)).not_to_contain_text("In use")
    versions.nth(1).get_by_role("button", name="Publish version 1 again").click()
    page.locator("#confirm-modal [data-confirm]").click()
    expect(versions).to_have_count(3)
    expect(versions.nth(0)).to_contain_text("Version 3")
    expect(versions.nth(0)).to_contain_text("In use")
    expect(versions.nth(0)).to_contain_text("Rollback to version 1")
    published = api.get(f"/api/agents/{fresh['id']}").json()
    assert published["published"]["user_prompt"] == "Hi" and published["published_number"] == 3


# ── the identity header (ADR-048) ────────────────────────────────────


def test_the_header_edits_name_and_description_in_place_and_the_pencil_opens_the_dialog(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    long = "A longer description that wraps to the next line because it exceeds the width. " * 3
    agent = api.post(
        "/api/agents",
        json={"name": "Header", "description": long.strip(), "draft": {"user_prompt": "Hi"}},
    ).json()
    page = signed_in
    page.set_viewport_size({"width": 1600, "height": 900})
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    name, about = editor.locator("[data-agent-name]"), editor.locator(".identity__about")
    pencil = editor.locator("[data-rename]")
    # the editor is hidden until the page has read the agent, and a hidden element has no box: wait for the drawn header
    expect(name).to_have_text("Header")
    # name and badges share a line; the description below has its own maximum width and wraps
    title_box, chips_box = name.bounding_box(), editor.locator("[data-chips]").bounding_box()
    assert (
        title_box
        and chips_box
        and abs(
            (title_box["y"] + title_box["height"] / 2) - (chips_box["y"] + chips_box["height"] / 2)
        )
        < 8
    )
    about_box = about.bounding_box()
    width = page.evaluate(
        "() => parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--identity-text-width')) * parseFloat(getComputedStyle(document.documentElement).fontSize)"
    )
    assert (
        about_box and about_box["width"] <= width + 1 and about_box["height"] > 40
    )  # wrapped, not wider
    tabs_box = editor.locator("[data-ag-tabs]").bounding_box()
    assert tabs_box and abs(about_box["width"] - tabs_box["width"]) > 1  # not tied to the tab bar
    # the pencil sits after the last line, its bottom on the line's bottom
    pencil_box = pencil.bounding_box()
    assert (
        pencil_box
        and abs((pencil_box["y"] + pencil_box["height"]) - (about_box["y"] + about_box["height"]))
        < 8
    )
    # a click on the name edits it in place; Escape discards, Enter saves
    name.click()
    field = name.locator("input")
    expect(field).to_be_focused()
    field.fill("Other")
    field.press("Escape")
    expect(name).to_have_text("Header")
    name.click()
    name.locator("input").fill("Renamed")
    name.locator("input").press("Enter")
    expect(name).to_have_text("Renamed")
    assert api.get(f"/api/agents/{agent['id']}").json()["name"] == "Renamed"
    # an empty name is not saved (the validation stays)
    name.click()
    name.locator("input").fill("")
    name.locator("input").press("Enter")
    expect(name).to_have_text("Renamed")
    # the description, too, and it may be emptied
    editor.locator("[data-agent-description]").click()
    area = editor.locator("[data-agent-description] textarea")
    area.fill("Short one")
    area.press("Enter")
    expect(editor.locator("[data-agent-description]")).to_have_text("Short one")
    editor.locator("[data-agent-description]").click()
    editor.locator("[data-agent-description] textarea").fill("")
    editor.locator("[data-agent-description] textarea").press("Enter")
    expect(editor.locator("[data-agent-description]")).to_have_text("Add a description")
    assert api.get(f"/api/agents/{agent['id']}").json()["description"] == ""
    # the pencil still opens the full dialog
    pencil.click()
    dialog = page.locator("#name-modal")
    expect(dialog).to_be_visible()
    expect(dialog.locator("#name-modal-field-name")).to_have_value("Renamed")
    dialog.locator("#name-modal-field-description").fill("From the dialog")
    dialog.locator("[data-submit]").click()
    expect(editor.locator("[data-agent-description]")).to_have_text("From the dialog")
    expect(editor.locator("[data-chips]")).to_contain_text("Active")  # badges unaffected


# ── a version, read-only, and leaving with unsaved changes (ADR-049) ─


def test_a_published_version_is_shown_read_only_before_it_is_published_again(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    draft = {
        "user_prompt": "First ${input.ticket}",
        "inputs": [{"name": "ticket", "required": True}],
    }
    agent = api.post("/api/agents", json={"name": "Shown", "draft": draft}).json()
    api.post(f"/api/agents/{agent['id']}/publish").raise_for_status()
    api.put(f"/api/agents/{agent['id']}/draft", json={"user_prompt": "Second"}).raise_for_status()
    api.post(f"/api/agents/{agent['id']}/publish").raise_for_status()
    page = signed_in
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Versions & use")
    editor.get_by_role("button", name="Show version 1").click()
    dialog = page.locator("#version-modal")
    expect(dialog.locator(".modal__title")).to_have_text("Version 1")
    expect(dialog.locator("[data-version-panel=prompts] .ag-pre").first).to_have_text(
        "First ${input.ticket}"
    )
    expect(
        dialog.locator("[data-version-panel=prompts] textarea, [data-version-panel=prompts] input")
    ).to_have_count(0)  # read only
    dialog.get_by_role("tab", name="Inputs").click()
    expect(dialog.locator("[data-version-panel=inputs] td").first).to_have_text("ticket")
    expect(
        dialog.get_by_role("tab", name="Runtime & Limits")
    ).to_be_hidden()  # that version set none
    expect(dialog.locator("[data-version-facts]")).to_contain_text("Read only")
    # the version in use has no "Publish again"; an older one has, and it asks with the accent, not red
    dialog.get_by_role("button", name="Publish again").click()
    confirm = page.locator("#confirm-modal")
    expect(confirm.locator("[data-confirm]")).to_have_class(re.compile(r"\bbutton--primary\b"))
    confirm.locator("[data-confirm]").click()
    expect(editor.locator("[data-versions] .ag-version")).to_have_count(3)
    expect(editor.get_by_role("button", name="Show version 3")).to_have_count(
        0
    )  # in use: the tabs show it
    expect(editor.get_by_role("button", name="Show version 1")).to_be_visible()


def test_leaving_with_unsaved_changes_asks_in_the_page_and_can_save_or_leave(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    agent = api.post("/api/agents", json={"name": "Leaving", "draft": {"user_prompt": "Hi"}}).json()
    page = signed_in
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    native: list[str] = []

    def on_dialog(d: Dialog) -> None:
        native.append(d.type)
        d.dismiss()

    page.on("dialog", on_dialog)
    editor.get_by_label("User prompt").fill("Changed")
    editor.locator(".ag-back").click()
    leave = page.locator("#leave-modal")
    expect(leave).to_be_visible()
    leave.get_by_role("button", name="Stay").click()
    expect(page).to_have_url(re.compile(rf"/agents/{agent['id']}$"))
    editor.locator(".ag-back").click()
    leave.get_by_role("button", name="Save and leave").click()
    expect(page).to_have_url(re.compile(r"/agents$"))
    assert api.get(f"/api/agents/{agent['id']}").json()["draft"]["user_prompt"] == "Changed"
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    editor.get_by_label("User prompt").fill("Thrown away")
    editor.locator(".ag-back").click()
    page.locator("#leave-modal").get_by_role("button", name="Leave without saving").click()
    expect(page).to_have_url(re.compile(r"/agents$"))
    assert api.get(f"/api/agents/{agent['id']}").json()["draft"]["user_prompt"] == "Changed"
    assert native == []  # the browser's own question never came for the page's links


def _agent_dialog(page: Page, agents_url: str, api: httpx.Client, agent: dict[str, Any]) -> Locator:
    action = api.post("/api/actions", json={"name": "Answer"}).json()
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "agent")
    page.locator(".ge-node--agent").dblclick(position={"x": 30, "y": 5})
    inspector = page.locator(".ge-inspector")
    inspector.get_by_label("Agent", exact=True).select_option(agent["id"])
    expect(page.locator("#node-modal [data-node-version]")).to_be_visible()
    return inspector


_BOXES = """(selectors) => selectors.map((selector) => {
  const r = document.querySelector(selector).getBoundingClientRect();
  return {x: r.x, y: r.y, width: r.width, height: r.height};
})"""


def _settled_boxes(page: Page, *selectors: str) -> list[Any]:
    """The boxes of the elements, all read in one instant, once two such readings in a row agree (the window animates when it opens). Read one after
    the other, two boxes of a moving window come from two moments and differ by the distance it moved in between."""
    last: Any = None
    for _ in range(60):
        now = page.evaluate(_BOXES, list(selectors))
        if now == last:
            return now  # type: ignore[no-any-return]
        last = now
        page.wait_for_timeout(50)
    return last  # type: ignore[no-any-return]


def test_the_version_is_a_badge_next_to_the_close_button_and_opens_the_agent_after_a_question(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    _provider(api, llm)
    agent = _agent(api)
    page = signed_in
    inspector = _agent_dialog(page, agents_url, api, agent)
    badge = page.locator("#node-modal [data-node-version]")
    expect(badge).to_have_text("v1")
    expect(badge).to_have_attribute("title", re.compile(r"^Version published at .+\d"))
    # the window may still be opening: measure when both boxes stand still (a measurement in the middle of the animation made this flaky)
    close, box = _settled_boxes(
        page, "#node-modal [data-modal-close]", "#node-modal [data-node-version]"
    )
    assert box["x"] + box["width"] <= close["x"] + 1, "left of the X"
    assert abs(box["y"] + box["height"] / 2 - (close["y"] + close["height"] / 2)) < 6, "same line"
    expect(inspector.locator(".ag-node__status")).to_have_count(0)  # the line of text is gone
    expect(inspector.get_by_role("link", name="Open agent")).to_have_count(0)
    badge.click()
    question = page.locator("#confirm-modal")
    expect(question).to_contain_text("Open the agent")
    question.get_by_role("button", name="Open agent").click()
    page.wait_for_url(f"{agents_url}/agents/{agent['id']}")


def test_the_node_has_no_switch_for_the_system_prompt_and_delete_and_add_guard_share_a_line(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    _provider(api, llm)
    agent = _agent(api)
    page = signed_in
    inspector = _agent_dialog(page, agents_url, api, agent)
    expect(inspector.get_by_text("Use system prompt")).to_have_count(0)
    # an override of the system prompt is all it takes: Add setting, System prompt
    expect(inspector.locator('[data-setting="system_prompt"]')).to_have_count(
        0
    )  # not set: not shown
    expect(inspector.get_by_text("Not set")).to_have_count(0)
    expect(inspector.get_by_text("comes from the artifact")).to_have_count(0)
    inspector.get_by_role("button", name="Add setting").click()
    page.get_by_role("menuitem", name=re.compile("^System prompt")).click()
    prompt = inspector.locator('[data-setting="system_prompt"] textarea')
    expect(prompt).to_be_visible()
    # Add setting and Reset all stand on one line once an override exists
    prompt.fill("Be brief.")
    prompt.press("Control+Enter")
    reset = inspector.get_by_role("button", name=re.compile("^Reset all"))
    expect(reset).to_be_visible()
    add_box = _box(inspector.get_by_role("button", name="Add setting"))
    reset_box = _box(reset)
    assert abs(add_box["y"] - reset_box["y"]) < 4 and reset_box["x"] > add_box["x"]
    # Add guard and Delete: one line at the right, as wide as their text, Delete last; no empty Guards area
    delete = _box(inspector.get_by_role("button", name="Delete"))
    guard = _box(inspector.get_by_role("button", name="Add guard"))
    assert abs(delete["y"] - guard["y"]) < 2 and guard["x"] < delete["x"], "one line, Delete last"
    panel = _box(inspector.locator(".ge-settings-wrap"))
    assert delete["x"] + delete["width"] >= panel["x"] + panel["width"] - 2, "flush right"
    assert delete["width"] + guard["width"] < panel["width"] / 2, "as wide as the text"
    expect(inspector.get_by_text("No guard watches")).to_have_count(0)
    expect(inspector.locator("[data-guard-section] h3")).to_be_hidden()


def test_an_add_setting_menu_opened_before_the_agent_is_in_is_closed_when_the_settings_are_drawn_again(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """Choosing the agent is several requests (the node, the agent, its preview) before the window draws its settings again with what the agent
    supplies. A menu opened in between lists what a node without an agent offers: the redraw replaces its button, so the menu goes with it."""
    agent = _agent(api, user_prompt="Fix it", inputs=[])
    action = api.post("/api/actions", json={"name": "Stale menu"}).json()
    page = signed_in
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "agent")
    page.locator(".ge-node--agent").dblclick(position={"x": 30, "y": 5})
    modal = page.locator("#node-modal")
    expect(modal).to_be_visible()
    held: list[Route] = []
    released: list[bool] = []

    def hold(route: Route) -> None:
        if released:
            route.continue_()
        else:
            held.append(route)

    page.route(re.compile(r".*/api/agents/[^/?]+/preview$"), hold)
    add = modal.get_by_role("button", name="Add setting", exact=True)
    runtime = page.get_by_role("menuitem", name=re.compile("^Runtime"))
    modal.get_by_label("Agent", exact=True).select_option(agent["id"])
    eventually(lambda: bool(held), True, page=page)  # the preview is asked for and held back
    add.click()
    expect(page.get_by_role("menu")).to_be_visible()
    expect(page.get_by_role("menuitem").first).to_be_visible()
    expect(runtime).to_have_count(0)  # the list of a node without an agent
    released.append(True)
    for route in held:
        route.continue_()
    expect(modal.locator("[data-node-version]")).to_have_text(re.compile(r"v\d+"))  # drawn again
    expect(page.get_by_role("menu")).to_be_hidden()
    add.click()
    expect(runtime).to_be_visible()


def _box(el: Locator) -> dict[str, float]:
    box = el.bounding_box()
    assert box is not None
    return cast(dict[str, float], box)


# ── an action of another distribution in the row of a provider (ADR-131, addendum 23) ────────────────────────


def _install_example(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Make the example distribution findable by the server the test starts (a dist-info with its entry point, and its source on the path)."""
    from tests.e2e.conftest import BACKEND_DIR

    example = BACKEND_DIR / "examples" / "notes-distribution"
    info = tmp_path_factory.mktemp("site") / "openartifact_notes_example-0.1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: openartifact-notes-example\nVersion: 0.1.0\n"
    )
    (info / "entry_points.txt").write_text(
        "[openartifact.distributions]\nnotes = openartifact_notes_example:distribution\n"
    )
    monkeypatch.setenv("PYTHONPATH", f"{info.parent}:{example}")


def test_a_row_action_of_another_distribution_stands_after_the_built_in_ones_and_works(
    page: Page,
    llm: FakeLlm,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_example(tmp_path_factory, monkeypatch)
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    server = _serve(
        tmp_path_factory.mktemp("agents-example"),
        api_token=TOKEN,
        secret_key="k" * 40,
        llm_allow_private_networks="true",
    )
    url = next(server)
    try:
        with httpx.Client(base_url=url, headers=HEADERS, timeout=30) as api:
            _provider(api, llm)
        page.goto(f"{url}/login")
        page.fill("#token", TOKEN)
        page.click("button[type=submit]")
        expect(page.locator(".lane")).to_have_count(3)
        page.goto(f"{url}/settings/providers")
        tools = page.locator(".ag-provider__tools button")
        expect(tools).to_have_text(["Test", "Refresh models", "Edit", "Delete", "Notes"])
        expect(page.locator("[data-notes-block]")).to_have_count(
            1
        )  # the block of the providers page
        tools.nth(4).click()
        expect(page.locator("[data-alert]")).to_contain_text("Notes were asked about Local.")
        assert problems == []
    finally:
        next(server, None)  # the end of the generator stops the server


def test_a_column_of_another_distribution_is_on_the_agents_list_and_its_finding_in_the_system_window(
    page: Page,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-131, addendum 25: the example's column stands on the card of an agent, the pages of the other lists do not break on the manifest,
    and its check made a finding that the window of the system shows with the name of the distribution."""
    _install_example(tmp_path_factory, monkeypatch)
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    data = tmp_path_factory.mktemp("agents-example-column")
    server = _serve(data, api_token=TOKEN, secret_key="k" * 40)
    url = next(server)
    try:
        with httpx.Client(base_url=url, headers=HEADERS, timeout=30) as api:
            _agent(api)
        # the e2e server acknowledges the findings of its start (conftest); this one is unseen again, so the window opens
        with closing(sqlite3.connect(data / "openartifact.db")) as database:
            database.execute(
                "UPDATE startup_findings SET acknowledged_at = NULL WHERE code = 'notes:folder_missing'"
            )
            database.commit()
        page.goto(f"{url}/login")
        page.fill("#token", TOKEN)
        page.click("button[type=submit]")
        window = page.locator("#system-modal")
        row = window.locator("[data-finding]")
        expect(row).to_have_count(1)
        expect(row).to_contain_text("The distribution notes reports: The folder for notes")
        expect(window).to_have_attribute("data-armed", "true")
        window.locator("[data-system-ack-all]:visible").click()
        expect(window).not_to_be_visible()
        page.goto(f"{url}/agents")
        card = page.locator(".mg-card", has_text="Triage")
        expect(card.locator(".mg-card__facts")).to_contain_text("Notes: none for Triage")
        page.goto(f"{url}/pipelines")  # the same manifest, a list the column is not for
        expect(page.locator("[data-management]")).to_be_visible()
        assert problems == []
    finally:
        next(server, None)


# ── the providers as rows: the model tables are read when a page needs them ──


def _provider_requests(page: Page) -> list[str]:
    """The paths (with the query) of the requests to ``/api/providers`` the page sends from now on."""
    paths: list[str] = []

    def record(request: Any) -> None:
        path = request.url.split(request.url.split("/api/")[0], 1)[1]
        if path.startswith("/api/providers"):
            paths.append(path)

    page.on("request", record)
    return paths


def _second_provider(api: httpx.Client, llm: FakeLlm) -> dict[str, Any]:
    body = {
        "kind": "openai_compatible",
        "name": "Other",
        "base_url": llm.url(),
        "secret_name": "LLM_KEY",
        "allow_http": True,
        "default_model": "large",
    }
    response = api.post("/api/providers", json=body)
    assert response.status_code == 201, response.text
    for model in response.json()["models"]:  # both are on, the first provider's only one
        api.patch(
            f"/api/providers/{response.json()['id']}/models/{model['id']}", json={"enabled": True}
        ).raise_for_status()
    return response.json()  # type: ignore[no-any-return]


def test_the_providers_page_reads_the_rows_first_and_a_model_table_when_its_row_is_opened(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    provider = _provider(api, llm)
    _second_provider(api, llm)
    page = signed_in
    requested = _provider_requests(page)
    page.goto(f"{agents_url}/settings/providers")
    cards = page.locator(".ag-provider")
    expect(cards).to_have_count(2)
    expect(cards.first.locator(".ag-models > summary")).to_have_text("Models: 1 of 2 switched on")
    expect(cards.nth(1).locator(".ag-models > summary")).to_have_text("Models: 2 of 2 switched on")
    assert requested == ["/api/providers?view=summary"]  # no table was read for the first paint
    local = page.locator(f'.ag-provider[data-provider-id="{provider["id"]}"]')
    local.locator(".ag-models > summary").click()
    expect(local.locator(".ag-model")).to_have_count(2)
    assert requested == ["/api/providers?view=summary", f"/api/providers/{provider['id']}"]
    local.get_by_label("Use model large").check()  # the row stays open and shows the change
    expect(local.locator(".ag-models > summary")).to_have_text("Models: 2 of 2 switched on")
    expect(local.locator(".ag-model")).to_have_count(2)
    expect(local.locator(".ag-models")).to_have_attribute("open", "")


def test_the_agents_list_reads_the_provider_names_from_the_rows(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    provider = _provider(api, llm)
    _agent(api, provider_id=provider["id"], model="small")
    page = signed_in
    requested = _provider_requests(page)
    page.goto(f"{agents_url}/agents")
    card = page.locator(".mg-card", has_text="Triage")
    expect(card).to_contain_text("Local · small")
    assert requested == ["/api/providers?view=summary"]


def test_the_agent_editor_reads_the_rows_and_the_models_of_its_own_provider_then_the_models_of_one_it_picks(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    provider = _provider(api, llm)
    other = _second_provider(api, llm)
    agent = api.post(
        "/api/agents",
        json={
            "name": "Own",
            "draft": {"user_prompt": "Hi", "provider_id": provider["id"], "model": "small"},
        },
    ).json()
    page = signed_in
    requested = _provider_requests(page)
    page.goto(f"{agents_url}/agents/{agent['id']}")
    editor = page.locator("[data-agent-editor]")
    _tab(editor, "Runtime & Limits")
    model = editor.locator('[data-settings="model"]')
    expect(model.get_by_label("Model", exact=True)).to_have_value("small")
    expect(model.get_by_label("Model", exact=True).locator("option")).to_have_text(
        ["Default of the provider (small)", "small"]
    )
    assert sorted(requested) == sorted(
        ["/api/providers?view=summary", f"/api/providers/{provider['id']}"]
    )
    model.get_by_label("Provider", exact=True).select_option(other["id"])
    expect(model.get_by_label("Model", exact=True).locator("option")).to_have_text(
        ["Default of the provider (large)", "large", "small"]
    )
    assert requested.count(f"/api/providers/{other['id']}") == 1
    assert "/api/providers" not in requested  # the full list is never read


def test_the_agent_editor_asks_for_the_provider_rows_while_it_reads_the_agent(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    provider = _provider(api, llm)
    agent = api.post(
        "/api/agents",
        json={
            "name": "Own",
            "draft": {"user_prompt": "Hi", "provider_id": provider["id"], "model": "small"},
        },
    ).json()
    page = signed_in
    held: list[Route] = []
    page.route(f"**/api/agents/{agent['id']}", lambda route: held.append(route))
    with (
        page.expect_request("**/api/providers?view=summary"),
        page.expect_request(f"**/api/agents/{agent['id']}"),
    ):
        page.goto(f"{agents_url}/agents/{agent['id']}")
    # both were asked for, and the read of the agent is still held: the rows did not wait for it
    editor = page.locator("[data-agent-editor]")
    expect(editor).to_be_hidden()
    held[0].continue_()
    expect(editor.locator('[data-field="user_prompt"]')).to_have_value("Hi")
    _tab(editor, "Runtime & Limits")
    expect(
        editor.locator('[data-settings="model"]').get_by_label("Model", exact=True)
    ).to_have_value("small")
