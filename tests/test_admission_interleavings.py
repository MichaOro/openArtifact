"""The interleavings of the admission and the wake-up of the queue, held with ``asyncio.Event`` where they happen: a card is never started
twice, a place is never given twice, and what is checked is still true when it is registered. Each test breaks when the property it names
is broken, whatever the code looks like."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Generator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import admission, quota, runner, slots, stop_switch, waker
from openartifact.engine import queue as run_queue
from openartifact.engine.runner import RunEngine
from openartifact.exceptions import ArtifactError
from openartifact.models import RunStatus

TOKEN = "owner-token-" + "x" * 30
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}
BUSY = (409, "The artifact is already being processed", None)
QUEUED = (409, "The artifact is already queued", "queued")


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _engine(client: TestClient) -> RunEngine:
    return client.app.state.engine  # type: ignore[attr-defined,no-any-return]


# ── the wake-up of the queue, without an engine ──────────────────────


class _Session:
    """The session the head of the queue is read in: never used, the read is replaced."""


@asynccontextmanager
async def _open_session() -> AsyncIterator[_Session]:
    yield _Session()


def _owner(max_runs: int = 2) -> admission.Admission:
    return admission.Admission(
        stop_switch.StopGate(), quota.QuotaGate(), slots.RunSlots(max_runs), run_queue.QueueMirror()
    )


def _job() -> Any:
    """What a registered job is to the owners here (never run, never awaited)."""
    return object()


def _begin_stop(owner: admission.Admission, task_id: str) -> None:
    """The stop of the card is on its way (``begin_stop`` reads the calling task, so it needs a loop)."""

    async def mark() -> slots.StopRefusal | None:
        return owner.slots.begin_stop(task_id)

    assert asyncio.run(mark()) is None


def _entry(
    task_id: str = "card", *, state: str = RunStatus.QUEUED.value, parked: bool = False
) -> run_queue.Entry:
    request: dict[str, Any] = {"parked": True} if parked else {}
    return run_queue.Entry(1, f"e-{task_id}", task_id, request, state)


class _Wake:
    """A wake-up over an admission: the head of the queue is the entries it is given, one per read (then nothing), and the start of an entry is
    recorded and answers ``outcome``."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        owner: admission.Admission,
        *entries: run_queue.Entry,
        outcome: waker.WakeOutcome = waker.WakeOutcome.STARTED,
        on_start: Callable[[run_queue.Entry], Any] | None = None,
    ) -> None:
        self.owner = owner
        self.heads = list(entries)
        self.reads = 0
        self.started: list[str] = []
        self.resumed: list[str] = []
        self.outcome = outcome
        self.on_start = on_start
        monkeypatch.setattr(run_queue, "head", self._head)

        async def states(session: Any) -> dict[str, tuple[str, str]]:
            """The database says what the copies say."""
            return {
                **{
                    task: (eid, RunStatus.QUEUED.value)
                    for task, eid in owner.queue_mirror.queued.items()
                },
                **{
                    task: (eid, RunStatus.WAITING.value)
                    for task, eid in owner.queue_mirror.waiting.items()
                },
            }

        monkeypatch.setattr(run_queue, "states", states)
        self.waker = waker.Waker(
            owner,
            open_session=_open_session,  # type: ignore[arg-type]
            publish_places=self._publish,
            start_entry=lambda entry: self._begin(entry, self.started),
            wake_waiting=lambda entry: self._begin(entry, self.resumed),
            quiet_wake=self._publish,
        )

    async def _head(self, session: Any) -> run_queue.Entry | None:
        self.reads += 1
        return self.heads.pop(0) if self.heads else None

    async def _publish(self) -> None:
        return None

    async def _begin(self, entry: run_queue.Entry, into: list[str]) -> waker.WakeOutcome:
        into.append(entry.task_id)
        if self.on_start is not None:
            await self.on_start(entry)
        return self.outcome


