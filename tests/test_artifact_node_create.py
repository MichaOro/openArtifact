"""The Artifact node's second shape, the operators Create and Remove (ADR-155): Create writes a comment, a question, a yes or no question, puts a label on
the run's own card or makes a new card; Remove takes a label off a card. Everything is checked first and a value that does not fit changes nothing; the
questions end the run at the node and the answer goes on after it, as the first shape's *Ask the user* and *Ask yes or no* do.

Most tests run the node in a real run on a real database. The ones about what the node asks of its gateways (the run it passes, the key of a new card, a
card that goes when the run ends) use the node's function with a gateway of their own, because no run can be made to do that on purpose."""

from __future__ import annotations

from collections.abc import Callable, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.comments.schemas import Author
from openartifact.config import Settings
from openartifact.engine.artifact_runner import DELETED, run_artifact
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.graph import artifact_operations
from openartifact.graph.effects import WRITE, effect_of, writes
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.test_artifact_node_get import _Comments, _get
from tests.test_execution_nodes import _definition
from tests.test_integration import HEADERS, TOKEN
from tests.test_list_nodes import _check, _empty


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _labels(client: TestClient, *names: str) -> None:
    for name in names:
        assert client.post("/api/board/labels", json={"name": name}).status_code == 201


def _names_of_labels(client: TestClient, task: dict[str, Any]) -> list[str]:
    card = client.get(f"/api/tasks/{task['id']}").json()
    return sorted(label["name"] for label in card["labels"])


