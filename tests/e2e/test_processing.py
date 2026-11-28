"""Processing an artifact in a pipeline: start and stop in the dialog, and the lock while it runs."""

from __future__ import annotations

import httpx
from playwright.sync_api import expect

from tests.e2e.helpers import Board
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
