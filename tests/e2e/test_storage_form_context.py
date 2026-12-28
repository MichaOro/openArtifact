"""Settings, Personal: the Storage form gets the engine's defaults and most when the Storage tab is shown, whether or not the layout shows the
database section; one read of the status serves the panel and the forms; a status that cannot be read says so in the page's banner, with a retry."""

from __future__ import annotations

import re
from collections.abc import Iterator

import httpx
import pytest
from playwright.sync_api import Page, Route, expect

from tests.e2e.conftest import _serve
from tests.e2e.helpers import eventually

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


def _raise_value_size_to(url: str, kib: int) -> None:
    with httpx.Client(base_url=url, verify=False) as api:
        api.put(LIMITS, json={"value_max_kib": kib}).raise_for_status()


def _raise_value_size(url: str) -> None:
    _raise_value_size_to(url, 1024)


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


def _storage_tab(page: Page, url: str) -> None:
    page.goto(f"{url}/settings/personal#storage")
    expect(page.locator(FIELD)).to_be_visible()


def test_the_limit_field_takes_its_most_from_the_context_and_stays_valid(
    page: Page, without_database_section: str
) -> None:
    _raise_value_size(without_database_section)
    _storage_tab(page, without_database_section)
    field = page.locator(FIELD)
    expect(field).to_have_value(ENGINE_MOST)
    # the engine's own default is not drawn invalid (a number above the field's max is: the browser marks it and caps the spinner)
    assert field.evaluate("e => e.validity.valid"), "the engine's own default is drawn invalid"
    expect(field).to_have_attribute("max", ENGINE_MOST)  # the manifest's 960 is not the most
    # a limit field the context gives no most keeps the manifest's
    expect(page.locator('input[data-field-key="storage_keep_executions"]')).to_have_attribute(
        "max", "100000"
    )


def test_a_change_of_the_run_limits_from_outside_reaches_the_form_without_the_database_section(
    page: Page, without_database_section: str
) -> None:
    _raise_value_size(without_database_section)
    seen = _requests(page)
    _storage_tab(page, without_database_section)
    expect(page.locator(FIELD)).to_have_value(ENGINE_MOST)
    assert len(seen) == 1
    _raise_value_size_to(without_database_section, 1100)
    expect(page.locator(FIELD)).to_have_value("1100")
    expect(page.locator(FIELD)).to_have_attribute("max", "1100")
    assert len(seen) == 2  # one request for the event


def test_a_cleaning_reads_the_status_again_without_the_database_section(
    page: Page, without_database_section: str
) -> None:
    seen = _requests(page)
    _storage_tab(page, without_database_section)
    assert len(seen) == 1
    with httpx.Client(base_url=without_database_section, verify=False) as api:
        api.post("/api/settings/storage/clean").raise_for_status()
    eventually(lambda: len(seen), 2, page=page)


def test_a_storage_setting_saved_here_reads_the_status_again_without_the_database_section(
    page: Page, without_database_section: str
) -> None:
    seen = _requests(page)
    _storage_tab(page, without_database_section)
    assert len(seen) == 1
    field = page.locator('input[data-field-key="storage_keep_executions"]')
    # one input event: a number is saved when its typing pauses, so typed key by key on a slow host '5' and then '50' are two saves and two reads
    field.fill("50")
    expect(page.locator("[data-status]")).to_have_text("Saved.")
    eventually(lambda: len(seen), 2, page=page)


#: Counts the events of the two types the page reads the status for, as the browser delivers them (before the page's own listeners run).
_COUNT_EVENTS = """
(() => {
  const Native = window.EventSource;
  window.__delivered = 0;
  window.EventSource = class extends Native {
    constructor(...a) {
      super(...a);
      for (const type of ["settings.changed", "storage.cleaned"]) this.addEventListener(type, () => (window.__delivered += 1));
    }
  };
})();
"""


def test_nothing_is_read_for_an_event_while_the_storage_tab_was_never_shown(
    page: Page, without_database_section: str
) -> None:
    seen = _requests(page)
    page.add_init_script(_COUNT_EVENTS)
    page.goto(f"{without_database_section}/settings/personal")
    expect(page.get_by_role("tab", name="Data storage")).to_be_visible()
    _raise_value_size_to(without_database_section, 1100)
    with httpx.Client(base_url=without_database_section, verify=False) as api:
        api.post("/api/settings/storage/clean").raise_for_status()
    page.wait_for_function(
        "window.__delivered >= 2"
    )  # both events reached the page: only then is "nothing was read for them" a statement
    page.get_by_role("tab", name="Data storage").click()
    expect(page.locator(FIELD)).to_have_value("1100")
    assert len(seen) == 1  # the showing, nothing for the two events before it