def _comments(client: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = client.get(f"/api/tasks/{task['id']}/comments").json()
    return found


def _count_cards(client: TestClient) -> int:
    return len(client.get("/api/tasks").json())


def _create(client: TestClient, task: dict[str, Any], status: str = "done", **config: Any) -> Any:
    return _get(client, task, status, operator="Create", **config)


def _remove(client: TestClient, task: dict[str, Any], status: str = "done", **config: Any) -> Any:
    return _get(client, task, status, operator="Remove", **config)


# ── Create: a comment ────────────────────────────────────────────────


def test_a_comment_is_written_on_the_card_of_the_run_by_the_run(client: TestClient) -> None:
    task = make_task(client, "Release")
    step = _create(client, task, object="Comment", value="Seen on ${card.title}")
    assert step["outcome"] == "pass" and step["output"] == "Comment added as Artifact"
    (comment,) = _comments(client, task)
    assert comment["body"] == "Seen on Release"
    assert (comment["kind"], comment["author_kind"]) == ("comment", "run")
    assert step["data"] == {"id": comment["id"]}


def test_writing_as_a_comment_is_what_the_node_does_when_nothing_else_is_chosen(
    client: TestClient,
) -> None:
    task = make_task(client)
    step = _create(client, task, object="Comment", value="Plain", write_as="Comment")
    assert step["outcome"] == "pass" and [c["body"] for c in _comments(client, task)] == ["Plain"]


@pytest.mark.parametrize(
    ("write_as", "word"),
    [("Comment", "comment"), ("Question", "question"), ("Yes or no", "question")],
)
def test_an_empty_text_is_refused_in_plain_words_and_nothing_is_written(
    client: TestClient, write_as: str, word: str
) -> None:
    task = make_task(client)
    step = _create(client, task, "failed", object="Comment", write_as=write_as, value="   \n  ")
    assert step["outcome"] == "fail" and step["error_kind"] == "invalid_input"
    assert step["reason"] == f"The {word} is empty"
    assert _comments(client, task) == []


def test_a_text_that_a_reference_cannot_give_is_refused_and_writes_nothing(
    client: TestClient,
) -> None:
    task = make_task(client)
    step = _create(client, task, "failed", object="Comment", value="Hello ${node.Nobody.output}")
    assert step["outcome"] == "fail" and step["error_kind"] == "invalid_input"
    assert "Nobody" in step["reason"]
    assert _comments(client, task) == []


def test_a_comment_is_always_on_the_card_of_the_run_even_with_another_card_left_in_the_settings(
    client: TestClient,
) -> None:
    task, other = make_task(client), make_task(client, "Other")
    step = _create(
        client,
        task,
        object="Comment",
        value="Mine",
        which_card="Another artifact",
        card_number=str(other["number"]),
    )
    assert step["outcome"] == "pass"
    assert [c["body"] for c in _comments(client, task)] == ["Mine"]
    assert _comments(client, other) == []


# ── Create: a label ──────────────────────────────────────────────────


def test_a_label_is_put_on_the_card_and_the_others_stay(client: TestClient) -> None:
    _labels(client, "urgent", "ui")
    task = post(client, "/api/tasks", title="ui", status="backlog", labels=["urgent"])
    step = _create(client, task, object="Label", value="ui")
    assert step["outcome"] == "pass", step
    assert _names_of_labels(client, task) == ["ui", "urgent"]
    assert step["data"]["number"] == task["number"] and step["data"]["title"] == "ui"
    assert step["output"] == f"Updated #{task['number']} ui"
    again = _create(client, task, object="Label", value="UI")
    assert again["outcome"] == "pass", (
        "a label the card has is no error, a name is found as typed or not"
    )
    assert _names_of_labels(client, task) == ["ui", "urgent"]


def test_a_label_that_does_not_exist_is_refused_and_not_made(client: TestClient) -> None:
    _labels(client, "urgent")
    task = make_task(client)
    step = _create(client, task, "failed", object="Label", value="ghost")
    assert step["outcome"] == "fail" and step["error_kind"] == "invalid_input"
    assert step["reason"] == "Unknown label 'ghost'. Labels: urgent"
    assert [label["name"] for label in client.get("/api/board/labels").json()["labels"]] == [
        "urgent"
    ], "a label is never made by naming it"
    assert _names_of_labels(client, task) == []


def test_the_name_of_a_label_may_come_from_a_reference(client: TestClient) -> None:
    _labels(client, "bug")
    task = make_task(client, "bug")
    step = _create(client, task, object="Label", value="${card.title}")
    assert step["outcome"] == "pass" and _names_of_labels(client, task) == ["bug"]


@pytest.mark.parametrize(
    ("value", "message"),
    [("", "Name the label"), ("  ", "Name the label"), ("a\nb", "A label name is one line")],
)
def test_a_label_without_a_name_or_with_two_lines_is_refused(
    client: TestClient, value: str, message: str
) -> None:
    _labels(client, "a")
    task = make_task(client)
    step = _create(client, task, "failed", object="Label", value=value)
    assert step["outcome"] == "fail" and step["reason"] == message
    assert _names_of_labels(client, task) == []


def test_a_label_goes_on_this_card_only(client: TestClient) -> None:
    _labels(client, "a")
    task, other = make_task(client), make_task(client, "Other")
    step = _create(
        client,
        task,
        object="Label",
        value="a",
        which_card="Another artifact",
        card_number=str(other["number"]),
    )
    assert step["outcome"] == "pass"
    assert _names_of_labels(client, task) == ["a"] and _names_of_labels(client, other) == []


# ── Remove: a label ──────────────────────────────────────────────────


def test_a_label_is_taken_off_and_one_the_card_does_not_carry_is_no_error(
    client: TestClient,
) -> None:
    _labels(client, "a", "b")
    task = post(client, "/api/tasks", title="Item", status="backlog", labels=["a"])
    step = _remove(client, task, object="Label", value="a")
    assert step["outcome"] == "pass", step
    assert _names_of_labels(client, task) == []
    assert step["data"]["number"] == task["number"]
    nothing = _remove(client, task, object="Label", value="b")
    assert nothing["outcome"] == "pass", "a defined label the card does not carry is not an error"
    assert _names_of_labels(client, task) == []


def test_removing_a_label_that_does_not_exist_is_refused_and_changes_nothing(
    client: TestClient,
) -> None:
    _labels(client, "a")
    task = post(client, "/api/tasks", title="Item", status="backlog", labels=["a"])
    step = _remove(client, task, "failed", object="Label", value="ghost")
    assert step["reason"] == "Unknown label 'ghost'. Labels: a"
    assert _names_of_labels(client, task) == ["a"]


def test_a_label_is_taken_off_another_card_by_its_number(client: TestClient) -> None:
    _labels(client, "a")
    task = make_task(client)
    other = post(client, "/api/tasks", title="Other", status="backlog", labels=["a"])
    step = _remove(
        client,
        task,
        object="Label",
        value="a",
        which_card="Another artifact",
        card_number=str(other["number"]),
    )
    assert step["outcome"] == "pass" and step["data"]["number"] == other["number"]
    assert _names_of_labels(client, other) == []


def test_another_card_that_is_archived_refuses_the_write_and_one_that_is_not_there_says_so(
    client: TestClient,
) -> None:
    _labels(client, "a")
    task = make_task(client)
    old = post(client, "/api/tasks", title="Old", status="backlog", labels=["a"])
    assert client.post(f"/api/tasks/{old['id']}/archive").status_code == 200
    step = _remove(
        client,
        task,
        "failed",
        object="Label",
        value="a",
        which_card="Another artifact",
        card_number=str(old["number"]),
    )
    assert step["outcome"] == "fail" and "archived" in step["reason"].lower()
    assert _names_of_labels(client, old) == ["a"]
    gone = _remove(
        client,
        task,
        "failed",
        object="Label",
        value="a",
        which_card="Another artifact",
        card_number="99999",
    )
    assert gone["outcome"] == "fail" and gone["error_kind"] == "not_found"
    assert gone["reason"] == "There is no card #99999"


# ── Create: a card ───────────────────────────────────────────────────


def test_a_new_card_gets_what_the_list_gives_and_the_next_node_can_use_its_number(
    client: TestClient,
) -> None:
    _labels(client, "todo")
    states = client.get("/api/board/states").json()["states"]
    parent = make_task(client, "Epic")
    task = make_task(client, "Source")
    step = _create(
        client,
        task,
        object="Card",
        new_card=[
            {"change": "title", "value": "Follow-up for #${card.number}"},
            {"change": "body", "value": "Do it\n\nwell"},
            {"change": "parent", "value": str(parent["number"])},
            {"change": "add_label", "value": "todo"},
            {"change": "state", "value": states[-1]["name"]},
            {"change": "pin"},
        ],
    )
    assert step["outcome"] == "pass", step
    number = step["data"]["number"]
    assert step["output"] == f"Created #{number} Follow-up for #{task['number']}"
    assert step["data"]["url"].endswith(f"/?artifact={number}") and step["data"]["visit"] == 1
    card = client.get(f"/api/tasks/{number}").json()
    assert card["title"] == f"Follow-up for #{task['number']}" and card["body"] == "Do it\n\nwell"
    assert card["parent_id"] == parent["id"] and card["pinned"] is True
    assert [label["name"] for label in card["labels"]] == ["todo"]
    assert card["state_name"] == states[-1]["name"]
    assert step["data"]["lane"] == card["lane_name"]


def test_a_new_card_that_does_not_fit_is_not_made_at_all(client: TestClient) -> None:
    _labels(client, "todo")
    task = make_task(client)
    before = _count_cards(client)
    step = _create(
        client,
        task,
        "failed",
        object="Card",
        new_card=[
            {"change": "title", "value": "Never made"},
            {"change": "add_label", "value": "todo"},
            {"change": "lane", "value": "No such lane"},
        ],
    )
    assert step["outcome"] == "fail" and step["error_kind"] == "invalid_input"
    assert "No such lane" in step["reason"]
    assert _count_cards(client) == before, "all or nothing: not even the title was kept"
    unknown_label = _create(
        client,
        task,
        "failed",
        object="Card",
        new_card=[{"change": "title", "value": "T"}, {"change": "add_label", "value": "ghost"}],
    )
    assert unknown_label["reason"] == "Unknown label 'ghost'. Labels: todo"
    assert _count_cards(client) == before


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ([], "There is no change in the list"),
        ([{"change": "body", "value": "no title"}], "A new card needs 'Set title' in the list"),
        (
            [{"change": "title", "value": "T"}, {"change": "archive"}],
            "Change 2: 'Archive' cannot be used when a card is created",
        ),
        (
            [{"change": "title", "value": "T"}, {"change": "remove_label", "value": "x"}],
            "Change 2: 'Remove label' cannot be used when a card is created",
        ),
        ([{"change": "title", "value": "  "}], "Change 1: 'Set title' needs a value"),
    ],
)
def test_a_list_that_cannot_make_a_card_is_refused_in_the_words_of_the_first_shape(
    client: TestClient, changes: list[dict[str, str]], message: str
) -> None:
    task = make_task(client)
    before = _count_cards(client)
    step = _create(client, task, "failed", object="Card", new_card=changes)
    assert step["outcome"] == "fail" and step["error_kind"] == "invalid_input"
    assert step["reason"] == message
    assert _count_cards(client) == before


