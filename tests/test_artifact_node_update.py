"""The Artifact node's second shape, the operator Update (ADR-156): the text, the title, the status, the lane, the parent, a field and the pin of the run's
own card or of another card. Each is the one change the first shape's *Update artifact* makes for the same thing, so every refusal, the one transaction and
the history of the card are the first shape's. No value is a value: an empty text, parent or field clears it; a card must have a title, a status and a lane.

Most tests run the node in a real run on a real database. The ones about what the node asks of its gateway (the change it hands over, the run it passes)
use the node's function with a gateway of their own, because no run can be made to do that on purpose."""

from __future__ import annotations

from collections.abc import Callable, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.comments.schemas import Author
from openartifact.config import Settings
from openartifact.engine.artifact_runner import DELETED, run_artifact
from openartifact.engine.context import ContextError, NodeIndex, RunContext, RunView
from openartifact.graph import artifact_operations
from openartifact.graph.effects import WRITE, effect_of, writes
from tests.helpers import (
    connect,
    graph_url,
    kind_of,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.test_artifact_node_create import _Writes, _Written
from tests.test_artifact_node_get import _get
from tests.test_integration import HEADERS, TOKEN
from tests.test_list_nodes import _check, _empty


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _update(client: TestClient, task: dict[str, Any], status: str = "done", **config: Any) -> Any:
    return _get(client, task, status, operator="Update", **config)


def _card(client: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    card: dict[str, Any] = client.get(f"/api/tasks/{task['id']}").json()
    return card


def _history(client: TestClient, task: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = client.get(f"/api/tasks/{task['id']}/activity").json()["items"]
    return [e for e in items if e["kind"] == kind]


def _field(client: TestClient, name: str = "score", kind: str = "number") -> None:
    assert (
        client.put(
            "/api/artifact-fields",
            json={"fields": [{"name": name, "label": name.title(), "kind": kind}]},
        ).status_code
        == 200
    )


# ── the text ─────────────────────────────────────────────────────────


def test_the_text_is_set_from_a_value_with_references_and_the_history_shows_the_run(
    client: TestClient,
) -> None:
    task = post(client, "/api/tasks", title="Release", body="old", status="backlog")
    step = _update(client, task, object="Body", value="New text of ${card.title}\n\nsecond line")
    assert step["outcome"] == "pass" and step["output"] == f"Updated #{task['number']} Release"
    assert set(step["data"]) == {"number", "title", "url", "lane"}
    assert _card(client, task)["body"] == "New text of Release\n\nsecond line"
    (entry,) = _history(client, task, "description")
    assert (entry["actor_kind"], entry["actor_name"]) == ("run", step["node_name"])


@pytest.mark.parametrize("empty", ["", "  \n "])
def test_an_empty_text_clears_the_text_because_no_value_is_a_value(
    client: TestClient, empty: str
) -> None:
    task = post(client, "/api/tasks", title="Release", body="something", status="backlog")
    step = _update(client, task, object="Body", value=empty)
    assert step["outcome"] == "pass", step
    assert _card(client, task)["body"] in (None, "")


def test_a_text_a_reference_cannot_give_is_refused_and_changes_nothing(client: TestClient) -> None:
    task = post(client, "/api/tasks", title="Release", body="keep me", status="backlog")
    step = _update(client, task, "failed", object="Body", value="${node.Nobody.output}")
    assert step["outcome"] == "fail" and step["error_kind"] == "invalid_input"
    assert "Nobody" in step["reason"]
    assert _card(client, task)["body"] == "keep me"


def test_a_text_that_is_too_long_is_refused_and_never_cut(client: TestClient) -> None:
    from openartifact.schemas_common import BODY_MAX_LENGTH

    task = post(client, "/api/tasks", title="Long", body="b" * 30000, status="backlog")
    step = _update(
        client, task, "failed", object="Body", value="${card.body}" * 4
    )  # 120000 characters
    assert step["outcome"] == "fail" and step["error_kind"] == "invalid_input"
    assert str(BODY_MAX_LENGTH) in step["reason"], step["reason"]
    assert _card(client, task)["body"] == "b" * 30000


def test_the_text_of_another_card_by_its_number(client: TestClient) -> None:
    task = make_task(client)
    other = post(client, "/api/tasks", title="Other", body="before", status="backlog")
    step = _update(
        client,
        task,
        object="Body",
        value="after",
        which_card="Another artifact",
        card_number=str(other["number"]),
    )
    assert step["outcome"] == "pass" and step["data"]["number"] == other["number"]
    assert _card(client, other)["body"] == "after"
    assert _card(client, task)["body"] != "after"


def test_another_card_that_is_archived_refuses_the_write_and_one_that_is_not_there_says_so(
    client: TestClient,
) -> None:
    task = make_task(client)
    old = post(client, "/api/tasks", title="Old", body="stay", status="backlog")
    assert client.post(f"/api/tasks/{old['id']}/archive").status_code == 200
    step = _update(
        client,
        task,
        "failed",
        object="Body",
        value="no",
        which_card="Another artifact",
        card_number=str(old["number"]),
    )
    assert step["outcome"] == "fail" and "archived" in step["reason"].lower()
    assert _card(client, old)["body"] == "stay"
    gone = _update(
        client,
        task,
        "failed",
        object="Body",
        value="no",
        which_card="Another artifact",
        card_number="99999",
    )
    assert gone["error_kind"] == "not_found" and gone["reason"] == "There is no card #99999"


# ── the title ────────────────────────────────────────────────────────


def test_the_title_is_set_and_the_next_node_reads_the_new_one(client: TestClient) -> None:
    task = make_task(client, "Before")
    step = _update(client, task, object="Title", value="  After ${card.number}  ")
    assert step["outcome"] == "pass" and step["data"]["title"] == f"After {task['number']}"
    assert _card(client, task)["title"] == f"After {task['number']}"
    assert [e["actor_kind"] for e in _history(client, task, "title")] == ["run"]


@pytest.mark.parametrize("value", ["", "   ", "${card.body}"])
def test_an_empty_title_is_refused_in_plain_words_and_the_title_stays(
    client: TestClient, value: str
) -> None:
    task = make_task(client, "Stays")  # a card without a body: the reference is empty
    step = _update(client, task, "failed", object="Title", value=value)
    assert step["outcome"] == "fail" and step["error_kind"] == "invalid_input"
    assert step["reason"] == "A card must have a title"
    assert _card(client, task)["title"] == "Stays"


# ── the status and the lane ──────────────────────────────────────────


def test_the_status_is_set_by_its_name(client: TestClient) -> None:
    states = client.get("/api/board/states").json()["states"]
    task = make_task(client)
    wanted = states[-1]["name"]
    step = _update(client, task, object="Status", value=wanted)
    assert step["outcome"] == "pass", step
    assert _card(client, task)["state_name"] == wanted


def test_a_status_that_does_not_exist_is_refused_and_not_made(client: TestClient) -> None:
    task = make_task(client)
    before = client.get("/api/board/states").json()["states"]
    step = _update(client, task, "failed", object="Status", value="Imaginary")
    assert step["outcome"] == "fail" and step["error_kind"] == "invalid_input"
    assert step["reason"].startswith("Unknown state 'Imaginary'. States: ")
    assert client.get("/api/board/states").json()["states"] == before
    assert _card(client, task)["state_name"] == before[0]["name"]


def test_an_empty_status_or_lane_is_refused_in_plain_words(client: TestClient) -> None:
    task = make_task(client)
    status = _update(client, task, "failed", object="Status", value=" ")
    assert status["reason"] == "Name the status"
    lane = _update(client, task, "failed", object="Lane", value="")
    assert lane["reason"] == "Name the lane"


def test_the_card_moves_to_the_top_of_the_lane_given_by_its_name(client: TestClient) -> None:
    lanes = client.get("/api/lanes").json()
    target = lanes[1]
    resident = post(client, "/api/tasks", title="Resident", status=target["id"])
    task = make_task(client)
    step = _update(client, task, object="Lane", value=target["title"])
    assert step["outcome"] == "pass" and step["data"]["lane"] == target["title"]
    assert _card(client, task)["lane_id"] == target["id"]
    in_lane = [t for t in client.get("/api/tasks").json() if t["lane_id"] == target["id"]]
    assert min(in_lane, key=lambda t: t["position"])["id"] == task["id"]
    assert resident["id"] in [t["id"] for t in in_lane]
    assert _history(client, task, "lane")


def test_a_lane_that_does_not_exist_is_refused_and_not_made(client: TestClient) -> None:
    task = make_task(client)
    before = client.get("/api/lanes").json()
    step = _update(client, task, "failed", object="Lane", value="Nowhere")
    assert step["outcome"] == "fail" and step["error_kind"] == "invalid_input"
    assert "Nowhere" in step["reason"]
    assert client.get("/api/lanes").json() == before
    assert _card(client, task)["lane_id"] == task["lane_id"]


# ── the parent ───────────────────────────────────────────────────────


def test_the_parent_is_set_by_number_and_an_empty_value_removes_it(client: TestClient) -> None:
    parent = make_task(client, "Epic")
    task = make_task(client)
    step = _update(client, task, object="Parent", value=f"#{parent['number']}")
    assert step["outcome"] == "pass", step
    assert _card(client, task)["parent_id"] == parent["id"]
    cleared = _update(client, task, object="Parent", value="")
    assert cleared["outcome"] == "pass", cleared
    assert _card(client, task)["parent_id"] is None
    assert len(_history(client, task, "parent")) == 2, "set, then taken out"


def test_the_parent_may_be_the_number_a_node_before_gave(client: TestClient) -> None:
    from tests.helpers import build_pipeline, link
    from tests.test_execution_nodes import _start

    definition = post(client, "/api/actions", name="Make and link")
    trigger, output = kind_of(client, definition, "trigger"), kind_of(client, definition, "output")
    for edge in client.get(graph_url(definition)).json()["edges"]:
        client.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    made = node(
        client,
        definition,
        "artifact",
        name="Make",
        config={
            "operator": "Create",
            "object": "Card",
            "new_card": [{"change": "title", "value": "The epic"}],
        },
    )
    link_up = node(
        client,
        definition,
        "artifact",
        name="Link",
        config={"operator": "Update", "object": "Parent", "value": "${node.Make.data.number}"},
    )
    connect(client, definition, trigger, "out", made, "in")
    connect(client, definition, made, "pass", link_up, "in")
    connect(client, definition, link_up, "pass", output, "pass")
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], definition)
    task = make_task(client)
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "done")
    steps = {r["node_name"]: r for r in run["node_results"] if r["kind"] == "artifact"}
    assert steps["Link"]["outcome"] == "pass", steps["Link"]
    epic = next(
        t for t in client.get("/api/tasks").json() if t["number"] == steps["Make"]["data"]["number"]
    )
    assert _card(client, task)["parent_id"] == epic["id"]


