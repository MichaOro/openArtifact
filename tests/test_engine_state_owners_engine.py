"""How ``RunEngine`` reaches its owners: only by calling their operations, in the order of the steps the start, the stop, the shutdown and the recovery have.

Part of the tests of who owns which state of the run engine: each state that mirrors the database has one owner, and ``RunEngine`` reaches it
only through that owner."""

from __future__ import annotations

import ast
import inspect
from collections.abc import Generator
from typing import cast

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import admission, end_actions, quota, slots, stop_switch, waker
from openartifact.engine import queue as run_queue
from openartifact.engine.runner import RunEngine
from tests.engine_owner_support import (
    HEADERS,
    TOKEN,
    _class_named,
    _engine,
    _engine_method,
    _index_of,
    _lines,
    _module_tree,
)


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


#: The methods of ``RunEngine`` that start a run, queue a start, let a waiting run go on or end an entry of the queue. None of them writes
#: or reads a container of an owner (``RunSlots``, ``QueueMirror``, ``QuotaGate``, ``StopGate``): each calls a named operation.
_START_PATH = (
    "start",
    "_enqueue_guarded",
    "_enqueue",
    "_start_entry",
    "_wake_waiting",
    "_end_lost",
    "_end_unstarted",
    "_start",
    "_start_run",
    "_begin_job",
    "_resume",
    "_unpark",
)


_OWNERS = {
    "_slots": slots.RunSlots,
    "_queue_mirror": run_queue.QueueMirror,
    "_quota_gate": quota.QuotaGate,
    "_stop_gate": stop_switch.StopGate,
}


def _awaits(nodes: list[ast.stmt]) -> list[str]:
    return [
        ast.unparse(node)
        for step in nodes
        for node in ast.walk(step)
        if isinstance(node, ast.Await)
    ]


#: The methods of ``RunEngine`` that stop a run, cancel a queued start or forget one: none of them writes or reads a container of an owner.
_STOP_PATH = ("stop", "cancel_queued", "_cancel_all_queued", "forget_queued", "stop_active")


#: Reads of one scalar of an owner that stay as they are, each with its reason (a read of a number or a flag is no container).
_SCALAR_READS = {
    "self._stop_gate.active": "the emergency stop as the gate remembers it: one flag, read",
    "self._slots.parallel_limit": "the user's limit: one number, read",
}


def _owner_touches(names: tuple[str, ...]) -> list[str]:
    """Every attribute of an owner (``self._slots`` and the others) in these methods of ``RunEngine`` that is not a call of a public plain
    function of the owner's class."""
    forbidden: list[str] = []
    for name in names:
        method = _engine_method(name)
        parents = {
            id(child): node for node in ast.walk(method) for child in ast.iter_child_nodes(node)
        }
        for node in ast.walk(method):
            if not (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Attribute)
                and isinstance(node.value.value, ast.Name)
                and node.value.value.id == "self"
                and node.value.attr in _OWNERS
            ):
                continue
            if isinstance(node.ctx, ast.Load) and ast.unparse(node) in _SCALAR_READS:
                continue
            call = parents[id(node)]
            operation = vars(_OWNERS[node.value.attr]).get(node.attr)
            if not (
                inspect.isfunction(operation)
                and not node.attr.startswith("_")
                and isinstance(call, ast.Call)
                and call.func is node
            ):
                forbidden.append(f"{name}: {ast.unparse(node)}")
    return forbidden


_LIFECYCLE = ("set_stop", "shutdown", "set_parallel_limit", "refresh_parallel_limit")


#: What ``recover`` restores, by owner, in this order. Each is a call or a step in the body of ``recover``.
_RECOVER_STEPS = (
    "await asyncio.to_thread(code_registry.cleanup_leftovers)",
    "self._quota_gate.clear()",
    "self._recover_waiting_entries(session)",
    "self._recover_runs(session, kept)",
    "self._recover_orphans(session)",
    "run_files.sweep(session)",
    "session.commit()",
    "self._waker.sync_queued()",
    "self._bus.publish('executions.uncontrolled', {'ids': uncontrolled})",
    "self.stop_active()",
)