def test_a_new_card_is_made_on_no_other_card_and_the_target_left_in_the_settings_is_not_read(
    client: TestClient,
) -> None:
    task = make_task(client)
    step = _create(
        client,
        task,
        object="Card",
        new_card=[{"change": "title", "value": "Fresh"}],
        which_card="Another artifact",
        card_number="not a number",
    )
    assert step["outcome"] == "pass" and step["data"]["title"] == "Fresh"


# ── what the node asks of its gateways ───────────────────────────────


class _Written(_Comments):
    def __init__(self) -> None:
        super().__init__()
        self.added: list[tuple[str, str, Any]] = []

    async def add(self, ref: str, body: str, author: Any, **more: Any) -> Any:
        self.added.append((ref, body, author))

        class Made:
            id = "c1"

        return Made()


class _Writes:
    def __init__(self, deleted: bool = False) -> None:
        self.deleted = deleted
        self.updates: list[tuple[str, list[dict[str, str]], Any, str | None]] = []
        self.creates: list[tuple[list[dict[str, str]], str | None]] = []

    async def update(
        self, ref: str, changes: list[dict[str, str]], author: Any, run: str | None
    ) -> dict[str, Any]:
        self.updates.append((ref, changes, author, run))
        return {"number": 7, "title": "T", "url": "/?artifact=7", "lane": "Backlog"}

    async def create(
        self, changes: list[dict[str, str]], author: Any, key: str | None
    ) -> dict[str, Any]:
        self.creates.append((changes, key))
        return {"number": 8, "title": "N", "url": "/?artifact=8", "lane": "Backlog"}

    def is_deleted(self, task_id: str) -> bool:
        return self.deleted


