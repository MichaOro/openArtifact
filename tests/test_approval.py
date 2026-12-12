"""The yes/no question (ADR-105): the Artifact node's *Ask yes or no* writes a question that carries what the answer needs, the run ENDS at the node as an
ordinary finished run, and the answer (approve or reject) starts a NEW run of the same pipeline at the action that asked, after the node, with the carried
results of the earlier nodes (marked ``restored``) and the answer as the node's output. The earlier nodes are not run again; the card stays as it is.
Migration 0075 adds ``resume`` and ``decision``."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import resume as resume_block
from openartifact.engine.context import RunContext
from tests.helpers import (
    alembic_config,
    build_pipeline,
    connect,
    graph_url,
    if_config,
    kind_of,
    link,
    make_task,
    node,
    post,
    slow_pipeline,
    wait_for_run,
)
from tests.test_execution_nodes import _definition
from tests.test_integration import HEADERS, TOKEN, _text, _tool

GUARD_VIEWS = (
    "v_guard_runs",
    "v_guard_steps",
    "v_guard_tool_calls",
    "v_guard_artifacts",
    "v_guard_lanes",
)


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _review_definition(api: TestClient) -> dict[str, Any]:
    """Trigger -> Fetch (reads the comments) -> Ask (yes or no) -> Decide (If) -> Went yes / Went no -> Output."""
    definition = post(api, "/api/actions", name="Review")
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
        config={"operation": "Ask yes or no", "text": "Ship ${card.title}?"},
    )
    decide = node(
        api,
        definition,
        "if",
        name="Decide",
        config=if_config("${node.Ask.output}", "equals", "true"),
    )
    yes = node(
        api,
        definition,
        "artifact",
        name="Went yes",
        config={
            "operation": "Add comment",
            "text": "B ran. Earlier: ${node.Fetch.output} / said: ${node.Ask.data.text}",
        },
    )
    no = node(
        api,
        definition,
        "artifact",
        name="Went no",
        config={"operation": "Add comment", "text": "C ran"},
    )
    connect(api, definition, trigger, "out", fetch, "in")
    connect(api, definition, fetch, "pass", ask, "in")
    connect(api, definition, ask, "pass", decide, "in")
    connect(api, definition, decide, "pass", yes, "in")
    connect(api, definition, decide, "not_pass", no, "in")
    connect(api, definition, yes, "pass", output, "pass")
    connect(api, definition, no, "pass", output, "pass")
    return definition


def _review_pipeline(api: Any) -> dict[str, Any]:
    """Two stages: the review action, then a second stage that writes a comment (the chain goes on after the action that asked)."""
    pipeline = build_pipeline(api, stages=2, name="Review pipeline")
    link(api, pipeline, pipeline["stages"][0][1], _review_definition(api))
    link(
        api,
        pipeline,
        pipeline["stages"][1][1],
        _definition(api, "artifact", operation="Add comment", text="D ran"),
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
    """A card with one note, on which a run of the review pipeline asked: the card, the pipeline and the question."""
    task = make_task(api, "Release")
    api.post(f"/api/tasks/{task['id']}/comments", json={"body": "seed note"}).raise_for_status()
    pipeline = _review_pipeline(api)
    assert _run(api, task, pipeline).status_code == 201
    wait_for_run(api, task, "done")
    (question,) = [c for c in _comments(api, task) if c["kind"] == "question"]
    return task, pipeline, question


def _decide(api: TestClient, task: dict[str, Any], question: dict[str, Any], **body: Any) -> Any:
    return api.post(f"/api/tasks/{task['id']}/questions/{question['id']}/answer", json=body)


def _steps(api: TestClient, task: dict[str, Any], execution_id: str) -> list[dict[str, Any]]:
    detail = api.get(f"/api/tasks/{task['id']}/executions/{execution_id}").json()
    steps: list[dict[str, Any]] = detail["steps"]
    return steps


def _second_run(api: TestClient, task: dict[str, Any], first_execution: str) -> dict[str, Any]:
    return wait_for_run(api, task, "done", lambda r: r["execution_id"] != first_execution)


# ── the question: the run ends at the node ───────────────────────────


def test_the_asking_run_ends_at_the_node_and_nothing_after_it_runs(api: TestClient) -> None:
    task, _, question = _asked(api)
    run = wait_for_run(api, task, "done")
    names = [s["node_name"] for s in _steps(api, task, run["execution_id"])]
    assert names == ["Trigger", "Fetch", "Ask"], (
        "no Decide, no branch, no second stage: the run ends here"
    )
    assert "Waiting for the answer" in (run["note"] or "")
    assert question["kind"] == "question" and question["approval"] is True
    assert question["body"] == "Ship Release?" and question["answered"] is False
    assert "resume" not in question, "the block that carries on is never read out"
    assert _card(api, task)["open_questions"] == 1
    assert [c["body"] for c in _comments(api, task) if c["kind"] == "comment"] == ["seed note"]


def test_a_dry_run_skips_the_question_and_the_next_node_that_needs_the_answer_asks_for_mock_data(
    api: TestClient,
) -> None:
    task = make_task(api)
    assert _run(api, task, _review_pipeline(api), dry_run=True).status_code == 201
    run = wait_for_run(
        api, task, "failed"
    )  # like every skipped write: what reads its result fails with the hint
    steps = _steps(api, task, run["execution_id"])
    ask = next(s for s in steps if s["node_name"] == "Ask")
    assert ask["data"]["dry_run"] is True and "yes or no question" in ask["data"]["would_have"]
    assert "use mock data" in (run["note"] or "")
    assert _comments(api, task) == [] and _card(api, task)["open_questions"] == 0


def test_the_node_works_in_the_pipeline_that_was_started_and_not_in_one_it_calls(
    api: TestClient,
) -> None:
    inner = _review_pipeline(api)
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


# ── the answer: a new run goes on after the node ─────────────────────


def test_approving_starts_a_new_run_after_the_node_with_the_earlier_results_not_run_again(
    api: TestClient,
) -> None:
    task, pipeline, question = _asked(api)
    first = wait_for_run(api, task, "done")["execution_id"]
    before = _card(api, task)
    answered = _decide(api, task, question, decision="approve", text="ship it")
    assert answered.status_code == 201, answered.text
    body = answered.json()
    assert body["comment"]["kind"] == "answer" and body["comment"]["decision"] == "approved"
    assert body["comment"]["body"] == "ship it" and body["comment"]["answers_id"] == question["id"]
    assert body["run"]["pipeline_id"] == pipeline["id"]
    run = _second_run(api, task, first)
    steps = _steps(api, task, run["execution_id"])
    names = [s["node_name"] for s in steps]
    assert names[:4] == ["Ask", "Decide", "Went yes", "Output"], names
    assert names.count("Trigger") == 1, "the second stage runs its own definition from its trigger"
    assert "Fetch" not in names, "the nodes before the question did not run again"
    ask, decide = steps[0], steps[1]
    assert (ask["outcome"], ask["output"]) == ("pass", "true")
    assert ask["data"]["approved"] is True and ask["data"]["text"] == "ship it"
    assert ask["data"]["restored"] == ["Fetch"], "the trace says which results were put back"
    assert (decide["outcome"], decide["port"]) == ("pass", "pass")
    comments = [c["body"] for c in _comments(api, task) if c["kind"] == "comment"]
    assert comments[0] == "seed note"
    went_yes = next(c for c in comments if c.startswith("B ran."))
    assert "seed note" in went_yes, "Went yes read the restored result of Fetch"
    assert "Ship Release?" not in went_yes, (
        "Fetch was not run again (it would have read the question)"
    )
    assert "said: ship it" in went_yes
    assert "D ran" in comments, (
        "the chain went on after the action that asked: the second stage ran"
    )
    assert "C ran" not in comments
    after = _card(api, task)
    for key in ("status", "position", "pipeline_id", "stage_id", "action_id", "title"):
        assert after[key] == before[key], f"the card keeps its {key}"
    assert after["open_questions"] == 0
    started = api.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    assert len(started) == 2 and started[0]["started_by"] == "user"


def test_rejecting_takes_the_other_branch_and_the_answer_text_may_be_empty(api: TestClient) -> None:
    task, _, question = _asked(api)
    first = wait_for_run(api, task, "done")["execution_id"]
    answered = _decide(api, task, question, decision="reject")
    assert answered.status_code == 201, answered.text
    assert answered.json()["comment"]["body"] == "Rejected"
    assert answered.json()["comment"]["decision"] == "rejected"
    run = _second_run(api, task, first)
    steps = _steps(api, task, run["execution_id"])
    assert (steps[0]["output"], steps[0]["data"]["approved"], steps[0]["data"]["text"]) == (
        "false",
        False,
        "",
    )
    assert (steps[1]["node_name"], steps[1]["port"]) == ("Decide", "not_pass")
    comments = [c["body"] for c in _comments(api, task) if c["kind"] == "comment"]
    assert "C ran" in comments and not any(c.startswith("B ran.") for c in comments)


def test_an_approval_without_text_is_stored_as_approved(api: TestClient) -> None:
    task, _, question = _asked(api)
    answered = _decide(api, task, question, decision="approve")
    assert answered.json()["comment"]["body"] == "Approved"
    found = {c["id"]: c for c in _comments(api, task)}
    assert found[question["id"]]["answered"] is True


# ── what the request may and may not say ─────────────────────────────


def test_the_decision_is_needed_and_a_target_must_not_be_sent(api: TestClient) -> None:
    task, pipeline, question = _asked(api)
    stage, action = pipeline["stages"][0]
    assert _decide(api, task, question).status_code == 422
    assert _decide(api, task, question, text="yes").status_code == 422
    sent = _decide(
        api,
        task,
        question,
        decision="approve",
        pipeline=pipeline["id"],
        stage=stage["id"],
        action=action["id"],
    )
    assert sent.status_code == 422 and "do not send pipeline" in sent.json()["detail"]
    assert _decide(api, task, question, decision="maybe").status_code == 422
    assert [c["kind"] for c in _comments(api, task)] == ["comment", "question"], (
        "nothing was stored"
    )


def test_a_free_text_question_still_needs_text_and_target_and_takes_no_decision(
    api: TestClient,
) -> None:
    task = make_task(api)
    pipeline = build_pipeline(api, stages=1, name="Free")
    link(
        api,
        pipeline,
        pipeline["stages"][0][1],
        _definition(api, "artifact", operation="Ask the user", text="Which way?"),
    )
    assert _run(api, task, pipeline).status_code == 201
    wait_for_run(api, task, "done")
    (question,) = _comments(api, task)
    assert (question["approval"], question["continues"]) == (False, True), "it carries a block"
    # a question of the old form (written before ADR-150, no block) is answered with a text and a target
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as conn:
        conn.execute("UPDATE task_comments SET resume = NULL WHERE id = ?", (question["id"],))
    (question,) = _comments(api, task)
    assert (question["approval"], question["continues"]) == (False, False)
    refused = _decide(api, task, question, decision="approve")
    assert refused.status_code == 422 and "not with a decision" in refused.json()["detail"]
    assert _decide(api, task, question, text="a").status_code == 422
    assert _decide(api, task, question, text="").status_code == 422


def test_a_decision_at_the_limit_is_queued_with_its_answer_stored_and_202(api: TestClient) -> None:
    """The limit of parallel executions no longer refuses the run that goes on after the node (ADR-129): the answer stands, the run waits."""
    task, _, question = _asked(api)
    other = make_task(api, "busy")
    assert _run(api, other, slow_pipeline(api, stage_name="S{}")).status_code == 201
    wait_for_run(api, other, "running")
    api.put("/api/settings/personal", json={"max_parallel_executions": 1}).raise_for_status()
    queued = _decide(api, task, question, decision="approve")
    assert queued.status_code == 202, queued.text
    assert (
        queued.json()["run"]["status"] == "queued" and queued.json()["run"]["queue_position"] == 1
    )
    found = api.get(f"/api/tasks/{task['id']}/comments").json()
    assert [c["kind"] for c in found] == ["comment", "question", "answer"]
    api.post(f"/api/tasks/{other['id']}/run/stop").raise_for_status()
    wait_for_run(api, task, "done")  # the queued run began by itself and went on after the node


def test_a_second_decision_is_refused(api: TestClient) -> None:
    task, _, question = _asked(api)
    first = wait_for_run(api, task, "done")["execution_id"]
    assert _decide(api, task, question, decision="approve").status_code == 201
    _second_run(api, task, first)
    again = _decide(api, task, question, decision="reject")
    assert again.status_code == 409 and "already answered" in again.json()["detail"]


# ── a start that would be refused stores nothing ──────────────────────


@pytest.mark.parametrize("why", ["archived", "running", "node_gone"])
def test_a_decision_whose_run_cannot_start_stores_no_answer(api: TestClient, why: str) -> None:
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
    refused = _decide(api, task, question, decision="approve")
    assert refused.status_code == 409, refused.text
    if why == "node_gone":
        assert (
            refused.json()["code"] == "resume_gone"
            and "no longer has the node" in refused.json()["detail"]
        )
    found = api.get(f"/api/tasks/{task['id']}/comments").json()
    assert [c["kind"] for c in found] == ["comment", "question"], "nothing was stored"
    assert found[1]["answered"] is False


# ── the other ways in ──────────────────────────────────────────────────


def test_the_integration_api_decides_as_its_own_channel_and_mcp_cannot(api: TestClient) -> None:
    task, _, question = _asked(api)
    first = wait_for_run(api, task, "done")["execution_id"]
    via_v1 = api.post(
        f"/api/v1/artifacts/{task['number']}/questions/{question['id']}/answer",
        json={"decision": "approve", "author": "ci-bot"},
    )
    assert via_v1.status_code == 201, via_v1.text
    assert via_v1.json()["comment"]["author_kind"] == "api"
    _second_run(api, task, first)
    assert api.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]["started_by"] == "api"

    second_task, _, second = _asked(api)
    listed = _tool(api, "list_open_questions")
    assert second["id"] in _text(listed) and '"approval": true' in _text(listed).replace(
        "true", "true"
    )
    # ADR-110, owner's decision of 2026-11-28 ("Ein MCP kann dies nicht"): MCP reads the open questions but has no tool to decide one; this
    # replaced the earlier expectation (ADR-105) that an MCP client decides as its own channel
    decided = _tool(
        api,
        "answer_question",
        artifact=str(second_task["number"]),
        question_id=second["id"],
        decision="reject",
        text="not now",
    )
    assert decided.get("isError"), decided
    assert [c for c in _comments(api, second_task) if c["kind"] == "answer"] == []


# ── the block that carries on (pure) ───────────────────────────────────


def _snapshot() -> dict[str, Any]:
    """A frozen pipeline: one action whose definition is Fetch -> Ask -> Decide -> Use (Use refers to Fetch and Ask and a variable)."""
    ids = {
        name: f"00000000-0000-4000-8000-00000000000{n}"
        for n, name in enumerate(["f", "a", "d", "u", "x"])
    }

    def n(key: str, name: str, kind: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"id": ids[key], "name": name, "kind": kind, "config": config or {}}

    definition = {
        "id": "def1",
        "name": "Review",
        "nodes": [
            n("f", "Fetch", "artifact"),
            n("a", "Ask", "artifact"),
            n("d", "Decide", "if", if_config("${node.Ask.output}")),
            n(
                "u",
                "Use",
                "artifact",
                {"text": "${node.Fetch.output} ${var.shared} ${(Extra).data.x}"},
            ),
            n("x", "Extra", "artifact"),
        ],
        "edges": [
            {"source_id": ids["f"], "target_id": ids["a"]},
            {"source_id": ids["a"], "target_id": ids["d"]},
            {"source_id": ids["d"], "target_id": ids["u"]},
        ],
    }
    return {
        "id": "pipe1",
        "name": "P",
        "nodes": [
            {
                "id": "act1",
                "name": "Action",
                "kind": "action",
                "config": {},
                "definition_id": "def1",
            }
        ],
        "edges": [],
        "definitions": {"def1": definition},
        "pipelines": {},
        "_ids": ids,
    }


def test_the_references_of_the_nodes_after_the_asking_node_are_found() -> None:
    snapshot = _snapshot()
    ids = snapshot.pop("_ids")
    needed, variables = resume_block.references_needed(snapshot, "def1", ids["a"])
    assert needed == {ids["f"], ids["x"]}, (
        "Fetch and Extra are read after Ask; Ask itself is the answer"
    )
    assert variables == {"shared"}


def test_a_node_before_the_asking_node_does_not_count_for_the_references() -> None:
    snapshot = _snapshot()
    ids = snapshot.pop("_ids")
    snapshot["definitions"]["def1"]["nodes"][0]["config"] = {"text": "${node.Extra.output}"}
    needed, _ = resume_block.references_needed(snapshot, "def1", ids["a"])
    assert (
        ids["x"] in needed
    )  # Extra is referenced after Ask anyway; the reference inside Fetch (before Ask) adds nothing new
    snapshot["definitions"]["def1"]["nodes"][3]["config"] = {"text": "plain"}
    needed, variables = resume_block.references_needed(snapshot, "def1", ids["a"])
    assert needed == set() and variables == set()


def _context(**extra: Any) -> RunContext:
    context = RunContext({"card": {}})
    context.nodes["Fetch"] = {"id": "00000000-0000-4000-8000-000000000000", "name": "Fetch", "kind": "artifact",
                              "success": True, "outcome": "pass", "port": "pass", "exit_code": None,
                              "output": "x" * 50, "reason": None, "data": {"k": 1}, "attempts": 1,
                              "duration_ms": 3, "at": "t", **extra}  # fmt: skip
    context.vars = {"shared": "v", "unused": "u"}
    return context


def test_build_keeps_the_referenced_results_and_variables_and_refuses_only_what_nothing_keeps_whole() -> (
    None
):
    snapshot = _snapshot()
    ids = snapshot.pop("_ids")
    node_ = snapshot["definitions"]["def1"]["nodes"][1]
    block = resume_block.build(
        _context(),
        snapshot,
        pipeline_id="pipe1",
        stage_id="st1",
        action_id="act1",
        definition_id="def1",
        node=node_,
    )
    assert block["node_id"] == ids["a"] and block["action_id"] == "act1"
    assert list(block["references"]) == [ids["f"]], "only what ran and is referenced"
    assert block["vars"] == {"shared": "v"}
    big = _context(data={"blob": "y" * 30_000})
    trimmed = resume_block.build(
        big,
        snapshot,
        pipeline_id="pipe1",
        stage_id="st1",
        action_id="act1",
        definition_id="def1",
        node=node_,
    )
    entry = trimmed["references"][ids["f"]]
    assert entry["data"] == {"blob": "y" * 30_000} and "truncated" not in entry, (
        "a result of 30,000 characters is carried whole (it was cut at 20,000 before ADR-142 was applied to the carrying)"
    )
    snapshot["definitions"]["def1"]["nodes"][3]["config"] = {
        "text": " ".join(f"${{node.N{i}.output}}" for i in range(0, 60))
    }
    many = _context()
    for i in range(60):
        many.nodes[f"n{i}"] = {**many.nodes["Fetch"], "id": f"00000000-0000-4000-8000-0000000001{i:02d}",
                               "name": f"N{i}", "data": {"blob": "z" * 100_000}}  # fmt: skip
        snapshot["definitions"]["def1"]["nodes"].append(
            {
                "id": f"00000000-0000-4000-8000-0000000001{i:02d}",
                "name": f"N{i}",
                "kind": "artifact",
                "config": {},
            }
        )
    arguments: dict[str, Any] = {
        "pipeline_id": "pipe1",
        "stage_id": "st1",
        "action_id": "act1",
        "definition_id": "def1",
        "node": node_,
    }
    with pytest.raises(resume_block.ResumeError, match="KiB of earlier results"):
        # 6 MB of results and no execution that keeps them whole
        resume_block.build(many, snapshot, **arguments)
    block = resume_block.build(many, snapshot, execution_id="exec-1", **arguments)
    assert len(json.dumps(block).encode()) <= resume_block.TOTAL_MAX_BYTES, (
        "with the execution that keeps them whole the largest go by reference"
    )


def test_seed_puts_the_results_back_marked_restored_and_adds_the_answer() -> None:
    block = {
        "node_id": "00000000-0000-4000-8000-000000000001",
        "node_name": "Ask",
        "references": {"00000000-0000-4000-8000-000000000000": {"id": "00000000-0000-4000-8000-000000000000",
                       "name": "Fetch", "output": "seen", "outcome": "pass"}},
        "vars": {"shared": "v"},
    }  # fmt: skip
    context = RunContext({"card": {}})
    answer = resume_block.seed(context, block, approved=False, text="no", now="t")
    assert context.nodes["Fetch"]["restored"] is True and context.nodes["Fetch"]["output"] == "seen"
    assert context.nodes["Ask"]["output"] == "false" and context.nodes["Ask"]["data"] == {
        "approved": False,
        "text": "no",
    }
    assert context.vars == {"shared": "v"} and answer["id"] == block["node_id"]
    assert "restored" not in context.nodes["Ask"], "the answer is the node's own result"


# ── migration 0075 ─────────────────────────────────────────────────────


def test_migration_0075_adds_resume_and_decision_with_the_guard_views_installed(
    at_revision: Callable[[str], Path], unmigrated_settings: Settings
) -> None:
    db = at_revision("0074")
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO tasks (id, number, title, status, position, created_at, updated_at) "
            "VALUES ('t1', 1, 'Old', 'backlog', 0, '2026-01-01', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO task_comments (id, task_id, body, author_kind, author, kind, created_at, updated_at) "
            "VALUES ('c1', 't1', 'an old question', 'run', 'node', 'question', '2026-01-01', '2026-01-01')"
        )
        conn.execute("CREATE VIEW v_guard_artifacts AS SELECT id, status FROM tasks")
    command.upgrade(alembic_config(), "0075")
    with sqlite3.connect(db) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(task_comments)")}
        assert {"resume", "decision"} <= columns
        assert conn.execute(
            "SELECT resume, decision FROM task_comments WHERE id='c1'"
        ).fetchone() == (None, None)
    command.downgrade(alembic_config(), "0074")
    with sqlite3.connect(db) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(task_comments)")}
        assert "resume" not in columns and "decision" not in columns and "kind" in columns
        assert conn.execute("SELECT kind FROM task_comments WHERE id='c1'").fetchone() == (
            "question",
        )