#: The owners that ``runner.py`` reaches through ``self`` (or ``self._engine``), with their classes.
_WHOLE_CLASS_OWNERS = {
    **_OWNERS,
    "_ends": end_actions.EndActions,
    "_waker": waker.Waker,
    "_admission": admission.Admission,
}


#: Attributes that are read, not called, and why. Everything else of an owner must be a call of a public plain function of its class.
_NAMED_EXCEPTIONS = {
    "__init__": "construction of the owners",
}


_NAMED_SCALARS = {
    **_SCALAR_READS,
    "self._state.closing": "one flag: the application shuts down",
}


#: The names the engine had for the state of its owners (forwarding views), and the delegations that only tests called.
_REMOVED_NAMES = (
    "_stopped",
    "_ledger",
    "_jobs",
    "_starting",
    "_parked",
    "_parallel_limit",
    "_queued",
    "_waiting",
    "_wake_lock",
    "_has_room",
    "_sync_queued",
    "_agent_kind",
)


#: The attributes the owners took over earlier: the engine has none of them either.
_MOVED_NAMES = (
    "_quota",
    "_weights",
    "_stopping",
    "_max_runs",
    "_queuing",
    "_wakes",
    "_closing",
)


def test_the_methods_of_the_start_path_touch_the_owners_only_by_calling_their_operations() -> None:
    """A statement such as ``self._slots.jobs[task_id] = ...`` or ``self._queue_mirror.queued.pop(...)`` reaches into a container of an owner.
    Allowed is an attribute of an owner that is called and names a public plain function of the owner's class."""
    forbidden: list[str] = []
    for name in _START_PATH:
        method = _engine_method(name)
        parents = {
            id(child): node for node in ast.walk(method) for child in ast.iter_child_nodes(node)
        }
        for node in ast.walk(method):
            if not (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Attribute)
                and isinstance(node.value.value, ast.Name)
                and node.value.value.id == "self"
                and node.value.attr in _OWNERS
            ):
                continue
            owner = _OWNERS[node.value.attr]
            call = parents[id(node)]
            operation = vars(owner).get(node.attr)
            if not (
                inspect.isfunction(operation)
                and not node.attr.startswith("_")
                and isinstance(call, ast.Call)
                and call.func is node
            ):
                forbidden.append(f"{name}: {ast.unparse(node)}")
    assert forbidden == []


def test_the_start_path_names_the_operations_it_calls() -> None:
    """The scan above would also pass for a method that did nothing: the operations are called where the statements were."""
    calls = {
        name: {
            ast.unparse(node.func)
            for node in ast.walk(_engine_method(name))
            if isinstance(node, ast.Call)
        }
        for name in _START_PATH
    }
    assert {
        "self._admission.try_begin_start",
        "self._slots.end_start",
        "self._queue_mirror.begin_queuing",
        "self._queue_mirror.end_queuing",
    } <= calls["start"]
    assert "self._queue_mirror.end_queuing" in calls["_enqueue_guarded"]
    assert "self._queue_mirror.note_queued" in calls["_enqueue"]
    assert "self._queue_mirror.drop_queued" in calls["_start_entry"]
    assert "self._quota_gate.weight_for" in calls["_wake_waiting"]
    assert "self._queue_mirror.drop_waiting" in calls["_end_lost"]
    assert "self._queue_mirror.drop_queued" in calls["_end_unstarted"]
    assert "self._slots.has_job" in calls["_start"]
    assert "self._slots.has_job" in calls["_start_run"]
    assert {"self._slots.register_job", "self._queue_mirror.drop_queued"} <= calls["_begin_job"]
    assert {"self._slots.register_job", "self._queue_mirror.drop_waiting"} <= calls["_resume"]
    assert {"self._slots.parked_future", "self._queue_mirror.drop_waiting"} <= calls["_unpark"]