async def _run(
    config: dict[str, Any],
    artifacts: Any,
    gateway: Any = None,
    context: RunContext | None = None,
    execution: str | None = "exec-1",
) -> Any:
    return await run_artifact(
        {"operator": "Create", **config},
        node_name="Writer",
        node_id="n1",
        view=RunView(context or RunContext(), NodeIndex(), "task-1", execution, keeps_files=True),
        gateway=gateway if gateway is not None else _Written(),  # type: ignore[arg-type]
        author_factory=Author,
        artifacts=artifacts,
    )


async def test_a_label_is_put_on_with_one_change_for_the_run_that_works_on_the_card() -> None:
    writes_to = _Writes()
    result = await _run({"object": "Label", "value": " bug "}, writes_to)
    assert result.outcome == "pass"
    ((ref, changes, author, run),) = writes_to.updates
    assert (ref, run) == ("task-1", "exec-1")
    assert changes == [{"change": "add_label", "value": "bug"}]
    assert (author.kind, author.name) == ("run", "Writer")


async def test_a_label_is_taken_off_with_one_change_and_another_card_by_its_number() -> None:
    writes_to = _Writes()
    config = {"operator": "Remove", "object": "Label", "value": "bug"}
    await _run(config, writes_to)
    other = {**config, "which_card": "Another artifact", "card_number": " #42 "}
    await _run(other, writes_to)
    assert [(u[0], u[1]) for u in writes_to.updates] == [
        ("task-1", [{"change": "remove_label", "value": "bug"}]),
        ("42", [{"change": "remove_label", "value": "bug"}]),
    ]


async def test_a_card_that_goes_when_the_run_ends_takes_no_comment_and_no_label_but_the_run_may_still_make_a_card() -> (
    None
):
    writes_to, gateway = _Writes(deleted=True), _Written()
    for config in (
        {"object": "Comment", "value": "x"},
        {"object": "Label", "value": "x"},
        {"operator": "Remove", "object": "Label", "value": "x"},
    ):
        result = await _run(config, writes_to, gateway)
        assert (result.outcome, result.reason, result.error_kind) == (
            "fail",
            DELETED,
            "not_found",
        )
    assert gateway.added == [] and writes_to.updates == []
    made = await _run(
        {"object": "Card", "new_card": [{"change": "title", "value": "T"}]}, writes_to, gateway
    )
    assert made.outcome == "pass" and len(writes_to.creates) == 1
    other = await _run(
        {
            "operator": "Remove",
            "object": "Label",
            "value": "x",
            "which_card": "Another artifact",
            "card_number": "5",
        },
        writes_to,
        gateway,
    )
    assert other.outcome == "pass", "another card is not the one that goes"


async def test_a_retry_in_the_same_run_makes_no_second_card_and_a_later_visit_a_new_one() -> None:
    writes_to = _Writes()
    config = {"object": "Card", "new_card": [{"change": "title", "value": "T"}]}
    first = await _run(config, writes_to)
    await _run(config, writes_to)  # a retry: the node has no result in the context yet
    later = await _run(
        config, writes_to, context=RunContext({"nodes": {"n1": {"data": first.data}}})
    )
    assert [key for _, key in writes_to.creates] == [
        "run:exec-1:n1:1",
        "run:exec-1:n1:1",
        "run:exec-1:n1:2",
    ]
    assert later.data["visit"] == 2
    no_run = _Writes()
    await _run(config, no_run, execution=None)
    assert no_run.creates[0][1] is None


