"""The table of the cards that wait for their children (ADR-182, migrations 0110 and 0111) and its one owner ``engine/card_waits.py``: what each function does to a
row, that a row exists only while it holds something, and that two of them at the same moment never both win (the claim of a continuation is a compare and
delete, so a parked card is continued once)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from openartifact.config import Settings
from openartifact.database import create_engine_for
from openartifact.engine import card_waits as waits
from openartifact.models import CardWait, Execution, Lane, Task

BLOCK = {"v": 1, "node_id": "n", "answer": "wake"}
PLACE = {"pipeline_id": "p", "stage_id": "s", "action_id": "a"}


@pytest.fixture
async def factory(migrated_settings: Settings) -> AsyncIterator[Callable[[], AsyncSession]]:
    engine = create_engine_for(migrated_settings)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


async def _card(factory: Callable[[], AsyncSession], number: int = 1) -> str:
    async with factory() as session:
        lane = (
            await session.execute(select(Lane.key).order_by(Lane.position).limit(1))
        ).scalar_one()
        task = Task(id=str(uuid.uuid4()), title="Parent", number=number, status=lane)
        session.add(task)
        await session.commit()
        return task.id


async def _do[T](
    factory: Callable[[], AsyncSession], step: Callable[[AsyncSession], Awaitable[T]]
) -> T:
    """One step of the owner in a session of its own that commits, as a caller does."""
    async with factory() as session:
        found = await step(session)
        await session.commit()
        return found


async def _remember(factory: Callable[[], AsyncSession], task: str, sender: int) -> None:
    await _do(factory, lambda s: waits.remember(s, task, sender=sender))


async def _park(
    factory: Callable[[], AsyncSession],
    task: str,
    execution: str,
    mode: str = waits.ALL_DONE,
    block: dict[str, Any] = BLOCK,
) -> None:
    await _do(
        factory,
        lambda s: waits.park(s, task, block=block, mode=mode, execution_id=execution),
    )


async def _row(factory: Callable[[], AsyncSession], task: str) -> waits.Row | None:
    async with factory() as session:
        return await waits.read(session, task)


async def _count(factory: Callable[[], AsyncSession]) -> int:
    async with factory() as session:
        return int(await session.scalar(select(func.count()).select_from(CardWait)) or 0)


async def test_park_writes_the_block_and_the_execution_and_keeps_a_wake_that_was_remembered_before(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    await _do(factory, lambda s: waits.remember(s, task, sender=7))
    await _do(
        factory,
        lambda s: waits.park(s, task, block=BLOCK, mode=waits.ALL_DONE, execution_id="e1"),
    )
    row = await _row(factory, task)
    assert row is not None and row.parked and row.block == BLOCK
    assert (row.mode, row.execution_id) == (waits.ALL_DONE, "e1")
    assert row.parked_at is not None
    assert (row.wake_count, row.wake_from) == (1, 7), (
        "the wake that came first is not lost by parking"
    )


async def test_parking_again_replaces_the_block_of_the_run_before(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    for execution in ("e1", "e2"):
        await _park(factory, task, execution, waits.EVERY_WAKE, {**BLOCK, "n": execution})
    row = await _row(factory, task)
    assert row is not None and row.execution_id == "e2" and row.block == {**BLOCK, "n": "e2"}
    assert await _count(factory) == 1, "one row for a card"


async def test_a_plain_wake_is_counted_and_the_first_sender_is_kept(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    for sender in (12, 13, 14):
        await _remember(factory, task, sender)
    row = await _row(factory, task)
    assert row is not None and not row.parked and row.remembered
    assert (row.wake_count, row.wake_from) == (3, 12)
    assert row.wake_at is not None


async def test_a_wake_with_a_place_is_kept_once_the_first_one_wins_and_it_is_no_plain_wake(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    await _do(factory, lambda s: waits.remember_place(s, task, place=PLACE, sender=5))
    await _do(
        factory,
        lambda s: waits.remember_place(s, task, place={**PLACE, "action_id": "other"}, sender=6),
    )
    row = await _row(factory, task)
    assert row is not None and row.wake_place == {**PLACE, "from": 5}
    assert row.wake_count == 0, "a place is not counted among the plain wakes"


async def test_taking_the_plain_wakes_hands_back_the_count_and_clears_them_but_not_the_place(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    await _do(factory, lambda s: waits.remember(s, task, sender=3))
    await _do(factory, lambda s: waits.remember(s, task, sender=4))
    await _do(factory, lambda s: waits.remember_place(s, task, place=PLACE, sender=9))
    taken = await _do(factory, lambda s: waits.take_remembered(s, task))
    assert taken == waits.Remembered(2, 3)
    row = await _row(factory, task)
    assert row is not None and row.wake_count == 0 and row.wake_from is None
    assert row.wake_place is not None, "the place is a request of its own and stays"
    assert await _do(factory, lambda s: waits.take_remembered(s, task)) is None


async def test_a_row_exists_only_while_it_holds_something(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    await _do(factory, lambda s: waits.remember(s, task, sender=1))
    assert await _count(factory) == 1
    await _do(factory, lambda s: waits.take_remembered(s, task))
    assert await _count(factory) == 0, "taking the last wake removes the row"
    await _do(factory, lambda s: waits.remember_place(s, task, place=PLACE, sender=1))
    assert await _do(factory, lambda s: waits.take_place(s, task)) == {**PLACE, "from": 1}
    assert await _count(factory) == 0
    assert await _do(factory, lambda s: waits.take_place(s, task)) is None


async def test_the_claim_of_a_continuation_removes_the_block_only_for_the_execution_that_parked(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    await _do(
        factory,
        lambda s: waits.park(s, task, block=BLOCK, mode=waits.ALL_DONE, execution_id="e2"),
    )
    assert not await _do(factory, lambda s: waits.claim_continuation(s, task, "e1")), (
        "a wake made for an earlier parking finds another block"
    )
    assert (row := await _row(factory, task)) is not None and row.parked
    assert await _do(factory, lambda s: waits.claim_continuation(s, task, "e2"))
    assert await _row(factory, task) is None


async def test_a_continuation_covers_the_plain_wakes_and_leaves_a_place_alone(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    await _do(
        factory,
        lambda s: waits.park(s, task, block=BLOCK, mode=waits.EVERY_WAKE, execution_id="e1"),
    )
    await _do(factory, lambda s: waits.remember(s, task, sender=2))
    await _do(factory, lambda s: waits.remember_place(s, task, place=PLACE, sender=2))
    assert await _do(factory, lambda s: waits.claim_continuation(s, task, "e1"))
    row = await _row(factory, task)
    assert row is not None and not row.parked
    assert row.wake_count == 0, "the run it starts reads the children, so it covers the wake"
    assert row.wake_place is not None, "a place is a request nothing else covers"


async def test_two_continuations_of_the_same_parking_at_the_same_moment_have_one_winner(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    await _do(
        factory,
        lambda s: waits.park(s, task, block=BLOCK, mode=waits.ALL_DONE, execution_id="e1"),
    )
    claims = await asyncio.gather(
        *[_do(factory, lambda s: waits.claim_continuation(s, task, "e1")) for _ in range(6)]
    )
    assert sorted(claims) == [False] * 5 + [True], "the closing logic behind the node runs once"


async def test_many_wakes_at_the_same_moment_are_all_counted(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    await asyncio.gather(*[_remember(factory, task, n) for n in range(1, 9)])
    row = await _row(factory, task)
    assert row is not None and row.wake_count == 8, "no wake is lost to another"
    assert row.wake_from is not None and 1 <= row.wake_from <= 8


async def test_release_ends_the_waiting_and_keeps_what_was_remembered(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    assert not await _do(factory, lambda s: waits.release(s, task)), "nothing was parked"
    await _do(
        factory,
        lambda s: waits.park(s, task, block=BLOCK, mode=waits.ALL_DONE, execution_id="e1"),
    )
    await _do(factory, lambda s: waits.remember(s, task, sender=2))
    assert await _do(factory, lambda s: waits.release(s, task))
    row = await _row(factory, task)
    assert row is not None and not row.parked and row.mode is None and row.execution_id is None
    assert row.wake_count == 1, "the plain wake stays until a run takes it or ends without parking"


async def test_a_plain_wake_is_dropped_only_from_a_card_that_is_not_parked(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    await _do(
        factory,
        lambda s: waits.park(s, task, block=BLOCK, mode=waits.EVERY_WAKE, execution_id="e1"),
    )
    await _do(factory, lambda s: waits.remember(s, task, sender=2))
    assert not await _do(factory, lambda s: waits.drop_plain(s, task))
    assert (row := await _row(factory, task)) is not None and row.wake_count == 1
    await _do(factory, lambda s: waits.release(s, task))
    assert await _do(factory, lambda s: waits.drop_plain(s, task))
    assert await _row(factory, task) is None
    assert not await _do(factory, lambda s: waits.drop_plain(s, task))


async def test_due_lists_the_cards_with_a_wake_to_deliver_and_nothing_else(
    factory: Callable[[], AsyncSession],
) -> None:
    parked_with_wake, parked_alone, wake_alone, place_alone = [
        await _card(factory, n) for n in (1, 2, 3, 4)
    ]
    for task in (parked_with_wake, parked_alone):
        await _park(factory, task, "e")
    await _do(factory, lambda s: waits.remember(s, parked_with_wake, sender=1))
    await _do(factory, lambda s: waits.remember(s, wake_alone, sender=1))
    await _do(factory, lambda s: waits.remember_place(s, place_alone, place=PLACE, sender=1))
    async with factory() as session:
        found = await waits.due(session)
    assert sorted(found) == sorted([parked_with_wake, place_alone]), (
        "a plain wake on a card that is not parked has nothing to continue; a parked card with no wake waits"
    )
    async with factory() as session:
        parked = await waits.parked_cards(session, [parked_with_wake, parked_alone, wake_alone])
    assert sorted(parked) == sorted([parked_with_wake, parked_alone])


async def test_the_row_goes_with_its_card(factory: Callable[[], AsyncSession]) -> None:
    task = await _card(factory)
    await _do(factory, lambda s: waits.remember(s, task, sender=1))
    async with factory() as session:
        await session.execute(delete(Task).where(Task.id == task))
        await session.commit()
    assert await _count(factory) == 0


async def _execution(factory: Callable[[], AsyncSession], task: str, status: str) -> str:
    async with factory() as session:
        execution = Execution(
            id=str(uuid.uuid4()), task_id=task, number=1, status=status, started_by="system"
        )
        session.add(execution)
        await session.commit()
        return execution.id


async def test_the_mark_of_a_queued_continuation_is_set_only_while_the_row_holds_the_block_of_the_run_it_was_made_for(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    assert not await _do(
        factory, lambda s: waits.mark_continuing(s, task, parked_by="e1", queued="q1")
    ), "no row, nothing is marked"
    await _park(factory, task, "e1")
    assert not await _do(
        factory, lambda s: waits.mark_continuing(s, task, parked_by="other", queued="q1")
    )
    assert (row := await _row(factory, task)) is not None and row.continuing_id is None
    assert await _do(factory, lambda s: waits.mark_continuing(s, task, parked_by="e1", queued="q1"))
    assert (row := await _row(factory, task)) is not None and row.continuing_id == "q1"
    await _park(
        factory, task, "e2"
    )  # the card is parked again by a later run: no continuation is on its way
    assert (row := await _row(factory, task)) is not None and row.continuing_id is None


async def test_the_claim_of_a_continuation_removes_the_mark_with_the_block(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    await _park(factory, task, "e1")
    await _do(factory, lambda s: waits.mark_continuing(s, task, parked_by="e1", queued="q1"))
    assert await _do(factory, lambda s: waits.claim_continuation(s, task, "e1"))
    assert await _row(factory, task) is None, "the parked state, the mark and the row are gone"


async def test_ending_the_waiting_removes_the_parked_state_and_the_plain_wakes_only_for_the_run_that_parked(
    factory: Callable[[], AsyncSession],
) -> None:
    task = await _card(factory)
    await _park(factory, task, "e1")
    await _do(factory, lambda s: waits.remember(s, task, sender=3))
    await _do(factory, lambda s: waits.remember_place(s, task, place=PLACE, sender=4))
    await _do(factory, lambda s: waits.mark_continuing(s, task, parked_by="e1", queued="q1"))
    assert not await _do(factory, lambda s: waits.end_waiting(s, task, parked_by="other")), (
        "a later parking is not touched by the end of an earlier run"
    )
    assert (row := await _row(factory, task)) is not None and row.parked and row.wake_count == 1
    assert await _do(factory, lambda s: waits.end_waiting(s, task, parked_by="e1"))
    row = await _row(factory, task)
    assert row is not None and not row.parked and row.continuing_id is None
    assert (row.wake_count, row.wake_from) == (0, None), "the plain wakes covered nothing: gone"
    assert row.wake_place == {**PLACE, "from": 4}, (
        "a place is a request to start the card: it stays"
    )
    assert not await _do(factory, lambda s: waits.end_waiting(s, task, parked_by="e1")), "once"


async def test_the_pass_over_the_parked_cards_reads_each_of_them_and_nothing_else(
    factory: Callable[[], AsyncSession],
) -> None:
    assert await _do(factory, lambda s: waits.all_parked(s)) == []
    one, two, none = [await _card(factory, n) for n in (1, 2, 3)]
    await _park(factory, one, "e1")
    await _park(factory, two, "e2", waits.EVERY_WAKE)
    await _do(factory, lambda s: waits.remember(s, none, sender=1))
    found = await _do(factory, lambda s: waits.all_parked(s))
    assert [(r.task_id, r.mode) for r in found] == [(one, waits.ALL_DONE), (two, waits.EVERY_WAKE)]


async def test_the_start_of_the_application_keeps_the_wake_of_a_card_with_a_start_that_has_not_ended(
    factory: Callable[[], AsyncSession],
) -> None:
    queued, running, finished, none = [await _card(factory, n) for n in (1, 2, 3, 4)]
    await _execution(factory, queued, "queued")
    await _execution(factory, running, "running")
    await _execution(factory, finished, "done")
    for task in (queued, running, finished, none):
        await _remember(factory, task, 1)
    assert await _do(factory, lambda s: waits.drop_unparked_plain(s)) == 2
    assert {t: (await _row(factory, t)) is not None for t in (queued, running, finished, none)} == {
        queued: True,
        running: True,
        finished: False,
        none: False,
    }