def test_a_storage_status_that_arrives_late_does_not_hide_the_failure_of_another_read(
    page: Page, without_database_section: str
) -> None:
    _raise_value_size(without_database_section)
    storage: dict[str, object] = {"mode": "fail", "held": []}
    personal = {"fail": False}

    def on_storage(route: Route) -> None:
        if storage["mode"] == "fail":
            route.fulfill(status=500, json={"detail": "no"})
        elif storage["mode"] == "hold":
            held = storage["held"]
            assert isinstance(held, list)
            held.append(route)
        else:
            route.continue_()

    def on_personal(route: Route) -> None:
        if personal["fail"] and route.request.method == "GET":
            route.fulfill(status=500, json={"detail": "no"})
        else:
            route.continue_()

    page.route(STORAGE, on_storage)
    page.route(re.compile(r".*/api/settings/personal$"), on_personal)
    page.goto(f"{without_database_section}/settings/personal#storage")
    banner = page.locator("[data-alert]")
    expect(banner).to_contain_text("The storage status could not be read")
    storage["mode"] = "hold"
    personal["fail"] = True
    banner.locator("[data-alert-retry]").click()
    expect(banner).to_contain_text("The personal settings could not be loaded")
    held = storage["held"]
    assert isinstance(held, list)
    eventually(lambda: len(held), 1, page=page)
    storage["mode"] = "pass"
    held[0].continue_()  # the storage read succeeds, late
    expect(page.locator(FIELD)).to_have_value(ENGINE_MOST)
    expect(banner).to_be_visible()  # a hidden bar keeps its text
    expect(banner).to_contain_text("The personal settings could not be loaded")


#: Keeps every EventSource of the page, so that a test can hand the page a reconnect (the `open` event) as the browser reports it.
_KEEP_SOURCES = """
(() => {
  const Native = window.EventSource;
  window.__sources = [];
  window.EventSource = class extends Native { constructor(...a) { super(...a); window.__sources.push(this); } };
})();
"""


def test_a_failure_of_the_run_limits_reader_leaves_the_banner_when_its_retry_succeeds(
    page: Page, without_database_section: str
) -> None:
    failing = {"on": True}

    def answer(route: Route) -> None:
        if failing["on"] and route.request.method == "GET":
            route.fulfill(status=500, json={"detail": "no"})
        else:
            route.continue_()

    page.route(re.compile(r".*/api/settings/run-limits$"), answer)
    # the run limits are read when their tab is first shown (ADR-190): the address names it
    page.goto(f"{without_database_section}/settings/personal#execution")
    banner = page.locator("[data-alert]")
    expect(banner).to_contain_text("The run limits could not be loaded")
    failing["on"] = False
    banner.locator("[data-alert-retry]").click()
    expect(banner).to_be_hidden()


def test_a_storage_failure_keeps_its_message_when_the_personal_failure_that_replaced_it_recovers(
    page: Page, without_database_section: str
) -> None:
    _raise_value_size(without_database_section)
    personal = {"fail": False}

    def on_storage(route: Route) -> None:
        route.fulfill(status=500, json={"detail": "no"})

    def on_personal(route: Route) -> None:
        if personal["fail"] and route.request.method == "GET":
            route.fulfill(status=500, json={"detail": "no"})
        else:
            route.continue_()

    page.add_init_script(_KEEP_SOURCES)
    page.route(STORAGE, on_storage)
    page.route(re.compile(r".*/api/settings/personal$"), on_personal)
    page.goto(f"{without_database_section}/settings/personal#storage")
    banner = page.locator("[data-alert]")
    expect(banner).to_contain_text("The storage status could not be read")
    expect(
        page.locator(FIELD)
    ).to_be_visible()  # the personal form is drawn: a reconnect re-reads it
    personal["fail"] = True
    page.evaluate("window.__sources.forEach((s) => s.dispatchEvent(new Event('open')))")
    expect(banner).to_contain_text("The personal settings could not be loaded")
    personal["fail"] = False
    page.evaluate("window.__sources.forEach((s) => s.dispatchEvent(new Event('open')))")
    # the personal read recovered; the storage status still cannot be read, and the bar says so with its retry
    expect(banner).to_contain_text("The storage status could not be read")
    expect(banner.locator("[data-alert-retry]")).to_be_visible()
    expect(page.locator(FIELD)).to_have_value(MANIFEST_MOST)


def test_a_storage_failure_does_not_take_the_banner_from_another_reader_that_still_fails(
    page: Page, without_database_section: str
) -> None:
    storage = {"fail": True}

    def on_storage(route: Route) -> None:
        if storage["fail"]:
            route.fulfill(status=500, json={"detail": "no"})
        else:
            route.continue_()

    def on_limits(route: Route) -> None:
        if route.request.method == "GET":
            route.fulfill(status=500, json={"detail": "no"})
        else:
            route.continue_()

    page.route(STORAGE, on_storage)
    page.route(re.compile(r".*/api/settings/run-limits$"), on_limits)
    # the run limits are read when their tab is first shown (ADR-190): the address names it
    page.goto(f"{without_database_section}/settings/personal#execution")
    banner = page.locator("[data-alert]")
    expect(banner).to_contain_text("The run limits could not be loaded")
    with page.expect_response(STORAGE) as failed:
        page.get_by_role("tab", name="Data storage").click()
    assert (
        failed.value.status == 500
    )  # the status could not be read, while the run limits reader still fails
    expect(page.locator(FIELD)).to_be_visible()
    storage["fail"] = False
    with page.expect_response(STORAGE) as read:
        _raise_value_size_to(
            without_database_section, 1100
        )  # a settings.changed event: the status is read again and succeeds
    assert read.value.status == 200
    expect(page.locator(FIELD)).to_have_value("1100")
    expect(banner).to_be_visible()
    expect(banner).to_contain_text("The run limits could not be loaded")
    expect(banner.locator("[data-alert-retry]")).to_be_visible()
