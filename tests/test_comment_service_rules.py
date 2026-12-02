"""The rules of the comment service that the card's questions rest on (ADR-103, ADR-105): what a comment may be, one answer per question,
a question that can be taken away without a trace, and who may read which block. Asked of the service itself, with the events it publishes."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.comments.schemas import BROWSER, Author
from openartifact.comments.service import CommentService
from openartifact.exceptions import ArtifactError
from tests.helpers import make_task

RUN = Author("run", "Flow", "exec-1")


def _service(client: TestClient) -> CommentService:
    service: CommentService = client.app.state.comments  # type: ignore[attr-defined]
    return service


def _call[T](client: TestClient, work: Callable[[CommentService], Coroutine[Any, Any, T]]) -> T:
    assert client.portal is not None
    result: T = client.portal.call(lambda: work(_service(client)))
    return result


def _events(client: TestClient) -> list[tuple[str, Any]]:
    """The events the service publishes from now on, as (name, data)."""
    seen: list[tuple[str, Any]] = []
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish

    def publish(name: str, data: Any = None) -> Any:
        seen.append((name, data))
        return original(name, data)

    bus.publish = publish
    return seen


def test_a_comment_is_a_comment_a_question_or_an_answer_to_a_question(client: TestClient) -> None:
    task = make_task(client)
    with pytest.raises(ArtifactError, match=r"^kind is comment, question or answer") as caught:
        _call(client, lambda s: s.add(task["id"], "x", RUN, kind="note"))
    assert caught.value.status == 422
    with pytest.raises(
        ArtifactError, match=r"^kind is comment, question or answer \(with its question\)$"
    ):
        _call(client, lambda s: s.add(task["id"], "x", BROWSER, kind="answer"))


def test_a_question_has_one_answer_and_a_second_is_refused_with_the_code_answered(
    client: TestClient,
) -> None:
    task = make_task(client)
    question = _call(client, lambda s: s.add(task["id"], "Which?", RUN, kind="question"))
    first = _call(
        client,
        lambda s: s.add(task["id"], "This one", BROWSER, kind="answer", answers_id=question.id),
    )
    assert first.answers_id == question.id
    with pytest.raises(ArtifactError, match=r"^The question is already answered$") as caught:
        _call(
            client,
            lambda s: s.add(task["id"], "Or that", BROWSER, kind="answer", answers_id=question.id),
        )
    assert (caught.value.status, caught.value.code) == (409, "answered")
    assert [c.kind for c in _call(client, lambda s: s.comments(task["id"]))] == [
        "question",
        "answer",
    ]


def test_only_a_question_of_the_card_can_be_read_as_a_question(client: TestClient) -> None:
    task, other = make_task(client, "One"), make_task(client, "Two")
    note = _call(client, lambda s: s.add(task["id"], "Plain", BROWSER))
    question = _call(client, lambda s: s.add(task["id"], "Which?", RUN, kind="question"))
    assert _call(client, lambda s: s.question(task["id"], question.id)).id == question.id
    with pytest.raises(ArtifactError, match=r"^That comment is not a question$") as caught:
        _call(client, lambda s: s.question(task["id"], note.id))
    assert caught.value.status == 422
    for ref, comment_id in ((other["id"], question.id), (task["id"], "no-such-comment")):
        with pytest.raises(ArtifactError, match=r"^Comment not found$") as caught:
            _call(client, lambda s, r=ref, c=comment_id: s.question(r, c))  # type: ignore[misc]
        assert caught.value.status == 404


def test_the_block_of_a_yes_no_question_is_kept_for_the_application_and_never_for_a_plain_comment(
    client: TestClient,
) -> None:
    task, other = make_task(client, "One"), make_task(client, "Two")
    block = {"v": 1, "node_id": "ask"}
    approval = _call(
        client, lambda s: s.add(task["id"], "Ship?", RUN, kind="question", resume=block)
    )
    plain = _call(
        client, lambda s: s.add(task["id"], "Hi", BROWSER, resume=block)
    )  # the block is for a question only
    assert approval.approval is True
    assert _call(client, lambda s: s.resume_of(task["id"], approval.id)) == block
    assert _call(client, lambda s: s.resume_of(task["id"], plain.id)) is None
    with pytest.raises(ArtifactError, match=r"^Comment not found$"):
        _call(client, lambda s: s.resume_of(other["id"], approval.id))
    with pytest.raises(ArtifactError, match=r"^Comment not found$"):
        _call(client, lambda s: s.resume_of(task["id"], "no-such-comment"))


def test_a_discarded_question_leaves_no_trace_and_the_count_of_open_questions_falls(
    client: TestClient,
) -> None:
    task = make_task(client)
    question = _call(client, lambda s: s.add(task["id"], "Which?", RUN, kind="question"))
    seen = _events(client)
    _call(client, lambda s: s.discard(task["id"], question.id))
    assert _call(client, lambda s: s.comments(task["id"])) == []
    assert [name for name, _ in seen] == ["comment.deleted", "task.questions"]
    assert seen[1][1] == {"task_id": task["id"], "open_questions": 0}
    kinds = [a["kind"] for a in client.get(f"/api/tasks/{task['id']}/activity").json()["items"]]
    assert (
        "comment" not in kinds and "comment_deleted" not in kinds
    )  # not even a note that it was deleted
    _call(
        client, lambda s: s.discard(task["id"], question.id)
    )  # a comment that is gone is no error
    assert len(seen) == 2  # and says nothing


def test_discarding_a_plain_comment_does_not_touch_the_count_of_questions(
    client: TestClient,
) -> None:
    task = make_task(client)
    note = _call(client, lambda s: s.add(task["id"], "Plain", BROWSER))
    seen = _events(client)
    _call(client, lambda s: s.discard(task["id"], note.id))
    assert [name for name, _ in seen] == ["comment.deleted"]


def test_a_question_cannot_be_deleted_by_anyone_but_the_application_itself(
    client: TestClient,
) -> None:
    task = make_task(client)
    question = _call(client, lambda s: s.add(task["id"], "Which?", RUN, kind="question"))
    with pytest.raises(ArtifactError, match=r"question") as caught:
        _call(client, lambda s: s.delete(task["id"], question.id, BROWSER))
    assert (caught.value.status, caught.value.code) == (403, "not_deletable")
    seen = _events(client)
    _call(
        client, lambda s: s.delete(task["id"], question.id)
    )  # the application's own (SYSTEM) is not refused
    assert [name for name, _ in seen] == ["comment.deleted", "activity.created", "task.questions"]