async def test_the_services_that_are_not_there_are_said_in_words() -> None:
    result = await _run({"object": "Comment", "value": "x"}, None)
    assert (result.outcome, result.reason) == ("fail", "Artifacts are not available here")


async def test_a_question_is_handed_to_the_engine_as_the_first_shape_does() -> None:
    writes_to, gateway = _Writes(), _Written()
    free = await _run(
        {"object": "Comment", "write_as": "Question", "value": "Which?"}, writes_to, gateway
    )
    assert (
        free.outcome == "pass" and free.output == "Question asked as Writer: waiting for the answer"
    )
    assert free.data == {"approval_text": "Which?", "free_text": True}
    yes_no = await _run(
        {"object": "Comment", "write_as": "Yes or no", "value": "Ship?"}, writes_to, gateway
    )
    assert yes_no.data == {"approval_text": "Ship?"}
    old = await run_artifact(
        {"operation": "Ask the user", "text": "Which?"},
        node_name="Writer",
        view=RunView(RunContext(), NodeIndex(), "task-1", "exec-1"),
        gateway=gateway,  # type: ignore[arg-type]
        author_factory=Author,
    )
    assert (old.output, old.data) == (free.output, free.data), "the same words, the same data"
    assert gateway.added == [], "the engine writes a question, not the node"


async def test_a_text_longer_than_a_comment_may_be_is_refused() -> None:
    from openartifact.comments.schemas import BODY_MAX_LENGTH

    gateway = _Written()
    result = await _run(
        {"object": "Comment", "value": "x" * (BODY_MAX_LENGTH + 1)}, _Writes(), gateway
    )
    # the sentence names the setting that holds the length of a content text (ADR-178 addendum 3)
    assert result.reason == (
        f"The comment is too long: at most {BODY_MAX_LENGTH} characters "
        "(the content length, Settings > Personal > Execution, Content length)"
    )
    assert gateway.added == []


# ── a question ends the run at the node and the answer goes on after it ──


def _ask_pipeline(api: TestClient, write_as: str) -> dict[str, Any]:
    """Two stages. The first action: trigger -> Ask (Create, Comment, written as a question) -> Then (writes what the answer was) -> Output; the second
    stage writes a comment too (the chain goes on after the action that asked)."""
    definition = post(api, "/api/actions", name=f"Ask {write_as}")
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    ask = node(
        api,
        definition,
        "artifact",
        name="Ask",
        config={
            "operator": "Create",
            "object": "Comment",
            "write_as": write_as,
            "value": "Which way for ${card.title}?",
        },
    )
    then = node(
        api,
        definition,
        "artifact",
        name="Then",
        config={
            "operator": "Create",
            "object": "Comment",
            "value": "Then ran. Answer: ${node.Ask.output} / ${node.Ask.data.text}",
        },
    )
    connect(api, definition, trigger, "out", ask, "in")
    connect(api, definition, ask, "pass", then, "in")
    connect(api, definition, then, "pass", output, "pass")
    pipeline = build_pipeline(api, stages=2, name=f"Ask {write_as} pipeline")
    link(api, pipeline, pipeline["stages"][0][1], definition)
    link(
        api,
        pipeline,
        pipeline["stages"][1][1],
        _definition(api, "artifact", operation="Add comment", text="Second stage ran"),
    )
    return pipeline


def _steps(api: TestClient, task: dict[str, Any], execution_id: str) -> list[dict[str, Any]]:
    detail = api.get(f"/api/tasks/{task['id']}/executions/{execution_id}").json()
    steps: list[dict[str, Any]] = detail["steps"]
    return steps