def test_a_start_that_committed_registers_its_job_and_drops_the_queued_copy_in_that_order() -> None:
    method = _engine_method("_begin_job")
    assert isinstance(method, ast.FunctionDef)  # a plain function: no await anywhere in it
    (guarded,) = [step for step in method.body if isinstance(step, ast.Try)]
    assert _lines(guarded.finalbody) == [
        "self._slots.register_job(task_id, asyncio.create_task(self._execute(task_id, execution_id)))",
        "self._queue_mirror.drop_queued(task_id)",
    ]
    assert _awaits(method.body) == []
    run = _engine_method("_start_run")
    guards = [
        node
        for node in ast.walk(run)
        if isinstance(node, ast.If) and ast.unparse(node.test).startswith("execution_id and")
    ]
    assert [ast.unparse(node.test) for node in guards] == [
        "execution_id and (not self._slots.has_job(task_id))"
    ]
    assert _lines(guards[0].body) == ["self._begin_job(task_id, execution_id, changes, result)"]
    outer = _engine_method("_start")
    (try_node,) = [step for step in outer.body if isinstance(step, ast.Try)]
    (handler,) = try_node.handlers
    assert ast.unparse(cast(ast.expr, handler.type)) == "BaseException"
    assert _lines(handler.body) == [
        "if not self._slots.has_job(task_id):\n    self._quota_gate.release(task_id)",
        "raise",
    ]


def test_a_waiting_run_that_goes_on_leaves_the_queue_copy_then_registers_its_job_last_without_an_await() -> (
    None
):
    body = _engine_method("_resume").body
    (block,) = [step for step in body if isinstance(step, ast.AsyncWith)]
    after = body[body.index(block) + 1 :]
    assert _lines(after) == [
        "self._queue_mirror.drop_waiting(task_id)",
        "try:\n    self._bus.publish('run.updated', result.model_dump(mode='json'))\n    self.history.publish(changes)\nfinally:\n    self._slots.register_job(task_id, asyncio.create_task(self._execute(task_id, execution_id, elapsed=float(request.get('elapsed') or 0.0), steps=int(request.get('steps') or 0), seq=int(request.get('seq') or 0))))",
    ]
    assert _awaits(after) == []  # the memory follows the database in one step


def test_a_run_that_waits_in_a_called_pipeline_captures_its_future_before_its_session_awaits() -> (
    None
):
    body = _engine_method("_unpark").body
    (block,) = [step for step in body if isinstance(step, ast.AsyncWith)]
    capture = _index_of(body, "parked = self._slots.parked_future(execution_id)")
    assert capture < body.index(block)
    assert _awaits(body[: body.index(block)]) == []
    after = body[body.index(block) + 1 :]
    assert _lines(after[:3]) == [
        "self._queue_mirror.drop_waiting(entry.task_id)",
        "self.history.publish(changes)",
        "await self._publish(entry.task_id)",
    ]


def test_a_waiting_run_reads_its_weight_and_reserves_it_with_no_await_between() -> None:
    body = _engine_method("_wake_waiting").body
    weight = _index_of(body, "weight = self._quota_gate.weight_for(kind)")
    guard = next(
        i
        for i, step in enumerate(body)
        if isinstance(step, ast.If) and ast.unparse(step.test).startswith("self._quota_on()")
    )
    assert weight < guard
    assert _awaits(body[weight : guard + 1]) == []
    reserve = [
        ast.unparse(node)
        for node in ast.walk(body[guard])
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "self._quota_gate.try_reserve"
    ]
    assert reserve == [
        "self._quota_gate.try_reserve(task_id, action_id, kind, behind_waiting=False)"
    ]


