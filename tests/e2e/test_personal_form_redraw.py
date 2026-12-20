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
            "storage_run_data_mib": None,
            "storage_step_output_kib": None,
            "quota_weight_opencode": 0.9,
            "mark_resolved_references": False,
            "show_stop_switch": False,
        },
    ).raise_for_status()


@pytest.fixture(autouse=True)
def _clean(api: httpx.Client, page: Page) -> Iterator[None]:
    _reset(api)
    yield
    page.unroute_all(
        behavior="wait"
    )  # no handler of a held route is still running when the page goes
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
        self.inflight: set[object] = set()
        page.route(STORAGE, self._route)
        page.on("request", lambda r: self.inflight.add(r) if STORAGE.match(r.url) else None)
        page.on("requestfinished", lambda r: self.inflight.discard(r))
        page.on("requestfailed", lambda r: self.inflight.discard(r))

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

    def idle(self) -> None:
        """No status request is left on its way: no held route is answered after the page has gone."""
        eventually(lambda: len(self.inflight), 0, page=self.page)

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


def _stale_while_typing(page: Page, base_url: str, api: httpx.Client) -> tuple[Locator, _Hold]:
    """The Storage form is stale (the status names another default for a second limit) while the person has typed 12 into the number of
    `storage_keep_executions` and its pause has not run out; returns that number field."""
    hold = _Hold(page)
    page.goto(f"{base_url}/settings/personal#storage")
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    typed = page.locator('input[data-field-key="storage_keep_executions"]')
    _watch_status(page)
    hold.arm()
    api.post("/api/settings/storage/clean").raise_for_status()
    hold.asked()
    _type(typed, "12")
    hold.release(default={"storage_step_output_kib": 777})
    _status_taken(page)
    _in_field(typed, "12")
    # the typing pause is over and the number is saved: the form still waits (the person has not left the number)
    eventually(lambda: api.get(PERSONAL).json()["storage_keep_executions"], 125, page=page)
    expect(page.locator("[data-status]")).to_have_text("Saved.")
    page.wait_for_function(
        "() => window.__statuses > 1"
    )  # the status that the save of the number asked for has arrived too
    expect(typed).to_be_focused()
    return typed, hold


