"""The copies of the queue in memory: ``QueueMirror`` works without an engine or a session and follows the database at the wake-ups.

Part of the tests of who owns which state of the run engine: each state that mirrors the database has one owner, and ``RunEngine`` reaches it
only through that owner."""

from __future__ import annotations

import ast
import asyncio
import inspect
import sys
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import queue as run_queue
from openartifact.engine import queue_mirror, runner
from openartifact.exceptions import ArtifactError
from openartifact.models import RunStatus
from tests.engine_owner_support import (
    HEADERS,
    TOKEN,
    _asynchronous_methods,
    _engine,
)


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


class _ReadingSession:
    """A session of the engine whose reads run ``meanwhile`` after the database answered, before the caller sees the answer."""

    def __init__(self, inner: AsyncSession, meanwhile: Any) -> None:
        self._inner = inner
        self._meanwhile = meanwhile

    async def __aenter__(self) -> Any:
        session = await self._inner.__aenter__()
        execute = session.execute

        async def reading(*args: Any, **kwargs: Any) -> Any:
            result = await execute(*args, **kwargs)
            self._meanwhile()
            return result

        session.execute = reading  # type: ignore[method-assign]
        return session

    async def __aexit__(self, *exc: Any) -> Any:
        return await self._inner.__aexit__(*exc)


def test_anyone_waits_looks_at_the_queued_and_the_waiting_cards_only() -> None:
    mirror = run_queue.QueueMirror()
    assert mirror.queued == {} and mirror.queuing == set() and mirror.waiting == {}
    assert mirror.anyone_waits() is False
    mirror.queuing.add("being-queued")
    assert (
        mirror.anyone_waits() is False
    )  # a start that is being written into the queue is not counted
    mirror.queuing.discard("being-queued")
    mirror.queued["queued"] = "e-queued"
    assert mirror.anyone_waits() is True
    del mirror.queued["queued"]
    mirror.waiting["waiting"] = "e-waiting"
    assert mirror.anyone_waits() is True
    del mirror.waiting["waiting"]
    assert mirror.anyone_waits() is False


def test_is_waiting_and_is_queued_name_the_container_a_card_is_in() -> None:
    mirror = run_queue.QueueMirror()
    mirror.queued["queued"] = "e1"
    mirror.queuing.add("being-queued")
    mirror.waiting["waiting"] = "e2"
    assert [mirror.is_waiting(card) for card in ("queued", "being-queued", "waiting", "none")] == [
        False,
        False,
        True,
        False,
    ]
    assert [mirror.is_queued(card) for card in ("queued", "being-queued", "waiting", "none")] == [
        True,
        True,
        False,
        False,
    ]


def test_reconcile_takes_the_database_and_keeps_what_was_added_after_the_note() -> None:
    mirror = run_queue.QueueMirror()
    mirror.queued.update({"gone": "e-gone", "moved": "e-moved", "kept": "e-old"})
    mirror.waiting.update({"gone-waiting": "e-gw"})
    mirror.queuing.add("being-queued")
    before = mirror.keys()
    mirror.queued["late"] = "e-late"  # added while the database was read
    mirror.waiting["late-waiting"] = "e-late-waiting"
    found = {
        "kept": ("e-new", "queued"),  # found again, with another execution
        "moved": ("e-moved", "waiting"),  # the database has it waiting now
        "fresh": ("e-fresh", "queued"),  # in the database only
    }
    mirror.reconcile(before, found)
    assert mirror.queued == {"kept": "e-new", "late": "e-late", "fresh": "e-fresh"}
    assert mirror.waiting == {"late-waiting": "e-late-waiting", "moved": "e-moved"}
    assert mirror.queuing == {"being-queued"}  # never touched