def test_the_memory_follows_the_database_in_the_queue_methods_of_the_start_path() -> None:
    enqueue = _engine_method("_enqueue").body
    (block,) = [step for step in enqueue if isinstance(step, ast.AsyncWith)]
    assert _lines(enqueue[enqueue.index(block) + 1 :]) == [
        "self._queue_mirror.note_queued(task_id, execution.id)",
        "self.history.publish(changes)",
        "self.wake_soon()",
        "return result",
    ]
    unstarted = _engine_method("_end_unstarted").body
    (guarded,) = [step for step in unstarted if isinstance(step, ast.Try)]
    assert _lines(unstarted[unstarted.index(guarded) + 1 :]) == [
        "self._queue_mirror.drop_queued(entry.task_id)",
        "self.history.publish(changes)",
        "return WakeOutcome.GONE",
    ]
    assert (
        _lines(guarded.handlers[0].body)[-1] == "return WakeOutcome.KEPT"
    )  # the path that keeps the entry never reaches the drop
    lost = _engine_method("_end_lost").body
    assert _lines(lost[1:2]) == [
        "self._queue_mirror.drop_waiting(entry.task_id)"
    ]  # after the docstring: before every await
    entry = _engine_method("_start_entry").body
    (guarded_start,) = [step for step in entry if isinstance(step, ast.Try)]
    gone = next(
        handler
        for handler in guarded_start.handlers
        if ast.unparse(cast(ast.expr, handler.type)) == "_QueueEntryGoneError"
    )
    assert _lines(gone.body) == [
        "self._queue_mirror.drop_queued(entry.task_id)",
        "return WakeOutcome.GONE",
    ]


def test_forgetting_a_deleted_card_wakes_the_queue_only_when_it_was_queued(api: TestClient) -> None:
    engine = _engine(api)
    woken: list[str] = []
    engine.wake_soon = lambda: woken.append("wake")  # type: ignore[method-assign]
    engine.forget_queued("unknown")
    assert woken == []
    engine._queue_mirror.queued["card"] = "execution"
    engine.forget_queued("card")
    assert woken == ["wake"] and engine._queue_mirror.queued == {}


def test_the_methods_that_stop_and_cancel_touch_the_owners_only_by_calling_their_operations() -> (
    None
):
    assert _owner_touches(_STOP_PATH) == []


def test_the_methods_that_stop_and_cancel_name_the_operations_they_call() -> None:
    calls = {
        name: [
            ast.unparse(node.func)
            for node in ast.walk(_engine_method(name))
            if isinstance(node, ast.Call)
        ]
        for name in _STOP_PATH
    }
    assert {
        "self._slots.begin_stop",
        "self._slots.has_job",
        "self._slots.take_job",
        "self._slots.end_stop",
        "self._queue_mirror.drop_waiting",
        "self._quota_gate.release",
    } <= set(calls["stop"])
    assert "self._queue_mirror.drop_queued" in calls["cancel_queued"]
    assert "self._queue_mirror.drop_all_queued" in calls["_cancel_all_queued"]
    assert "self._queue_mirror.drop_queued" in calls["forget_queued"]
    assert "self._stop_gate.refresh" in calls["stop_active"]


def test_a_stop_marks_the_card_before_its_first_await_and_raises_the_refusal_it_was_given() -> None:
    body = _engine_method("stop").body
    mark = next(
        i for i, step in enumerate(body) if ast.unparse(step).startswith("refusal = self._slots")
    )
    assert _lines(body[mark : mark + 2]) == [
        "refusal = self._slots.begin_stop(task_id)",
        "if refusal is not None:\n    raise ArtifactError(409, _STOP_REFUSED[refusal])",
    ]
    assert _awaits(body[: mark + 2]) == []  # check and mark are one step: no await before them
    first_await = next(
        i
        for i, step in enumerate(body)
        if any(isinstance(node, ast.Await) for node in ast.walk(step))
    )
    assert first_await > mark + 1
    assert isinstance(body[first_await], ast.Try)


def test_a_refused_stop_says_what_it_said_before() -> None:
    from openartifact.engine.runner import _STOP_REFUSED

    assert _STOP_REFUSED == {
        slots.StopRefusal.STARTING: "The artifact is just being started",
        slots.StopRefusal.STOPPING: "The artifact is already being stopped",
        slots.StopRefusal.OWN_JOB: "A run cannot stop its own card",
    }