def test_a_card_is_not_its_own_parent_and_no_cycle_is_made(client: TestClient) -> None:
    parent = make_task(client, "Parent")
    child = post(client, "/api/tasks", title="Child", status="backlog", parent_id=parent["id"])
    itself = _update(client, child, "failed", object="Parent", value=str(child["number"]))
    assert itself["outcome"] == "fail" and itself["error_kind"] == "invalid_input"
    assert _card(client, child)["parent_id"] == parent["id"]
    cycle = _update(client, parent, "failed", object="Parent", value=str(child["number"]))
    assert cycle["outcome"] == "fail" and cycle["error_kind"] == "invalid_input"
    assert _card(client, parent)["parent_id"] is None


def test_a_parent_that_is_not_a_card_is_refused_and_changes_nothing(client: TestClient) -> None:
    parent = make_task(client, "Epic")
    task = post(client, "/api/tasks", title="Kid", status="backlog", parent_id=parent["id"])
    word = _update(client, task, "failed", object="Parent", value="epic")
    assert word["reason"] == "'epic' is not the number of a card"
    missing = _update(client, task, "failed", object="Parent", value="99999")
    assert missing["error_kind"] == "invalid_input" and "99999" in missing["reason"]
    assert _card(client, task)["parent_id"] == parent["id"]


