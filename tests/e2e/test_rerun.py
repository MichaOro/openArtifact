"""Rerun (ADR-099) and the one way an origin is named: the Rerun button of the bulk bar of the Executions page and of the rows of an
artifact's History tab (a real run asks first, a dry run starts at once, a running one is greyed), the Versions tab saying who published
a version, and "Browser" for the origin `user` in the Started by chips."""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import (
    Board,
    echo_pipeline,
    executions,
    run_started,
    slow_flow,
    start,
    wait_executions,
)
from tests.helpers import post


def _published_echo(api: httpx.Client) -> dict[str, Any]:
    """The echo pipeline, published: a rerun runs the published version and refuses a pipeline that was never published."""
    pipeline = echo_pipeline(api)
    response = api.post(f"/api/pipelines/{pipeline['id']}/publish", json={"acknowledge": True})
    assert response.status_code in (200, 201), response.text
    return pipeline


def _dry(api: httpx.Client, task: dict[str, Any], pipeline: dict[str, Any]) -> None:
    response = api.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], "dry_run": True}
    )
    assert response.status_code == 201, response.text
    Board._eventually(
        lambda: all(e["status"] != "running" for e in executions(api, task)), True, 20
    )


# ── the History tab of an artifact ────────────────────────────────────


def test_a_row_of_the_history_tab_reruns_a_real_run_after_asking_and_a_dry_run_at_once(
    board: Board, api: httpx.Client
) -> None:
    pipeline = _published_echo(api)
    task = board.create("Item")
    run_started(api, task, pipeline)
    dialog = board.open().open_card("Item").open_history()
    row = dialog.history.locator(".history-row").first
    rerun = row.locator("[data-row-rerun]")
    expect(rerun).to_be_visible()
    expect(rerun).to_have_attribute("aria-label", "Rerun execution #1")
    expect(rerun.locator("svg")).to_have_count(1)
    # a real run writes again: the dialog asks first and names what it will start
    rerun.click()
    confirm = board.page.locator("#delete-execution-modal")
    expect(confirm).to_be_visible()
    expect(confirm).to_contain_text("1 real and 0 dry runs")
    confirm.get_by_role("button", name="Cancel").click()
    assert len(executions(api, task)) == 1, "cancelled: nothing was started"
    rerun.click()
    confirm.get_by_role("button", name="Rerun").click()
    wait_executions(api, task, ["done", "done"])
    expect(dialog.history.locator(".history-row")).to_have_count(2)
    assert executions(api, task)[0]["started_by"] == "user"
    # a dry run starts at once, without asking
    other = board.create("Other")
    _dry(api, other, pipeline)
    board.page.reload()
    dry = board.open().open_card("Other").open_history()
    dry.history.locator(".history-row").first.locator("[data-row-rerun]").click()
    wait_executions(api, other, ["done", "done"])
    expect(board.page.locator("#delete-execution-modal")).to_be_hidden()
    assert [e["dry_run"] for e in executions(api, other)] == [True, True], "a dry run stays one"


def test_a_running_row_has_its_rerun_greyed_and_a_never_published_pipeline_is_refused_with_the_reason(
    board: Board, api: httpx.Client
) -> None:
    task = board.create("Item")
    slow = slow_flow(api, seconds=60)
    start(api, task, slow)
    wait_executions(api, task, ["running"])
    dialog = board.open().open_card("Item").open_history()
    running = dialog.history.locator(".history-row").first.locator("[data-row-rerun]")
    expect(running).to_have_attribute("aria-disabled", "true")
    api.post(f"/api/tasks/{task['id']}/run/stop").raise_for_status()
    wait_executions(api, task, ["stopped"])
    # the pipeline was never published: the rerun is refused and the page says why, nothing is started
    running.click()
    confirm = board.page.locator("#delete-execution-modal")
    confirm.get_by_role("button", name="Rerun").click()
    expect(dialog.history.locator("[data-history-alert]")).to_contain_text("never been published")
    assert len(executions(api, task)) == 1


# ── the Executions page ───────────────────────────────────────────────


