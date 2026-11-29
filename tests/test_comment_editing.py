"""Who may change the text of a comment (ADR-055 addendum, 2026-11-28): only whoever wrote it. An answer and a question never; a comment written by
a run, the system or another channel is not the browser user's to edit. The server decides (403 ``not_editable``) and says so on every read
(``editable``), so the interface never guesses."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from openartifact.comments.schemas import (
    ANSWER_NOT_EDITABLE,
    FOREIGN_NOT_EDITABLE,
    QUESTION_NOT_EDITABLE,
    Author,
    edit_refusal,
)
from openartifact.config import Settings
from tests.helpers import make_task


def _insert(
    settings: Settings,
    task_id: str,
    body: str,
    author_kind: str,
    author: str,
    kind: str = "comment",
    answers_id: str | None = None,
) -> str:
    """A comment written the way another way in writes it (a run, a token, the answer window): straight into the table."""
    comment_id = str(uuid.uuid4())
    now = datetime.now(UTC).isoformat(sep=" ")
    with sqlite3.connect(settings.database_url.split("///", 1)[1]) as conn:
        conn.execute(
            "INSERT INTO task_comments (id, task_id, body, author_kind, author, created_at, updated_at, kind, answers_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (comment_id, task_id, body, author_kind, author, now, now, kind, answers_id),
        )
    return comment_id


def _body(settings: Settings, comment_id: str) -> str:
    with sqlite3.connect(settings.database_url.split("///", 1)[1]) as conn:
        row = conn.execute("SELECT body FROM task_comments WHERE id = ?", (comment_id,)).fetchone()
    return str(row[0])


def test_the_rule_in_one_place_each_case_with_its_own_message() -> None:
    me, bot = Author("user", "You"), Author("api", "bot")
    assert edit_refusal("comment", "user", "You", me) is None
    assert edit_refusal("comment", "api", "bot", bot) is None
    assert edit_refusal("comment", "api", "bot", Author("api", "other-bot")) == FOREIGN_NOT_EDITABLE
    assert edit_refusal("comment", "api", "bot", me) == FOREIGN_NOT_EDITABLE
    assert edit_refusal("comment", "run", "Ask node", me) == FOREIGN_NOT_EDITABLE
    # the same name on another kind of author is not the same author
    assert edit_refusal("comment", "mcp", "You", me) == FOREIGN_NOT_EDITABLE
    # an answer and a question are never edited, not even by the one who wrote them
    assert edit_refusal("answer", "user", "You", me) == ANSWER_NOT_EDITABLE
    assert (
        edit_refusal("question", "run", "Ask node", Author("run", "Ask node"))
        == QUESTION_NOT_EDITABLE
    )


def test_the_browser_edits_its_own_comment_and_nothing_else(
    client: TestClient, migrated_settings: Settings
) -> None:
    task = make_task(client)
    url = f"/api/tasks/{task['id']}/comments"
    mine = client.post(url, json={"body": "mine"}).json()
    assert mine["editable"] is True  # the writer may change it
    foreign = {
        "by a run": _insert(migrated_settings, task["id"], "from a node", "run", "Ask node"),
        "by a token": _insert(migrated_settings, task["id"], "from an agent", "api", "bot"),
        "by the system": _insert(
            migrated_settings, task["id"], "from the system", "system", "retention rule"
        ),
    }
    question = _insert(migrated_settings, task["id"], "Apply it?", "run", "Ask node", "question")
    answer = _insert(migrated_settings, task["id"], "Yes", "user", "You", "answer", question)
    listed = {c["id"]: c for c in client.get(url).json()}
    assert listed[mine["id"]]["editable"] is True
    for comment_id in [*foreign.values(), question, answer]:
        assert listed[comment_id]["editable"] is False, listed[comment_id]

    changed = client.patch(f"{url}/{mine['id']}", json={"body": "mine, changed"})
    assert changed.status_code == 200
    assert (changed.json()["body"], changed.json()["editable"]) == ("mine, changed", True)

    expected = {
        **{comment_id: FOREIGN_NOT_EDITABLE for comment_id in foreign.values()},
        question: QUESTION_NOT_EDITABLE,
        answer: ANSWER_NOT_EDITABLE,  # even the one who wrote the answer cannot change it
    }
    for comment_id, message in expected.items():
        refused = client.patch(f"{url}/{comment_id}", json={"body": "rewritten"})
        assert refused.status_code == 403, comment_id
        assert refused.json()["detail"] == message
        assert refused.json()["code"] == "not_editable"
        assert _body(migrated_settings, comment_id) != "rewritten"  # the comment is unchanged


def test_only_your_own_comments_can_be_deleted_an_answer_and_a_question_never(
    client: TestClient, migrated_settings: Settings
) -> None:
    """Deleting follows the rule of editing (ADR-055 addendum): the writer's own comments; an answer is part of the history, locked."""
    task = make_task(client)
    url = f"/api/tasks/{task['id']}/comments"
    mine = client.post(url, json={"body": "mine"}).json()["id"]
    node = _insert(migrated_settings, task["id"], "from a node", "run", "Ask node")
    refused = client.delete(f"{url}/{node}")
    assert refused.status_code == 403
    assert refused.json()["code"] == "not_deletable"
    assert "your own" in refused.json()["detail"]
    assert client.get(url).json()
    assert any(c["id"] == node for c in client.get(url).json())  # it is still there
    shown = {c["id"]: c for c in client.get(url).json()}
    assert shown[mine]["deletable"] is True and shown[node]["deletable"] is False
    assert client.delete(f"{url}/{mine}").status_code == 204


def test_the_event_for_the_browser_says_whether_the_browser_may_edit(
    client: TestClient, published: list[tuple[str, dict[str, object]]]
) -> None:
    task = make_task(client)
    url = f"/api/tasks/{task['id']}/comments"
    client.post(url, json={"body": "mine"})
    created = [data for event, data in published if event == "comment.created"]
    assert created
    assert created[-1]["editable"] is True
