"""The decisions that read the four owners together: ``Admission`` checks and marks a start in one step.

Part of the tests of who owns which state of the run engine: each state that mirrors the database has one owner, and ``RunEngine`` reaches it
only through that owner."""

from __future__ import annotations

import ast
import inspect
import sys
from collections.abc import Generator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import admission, quota, runner, slots, stop_switch
from openartifact.engine import queue as run_queue
from openartifact.exceptions import ArtifactError
from openartifact.models import NodeKind, RunStatus
from tests import test_weighted_quota as weighted_tests
from tests.engine_owner_support import (
    BUSY,
    HEADERS,
    STOPPED,
    TOKEN,
    _admission,
    _agent_snapshot,
    _asynchronous_methods,
    _class_named,
    _engine,
    _fake_job,
    _fake_parked,
    _imports,
    _module_tree,
    _quota_settings,
    _refusal,
    _self_attribute_nodes,
)
from tests.helpers import make_task
from tests.test_weighted_quota import (  # the fixture whose timers wait for the test's permits
    HEAVY,
    LIGHT,
    PLAIN,
    Gates,
    gates,  # noqa: F401
)


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


_LEAF_NAMES = ("_stop_gate", "_quota_gate", "_slots", "_queue_mirror")


#: The methods of ``RunEngine`` that reach the four owners only through the admission.
_ADMITTING = (
    "check_can_start",
    "_must_wait",
    "_standing",
    "_admit_start",
    "_admit",
    "_wait_for_room",
)


QUEUED = (409, "The artifact is already queued", "queued")


