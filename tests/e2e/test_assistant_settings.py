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
    # the tools are in two groups, each with its quick-choice box (card 286)
    expect(panel.locator(".tp__all")).to_have_text(["All read tools", "All write tools"])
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


def _group(page: Page, kind: str) -> Any:
    return page.locator(f'#st-panel-assistant [data-tool-group="{kind}"]')


def _tool(page: Page, name: str) -> Any:
    return page.locator(f'#st-panel-assistant [data-field="enabled_tools"] [data-choice="{name}"]')


def test_the_group_switches_are_a_quick_choice_derived_from_the_single_tools(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    _provider(api, llm)
    _reset(api)  # a fresh install: no tool is on
    tools = api.get(f"{URL}/options").json()["tools"]
    reads = [t["name"] for t in tools if t["kind"] == "read"]
    writes = [t["name"] for t in tools if t["kind"] == "write"]

    page = signed_in
    page.goto(f"{agents_url}/settings/personal#assistant")
    panel = page.locator("#st-panel-assistant")
    save = panel.locator("[data-assistant-save]")
    expect(_group(page, "read")).not_to_be_checked()
    expect(_group(page, "write")).not_to_be_checked()
    expect(
        panel.locator(".tp__hint")
    ).to_be_visible()  # nothing is on: the assistant can only answer
    expect(panel.locator(".tp__desc").first).not_to_be_empty()

    # the read group on, one tool off: the group box is off at once; on again: the box is on by itself
    _group(page, "read").check()
    expect(_tool(page, reads[0])).to_be_checked()
    expect(_group(page, "read")).to_be_checked()
    expect(panel.locator(".tp__hint")).to_be_hidden()
    _tool(page, reads[0]).uncheck()
    expect(_group(page, "read")).not_to_be_checked()
    _tool(page, reads[0]).check()
    expect(_group(page, "read")).to_be_checked()
    # the groups do not touch each other
    expect(_group(page, "write")).not_to_be_checked()
    expect(_tool(page, writes[0])).not_to_be_checked()

    # the write group on, one tool off, the group on again (all on): saved, and still there after a reload
    _group(page, "write").check()
    _tool(page, writes[0]).uncheck()
    expect(_group(page, "write")).not_to_be_checked()
    _group(page, "write").check()  # a click while it is off switches ALL of the group on
    expect(_tool(page, writes[0])).to_be_checked()
    expect(_group(page, "write")).to_be_checked()
    save.click()
    expect(panel.locator("[data-assistant-status]")).to_contain_text("Saved")
    assert set(api.get(URL).json()["enabled_tools"]) == set(reads + writes)
    page.reload()
    expect(_group(page, "read")).to_be_checked()
    expect(_group(page, "write")).to_be_checked()

    # a bulk choice, then a single exception: the group box is off, the rest stays on
    _tool(page, reads[1]).uncheck()
    expect(_group(page, "read")).not_to_be_checked()
    save.click()
    expect(panel.locator("[data-assistant-status]")).to_contain_text("Saved")
    assert set(api.get(URL).json()["enabled_tools"]) == set(reads + writes) - {reads[1]}
    page.reload()
    expect(_tool(page, reads[1])).not_to_be_checked()
    expect(_tool(page, reads[0])).to_be_checked()
    expect(_group(page, "read")).not_to_be_checked()
    expect(_group(page, "write")).to_be_checked()

    # the group off switches all of the group off, the other group stays
    _group(page, "write").uncheck()
    expect(_tool(page, writes[0])).not_to_be_checked()
    expect(_tool(page, reads[0])).to_be_checked()
    _reset(api)


def test_the_tool_list_has_no_overflow_in_german(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: Any
) -> None:
    _provider(api, llm)
    _reset(api)
    signed_in.context.add_cookies([{"name": "oa_lang", "value": "de", "url": agents_url}])
    signed_in.goto(f"{agents_url}/settings/personal#assistant")
    panel = signed_in.locator("#st-panel-assistant")
    expect(panel.locator(".tp__all")).to_have_text(
        ["Alle Lese-Werkzeuge", "Alle Schreib-Werkzeuge"]
    )
    expect(panel.locator(".tp__hint")).to_contain_text("Kein Werkzeug ist an")
    assert panel.locator(".tp").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    assert panel.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