def test_the_note_of_the_mirror_is_a_snapshot() -> None:
    mirror = run_queue.QueueMirror()
    mirror.queued["a"] = "e-a"
    mirror.waiting["w"] = "e-w"
    before = mirror.keys()
    mirror.queued["b"] = "e-b"
    del mirror.queued["a"]
    mirror.waiting.clear()
    assert [set(keys) for keys in before] == [{"a"}, {"w"}]  # not a view of the containers


def test_the_queue_mirror_is_synchronous() -> None:
    assert inspect.iscoroutinefunction(run_queue.QueueMirror.__init__) is False
    assert inspect.iscoroutinefunction(run_queue.QueueMirror.anyone_waits) is False
    assert inspect.iscoroutinefunction(run_queue.QueueMirror.is_waiting) is False
    assert inspect.iscoroutinefunction(run_queue.QueueMirror.is_queued) is False
    assert inspect.iscoroutinefunction(run_queue.QueueMirror.keys) is False
    assert inspect.iscoroutinefunction(run_queue.QueueMirror.reconcile) is False
    assert (
        _asynchronous_methods(run_queue.QueueMirror) == []
    )  # no method, new ones included, that could hide an await
    for name in (
        "begin_queuing",
        "end_queuing",
        "note_queued",
        "drop_queued",
        "drop_waiting",
        "drop_all_queued",
    ):
        assert inspect.iscoroutinefunction(getattr(run_queue.QueueMirror, name)) is False, name


def test_the_queue_mirror_opens_no_session_and_awaits_nothing() -> None:
    tree = ast.parse(Path(inspect.getfile(queue_mirror)).read_text(encoding="utf-8"))
    mirror = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "QueueMirror"
    )
    found = [
        type(node).__name__
        for node in ast.walk(mirror)
        if isinstance(
            node, ast.Await | ast.AsyncFunctionDef | ast.AsyncWith | ast.AsyncFor | ast.Yield
        )
    ]
    assert found == []
    names = {node.id for node in ast.walk(mirror) if isinstance(node, ast.Name)}
    assert "session" not in names and "AsyncSession" not in names


def test_the_engine_holds_the_queue_copies_in_its_mirror_and_the_admission_reads_the_same_ones(
    api: TestClient,
) -> None:
    engine = _engine(api)
    mirror = engine._queue_mirror
    assert isinstance(mirror, run_queue.QueueMirror)
    assert engine._admission.queue_mirror is mirror
    assert engine._queue_mirror.queued is engine._admission.queue_mirror.queued
    assert engine._queue_mirror.waiting is engine._admission.queue_mirror.waiting
    mirror.queued["owner-test"] = "e1"
    assert (
        engine._admission.queue_mirror.queued["owner-test"] == "e1"
    )  # a change at the owner is seen by the decisions
    del mirror.queued["owner-test"]


@pytest.mark.parametrize("container", ["queued", "waiting"])
def test_a_card_in_the_mirror_makes_a_new_start_wait(api: TestClient, container: str) -> None:
    engine = _engine(api)
    mirror = engine._queue_mirror
    assert engine._admission.has_room() is True
    assert engine._must_wait() is False
    getattr(mirror, container)["owner-test"] = "e1"
    try:
        assert engine._admission.has_room() is True  # the places are free
        assert engine._must_wait() is True  # but somebody waits already
    finally:
        getattr(mirror, container).pop("owner-test", None)
    assert engine._must_wait() is False
    mirror.queuing.add("owner-test")
    try:
        assert engine._must_wait() is False  # a start being queued does not make others wait
    finally:
        mirror.queuing.discard("owner-test")