def test_a_click_on_a_switch_of_the_same_form_is_not_lost_when_a_status_waits_to_be_drawn(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The mouse goes down on the switch of another field: the focus moves inside the form, and the form must not be drawn under the pointer."""
    _, hold = _stale_while_typing(page, base_url, api)
    switch = page.locator('button[data-field-key="storage_run_data_mib"]')
    expect(switch).to_have_attribute("aria-checked", "false")
    seen = page.evaluate("window.__statuses")
    switch.click()
    expect(switch).to_have_attribute("aria-checked", "true")
    page.wait_for_function("(seen) => window.__statuses > seen", arg=seen)
    expect(page.locator("[data-status]")).to_have_text("Saved.")
    hold.idle()
    eventually(
        lambda: api.get(PERSONAL).json()["storage_run_data_mib"] is not None, True, page=page
    )
    eventually(lambda: api.get(PERSONAL).json()["storage_keep_executions"], 125, page=page)


def test_tab_from_the_number_goes_to_the_next_control_of_the_same_form_when_a_status_waits_to_be_drawn(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """Tab from the typed number: the focus is on the control that follows it, and Space on a switch acts."""
    typed, hold = _stale_while_typing(page, base_url, api)
    page.evaluate(
        "document.querySelectorAll('[data-form=storage] button').forEach((b) => { b.dataset.kept = 'yes'; })"
    )
    typed.press("Tab")
    # the control that follows the number in a form that is not drawn again is its "Reset to default" button
    expect(page.locator(":focus")).to_have_attribute("data-kept", "yes")
    expect(page.locator(":focus")).to_have_text("Reset to default")
    switch = page.locator('button[role="switch"][data-field-key="storage_run_data_mib"]')
    for _ in range(20):  # on, past the buttons and numbers of the fields in between, to the switch
        if switch.evaluate("(el) => el === document.activeElement"):
            break
        page.keyboard.press("Tab")
    expect(switch).to_be_focused()
    expect(switch).to_have_attribute("data-kept", "yes")
    seen = page.evaluate("window.__statuses")
    page.keyboard.press("Space")
    expect(switch).to_have_attribute("aria-checked", "true")
    page.wait_for_function("(seen) => window.__statuses > seen", arg=seen)
    expect(page.locator("[data-status]")).to_have_text("Saved.")
    hold.idle()


def test_a_click_into_another_number_of_the_same_form_keeps_what_is_typed_there_when_a_status_waits(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, hold = _stale_while_typing(page, base_url, api)
    other = page.locator('input[data-field-key="storage_step_output_kib"]')
    _type(other, "300")
    expect(other).to_have_value("300")
    expect(other).to_be_focused()
    eventually(lambda: api.get(PERSONAL).json()["storage_step_output_kib"], 300, page=page)
    page.locator("h1").first.click()  # the person leaves the form: the status that waited is drawn
    expect(other).to_have_value("300")
    hold.idle()


_EVENTS = """(() => {
  const add = EventSource.prototype.addEventListener;
  window.__seen = []; window.__hold = false; window.__held = [];
  EventSource.prototype.addEventListener = function (type, fn, options) {
    if (type !== "settings.changed") return add.call(this, type, fn, options);
    return add.call(this, type, (event) => {
      const run = () => { fn.call(this, event); window.__seen.push(JSON.parse(event.data).personal ?? {}); };
      if (window.__hold) window.__held.push(run); else run();
    }, options);
  };
  window.__release = () => { window.__hold = false; for (const run of window.__held.splice(0)) run(); };
})();"""


def _count_events(page: Page) -> None:
    """Records the settings of every `settings.changed` event the page has handled in `window.__seen`; `window.__hold = true` keeps them back until
    `window.__release()` (the order of an event and of an answer is the browser's to decide: the test decides it)."""
    page.add_init_script(_EVENTS)


def _event_handled(page: Page, key: str, value: object) -> None:
    """The page has handled an event that carries `value` for `key`."""
    page.wait_for_function(
        "([key, value]) => window.__seen.some((settings) => settings[key] === value)",
        arg=[key, value],
    )


def test_an_event_of_another_key_does_not_draw_the_form_under_a_number_that_waits(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _count_events(page)
    api.put(
        PERSONAL, json={"storage_keep_executions": 50}
    ).raise_for_status()  # a stored number: a changed one waits for its pause
    page.goto(f"{base_url}/settings/personal#storage")
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    field = page.locator('input[data-field-key="storage_keep_executions"]')
    switch = page.locator('button[data-field-key="storage_warn_mib"]')
    _type(field, "37")  # its pause has not run out
    api.put(
        PERSONAL, json={"storage_warn_mib": 50}
    ).raise_for_status()  # another key, from another client
    _event_handled(page, "storage_warn_mib", 50)
    expect(field).to_have_value("37")
    expect(field).to_be_focused()
    expect(switch).to_have_attribute("aria-checked", "false")  # held: the person is in the form
    eventually(lambda: api.get(PERSONAL).json()["storage_keep_executions"], 37, page=page)
    expect(field).to_have_value("37")
    page.locator("h1").first.click()  # the person leaves the form: it shows what the server holds
    expect(switch).to_have_attribute("aria-checked", "true")
    expect(field).to_have_value("37")
    eventually(lambda: api.get(PERSONAL).json()["storage_keep_executions"], 37, page=page)


def test_the_event_of_the_own_save_that_arrives_after_its_answer_does_not_take_away_what_is_typed_next(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _count_events(page)
    api.put(
        PERSONAL, json={"storage_keep_executions": 50}
    ).raise_for_status()  # a stored number: a changed one waits for its pause
    page.goto(f"{base_url}/settings/personal#storage")
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    field = page.locator('input[data-field-key="storage_keep_executions"]')
    page.evaluate("window.__hold = true")  # the event of the save below is kept back
    _type(field, "37")
    eventually(lambda: api.get(PERSONAL).json()["storage_keep_executions"], 37, page=page)
    expect(page.locator("[data-status]")).to_have_text(
        "Saved."
    )  # the answer is in, the event is not
    field.press_sequentially("5")  # the person types on: 375, its pause has not run out
    page.evaluate("window.__release()")  # now the event says 37
    _event_handled(page, "storage_keep_executions", 37)
    _in_field(field, "375")
    eventually(
        lambda: api.get(PERSONAL).json()["storage_keep_executions"], 3755, page=page
    )  # `_in_field` typed one more digit
    expect(field).to_have_value("3755")
    page.locator(
        "h1"
    ).first.click()  # the person leaves the form: it shows what the server holds, never the older number of the event
    expect(field).to_have_value("3755")


def test_an_optional_number_keeps_its_focus_on_the_number_when_the_form_is_drawn(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    page.goto(f"{base_url}/settings/personal")
    page.evaluate(
        """async () => {
          const { FormView } = await import("/static/js/components/form-view.js");
          const manifest = await (await fetch("/api/forms/personal")).json();
          const settings = await (await fetch("/api/settings/personal")).json();
          const host = document.createElement("div");
          host.id = "probe";
          document.body.append(host);
          const sections = manifest.sections.filter((s) => s.fields.some((f) => f.key === "storage_warn_mib"));
          window.__probe = new FormView(host, { manifest: { ...manifest, sections }, values: { ...settings, storage_warn_mib: 1024 } });
        }"""
    )
    number = page.locator('#probe input[data-field-key="storage_warn_mib"]')
    number.focus()
    page.evaluate("window.__probe.render()")
    expect(number).to_be_focused()
    expect(page.locator('#probe button[data-field-key="storage_warn_mib"]')).not_to_be_focused()


def test_a_tab_without_the_focus_takes_a_change_at_once_and_a_tab_with_it_waits_for_the_person(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _count_events(page)
    page.goto(f"{base_url}/settings/personal#storage")
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    field = page.locator('input[data-field-key="storage_keep_executions"]')
    switch = page.locator('button[data-field-key="storage_warn_mib"]')
    field.click()  # the focus is in the form, nothing typed
    api.put(PERSONAL, json={"storage_warn_mib": 50}).raise_for_status()
    _event_handled(page, "storage_warn_mib", 50)
    expect(switch).to_have_attribute(
        "aria-checked", "false"
    )  # held while the person is in the form
    expect(field).to_be_focused()
    # the window loses the focus (the tab goes to the background): the form takes what waited
    page.evaluate("document.hasFocus = () => false; window.dispatchEvent(new Event('blur'))")
    expect(switch).to_have_attribute("aria-checked", "true")
    api.put(PERSONAL, json={"storage_warn_mib": 60}).raise_for_status()
    _event_handled(page, "storage_warn_mib", 60)
    expect(switch).to_have_attribute(
        "aria-checked", "true"
    )  # a change of another tab shows at once in a tab without the focus
    expect(page.locator('input[data-field-key="storage_warn_mib"]')).to_have_value("60")
    page.evaluate("delete document.hasFocus")  # the person comes back
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator('input[data-field-key="storage_warn_mib"]')).to_have_value("60")


def test_a_number_that_waits_is_not_drawn_over_when_the_person_has_left_the_field(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The focus is outside the form, so only the typed number that waits for its pause holds the form."""
    _count_events(page)
    api.put(PERSONAL, json={"storage_keep_executions": 50}).raise_for_status()
    page.goto(f"{base_url}/settings/personal#storage")
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    field = page.locator('input[data-field-key="storage_keep_executions"]')
    switch = page.locator('button[data-field-key="storage_warn_mib"]')
    _type(field, "37")
    page.locator("h1").first.click()  # the person leaves the field, its pause has not run out
    api.put(PERSONAL, json={"storage_warn_mib": 50}).raise_for_status()
    _event_handled(page, "storage_warn_mib", 50)
    expect(field).to_have_value("37")
    expect(switch).to_have_attribute(
        "aria-checked", "false"
    )  # held: the number is so far only in the field
    eventually(lambda: api.get(PERSONAL).json()["storage_keep_executions"], 37, page=page)
    expect(switch).to_have_attribute("aria-checked", "true")  # drawn when nothing waits any more
    expect(field).to_have_value("37")


def test_an_event_that_arrives_while_a_save_is_on_its_way_is_not_lost(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """A switch is saved, the server has it, and before its answer is at the page another client puts a number: the event arrives inside the
    save. The answer is older than the number, so the page asks the server again once the person has left the form."""
    _count_events(page)
    api.put(PERSONAL, json={"storage_keep_executions": 50}).raise_for_status()
    held: list[tuple[Route, object]] = []

    def hold(route: Route) -> None:
        if route.request.method == "PUT":
            held.append(
                (route, route.fetch())
            )  # the server has processed it; the page has not its answer
        else:
            route.continue_()

    page.route(re.compile(r".*/api/settings/personal$"), hold)
    page.goto(f"{base_url}/settings/personal#storage")
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    field = page.locator('input[data-field-key="storage_keep_executions"]')
    expect(field).to_have_value("50")
    page.locator('button[data-field-key="storage_warn_mib"]').click()
    eventually(lambda: len(held), 1, page=page)
    api.put(PERSONAL, json={"storage_keep_executions": 77}).raise_for_status()
    _event_handled(page, "storage_keep_executions", 77)  # it arrived inside the save
    route, answer = held[0]
    route.fulfill(response=answer)  # type: ignore[arg-type]
    expect(page.locator("[data-status]")).to_have_text("Saved.")
    page.locator("h1").first.click()  # the person leaves the form
    expect(field).to_have_value("77")
    eventually(lambda: api.get(PERSONAL).json()["storage_keep_executions"], 77, page=page)


def test_the_answer_of_a_switch_is_not_the_last_word_over_an_event_that_arrived_inside_its_save(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The answer of a plain switch is drawn at once (the person asked for it), and it is older than a change another client made while
    the save was on its way: the page asks the server again, so the other switch ends as the server holds it."""
    _count_events(page)
    api.put(
        PERSONAL, json={"mark_resolved_references": False, "show_stop_switch": False}
    ).raise_for_status()
    held: list[tuple[Route, object]] = []

    def hold(route: Route) -> None:
        if route.request.method == "PUT":
            held.append((route, route.fetch()))
        else:
            route.continue_()

    page.route(re.compile(r".*/api/settings/personal$"), hold)
    page.goto(f"{base_url}/settings/personal")
    other = page.locator('button[data-field-key="mark_resolved_references"]')
    expect(other).to_have_attribute("aria-checked", "false")
    page.locator('button[data-field-key="show_stop_switch"]').click()
    eventually(lambda: len(held), 1, page=page)
    api.put(PERSONAL, json={"mark_resolved_references": True}).raise_for_status()
    _event_handled(page, "mark_resolved_references", True)  # it arrived inside the save
    route, answer = held[0]
    route.fulfill(response=answer)  # type: ignore[arg-type]
    expect(page.locator("[data-status]")).to_have_text("Saved.")
    page.locator("h1").first.click()
    expect(other).to_have_attribute("aria-checked", "true")
    eventually(lambda: api.get(PERSONAL).json()["show_stop_switch"], True, page=page)


def test_the_answer_of_a_save_does_not_flip_back_the_switch_of_a_save_queued_behind_it(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    api.put(
        PERSONAL, json={"mark_resolved_references": False, "show_stop_switch": False}
    ).raise_for_status()
    held: list[Route] = []

    def hold(route: Route) -> None:
        if route.request.method == "PUT":
            held.append(route)
        else:
            route.continue_()

    page.route(re.compile(r".*/api/settings/personal$"), hold)
    page.goto(f"{base_url}/settings/personal")
    first = page.locator('button[data-field-key="mark_resolved_references"]')
    second = page.locator('button[data-field-key="show_stop_switch"]')
    expect(second).to_have_attribute("aria-checked", "false")
    try:
        first.click()
        eventually(lambda: len(held), 1, page=page)
        second.click()  # queued behind the first save
        held[0].continue_()
        eventually(
            lambda: len(held), 2, page=page
        )  # the first answer is drawn, the second request is on its way
        expect(second).to_have_attribute("aria-checked", "true")
    finally:
        for route in held[1:]:  # a request still held does not keep the page from closing
            route.continue_()
    expect(page.locator("[data-status]")).to_have_text("Saved.")
    eventually(lambda: api.get(PERSONAL).json()["show_stop_switch"], True, page=page)
