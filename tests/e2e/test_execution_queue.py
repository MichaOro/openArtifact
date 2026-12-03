"""The queue of executions in the browser (card #366, ADR-129): a start above the limit waits as a queued row with its place in the note, the
row can be cancelled from the list, and when a run ends the waiting one begins and its row changes by itself."""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import SECURED_TOKEN
from tests.e2e.helpers import executions, slow_flow, wait_executions


@pytest.fixture
def api(secured_url: str) -> Iterator[httpx.Client]:
    """The REST client with the token; the server is emptied first and the limit of the user is put back afterwards."""
    headers = {"Authorization": f"Bearer {SECURED_TOKEN}"}
    with httpx.Client(base_url=secured_url, headers=headers) as client:
        client.put("/api/settings/personal", json={"max_parallel_executions": None})
        for task in client.get("/api/tasks").json():
            client.post(f"/api/tasks/{task['id']}/run/stop")
            assert client.delete(f"/api/tasks/{task['id']}").status_code == 204
        for path in ("/api/pipelines", "/api/actions"):
            for graph in client.get(path).json():
                assert client.delete(f"{path}/{graph['id']}").status_code == 204
        yield client
        for task in client.get("/api/tasks").json():
            client.post(f"/api/tasks/{task['id']}/run/stop")
        client.put("/api/settings/personal", json={"max_parallel_executions": None})


@pytest.fixture(autouse=True)
def _signed_in(page: Page, secured_url: str) -> None:
    page.goto(f"{secured_url}/login")
    page.fill("#token", SECURED_TOKEN)
    page.click("button[type=submit]")
    expect(page.locator(".lane")).to_have_count(3)


def _queue_two(api: httpx.Client) -> tuple[dict[str, object], dict[str, object]]:
    """Card A runs (the limit is 1), card B waits."""
    pipeline = slow_flow(api, seconds=60)
    first = api.post("/api/tasks", json={"title": "Runs now"}).json()
    second = api.post("/api/tasks", json={"title": "Waits"}).json()
    api.put("/api/settings/personal", json={"max_parallel_executions": 1}).raise_for_status()
    assert (
        api.post(f"/api/tasks/{first['id']}/run", json={"pipeline_id": pipeline["id"]}).status_code
        == 201
    )
    waiting = api.post(f"/api/tasks/{second['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert waiting.status_code == 202 and waiting.json()["status"] == "queued"
    wait_executions(api, second, ["queued"])
    return first, second


def test_a_queued_row_shows_its_mark_and_place_and_can_be_cancelled_from_the_list(
    page: Page, secured_url: str, api: httpx.Client
) -> None:
    first, second = _queue_two(api)
    page.goto(f"{secured_url}/executions")
    expect(page.locator("[data-list]")).to_have_attribute("aria-busy", "false")
    rows = page.locator(".ex-row")
    expect(rows).to_have_count(2)
    waiting = rows.first
    expect(waiting.locator(".history-chip")).to_have_text("Queued")
    expect(waiting.locator("[data-note]")).to_have_text("Queued: position 1")
    expect(waiting.locator("[data-duration]")).to_have_text("")  # the wait is not a duration
    expect(
        waiting.locator("[data-delete]")
    ).to_be_hidden()  # a waiting start is cancelled, not deleted
    expect(waiting.locator("[data-select]")).to_be_disabled()
    expect(rows.nth(1).locator(".history-chip")).to_have_text("Running")

    stop = waiting.locator("[data-stop]")
    expect(stop).to_be_visible()
    stop.click()
    dialog = page.locator("#confirm-modal")
    dialog.get_by_role("button", name="Stop execution").click()
    expect(dialog).to_be_hidden()
    expect(waiting.locator(".history-chip")).to_have_text("Stopped")
    expect(waiting.locator("[data-note]")).to_have_text("Cancelled while queued")
    assert executions(api, second)[0]["note"] == "Cancelled while queued"
    assert executions(api, first)[0]["status"] == "running"  # the running one was not touched


def test_the_filter_offers_queued_and_a_waiting_row_begins_by_itself_when_the_run_ends(
    page: Page, secured_url: str, api: httpx.Client
) -> None:
    first, second = _queue_two(api)
    page.goto(f"{secured_url}/executions?status=queued")
    expect(page.locator("[data-list]")).to_have_attribute("aria-busy", "false")
    rows = page.locator(".ex-row")
    expect(rows).to_have_count(1)
    expect(rows.first.locator(".history-chip")).to_have_text("Queued")
    page.locator("[data-filters-toggle]").click()
    expect(page.locator("input[name=status][value=queued]")).to_be_checked()
    api.post(f"/api/tasks/{first['id']}/run/stop").raise_for_status()
    # the run ended: the waiting one began and its row says so (the page was told, nobody reloaded it)
    wait_executions(api, second, ["running"])
    expect(rows.first.locator(".history-chip")).to_have_text("Running")
