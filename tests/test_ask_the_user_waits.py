"""The Artifact node's *Ask the user* waits for the answer (ADR-150, amends ADR-103 and ADR-105): like *Ask yes or no* it ENDS the run at the node as an
ordinary finished run, the question carries the block that says where it was asked, and the answer (a text) starts a NEW run of the same pipeline, action
and stage that goes on from the node with the answer as the node's result (``output`` and ``data.text``; no ``approved``). A question without a block
(written before) is answered the old way, see tests/test_questions.py."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import resume as resume_block
from openartifact.engine.artifact_runner import run_artifact
from openartifact.engine.context import RunContext, RunView
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    slow_pipeline,
    wait_for_run,
)
from tests.test_execution_nodes import _definition
from tests.test_for_each import _check, _messages, _wired
from tests.test_guards import _guard_on, _looping_pipeline
from tests.test_integration import HEADERS, TOKEN, _text, _tool


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _ask_definition(api: TestClient) -> dict[str, Any]:
    """Trigger -> Fetch (reads the comments) -> Ask (free text) -> Then (writes what it read) -> Output."""
    definition = post(api, "/api/actions", name="Ask and carry on")
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    fetch = node(
        api, definition, "artifact", name="Fetch", config={"operation": "Get comments", "limit": 5}
    )
    ask = node(
        api,
        definition,
        "artifact",
        name="Ask",
        config={"operation": "Ask the user", "text": "Which way for ${card.title}?"},
    )
    then = node(
        api,
        definition,
        "artifact",
        name="Then",
        config={
            "operation": "Add comment",
            "text": "Then ran. Earlier: ${node.Fetch.output} / answer: ${node.Ask.output} / text: ${node.Ask.data.text}",
        },
    )
    connect(api, definition, trigger, "out", fetch, "in")
    connect(api, definition, fetch, "pass", ask, "in")
    connect(api, definition, ask, "pass", then, "in")
    connect(api, definition, then, "pass", output, "pass")
    return definition


def _ask_pipeline(api: TestClient) -> dict[str, Any]:
    """Two stages: the asking action, then a second stage that writes a comment (the chain goes on after the action that asked)."""
    pipeline = build_pipeline(api, stages=2, name="Ask pipeline")
    link(api, pipeline, pipeline["stages"][0][1], _ask_definition(api))
    link(
        api,
        pipeline,
        pipeline["stages"][1][1],
        _definition(api, "artifact", operation="Add comment", text="Second stage ran"),
    )
    return pipeline


def _run(api: TestClient, task: dict[str, Any], pipeline: dict[str, Any], **body: Any) -> Any:
    return api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], **body})


def _comments(api: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = api.get(f"/api/tasks/{task['id']}/comments").json()
    return found


def _card(api: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    card: dict[str, Any] = api.get(f"/api/tasks/{task['id']}").json()
    return card


def _asked(api: TestClient) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A card with one note on which a run of the pipeline asked: the card, the pipeline and the question."""
    task = make_task(api, "Release")
    api.post(f"/api/tasks/{task['id']}/comments", json={"body": "seed note"}).raise_for_status()
    pipeline = _ask_pipeline(api)
    assert _run(api, task, pipeline).status_code == 201
    wait_for_run(api, task, "done")
    (question,) = [c for c in _comments(api, task) if c["kind"] == "question"]
    return task, pipeline, question


def _reply(api: TestClient, task: dict[str, Any], question: dict[str, Any], **body: Any) -> Any:
    return api.post(f"/api/tasks/{task['id']}/questions/{question['id']}/answer", json=body)


def _steps(api: TestClient, task: dict[str, Any], execution_id: str) -> list[dict[str, Any]]:
    detail = api.get(f"/api/tasks/{task['id']}/executions/{execution_id}").json()
    steps: list[dict[str, Any]] = detail["steps"]
    return steps


# ── the question: the run ends at the node ───────────────────────────


def test_the_asking_run_ends_at_the_node_and_nothing_after_it_runs(api: TestClient) -> None:
    task, _, question = _asked(api)
    run = wait_for_run(api, task, "done")
    names = [s["node_name"] for s in _steps(api, task, run["execution_id"])]
    assert names == ["Trigger", "Fetch", "Ask"], "no Then and no second stage: the run ends here"
    assert "Waiting for the answer" in (run["note"] or "")
    assert question["kind"] == "question" and question["body"] == "Which way for Release?"
    assert question["answered"] is False
    assert question["approval"] is False, "it is not answered with a decision"
    assert question["continues"] is True, "it carries on in the pipeline that asked"
    assert "resume" not in question, "the block that carries on is never read out"
    assert _card(api, task)["open_questions"] == 1
    assert [c["body"] for c in _comments(api, task) if c["kind"] == "comment"] == ["seed note"]