@pytest.mark.parametrize("write_as", ["Question", "Yes or no"])
def test_the_run_ends_at_the_question_and_the_answer_goes_on_after_the_node(
    api: TestClient, write_as: str
) -> None:
    task = make_task(api, "Release")
    pipeline = _ask_pipeline(api, write_as)
    assert (
        api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]}).status_code
        == 201
    )
    run = wait_for_run(api, task, "done")
    first = run["execution_id"]
    names = [s["node_name"] for s in _steps(api, task, first)]
    assert names == ["Trigger", "Ask"], "no Then and no second stage: the run ends here"
    assert "Waiting for the answer" in (run["note"] or "")
    (question,) = [c for c in _comments(api, task) if c["kind"] == "question"]
    assert question["body"] == "Which way for Release?" and question["answered"] is False
    assert question["approval"] is (write_as == "Yes or no")
    assert question["continues"] is (write_as == "Question") and question["author_kind"] == "run"
    body = (
        {"decision": "approve", "text": "the second way"}
        if write_as == "Yes or no"
        else {"text": "the second way"}
    )
    answered = api.post(f"/api/tasks/{task['id']}/questions/{question['id']}/answer", json=body)
    assert answered.status_code == 201, answered.text
    second = wait_for_run(api, task, "done", lambda r: r["execution_id"] != first)
    steps = _steps(api, task, second["execution_id"])
    assert [s["node_name"] for s in steps][:2] == ["Ask", "Then"]
    ask = steps[0]
    assert ask["outcome"] == "pass" and ask["data"]["text"] == "the second way"
    assert ask["output"] == ("true" if write_as == "Yes or no" else "the second way")
    bodies = [c["body"] for c in _comments(api, task) if c["kind"] == "comment"]
    assert any(b.startswith("Then ran. Answer: ") and "the second way" in b for b in bodies)
    assert "Second stage ran" in bodies, "the chain went on after the action that asked"


def test_a_question_in_a_loop_is_an_error_before_publication_and_a_comment_is_not(
    api: TestClient,
) -> None:
    from tests.test_for_each import _messages, _wired

    wired = _wired(api, "Create question")
    action = wired["action"]
    asking = node(
        api,
        action,
        "artifact",
        name="Ask",
        config={
            "operator": "Create",
            "object": "Comment",
            "write_as": "Yes or no",
            "value": "Sure?",
        },
    )
    api.delete(
        f"{graph_url(action)}/edges/"
        + next(
            e["id"]
            for e in api.get(graph_url(action)).json()["edges"]
            if e["source_id"] == wired["step"]["id"]
        )
    )
    connect(api, action, wired["step"], "pass", asking, "in")
    connect(api, action, asking, "pass", wired["each"], "next")
    assert _messages(api, action, "loop_question") == [
        "'Ask' asks a question in the branch of 'Each': a question cannot be asked inside a loop "
        "(the answer starts a new run, which does not have the loop)"
    ]
    api.patch(
        f"{graph_url(action)}/nodes/{asking['id']}",
        json={"config": {"write_as": "Comment"}},
    ).raise_for_status()
    assert _messages(api, action, "loop_question") == []


def test_the_own_action_of_a_guard_writes_a_question_plainly_and_a_comment_as_a_run(
    api: TestClient,
) -> None:
    from tests.test_guards import _guard_on, _looping_pipeline

    definition = post(api, "/api/actions", name="Asking judge", purpose="guard")
    trigger, out = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    api.patch(f"{graph_url(definition)}/nodes/{out['id']}", json={"fail_enabled": True})
    ask = node(
        api,
        definition,
        "artifact",
        name="Ask",
        config={
            "operator": "Create",
            "object": "Comment",
            "write_as": "Question",
            "value": "Seen it?",
        },
    )
    note = node(
        api,
        definition,
        "artifact",
        name="Note",
        config={"operator": "Create", "object": "Comment", "value": "A guard was here"},
    )
    check = node(api, definition, "code", name="Check", config={"language": "sh", "code": "exit 1"})
    connect(api, definition, trigger, "out", ask, "in")
    connect(api, definition, ask, "pass", note, "in")
    connect(api, definition, note, "pass", check, "in")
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
    (question,) = [c for c in _comments(api, task) if c["kind"] == "question"]
    assert question["body"] == "Seen it?" and question["author_kind"] == "run"
    assert (question["approval"], question["continues"]) == (False, False), "no run to go on"
    assert "A guard was here" in [c["body"] for c in _comments(api, task)]


# ── the dry run ──────────────────────────────────────────────────────


