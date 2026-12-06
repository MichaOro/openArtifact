"""The notifications in the browser: small boxes at the bottom right that stack, stay for the time of their type and fade, open a page when
they have a link, close with their button and Escape, wait while the pointer is on them, and are never stored (a reload shows none).
The first trigger is an execution that ends; the rest is sent over the API, which gives the same event."""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import (
    echo_pipeline,
    ending_in_failure,
    eventually,
    slow_flow,
    start,
    wait_executions,
)

PERSONAL = "/api/settings/personal"
NOTIFY = "/api/notifications"
HOST = "[data-notifications]"
NOTICE = "[data-notice]"
MORE = "[data-notice-more]"
SETTINGS = (
    "notification_duration_success",
    "notification_duration_info",
    "notification_duration_warning",
    "notification_duration_error",
    "notification_max_visible",
)


@pytest.fixture(autouse=True)
def _defaults(api: httpx.Client) -> Iterator[None]:
    """The servers of the browser tests are shared: the notification settings are the defaults again afterwards."""
    clear = {name: None for name in SETTINGS}
    api.put(PERSONAL, json=clear).raise_for_status()
    yield
    api.put(PERSONAL, json=clear)


def _open(page: Page, base_url: str, path: str = "/") -> None:
    """Open a page and wait until its stream is open: a notification sent before that would reach nobody."""
    page.goto(f"{base_url}{path}")
    expect(page.locator(f"{HOST}[data-open]")).to_be_attached()


def _send(api: httpx.Client, text: str, kind: str = "info", link: str | None = None) -> None:
    body = {"type": kind, "text": text, **({"link": link} if link else {})}
    api.post(NOTIFY, json=body).raise_for_status()


def _texts(page: Page) -> list[str]:
    return [t.strip() for t in page.locator(f"{NOTICE} [data-notice-text]").all_text_contents()]


# ── an execution that ends ────────────────────────────────────────────