def test_a_dry_run_skips_the_question_and_says_the_run_would_have_ended(api: TestClient) -> None:
    task = make_task(api)
    assert _run(api, task, _ask_pipeline(api), dry_run=True).status_code == 201
    run = wait_for_run(
        api, task, "failed"
    )  # like every skipped write: what reads its result fails with the hint
    ask = next(s for s in _steps(api, task, run["execution_id"]) if s["node_name"] == "Ask")
    assert ask["data"]["dry_run"] is True
    assert "the run would have ended there" in ask["data"]["would_have"]
    assert "use mock data" in (run["note"] or "")
    assert _comments(api, task) == [] and _card(api, task)["open_questions"] == 0


def test_the_node_works_in_the_pipeline_that_was_started_and_not_in_one_it_calls(
    api: TestClient,
) -> None:
    inner = _ask_pipeline(api)
    outer = build_pipeline(api, stages=1, name="Outer")
    complete = kind_of(api, outer, "complete")
    call = node(api, outer, "pipeline")
    connect(api, outer, outer["stages"][0][0], "end", call, "in")
    connect(api, outer, call, "out", complete, "in")
    api.patch(
        f"{graph_url(outer)}/nodes/{call['id']}", json={"definition_id": inner["id"]}
    ).raise_for_status()
    task = make_task(api, "Nested")
    assert _run(api, task, outer).status_code == 201
    run = wait_for_run(api, task, "failed")
    assert "not in a pipeline it calls" in (run["note"] or "")
    assert _comments(api, task) == [], "no question was written"


def test_a_question_in_a_loop_is_an_error_before_it_is_a_failure(api: TestClient) -> None:
    wired = _wired(api, "Free question")
    action = wired["action"]
    ask = node(
        api, action, "artifact", name="Ask", config={"operation": "Ask the user", "text": "Which?"}
    )
    api.delete(
        f"{graph_url(action)}/edges/"
        + next(
            e["id"]
            for e in api.get(graph_url(action)).json()["edges"]
            if e["source_id"] == wired["step"]["id"]
        )
    )
    connect(api, action, wired["step"], "pass", ask, "in")
    connect(api, action, ask, "pass", wired["each"], "next")
    assert ("error", "loop_question", "Ask") in _check(api, action)
    assert _messages(api, action, "loop_question") == [
        "'Ask' asks a question in the branch of 'Each': a question cannot be asked inside a loop "
        "(the answer starts a new run, which does not have the loop)"
    ]


def test_the_own_action_of_a_guard_still_writes_its_question_as_before(api: TestClient) -> None:
    """A node of the action a guard runs is no step of the run: there is no run to end, so it writes the question and passes on, as it always did."""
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
        config={"operation": "Ask the user", "text": "Seen it?"},
    )
    check = node(api, definition, "code", name="Check", config={"language": "sh", "code": "exit 1"})
    connect(api, definition, trigger, "out", ask, "in")
    connect(api, definition, ask, "pass", check, "in")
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
    assert (question["approval"], question["continues"]) == (False, False), (
        "no block: no run to go on"
    )


# ── the answer: a new run goes on from the node ──────────────────────