def test_a_dry_run_skips_every_write_of_the_node_and_says_what_it_would_have_done(
    api: TestClient,
) -> None:
    from tests.script_support import chain
    from tests.test_dry_run import _dry

    _labels(api, "a")
    task = post(api, "/api/tasks", title="Dry", status="backlog", labels=["a"])
    nodes: list[tuple[str, dict[str, Any] | Callable[[list[dict[str, Any]]], dict[str, Any]]]] = [
        ("artifact", {"operator": "Create", "object": "Comment", "value": "never written"}),
        (
            "artifact",
            {"operator": "Create", "object": "Comment", "write_as": "Question", "value": "Which?"},
        ),
        (
            "artifact",
            {"operator": "Create", "object": "Comment", "write_as": "Yes or no", "value": "Sure?"},
        ),
        ("artifact", {"operator": "Create", "object": "Label", "value": "a"}),
        ("artifact", {"operator": "Remove", "object": "Label", "value": "a"}),
        (
            "artifact",
            {
                "operator": "Create",
                "object": "Card",
                "new_card": [{"change": "title", "value": "Never made"}],
            },
        ),
    ]
    pipeline, _definition_made, _made = chain(api, nodes)
    before = _count_cards(api)
    _dry(api, pipeline, task)
    run = wait_for_run(api, task, "done")
    steps = [r for r in run["node_results"] if r["kind"] == "artifact"]
    assert len(steps) == len(nodes) and all(s["data"]["dry_run"] is True for s in steps)
    assert [s["data"]["would_have"] for s in steps] == [
        "added this comment to the artifact: never written",
        "asked the user this question on the artifact (and the run would have ended there): Which?",
        "asked the user this yes or no question on the artifact (and the run would have ended there): Sure?",
        "put the label 'a' on the artifact of this run",
        "took the label 'a' off the artifact of this run",
        "created an artifact: set title Never made",
    ]
    assert _comments(api, task) == [], "not even a question was written"
    assert _names_of_labels(api, task) == ["a"]
    assert _count_cards(api) == before


@pytest.mark.parametrize(
    ("config", "said"),
    [
        (
            {"object": "Comment", "value": "Hello ${card.title}"},
            "added this comment to the artifact: Hello T",
        ),
        (
            {"object": "Comment", "write_as": "Question", "value": "Which?"},
            "asked the user this question on the artifact (and the run would have ended there): Which?",
        ),
        (
            {"object": "Comment", "write_as": "Yes or no", "value": "Sure?"},
            "asked the user this yes or no question on the artifact (and the run would have ended there): Sure?",
        ),
        ({"object": "Label", "value": "bug"}, "put the label 'bug' on the artifact of this run"),
        (
            {"operator": "Remove", "object": "Label", "value": "bug"},
            "took the label 'bug' off the artifact of this run",
        ),
        (
            {
                "operator": "Remove",
                "object": "Label",
                "value": "bug",
                "which_card": "Another artifact",
                "card_number": "42",
            },
            "took the label 'bug' off artifact #42",
        ),
        (
            {
                "object": "Card",
                "new_card": [
                    {"change": "title", "value": "Made of ${card.title}"},
                    {"change": "add_label", "value": "bug"},
                ],
            },
            "created an artifact: set title Made of T; add label bug",
        ),
    ],
)
def test_what_the_dry_run_says_is_what_the_run_would_have_done(
    config: dict[str, Any], said: str
) -> None:
    from openartifact.engine import dry_run

    view = RunView(RunContext({"card": {"title": "T"}}), NodeIndex(), "task-1", "exec-1")
    found = dry_run.would_have(
        {"kind": "artifact", "name": "N", "config": {"operator": "Create", **config}}, view
    )
    assert found == said


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"object": "Comment", "value": ""}, "The comment is empty"),
        ({"object": "Comment", "write_as": "Question", "value": " "}, "The question is empty"),
        ({"object": "Label", "value": ""}, "Name the label"),
        ({"object": "Label", "value": "a\nb"}, "A label name is one line"),
        ({"object": "Comment", "value": "${node.Nobody.output}"}, "Nobody"),
        ({"object": "Card", "new_card": []}, "There is no change in the list"),
    ],
)
def test_the_dry_run_refuses_what_the_run_would_refuse(
    config: dict[str, Any], message: str
) -> None:
    from openartifact.engine import dry_run
    from openartifact.engine.context import ContextError

    with pytest.raises(ContextError, match=message):
        dry_run.would_have(
            {"kind": "artifact", "name": "N", "config": {"operator": "Create", **config}},
            RunView(RunContext(), NodeIndex(), "task-1", "exec-1"),
        )


# ── what is offered, what the check says, what the effect is ─────────


