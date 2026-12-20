"""Settings, Personal: the Storage form gets the engine's defaults and most when the Storage tab is shown, whether or not the layout shows the
database section; one read of the status serves the panel and the forms; a status that cannot be read says so in the page's banner, with a retry."""

from __future__ import annotations

import re
from collections.abc import Iterator

import httpx
import pytest
from playwright.sync_api import Page, Route, expect

from tests.e2e.conftest import _serve

STORAGE = re.compile(r".*/api/settings/storage(\?.*)?$")
LIMITS = "/api/settings/run-limits"
#: The manifest says 960 for the longest stored output of a step; the engine's default follows the size of a value kept whole.
FIELD = 'input[data-field-key="storage_step_output_kib"]'
MANIFEST_MOST = "960"
ENGINE_MOST = "1024"


def _requests(page: Page) -> list[str]:
    seen: list[str] = []
    page.on(
        "request",
        lambda r: seen.append(r.url) if r.method == "GET" and STORAGE.match(r.url) else None,
    )
    return seen


@pytest.fixture
def without_database_section(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """A server whose layout file hides the database section of the Storage tab; its value size is 1024 KiB (the manifest says 960)."""
    layout = tmp_path_factory.mktemp("layout") / "layout.yaml"
    layout.write_text("hide:\n  openartifact.settings.sections: [storage-database]\n")
    yield from _serve(tmp_path_factory.mktemp("data-no-database"), layout=str(layout))


def _raise_value_size(url: str) -> None:
    with httpx.Client(base_url=url, verify=False) as api:
        api.put(LIMITS, json={"value_max_kib": 1024}).raise_for_status()


def test_the_storage_form_has_the_engines_most_without_the_database_section(
    page: Page, without_database_section: str
) -> None:
    _raise_value_size(without_database_section)
    seen = _requests(page)
    page.goto(f"{without_database_section}/settings/personal")
    expect(page.locator("[data-storage-panel]")).to_have_count(0)
    assert seen == []
    page.get_by_role("tab", name="Data storage").click()
    field = page.locator(FIELD)
    expect(field).to_be_visible()
    expect(field).to_have_value(ENGINE_MOST)  # unset: the engine's default; the manifest's is 960
    page.get_by_role("tab", name="General").click()
    page.get_by_role("tab", name="Data storage").click()
    assert len(seen) == 1


def test_a_status_that_cannot_be_read_is_said_in_the_banner_and_the_retry_gives_the_limits(
    page: Page, without_database_section: str
) -> None:
    _raise_value_size(without_database_section)
    failing = {"on": True}

    def answer(route: Route) -> None:
        if failing["on"]:
            route.fulfill(status=500, json={"detail": "the status cannot be read"})
        else:
            route.continue_()

    page.route(STORAGE, answer)
    page.goto(f"{without_database_section}/settings/personal#storage")
    banner = page.locator("[data-alert]")
    expect(banner).to_be_visible()
    retry = banner.locator("[data-alert-retry]")
    expect(retry).to_be_visible()
    expect(page.locator(FIELD)).to_have_value(
        MANIFEST_MOST
    )  # nothing was read: the manifest's number
    failing["on"] = False
    retry.click()
    expect(page.locator(FIELD)).to_have_value(ENGINE_MOST)
    expect(banner).to_be_hidden()


def test_one_showing_of_the_tab_is_one_request_and_none_before_with_the_section_shown(
    page: Page, base_url: str
) -> None:
    seen = _requests(page)
    page.goto(f"{base_url}/settings/personal")
    expect(page.get_by_role("tab", name="Data storage")).to_be_visible()
    assert seen == []
    page.get_by_role("tab", name="Data storage").click()
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    page.get_by_role("tab", name="General").click()
    page.get_by_role("tab", name="Data storage").click()
    assert len(seen) == 1
