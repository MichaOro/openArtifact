"""Questions to the user (ADR-103): the Artifact node's *Ask the user* writes a comment of the kind ``question`` and the run ends there (ADR-150); a question is
open until an answer points at it. A question that has no block (written before ADR-150, see ``_asked``) is answered the old way: the answer is stored and a
NEW run starts at the chosen pipeline, stage and action without moving the card, and nothing is stored when that start is refused. The answer of a question
that carries a block is tested in tests/test_ask_the_user_waits.py. Migration 0074 adds ``kind`` and ``answers_id`` with the guard views installed."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from alembic import command
from openartifact import database
from openartifact.app import _create_app
from openartifact.config import Settings
from tests.helpers import (
    alembic_config,
    build_pipeline,
    make_task,
    slow_pipeline,
    wait_for_run,
)
from tests.test_execution_nodes import _definition, _use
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


def _ask_pipeline(api: TestClient, text: str = "Which way?", **config: Any) -> dict[str, Any]:
    """A pipeline whose only action is the Artifact node with *Ask the user*."""
    pipeline = build_pipeline(api, stages=1, name="Ask")
    _use(api, pipeline, _definition(api, "artifact", operation="Ask the user", text=text, **config))
    return pipeline


def _carry_pipeline(api: TestClient, name: str = "Carry on") -> dict[str, Any]:
    """A pipeline whose only action reads the comments of the card (what the run that carries on sees)."""
    pipeline = build_pipeline(api, stages=1, name=name)
    _use(api, pipeline, _definition(api, "artifact", operation="Get comments", limit=20))
    return pipeline


def _target(pipeline: dict[str, Any]) -> dict[str, str]:
    stage, action = pipeline["stages"][0]
    return {"pipeline": pipeline["id"], "stage": stage["id"], "action": action["id"]}


def _run(api: TestClient, task: dict[str, Any], pipeline: dict[str, Any], **body: Any) -> Any:
    return api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], **body})


def _asked(api: TestClient, text: str = "Which way?") -> tuple[dict[str, Any], dict[str, Any]]:
    """A card with one open question of the OLD form: a run of the ask pipeline wrote it and its block is taken away, as it was before ADR-150 (an open question
    in a database that was written then): the card and the question."""
    task = make_task(api)
    assert _run(api, task, _ask_pipeline(api, text)).status_code == 201
    wait_for_run(api, task, "done")
    (question,) = [c for c in _comments(api, task) if c["kind"] == "question"]
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as conn:
        conn.execute("UPDATE task_comments SET resume = NULL WHERE id = ?", (question["id"],))
    (question,) = [c for c in _comments(api, task) if c["kind"] == "question"]
    assert (question["approval"], question["continues"]) == (False, False)
    return task, question


def _comments(api: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = api.get(f"/api/tasks/{task['id']}/comments").json()
    return found


def _answer(
    api: TestClient,
    task: dict[str, Any],
    question: dict[str, Any],
    to: dict[str, str],
    **extra: Any,
) -> Any:
    url = f"/api/tasks/{task['id']}/questions/{question['id']}/answer"
    return api.post(url, json={"text": "Take the second way.", **to, **extra})


def _card(api: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    card: dict[str, Any] = api.get(f"/api/tasks/{task['id']}").json()
    return card


# ── the node ─────────────────────────────────────────────────────


def test_ask_the_user_writes_a_question_on_the_runs_card_and_the_run_ends_there(
    api: TestClient,
) -> None:
    task = make_task(api, "Review me")
    assert _run(api, task, _ask_pipeline(api, "Merge ${card.title}?")).status_code == 201
    run = wait_for_run(
        api, task, "done"
    )  # the run ends at the node as an ordinary finished run (ADR-150)
    (step,) = [r for r in run["node_results"] if r["kind"] == "artifact"]
    assert step["outcome"] == "pass" and step["output"].startswith("Question asked as")
    assert "Waiting for the answer" in (run["note"] or "")
    (question,) = _comments(api, task)
    assert question["kind"] == "question" and question["body"] == "Merge Review me?"
    assert (question["author_kind"], question["answered"], question["answers_id"]) == (
        "run",
        False,
        None,
    )
    assert _card(api, task)["open_questions"] == 1


def test_a_dry_run_skips_the_question_and_says_what_it_would_have_asked(api: TestClient) -> None:
    task = make_task(api)
    assert _run(api, task, _ask_pipeline(api, "Really?"), dry_run=True).status_code == 201
    run = wait_for_run(api, task, "done")
    (step,) = [r for r in run["node_results"] if r["kind"] == "artifact"]
    assert step["data"]["dry_run"] is True
    assert step["data"]["would_have"].startswith(
        "asked the user this question on the artifact (and the run would have ended there): Really?"
    )
    assert _comments(api, task) == [], "a dry run writes nothing"
    assert _card(api, task)["open_questions"] == 0


def test_an_empty_question_fails_the_node_like_an_empty_comment(api: TestClient) -> None:
    task = make_task(api)
    assert _run(api, task, _ask_pipeline(api, "   ")).status_code == 201
    run = wait_for_run(api, task, "failed")
    (step,) = [r for r in run["node_results"] if r["kind"] == "artifact"]
    assert "question is empty" in (step["reason"] or "")
    assert _comments(api, task) == []


# ── comment kinds and the open questions of a card ─────────────────────


def test_a_normal_comment_is_a_comment_and_a_question_is_open_until_it_is_answered(
    api: TestClient,
) -> None:
    task, question = _asked(api)
    api.post(f"/api/tasks/{task['id']}/comments", json={"body": "just a note"}).raise_for_status()
    kinds = [c["kind"] for c in _comments(api, task)]
    assert kinds == ["question", "comment"]
    other = make_task(api, "No questions here")
    assert _card(api, task)["open_questions"] == 1 and _card(api, other)["open_questions"] == 0
    listed = api.get("/api/tasks", params={"open_questions": True})
    assert [t["id"] for t in listed.json()] == [task["id"]]
    assert listed.headers["X-Total-Count"] == "1"
    assert [t["id"] for t in api.get("/api/v1/artifacts?open_questions=true").json()] == [
        task["id"]
    ]
    assert _answer(api, task, question, _target(_carry_pipeline(api))).status_code == 201
    assert _card(api, task)["open_questions"] == 0
    assert api.get("/api/tasks", params={"open_questions": True}).json() == []


def test_the_count_of_open_questions_is_one_grouped_query_not_one_per_card(
    api: TestClient,
) -> None:
    def statements() -> int:
        seen: list[str] = []

        def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
            seen.append(statement)

        sync = database._engine.sync_engine  # type: ignore[union-attr]
        event.listen(sync, "before_cursor_execute", count)
        try:
            assert api.get("/api/tasks").status_code == 200
        finally:
            event.remove(sync, "before_cursor_execute", count)
        return len(seen)

    pipeline = _ask_pipeline(api)
    for n in range(3):
        task = make_task(api, f"c{n}")
        assert _run(api, task, pipeline).status_code == 201
        wait_for_run(api, task, "done")
    few = statements()
    for n in range(3, 12):
        task = make_task(api, f"c{n}")
        assert _run(api, task, pipeline).status_code == 201
        wait_for_run(api, task, "done")
    assert statements() == few, "more cards with questions, the same number of statements"


def test_a_question_publishes_the_new_count_and_cannot_be_deleted(api: TestClient) -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    bus = api.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish

    def spy(event_type: str, data: dict[str, Any]) -> Any:
        events.append((event_type, data))
        return original(event_type, data)

    bus.publish = spy
    task, question = _asked(api)
    assert ("task.questions", {"task_id": task["id"], "open_questions": 1}) in events
    # a question was written by a node and belongs to the history: it cannot be deleted any more (ADR-055 addendum, 2026-11-28)
    refused = api.delete(f"/api/tasks/{task['id']}/comments/{question['id']}")
    assert refused.status_code == 403
    assert refused.json()["code"] == "not_deletable"
    assert _card(api, task)["open_questions"] == 1


# ── answering ───────────────────────────────────────────────────────


def test_the_answer_is_stored_and_a_new_run_starts_there_and_the_card_stays_where_it_is(
    api: TestClient,
) -> None:
    task, question = _asked(api)
    before = _card(api, task)
    carry = _carry_pipeline(api)
    answered = _answer(api, task, question, _target(carry))
    assert answered.status_code == 201, answered.text
    body = answered.json()
    assert body["comment"]["kind"] == "answer" and body["comment"]["answers_id"] == question["id"]
    assert body["comment"]["body"] == "Take the second way."
    assert body["run"]["pipeline_id"] == carry["id"] and body["run"]["status"] == "running"
    run = wait_for_run(api, task, "done", lambda r: r["pipeline_id"] == carry["id"])
    after = _card(api, task)
    for key in ("status", "position", "pipeline_id", "stage_id", "action_id", "title"):
        assert after[key] == before[key], f"the card keeps its {key}"
    (step,) = [r for r in run["node_results"] if r["kind"] == "artifact"]
    texts = [(c["type"], c["body"]) for c in step["data"]["comments"]]
    assert ("question", "Which way?") in texts and ("answer", "Take the second way.") in texts, (
        "the run that carries on reads the answer as a comment of the card"
    )
    again = {c["id"]: c for c in _comments(api, task)}
    assert again[question["id"]]["answered"] is True
    assert again[question["id"]]["answer_id"] == body["comment"]["id"]
    executions = api.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    assert len(executions) == 2


def test_a_second_answer_is_refused_and_a_comment_that_is_no_question_cannot_be_answered(
    api: TestClient,
) -> None:
    task, question = _asked(api)
    target = _target(_carry_pipeline(api))
    assert _answer(api, task, question, target).status_code == 201
    wait_for_run(api, task, "done", lambda r: r["pipeline_id"] == target["pipeline"])
    second = _answer(api, task, question, target)
    assert second.status_code == 409 and "already answered" in second.json()["detail"]
    note = api.post(f"/api/tasks/{task['id']}/comments", json={"body": "a note"}).json()
    not_a_question = _answer(api, task, note, target)
    assert not_a_question.status_code == 422
    assert "not a question" in not_a_question.json()["detail"]
    assert _answer(api, task, {"id": "nope"}, target).status_code == 404


def test_the_three_pickers_are_required_and_must_fit_together(api: TestClient) -> None:
    task, question = _asked(api)
    carry, other = _carry_pipeline(api), _carry_pipeline(api, "Other")
    url = f"/api/tasks/{task['id']}/questions/{question['id']}/answer"
    assert api.post(url, json={"text": "x", **_target(carry), "action": ""}).status_code == 422
    assert api.post(url, json={"text": "x", "pipeline": carry["id"]}).status_code == 422
    assert api.post(url, json={"text": "  ", **_target(carry)}).status_code == 422
    wrong_stage = {**_target(carry), "stage": _target(other)["stage"]}
    refused = _answer(api, task, question, wrong_stage)
    assert refused.status_code == 422 and "Unknown stage" in refused.json()["detail"]
    by_name = {"pipeline": "carry on", "stage": "Stage 1", "action": _target(carry)["action"]}
    assert _answer(api, task, question, by_name).status_code == 201, "a name works like an id"


def test_an_answer_at_the_limit_is_queued_with_the_answer_stored_and_202(api: TestClient) -> None:
    """The limit of parallel executions no longer refuses the answer (ADR-129): it stands on the card and the run it starts waits."""
    task, question = _asked(api)
    target = _target(_carry_pipeline(api))
    other = make_task(api, "busy")
    assert _run(api, other, slow_pipeline(api, stage_name="S{}")).status_code == 201
    wait_for_run(api, other, "running")
    api.put("/api/settings/personal", json={"max_parallel_executions": 1}).raise_for_status()
    queued = _answer(api, task, question, target)
    assert queued.status_code == 202, queued.text
    assert (
        queued.json()["run"]["status"] == "queued" and queued.json()["run"]["queue_position"] == 1
    )
    assert [c["kind"] for c in _comments(api, task)] == ["question", "answer"]
    api.post(f"/api/tasks/{other['id']}/run/stop").raise_for_status()


@pytest.mark.parametrize("why", ["archived", "running", "stopped"])
def test_a_start_that_would_be_refused_stores_no_answer(api: TestClient, why: str) -> None:
    task, question = _asked(api)
    target = _target(_carry_pipeline(api))
    expected = 409
    if why == "archived":
        api.post(f"/api/tasks/{task['id']}/archive").raise_for_status()
    elif why == "running":
        hold = slow_pipeline(api)
        assert _run(api, task, hold).status_code == 201
        wait_for_run(api, task, "running")
    else:
        api.put("/api/settings/personal", json={"show_stop_switch": True}).raise_for_status()
        api.put("/api/settings/stop", json={"active": True}).raise_for_status()
    refused = _answer(api, task, question, target)
    assert refused.status_code == expected, refused.text
    if why == "archived":
        found = api.get(f"/api/tasks/{task['id']}/comments").json()
    else:
        found = _comments(api, task)
    assert [c["kind"] for c in found] == ["question"], "nothing was stored"
    assert found[0]["answered"] is False
    if why == "running":
        assert api.get(f"/api/tasks/{task['id']}/comments").json()[0]["answered"] is False


def test_an_archived_card_cannot_get_a_question(api: TestClient) -> None:
    task = make_task(api)
    api.post(f"/api/tasks/{task['id']}/archive").raise_for_status()
    pipeline = _ask_pipeline(api)
    refused = _run(api, task, pipeline)
    assert refused.status_code == 409 and refused.json()["detail"] == "archived"


# ── the other ways in: the integration API and MCP ──────────────────────


def test_the_integration_api_answers_as_its_own_channel_and_mcp_cannot_answer(
    api: TestClient,
) -> None:
    task, question = _asked(api)
    carry = _carry_pipeline(api)
    via_v1 = api.post(
        f"/api/v1/artifacts/{task['number']}/questions/{question['id']}/answer",
        json={"text": "from the API", **_target(carry), "author": "ci-bot"},
    )
    assert via_v1.status_code == 201, via_v1.text
    assert via_v1.json()["comment"]["author_kind"] == "api"
    wait_for_run(api, task, "done", lambda r: r["pipeline_id"] == carry["id"])
    runs = api.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    assert runs[0]["started_by"] == "api"

    second_task, second = _asked(api, "And now?")
    listed = _tool(api, "list_open_questions")
    assert "And now?" in _text(listed) and str(second["id"]) in _text(listed)
    # ADR-110, owner's decision of 2026-11-28 ("Ein MCP kann dies nicht"): MCP reads the open questions but has no tool to answer one; this
    # replaced the earlier expectation (ADR-103) that an MCP client answers as its own channel
    answered = _tool(
        api,
        "answer_question",
        artifact=str(second_task["number"]),
        question_id=second["id"],
        text="from MCP",
        pipeline="Carry on",
        stage="Stage 1",
        action=_target(carry)["action"],
    )
    assert answered.get("isError"), answered
    assert [(c["kind"], c["answered"]) for c in _comments(api, second_task)] == [
        ("question", False)
    ]


# ── migration 0074 ───────────────────────────────────────────────────


def test_migration_0074_adds_kind_and_answers_id_with_the_guard_views_installed(
    at_revision: Callable[[str], Path], unmigrated_settings: Settings
) -> None:
    db = at_revision("0073")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            "INSERT INTO tasks (id, number, title, status, position, created_at, updated_at) "
            "VALUES ('t1', 1, 'Old', 'backlog', 0, '2026-01-01', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO task_comments (id, task_id, body, author_kind, author, created_at, updated_at) "
            "VALUES ('c1', 't1', 'an old comment', 'user', 'You', '2026-01-01', '2026-01-01')"
        )
        conn.execute("CREATE VIEW v_guard_artifacts AS SELECT id, status FROM tasks")
    command.upgrade(alembic_config(), "0074")
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT kind, answers_id FROM task_comments WHERE id = 'c1'"
        ).fetchone() == ("comment", None), "every comment of before is a normal comment"
        leftover = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
        assert not leftover & set(GUARD_VIEWS), "the guard views are made again at the next start"
    command.downgrade(alembic_config(), "0073")
    with sqlite3.connect(db) as conn:
        assert {"kind", "answers_id"}.isdisjoint(
            {r[1] for r in conn.execute("PRAGMA table_info(task_comments)")}
        )
        assert conn.execute("SELECT COUNT(*) FROM task_comments").fetchone() == (1,)
