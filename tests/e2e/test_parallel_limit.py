"""The limit of parallel executions (ADR-100): the switch in the personal settings and the refusal of a start above it."""

from __future__ import annotations

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, eventually
from tests.helpers import slow_pipeline

PERSONAL = "/api/settings/personal"


def test_the_limit_is_a_switch_with_a_number_and_a_start_above_it_is_refused_with_the_reason(
    page: Page, base_url: str, board: Board, api: httpx.Client
) -> None:
    page.goto(f"{base_url}/settings/personal")
    switch = page.locator('button[data-field-key="max_parallel_executions"]')
    number = page.locator('input[data-field-key="max_parallel_executions"]')
    expect(switch).to_have_attribute("aria-checked", "false")
    expect(number).to_be_hidden()
    switch.click()  # on: the suggested number, saved at once
    expect(number).to_have_value("3")
    eventually(lambda: api.get(PERSONAL).json()["max_parallel_executions"], 3)
    number.fill("1")
    eventually(lambda: api.get(PERSONAL).json()["max_parallel_executions"], 1)

    pipeline = slow_pipeline(api, stage_name="Gap analysis")
    first, second = board.create("First"), board.create("Second")
    held = api.post(f"/api/tasks/{first['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert held.status_code == 201, held.text  # holds the one slot
    board.open()
    dialog = board.open_card("Second")
    run = dialog.root.locator('[data-card-action="run"]')
    run.click()
    refused = page.get_by_text("The limit of 1 parallel executions is reached")
    expect(refused.first).to_be_visible()
    expect(run).to_contain_text("Start processing")  # nothing started
    running = api.get("/api/executions", params={"status": "running"}).json()["items"]
    assert [e["task_id"] for e in running] == [first["id"]]  # only the first one runs

    assert api.put(PERSONAL, json={"max_parallel_executions": None}).status_code == 200
    run.click()  # the limit is off: the same start goes through
    expect(run).to_contain_text("Stop processing")
    api.post(f"/api/tasks/{first['id']}/run/stop")
    api.post(f"/api/tasks/{second['id']}/run/stop")