def test_check_can_start_refuses_a_card_the_mirror_holds(api: TestClient) -> None:
    engine = _engine(api)
    mirror = engine._queue_mirror
    engine.check_can_start("owner-test")  # in no container: no answer
    answers: list[tuple[int, str, str | None]] = []

    def refusal() -> tuple[int, str, str | None]:
        with pytest.raises(ArtifactError) as refused:
            engine.check_can_start("owner-test")
        return refused.value.status, refused.value.message, refused.value.code

    mirror.waiting["owner-test"] = "e1"
    try:
        answers.append(refusal())
    finally:
        mirror.waiting.clear()
    mirror.queued["owner-test"] = "e1"
    try:
        answers.append(refusal())
    finally:
        mirror.queued.clear()
    mirror.queuing.add("owner-test")
    try:
        answers.append(refusal())
    finally:
        mirror.queuing.clear()
    assert answers == [
        (409, "The artifact is already being processed", None),
        (409, "The artifact is already queued", runner.QUEUED_CODE),
        (409, "The artifact is already queued", runner.QUEUED_CODE),
    ]
    engine.check_can_start("owner-test")


def test_a_card_queued_while_the_queue_is_read_stays_and_a_card_gone_from_the_database_goes(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    mirror = engine._queue_mirror
    real_session = engine._session
    reads: list[dict[str, str]] = []
    mine: list[asyncio.Task[Any] | None] = []

    def meanwhile() -> None:
        if asyncio.current_task() not in mine:
            return  # a read of another task of the application
        reads.append(dict(mirror.queued))
        mirror.queued["late"] = (
            "e-late"  # a start committed its queue row while the read was in flight
        )

    monkeypatch.setattr(engine, "_session", lambda: _ReadingSession(real_session(), meanwhile))

    async def sync() -> None:
        mine.append(asyncio.current_task())
        async with engine._waker.lock:  # no wake-up of the application runs its own read meanwhile
            mirror.queued["gone"] = "e-gone"
            mirror.waiting["gone-waiting"] = "e-gone-waiting"
            mirror.queuing.add("being-queued")
            await engine._waker.sync_queued()

    assert api.portal is not None
    try:
        api.portal.call(sync)
        assert reads == [{"gone": "e-gone"}]  # the hook ran once, inside the read
        assert mirror.queued == {"late": "e-late"}  # noted before: gone; added meanwhile: stays
        assert mirror.waiting == {}
        assert mirror.queuing == {"being-queued"}
    finally:
        mirror.queued.clear()
        mirror.waiting.clear()
        mirror.queuing.clear()


def test_the_queue_mirror_marks_a_start_that_is_being_queued_until_its_row_is_committed() -> None:
    mirror = run_queue.QueueMirror()
    mirror.begin_queuing("card")
    assert mirror.queuing == {"card"} and mirror.is_queued("card") is True
    assert (
        mirror.anyone_waits() is False
    )  # a start being queued is not counted among those that wait
    mirror.end_queuing("card")
    assert mirror.queuing == set() and mirror.is_queued("card") is False
    mirror.end_queuing("card")  # a mark that is gone is not an error
    assert mirror.queuing == set()


def test_the_queue_mirror_notes_a_queued_card_and_drops_it_with_the_answer_whether_it_was_there() -> (
    None
):
    mirror = run_queue.QueueMirror()
    queued = mirror.queued
    mirror.note_queued("card", "e1")
    assert queued is mirror.queued and queued == {"card": "e1"}
    mirror.note_queued("card", "e2")  # a second note of the card is the newer execution
    assert mirror.queued == {"card": "e2"}
    mirror.note_queued("other", "e3")
    assert mirror.drop_queued("card") is True
    assert mirror.queued == {"other": "e3"}
    assert mirror.drop_queued("card") is False  # it was not there
    assert mirror.drop_queued("never") is False
    assert mirror.queued == {"other": "e3"}


def test_the_queue_mirror_drops_a_waiting_run_with_the_answer_whether_it_was_there() -> None:
    mirror = run_queue.QueueMirror()
    mirror.waiting.update({"card": "e1", "other": "e2"})
    mirror.queued["card"] = "e9"  # the other copy is not touched
    assert mirror.drop_waiting("card") is True
    assert mirror.waiting == {"other": "e2"} and mirror.queued == {"card": "e9"}
    assert mirror.drop_waiting("card") is False
    assert mirror.drop_waiting("never") is False
    assert mirror.waiting == {"other": "e2"}


def test_the_queue_mirror_answers_true_for_a_card_whose_noted_execution_is_an_empty_text() -> None:
    mirror = run_queue.QueueMirror()
    mirror.queued["card"] = ""
    mirror.waiting["card"] = ""
    assert (
        mirror.drop_queued("card") is True
    )  # whether the card was noted, not whether its value is
    assert mirror.drop_waiting("card") is True


def test_the_mirror_says_whether_a_run_waits_mid_pipeline_and_not_whether_a_start_waits() -> None:
    mirror = run_queue.QueueMirror()
    assert mirror.anyone_waits_mid_pipeline() is False
    mirror.note_queued("q", "e1")
    mirror.begin_queuing("b")
    assert (
        mirror.anyone_waits_mid_pipeline() is False
    )  # a queued start and a start being queued are no run that waits
    mirror.note_waiting("w", "e2")
    assert mirror.anyone_waits_mid_pipeline() is True
    mirror.drop_waiting("w")
    assert mirror.anyone_waits_mid_pipeline() is False


def test_note_waiting_notes_the_run_of_the_card_and_drop_waiting_takes_it_away() -> None:
    mirror = run_queue.QueueMirror()
    mirror.note_waiting("c", "e1")
    assert mirror.waiting == {"c": "e1"} and mirror.queued == {} and mirror.queuing == set()
    assert mirror.is_waiting("c") is True and mirror.anyone_waits() is True
    mirror.note_waiting("c", "e2")  # a later run of the card replaces the note
    assert mirror.waiting == {"c": "e2"}
    assert mirror.drop_waiting("c") is True
    assert mirror.waiting == {} and mirror.anyone_waits() is False
    assert mirror.drop_waiting("c") is False


def test_the_queue_mirror_drops_every_queued_card_in_place_and_nothing_else() -> None:
    mirror = run_queue.QueueMirror()
    queued = mirror.queued
    mirror.queued.update({"a": "e1", "b": "e2"})
    mirror.queuing.add("c")
    mirror.waiting["d"] = "e3"
    mirror.drop_all_queued()
    assert mirror.queued is queued and queued == {}  # the same container, emptied
    assert mirror.queuing == {"c"} and mirror.waiting == {"d": "e3"}
    mirror.drop_all_queued()  # nothing queued: nothing happens
    assert queued == {}


def test_the_queue_mirror_module_imports_only_the_standard_library() -> None:
    tree = ast.parse(Path(inspect.getfile(queue_mirror)).read_text(encoding="utf-8"))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import reaches into the application"
            modules.append(node.module or "")
    assert modules  # the walk found the imports
    assert [name for name in modules if name.split(".")[0] not in sys.stdlib_module_names] == []


def test_the_queue_module_still_hands_out_the_queue_mirror_that_lives_in_its_own_module() -> None:
    assert run_queue.QueueMirror is queue_mirror.QueueMirror
    assert queue_mirror.QueueMirror.__module__ == "openartifact.engine.queue_mirror"
    assert "QueueMirror" not in {
        node.name
        for node in ast.parse(Path(inspect.getfile(run_queue)).read_text(encoding="utf-8")).body
        if isinstance(node, ast.ClassDef)
    }  # one definition, not a copy


def test_the_states_the_mirror_compares_with_are_the_states_of_an_execution() -> None:
    """The mirror knows no model (it imports nothing of the application): the words it compares are those of ``RunStatus``."""
    assert RunStatus.QUEUED.value == queue_mirror.QUEUED
    assert RunStatus.WAITING.value == queue_mirror.WAITING
    mirror = queue_mirror.QueueMirror()
    mirror.reconcile(
        (frozenset(), frozenset()),
        {"a": ("e-a", RunStatus.QUEUED.value), "w": ("e-w", RunStatus.WAITING.value)},
    )
    assert (mirror.queued, mirror.waiting) == ({"a": "e-a"}, {"w": "e-w"})
