"""Processing an artifact in a pipeline: start and stop in the dialog, and the lock while it runs."""

from __future__ import annotations

import re

import httpx
from playwright.sync_api import Route, expect

from tests.e2e.helpers import Board, eventually
from tests.helpers import build_pipeline, slow_pipeline

DASH = "\u2013"  # what an empty rail entry shows


def test_start_and_stop_in_the_dialog_and_the_artifact_is_locked_while_it_runs(
    board: Board, api: httpx.Client
) -> None:
    slow_pipeline(api, stage_name="Gap analysis")
    task = board.create("Item")
    board.open()
    dialog = board.open_card("Item")
    run = dialog.root.locator('[data-card-action="run"]')
    expect(run).to_contain_text("Start processing")
    expect(dialog.rail("pipeline")).to_contain_text("Flow")
    expect(dialog.rail("stage")).to_contain_text("Gap analysis")

    run.click()
    expect(run).to_contain_text("Stop processing")
    expect(dialog.rail("lane")).to_have_attribute("aria-disabled", "true")
    expect(dialog.rail("stage")).to_have_attribute("aria-disabled", "true")
    expect(board.card("Item").locator(".task-card__run")).to_contain_text("Gap analysis · running")
    assert api.patch(f"/api/tasks/{task['id']}", json={"status": "done"}).status_code == 409

    run.click()
    expect(run).to_contain_text("Start processing")
    expect(dialog.rail("lane")).to_have_attribute("aria-disabled", "false")
    expect(board.card("Item").locator(".task-card__run")).to_contain_text("stopped")
    assert api.patch(f"/api/tasks/{task['id']}", json={"status": "done"}).status_code == 200


def test_the_buttons_stay_where_they_are_when_the_dialog_switches_to_editing(
    board: Board, api: httpx.Client
) -> None:
    slow_pipeline(api, stage_name="Gap analysis")
    board.create("Item")
    board.open()
    dialog = board.open_card("Item")
    close = dialog.root.locator("[data-modal-close]").last.bounding_box()
    edit = dialog.root.locator("[data-view-edit]")
    before = edit.bounding_box()
    dialog.edit()
    dialog.settle()
    save = dialog.root.locator("[data-submit]").bounding_box()
    assert close is not None and before is not None and save is not None
    assert abs(save["y"] - before["y"]) < 2  # Save sits where Edit was


def test_the_rail_picks_a_pipeline_stage_and_action_with_the_first_ones_filled_in(
    board: Board, api: httpx.Client
) -> None:
    """The three entries are the shared start target (components/start-target-rail.js): a card is started where it stands or at the first
    stage and action of its pipeline, so a new pipeline fills the stage and the action in, and a new stage fills in its action."""
    build_pipeline(api, stages=2, name="Flow A", stage_name="A stage {}")
    build_pipeline(api, stages=2, name="Flow B", stage_name="B stage {}")
    board.create("Item")
    board.open()
    dialog = board.open_card("Item")
    run = dialog.root.locator('[data-card-action="run"]')
    expect(dialog.rail("pipeline")).to_contain_text(
        DASH
    )  # two pipelines: none is chosen for the card
    expect(run).to_be_disabled()
    dialog.rail("pipeline").click()
    dialog.option("Flow A").click()
    expect(dialog.rail("pipeline")).to_contain_text("Flow A")
    expect(dialog.rail("stage")).to_contain_text("A stage 1")  # the first stage is filled in
    expect(run).to_be_enabled()
    dialog.rail("stage").click()
    dialog.option("A stage 2").click()
    expect(dialog.rail("stage")).to_contain_text("A stage 2")
    dialog.rail("pipeline").click()
    dialog.option("Flow B").click()
    expect(dialog.rail("stage")).to_contain_text(
        "B stage 1"
    )  # a new pipeline: its first stage, not the old choice
    expect(dialog.rail("pipeline")).to_have_attribute("aria-label", "Pipeline: Flow B")


def test_a_board_opened_while_a_run_works_reads_the_summary_rows_and_shows_the_state_and_the_resume(
    board: Board, api: httpx.Client
) -> None:
    """The runs of the board come as summary rows (``view=board``: no steps, no stages); the card still shows the run, is locked while it
    works and, once stopped, the rail offers to start again where the run stood."""
    pipeline = slow_pipeline(api, stage_name="Gap analysis")
    task = board.create("Item")
    api.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]}
    ).raise_for_status()
    answers: list[dict[str, object]] = []
    board.page.on(
        "response",
        lambda response: (
            answers.append({"url": response.url, "rows": response.json()})
            if response.url.split("?")[0].endswith("/api/runs") and response.ok
            else None
        ),
    )
    board.open()
    line = board.card("Item").locator(".task-card__run")
    expect(line).to_have_text("Gap analysis · running")
    expect(board.card("Item")).to_have_class(re.compile("task-card--locked"))
    assert answers and all(a["url"].endswith("/api/runs?view=board") for a in answers)  # type: ignore[attr-defined]
    for answer in answers:
        assert answer["rows"] and all(
            "node_results" not in row and "stages" not in row
            for row in answer["rows"]  # type: ignore[attr-defined]
        )

    api.post(f"/api/tasks/{task['id']}/run/stop").raise_for_status()
    board.page.reload()
    expect(board.card("Item").locator(".task-card__run")).to_have_text("Gap analysis · stopped")
    dialog = board.open_card("Item")
    expect(dialog.rail("pipeline")).to_contain_text("Flow")
    expect(dialog.rail("stage")).to_contain_text("Gap analysis")
    expect(dialog.root.locator('[data-card-action="run"]')).to_contain_text("Start processing")


def test_a_run_that_begins_while_the_event_stream_is_still_opening_is_on_the_board_once_it_has_opened(
    board: Board, api: httpx.Client
) -> None:
    """The board asks for its runs together with the cards, before the event stream has opened. A run that begins between that read and the
    stream's opening is in no answer and in no event: the read at the stream's first opening is what shows it."""
    pipeline = slow_pipeline(api, stage_name="Gap analysis")
    task = board.create("Item")
    held: list[Route] = []
    board.page.route(
        "**/api/events*", lambda route: held.append(route)
    )  # the stream's opening is held
    answers: list[list[object]] = []
    board.page.on(
        "response",
        lambda response: (
            answers.append(response.json())
            if response.url.split("?")[0].endswith("/api/runs") and response.ok
            else None
        ),
    )
    board.page.goto(board.base_url)
    expect(board.card("Item")).to_be_visible()
    # the handlers above only run while a Playwright call is pending: the poll pauses through the page (a plain sleep never lets them run,
    # and the early answer may come after the card is drawn)
    eventually(lambda: len(answers) >= 1 and len(held) >= 1, True, 15, page=board.page)
    assert answers == [
        []
    ]  # the early read came with the cards, while the stream was not open: it knows no run

    api.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]}
    ).raise_for_status()
    for route in held:
        # The stream opens now, and stays silent: no frame, and no reconnect for ten minutes. A run.updated event or a second open
        # would show the run as well, so only the read at the first opening can.
        route.fulfill(
            status=200,
            headers={"content-type": "text/event-stream", "cache-control": "no-store"},
            body="retry: 600000\n\n",
        )

    expect(board.card("Item").locator(".task-card__run")).to_have_text("Gap analysis · running")
    expect(board.card("Item")).to_have_class(re.compile("task-card--locked"))
