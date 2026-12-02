"""The settings of the weighted quota (ADR-128): they are stored and drawn; since step B they are applied, so the page no longer says "not applied yet"."""

from __future__ import annotations

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import eventually

PERSONAL = "/api/settings/personal"


def test_the_quota_section_no_longer_says_it_is_not_applied_and_the_conversion_follows_the_weights(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    page.goto(f"{base_url}/settings/personal")
    section = page.locator('[data-section="quota"]')
    expect(section.locator("legend")).to_have_text("Weighted quota")
    expect(section).not_to_contain_text(
        "not applied yet"
    )  # step B applies it (the owner's decision: the notice goes)
    conversion = section.locator(".fv-quota")
    expect(conversion).to_contain_text("1 Claude Code = 1.11 OpenCode = 5 internal runner")
    expect(conversion).to_contain_text("1 internal runner = 0.2 Claude Code = 0.22 OpenCode")

    weight = section.locator('input[data-field-key="quota_weight_opencode"]')
    weight.fill("0.8")  # the line follows the typing, the form is not drawn again
    expect(conversion).to_contain_text("1 Claude Code = 1.25 OpenCode")
    eventually(lambda: api.get(PERSONAL).json()["quota_weight_opencode"], 0.8)

    switch = section.locator('button[data-field-key="execution_quota"]')
    expect(switch).to_have_attribute("aria-checked", "false")
    switch.click()  # on: the suggested number, saved at once
    expect(section.locator('input[data-field-key="execution_quota"]')).to_have_value("2")
    eventually(lambda: api.get(PERSONAL).json()["execution_quota"], 2.0)

    assert api.put(PERSONAL, json={"execution_quota": None}).status_code == 200
    assert api.put(PERSONAL, json={"quota_weight_opencode": 0.9}).status_code == 200