# ── a field ──────────────────────────────────────────────────────────


def test_a_field_is_set_as_what_it_holds_and_an_empty_value_clears_it(client: TestClient) -> None:
    _field(client)
    task = make_task(client)
    step = _update(client, task, object="Artifact field", field_name="score", value="7")
    assert step["outcome"] == "pass", step
    assert _card(client, task)["fields"]["score"] == 7
    cleared = _update(client, task, object="Artifact field", field_name="score", value="")
    assert cleared["outcome"] == "pass", cleared
    assert _card(client, task)["fields"].get("score") is None


def test_the_name_of_the_field_may_come_from_a_reference(client: TestClient) -> None:
    _field(client)
    task = make_task(client, "score")
    step = _update(client, task, object="Artifact field", field_name="${card.title}", value="3")
    assert step["outcome"] == "pass", step
    assert _card(client, task)["fields"]["score"] == 3


def test_a_name_that_is_not_a_field_and_a_value_the_field_refuses_change_nothing(
    client: TestClient,
) -> None:
    _field(client)
    task = make_task(client)
    unknown = _update(client, task, "failed", object="Artifact field", field_name="mood", value="x")
    assert unknown["outcome"] == "fail" and unknown["error_kind"] == "invalid_input"
    assert unknown["reason"] == "Unknown field 'mood'. Fields: score"
    wrong = _update(client, task, "failed", object="Artifact field", field_name="score", value="x")
    assert wrong["outcome"] == "fail" and "score" in wrong["reason"]
    assert _card(client, task)["fields"].get("score") is None