def test_the_end_of_a_stop_keeps_its_order_and_its_conditions() -> None:
    body = _engine_method("stop").body
    (guarded,) = [step for step in body if isinstance(step, ast.Try)]
    assert _lines(guarded.finalbody) == [
        "if owed is not None:\n    self._quota_gate.release(task_id)\n    self.wake_soon()",
        "if self._slots.end_stop(task_id) and (not wakes_itself):\n    self.wake_soon()",
        "if owed is not None:\n    await self._apply_end(task_id, owed)",
    ]
    after = body[body.index(guarded) + 1 :]
    # skipped when the try raises: the memory of a run that waited is dropped only for a stop that went through
    assert _lines(after[:3]) == [
        "self._queue_mirror.drop_waiting(task_id)",
        "self._quota_gate.release(task_id)",
        "if waiting:\n    self.wake_soon()",
    ]
    cancel = _engine_method("stop").body
    (inner,) = [step for step in cancel if isinstance(step, ast.Try)]
    assert ast.unparse(inner.body[0]).startswith("if not self._slots.has_job(task_id):")


def test_the_cancel_methods_drop_the_queued_copy_after_the_commit_and_before_they_publish() -> None:
    single = _engine_method("cancel_queued").body
    (block,) = [step for step in single if isinstance(step, ast.AsyncWith)]
    assert _lines(single[single.index(block) + 1 :]) == [
        "self._queue_mirror.drop_queued(task_id)",
        "self.history.publish(changes)",
        "return result",
    ]
    every = _engine_method("_cancel_all_queued").body
    (block,) = [step for step in every if isinstance(step, ast.AsyncWith)]
    assert _lines(every[every.index(block) + 1 :]) == [
        "self._queue_mirror.drop_all_queued()",
        "self.history.publish(changes)",
        "return len(ids)",
    ]
    forget = _engine_method("forget_queued").body
    assert _lines(forget[-1:]) == [
        "if self._queue_mirror.drop_queued(task_id):\n    self.wake_soon()"
    ]


def test_the_emergency_stop_the_shutdown_and_the_limits_touch_the_owners_only_by_calling_operations() -> (
    None
):
    assert _owner_touches(_LIFECYCLE) == []


def test_the_emergency_stop_re_reads_the_starts_each_turn_and_takes_the_jobs_after_the_database() -> (
    None
):
    body = _engine_method("set_stop").body
    (loop,) = [step for step in body if isinstance(step, ast.While)]
    assert ast.unparse(loop.test) == "self._slots.any_starting() and time.monotonic() < deadline"
    (read,) = [step for step in body if isinstance(step, ast.AsyncFor | ast.For)]
    assert ast.unparse(read.iter) == "sorted(running | self._slots.job_ids())"
    # the jobs are read after the last await that reads the database, in the loop's header: once, when the loop begins
    block = [step for step in body if isinstance(step, ast.AsyncWith)][-1]
    assert body.index(block) < body.index(read)
    assert _awaits(body[body.index(block) + 1 : body.index(read)]) == []


def test_the_shutdown_reads_the_registry_afresh_each_turn_and_forgets_a_job_in_a_step_without_await() -> (
    None
):
    body = _engine_method("shutdown").body
    (loop,) = [step for step in body if isinstance(step, ast.While)]
    assert ast.unparse(loop.test) == "self._slots.anything_runs()"
    assert _lines(loop.body[:1]) == ["jobs = self._slots.jobs_snapshot()"]
    forget = loop.body[-1]
    assert isinstance(forget, ast.For)
    assert _lines(forget.body) == ["self._slots.forget_job(task_id, job)"]
    assert _awaits([forget]) == []
    assert _lines(loop.body[-2:-1]) == [
        "await asyncio.gather(*jobs.values(), return_exceptions=True)"
    ]


