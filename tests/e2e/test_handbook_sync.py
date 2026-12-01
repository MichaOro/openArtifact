"""In the browser: the Handbook section of Settings > Personal > Assistant (card #283).

The archive comes from a local fake server (the application is started with ``handbook_test_base`` pointing to it); nothing reaches the
network. The section says *Not loaded*, the button fetches the handbook and the state shows version and number of pages, a second click
is *Already up to date*, and a broken archive shows its reason and leaves the state as it was.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

from tests.agent_support import TOKEN
from tests.e2e.conftest import _serve
from tests.handbook_sync_support import FakeCodeload, archive, fake_codeload, pages


@pytest.fixture(scope="module")
def codeload() -> Iterator[FakeCodeload]:
    with fake_codeload(archive(pages())) as server:
        yield server


@pytest.fixture(scope="module")
def handbook_url(tmp_path_factory: pytest.TempPathFactory, codeload: FakeCodeload) -> Iterator[str]:
    yield from _serve(
        tmp_path_factory.mktemp("handbook"),
        api_token=TOKEN,
        secret_key="k" * 40,
        handbook_test_base=codeload.base,
    )


@pytest.fixture
def signed_in(page: Page, handbook_url: str) -> Page:
    page.goto(f"{handbook_url}/login")
    page.fill("#token", TOKEN)
    page.click("button[type=submit]")
    expect(page.locator(".lane")).to_have_count(3)
    return page


def test_the_handbook_is_not_loaded_then_updated_then_up_to_date_and_a_failure_keeps_the_state(
    signed_in: Page, handbook_url: str, codeload: FakeCodeload
) -> None:
    page = signed_in
    page.goto(f"{handbook_url}/settings/personal#assistant")
    section = page.locator("[data-handbook-panel]")
    expect(section.get_by_role("heading", name="Handbook")).to_be_visible()
    facts = section.locator("[data-handbook-facts]")
    expect(facts).to_contain_text("Not loaded")
    expect(section.locator("[data-handbook-result]")).to_be_hidden()
    expect(section.locator("[data-handbook-repository]")).to_have_value("MichaOro/openArtifact")
    expect(section.locator("[data-handbook-ref]")).to_have_value("main")
    assert codeload.requests == []  # opening the page fetches nothing

    section.get_by_role("button", name="Update handbook").click()
    expect(facts).to_contain_text("Loaded")
    expect(facts).to_contain_text("0.2.0")
    expect(facts.locator("dd").last).to_have_text("3")
    expect(section.locator("[data-handbook-result]")).to_contain_text("Updated")
    assert len(codeload.requests) == 1 and codeload.requests[0][1] is None

    # after a reload the state and the last result are still there
    page.reload()
    expect(facts).to_contain_text("0.2.0")
    expect(section.locator("[data-handbook-result]")).to_contain_text("Updated")

    section.get_by_role("button", name="Update handbook").click()
    expect(section.locator("[data-handbook-result]")).to_contain_text("Already up to date")
    assert codeload.requests[-1][1] == codeload.etag  # the second request was conditional
    expect(facts.locator("dd").last).to_have_text("3")

    # a branch whose pages are broken: the reason is shown and the old set stays
    codeload.body = archive({**pages(version="0.3.0"), "bad.md": "---\nid: bad\ntitle: Bad\n---\n"})
    codeload.etag = '"v2"'
    section.get_by_role("button", name="Update handbook").click()
    result = section.locator("[data-handbook-result]")
    expect(result).to_contain_text("Update failed")
    expect(result).to_contain_text("bad.md")
    expect(facts).to_contain_text("0.2.0")
    expect(facts).not_to_contain_text("0.3.0")
    expect(facts.locator("dd").last).to_have_text("3")
    page.screenshot(
        path="/tmp/claude-30992/-home-orologas-repos-openArtifact/07b65536-73f3-497e-8f6d-4b8145fd6121/scratchpad/screens/handbook-failed.png"
    )

    # the settings are checked by the server and shown under the fields
    section.locator("[data-handbook-repository]").fill("evil.com:443/x")
    section.get_by_role("button", name="Save").click()
    expect(section.locator("[data-handbook-error]")).to_contain_text("Repository")
    section.locator("[data-handbook-repository]").fill("someone/else")
    section.get_by_role("button", name="Save").click()
    expect(section.locator("[data-handbook-saved]")).to_have_text("Saved.")
    expect(section.locator("[data-handbook-repository]")).to_have_value("someone/else")