# ── the pin ──────────────────────────────────────────────────────────


def test_the_card_is_pinned_and_unpinned(client: TestClient) -> None:
    task = make_task(client)
    pinned = _update(client, task, object="Pin")
    assert pinned["outcome"] == "pass" and _card(client, task)["pinned"] is True
    unpinned = _update(client, task, object="Pin", pinned=False)
    assert unpinned["outcome"] == "pass" and _card(client, task)["pinned"] is False


# ── what the node hands to its gateway ───────────────────────────────


async def _run(config: dict[str, Any], artifacts: Any, deleted: bool = False) -> Any:
    return await run_artifact(
        {"operator": "Update", **config},
        node_name="Writer",
        node_id="n1",
        view=RunView(RunContext(), NodeIndex(), "task-1", "exec-1", keeps_files=True),
        gateway=_Written(),  # type: ignore[arg-type]
        author_factory=Author,
        artifacts=artifacts,
    )


@pytest.mark.parametrize(
    ("config", "change"),
    [
        ({"object": "Body", "value": " text\n"}, {"change": "body", "value": " text\n"}),
        ({"object": "Body", "value": ""}, {"change": "body", "value": ""}),
        ({"object": "Title", "value": " T "}, {"change": "title", "value": "T"}),
        ({"object": "Status", "value": " Done "}, {"change": "state", "value": "Done"}),
        ({"object": "Lane", "value": " Ready "}, {"change": "lane", "value": "Ready"}),
        ({"object": "Parent", "value": " #42 "}, {"change": "parent", "value": "42"}),
        ({"object": "Parent", "value": " "}, {"change": "no_parent"}),
        (
            {"object": "Artifact field", "field_name": " score ", "value": "7"},
            {"change": "field", "field": "score", "value": "7"},
        ),
        (
            {"object": "Artifact field", "field_name": "score", "value": ""},
            {"change": "field", "field": "score", "value": ""},
        ),
        ({"object": "Pin"}, {"change": "pin"}),
        ({"object": "Pin", "pinned": True}, {"change": "pin"}),
        ({"object": "Pin", "pinned": False}, {"change": "unpin"}),
    ],
)
async def test_each_update_is_one_change_of_the_first_shapes_list_for_the_run_that_works_on_the_card(
    config: dict[str, Any], change: dict[str, str]
) -> None:
    writes_to = _Writes()
    result = await _run(config, writes_to)
    assert result.outcome == "pass", result.reason
    ((ref, changes, author, run),) = writes_to.updates
    assert (ref, run) == ("task-1", "exec-1") and changes == [change]
    assert (author.kind, author.name) == ("run", "Writer")