def test_an_execution_that_is_done_shows_a_success_box_at_the_bottom_right_and_a_click_opens_the_executions(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    task = api.post("/api/tasks", json={"title": "Report"}).json()
    _open(page, base_url)
    start(api, task, echo_pipeline(api))
    box = page.locator(NOTICE)
    expect(box).to_have_count(1)
    expect(box).to_have_attribute("data-type", "success")
    expect(box).to_contain_text(f"Execution #{task['number']} successful")
    expect(box).to_have_attribute("role", "status")
    area = box.bounding_box()
    viewport = page.viewport_size
    assert area is not None and viewport is not None
    assert viewport["width"] - (area["x"] + area["width"]) < 40, "at the right edge"
    assert viewport["height"] - (area["y"] + area["height"]) < 60, "at the bottom edge"
    assert area["x"] > viewport["width"] / 2 and area["y"] > viewport["height"] / 2

    box.locator("[data-notice-text]").click()  # the whole box is the link
    expect(page).to_have_url(f"{base_url}/executions")
    expect(page.locator(NOTICE)).to_have_count(0)


def test_an_execution_that_fails_shows_an_error_that_is_announced_at_once(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    task = api.post("/api/tasks", json={"title": "Broken"}).json()
    _open(page, base_url)
    start(api, task, ending_in_failure(api))
    box = page.locator(NOTICE)
    expect(box).to_have_attribute("data-type", "error")
    expect(box).to_contain_text(f"Execution #{task['number']} failed")
    expect(box).to_have_attribute("role", "alert")
    expect(box).to_have_attribute("aria-live", "assertive")


def test_an_execution_that_is_stopped_shows_a_warning(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    task = api.post("/api/tasks", json={"title": "Slow"}).json()
    start(api, task, slow_flow(api, seconds=60))
    wait_executions(api, task, ["running"])
    _open(page, base_url)
    api.post(f"/api/tasks/{task['id']}/run/stop").raise_for_status()
    box = page.locator(NOTICE)
    expect(box).to_have_attribute("data-type", "warning")
    expect(box).to_contain_text(f"Execution #{task['number']} stopped")
    expect(box).to_have_attribute("role", "status")


# ── what a box is ────────────────────────────────────────────────────


def test_every_type_has_its_own_colour_and_its_own_symbol_and_a_screen_reader_hears_the_type(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    api.put(PERSONAL, json={"notification_max_visible": 4}).raise_for_status()
    _open(page, base_url)
    for kind in ("error", "success", "warning", "info"):
        _send(api, f"This is {kind}", kind)
    expect(page.locator(NOTICE)).to_have_count(4)
    found = page.evaluate(
        """() => [...document.querySelectorAll('[data-notice]')].map((box) => ({
          type: box.dataset.type,
          symbol: box.querySelector('.notice__icon svg').innerHTML,
          colour: getComputedStyle(box).borderLeftColor,
          spoken: box.querySelector('.visually-hidden').textContent,
          live: box.getAttribute('aria-live'),
        }))"""
    )
    assert len({f["symbol"] for f in found}) == 4
    assert len({f["colour"] for f in found}) == 4
    assert {f["type"]: f["spoken"] for f in found} == {
        "error": "Error: ",
        "success": "Success: ",
        "warning": "Warning: ",
        "info": "Information: ",
    }
    assert {f["type"]: f["live"] for f in found} == {
        "error": "assertive",
        "success": "polite",
        "warning": "polite",
        "info": "polite",
    }


def test_the_text_is_shown_as_text_and_the_stack_takes_no_pointer_events_beside_the_boxes(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open(page, base_url)
    _send(api, "<b>bold</b><img src=x onerror=alert(1)>")
    box = page.locator(NOTICE)
    expect(box).to_have_count(1)
    expect(box.locator("[data-notice-text]")).to_have_text(
        "<b>bold</b><img src=x onerror=alert(1)>"
    )
    assert box.locator("b, img").count() == 0, "no markup was made from the text"
    assert page.locator(HOST).evaluate("el => getComputedStyle(el).pointerEvents") == "none"
    assert box.evaluate("el => getComputedStyle(el).pointerEvents") == "auto"
    region = page.get_by_role("region", name="Notifications")
    expect(region).to_have_count(1)
    expect(box.get_by_role("button", name="Close notification")).to_be_visible()


# ── the stack ────────────────────────────────────────────────────────


def test_boxes_stack_and_the_fifth_is_counted_as_one_more_until_a_place_is_free(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open(page, base_url)
    for n in range(1, 6):
        _send(api, f"Message {n}")
    expect(page.locator(NOTICE)).to_have_count(4)
    assert _texts(page) == ["Message 1", "Message 2", "Message 3", "Message 4"], (
        "the oldest stand first"
    )
    more = page.locator(MORE)
    expect(more).to_have_text("+1 more")
    boxes = [b.bounding_box() for b in page.locator(NOTICE).all()]
    assert all(b is not None for b in boxes)
    ys = [b["y"] for b in boxes if b is not None]
    assert ys == sorted(ys) and len(set(ys)) == 4, "stacked one above the other"
    page.locator(NOTICE).first.get_by_role("button", name="Close notification").click()
    expect(more).to_be_hidden()
    expect(page.locator(NOTICE)).to_have_count(4)
    eventually(
        lambda: _texts(page), ["Message 2", "Message 3", "Message 4", "Message 5"], page=page
    )


def test_the_number_of_boxes_that_stand_is_a_personal_setting(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    api.put(PERSONAL, json={"notification_max_visible": 2}).raise_for_status()
    _open(page, base_url)
    for n in range(1, 4):
        _send(api, f"Message {n}")
    expect(page.locator(NOTICE)).to_have_count(2)
    expect(page.locator(MORE)).to_have_text("+1 more")


def test_a_box_fades_after_the_time_of_its_type_which_is_a_personal_setting(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    api.put(PERSONAL, json={"notification_duration_info": 2}).raise_for_status()
    _open(page, base_url)
    _send(api, "Short")
    box = page.locator(NOTICE)
    expect(box).to_have_count(1)
    expect(box).to_have_count(0, timeout=6000)  # it fades after its 2 s and is gone


def test_a_change_of_the_setting_applies_without_a_reload(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open(page, base_url)
    _send(api, "First")  # reads the settings (the defaults)
    expect(page.locator(NOTICE)).to_have_count(1)
    page.locator(NOTICE).first.get_by_role("button", name="Close notification").click()
    expect(page.locator(NOTICE)).to_have_count(0)
    api.put(PERSONAL, json={"notification_max_visible": 1}).raise_for_status()
    _send(api, "Second")
    _send(api, "Third")
    expect(page.locator(NOTICE)).to_have_count(1)
    expect(page.locator(MORE)).to_have_text("+1 more")


def test_the_pointer_on_a_box_stops_its_time_and_leaving_it_lets_the_time_run(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    api.put(PERSONAL, json={"notification_duration_info": 2}).raise_for_status()
    page.clock.install()
    _open(page, base_url)
    _send(api, "Stay")
    box = page.locator(NOTICE)
    expect(box).to_have_count(1)
    box.hover()
    page.clock.run_for(10_000)
    expect(box).to_have_count(1)  # five times its time went by, the pointer is still on it
    page.mouse.move(5, 5)
    page.clock.run_for(3_000)
    expect(box).to_have_count(0)


def test_the_keyboard_on_a_box_stops_its_time_too(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    api.put(PERSONAL, json={"notification_duration_info": 2}).raise_for_status()
    page.clock.install()
    _open(page, base_url)
    _send(api, "Read me", link="/executions")
    box = page.locator(NOTICE)
    expect(box).to_have_count(1)
    box.locator("a").focus()
    page.clock.run_for(10_000)
    expect(box).to_have_count(1)
    page.evaluate("document.activeElement.blur()")
    page.clock.run_for(3_000)
    expect(box).to_have_count(0)


def test_escape_closes_the_focused_box_and_gives_the_focus_back(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open(page, base_url)
    before = page.locator("[data-theme-toggle]")
    before.focus()
    _send(api, "One")
    _send(api, "Two")
    expect(page.locator(NOTICE)).to_have_count(2)
    page.locator(NOTICE).first.get_by_role("button", name="Close notification").focus()
    page.keyboard.press("Escape")
    eventually(lambda: _texts(page), ["Two"], page=page)
    expect(before).to_be_focused()


def test_with_reduced_motion_a_box_goes_at_once(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    page.emulate_media(reduced_motion="reduce")
    _open(page, base_url)
    _send(api, "No fade")
    box = page.locator(NOTICE)
    expect(box).to_have_count(1)
    box.get_by_role("button", name="Close notification").click()
    expect(box).to_have_count(0, timeout=150)  # shorter than the fade of 300 ms
    expect(page.locator(HOST)).to_be_hidden()


# ── every page, and nothing is kept ──────────────────────────────────


def test_it_works_on_other_pages_and_a_reload_shows_nothing(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    for path in ("/pipelines", "/executions", "/settings/personal"):
        _open(page, base_url, path)
        _send(api, f"On {path}", "success")
        expect(page.locator(NOTICE)).to_have_count(1)
        expect(page.locator("[data-notice-text]")).to_have_text(f"On {path}")
        page.reload()
        expect(page.locator(f"{HOST}[data-open]")).to_be_attached()
        expect(page.locator(NOTICE)).to_have_count(0)


def test_a_box_comes_to_every_open_page(page: Page, base_url: str, api: httpx.Client) -> None:
    other = page.context.new_page()
    _open(page, base_url)
    _open(other, base_url, "/executions")
    _send(api, "For both")
    expect(page.locator(NOTICE)).to_have_count(1)
    expect(other.locator(NOTICE)).to_have_count(1)
    other.close()


# ── the settings page ────────────────────────────────────────────────


def test_the_personal_page_has_a_notifications_section_with_the_defaults_and_a_way_back(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    page.goto(f"{base_url}/settings/personal")
    section = page.locator("[data-form=general]")
    expect(section).to_contain_text("Notifications")
    fields = {
        "notification_duration_success": "5",
        "notification_duration_info": "5",
        "notification_duration_warning": "8",
        "notification_duration_error": "8",
        "notification_max_visible": "4",
    }
    for key, shown in fields.items():
        expect(page.locator(f'input[data-field-key="{key}"]')).to_have_value(shown)
    error: Locator = page.locator('input[data-field-key="notification_duration_error"]')
    reset = page.get_by_role("button", name="Reset to default: Error notifications stay for")
    expect(reset).to_be_hidden()
    error.fill("20")
    eventually(lambda: api.get(PERSONAL).json()["notification_duration_error"], 20, page=page)
    expect(reset).to_be_visible()
    reset.click()
    expect(error).to_have_value("8")
    eventually(lambda: api.get(PERSONAL).json()["notification_duration_error"], None, page=page)
    shown_at_once = page.locator('input[data-field-key="notification_max_visible"]')
    shown_at_once.fill(
        "11"
    )  # out of its bounds: the server refuses it and the page shows what it holds
    expect(page.locator("[data-form-error]").first).to_contain_text("use a number from 1 to 10")
    assert api.get(PERSONAL).json()["notification_max_visible"] is None
