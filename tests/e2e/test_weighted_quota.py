"""A run that waits for the weighted quota in the browser (card #365 step B, ADR-128): its row says *Waiting* with the weight it waits for, it can be
cancelled from the list, and when the agent that holds the places ends, the waiting run goes on by itself and its row changes without a reload.

The agents are real agent nodes of the internal runner on the local stand-in model: the one that holds the place answers after a pause."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from playwright.sync_api import Page, expect

from tests.agent_support import FakeLlm, completion
from tests.e2e.helpers import wait_executions
from tests.e2e.test_agent_tool_state import _flow
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.helpers import build_definition, build_pipeline, graph_url, link

__all__ = ["agents_url", "api", "llm", "signed_in"]  # the fixtures of the agent tests, used by name

NOTE = "Waiting: position 1 · weight 0.75 of quota 1 (in use 0.75)"


@pytest.fixture(autouse=True)
def _quota(api: httpx.Client) -> Iterator[None]:
    """A quota of 1 in which one internal agent weighs 0.75: a second one does not fit."""
    api.put(
        "/api/settings/personal",
        json={"execution_quota": 1.0, "quota_weight_internal": 0.75},
    ).raise_for_status()
    yield
    for task in api.get("/api/tasks").json():
        api.post(f"/api/tasks/{task['id']}/run/stop")
    api.put(
        "/api/settings/personal",
        json={"execution_quota": None, "quota_weight_internal": 0.2},
    ).raise_for_status()


def _two(api: httpx.Client, llm: FakeLlm) -> tuple[dict[str, Any], dict[str, Any]]:
    """A card whose agent holds the place for a while, and a card that waits after its first (timer) action for the place of its second."""
    holding = _flow(api, llm, [])
    agent_action = next(
        n["definition_id"]
        for n in api.get(graph_url(holding)).json()["nodes"]
        if n["kind"] == "action"
    )
    pipeline = build_pipeline(api, stages=2, stage_name="Stage {}")
    link(api, pipeline, pipeline["stages"][0][1], build_definition(api, "Pause", seconds=2))
    api.patch(
        f"{graph_url(pipeline)}/nodes/{pipeline['stages'][1][1]['id']}",
        json={"definition_id": agent_action},
    ).raise_for_status()
    llm.script = [(200, completion("held"), {}, 14.0), (200, completion("then this one"), {}, 4.0)]
    holder = api.post("/api/tasks", json={"title": "Holds the place"}).json()
    runner = api.post("/api/tasks", json={"title": "Waits mid-pipeline"}).json()
    started = api.post(f"/api/tasks/{holder['id']}/run", json={"pipeline_id": holding["id"]})
    assert started.status_code == 201, started.text
    started = api.post(f"/api/tasks/{runner['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert started.status_code == 201, started.text
    return holder, runner


def test_a_waiting_row_shows_its_mark_and_weight_and_goes_on_by_itself_when_the_place_is_free(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    _holder, runner = _two(api, llm)
    page = signed_in
    page.goto(f"{agents_url}/executions")
    expect(page.locator("[data-list]")).to_have_attribute("aria-busy", "false")
    row = page.locator(".ex-row").first
    expect(row.locator(".history-chip")).to_have_text("Waiting", timeout=20000)
    expect(row.locator("[data-note]")).to_have_text(NOTE)
    expect(row.locator("[data-duration]")).to_have_text("")  # the wait is not a duration
    expect(row.locator("[data-delete]")).to_be_hidden()  # it is cancelled, not deleted
    expect(row.locator("[data-stop]")).to_be_visible()
    # the holder's agent answers after its pause: the waiting run goes on and its row changes by itself, nobody reloads the page
    expect(row.locator(".history-chip")).to_have_text("Running", timeout=40000)
    wait_executions(api, runner, ["done"])
    expect(row.locator(".history-chip")).to_have_text("Done", timeout=20000)
    assert len(llm.completions()) == 2


def test_a_waiting_row_is_cancelled_from_the_list(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    holder, _runner = _two(api, llm)
    page = signed_in
    page.goto(f"{agents_url}/executions")
    expect(page.locator("[data-list]")).to_have_attribute("aria-busy", "false")
    row = page.locator(".ex-row").first
    expect(row.locator(".history-chip")).to_have_text("Waiting", timeout=20000)
    row.locator("[data-stop]").click()
    dialog = page.locator("#confirm-modal")
    dialog.get_by_role("button", name="Stop execution").click()
    expect(dialog).to_be_hidden()
    expect(row.locator(".history-chip")).to_have_text("Stopped")
    expect(row.locator("[data-note]")).to_have_text("Cancelled while waiting")
    assert (
        api.get(f"/api/tasks/{holder['id']}/executions").json()["items"][0]["status"] == "running"
    )