async def test_another_card_by_its_number_is_the_one_that_is_changed() -> None:
    writes_to = _Writes()
    config = {
        "object": "Title",
        "value": "T",
        "which_card": "Another artifact",
        "card_number": " #42 ",
    }
    await _run(config, writes_to)
    assert [u[0] for u in writes_to.updates] == ["42"]


async def test_a_card_that_goes_when_the_run_ends_is_not_changed_but_another_card_is() -> None:
    writes_to = _Writes(deleted=True)
    result = await _run({"object": "Title", "value": "T"}, writes_to)
    assert (result.outcome, result.reason, result.error_kind) == ("fail", DELETED, "not_found")
    assert writes_to.updates == []
    other = await _run(
        {"object": "Title", "value": "T", "which_card": "Another artifact", "card_number": "5"},
        writes_to,
    )
    assert other.outcome == "pass" and len(writes_to.updates) == 1


async def test_the_services_that_are_not_there_are_said_in_words() -> None:
    result = await _run({"object": "Title", "value": "T"}, None)
    assert (result.outcome, result.reason) == ("fail", "Artifacts are not available here")


# ── the dry run ──────────────────────────────────────────────────────


def test_a_dry_run_skips_every_update_and_says_what_it_would_have_done(api: TestClient) -> None:
    from tests.script_support import chain
    from tests.test_dry_run import _dry

    _field(api)
    task = post(api, "/api/tasks", title="Dry", body="keep", status="backlog")
    nodes: list[tuple[str, dict[str, Any] | Callable[[list[dict[str, Any]]], dict[str, Any]]]] = [
        ("artifact", {"operator": "Update", "object": "Body", "value": "never written"}),
        ("artifact", {"operator": "Update", "object": "Title", "value": "Never renamed"}),
        ("artifact", {"operator": "Update", "object": "Parent", "value": ""}),
        ("artifact", {"operator": "Update", "object": "Pin", "pinned": False}),
    ]
    pipeline, _definition_made, _made = chain(api, nodes)
    _dry(api, pipeline, task)
    run = wait_for_run(api, task, "done")
    steps = [r for r in run["node_results"] if r["kind"] == "artifact"]
    assert len(steps) == len(nodes) and all(s["data"]["dry_run"] is True for s in steps)
    assert [s["data"]["would_have"] for s in steps] == [
        "changed the artifact of this run: set text never written",
        "changed the artifact of this run: set title Never renamed",
        "changed the artifact of this run: remove parent",
        "changed the artifact of this run: unpin",
    ]
    card = _card(api, task)
    assert (card["title"], card["body"]) == ("Dry", "keep")


