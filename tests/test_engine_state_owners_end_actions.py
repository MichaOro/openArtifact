"""What a run asked to be done to its own card when it ends, and which executions are open: ``EndActions`` and who calls it.

Part of the tests of who owns which state of the run engine: each state that mirrors the database has one owner, and ``RunEngine`` reaches it
only through that owner."""

from __future__ import annotations

import ast
import inspect
import sys
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import end_actions, runner
from tests.engine_owner_support import (
    HEADERS,
    TOKEN,
    _class_named,
    _engine,
    _engine_method,
    _index_of,
    _lines,
    _module_tree,
    _self_attribute_nodes,
)


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _runner_class() -> ast.ClassDef:
    tree = ast.parse(Path(inspect.getfile(runner)).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "RunEngine":
            return node
    raise AssertionError("RunEngine is not in runner.py")


def _methods_calling(call: str) -> list[str]:
    cls = _class_named(_module_tree(), "RunEngine")
    return sorted(
        node.name
        for node in cls.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        for found in ast.walk(node)
        if isinstance(found, ast.Call) and ast.unparse(found.func) == call
    )


def test_the_end_actions_alone_hold_nothing_and_remember_what_a_run_asked() -> None:
    owner = end_actions.EndActions()
    assert owner.deferred("card") is None
    owner.defer("card", "run-1", "archive", "who")
    assert owner.deferred("card") == "archive"
    assert owner.deferred("other") is None


def test_a_delete_of_the_same_run_wins_over_an_archive_in_either_order() -> None:
    owner = end_actions.EndActions()
    owner.defer("card", "run-1", "archive", "a")
    owner.defer("card", "run-1", "delete", "d")
    assert owner.deferred("card") == "delete"
    owner.defer("card", "run-1", "archive", "a2")
    assert (
        owner.deferred("card") == "delete"
    )  # an archive after a delete of the same run changes nothing
    assert owner.take("card", "run-1") == (
        "delete",
        "d",
    )  # and it kept the one who asked for the delete


def test_a_later_run_of_the_card_replaces_the_entry_of_an_earlier_one_even_over_a_delete() -> None:
    owner = end_actions.EndActions()
    owner.defer("card", "run-1", "delete", "d")
    owner.defer("card", "run-2", "archive", "a")
    assert owner.deferred("card") == "archive"
    assert owner.take("card", "run-1") is None  # the first run no longer has an entry


def test_take_gives_the_entry_of_the_run_once_and_leaves_the_entry_of_another_run() -> None:
    owner = end_actions.EndActions()
    owner.defer("card", "run-2", "archive", "who")
    assert owner.take("card", "run-1") is None
    assert owner.deferred("card") == "archive"  # not the entry of run-1: it stays
    assert owner.take("card", "run-2") == ("archive", "who")
    assert owner.deferred("card") is None
    assert owner.take("card", "run-2") is None  # taken once
    assert owner.take("never", "run-2") is None


def test_forget_clears_the_entry_of_the_run_and_says_whether_it_was_there() -> None:
    owner = end_actions.EndActions()
    owner.defer("card", "run-2", "delete", "who")
    assert owner.forget("card", "run-1") is False
    assert owner.deferred("card") == "delete"  # the entry of another run stays
    assert owner.forget("card", "run-2") is True
    assert owner.deferred("card") is None
    assert owner.forget("card", "run-2") is False
    assert owner.forget("never", "run-2") is False


def test_the_end_actions_decide_synchronously() -> None:
    methods = sorted(
        name
        for name, member in vars(end_actions.EndActions).items()
        if inspect.isfunction(member) and not name.startswith("__")
    )
    assert methods == ["close", "defer", "deferred", "forget", "is_open", "open", "take"]
    for name in ("__init__", *methods):
        assert inspect.iscoroutinefunction(getattr(end_actions.EndActions, name)) is False, name


def test_the_end_actions_alone_know_no_open_execution() -> None:
    owner = end_actions.EndActions()
    assert owner.is_open("run-1") is False
    assert owner.close("run-1") is False  # closing what was never open changes nothing


def test_an_execution_is_open_from_its_open_until_its_close_and_closing_twice_is_harmless() -> None:
    owner = end_actions.EndActions()
    owner.open("run-1")
    owner.open("run-1")  # a job that goes on after a wait opens the execution it already had
    assert (owner.is_open("run-1"), owner.is_open("run-2")) == (True, False)
    assert owner.close("run-1") is True  # one close ends it, however often it was opened
    assert owner.is_open("run-1") is False
    assert owner.close("run-1") is False


def test_defer_answers_that_the_execution_is_open_and_keeps_the_entry() -> None:
    owner = end_actions.EndActions()
    owner.open("run-1")
    assert owner.defer("card", "run-1", "archive", "who") is True
    assert owner.deferred("card") == "archive"
    assert owner.take("card", "run-1") == ("archive", "who")


def test_defer_answers_that_the_execution_has_ended_and_still_makes_the_entry() -> None:
    """An ask for an execution that is not open (it ended, or the process began again) says so, and still makes the entry: whoever takes it
    applies it, so the caller that applies it at once and an end that takes it first do it once between them."""
    owner = end_actions.EndActions()
    assert owner.defer("card", "run-1", "archive", "who") is False  # never opened
    owner.open("run-2")
    owner.close("run-2")
    assert owner.defer("other", "run-2", "delete", "who") is False  # closed
    assert (owner.deferred("card"), owner.deferred("other")) == ("archive", "delete")
    assert owner.take("card", "run-1") == ("archive", "who")
    assert owner.take("card", "run-1") is None  # applied once


def test_the_open_executions_are_by_execution_and_not_by_card() -> None:
    owner = end_actions.EndActions()
    owner.open("run-1")
    owner.open("run-2")
    assert owner.defer("card", "run-2", "archive") is True
    owner.close("run-1")  # the first run of the card ended; the second one goes on
    assert owner.defer("card", "run-2", "archive") is True
    assert owner.defer("card", "run-1", "archive") is False
    assert owner.is_open("run-2") is True


def test_taking_or_forgetting_an_entry_does_not_close_the_execution() -> None:
    """Closing is its own step of the engine: an entry that is taken (or forgotten) for a run that goes on leaves the run open."""
    owner = end_actions.EndActions()
    owner.open("run-1")
    owner.defer("card", "run-1", "archive")
    assert owner.take("card", "run-1") == ("archive", None)
    assert owner.is_open("run-1") is True
    owner.defer("card", "run-1", "archive")
    assert owner.forget("card", "run-1") is True
    assert owner.is_open("run-1") is True


def test_an_execution_is_opened_only_where_a_job_begins_and_closed_only_where_its_entry_is_taken_or_forgotten() -> (
    None
):
    """Every end of a run takes its entry through ``_apply_end`` (the job's last step, the stop, the wake-up that ends a lost run, the caller of
    ``apply_end``) or forgets it in the job's last step (the shutdown); each of them closes the execution, and nothing else does."""
    assert _methods_calling("self._ends.open") == ["_begin_job", "_resume"]
    assert _methods_calling("self._ends.close") == ["_apply_end", "_execute"]
    taken = _engine_method("_apply_end").body
    take = _index_of(taken, "found = self._ends.take(task_id, execution_id)")
    assert (
        _lines(taken[take : take + 2])[1] == "self._ends.close(execution_id)"
    )  # one step, no await
    forgets = [
        branch
        for node in ast.walk(_engine_method("_execute"))
        if isinstance(node, ast.If)
        for branch in (node.body,)
        if "self._ends.forget(task_id, execution_id)" in _lines(branch)
    ]
    assert [_lines(branch) for branch in forgets] == [
        ["self._ends.forget(task_id, execution_id)", "self._ends.close(execution_id)"]
    ]
    for ending in (
        "_end_lost",
        "stop",
    ):  # these two end a run without its job: they apply the end action, which closes
        assert "self._apply_end" in {
            ast.unparse(node.func)
            for node in ast.walk(_engine_method(ending))
            if isinstance(node, ast.Call)
        }


def test_the_artifact_service_does_not_look_in_the_database_for_the_end_of_a_run_it_asked_an_end_action_of() -> (
    None
):
    from openartifact.tasks import service

    assert not hasattr(service.ArtifactService, "_settle_end")


def test_the_end_actions_module_imports_only_the_standard_library() -> None:
    tree = ast.parse(Path(inspect.getfile(end_actions)).read_text(encoding="utf-8"))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import reaches into the application"
            modules.append(node.module or "")
    assert modules  # the walk found the imports
    assert [name for name in modules if name.split(".")[0] not in sys.stdlib_module_names] == []


def test_the_engine_hands_the_end_actions_to_its_owner(api: TestClient) -> None:
    engine = _engine(api)
    assert isinstance(engine._ends, end_actions.EndActions)
    assert not hasattr(engine, "_end_actions")  # the old container is gone, there is no second copy
    engine.defer_to_end("card", "run-1", "archive", "who")
    assert engine._ends.deferred("card") == "archive"
    assert engine.deferred("card") == "archive"
    engine._ends.defer(
        "card", "run-1", "delete", None
    )  # a change through the owner is seen through the engine
    assert engine.deferred("card") == "delete"


def test_applying_an_end_action_takes_it_from_the_owner_and_hands_it_to_on_run_end(
    api: TestClient,
) -> None:
    engine = _engine(api)
    applied: list[tuple[str, str, Any]] = []

    async def on_run_end(task_id: str, action: str, actor: Any) -> None:
        applied.append((task_id, action, actor))

    engine.on_run_end = on_run_end
    engine._ends.defer("card", "run-1", "archive", "who")
    assert api.portal is not None
    api.portal.call(engine._apply_end, "card", "run-2")  # another run's end: nothing
    assert applied == [] and engine.deferred("card") == "archive"
    api.portal.call(engine._apply_end, "card", "run-1")
    assert applied == [("card", "archive", "who")]
    assert engine._ends.deferred("card") is None


def test_the_run_engine_holds_the_end_actions_only_through_its_owner() -> None:
    cls = _runner_class()
    assert _self_attribute_nodes(cls, "_end_actions") == []
    assert [ast.unparse(node) for node in _self_attribute_nodes(cls, "_ends")][:1] == ["self._ends"]
    (assign,) = [
        node
        for node in ast.walk(_engine_method("__init__"))
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "self._ends"
    ]
    assert ast.unparse(assign.value) == "end_actions.EndActions()"