def test_answering_starts_a_new_run_from_the_node_with_the_text_as_its_result(
    api: TestClient,
) -> None:
    task, pipeline, question = _asked(api)
    first = wait_for_run(api, task, "done")["execution_id"]
    before = _card(api, task)
    answered = _reply(api, task, question, text="the second way")
    assert answered.status_code == 201, answered.text
    body = answered.json()
    assert body["comment"]["kind"] == "answer" and body["comment"]["decision"] is None
    assert body["comment"]["body"] == "the second way"
    assert body["comment"]["answers_id"] == question["id"]
    assert body["run"]["pipeline_id"] == pipeline["id"]
    run = wait_for_run(api, task, "done", lambda r: r["execution_id"] != first)
    steps = _steps(api, task, run["execution_id"])
    names = [s["node_name"] for s in steps]
    assert names[:3] == ["Ask", "Then", "Output"], names
    assert "Fetch" not in names, "the nodes before the question did not run again"
    assert names.count("Trigger") == 1, "the second stage runs its own definition from its trigger"
    ask = steps[0]
    assert (ask["outcome"], ask["output"]) == ("pass", "the second way")
    assert ask["data"]["text"] == "the second way" and "approved" not in ask["data"]
    assert ask["data"]["restored"] == ["Fetch"], "the trace says which results were put back"
    comments = [c["body"] for c in _comments(api, task) if c["kind"] == "comment"]
    then = next(c for c in comments if c.startswith("Then ran."))
    assert "seed note" in then and "Which way for Release?" not in then, (
        "Then read the restored result of Fetch: Fetch did not run again"
    )
    assert "answer: the second way / text: the second way" in then
    assert "Second stage ran" in comments, "the chain went on after the action that asked"
    after = _card(api, task)
    for key in ("status", "position", "pipeline_id", "stage_id", "action_id", "title"):
        assert after[key] == before[key], f"the card keeps its {key}"
    assert after["open_questions"] == 0
    done = {c["id"]: c for c in _comments(api, task)}
    assert done[question["id"]]["answered"] is True
    started = api.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    assert len(started) == 2 and started[0]["started_by"] == "user"


def test_a_second_answer_is_refused(api: TestClient) -> None:
    task, _, question = _asked(api)
    first = wait_for_run(api, task, "done")["execution_id"]
    assert _reply(api, task, question, text="once").status_code == 201
    wait_for_run(api, task, "done", lambda r: r["execution_id"] != first)
    again = _reply(api, task, question, text="twice")
    assert again.status_code == 409 and "already answered" in again.json()["detail"]


def test_the_answer_needs_a_text_and_takes_no_target_and_no_decision(api: TestClient) -> None:
    task, pipeline, question = _asked(api)
    stage, action = pipeline["stages"][0]
    target = {"pipeline": pipeline["id"], "stage": stage["id"], "action": action["id"]}
    sent = _reply(api, task, question, text="x", **target)
    assert (
        sent.status_code == 422 and "do not send pipeline, stage or action" in sent.json()["detail"]
    )
    assert _reply(api, task, question, text="x", stage=stage["id"]).status_code == 422
    decided = _reply(api, task, question, text="x", decision="approve")
    assert decided.status_code == 422 and "not with a decision" in decided.json()["detail"]
    empty = _reply(api, task, question, text="  ")
    assert empty.status_code == 422 and "cannot be empty" in empty.json()["detail"]
    assert _reply(api, task, question).status_code == 422, "the text is required"
    assert [c["kind"] for c in _comments(api, task)] == ["comment", "question"], (
        "nothing was stored"
    )
    assert _comments(api, task)[1]["answered"] is False


def test_an_answer_at_the_limit_is_queued_with_its_answer_stored_and_202(api: TestClient) -> None:
    """The limit of parallel executions does not refuse the run that goes on after the node (ADR-129): the answer stands, the run waits."""
    task, _, question = _asked(api)
    other = make_task(api, "busy")
    assert _run(api, other, slow_pipeline(api, stage_name="S{}")).status_code == 201
    wait_for_run(api, other, "running")
    api.put("/api/settings/personal", json={"max_parallel_executions": 1}).raise_for_status()
    queued = _reply(api, task, question, text="later")
    assert queued.status_code == 202, queued.text
    assert (
        queued.json()["run"]["status"] == "queued" and queued.json()["run"]["queue_position"] == 1
    )
    assert [c["kind"] for c in _comments(api, task)] == ["comment", "question", "answer"]
    api.post(f"/api/tasks/{other['id']}/run/stop").raise_for_status()
    wait_for_run(api, task, "done")  # the queued run began by itself and went on after the node


@pytest.mark.parametrize("why", ["archived", "running", "node_gone"])
def test_an_answer_whose_run_cannot_start_stores_no_answer(api: TestClient, why: str) -> None:
    task, pipeline, question = _asked(api)
    if why == "archived":
        api.post(f"/api/tasks/{task['id']}/archive").raise_for_status()
    elif why == "running":
        assert _run(api, task, slow_pipeline(api)).status_code == 201
        wait_for_run(api, task, "running")
    else:  # the node that asked is gone from the version that would run now
        definition = pipeline["stages"][0][1]
        graph = api.get(graph_url(pipeline)).json()
        used = next(n for n in graph["nodes"] if n["id"] == definition["id"])["definition_id"]
        asking = next(
            n for n in api.get(f"/api/actions/{used}").json()["nodes"] if n["name"] == "Ask"
        )
        api.delete(f"/api/actions/{used}/nodes/{asking['id']}").raise_for_status()
    refused = _reply(api, task, question, text="go on")
    assert refused.status_code == 409, refused.text
    if why == "node_gone":
        assert (
            refused.json()["code"] == "resume_gone"
            and "no longer has the node" in refused.json()["detail"]
        )
    found = api.get(f"/api/tasks/{task['id']}/comments").json()
    assert [c["kind"] for c in found] == ["comment", "question"], "nothing was stored"
    assert found[1]["answered"] is False