@pytest.mark.parametrize(
    ("config", "said"),
    [
        (
            {"object": "Body", "value": "Hello ${card.title}"},
            "changed the artifact of this run: set text Hello T",
        ),
        ({"object": "Body", "value": ""}, "cleared the text of the artifact of this run"),
        (
            {"object": "Title", "value": "New ${card.title}"},
            "changed the artifact of this run: set title New T",
        ),
        (
            {"object": "Status", "value": "Done"},
            "changed the artifact of this run: set state Done",
        ),
        (
            {"object": "Lane", "value": "Ready"},
            "changed the artifact of this run: move to lane Ready",
        ),
        (
            {"object": "Parent", "value": "42"},
            "changed the artifact of this run: set parent 42",
        ),
        (
            {"object": "Parent", "value": ""},
            "changed the artifact of this run: remove parent",
        ),
        (
            {"object": "Artifact field", "field_name": "score", "value": "7"},
            "changed the artifact of this run: set field score = 7",
        ),
        (
            {"object": "Artifact field", "field_name": "score", "value": ""},
            "cleared the field score of the artifact of this run",
        ),
        ({"object": "Pin"}, "changed the artifact of this run: pin"),
        (
            {"object": "Title", "value": "T", "which_card": "Another artifact", "card_number": "5"},
            "changed artifact #5: set title T",
        ),
    ],
)
def test_what_the_dry_run_says_is_what_the_run_would_have_done(
    config: dict[str, Any], said: str
) -> None:
    from openartifact.engine import dry_run

    view = RunView(RunContext({"card": {"title": "T"}}), NodeIndex(), "task-1", "exec-1")
    found = dry_run.would_have(
        {"kind": "artifact", "name": "N", "config": {"operator": "Update", **config}}, view
    )
    assert found == said


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"object": "Title", "value": " "}, "A card must have a title"),
        ({"object": "Status", "value": ""}, "Name the status"),
        ({"object": "Lane", "value": ""}, "Name the lane"),
        ({"object": "Parent", "value": "epic"}, "'epic' is not the number of a card"),
        ({"object": "Artifact field", "value": "1"}, "Name the artifact field to update"),
        ({"object": "Body", "value": "${node.Nobody.output}"}, "Nobody"),
        (
            {"object": "Body", "value": "x", "which_card": "Another artifact"},
            "Name the other card by its number",
        ),
    ],
)
def test_the_dry_run_refuses_what_the_run_would_refuse(
    config: dict[str, Any], message: str
) -> None:
    from openartifact.engine import dry_run

    with pytest.raises(ContextError, match=message):
        dry_run.would_have(
            {"kind": "artifact", "name": "N", "config": {"operator": "Update", **config}},
            RunView(RunContext(), NodeIndex(), "task-1", "exec-1"),
        )


# ── what is offered, what the check says, what the effect is ─────────