def test_a_queued_entry_whose_card_has_a_job_stays_queued_and_nothing_starts_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _owner()
    owner.slots.register_job("card", _job())
    owner.queue_mirror.note_queued("card", "e-card")
    wake = _Wake(monkeypatch, owner, _entry())
    assert asyncio.run(wake.waker.wake()) == 0
    assert wake.started == [] and wake.resumed == []
    assert owner.queue_mirror.queued == {"card": "e-card"}
    assert owner.slots.starting == set()  # the card was not marked either


def test_a_queued_entry_whose_card_has_a_start_on_its_way_is_not_started_a_second_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _owner()
    owner.slots.begin_start("card")  # another start of the card is between its check and its job
    wake = _Wake(monkeypatch, owner, _entry())
    assert asyncio.run(wake.waker.wake()) == 0
    assert wake.started == []
    assert owner.slots.starting == {"card"}  # the mark of the other start is not touched


def test_a_waiting_entry_whose_job_is_still_registered_is_not_started_before_that_job_has_gone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A run that has just waited: its job is ending and wakes the queue when it is gone."""
    owner = _owner()
    owner.slots.register_job("card", _job())
    wake = _Wake(monkeypatch, owner, _entry(state=RunStatus.WAITING.value))
    assert asyncio.run(wake.waker.wake()) == 0
    assert wake.started == [] and wake.resumed == []


def test_a_parked_run_goes_on_although_its_job_is_registered_and_no_place_is_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A run that waits inside a called pipeline still has its job and does not count: it needs neither a free place nor a free card."""
    owner = _owner(max_runs=1)
    owner.slots.register_job("card", _job())
    wake = _Wake(monkeypatch, owner, _entry(state=RunStatus.WAITING.value, parked=True))
    assert asyncio.run(wake.waker.wake()) == 1
    assert wake.resumed == ["card"] and wake.started == []


def test_the_entry_behind_one_that_stays_does_not_go_before_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _owner()
    owner.slots.register_job("first", _job())
    wake = _Wake(monkeypatch, owner, _entry("first"), _entry("second"))
    assert asyncio.run(wake.waker.wake()) == 0
    assert wake.started == [] and wake.reads == 1  # the second was not even read