def test_the_limit_is_stored_by_the_owner_and_a_raise_wakes_the_queue_after_it() -> None:
    body = _engine_method("set_parallel_limit").body
    assert _lines(body[-2:]) == ["self._slots.set_parallel_limit(limit)", "self.wake_soon()"]
    refresh = _engine_method("refresh_parallel_limit").body
    block = next(step for step in refresh if isinstance(step, ast.AsyncWith))
    assert _lines(refresh[refresh.index(block) + 1 :]) == [
        "self._slots.set_parallel_limit(value if isinstance(value, int) else None)",
        "return self._slots.parallel_limit",
    ]


def test_recover_reads_as_the_steps_in_which_each_owner_restores_its_part() -> None:
    method = _engine_method("recover")
    doc = ast.get_docstring(method)
    assert doc is not None and "Each owner restores its part, in this order" in doc
    source = ast.unparse(method)
    where = [source.find(step) for step in _RECOVER_STEPS]
    assert all(place >= 0 for place in where), dict(zip(_RECOVER_STEPS, where, strict=True))
    assert where == sorted(where)  # the steps stand in the body in the order of the list


def test_the_steps_of_recover_hold_the_awaits_it_had_and_no_container_of_an_owner() -> None:
    assert _owner_touches(("recover",)) == []
    helpers = ("_recover_waiting_entries", "_recover_runs", "_recover_orphans")
    assert _owner_touches(helpers) == []
    body = _engine_method("recover").body
    (block,) = [step for step in body if isinstance(step, ast.AsyncWith)]
    assert _awaits(block.body) == [
        "await self._recover_waiting_entries(session)",
        "await self._recover_runs(session, kept)",
        "await self._recover_orphans(session)",
        "await run_files.sweep(session)",
        "await session.commit()",
    ]  # a step that is awaited adds no turn of the loop that the body did not have
    assert _awaits(body[body.index(block) + 1 :]) == [
        "await self._waker.sync_queued()",
        "await self.stop_active()",
    ]
    assert _awaits(_engine_method("_recover_waiting_entries").body) == [
        "await session.execute(select(ExecutionQueue.execution_id, ExecutionQueue.request).join(Execution, Execution.id == ExecutionQueue.execution_id).where(Execution.status == RunStatus.WAITING))",
        "await session.execute(delete(ExecutionQueue).where(ExecutionQueue.execution_id.in_(lost)))",
    ]


def test_runner_reaches_no_owner_except_by_calling_a_public_operation_or_in_a_named_place() -> None:
    """In every class of ``runner.py`` an attribute of ``self._slots``, ``self._queue_mirror``, ``self._quota_gate``, ``self._stop_gate``
    (and the waker and admission, also through ``self._engine``) is the function of a call of a public plain function of the owner's class,
    or it is one of the named places: the construction of the owners, the forwarding views, and the reads of one scalar."""
    forbidden: list[str] = []
    named_places = set(_NAMED_EXCEPTIONS)
    for cls in [n for n in _module_tree().body if isinstance(n, ast.ClassDef)]:
        for method in [
            m for m in cls.body if isinstance(m, ast.FunctionDef | ast.AsyncFunctionDef)
        ]:
            if cls.name == "RunEngine" and method.name in named_places:
                continue
            parents = {
                id(child): node for node in ast.walk(method) for child in ast.iter_child_nodes(node)
            }
            for node in ast.walk(method):
                if not (
                    isinstance(node, ast.Attribute)
                    and isinstance(node.value, ast.Attribute)
                    and node.value.attr in _WHOLE_CLASS_OWNERS
                    and (
                        (isinstance(node.value.value, ast.Name) and node.value.value.id == "self")
                        or ast.unparse(node.value.value) == "self._engine"
                    )
                ):
                    continue
                if isinstance(node.ctx, ast.Load) and ast.unparse(node) in _NAMED_SCALARS:
                    continue
                operation = vars(_WHOLE_CLASS_OWNERS[node.value.attr]).get(node.attr)
                call = parents[id(node)]
                if not (
                    inspect.isfunction(operation)
                    and not node.attr.startswith("_")
                    and isinstance(call, ast.Call)
                    and call.func is node
                ):
                    forbidden.append(f"{cls.name}.{method.name}: {ast.unparse(node)}")
    assert forbidden == []