def test_update_is_offered_for_seven_resources_and_works_on_a_card_of_the_runs_choice() -> None:
    assert artifact_operations.OFFERED["Update"] == (
        "Body",
        "Title",
        "Status",
        "Lane",
        "Parent",
        "Artifact field",
        "Pin",
    )
    assert list(artifact_operations.OFFERED) == [
        "Get",
        "Create",
        "Update",
        "Remove",
        "Archive",
        "Delete",
        "Start",
        "Wake",
    ]
    assert "Update" in artifact_operations.CARD_CHOICE


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"operator": "Update", "object": "Body"}, None),
        ({"operator": "Update", "object": "Body", "value": ""}, None),
        ({"operator": "Update", "object": "Title"}, "A card must have a title"),
        ({"operator": "Update", "object": "Title", "value": "T"}, None),
        ({"operator": "Update", "object": "Title", "value": "${node.A.output}"}, None),
        ({"operator": "Update", "object": "Status", "value": " "}, "Name the status"),
        ({"operator": "Update", "object": "Status", "value": "Done"}, None),
        ({"operator": "Update", "object": "Lane"}, "Name the lane"),
        ({"operator": "Update", "object": "Lane", "value": "Ready"}, None),
        ({"operator": "Update", "object": "Parent"}, None),
        ({"operator": "Update", "object": "Parent", "value": "#4"}, None),
        ({"operator": "Update", "object": "Parent", "value": "${node.A.data.number}"}, None),
        (
            {"operator": "Update", "object": "Parent", "value": "four"},
            "'four' is not the number of a card",
        ),
        (
            {"operator": "Update", "object": "Artifact field", "value": "1"},
            "Name the artifact field to update",
        ),
        ({"operator": "Update", "object": "Artifact field", "field_name": "score"}, None),
        ({"operator": "Update", "object": "Pin"}, None),
        (
            {"operator": "Update", "object": "Comment"},
            "Update is not offered for 'Comment': use Body, Title, Status, Lane, Parent, Artifact field, Pin",
        ),
        (
            {"operator": "Update", "object": "Label"},
            "Update is not offered for 'Label': use Body, Title, Status, Lane, Parent, Artifact field, Pin",
        ),
        (
            {"operator": "Update", "object": "Body", "which_card": "Another artifact"},
            "Name the other card by its number",
        ),
        (
            {
                "operator": "Update",
                "object": "Body",
                "which_card": "Another artifact",
                "card_number": "x",
            },
            "'x' is not the number of a card",
        ),
        ({"operator": "Merge", "object": "Card"}, "The operator 'Merge' is not known"),
    ],
)
def test_what_the_settings_alone_say_is_wrong_is_said_before_the_run(
    config: dict[str, Any], message: str | None
) -> None:
    found = artifact_operations.problem(config)
    if message is None:
        assert found is None
    else:
        assert found is not None and found.startswith(message), found


def test_the_check_before_publication_says_what_the_run_would_say(client: TestClient) -> None:
    action, trigger, output = _empty(client, "Writer")
    writer = node(
        client,
        action,
        "artifact",
        name="Writer",
        config={"operator": "Update", "object": "Title"},
    )
    connect(client, action, trigger, "out", writer, "in")
    connect(client, action, writer, "pass", output, "pass")
    found = _check(client, action)
    assert [(f["level"], f["code"], f["message"]) for f in found] == [
        ("error", "artifact_invalid", "A card must have a title")
    ]
    client.patch(
        f"{graph_url(action)}/nodes/{writer['id']}",
        json={"config": {"value": "Renamed"}},
    ).raise_for_status()
    assert _check(client, action) == []


def test_every_update_is_a_write_the_dry_run_skips() -> None:
    for resource in artifact_operations.OFFERED["Update"]:
        config = {"operator": "Update", "object": resource}
        assert effect_of("artifact", config) == WRITE, resource
        assert writes("artifact", config), resource


# ── the action a guard runs ──────────────────────────────────────────


def test_the_own_action_of_a_guard_updates_the_card_as_the_other_write_operators_do(
    api: TestClient,
) -> None:
    from tests.test_guards import _guard_on, _looping_pipeline

    definition = post(api, "/api/actions", name="Retitling judge", purpose="guard")
    trigger, out = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    api.patch(f"{graph_url(definition)}/nodes/{out['id']}", json={"fail_enabled": True})
    rename = node(
        api,
        definition,
        "artifact",
        name="Rename",
        config={"operator": "Update", "object": "Title", "value": "Seen by a guard"},
    )
    check = node(api, definition, "code", name="Check", config={"language": "sh", "code": "exit 1"})
    connect(api, definition, trigger, "out", rename, "in")
    connect(api, definition, rename, "pass", check, "in")
    connect(api, definition, check, "pass", out, "pass")
    connect(api, definition, check, "fail", out, "fail")
    pipeline, stage = _looping_pipeline(api)
    _guard_on(
        api,
        pipeline,
        "stage",
        stage["id"],
        consequence="run_action",
        fallback="pause",
        action_id=definition["id"],
        escalation=[{"from_firing": 1, "every_runs": 5}],
    )
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(api, task, "stopped", timeout=20)
    assert _card(api, task)["title"] == "Seen by a guard"