def test_create_is_offered_for_a_comment_a_label_and_a_card_and_remove_for_a_label() -> None:
    assert artifact_operations.OFFERED["Create"] == ("Comment", "Label", "Card")
    assert artifact_operations.OFFERED["Remove"] == ("Label",)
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


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"operator": "Create", "object": "Comment"}, "The comment is empty"),
        ({"operator": "Create", "object": "Comment", "value": "x"}, None),
        (
            {"operator": "Create", "object": "Comment", "write_as": "Question"},
            "The question is empty",
        ),
        (
            {"operator": "Create", "object": "Comment", "write_as": "Yes or no", "value": "x"},
            None,
        ),
        (
            {"operator": "Create", "object": "Comment", "write_as": "Shout", "value": "x"},
            "'Shout' is not a way to write: use Comment, Question, Yes or no",
        ),
        ({"operator": "Create", "object": "Label"}, "Name the label"),
        ({"operator": "Create", "object": "Label", "value": "${node.A.output}"}, None),
        ({"operator": "Remove", "object": "Label", "value": " "}, "Name the label"),
        ({"operator": "Remove", "object": "Label", "value": "a"}, None),
        (
            {
                "operator": "Remove",
                "object": "Label",
                "value": "a",
                "which_card": "Another artifact",
            },
            "Name the other card by its number",
        ),
        (
            {"operator": "Create", "object": "Card"},
            "There is no change in the list",
        ),
        (
            {
                "operator": "Create",
                "object": "Card",
                "new_card": [{"change": "body", "value": "x"}],
            },
            "A new card needs 'Set title' in the list",
        ),
        (
            {
                "operator": "Create",
                "object": "Card",
                "new_card": [{"change": "title", "value": "${node.A.data.title}"}],
            },
            None,
        ),
        (
            {"operator": "Create", "object": "Body"},
            "Create is not offered for 'Body': use Comment, Label, Card",
        ),
        (
            {"operator": "Remove", "object": "Comment"},
            "Remove is not offered for 'Comment': use Label",
        ),
        (
            {"operator": "Merge", "object": "Card"},
            "The operator 'Merge' is not known: use Get, Create, Update, Remove, Archive, Delete, Start, Wake",
        ),
        (
            {
                "operator": "Create",
                "object": "Comment",
                "value": "x",
                "which_card": "Another artifact",
            },
            None,
        ),
    ],
)
def test_what_the_settings_alone_say_is_wrong_is_said_before_the_run(
    config: dict[str, Any], message: str | None
) -> None:
    assert artifact_operations.problem(config) == message


def test_the_check_before_publication_says_what_the_run_would_say(client: TestClient) -> None:
    from tests.helpers import node as add_node

    action, trigger, output = _empty(client, "Writer")
    writer = add_node(
        client, action, "artifact", name="Writer", config={"operator": "Create", "object": "Label"}
    )
    connect(client, action, trigger, "out", writer, "in")
    connect(client, action, writer, "pass", output, "pass")
    found = _check(client, action)
    assert [(f["level"], f["code"], f["message"]) for f in found] == [
        ("error", "artifact_invalid", "Name the label")
    ]
    client.patch(
        f"{graph_url(action)}/nodes/{writer['id']}",
        json={"config": {"value": "bug"}},
    ).raise_for_status()
    assert _check(client, action) == []


def test_every_operation_that_is_not_a_read_is_a_write_the_dry_run_skips() -> None:
    for config in (
        {"operator": "Create", "object": "Comment"},
        {"operator": "Create", "object": "Label"},
        {"operator": "Create", "object": "Card"},
        {"operator": "Remove", "object": "Label"},
    ):
        assert effect_of("artifact", config) == WRITE, config
        assert writes("artifact", config), config
    assert not writes("artifact", {"operator": "Get", "object": "Body"})


@pytest.mark.parametrize(
    ("config", "asks"),
    [
        ({"operation": "Ask the user"}, True),
        ({"operation": "Ask yes or no"}, True),
        ({"operation": "Add comment"}, False),
        ({"operator": "Create", "object": "Comment", "write_as": "Question"}, True),
        ({"operator": "Create", "object": "Comment", "write_as": "Yes or no"}, True),
        ({"operator": "Create", "object": "Comment", "write_as": "Comment"}, False),
        ({"operator": "Create", "object": "Comment"}, False),
        ({"operator": "Create", "object": "Label", "write_as": "Question"}, False),
        ({"operator": "Get", "object": "Comment", "write_as": "Question"}, False),
        ({"operation": "Add comment", "operator": "Create", "write_as": "Question"}, False),
    ],
)
def test_a_node_asks_a_question_when_it_is_written_as_one_in_either_shape(
    config: dict[str, Any], asks: bool
) -> None:
    assert artifact_operations.asks_question(config) is asks