def test_the_named_places_are_the_construction_only_and_the_engine_has_no_forwarding_view() -> None:
    """The only named method is the construction of the owners: a method that decides is not among them, and no property of
    ``RunEngine`` is left that could hand an owner's container to a caller."""
    cls = _class_named(_module_tree(), "RunEngine")
    properties = {
        node.name
        for node in cls.body
        if isinstance(node, ast.FunctionDef)
        and any(
            ast.unparse(d) == "property" or ast.unparse(d).endswith(".setter")
            for d in node.decorator_list
        )
    }
    assert properties == set()
    assert set(_NAMED_EXCEPTIONS) == {"__init__"}
    assert all(_NAMED_EXCEPTIONS.values())
    assert all(reason for reason in _NAMED_SCALARS.values())


@pytest.mark.parametrize("name", _REMOVED_NAMES + _MOVED_NAMES)
def test_the_run_engine_has_none_of_the_old_names_of_the_owners_state(name: str) -> None:
    assert not hasattr(RunEngine, name)
    assert name not in {
        node.name
        for node in _class_named(_module_tree(), "RunEngine").body
        if hasattr(node, "name")
    }


def test_no_class_of_the_runner_names_an_old_attribute_of_the_owners_state() -> None:
    """No attribute of that name is assigned or read on any object in ``runner.py``: not in ``__init__``, not by a helper class."""
    tree = _module_tree()
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    assert "_GuardHooks" in {
        scope.name for scope in classes
    }  # the walk sees the helper classes too
    names = set(_REMOVED_NAMES + _MOVED_NAMES)
    touched = [
        (scope.name, node.attr, node.lineno)
        for scope in classes
        for node in ast.walk(scope)
        if isinstance(node, ast.Attribute) and node.attr in names
    ]
    assert touched == []


def test_the_live_engine_has_no_instance_attribute_of_the_old_names(api: TestClient) -> None:
    engine = _engine(api)
    assert [name for name in _REMOVED_NAMES + _MOVED_NAMES if name in vars(engine)] == []
    assert [name for name in _REMOVED_NAMES + _MOVED_NAMES if hasattr(engine, name)] == []


def test_a_start_is_handed_on_by_name_so_that_a_swapped_argument_is_a_type_error() -> None:
    """``_start`` and ``_start_run`` take their arguments by keyword only and have no ``*args``: with typed parameters mypy then reports a value
    that is handed to the wrong name, which a positional pass-through of eleven values cannot."""
    for name in ("_start", "_start_run"):
        parameters = inspect.signature(getattr(RunEngine, name)).parameters
        kinds = {parameter.name: parameter.kind for parameter in parameters.values()}
        assert list(kinds)[:2] == ["self", "task_id"], name
        assert [n for n, kind in kinds.items() if kind is inspect.Parameter.VAR_POSITIONAL] == []
        assert [n for n, kind in kinds.items() if kind is inspect.Parameter.VAR_KEYWORD] == []
        assert [
            n for n, kind in kinds.items() if kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
        ] == ["self", "task_id"], name
        assert parameters["started_by"].annotation is not inspect.Parameter.empty
    for name in ("start", "_start_entry"):
        (call,) = [
            node
            for node in ast.walk(_engine_method(name))
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "self._start"
        ]
        assert len(call.args) == 1, name  # the card, and everything else by name
        assert {keyword.arg for keyword in call.keywords} >= {"pipeline_id", "started_by"}, name
        assert None not in {keyword.arg for keyword in call.keywords}, name  # no ** either


def test_the_check_before_a_start_takes_the_card_and_nothing_else() -> None:
    """A dry run is never held back by a limit and the check reads no limit: it has nothing to say about a dry run, so it is not asked."""
    assert list(inspect.signature(RunEngine.check_can_start).parameters) == ["self", "task_id"]
