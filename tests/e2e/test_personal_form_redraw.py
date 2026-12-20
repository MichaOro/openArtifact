"""Settings, Personal: a storage status that arrives while a person types never takes away what they typed (the forms are drawn again
with the new defaults and limits, the field keeps its text, its focus and its caret, and the number is saved after the typing pause)."""

from __future__ import annotations

import re
from collections.abc import Iterator

import httpx
import pytest
from playwright.sync_api import Locator, Page, Route, expect

from tests.e2e.helpers import eventually

PERSONAL = "/api/settings/personal"
STORAGE = re.compile(r".*/api/settings/storage(\?.*)?$")
KEYS = ("storage_keep_executions", "storage_warn_mib", "quota_weight_opencode")


def _reset(api: httpx.Client) -> None:
    api.put(
        PERSONAL,
        json={
            "storage_keep_executions": None,
            "storage_warn_mib": None,
            "quota_weight_opencode": 0.9,
        },
    ).raise_for_status()


@pytest.fixture(autouse=True)
def _clean(api: httpx.Client) -> Iterator[None]:
    _reset(api)
    yield
    _reset(api)


class _Hold:
    """Holds the answers of `GET /api/settings/storage` from `arm()` on, until `release()`. With `default` (given to `release`) the answers
    from then on say these defaults (the status says another default for a limit)."""

    def __init__(self, page: Page) -> None:
        self.page = page
        self.held: list[Route] = []
        self.armed = False
        self.released = False
        self.default: dict[str, int] | None = None
        page.route(STORAGE, self._route)

    def _route(self, route: Route) -> None:
        if route.request.method != "GET" or not self.armed:
            route.continue_()
        elif self.released:
            self._let(route)
        else:
            self.held.append(route)

    def _let(self, route: Route) -> None:
        if self.default is None:
            return route.continue_()
        answer = route.fetch()
        body = answer.json()
        body["defaults"] = {**body.get("defaults", {}), **self.default}
        route.fulfill(response=answer, json=body)

    def arm(self) -> None:
        self.armed = True

    def asked(self) -> None:
        eventually(lambda: bool(self.held), True, page=self.page)

    def release(self, default: dict[str, int] | None = None) -> None:
        self.released = True
        self.default = default
        for route in self.held:
            self._let(route)
        self.held.clear()


def _in_field(field: Locator, text: str) -> None:
    """The field still shows what was typed and holds the focus; the caret is still at its end (a number field has no readable caret:
    the next digit typed lands after the text)."""
    expect(field).to_have_value(text)
    expect(field).to_be_focused()
    field.press_sequentially("5")
    expect(field).to_have_value(text + "5")


def _watch_status(page: Page) -> None:
    """Counts the statuses the Storage panel draws (and so hands to the forms, in the same task) in `window.__statuses`."""
    page.evaluate(
        """() => { window.__statuses = 0;
        new MutationObserver(() => { window.__statuses += 1; }).observe(document.querySelector('[data-storage-facts]'), {childList: true}); }"""
    )


def _status_taken(page: Page) -> None:
    page.wait_for_function("() => window.__statuses > 0")


def _type(field: Locator, text: str) -> None:
    field.click()
    field.press("Control+a")
    field.press_sequentially(text, delay=10)


def test_the_first_status_of_the_storage_tab_does_not_take_away_what_is_typed_in_its_form(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    hold = _Hold(page)
    hold.arm()
    page.goto(f"{base_url}/settings/personal")
    _watch_status(page)
    page.get_by_role("tab", name="Data storage").click()
    hold.asked()  # the status is on its way: the person types already
    field = page.locator('input[data-field-key="storage_keep_executions"]')
    _type(field, "12")
    hold.release()
    _status_taken(page)
    _in_field(field, "12")
    eventually(lambda: api.get(PERSONAL).json()["storage_keep_executions"], 125)


def test_the_status_read_after_a_save_does_not_take_away_the_number_typed_next_to_the_switch(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    hold = _Hold(page)
    page.goto(f"{base_url}/settings/personal#storage")
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    _watch_status(page)
    hold.arm()
    page.locator('button[data-field-key="storage_warn_mib"]').click()
    hold.asked()  # the switch is saved, the status is read again and held
    field = page.locator('input[data-field-key="storage_warn_mib"]')
    _type(field, "12")
    hold.release()
    expect(page.locator("[data-status]")).to_have_text("Saved.")
    _status_taken(page)
    _in_field(field, "12")
    eventually(lambda: api.get(PERSONAL).json()["storage_warn_mib"], 125)


def test_a_status_read_again_after_a_cleaning_does_not_take_away_what_is_typed_in_the_general_form(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    hold = _Hold(page)
    page.goto(f"{base_url}/settings/personal#storage")
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    page.get_by_role("tab", name="General").click()
    _watch_status(page)
    hold.arm()
    api.post(
        "/api/settings/storage/clean"
    ).raise_for_status()  # the event storage.cleaned reaches the page
    hold.asked()
    field = page.locator('input[data-field-key="quota_weight_opencode"]')
    _type(field, "0.8")
    hold.release()
    _status_taken(page)
    _in_field(field, "0.8")
    eventually(lambda: api.get(PERSONAL).json()["quota_weight_opencode"], 0.85)


def test_a_form_that_draws_none_of_the_status_is_not_drawn_again_when_one_arrives(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    hold = _Hold(page)
    page.goto(f"{base_url}/settings/personal#storage")
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    page.get_by_role("tab", name="General").click()
    _watch_status(page)
    page.evaluate("document.querySelector('[data-form=general] .fv').dataset.mark = 'drawn once'")
    hold.arm()
    api.post("/api/settings/storage/clean").raise_for_status()
    hold.asked()
    hold.release()
    _status_taken(page)
    expect(page.locator("[data-form=general] .fv")).to_have_attribute("data-mark", "drawn once")


def test_the_storage_form_takes_the_new_most_of_a_limit_when_the_typing_is_over(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The status that arrives while a number is typed names another default for a second limit: that field is not drawn again under the
    person, and has the new default once the person leaves the field."""
    hold = _Hold(page)
    page.goto(f"{base_url}/settings/personal#storage")
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    other = page.locator('input[data-field-key="storage_step_output_kib"]')
    typed = page.locator('input[data-field-key="storage_keep_executions"]')
    _watch_status(page)
    hold.arm()
    api.post("/api/settings/storage/clean").raise_for_status()
    hold.asked()
    _type(typed, "12")
    hold.release(default={"storage_step_output_kib": 777})
    _status_taken(page)
    _in_field(typed, "12")
    expect(other).not_to_have_value("777")  # not drawn again under the person
    page.locator("h1").first.click()  # the person leaves the field
    expect(other).to_have_value("777")
    eventually(lambda: api.get(PERSONAL).json()["storage_keep_executions"], 125)
