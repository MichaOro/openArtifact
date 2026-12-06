"""The rail of the dialog that creates a card offers what a saved card has (Parent, Pipeline, Stage, Action, Needed fields, Fields, Pin, Workbench), collects the
values in the browser and sends them with the one create request; the Workbench files follow once the card exists. Cancelling sends nothing."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import FilePayload, Request, expect

from tests.agent_support import make_agent
from tests.e2e.helpers import Board, eventually
from tests.test_agent_node import _flow

FIELDS = [
    {"name": "repository", "label": "Repository", "kind": "text", "max_length": 200},
    {"name": "branch", "label": "Branch", "kind": "text", "max_length": 100},
]
EXTERNAL = {
    "runtime": "claude_code",
    "ext_provider": "anthropic",
    "ext_secret": "ANTHROPIC_KEY",
    "model": "sonnet",
    "push": False,
}


def _pipeline(api: httpx.Client) -> dict[str, Any]:
    api.put("/api/artifact-fields", json={"fields": FIELDS}).raise_for_status()
    agent = make_agent(api, **EXTERNAL, repo="${card.repository}", base="${card.branch}")  # type: ignore[arg-type]
    return _flow(api, agent)  # type: ignore[arg-type]


def _open_create(board: Board) -> Any:
    board.open().page.locator('[data-create-task][data-lane-title="Backlog"]').click()
    dialog = board.page.locator("#create-task-modal")
    expect(dialog.locator(".modal__title")).to_have_text("Create Artifact")
    rail = dialog.locator("[data-card-nav]")
    if rail.get_attribute("data-state") != "expanded":
        rail.locator("[data-card-nav-toggle]").click()
    return dialog


def _pick(dialog: Any, field: str, option: str) -> None:
    dialog.locator(f'[data-card-field="{field}"]').click()
    dialog.locator(".popover:not([hidden]) [role=option]").filter(has_text=option).first.click()


def test_a_card_is_created_with_a_parent_a_pipeline_fields_a_pin_and_files_in_one_step(
    board: Board,
) -> None:
    pipeline = _pipeline(board.api)
    parent = board.create("The parent")
    dialog = _open_create(board)
    rail = dialog.locator("[data-card-nav]")

    # the entries of a saved card are there, Archive and Delete are not
    for field in ("parent", "pipeline", "stage", "action"):
        expect(rail.locator(f'[data-card-field="{field}"]')).to_be_visible()
    for action in ("pin", "workbench"):
        expect(rail.locator(f'[data-card-action="{action}"]')).to_be_visible()
    for action in ("archive", "delete"):
        expect(rail.locator(f'[data-card-action="{action}"]')).to_be_hidden()

    dialog.locator("#create-task-modal-field-title").fill("Made in one step")
    _pick(dialog, "parent", "The parent")
    expect(rail.locator("[data-parent-value]")).to_have_text("The parent")
    _pick(dialog, "pipeline", pipeline["name"])
    # stage and action default to the first ones of the pipeline
    expect(rail.locator("[data-stage-value]")).not_to_have_text("\u2013")
    expect(rail.locator("[data-action-value]")).not_to_have_text("\u2013")

    # the pipeline needs the repository: the group shows it, a value typed there is collected
    needed = rail.locator("[data-nav-group=needed]")
    expect(needed).to_be_visible()
    needed.locator("[data-nav-group-toggle]").click()
    repository = needed.locator("#card-field-needed-repository")
    repository.fill("https://github.com/acme/site")
    repository.press("Enter")
    # the Fields entry holds the same values
    fields = rail.locator("[data-nav-group=fields]")
    fields.locator("[data-nav-group-toggle]").click()
    branch = fields.locator("#card-field-branch")
    branch.fill("develop")
    branch.press("Enter")

    rail.locator('[data-card-action="pin"]').click()
    expect(rail.locator('[data-card-action="pin"]')).to_have_attribute("aria-pressed", "true")

    # the files stay in the browser: no request until the card exists
    uploads: list[Request] = []
    board.page.on("request", lambda r: uploads.append(r) if "/workbench" in r.url else None)
    rail.locator('[data-card-action="workbench"]').click()
    window = board.page.locator("#workbench-draft-modal")
    expect(window).to_be_visible()
    chosen: list[FilePayload] = [
        {"name": "plan.md", "mimeType": "text/markdown", "buffer": b"# Plan"},
        {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"some notes"},
    ]
    window.locator("[data-wbd-input]").set_input_files(chosen)
    expect(window.locator("[data-draft-file]")).to_have_count(2)
    window.locator("[data-modal-close]").last.click()
    expect(window).to_be_hidden()
    assert uploads == []
    assert [t["title"] for t in board.api.get("/api/tasks").json()] == ["The parent"]

    creates: list[Request] = []
    board.page.on(
        "request",
        lambda r: (
            creates.append(r) if r.method == "POST" and r.url.endswith("/api/tasks") else None
        ),
    )
    dialog.locator("[data-submit]").click()
    expect(dialog).to_be_hidden()

    assert len(creates) == 1, "one create request carries every value"
    body = creates[0].post_data_json
    assert body is not None
    assert body["pinned"] is True
    assert body["parent_id"] == parent["id"]
    assert body["pipeline_id"] == pipeline["id"]
    assert body["fields"] == {"repository": "https://github.com/acme/site", "branch": "develop"}

    stages = board.api.get(f"/api/pipelines/{pipeline['id']}/stages").json()
    card = board.stored()["Made in one step"]
    assert card["pinned"] is True
    assert card["parent_id"] == parent["id"]
    assert card["fields"] == {"repository": "https://github.com/acme/site", "branch": "develop"}
    assert (card["pipeline_id"], card["stage_id"], card["action_id"]) == (
        pipeline["id"],
        stages[0]["id"],
        stages[0]["actions"][0]["id"],
    )
    assert board.api.get(f"/api/tasks/{card['id']}/executions").json()["items"] == [], (
        "nothing is started"
    )
    eventually(
        lambda: sorted(
            f["path"] for f in board.api.get(f"/api/tasks/{card['id']}/workbench").json()["uploads"]
        ),
        ["notes.txt", "plan.md"],
    )

    # the new card's own explorer shows them
    opened = board.open_card("Made in one step")
    opened.root.locator('[data-card-action="workbench"]').click()
    explorer = board.page.locator("#workbench-modal")
    expect(explorer.locator("[data-file]")).to_have_text(["notes.txt", "plan.md"])


def test_cancelling_drops_everything_and_nothing_is_sent_before_the_card_is_created(
    board: Board,
) -> None:
    _pipeline(board.api)
    board.create("The parent")
    requests: list[Request] = []
    board.page.on(
        "request",
        lambda r: requests.append(r) if "/api/" in r.url and r.method != "GET" else None,
    )
    dialog = _open_create(board)
    rail = dialog.locator("[data-card-nav]")
    dialog.locator("#create-task-modal-field-title").fill("Never made")
    _pick(dialog, "parent", "The parent")
    rail.locator('[data-card-action="pin"]').click()
    rail.locator('[data-card-action="workbench"]').click()
    window = board.page.locator("#workbench-draft-modal")
    window.locator("[data-wbd-input]").set_input_files(
        {"name": "plan.md", "mimeType": "text/markdown", "buffer": b"# Plan"}
    )
    expect(window.locator("[data-draft-file]")).to_have_count(1)
    window.locator("[data-modal-close]").last.click()
    dialog.locator("[data-cancel]").click()
    expect(dialog).to_be_hidden()
    assert requests == [], "no request of the browser changed anything"
    assert [t["title"] for t in board.api.get("/api/tasks").json()] == ["The parent"]

    # opened again, the rail starts empty: nothing of the dropped draft is left (the form keeps the text typed, as it always did)
    board.page.locator('[data-create-task][data-lane-title="Backlog"]').click()
    expect(rail.locator("[data-parent-value]")).to_have_text("None")
    expect(rail.locator('[data-card-action="pin"]')).to_have_attribute("aria-pressed", "false")
    rail.locator('[data-card-action="workbench"]').click()
    expect(window.locator("[data-draft-file]")).to_have_count(0)


def test_a_refused_value_is_shown_at_its_field_and_the_dialog_keeps_every_value(
    board: Board,
) -> None:
    board.api.put(
        "/api/artifact-fields",
        json={
            "fields": [{"name": "size", "label": "Size", "kind": "number", "integer_only": True}]
        },
    ).raise_for_status()
    dialog = _open_create(board)
    rail = dialog.locator("[data-card-nav]")
    dialog.locator("#create-task-modal-field-title").fill("Refused")
    fields = rail.locator("[data-nav-group=fields]")
    fields.locator("[data-nav-group-toggle]").click()
    size = fields.locator("#card-field-size")
    size.fill("2.5")
    size.press("Enter")
    dialog.locator("[data-submit]").click()
    expect(fields.locator("#card-field-size-error")).to_be_visible()
    expect(dialog).to_be_visible()
    expect(dialog.locator("#create-task-modal-field-title")).to_have_value("Refused")
    assert board.api.get("/api/tasks").json() == []
    # corrected, the same dialog creates it
    size.fill("3")
    size.press("Enter")
    dialog.locator("[data-submit]").click()
    expect(dialog).to_be_hidden()
    eventually(lambda: board.stored().get("Refused", {}).get("fields"), {"size": 3})
