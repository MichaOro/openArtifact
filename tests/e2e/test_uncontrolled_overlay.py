"""The overlay for executions the system ended without a stop by the owner (ADR-106): on every page, at a load, lists the ones not acknowledged yet as
long rows; Acknowledge (one or all) is stored on the server and never comes back; Open leads to the flow page; Rerun starts the execution again and counts
as seen; Escape closes it without acknowledging; and the Executions page has the filter "Ended by the system"."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, echo_pipeline, executions, run_started


def _ended_by_the_system(
    database: Path, execution_id: str, cause: str = "restart", note: str = "Interrupted by restart"
) -> None:
    """What a restart leaves behind in the database: the execution stopped, the cause set, nothing acknowledged."""
    with sqlite3.connect(database, timeout=20) as conn:
        conn.execute(
            "UPDATE executions SET status = 'stopped', note = ?, end_cause = ?, acknowledged_at = NULL, "
            "acknowledged_by = NULL WHERE id = ?",
            (note, cause, execution_id),
        )


def _one_ended(api: httpx.Client, database: Path, title: str = "Item") -> dict[str, Any]:
    pipeline = echo_pipeline(api)
    api.post(
        f"/api/pipelines/{pipeline['id']}/publish", json={"acknowledge": True}
    ).raise_for_status()
    task: dict[str, Any] = api.post("/api/tasks", json={"title": title}).json()
    run_started(api, task, pipeline)
    _ended_by_the_system(database, executions(api, task)[0]["id"])
    return task


def _armed(page: Page) -> Any:
    """The overlay, shown and ready: for the first moments it ignores a click or key on a row and on the footer buttons (ARM_MS), so a click
    that was not meant for it cannot acknowledge. Tests that act deliberately wait for that."""
    overlay = page.locator("#uncontrolled-modal")
    expect(overlay).to_be_visible()
    expect(overlay).to_have_attribute("data-armed", "true")
    return overlay


def _unseen(api: httpx.Client) -> list[dict[str, Any]]:
    return api.get(  # type: ignore[no-any-return]
        "/api/executions", params={"end_cause": "any", "acknowledged": "false"}
    ).json()["items"]


def test_an_execution_the_system_ended_is_listed_at_a_load_and_acknowledged_for_good(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    task = _one_ended(api, database, "Lighthouse")
    page.goto(f"{base_url}/")
    overlay = page.locator("#uncontrolled-modal")
    expect(overlay).to_be_visible()
    expect(overlay.locator(".modal__title")).to_have_text("Executions the system ended (1)")
    row = overlay.locator(".long-row")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("Lighthouse")
    expect(row).to_contain_text(f"#{task['number']}/#1")
    expect(row).to_contain_text("Interrupted by restart")
    expect(row.locator("[data-kind='real']")).to_be_visible()
    row.get_by_role("button", name=re.compile("Actions of execution")).click()
    page.get_by_role("menuitem", name="Acknowledge").click()
    expect(overlay).to_be_hidden()  # nothing unseen is left: it closes by itself
    page.reload()
    expect(
        page.locator("#uncontrolled-modal")
    ).to_be_hidden()  # an acknowledged one never comes back
    done = api.get("/api/executions", params={"end_cause": "any"}).json()["items"][0]
    assert done["acknowledged"] is True
    assert (
        api.get("/api/executions", params={"end_cause": "any", "acknowledged": "false"}).json()[
            "items"
        ]
        == []
    )


def test_the_overlay_shows_on_any_page_and_again_after_a_reload_until_it_is_acknowledged(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    _one_ended(api, database)
    page.goto(f"{base_url}/executions")
    overlay = page.locator("#uncontrolled-modal")
    expect(overlay).to_be_visible()
    assert len(_unseen(api)) == 1
    page.reload()
    _armed(page)  # a reload does not acknowledge: it shows again
    page.get_by_role("button", name="Acknowledge all").click()
    expect(page.locator("#uncontrolled-modal")).to_be_hidden()


def test_open_and_show_in_the_overview_count_as_seen_and_the_window_does_not_come_back_there(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    """Going to the execution or to the overview acknowledges first (the owner could not reach either page otherwise: the window came back)."""
    task = _one_ended(api, database)
    page.goto(f"{base_url}/")
    _armed(page)
    page.locator("#uncontrolled-modal .long-row .long-row__open").click()
    expect(page).to_have_url(
        re.compile(rf"/artifacts/{task['number']}/executions/[0-9a-f-]+\?from=executions")
    )
    expect(
        page.locator("#uncontrolled-modal")
    ).to_be_hidden()  # not shown again on the page the user wanted
    assert (
        api.get("/api/executions", params={"end_cause": "any", "acknowledged": "false"}).json()[
            "items"
        ]
        == []
    )
    # the same for "Show in the overview" with a second one
    task = _one_ended(api, database)
    page.goto(f"{base_url}/")
    _armed(page)
    page.get_by_role("button", name="Show in the overview").click()
    expect(page).to_have_url(re.compile(r"/executions\?ended=system$"))
    expect(page.locator("#uncontrolled-modal")).to_be_hidden()
    expect(page.locator(".ex-row")).not_to_have_count(0)  # the acknowledged ones are listed too


def test_rerun_from_the_overlay_starts_the_execution_again_and_counts_as_seen(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    task = _one_ended(api, database)
    page.goto(f"{base_url}/")
    row = page.locator("#uncontrolled-modal .long-row")
    row.get_by_role("button", name=re.compile("Actions of execution")).click()
    page.get_by_role(
        "menuitem", name="Rerun"
    ).click()  # the same version is published: it starts at once, no question
    expect(page.locator("#uncontrolled-modal")).to_be_hidden()
    Board._eventually(lambda: [e["number"] for e in executions(api, task)][:1], [2], 20)
    assert (
        api.get("/api/executions", params={"end_cause": "any", "acknowledged": "false"}).json()[
            "items"
        ]
        == []
    )


def test_the_executions_page_filters_by_ended_by_the_system(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    pipeline = echo_pipeline(api)
    quiet = api.post("/api/tasks", json={"title": "Quiet"}).json()
    run_started(api, quiet, pipeline)
    _one_ended(api, database, "Lost")
    page.goto(f"{base_url}/executions?ended=system")
    _armed(page)
    page.get_by_role("button", name="Acknowledge all").click()  # the overlay would stand in the way
    expect(page.locator("#uncontrolled-modal")).to_be_hidden()
    expect(page.locator(".ex-row")).to_have_count(1)
    expect(page.locator(".ex-row")).to_contain_text("Lost")
    page.locator("[data-filters-toggle]").click()
    ended = page.get_by_role("group", name="Ended", exact=True).locator(
        ".ex-toggle", has_text="Ended by the system"
    )
    expect(ended.locator("input")).to_be_checked()
    ended.click()
    expect(page.locator(".ex-row")).to_have_count(2)
    assert "ended=system" not in page.url
    ended.click()
    expect(page).to_have_url(re.compile(r"ended=system"))
    expect(page.locator(".ex-row")).to_have_count(1)


# ── only explicit actions acknowledge (ADR-106 addendum 2) ────────────


def test_the_focus_lands_on_the_heading_and_not_on_a_row_or_a_button(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    _one_ended(api, database)
    page.goto(f"{base_url}/")
    overlay = _armed(page)
    expect(
        overlay.locator(".modal__title")
    ).to_be_focused()  # Enter or Space typed meanwhile does nothing
    page.keyboard.press("Enter")
    page.keyboard.press("Space")
    expect(overlay).to_be_visible()
    assert len(_unseen(api)) == 1


def test_a_click_that_was_not_meant_for_the_window_is_ignored_while_it_pops_up(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    """The window can appear under the pointer: a click on a row or a footer button in the first moments does nothing."""
    task = _one_ended(api, database)
    # The clicks are made by the page itself in the very moment the window opens (an observer on its open attribute runs before any timer), so a
    # slow machine cannot let the arming delay (ARM_MS) pass between the pop-up and the click; the page reports whether it was still unarmed.
    page.add_init_script(
        """
        new MutationObserver((_, observer) => {
          const dialog = document.querySelector('#uncontrolled-modal');
          const row = dialog && dialog.querySelector('.long-row__open');
          if (!dialog || !dialog.open || !row || window.__clickedWhileUnarmed !== undefined) return;
          window.__clickedWhileUnarmed = dialog.dataset.armed !== 'true';
          row.click();
          document.querySelector('[data-uncontrolled-ack-all]').click();
          document.querySelector('[data-uncontrolled-overview]').click();
          observer.disconnect();
        }).observe(document, { subtree: true, childList: true, attributes: true });
        """
    )
    page.goto(f"{base_url}/")
    page.wait_for_selector("#uncontrolled-modal[open]")
    assert page.evaluate("window.__clickedWhileUnarmed") is True
    assert len(_unseen(api)) == 1
    expect(page).to_have_url(f"{base_url}/")
    overlay = _armed(page)  # ready: now a deliberate click works
    overlay.locator(".long-row__open").click()
    expect(page).to_have_url(re.compile(rf"/artifacts/{task['number']}/executions/"))
    assert _unseen(api) == []


def test_nothing_else_acknowledges(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    """Title, intro and hint text, the free footer, the backdrop (the window stays), the menu trigger and a reload (soft and hard) leave it unseen."""
    _one_ended(api, database)
    page.goto(f"{base_url}/")
    overlay = _armed(page)
    for part in (
        overlay.locator(".modal__title"),
        overlay.locator(".uncontrolled__intro"),
        overlay.locator(".uncontrolled__hint"),
        overlay.locator(".modal__footer"),
    ):
        part.click(position={"x": 4, "y": 4})
        expect(overlay).to_be_visible()
        assert len(_unseen(api)) == 1
    page.mouse.click(4, 4)  # the backdrop is not a close control: it does nothing
    expect(overlay).to_be_visible()
    assert len(_unseen(api)) == 1
    overlay.get_by_role("button", name=re.compile("Actions of execution")).click()
    expect(
        page.get_by_role("menuitem", name="Acknowledge")
    ).to_be_visible()  # the trigger only opens the menu
    expect(page).to_have_url(f"{base_url}/")
    assert len(_unseen(api)) == 1
    page.keyboard.press("Escape")  # inside the open menu it only closes the menu
    expect(page.get_by_role("menuitem", name="Acknowledge")).to_be_hidden()
    expect(overlay).to_be_visible()
    assert len(_unseen(api)) == 1
    page.reload()  # a soft reload: we do not know whether it was seen
    _armed(page)
    page.goto(f"{base_url}/executions")  # another way to the next page
    _armed(page)
    assert len(_unseen(api)) == 1


def test_the_close_button_acknowledges_all_that_are_listed_for_good(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    """Closing means 'I do not want to see this any more' (the owner's rule): all listed ones are acknowledged."""
    _one_ended(api, database, "First")
    _one_ended(api, database, "Second")
    page.goto(f"{base_url}/")
    overlay = _armed(page)
    overlay.locator("[data-modal-close]").click()
    expect(overlay).to_be_hidden()
    Board._eventually(lambda: len(_unseen(api)), 0, 10)
    page.reload()
    expect(page.locator("#uncontrolled-modal")).to_be_hidden()  # it does not come back


def test_escape_is_the_keyboard_way_of_the_close_button_and_acknowledges_all_too(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    _one_ended(api, database, "First")
    _one_ended(api, database, "Second")
    page.goto(f"{base_url}/")
    overlay = _armed(page)
    page.keyboard.press("Escape")
    expect(overlay).to_be_hidden()
    Board._eventually(lambda: len(_unseen(api)), 0, 10)
    page.reload()
    expect(page.locator("#uncontrolled-modal")).to_be_hidden()


def test_a_click_on_a_row_acknowledges_only_that_one_when_two_are_listed(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    _one_ended(api, database, "First")
    second = _one_ended(api, database, "Second")
    page.goto(f"{base_url}/")
    overlay = _armed(page)
    expect(overlay.locator(".long-row")).to_have_count(2)
    overlay.locator(".long-row", has_text="Second").locator(".long-row__open").click()
    expect(page).to_have_url(re.compile(rf"/artifacts/{second['number']}/executions/"))
    left = _unseen(api)
    assert (
        len(left) == 1 and left[0]["task"]["title"] == "First"
    )  # the other one stays for the next time


def test_enter_on_a_focused_row_opens_and_acknowledges_that_one(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    task = _one_ended(api, database)
    page.goto(f"{base_url}/")
    overlay = _armed(page)
    overlay.locator(".long-row__open").focus()
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile(rf"/artifacts/{task['number']}/executions/"))
    assert _unseen(api) == []


def test_the_menu_of_a_row_opens_or_acknowledges_that_one(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    _one_ended(api, database, "First")
    second = _one_ended(api, database, "Second")
    page.goto(f"{base_url}/")
    overlay = _armed(page)
    overlay.locator(".long-row", has_text="First").get_by_role(
        "button", name=re.compile("Actions of execution")
    ).click()
    page.get_by_role("menuitem", name="Acknowledge").click()
    expect(overlay.locator(".long-row")).to_have_count(1)
    left = _unseen(api)
    assert len(left) == 1 and left[0]["task"]["title"] == "Second"
    overlay.locator(".long-row").get_by_role(
        "button", name=re.compile("Actions of execution")
    ).click()
    page.get_by_role("menuitem", name="Open").click()
    expect(page).to_have_url(re.compile(rf"/artifacts/{second['number']}/executions/"))
    assert _unseen(api) == []


def test_acknowledge_all_acknowledges_every_listed_one(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    _one_ended(api, database, "First")
    _one_ended(api, database, "Second")
    page.goto(f"{base_url}/")
    _armed(page)
    page.get_by_role("button", name="Acknowledge all").click()
    expect(page.locator("#uncontrolled-modal")).to_be_hidden()
    assert _unseen(api) == []