def test_the_integration_api_answers_as_its_own_channel_and_mcp_cannot(api: TestClient) -> None:
    task, _, question = _asked(api)
    first = wait_for_run(api, task, "done")["execution_id"]
    via_v1 = api.post(
        f"/api/v1/artifacts/{task['number']}/questions/{question['id']}/answer",
        json={"text": "from the API", "author": "ci-bot"},
    )
    assert via_v1.status_code == 201, via_v1.text
    assert via_v1.json()["comment"]["author_kind"] == "api"
    wait_for_run(api, task, "done", lambda r: r["execution_id"] != first)
    assert api.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]["started_by"] == "api"
    sent = api.post(
        f"/api/v1/artifacts/{task['number']}/questions/{question['id']}/answer",
        json={"text": "x", "pipeline": "a", "stage": "b", "action": "c"},
    )
    assert sent.status_code == 409, "answered already: the first check wins"

    second_task, _, second = _asked(api)
    listed = _tool(api, "list_open_questions")
    assert second["id"] in _text(listed)
    answered = _tool(
        api,
        "answer_question",
        artifact=str(second_task["number"]),
        question_id=second["id"],
        text="from MCP",
    )
    assert answered.get("isError"), answered
    assert [c for c in _comments(api, second_task) if c["kind"] == "answer"] == []


def test_a_question_without_a_block_is_answered_the_old_way(
    api: TestClient, migrated_settings: Settings
) -> None:
    """A question that was written before the answer carried on in the pipeline has no block: it keeps its window and its answer (a new run where the person says)."""
    task, pipeline, question = _asked(api)
    path = migrated_settings.data_dir / migrated_settings.database_filename
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE task_comments SET resume = NULL WHERE id = ?", (question["id"],))
    old = next(c for c in _comments(api, task) if c["id"] == question["id"])
    assert (old["approval"], old["continues"]) == (False, False), "the old window and the old way"
    refused = _reply(api, task, old, text="x")
    assert (
        refused.status_code == 422
        and "pipeline, stage and action are required" in refused.json()["detail"]
    )
    stage, action = pipeline["stages"][0]
    ok = _reply(
        api, task, old, text="x", pipeline=pipeline["id"], stage=stage["id"], action=action["id"]
    )
    assert ok.status_code == 201, ok.text


# ── the block and its units ────────────────────────────────────────────


def test_the_node_hands_the_text_to_the_engine_and_ends_nothing_itself() -> None:
    class Gateway:
        async def add(
            self, *args: Any, **kwargs: Any
        ) -> Any:  # pragma: no cover - must not be called
            raise AssertionError("the engine writes the question, not the node")

    view = RunView(context=RunContext({"card": {"title": "T"}}), task_id="t1", execution_id="e1")
    result = asyncio.run(
        run_artifact(
            {"operation": "Ask the user", "text": "Which ${card.title}?"},
            node_name="Ask",
            view=view,
            gateway=Gateway(),  # type: ignore[arg-type]
            author_factory=lambda *a: a,
        )
    )
    assert result.outcome == "pass" and result.data is not None
    assert result.data["approval_text"] == "Which T?" and result.data["free_text"] is True
    assert "waiting for the answer" in (result.output or "")


def test_seed_with_a_text_answer_gives_the_node_the_text_and_no_approved() -> None:
    block = {
        "node_id": "00000000-0000-4000-8000-000000000001",
        "node_name": "Ask",
        "answer": "text",
        "references": {},
        "vars": {},
    }
    context = RunContext({"card": {}})
    answer = resume_block.seed(context, block, approved=None, text="the second way", now="t")
    assert context.nodes["Ask"]["output"] == "the second way"
    assert context.nodes["Ask"]["data"] == {"text": "the second way"}
    assert answer["id"] == block["node_id"]