def test_the_bulk_bar_has_rerun_left_of_clear_selection_and_reruns_what_is_selected(
    page: Page, base_url: str, api: httpx.Client, board: Board
) -> None:
    pipeline = _published_echo(api)
    real, dry, dry_too = board.create("Real"), board.create("Dry"), board.create("Dry too")
    run_started(api, real, pipeline)
    _dry(api, dry, pipeline)
    _dry(api, dry_too, pipeline)
    page.goto(f"{base_url}/executions")
    rows = page.locator(".ex-row")
    expect(rows).to_have_count(3)
    bar, confirm = page.locator("[data-bulk]"), page.locator("#confirm-modal")
    expect(bar).to_be_hidden()
    rows.first.locator("[data-select]").check()  # the newest: the dry run of "Dry too"
    expect(bar).to_be_visible()
    rerun, clear = bar.locator("[data-bulk-rerun]"), bar.locator("[data-bulk-clear]")
    expect(rerun).to_contain_text("Rerun")
    expect(rerun.locator("svg")).to_have_count(1)
    assert rerun.bounding_box()["x"] < clear.bounding_box()["x"], (  # type: ignore[index]
        "Rerun stands left of Clear selection"
    )
    # a dry run alone starts without asking
    rerun.click()
    expect(confirm).to_be_hidden()
    wait_executions(api, dry_too, ["done", "done"])
    expect(rows).to_have_count(4)
    expect(bar).to_be_hidden()  # what was started is not selected any more
    # a real run and a dry run together: the dialog counts them, then both start again
    for title in ("Real", "Dry"):
        artifact = page.locator("[data-artifact]", has_text=re.compile(rf"{title}$"))
        rows.filter(has=artifact).locator("[data-select]").check()
    rerun.click()
    expect(confirm).to_contain_text("1 real and 1 dry runs")
    confirm.get_by_role("button", name="Rerun").click()
    wait_executions(api, real, ["done", "done"])
    wait_executions(api, dry, ["done", "done"])
    expect(page.locator("[data-live]")).to_contain_text("2 started")


def test_a_refused_rerun_stays_selected_and_says_why_while_the_others_start(
    page: Page, base_url: str, api: httpx.Client, board: Board
) -> None:
    pipeline = _published_echo(api)
    free, busy = board.create("Free"), board.create("Busy")
    _dry(api, free, pipeline)
    _dry(api, busy, pipeline)
    start(
        api, busy, slow_flow(api, seconds=60)
    )  # the artifact runs again: its old execution cannot start a second run on it
    wait_executions(api, busy, ["running", "done"])
    page.goto(f"{base_url}/executions")
    rows = page.locator(".ex-row")
    expect(rows).to_have_count(3)
    for title in ("Free", "Busy"):
        artifact = page.locator("[data-artifact]", has_text=re.compile(rf"{title}$"))
        rows.filter(has=artifact).filter(has_text="Done").locator("[data-select]").check()
    page.locator("[data-bulk-rerun]").click()  # dry runs only: no question
    wait_executions(api, free, ["done", "done"])
    expect(page.locator("[data-alert]")).to_contain_text("1 started, 1 refused")
    expect(page.locator("[data-alert]")).to_contain_text("already being processed")
    expect(page.locator("[data-bulk-count]")).to_have_text(
        "1 selected"
    )  # the refused one stays selected
    api.post(f"/api/tasks/{busy['id']}/run/stop")


def test_the_started_by_chips_name_the_browser_not_a_user(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}/executions")
    labels = [
        text.strip()
        for text in page.locator('[name="started_by"] ~ span:last-child').all_inner_texts()
    ]
    assert labels == ["Browser", "API", "MCP", "System"], labels


# ── the Versions tab ──────────────────────────────────────────────────


def test_a_version_says_who_published_it(page: Page, base_url: str, api: httpx.Client) -> None:
    post(api, "/api/actions", name="Gap")
    page.goto(f"{base_url}/actions")
    page.locator(".mg-card", has_text="Gap").click()
    panel = page.locator(".mg__panel")
    panel.get_by_role("tab", name="Versions").click()
    panel.get_by_role("button", name="Publish", exact=True).click()
    page.locator("#confirm-modal").get_by_role("button", name="Publish").click()
    row = panel.locator('.mg-version[data-version="1"]')
    expect(row).to_contain_text("Published by Browser")
    expect(row).not_to_contain_text(re.compile("in the browser", re.I))