def test_an_entry_whose_card_is_being_stopped_is_held_and_its_stop_wakes_the_queue_when_it_is_over(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _owner()
    _begin_stop(owner, "card")
    wake = _Wake(monkeypatch, owner, _entry())
    assert asyncio.run(wake.waker.wake()) == 0
    assert wake.started == []
    assert (
        owner.slots.end_stop("card") is True
    )  # a wake-up stopped at the card: its stop asks for the next one


def test_a_card_that_nobody_held_back_says_so_at_the_end_of_its_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _owner()
    _begin_stop(owner, "card")
    wake = _Wake(monkeypatch, owner)  # nothing waits
    assert asyncio.run(wake.waker.wake()) == 0
    assert owner.slots.end_stop("card") is False


def test_a_parked_run_whose_card_is_being_stopped_is_held_as_well(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _owner()
    owner.slots.register_job("card", _job())
    _begin_stop(owner, "card")
    wake = _Wake(monkeypatch, owner, _entry(state=RunStatus.WAITING.value, parked=True))
    assert asyncio.run(wake.waker.wake()) == 0
    assert wake.resumed == []
    assert owner.slots.end_stop("card") is True


def test_a_queued_entry_waits_while_no_place_is_free(monkeypatch: pytest.MonkeyPatch) -> None:
    owner = _owner(max_runs=1)
    owner.slots.register_job("other", _job())
    owner.queue_mirror.note_queued("card", "e-card")
    wake = _Wake(monkeypatch, owner, _entry())
    assert asyncio.run(wake.waker.wake()) == 0
    assert wake.started == []
    assert owner.queue_mirror.queued == {"card": "e-card"}


def test_the_emergency_stop_starts_nothing_from_the_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    owner = _owner()
    owner.stop_gate.remember(True)
    wake = _Wake(monkeypatch, owner, _entry())
    assert asyncio.run(wake.waker.wake()) == 0
    assert wake.started == [] and wake.reads == 0


@pytest.mark.parametrize("outcome", [waker.WakeOutcome.KEPT, waker.WakeOutcome.BLOCKED])
def test_nobody_goes_before_an_entry_that_cannot_go_on(
    monkeypatch: pytest.MonkeyPatch, outcome: waker.WakeOutcome
) -> None:
    owner = _owner()
    wake = _Wake(monkeypatch, owner, _entry("first"), _entry("second"), outcome=outcome)
    assert asyncio.run(wake.waker.wake()) == 0
    assert wake.started == ["first"] and wake.reads == 1
    assert owner.slots.starting == set()


def test_the_room_is_checked_after_the_head_of_the_queue_was_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """While the head is read, an API start takes the last place: the wake-up that comes back with the head finds no room."""
    owner = _owner(max_runs=1)
    read, release = asyncio.Event(), asyncio.Event()
    wake = _Wake(monkeypatch, owner, _entry())

    async def held_head(session: Any) -> run_queue.Entry | None:
        entry = await _Wake._head(wake, session)
        read.set()
        await release.wait()
        return entry

    monkeypatch.setattr(run_queue, "head", held_head)

    async def scenario() -> int:
        waking = asyncio.create_task(wake.waker.wake())
        await read.wait()
        owner.slots.begin_start("api")  # the last place is taken while the head is being read
        release.set()
        return await waking

    assert asyncio.run(scenario()) == 0
    assert wake.started == []


def test_the_card_is_checked_after_the_head_of_the_queue_was_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """While the head is read, an API start of the same card begins: the wake-up that comes back with the head does not start it again."""
    owner = _owner()
    read, release = asyncio.Event(), asyncio.Event()
    wake = _Wake(monkeypatch, owner, _entry())

    async def held_head(session: Any) -> run_queue.Entry | None:
        entry = await _Wake._head(wake, session)
        read.set()
        await release.wait()
        return entry

    monkeypatch.setattr(run_queue, "head", held_head)

    async def scenario() -> int:
        waking = asyncio.create_task(wake.waker.wake())
        await read.wait()
        owner.slots.begin_start("card")
        release.set()
        return await waking

    assert asyncio.run(scenario()) == 0
    assert wake.started == []


def test_a_wake_up_reads_the_queue_then_tells_the_places_and_only_then_reads_the_head(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _owner()
    steps: list[str] = []
    wake = _Wake(monkeypatch, owner, _entry())

    async def states(session: Any) -> dict[str, tuple[str, str]]:
        steps.append("read the queue")
        return {}

    async def publish() -> None:
        steps.append("tell the places")

    async def head(session: Any) -> run_queue.Entry | None:
        steps.append("read the head")
        return None

    monkeypatch.setattr(run_queue, "states", states)
    monkeypatch.setattr(run_queue, "head", head)
    wake.waker._publish_places = publish
    assert asyncio.run(wake.waker.wake()) == 0
    assert steps == ["read the queue", "tell the places", "read the head"]


def test_the_emergency_stop_that_comes_on_while_an_entry_begins_ends_the_wake_up_before_the_next_head(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _owner()

    async def stop_comes_on(entry: run_queue.Entry) -> None:
        owner.stop_gate.remember(True)

    wake = _Wake(monkeypatch, owner, _entry("first"), _entry("second"), on_start=stop_comes_on)
    assert asyncio.run(wake.waker.wake()) == 1
    assert wake.started == ["first"] and wake.reads == 1  # the gate is read afresh at every turn


def test_the_card_of_a_queued_start_is_marked_while_it_begins_and_refused_to_every_other_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _owner()
    seen: list[tuple[set[str], tuple[int, str, str | None] | None]] = []

    async def while_starting(entry: run_queue.Entry) -> None:
        try:
            owner.check_can_start(entry.task_id)
            refused = None
        except ArtifactError as error:
            refused = (error.status, error.message, error.code)
        seen.append((set(owner.slots.starting), refused))

    wake = _Wake(monkeypatch, owner, _entry(), on_start=while_starting)
    assert asyncio.run(wake.waker.wake()) == 1
    assert seen == [({"card"}, BUSY)]
    assert owner.slots.starting == set()  # the mark goes when the start is over


def test_the_mark_of_a_queued_start_goes_when_the_start_fails_or_is_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _owner()

    async def fails(entry: run_queue.Entry) -> None:
        raise RuntimeError("the start failed")

    wake = _Wake(monkeypatch, owner, _entry(), on_start=fails)
    with pytest.raises(RuntimeError, match="the start failed"):
        asyncio.run(wake.waker.wake())
    assert owner.slots.starting == set()
    reached, never = asyncio.Event(), asyncio.Event()

    async def hangs(entry: run_queue.Entry) -> None:
        reached.set()
        await never.wait()

    second = _Wake(monkeypatch, owner, _entry(), on_start=hangs)

    async def scenario() -> set[str]:
        waking = asyncio.create_task(second.waker.wake())
        await reached.wait()
        marked = set(owner.slots.starting)
        waking.cancel()
        await asyncio.gather(waking, return_exceptions=True)
        assert marked == {"card"}
        return set(owner.slots.starting)

    assert asyncio.run(scenario()) == set()


def _api_start(owner: admission.Admission, task_id: str) -> str:
    """What the engine decides for a start through the API, in one synchronous step: ``refused``, ``queue`` or ``begin``."""
    refusal = owner.try_begin_start(task_id)
    if refusal is admission.StartRefusal.MUST_QUEUE:
        return "queue"
    return "begin" if refusal is None else "refused"


@pytest.mark.parametrize("api_first", [True, False])
def test_the_last_place_goes_to_one_of_an_api_start_and_a_queued_start_never_to_both(
    monkeypatch: pytest.MonkeyPatch, api_first: bool
) -> None:
    owner = _owner(max_runs=1)
    read, release, begun = asyncio.Event(), asyncio.Event(), asyncio.Event()
    hold_start = asyncio.Event()

    async def hold(entry: run_queue.Entry) -> None:
        begun.set()
        await hold_start.wait()

    wake = _Wake(monkeypatch, owner, _entry("queued"), on_start=hold)

    async def held_head(session: Any) -> run_queue.Entry | None:
        entry = await _Wake._head(wake, session)
        read.set()
        await release.wait()
        return entry

    monkeypatch.setattr(run_queue, "head", held_head)

    async def scenario() -> tuple[str, set[str]]:
        waking = asyncio.create_task(wake.waker.wake())
        await read.wait()
        answers: list[str] = []

        async def api() -> None:
            answers.append(_api_start(owner, "api"))

        if api_first:
            await asyncio.create_task(api())
            release.set()
        else:
            release.set()  # the wake-up is ready before the API task is created: it goes first
            await asyncio.create_task(api())
        await asyncio.sleep(0)
        marked = set(owner.slots.starting)
        hold_start.set()
        await waking
        return answers[0], marked

    answer, marked = asyncio.run(scenario())
    assert len(marked) == 1  # one start has the place, the other has not
    assert (answer, marked) in (("begin", {"api"}), ("queue", {"queued"}))
    assert wake.started == (["queued"] if marked == {"queued"} else [])


def _freeze_the_card(monkeypatch: pytest.MonkeyPatch, frozen: str) -> None:
    """An extra rule of the card, added at the one place the admission makes it: the card ``frozen`` is never free."""
    real = admission.Admission._card_hold

    def extra_rule(
        self: admission.Admission, task_id: str, *, own_job: bool = False
    ) -> admission.WakeHold | None:
        if task_id == frozen:
            return admission.WakeHold.BUSY
        return real(self, task_id, own_job=own_job)

    monkeypatch.setattr(admission.Admission, "_card_hold", extra_rule)


def test_an_extra_rule_of_the_card_refuses_a_start_through_the_engine(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    _freeze_the_card(monkeypatch, "frozen")
    began: list[str] = []

    async def start(task_id: str, *args: Any, **kwargs: Any) -> str:
        began.append(task_id)
        return "started"

    monkeypatch.setattr(engine, "_start", start)

    async def scenario() -> object:
        with pytest.raises(ArtifactError, match="already being processed"):
            await engine.start("frozen", "pipeline")
        return await engine.start("free", "pipeline")

    assert api.portal is not None
    assert api.portal.call(scenario) == "started"
    assert began == ["free"] and engine._slots.starting == set()


def test_the_same_extra_rule_of_the_card_holds_back_an_entry_of_the_queue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _freeze_the_card(monkeypatch, "frozen")
    owner = _owner()
    wake = _Wake(monkeypatch, owner, _entry("frozen"))
    assert asyncio.run(wake.waker.wake()) == 0
    assert wake.started == [] and owner.slots.starting == set()
    free = _Wake(monkeypatch, owner, _entry("free"))
    assert asyncio.run(free.waker.wake()) == 1
    assert free.started == ["free"]


# ── the start through the API, in the engine ─────────────────────────


def _hold_start(engine: RunEngine, monkeypatch: pytest.MonkeyPatch) -> tuple[asyncio.Event, ...]:
    """Replace ``_start`` on the instance by one that waits for ``release`` once the test has seen it ``entered``."""
    entered, release = asyncio.Event(), asyncio.Event()

    async def start(task_id: str, *args: Any, **kwargs: Any) -> str:
        entered.set()
        await release.wait()
        return "started"

    monkeypatch.setattr(engine, "_start", start)
    return entered, release


def _refusal_of(engine: RunEngine, task_id: str) -> tuple[int, str, str | None] | None:
    try:
        engine.check_can_start(task_id)
    except ArtifactError as error:
        return error.status, error.message, error.code
    return None


def test_a_second_start_of_a_card_whose_start_is_on_its_way_is_refused_at_once(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    entered, release = _hold_start(engine, monkeypatch)

    async def scenario() -> tuple[object, tuple[int, str, str | None], bool]:
        first = asyncio.create_task(engine.start("card", "pipeline"))
        await entered.wait()
        marked = engine._slots.busy("card")
        with pytest.raises(ArtifactError, match="already being processed") as refused:
            await engine.start("card", "pipeline")
        release.set()
        result = await first
        return result, (refused.value.status, refused.value.message, refused.value.code), marked

    assert api.portal is not None
    result, refused, marked = api.portal.call(scenario)
    assert result == "started" and marked is True
    assert refused == BUSY
    assert engine._slots.starting == set()  # the mark goes with the start


@pytest.mark.parametrize("limit", [None, 0], ids=["begins", "queues"])
def test_two_starts_of_one_card_in_the_same_turn_let_exactly_one_through(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, limit: int | None
) -> None:
    """The check and the mark of a start have no ``await`` between them: the second start meets the mark of the first."""
    engine = _engine(api)
    engine._slots.parallel_limit = limit  # 0: no place, the start queues
    begun: list[str] = []

    async def start(task_id: str, *args: Any, **kwargs: Any) -> str:
        begun.append("start")
        await asyncio.sleep(0)
        return "started"

    async def enqueue(task_id: str, request: dict[str, Any]) -> str:
        begun.append("enqueue")
        await asyncio.sleep(0)
        return "queued"

    monkeypatch.setattr(engine, "_start", start)
    monkeypatch.setattr(engine, "_enqueue", enqueue)

    async def scenario() -> tuple[object, object]:
        return await asyncio.gather(
            engine.start("card", "pipeline"),
            engine.start("card", "pipeline"),
            return_exceptions=True,
        )

    assert api.portal is not None
    first, second = api.portal.call(scenario)
    assert first == ("started" if limit is None else "queued")
    assert isinstance(second, ArtifactError) and second.status == 409
    assert begun == (["start"] if limit is None else ["enqueue"])
    assert engine._slots.starting == set() and engine._queue_mirror.queuing == set()


@pytest.mark.parametrize("how", ["fails", "cancelled"])
def test_the_mark_of_a_start_goes_when_the_start_fails_or_is_cancelled_and_the_card_can_start_again(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    engine = _engine(api)
    entered, release = asyncio.Event(), asyncio.Event()

    async def start(task_id: str, *args: Any, **kwargs: Any) -> str:
        entered.set()
        await release.wait()
        raise RuntimeError("the start failed")

    monkeypatch.setattr(engine, "_start", start)

    async def scenario() -> None:
        first = asyncio.create_task(engine.start("card", "pipeline"))
        await entered.wait()
        assert engine._slots.starting == {"card"}
        if how == "cancelled":
            first.cancel()
        else:
            release.set()
        with pytest.raises((RuntimeError, asyncio.CancelledError)):
            await first

    assert api.portal is not None
    api.portal.call(scenario)
    assert engine._slots.starting == set()
    assert _refusal_of(engine, "card") is None


def test_a_start_that_must_queue_is_refused_to_a_second_start_while_it_is_written_into_the_queue(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    engine._slots.parallel_limit = 0  # no place: the start queues
    entered, release = asyncio.Event(), asyncio.Event()

    async def enqueue(task_id: str, request: dict[str, Any]) -> str:
        entered.set()
        await release.wait()
        return "queued"

    monkeypatch.setattr(engine, "_enqueue", enqueue)

    async def scenario() -> tuple[object, tuple[int, str, str | None] | None, set[str]]:
        first = asyncio.create_task(engine.start("card", "pipeline"))
        await entered.wait()
        seen = _refusal_of(engine, "card")
        queuing = set(engine._queue_mirror.queuing)
        with pytest.raises(ArtifactError, match="already queued"):
            await engine.start("card", "pipeline")
        release.set()
        return await first, seen, queuing

    assert api.portal is not None
    result, seen, queuing = api.portal.call(scenario)
    assert result == "queued" and seen == QUEUED and queuing == {"card"}
    assert engine._queue_mirror.queuing == set()  # the mark goes with the write
    assert engine._slots.starting == set()  # a start that queues never held a place


def test_a_start_that_finds_no_room_in_the_quota_goes_from_the_start_mark_to_the_queue_mark_without_a_gap(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    entered, release = asyncio.Event(), asyncio.Event()

    async def start(task_id: str, *args: Any, **kwargs: Any) -> str:
        raise runner._NeedsQueueError("kind")

    async def enqueue(task_id: str, request: dict[str, Any]) -> str:
        entered.set()
        await release.wait()
        return "queued"

    monkeypatch.setattr(engine, "_start", start)
    monkeypatch.setattr(engine, "_enqueue", enqueue)

    async def scenario() -> tuple[object, tuple[int, str, str | None] | None, bool, set[str]]:
        first = asyncio.create_task(engine.start("card", "pipeline"))
        await entered.wait()
        seen = _refusal_of(engine, "card")  # refused as queued, not let through in a gap
        busy = engine._slots.busy("card")
        queuing = set(engine._queue_mirror.queuing)
        release.set()
        return await first, seen, busy, queuing

    assert api.portal is not None
    result, seen, busy, queuing = api.portal.call(scenario)
    assert (result, seen, busy, queuing) == ("queued", QUEUED, False, {"card"})
    assert engine._queue_mirror.queuing == set() and engine._slots.starting == set()


def test_a_dry_run_is_never_queued_at_a_limit(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    engine._slots.parallel_limit = 0
    entered, release = _hold_start(engine, monkeypatch)
    release.set()

    async def scenario() -> object:
        return await engine.start("card", "pipeline", dry_run=True)

    assert api.portal is not None
    assert api.portal.call(scenario) == "started"
    assert entered.is_set()  # the start ran at once, nothing was queued
    assert engine._queue_mirror.queuing == set() and engine._queue_mirror.queued == {}