def _first_action(*runtimes: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A frozen pipeline whose stage starts at an action running one agent per runtime: the snapshot, the stage (the entry) and the action."""
    snapshot, action = _agent_snapshot(*runtimes)
    stage = {"id": "s1", "kind": NodeKind.STAGE}
    snapshot["nodes"] = [stage, action]
    return snapshot, stage, action


_LEAF_MODULES = ("queue", "quota", "slots", "stop_switch")


def _refusal_text(error: ArtifactError | None) -> tuple[int, str, str | None] | None:
    return None if error is None else (error.status, error.message, error.code)


def _checked(owner: admission.Admission, task_id: str) -> tuple[int, str, str | None] | None:
    """What ``check_can_start`` raises for the card, as plain values."""
    try:
        owner.check_can_start(task_id)
    except ArtifactError as error:
        return _refusal_text(error)
    return None


def _held(owner: admission.Admission, how: str, task_id: str = "c") -> None:
    """Bring the owners into the state that refuses a start of the card for the reason ``how``."""
    if how == "stopped":
        owner.stop_gate.remember(True)
    elif how == "job":
        owner.slots.register_job(task_id, _fake_job())
    elif how == "starting":
        owner.slots.begin_start(task_id)
    elif how == "being stopped":
        owner.slots.stopping.add(task_id)
    elif how == "waiting":
        owner.queue_mirror.note_waiting(task_id, "e1")
    elif how == "queued":
        owner.queue_mirror.note_queued(task_id, "e1")
    elif how == "queuing":
        owner.queue_mirror.begin_queuing(task_id)
    else:
        raise AssertionError(how)


def _queued_entry(
    task_id: str = "c", *, waiting: bool = False, parked: bool = False
) -> run_queue.Entry:
    return run_queue.Entry(
        1,
        f"e-{task_id}",
        task_id,
        {"parked": True} if parked else {},
        RunStatus.WAITING.value if waiting else RunStatus.QUEUED.value,
    )


def test_the_admission_alone_refuses_a_start_for_each_of_the_four_reasons() -> None:
    answers = []
    stopped = _admission()
    stopped.stop_gate.remember(True)
    answers.append(_refusal(stopped, "c"))
    starting = _admission()
    starting.slots.starting.add("c")
    answers.append(_refusal(starting, "c"))
    running = _admission()
    running.slots.jobs["c"] = _fake_job()
    answers.append(_refusal(running, "c"))
    waiting = _admission()
    waiting.queue_mirror.waiting["c"] = "e1"
    answers.append(_refusal(waiting, "c"))
    queued = _admission()
    queued.queue_mirror.queued["c"] = "e1"
    answers.append(_refusal(queued, "c"))
    queuing = _admission()
    queuing.queue_mirror.queuing.add("c")
    answers.append(_refusal(queuing, "c"))
    assert answers == [STOPPED, BUSY, BUSY, BUSY, QUEUED, QUEUED]
    assert _refusal(_admission(), "c") is None  # nothing holds the card
    assert _refusal(running, "other") is None  # only the card itself is refused


def test_the_admission_checks_stop_before_busy_before_waiting_before_queued() -> None:
    owner = _admission()
    owner.stop_gate.remember(True)
    owner.slots.jobs["c"] = _fake_job()
    owner.queue_mirror.waiting["c"] = "e1"
    owner.queue_mirror.queued["c"] = "e2"
    answers = [_refusal(owner, "c")]
    owner.stop_gate.remember(False)
    answers.append(_refusal(owner, "c"))
    del owner.slots.jobs["c"]
    answers.append(
        _refusal(owner, "c")
    )  # both waiting and queued: it is being processed, not queued
    del owner.queue_mirror.waiting["c"]
    answers.append(_refusal(owner, "c"))
    assert answers == [STOPPED, BUSY, BUSY, QUEUED]
    assert admission.QUEUED_CODE == "queued"


def test_the_admission_lets_a_start_go_only_with_a_free_place_and_nobody_waiting() -> None:
    owner = _admission(max_runs=1)
    assert (owner.has_room(), owner.must_wait()) == (True, False)
    owner.queue_mirror.queued["q"] = "e1"
    assert (owner.has_room(), owner.must_wait()) == (True, True)
    owner.queue_mirror.queued.clear()
    owner.queue_mirror.waiting["w"] = "e2"
    assert (owner.has_room(), owner.must_wait()) == (True, True)
    owner.queue_mirror.waiting.clear()
    owner.queue_mirror.queuing.add("being-queued")
    assert (owner.has_room(), owner.must_wait()) == (True, False)  # a start being queued: not
    owner.slots.jobs["r"] = _fake_job()
    assert (owner.has_room(), owner.must_wait()) == (False, True)  # no free place


def test_the_standing_of_the_admission_is_what_the_quota_gate_holds() -> None:
    owner = _admission()
    owner.quota_gate.configure(_quota_settings(2.0, claude=0.75))
    assert owner.quota_gate.reserve("a", "act-a", quota.CLAUDE_CODE, Decimal("0.75")) is True
    assert owner.standing() == run_queue.Standing(
        Decimal("2.0"), Decimal("0.75"), owner.quota_gate.weights
    )
    assert owner.standing().weights is owner.quota_gate.weights


def test_the_first_place_of_a_start_is_needed_only_for_an_agent_with_a_weight() -> None:
    owner = _admission()
    snapshot, stage, _ = _first_action(quota.CLAUDE_CODE)
    assert owner.first_place("c", snapshot, stage, "act") is None  # the quota is off
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    trigger = {"id": "t1", "kind": NodeKind.ACTION}
    assert owner.first_place("c", snapshot, trigger, "act") is None  # the entry is not a stage
    assert owner.first_place("c", snapshot, stage, None) is None  # no first action
    assert owner.first_place("c", snapshot, stage, "missing") is None  # not in the snapshot
    plain, plain_stage, _ = _first_action()
    assert owner.first_place("c", plain, plain_stage, "act") is None  # an action without an agent
    owner.quota_gate.configure(_quota_settings(1.0, claude=0))
    assert owner.first_place("c", snapshot, stage, "act") is None  # a weight of 0
    assert owner.quota_gate.used() == Decimal(0)  # none of these took a place
    assert owner.quota_gate.has("c") is False


def test_the_first_place_of_a_start_is_taken_when_it_fits_and_named_when_not() -> None:
    owner = _admission()
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    snapshot, stage, _ = _first_action(quota.CLAUDE_CODE)
    assert owner.first_place("c", snapshot, stage, "act") is None
    assert owner.quota_gate.holds("c", "act") is True
    assert owner.quota_gate.used() == Decimal("0.75")
    assert owner.first_place("d", snapshot, stage, "act") == quota.CLAUDE_CODE  # 1.5 > 1
    assert owner.quota_gate.has("d") is False
    assert owner.quota_gate.used() == Decimal("0.75")  # a start that does not fit takes nothing


def test_an_action_needs_no_place_without_a_counted_agent_with_a_weight() -> None:
    owner = _admission()
    snapshot, action = _agent_snapshot(quota.CLAUDE_CODE)
    plain, plain_action = _agent_snapshot()
    none = admission.Place.NONE
    assert owner.place_for("c", "act", snapshot, action, counted=True) == (none, None)  # quota off
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    assert owner.place_for("c", "act", snapshot, action, counted=False) == (
        none,
        None,
    )  # a dry run or a run without an execution
    assert owner.place_for("c", "act", plain, plain_action, counted=True) == (none, None)
    assert owner.quota_gate.used() == Decimal(0)
    owner.quota_gate.configure(_quota_settings(1.0, claude=0))
    assert owner.place_for("c", "act", snapshot, action, counted=True) == (
        none,
        quota.CLAUDE_CODE,
    )  # a weight of 0
    assert owner.quota_gate.used() == Decimal(0)
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    assert owner.quota_gate.reserve("c", "act", quota.CLAUDE_CODE, Decimal("0.75")) is True
    owner.queue_mirror.waiting["w"] = "e-w"  # even with someone waiting
    assert owner.place_for("c", "act", snapshot, action, counted=True) == (
        none,
        quota.CLAUDE_CODE,
    )  # the run holds the place for this action already
    assert owner.quota_gate.used() == Decimal("0.75")  # held once, not twice


def test_an_action_takes_its_place_when_it_fits_and_nobody_waits() -> None:
    owner = _admission()
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    snapshot, action = _agent_snapshot(quota.CLAUDE_CODE)
    owner.queue_mirror.queued["q"] = "e-q"  # a queued start does not hold back a run under way
    assert owner.place_for("c", "act", snapshot, action, counted=True) == (
        admission.Place.TAKEN,
        quota.CLAUDE_CODE,
    )
    assert owner.quota_gate.holds("c", "act") is True
    assert owner.place_for("d", "act", snapshot, action, counted=True) == (
        admission.Place.WAIT,
        quota.CLAUDE_CODE,
    )  # the quota is full: 1.5 > 1
    assert owner.quota_gate.has("d") is False
    assert owner.quota_gate.used() == Decimal("0.75")


def test_an_action_waits_behind_a_waiting_run_without_touching_the_ledger() -> None:
    owner = _admission()
    owner.quota_gate.configure(_quota_settings(1.0, internal=0.25))
    snapshot, action = _agent_snapshot(quota.INTERNAL)
    owner.queue_mirror.waiting["w"] = "e-w"
    assert owner.quota_gate.ledger.fits(Decimal("0.25"), Decimal("1.0"))  # there would be room
    assert owner.place_for("c", "act", snapshot, action, counted=True) == (
        admission.Place.WAIT,
        quota.INTERNAL,
    )
    assert owner.quota_gate.has("c") is False  # the reservation was not even tried
    assert owner.quota_gate.used() == Decimal(0)


def test_entering_and_leaving_the_wait_writes_the_waiting_run_and_its_parked_job() -> None:
    owner = _admission()
    owner.enter_wait("top", "e-top", None)
    assert owner.queue_mirror.waiting == {"top": "e-top"}
    assert owner.slots.parked == {}  # a run at the top of its pipeline parks nothing
    parked = _fake_parked()
    owner.enter_wait("inner", "e-inner", parked)
    assert owner.queue_mirror.waiting == {"top": "e-top", "inner": "e-inner"}
    assert owner.slots.parked == {"e-inner": parked}
    assert owner.slots.parked["e-inner"] is parked
    owner.leave_wait("inner", "e-inner")
    assert owner.queue_mirror.waiting == {"top": "e-top"}
    assert owner.slots.parked == {}
    owner.leave_wait("top", "e-top")  # only the waiting entry was there
    assert owner.queue_mirror.waiting == {}
    owner.slots.parked["e-only"] = parked
    owner.leave_wait("gone", "e-only")  # only the parked job was there
    assert owner.slots.parked == {}
    owner.slots.parked["e-done"] = parked
    owner.queue_mirror.waiting["done"] = "e-done"
    owner.unpark("e-done")
    owner.unpark("e-done")  # once is enough, twice does no harm
    assert owner.slots.parked == {}
    assert owner.queue_mirror.waiting == {"done": "e-done"}  # the waiting entry is the wake-up's


def test_the_admission_decides_synchronously() -> None:
    assert inspect.iscoroutinefunction(admission.Admission.__init__) is False
    assert inspect.iscoroutinefunction(admission.Admission.check_can_start) is False
    assert inspect.iscoroutinefunction(admission.Admission.has_room) is False
    assert inspect.iscoroutinefunction(admission.Admission.must_wait) is False
    assert inspect.iscoroutinefunction(admission.Admission.standing) is False
    assert inspect.iscoroutinefunction(admission.Admission.first_place) is False
    assert inspect.iscoroutinefunction(admission.Admission.place_for) is False
    assert inspect.iscoroutinefunction(admission.Admission.enter_wait) is False
    assert inspect.iscoroutinefunction(admission.Admission.leave_wait) is False
    assert inspect.iscoroutinefunction(admission.Admission.unpark) is False
    assert (
        _asynchronous_methods(admission.Admission) == []
    )  # no method, new ones included, that could hide an await


def test_the_engine_admission_holds_the_engines_own_four_owners(api: TestClient) -> None:
    engine = _engine(api)
    owner = engine._admission
    assert isinstance(owner, admission.Admission)
    assert owner.stop_gate is engine._stop_gate
    assert owner.quota_gate is engine._quota_gate
    assert owner.slots is engine._slots
    assert owner.queue_mirror is engine._queue_mirror
    assert "_admission" in vars(engine)


def test_the_engine_answers_what_its_admission_answers_after_a_leaf_changed(
    api: TestClient,
) -> None:
    engine = _engine(api)
    owner = engine._admission

    def answers() -> tuple[object, ...]:
        refused: list[tuple[int, str, str | None] | None] = []
        for decide in (engine.check_can_start, owner.check_can_start):
            try:
                decide("owner-test")
                refused.append(None)
            except ArtifactError as error:
                refused.append((error.status, error.message, error.code))
        return (
            owner.has_room(),
            (engine._must_wait(), owner.must_wait()),
            (engine._standing(), owner.standing()),
            tuple(refused),
        )

    standing = owner.standing()
    seen = [answers()]
    engine._queue_mirror.queued["owner-test"] = "e1"
    seen.append(answers())
    engine._queue_mirror.queued.clear()
    engine._slots.parallel_limit = 0
    seen.append(answers())
    engine._slots.parallel_limit = None
    engine._stop_gate.remember(True)
    try:
        seen.append(answers())
    finally:
        engine._stop_gate.remember(False)
    assert seen == [
        (True, (False, False), (standing, standing), (None, None)),
        (True, (True, True), (standing, standing), (QUEUED, QUEUED)),
        (False, (True, True), (standing, standing), (None, None)),
        (True, (False, False), (standing, standing), (STOPPED, STOPPED)),
    ]


def test_the_run_engine_reaches_the_four_owners_only_through_its_admission_where_it_decides() -> (
    None
):
    cls = _class_named(_module_tree(), "RunEngine")
    methods = {
        node.name: node
        for node in cls.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name in _ADMITTING
    }
    assert sorted(methods) == sorted(_ADMITTING)
    touched = {
        name: [
            (node.attr, node.lineno)
            for leaf in _LEAF_NAMES
            for node in _self_attribute_nodes(method, leaf)
        ]
        for name, method in methods.items()
    }
    assert touched == {name: [] for name in _ADMITTING}
    asks = {
        name: bool(_self_attribute_nodes(method, "_admission")) for name, method in methods.items()
    }
    assert asks == {name: True for name in _ADMITTING}
    init = next(
        node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    built = [
        node.value
        for node in ast.walk(init)
        if isinstance(node, ast.Assign)
        and [ast.unparse(target) for target in node.targets] == ["self._admission"]
    ]
    assert len(built) == 1 and isinstance(built[0], ast.Call)
    assert ast.unparse(built[0].func) == "admission.Admission"
    assert [ast.unparse(arg) for arg in built[0].args] == [
        "self._stop_gate",
        "self._quota_gate",
        "self._slots",
        "self._queue_mirror",
    ]
    assert built[0].keywords == []
    assert runner.QUEUED_CODE == "queued"
    assert runner.QUEUED_CODE == admission.QUEUED_CODE


def test_the_admission_module_awaits_nothing_and_imports_only_the_owners_it_holds() -> None:
    tree = ast.parse(Path(inspect.getfile(admission)).read_text(encoding="utf-8"))
    found = [
        type(node).__name__
        for node in ast.walk(tree)
        if isinstance(
            node, ast.Await | ast.AsyncFunctionDef | ast.AsyncWith | ast.AsyncFor | ast.Yield
        )
    ]
    assert found == []
    allowed = {f"openartifact.engine.{name}" for name in _LEAF_MODULES} | {
        "openartifact.exceptions",
        "openartifact.models",
    }
    imported = _imports(admission)
    assert "openartifact.engine.quota" in imported  # the walk found the imports
    outside = [
        name
        for name in imported
        if name not in allowed and name.split(".")[0] not in sys.stdlib_module_names
    ]
    assert outside == []
    for leaf in (run_queue, quota, slots, stop_switch):
        assert [name for name in _imports(leaf) if "admission" in name] == [], leaf.__name__


def test_a_run_moving_on_waits_behind_a_waiting_run_although_the_quota_has_room(
    api: TestClient,
    gates: Gates,  # noqa: F811 (the fixture of the weighted quota tests, imported above)
) -> None:
    """The quota is 1: a holder holds 0.75, a run waits for 0.75 more; a run that moves on to an action of 0.25 would fit and still waits behind
    it, without taking a place. When the holder ends, both go on in their order."""
    weighted_tests._quota(api, 1.0, claude=0.75, internal=0.25)
    holder, waiter, mover = make_task(api), make_task(api), make_task(api)
    tasks = (holder, waiter, mover)
    try:
        assert weighted_tests._go(api, holder, weighted_tests._flow(api, HEAVY)).status_code == 201
        flow = weighted_tests._flow(api, PLAIN, HEAVY)
        assert weighted_tests._go(api, waiter, flow).status_code == 201
        flow = weighted_tests._flow(api, PLAIN, LIGHT)
        assert weighted_tests._go(api, mover, flow).status_code == 201
        gates.release(waiter)
        weighted_tests._until(api, waiter, "waiting")
        gates.release(mover)
        waits = weighted_tests._until(api, mover, "waiting")
        assert waits["note"].startswith("Waiting: position 2")
        assert weighted_tests._used(api) == "0.75"  # only the holder's place: the mover took none
        gates.release(holder)
        weighted_tests._until(api, waiter, "running")
        weighted_tests._until(api, mover, "running")
        assert weighted_tests._used(api) == "1"  # 0.75 + 0.25, in their order
        gates.release(waiter)
        gates.release(mover)
        for task in tasks:
            weighted_tests._until(api, task, "done")
        assert weighted_tests._used(api) == "0"
    finally:
        for task in tasks:
            weighted_tests._stop(api, task)


def test_a_refusal_is_answered_with_the_error_it_always_was() -> None:
    assert _refusal_text(admission.refusal_error(admission.StartRefusal.STOPPED)) == STOPPED
    assert _refusal_text(admission.refusal_error(admission.StartRefusal.PROCESSING)) == BUSY
    assert _refusal_text(admission.refusal_error(admission.StartRefusal.QUEUED)) == QUEUED
    with pytest.raises(ValueError, match="must queue is not refused"):
        admission.refusal_error(admission.StartRefusal.MUST_QUEUE)


def test_try_begin_start_marks_the_card_as_having_a_start_on_its_way_and_a_second_start_is_refused() -> (
    None
):
    owner = _admission()
    assert owner.try_begin_start("c") is None
    assert owner.slots.starting == {"c"} and owner.queue_mirror.queuing == set()
    assert owner.try_begin_start("c") is admission.StartRefusal.PROCESSING
    assert owner.slots.starting == {"c"}  # a refusal marks nothing more
    assert owner.try_begin_start("d") is None
    assert owner.slots.starting == {"c", "d"}
    assert owner.try_begin_start("e") is admission.StartRefusal.MUST_QUEUE  # two places, both taken


@pytest.mark.parametrize(
    ("how", "refusal", "error"),
    [
        ("stopped", admission.StartRefusal.STOPPED, STOPPED),
        ("job", admission.StartRefusal.PROCESSING, BUSY),
        ("starting", admission.StartRefusal.PROCESSING, BUSY),
        ("being stopped", admission.StartRefusal.PROCESSING, BUSY),
        ("waiting", admission.StartRefusal.PROCESSING, BUSY),
        ("queued", admission.StartRefusal.QUEUED, QUEUED),
        ("queuing", admission.StartRefusal.QUEUED, QUEUED),
    ],
)
def test_try_begin_start_refuses_for_the_reasons_the_check_names_and_marks_nothing(
    how: str, refusal: admission.StartRefusal, error: tuple[int, str, str | None]
) -> None:
    owner = _admission()
    _held(owner, how)
    before = (
        set(owner.slots.starting),
        set(owner.queue_mirror.queuing),
        set(owner.slots.held_back),
    )
    assert owner.try_begin_start("c") is refusal
    assert (
        owner.try_begin_start("c", dry_run=True) is refusal
    )  # a dry run is refused for the same reasons
    assert _refusal_text(admission.refusal_error(refusal)) == error == _checked(owner, "c")
    assert (
        set(owner.slots.starting),
        set(owner.queue_mirror.queuing),
        set(owner.slots.held_back),
    ) == before


def test_try_begin_start_names_the_first_reason_in_the_order_stop_card_waiting_queued() -> None:
    owner = _admission()
    for how in ("queuing", "waiting", "job", "stopped"):
        _held(owner, how)
    assert owner.try_begin_start("c") is admission.StartRefusal.STOPPED
    owner.stop_gate.remember(False)
    assert owner.try_begin_start("c") is admission.StartRefusal.PROCESSING
    owner.slots.jobs.clear()
    assert owner.try_begin_start("c") is admission.StartRefusal.PROCESSING  # waiting before queued
    owner.queue_mirror.drop_waiting("c")
    assert owner.try_begin_start("c") is admission.StartRefusal.QUEUED


def test_try_begin_start_queues_a_real_start_that_finds_no_place_and_marks_it_as_being_queued() -> (
    None
):
    owner = _admission(max_runs=1)
    owner.slots.register_job("other", _fake_job())
    assert owner.try_begin_start("c") is admission.StartRefusal.MUST_QUEUE
    assert owner.queue_mirror.queuing == {"c"} and owner.slots.starting == set()
    assert owner.try_begin_start("c") is admission.StartRefusal.QUEUED  # now it is being queued


def test_try_begin_start_queues_a_real_start_behind_a_card_that_waits_although_a_place_is_free() -> (
    None
):
    owner = _admission(max_runs=3)
    owner.queue_mirror.note_queued("first", "e1")
    assert owner.try_begin_start("c") is admission.StartRefusal.MUST_QUEUE
    assert owner.queue_mirror.queuing == {"c"} and owner.slots.starting == set()


def test_try_begin_start_never_queues_a_dry_run() -> None:
    owner = _admission(max_runs=1)
    owner.slots.register_job("other", _fake_job())
    owner.queue_mirror.note_queued("first", "e1")
    assert owner.try_begin_start("c", dry_run=True) is None
    assert owner.slots.starting == {"c"} and owner.queue_mirror.queuing == set()


def test_try_begin_queued_marks_the_card_as_having_a_start_on_its_way_when_a_place_is_free() -> (
    None
):
    owner = _admission()
    assert owner.try_begin_queued(_queued_entry()) is None
    assert owner.slots.starting == {"c"} and owner.slots.held_back == set()
    owner.end_start("c")
    assert owner.slots.starting == set()
    owner.end_start("c")  # a mark that is gone is not an error
    assert owner.slots.starting == set()


def test_try_begin_queued_holds_the_entry_when_no_place_is_free_and_marks_nothing() -> None:
    owner = _admission(max_runs=1)
    owner.slots.register_job("other", _fake_job())
    assert owner.try_begin_queued(_queued_entry()) is admission.WakeHold.NO_ROOM
    assert owner.try_begin_queued(_queued_entry(waiting=True)) is admission.WakeHold.NO_ROOM
    assert owner.slots.starting == set() and owner.slots.held_back == set()


@pytest.mark.parametrize("how", ["job", "starting"])
@pytest.mark.parametrize("waiting", [False, True])
def test_try_begin_queued_holds_an_entry_whose_card_has_a_job_or_a_start_on_its_way(
    how: str, waiting: bool
) -> None:
    owner = _admission()
    _held(owner, how)
    before = set(owner.slots.starting)
    assert owner.try_begin_queued(_queued_entry(waiting=waiting)) is admission.WakeHold.BUSY
    assert set(owner.slots.starting) == before and owner.slots.held_back == set()


def test_try_begin_queued_holds_an_entry_whose_card_is_being_stopped_and_notes_the_hold() -> None:
    owner = _admission()
    _held(owner, "being stopped")
    assert owner.try_begin_queued(_queued_entry()) is admission.WakeHold.STOPPING
    assert owner.slots.starting == set() and owner.slots.held_back == {"c"}
    assert owner.slots.end_stop("c") is True  # its stop asks for the next wake-up


def test_try_begin_queued_asks_for_a_place_before_the_card_and_the_job_before_the_stop() -> None:
    owner = _admission(max_runs=1)
    _held(owner, "job")
    _held(owner, "being stopped")
    assert owner.try_begin_queued(_queued_entry()) is admission.WakeHold.NO_ROOM
    owner.slots.max_runs = 2
    assert owner.try_begin_queued(_queued_entry()) is admission.WakeHold.BUSY
    assert owner.slots.held_back == set()  # the stop is noted only when nothing else held the entry
    owner.slots.jobs.clear()
    assert owner.try_begin_queued(_queued_entry()) is admission.WakeHold.STOPPING
    assert owner.slots.held_back == {"c"}


def test_try_begin_queued_lets_a_parked_run_go_on_without_a_place_and_with_its_job() -> None:
    owner = _admission(max_runs=1)
    owner.slots.register_job("c", _fake_job())
    parked = _queued_entry(waiting=True, parked=True)
    assert owner.try_begin_queued(parked) is None
    assert owner.slots.starting == {"c"}


def test_try_begin_queued_holds_a_parked_run_whose_card_is_being_stopped() -> None:
    owner = _admission(max_runs=1)
    owner.slots.register_job("c", _fake_job())
    _held(owner, "being stopped")
    assert owner.try_begin_queued(_queued_entry(waiting=True, parked=True)) is (
        admission.WakeHold.STOPPING
    )
    assert owner.slots.starting == set() and owner.slots.held_back == {"c"}


def test_a_waiting_entry_that_is_not_parked_needs_a_place_and_a_card_without_a_job() -> None:
    owner = _admission(max_runs=1)
    entry = _queued_entry(waiting=True)
    owner.slots.register_job("c", _fake_job())
    assert owner.try_begin_queued(entry) is admission.WakeHold.NO_ROOM
    owner.slots.max_runs = 2
    assert owner.try_begin_queued(entry) is admission.WakeHold.BUSY
    owner.slots.jobs.clear()
    assert owner.try_begin_queued(entry) is None


def test_the_admission_says_whether_the_emergency_stop_is_on() -> None:
    owner = _admission()
    assert owner.stopped() is False
    owner.stop_gate.remember(True)
    assert owner.stopped() is True


def test_the_snapshot_of_the_queue_leaves_out_a_waiting_run_that_still_has_its_job() -> None:
    owner = _admission()
    owner.queue_mirror.note_queued("q", "e-q")
    owner.queue_mirror.note_waiting("w1", "e-w1")
    owner.queue_mirror.note_waiting("w2", "e-w2")
    owner.slots.register_job("w2", _fake_job())
    assert owner.queue_snapshot() == (frozenset({"q"}), frozenset({"w1"}))
    owner.slots.jobs.clear()
    assert owner.queue_snapshot() == (frozenset({"q"}), frozenset({"w1", "w2"}))


def test_reconciling_the_queue_through_the_admission_is_what_the_mirror_does() -> None:
    owner = _admission()
    owner.queue_mirror.note_queued("gone", "e-gone")
    owner.queue_mirror.note_queued("stays", "e-stays")
    owner.queue_mirror.note_waiting("w", "e-w")
    before = owner.queue_snapshot()
    owner.reconcile_queue(
        before,
        {
            "stays": ("e-stays", RunStatus.QUEUED.value),
            "new": ("e-new", RunStatus.QUEUED.value),
        },
    )
    assert owner.queue_mirror.queued == {"stays": "e-stays", "new": "e-new"}
    assert owner.queue_mirror.waiting == {}  # the wait is gone from the database and has no job


def test_an_extra_rule_of_the_card_holds_back_an_api_start_and_a_queue_start_alike(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The rule of the card is made once and both ways to begin ask it: a rule added there needs no second place."""
    owner = _admission()
    real = admission.Admission._card_hold

    def extra_rule(
        self: admission.Admission, task_id: str, *, own_job: bool = False
    ) -> admission.WakeHold | None:
        if task_id == "frozen":
            return admission.WakeHold.BUSY
        return real(self, task_id, own_job=own_job)

    monkeypatch.setattr(admission.Admission, "_card_hold", extra_rule)
    assert owner.try_begin_start("frozen") is admission.StartRefusal.PROCESSING
    assert owner.try_begin_queued(_queued_entry("frozen")) is admission.WakeHold.BUSY
    assert owner.slots.starting == set()
    assert owner.try_begin_start("free") is None
    assert owner.try_begin_queued(_queued_entry("other")) is None
    assert owner.slots.starting == {"free", "other"}


def test_the_rule_for_reserving_stands_in_one_place_and_all_three_paths_follow_it(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first place of a start, the place of the next action and a waiting run that goes on all reserve through ``try_reserve``: a
    ``try_reserve`` that refuses (patched in that one place) makes each of them refuse and take nothing."""
    engine = _engine(api)
    gate = engine._quota_gate
    gate.configure(_quota_settings(5.0, claude=0.75))
    snapshot, stage, action = _first_action(quota.CLAUDE_CODE)
    owner = engine._admission
    asked: list[tuple[str, str, str, bool]] = []

    def refuse(
        self: quota.QuotaGate, key: str, action_id: str, kind: str, *, behind_waiting: bool
    ) -> bool:
        asked.append((key, action_id, kind, behind_waiting))
        return False

    entry = run_queue.Entry(
        1,
        "e-w",
        "w",
        {"action_id": "act", "kind": quota.CLAUDE_CODE},
        state=RunStatus.WAITING.value,
    )
    resumed: list[str] = []

    async def resume(waiting: run_queue.Entry) -> None:
        resumed.append(waiting.task_id)

    monkeypatch.setattr(engine, "_resume", resume)

    async def wake() -> Any:
        return await engine._wake_waiting(entry)

    assert api.portal is not None
    # as it is: every path takes its place
    assert owner.first_place("a", snapshot, stage, "act") is None
    assert owner.place_for("b", "act", snapshot, action, counted=True) == (
        admission.Place.TAKEN,
        quota.CLAUDE_CODE,
    )
    assert api.portal.call(wake) == "started"
    assert resumed == ["w"]
    assert [gate.holds(key, "act") for key in ("a", "b", "w")] == [True, True, True]
    gate.clear()
    resumed.clear()
    # the rule refuses in the one place: every path follows
    monkeypatch.setattr(quota.QuotaGate, "try_reserve", refuse)
    assert owner.first_place("a", snapshot, stage, "act") == quota.CLAUDE_CODE
    assert owner.place_for("b", "act", snapshot, action, counted=True) == (
        admission.Place.WAIT,
        quota.CLAUDE_CODE,
    )
    assert api.portal.call(wake) == "blocked"
    assert resumed == []
    assert gate.used() == Decimal(0)  # no path reserved behind the rule's back
    assert [(key, kind) for key, _, kind, _ in asked] == [
        ("a", quota.CLAUDE_CODE),
        ("b", quota.CLAUDE_CODE),
        ("w", quota.CLAUDE_CODE),
    ]


def test_the_paths_tell_the_rule_whether_somebody_waits_mid_pipeline(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A start and the next action of a run are behind a run that waits; the waiting run itself goes on although it waits."""
    engine = _engine(api)
    gate = engine._quota_gate
    gate.configure(_quota_settings(5.0, claude=0.75))
    snapshot, stage, action = _first_action(quota.CLAUDE_CODE)
    owner = engine._admission
    asked: list[tuple[str, bool]] = []
    real = quota.QuotaGate.try_reserve

    def spy(
        self: quota.QuotaGate, key: str, action_id: str, kind: str, *, behind_waiting: bool
    ) -> bool:
        asked.append((key, behind_waiting))
        return real(self, key, action_id, kind, behind_waiting=behind_waiting)

    monkeypatch.setattr(quota.QuotaGate, "try_reserve", spy)
    entry = run_queue.Entry(
        1,
        "e-w",
        "w",
        {"action_id": "act", "kind": quota.CLAUDE_CODE},
        state=RunStatus.WAITING.value,
    )

    async def resume(waiting: run_queue.Entry) -> None:
        return None

    monkeypatch.setattr(engine, "_resume", resume)
    owner.queue_mirror.waiting["w"] = "e-w"
    assert owner.first_place("a", snapshot, stage, "act") == quota.CLAUDE_CODE
    assert owner.place_for("b", "act", snapshot, action, counted=True) == (
        admission.Place.WAIT,
        quota.CLAUDE_CODE,
    )

    async def wake() -> Any:
        return await engine._wake_waiting(entry)

    assert api.portal is not None
    assert api.portal.call(wake) == "started"  # the waiting run is the one that goes on
    assert asked == [("a", True), ("b", True), ("w", False)]
    assert gate.used() == Decimal("0.75")
    assert gate.holds("w", "act") is True
