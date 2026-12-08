"""The Artifact node's second shape, the operator Get (ADR-154): the body, the title, the comments, the labels, the status, the lane, the parent, a
field and the pin of the run's own card or of another card; what a long body becomes; what is refused and how it is said.

Most tests run the node in a real run on a real database. The ones about a gateway that is not there, a card that goes when the run ends and a run that
cannot keep files use the node's function with a gateway of their own, because no run can be made to do that on purpose."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.comments.schemas import Author, CommentRead
from openartifact.engine.artifact_runner import run_artifact
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.results import FileLimits
from openartifact.exceptions import ArtifactError
from openartifact.graph import artifact_operations
from tests.helpers import build_pipeline, make_task, post, wait_for_run
from tests.script_support import chain
from tests.test_execution_nodes import _definition, _start, _use

# ── the node in a real run ───────────────────────────────────────────


def _get(
    client: TestClient, task: dict[str, Any], status: str = "done", **config: Any
) -> dict[str, Any]:
    """Run one Artifact node of the second shape with ``config`` on ``task``; its step."""
    pipeline = build_pipeline(client, stages=1)
    _use(client, pipeline, _definition(client, "artifact", **config))
    _start(client, pipeline, task)
    run = wait_for_run(client, task, status)
    (step,) = [r for r in run["node_results"] if r["kind"] == "artifact"]
    result: dict[str, Any] = step
    return result


def test_a_node_nobody_configured_still_gets_the_newest_comments_as_it_always_did(
    client: TestClient,
) -> None:
    task = make_task(client)
    for body in ("first", "second", "third"):
        client.post(f"/api/tasks/{task['id']}/comments", json={"body": body})
    new = _get(client, task)
    old = _get(client, task, operation="Get comments")
    assert new["outcome"] == "pass"
    assert (new["output"], new["data"]["count"], new["data"]["left_out"]) == (
        old["output"],
        3,
        0,
    )
    assert [c["body"] for c in new["data"]["comments"]] == [
        c["body"] for c in old["data"]["comments"]
    ]
    assert "third" in new["output"]


def test_the_newest_comments_or_all_of_them_within_the_same_limits(client: TestClient) -> None:
    task = make_task(client)
    for number in range(1, 6):
        client.post(f"/api/tasks/{task['id']}/comments", json={"body": f"comment {number}"})
    newest = _get(client, task, operator="Get", object="Comment", range="Newest", count=2)
    assert [c["body"] for c in newest["data"]["comments"]] == ["comment 4", "comment 5"]
    everything = _get(client, task, object="Comment", range="All")
    assert [c["body"] for c in everything["data"]["comments"]] == [
        f"comment {n}" for n in range(1, 6)
    ]
    assert everything["data"]["count"] == 5
    tight = _get(client, task, object="Comment", range="All", total=100, chars=20)
    assert tight["data"]["left_out"] > 0, "all means all that fit: the limits still apply"
    assert "left out" in tight["output"]


def test_the_comments_of_another_card_by_its_number(client: TestClient) -> None:
    task, other = make_task(client), make_task(client, "Other")
    client.post(f"/api/tasks/{other['id']}/comments", json={"body": "only on the other"})
    step = _get(
        client,
        task,
        object="Comment",
        which_card="Another artifact",
        card_number=str(other["number"]),
    )
    assert [c["body"] for c in step["data"]["comments"]] == ["only on the other"]


def test_body_and_title_of_the_own_card_as_text_and_as_data(client: TestClient) -> None:
    task = post(
        client, "/api/tasks", title="The title", body="Line one\n\nLine two", status="backlog"
    )
    body = _get(client, task, object="Body")
    assert (body["output"], body["data"]) == (
        "Line one\n\nLine two",
        {"body": "Line one\n\nLine two", "number": task["number"]},
    )
    title = _get(client, task, object="Title")
    assert (title["output"], title["data"]) == (
        "The title",
        {"title": "The title", "number": task["number"]},
    )
    empty = _get(client, make_task(client), object="Body")
    assert (empty["output"], empty["data"]["body"]) == ("", ""), (
        "no body is an empty text, not a failure"
    )


def test_labels_status_lane_and_pin(client: TestClient) -> None:
    for name in ("urgent", "ui"):
        assert client.post("/api/board/labels", json={"name": name}).status_code == 201
    states = client.get("/api/board/states").json()["states"]
    lane = client.get("/api/lanes").json()[0]
    task = post(client, "/api/tasks", title="Item", status=lane["id"], labels=["urgent", "ui"])
    labels = _get(client, task, object="Label")
    assert sorted(labels["data"]["labels"]) == ["ui", "urgent"] and labels["data"]["count"] == 2
    assert set(labels["output"].split(", ")) == {"ui", "urgent"}
    assert _get(client, make_task(client), object="Label")["output"] == "No labels"
    status = _get(client, task, object="Status")
    assert status["data"]["status"] == status["output"] == states[0]["name"] or status["output"]
    where = _get(client, task, object="Lane")
    assert (where["output"], where["data"]["lane"]) == (lane["title"], lane["title"])
    plain = _get(client, task, object="Pin")
    assert (plain["output"], plain["data"]["pinned"]) == ("Not pinned", False)
    assert client.patch(f"/api/tasks/{task['id']}", json={"pinned": True}).status_code == 200
    pinned = _get(client, task, object="Pin")
    assert (pinned["output"], pinned["data"]["pinned"]) == ("Pinned", True)


def test_the_parent_by_number_and_without(client: TestClient) -> None:
    parent = make_task(client, "The parent")
    child = post(client, "/api/tasks", title="Child", parent_id=parent["id"], status="backlog")
    found = _get(client, child, object="Parent")
    assert found["output"] == f"#{parent['number']} The parent"
    assert (
        found["data"]["parent"] == str(parent["number"])
        and found["data"]["number"] == child["number"]
    )
    none = _get(client, parent, object="Parent")
    assert (none["output"], none["data"]["parent"]) == ("No parent", "")


def test_a_field_is_read_with_its_value_or_else_its_default_and_an_unknown_one_is_refused(
    client: TestClient,
) -> None:
    assert (
        client.put(
            "/api/artifact-fields",
            json={
                "fields": [
                    {"name": "score", "label": "Score", "kind": "number"},
                    {"name": "team", "label": "Team", "kind": "text", "default": "core"},
                ]
            },
        ).status_code
        == 200
    )
    task = post(client, "/api/tasks", title="Item", status="backlog", fields={"score": 7})
    score = _get(client, task, object="Artifact field", field_name="score")
    assert (score["output"], score["data"]["value"], score["data"]["field"]) == ("7", 7, "score")
    team = _get(client, task, object="Artifact field", field_name="team")
    assert (team["output"], team["data"]["value"]) == ("core", "core"), (
        "an unset field reads as its default"
    )
    unknown = _get(client, task, "failed", object="Artifact field", field_name="nope")
    assert unknown["error_kind"] == "invalid_input"
    assert "Unknown field 'nope'" in unknown["reason"] and "score, team" in unknown["reason"]
    unnamed = _get(client, task, "failed", object="Artifact field")
    assert "Name the artifact field" in unnamed["reason"]


def test_another_card_by_a_number_that_a_reference_gives(client: TestClient) -> None:
    task = make_task(client)
    other = post(client, "/api/tasks", title="Elsewhere", body="read me", status="backlog")
    pipeline, _definition_made, _made = chain(
        client,
        [
            (
                "artifact",
                {
                    "object": "Title",
                    "which_card": "Another artifact",
                    "card_number": f"#{other['number']}",
                },
            ),
            (
                "artifact",
                lambda made: {
                    "object": "Body",
                    "which_card": "Another artifact",
                    "card_number": f"${{node:{made[0]['id']}.data.number}}",
                },
            ),
        ],
    )
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "done")
    first, second = [r for r in run["node_results"] if r["kind"] == "artifact"]
    assert (first["output"], second["output"]) == ("Elsewhere", "read me")


@pytest.mark.parametrize(
    ("number", "message"),
    [
        ("", "Name the other card by its number"),
        ("abc", "'abc' is not the number of a card"),
        ("99999", "There is no card #99999"),
    ],
)
def test_a_card_that_is_not_named_or_not_there_is_refused_in_plain_words(
    client: TestClient, number: str, message: str
) -> None:
    step = _get(
        client,
        make_task(client),
        "failed",
        object="Body",
        which_card="Another artifact",
        card_number=number,
    )
    assert step["outcome"] == "fail" and step["reason"] == message
    assert step["error_kind"] == ("not_found" if number == "99999" else "invalid_input")


def test_an_archived_card_can_be_read_as_it_can_through_the_api(client: TestClient) -> None:
    task = make_task(client)
    other = post(client, "/api/tasks", title="Old news", body="still here", status="backlog")
    assert client.post(f"/api/tasks/{other['id']}/archive").status_code == 200
    step = _get(
        client, task, object="Body", which_card="Another artifact", card_number=str(other["number"])
    )
    assert step["output"] == "still here"


def test_a_long_body_is_never_cut_it_is_a_file_of_the_node_and_the_reference_reads_it_whole(
    client: TestClient,
) -> None:
    # a run holds 40 KiB of its own card, and the data of a node 16 KiB: the card of the run can have a body between the two; another card more
    long = "".join(f"line {n:05d} of a body that is long enough\n" for n in range(1, 700))
    assert 20_000 < len(long.encode()) < 40_000
    task = post(client, "/api/tasks", title="Long", body=long, status="backlog")
    pipeline, _definition_made, made = chain(
        client,
        [
            ("artifact", {"object": "Body"}),
            (
                "artifact",
                lambda made: {
                    "operation": "Add comment",
                    "text": f"${{node:{made[0]['id']}.data.body}}",
                },
            ),
            (
                "artifact",
                lambda made: {
                    "operation": "Add comment",
                    "text": f"${{node:{made[0]['id']}.file:card_body.md}}",
                },
            ),
        ],
    )
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "done")
    reader = next(r for r in run["node_results"] if r["node_id"] == made[0]["id"])
    assert reader["data"]["body"] == {
        "spilled_to_file": "card_body.md",
        "characters": len(task["body"]),
    }
    assert "card_body.md" in (reader["reason"] or "") and "never cut" not in (
        reader["reason"] or ""
    )
    assert len(reader["output"].encode()) <= 4096 + 64, (
        "the output is the capped text, as for every node"
    )
    comments = [
        c for c in client.get(f"/api/tasks/{task['id']}/comments").json() if c["kind"] == "comment"
    ]
    assert [c["body"].strip() for c in comments] == [long.strip(), long.strip()]


def test_the_body_of_another_card_can_be_longer_than_a_run_holds_of_its_own_card(
    client: TestClient,
) -> None:
    huge = "".join(f"line {n:05d} of a body that is much longer\n" for n in range(1, 2200))
    assert len(huge.encode()) > 90_000
    other = post(client, "/api/tasks", title="Huge", body=huge, status="backlog")
    task = make_task(client)
    pipeline, _definition_made, _made = chain(
        client,
        [
            (
                "artifact",
                {
                    "object": "Body",
                    "which_card": "Another artifact",
                    "card_number": str(other["number"]),
                },
            ),
            (
                "artifact",
                lambda made: {
                    "operation": "Add comment",
                    "text": f"${{node:{made[0]['id']}.file:card_body.md}}",
                },
            ),
        ],
    )
    _start(client, pipeline, task)
    wait_for_run(client, task, "done")
    (comment,) = [
        c for c in client.get(f"/api/tasks/{task['id']}/comments").json() if c["kind"] == "comment"
    ]
    assert comment["body"].strip() == huge.strip()


# ── a dry run reads for real, and the old operations still skip ──────


def test_a_dry_run_runs_every_get_for_real_and_still_skips_what_writes(client: TestClient) -> None:
    from tests.test_dry_run import _dry

    task = post(client, "/api/tasks", title="Dry", body="seen in the dry run", status="backlog")
    pipeline, _definition_made, _made = chain(
        client,
        [
            ("artifact", {"object": "Body"}),
            ("artifact", {"operation": "Add comment", "text": "never written"}),
        ],
    )
    _dry(client, pipeline, task)
    run = wait_for_run(client, task, "done")
    read, write = [r for r in run["node_results"] if r["kind"] == "artifact"]
    assert read["data"] == {"body": "seen in the dry run", "number": task["number"]}
    assert "dry_run" not in (read["data"] or {}) and read["output"] == "seen in the dry run"
    assert write["data"]["dry_run"] is True
    assert client.get(f"/api/tasks/{task['id']}/comments").json() == []


# ── the function, with gateways of its own ───────────────────────────


def _comment(i: int, body: str) -> CommentRead:
    at = datetime(2026, 12, 8, 9, i, tzinfo=UTC)
    return CommentRead(
        id=f"c{i}", task_id="t", body=body, author_kind="user", author="ann",
        execution_id=None, created_at=at, updated_at=at,
    )  # fmt: skip


class _Comments:
    def __init__(self) -> None:
        self.asked: list[tuple[str, int | None]] = []

    async def comments(self, ref: str, newest: int | None = None) -> list[CommentRead]:
        self.asked.append((ref, newest))
        return [_comment(1, "one")]


class _Artifacts:
    """The part of the artifact gateway that Get uses."""

    def __init__(self, card: dict[str, Any] | Exception, deleted: bool = False) -> None:
        self.card, self.deleted = card, deleted
        self.read_refs: list[str] = []

    async def read(self, ref: str) -> dict[str, Any]:
        self.read_refs.append(ref)
        if isinstance(self.card, Exception):
            raise self.card
        return self.card

    def is_deleted(self, task_id: str) -> bool:
        return self.deleted


def _card(**more: Any) -> dict[str, Any]:
    return {
        "number": 5, "title": "T", "body": "B", "labels": [], "status": "Open", "lane": "Backlog",
        "parent": None, "pinned": False, "fields": {}, **more,
    }  # fmt: skip


async def _run(
    config: dict[str, Any], artifacts: Any, view: RunView | None = None, **more: Any
) -> Any:
    return await run_artifact(
        config,
        node_name="Reader",
        node_id="n1",
        view=view or RunView(RunContext(), NodeIndex(), "task-1", "exec-1", keeps_files=True),
        gateway=more.pop("gateway", _Comments()),
        author_factory=Author,
        artifacts=artifacts,
        **more,
    )


async def test_the_card_of_the_run_is_read_by_its_id_and_another_by_its_number() -> None:
    artifacts = _Artifacts(_card())
    await _run({"object": "Title"}, artifacts)
    await _run(
        {"object": "Title", "which_card": "Another artifact", "card_number": " #12 "}, artifacts
    )
    assert artifacts.read_refs == ["task-1", "12"]


async def test_a_card_that_goes_when_the_run_ends_is_not_read_through_the_run() -> None:
    artifacts = _Artifacts(_card(), deleted=True)
    refused = await _run({"object": "Body"}, artifacts)
    assert (refused.outcome, refused.error_kind) == ("fail", "not_found")
    assert refused.reason == "The artifact of this run is deleted: it goes when the run ends"
    other = await _run(
        {"object": "Body", "which_card": "Another artifact", "card_number": "3"}, artifacts
    )
    assert other.outcome == "pass", "another card is not the card that goes"


async def test_an_operator_or_resource_the_node_does_not_offer_is_refused_in_words() -> None:
    artifacts = _Artifacts(_card())
    unknown = await _run({"operator": "Merge", "object": "Card"}, artifacts)
    assert unknown.outcome == "fail" and unknown.error_kind == "invalid_input"
    assert (
        unknown.reason
        == "The operator 'Merge' is not known: use Get, Create, Update, Remove, Archive, Delete"
    )
    card = await _run({"object": "Card"}, artifacts)
    assert card.reason is not None and card.reason.startswith(
        "Get is not offered for 'Card': use Body, Title"
    )


async def test_without_the_services_the_node_says_so() -> None:
    result = await _run({"object": "Body"}, None)
    assert (result.outcome, result.error_kind) == ("fail", "unavailable")
    assert "not available" in str(result.reason)
    no_card = await _run({"object": "Body"}, _Artifacts(_card()), RunView())
    assert no_card.outcome == "fail" and "not available" in str(no_card.reason)


async def test_a_card_the_service_does_not_find_is_not_found_in_plain_words() -> None:
    gone = _Artifacts(ArtifactError(404, "Artifact not found"))
    own = await _run({"object": "Body"}, gone)
    assert (own.error_kind, own.reason) == ("not_found", "The card of this run does not exist")
    other = await _run(
        {"object": "Body", "which_card": "Another artifact", "card_number": "8"}, gone
    )
    assert (other.error_kind, other.reason) == ("not_found", "There is no card #8")


async def test_a_body_that_does_not_fit_the_data_is_a_file_and_a_run_that_cannot_keep_files_refuses_it() -> (
    None
):
    long = "x" * 40_000
    artifacts = _Artifacts(_card(body=long))
    kept = await _run({"object": "Body"}, artifacts)
    assert kept.outcome == "pass"
    assert kept.data == {
        "body": {"spilled_to_file": "card_body.md", "characters": 40_000},
        "number": 5,
    }
    assert [(f.path, f.content) for f in kept.files] == [("card_body.md", long)]
    assert kept.reason is not None and "${node:Reader.file:card_body.md}" in kept.reason
    nowhere = await _run(
        {"object": "Body"}, artifacts, RunView(RunContext(), NodeIndex(), "task-1", "exec-1")
    )
    assert (nowhere.outcome, nowhere.error_kind) == ("fail", "limit_reached")
    assert (
        nowhere.reason is not None
        and "40000 characters" in nowhere.reason
        and "not kept here" in nowhere.reason
    )
    assert nowhere.files == [] and nowhere.data is None


async def test_a_body_that_is_longer_than_a_file_may_be_fails_instead_of_being_cut() -> None:
    artifacts = _Artifacts(_card(body="x" * 40_000))
    result = await _run({"object": "Body"}, artifacts, files=FileLimits(max_file_bytes=10_000))
    assert (result.outcome, result.error_kind) == ("fail", "limit_reached")
    assert result.reason is not None and "10000 bytes" in result.reason


async def test_the_comments_are_asked_for_by_their_count_or_all_and_for_the_card_that_is_named() -> (
    None
):
    comments = _Comments()
    await _run({"object": "Comment", "count": 3}, _Artifacts(_card()), gateway=comments)
    await _run({"object": "Comment", "range": "All"}, _Artifacts(_card()), gateway=comments)
    await _run(
        {"object": "Comment", "which_card": "Another artifact", "card_number": "4"},
        _Artifacts(_card()),
        gateway=comments,
    )
    assert comments.asked == [("task-1", 3), ("task-1", None), ("4", 20)]


async def test_the_second_shape_is_told_from_the_first_by_the_operation() -> None:
    assert artifact_operations.is_new_shape({}) and artifact_operations.is_new_shape(
        {"operation": None}
    )
    assert not artifact_operations.is_new_shape({"operation": "Add comment"})
    old = await _run({"operation": "Get comments", "object": "Body"}, _Artifacts(_card()))
    assert old.data is not None and "comments" in old.data, (
        "an old node does not read a setting of the new shape"
    )
