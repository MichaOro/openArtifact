"""In the browser: the Assistant tab of Settings > Personal (ADR-125, cards #265 and #266).

The tab loads the setting and the lists of choices, the model list follows the provider, a save is one PUT, a refusal of the server
is shown at its field, and what was saved is there after a reload. There is no field for the system prompt: it is fixed in the code.
"""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.test_agents import _provider, agents_url, api, llm, signed_in

__all__ = ["agents_url", "api", "llm", "signed_in"]

URL = "/api/settings/assistant"


def _field(page: Page, key: str) -> Any:
    return page.locator(f'#st-panel-assistant [data-field="{key}"]')


def _reset(api: httpx.Client) -> None:
    api.put(
        URL,
        json={
            "provider_id": None,
            "model": None,
            "enabled_tools": [],
            "allow_writes": False,
            "max_iterations": 100,
            "token_budget": None,
            "total_timeout_seconds": 900,
        },
    ).raise_for_status()


def test_the_assistant_is_set_saved_refused_at_the_field_and_is_there_after_a_reload(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    local = _provider(api, llm)
    large = next(m for m in local["models"] if m["model_id"] == "large")
    api.patch(
        f"/api/providers/{local['id']}/models/{large['id']}", json={"enabled": True}
    ).raise_for_status()
    spare = api.post(
        "/api/providers",
        json={
            "kind": "openai_compatible",
            "name": "Spare",
            "base_url": llm.url(),
            "secret_name": "LLM_KEY",
            "allow_http": True,
            "default_model": "small",
        },
    ).json()
    _reset(api)
    tools = api.get(f"{URL}/options").json()["tools"]
    read = next(t["name"] for t in tools if t["kind"] == "read")
    write = next(t["name"] for t in tools if t["kind"] == "write")

    page = signed_in
    page.goto(f"{agents_url}/settings/personal#assistant")
    panel = page.locator("#st-panel-assistant")
    expect(page.get_by_role("tab", name="Assistant")).to_have_attribute("aria-selected", "true")
    expect(_field(page, "provider_id").locator("select")).to_be_visible()
    # no field for the system prompt, the runtime or the parallel sessions
    expect(panel.locator("textarea")).to_have_count(0)
    # (the tool descriptions come from the server and may use the word; the form's own text may not)
    others = panel.locator(".fv-section").filter(has_not=page.locator(".tp"))
    expect(others).to_have_count(2)
    texts = others.all_inner_texts()
    assert not re.search("system prompt|runtime", " ".join(texts), re.IGNORECASE)
    expect(_field(page, "max_parallel_sessions")).to_have_count(0)
    expect(panel.locator("[data-assistant-save]")).to_be_disabled()

    # the provider decides the models: the default provider has small and large, an empty choice is the provider's default
    model = _field(page, "model").locator("select")
    expect(model.locator("option")).to_have_text(
        ["Default model (Small model)", "large", "Small model"]
    )
    _field(page, "provider_id").locator("select").select_option(label="Local")
    model.select_option("large")
    expect(panel.locator("[data-assistant-status]")).to_have_text("Not saved")
    # the tools are a tree of providers and accesses, closed at first (card 292): open the two groups the chosen tools sit in
    expect(panel.locator(".tp__toggle[aria-expanded='false']")).to_have_count(
        5
    )  # two providers, three accesses
    _open(page, "openartifact", "read")
    _open(page, "openartifact", "write")
    panel.locator(f'[data-choice="{read}"]').check()
    panel.locator(f'[data-choice="{write}"]').check()
    _field(page, "allow_writes").locator('[role="switch"]').click()
    expect(_field(page, "allow_writes").locator('[role="switch"]')).to_have_attribute(
        "aria-checked", "true"
    )

    # a number outside the bounds: the server's message stands at the field and nothing is stored
    iterations = _field(page, "max_iterations").locator("input")
    iterations.fill("9999")
    panel.locator("[data-assistant-save]").click()
    error = _field(page, "max_iterations").locator("[data-error-for]")
    expect(error).to_contain_text("Requests per session: use a number from 1 to 500")
    assert api.get(URL).json()["provider_id"] is None
    expect(panel.locator("[data-assistant-status]")).to_have_text("Not saved")

    iterations.fill("40")
    expect(error).to_be_hidden()
    panel.locator("[data-assistant-save]").click()
    expect(panel.locator("[data-assistant-status]")).to_contain_text("Saved")
    stored = api.get(URL).json()
    assert (stored["provider_id"], stored["model"], stored["max_iterations"]) == (
        local["id"],
        "large",
        40,
    )
    assert stored["allow_writes"] is True and stored["enabled_tools"] == [read, write]
    expect(panel.locator("[data-assistant-save]")).to_be_disabled()

    # after a reload the stored values are there
    page.reload()
    expect(_field(page, "provider_id").locator("select")).to_have_value(local["id"])
    expect(_field(page, "model").locator("select")).to_have_value("large")
    _open(page, "openartifact", "read")
    _open(page, "openartifact", "write")
    expect(panel.locator(f'[data-choice="{read}"]')).to_be_checked()
    expect(panel.locator(f'[data-choice="{write}"]')).to_be_checked()
    expect(_field(page, "allow_writes").locator('[role="switch"]')).to_have_attribute(
        "aria-checked", "true"
    )
    expect(_field(page, "max_iterations").locator("input")).to_have_value("40")

    # another provider has other models: the chosen model is dropped, not kept for a provider that lacks it
    _field(page, "provider_id").locator("select").select_option(spare["id"])
    expect(_field(page, "model").locator("select")).to_have_value("")
    expect(_field(page, "model").locator("select option")).to_have_text(
        ["Default model (Small model)", "Small model"]
    )
    _reset(api)


def _switch(page: Page, provider: str, kind: str = "") -> Any:
    scope = f"{provider}:{kind}" if kind else provider
    return page.locator(f'#st-panel-assistant [data-tool-scope="{scope}"]')


def _toggle(page: Page, provider: str, kind: str = "") -> Any:
    section = page.locator(f'#st-panel-assistant [data-tool-provider="{provider}"]')
    if kind:
        section = section.locator(f'[data-tool-access="{kind}"]')
    return section.locator(".tp__toggle").first


def _open(page: Page, provider: str, kind: str = "") -> None:
    if _toggle(page, provider).get_attribute("aria-expanded") != "true":
        _toggle(page, provider).click()
    if kind and _toggle(page, provider, kind).get_attribute("aria-expanded") != "true":
        _toggle(page, provider, kind).click()


def _tool(page: Page, name: str) -> Any:
    return page.locator(f'#st-panel-assistant [data-field="enabled_tools"] [data-choice="{name}"]')


def test_the_accordion_switches_are_derived_from_the_single_tools(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    _provider(api, llm)
    _reset(api)  # a fresh install: no tool is on
    tools = api.get(f"{URL}/options").json()["tools"]
    oa_reads = [t["name"] for t in tools if t["provider"] == "openartifact" and t["kind"] == "read"]
    oa_writes = [
        t["name"] for t in tools if t["provider"] == "openartifact" and t["kind"] == "write"
    ]
    gh = [t["name"] for t in tools if t["provider"] == "github"]
    assert oa_reads and oa_writes and gh

    page = signed_in
    page.goto(f"{agents_url}/settings/personal#assistant")
    panel = page.locator("#st-panel-assistant")
    save = panel.locator("[data-assistant-save]")
    status = panel.locator("[data-assistant-status]")
    # the providers are accordions, closed at first, each with a switch (role switch) and a count of its own
    expect(panel.locator("[data-tool-provider] > .tp__head .tp__label")).to_have_text(
        ["OpenArtifact", "GitHub"]
    )
    for provider in ("openartifact", "github"):
        expect(_toggle(page, provider)).to_have_attribute("aria-expanded", "false")
        expect(_switch(page, provider)).to_have_attribute("role", "switch")
        expect(_switch(page, provider)).to_have_attribute("aria-checked", "false")
    expect(_tool(page, oa_reads[0])).to_be_hidden()
    expect(
        panel.locator(".tp__hint")
    ).to_be_visible()  # nothing is on: the assistant can only answer
    expect(panel.locator(".tp__count").first).to_have_text(f"0 of {len(oa_reads) + len(oa_writes)}")

    # the accordion opens and closes by its button (keyboard: Enter), the access level is inside the provider
    _toggle(page, "openartifact").focus()
    page.keyboard.press("Enter")
    expect(_toggle(page, "openartifact")).to_have_attribute("aria-expanded", "true")
    expect(_toggle(page, "openartifact", "read")).to_be_visible()
    _toggle(page, "openartifact", "read").click()
    expect(panel.locator(".tp__desc").first).not_to_be_empty()
    expect(_tool(page, oa_reads[0])).to_be_visible()

    # the provider switch switches everything below on at once, the other provider stays off
    _switch(page, "openartifact").click()
    expect(_switch(page, "openartifact")).to_have_attribute("aria-checked", "true")
    expect(_switch(page, "openartifact", "read")).to_have_attribute("aria-checked", "true")
    expect(_switch(page, "openartifact", "write")).to_have_attribute("aria-checked", "true")
    expect(_tool(page, oa_reads[0])).to_be_checked()
    expect(_switch(page, "github")).to_have_attribute("aria-checked", "false")
    expect(panel.locator(".tp__hint")).to_be_hidden()

    # one tool off: its access switch and the provider switch are off at once, the sibling access stays on
    _tool(page, oa_reads[0]).uncheck()
    expect(_switch(page, "openartifact", "read")).to_have_attribute("aria-checked", "false")
    expect(_switch(page, "openartifact")).to_have_attribute("aria-checked", "false")
    expect(_switch(page, "openartifact", "write")).to_have_attribute("aria-checked", "true")
    # on again: both are on by themselves
    _tool(page, oa_reads[0]).check()
    expect(_switch(page, "openartifact", "read")).to_have_attribute("aria-checked", "true")
    expect(_switch(page, "openartifact")).to_have_attribute("aria-checked", "true")

    # an access switch off switches its tools off and leaves the other access, the provider switch is off
    _switch(page, "openartifact", "write").click()
    expect(_switch(page, "openartifact")).to_have_attribute("aria-checked", "false")
    _open(page, "openartifact", "write")
    expect(_tool(page, oa_writes[0])).not_to_be_checked()
    expect(_tool(page, oa_reads[0])).to_be_checked()
    _switch(
        page, "openartifact", "write"
    ).click()  # on again (all of it), saved with the GitHub tools
    _switch(page, "github").click()
    save.click()
    expect(status).to_contain_text("Saved")
    assert set(api.get(URL).json()["enabled_tools"]) == set(oa_reads + oa_writes + gh)

    # after a reload the switches are worked out from the stored names, and one exception turns the switches off
    page.reload()
    for scope in (
        ("openartifact",),
        ("openartifact", "read"),
        ("openartifact", "write"),
        ("github",),
    ):
        expect(_switch(page, *scope)).to_have_attribute("aria-checked", "true")
    _open(page, "github", "read")
    _tool(page, gh[0]).uncheck()
    expect(_switch(page, "github")).to_have_attribute("aria-checked", "false")
    expect(_switch(page, "openartifact")).to_have_attribute("aria-checked", "true")
    save.click()
    expect(status).to_contain_text("Saved")
    assert set(api.get(URL).json()["enabled_tools"]) == set(oa_reads + oa_writes + gh) - {gh[0]}
    page.reload()
    _open(page, "github", "read")
    expect(_tool(page, gh[0])).not_to_be_checked()
    expect(_switch(page, "github")).to_have_attribute("aria-checked", "false")
    expect(_switch(page, "openartifact")).to_have_attribute("aria-checked", "true")
    _reset(api)


def test_the_tool_list_has_no_overflow_in_german(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    _provider(api, llm)
    _reset(api)
    signed_in.context.add_cookies([{"name": "oa_lang", "value": "de", "url": agents_url}])
    signed_in.goto(f"{agents_url}/settings/personal#assistant")
    panel = signed_in.locator("#st-panel-assistant")
    _open(signed_in, "openartifact")
    expect(panel.locator("[data-tool-access] > .tp__head .tp__label").first).to_have_text("Lesen")
    expect(panel.locator("[data-tool-access] > .tp__head .tp__label").nth(1)).to_have_text(
        "Schreiben"
    )
    expect(panel.locator(".tp__hint")).to_contain_text("Kein Werkzeug ist an")
    assert panel.locator(".tp").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    assert panel.evaluate("el => el.scrollWidth <= el.clientWidth + 1")


def test_the_bars_of_every_level_are_equally_long_whatever_the_counts_are(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    """The count of a level ('27 of 61', '6 of 6') keeps the room of three digits, so the toggle bars of the providers are as long as each other."""
    _provider(api, llm)
    page = signed_in
    page.goto(f"{agents_url}/settings/personal#assistant")
    heads = page.locator("#st-panel-assistant .tp__level--provider > .tp__head")
    expect(heads).to_have_count(2)
    widths = page.evaluate(
        "[...document.querySelectorAll('#st-panel-assistant .tp__level--provider > .tp__head .tp__toggle')]"
        ".map((el) => el.getBoundingClientRect().width)"
    )
    counts = page.evaluate(
        "[...document.querySelectorAll('#st-panel-assistant .tp__level--provider > .tp__head .tp__count')]"
        ".map((el) => el.textContent)"
    )
    assert counts[0] != counts[1]  # the texts differ in length (for example 27 of 61 and 6 of 6)
    assert abs(widths[0] - widths[1]) <= 1, widths
