"""The rounds of an agent step are written while it works (card #430, ADR-130): when, how they are cut, masked and counted, and what a
step that points to them gives back. The guards' views over them are in ``test_guard_agent_views.py``."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from openartifact.agents.client import Completion, ProviderError, ToolCall
from openartifact.agents.runtime import run_node
from openartifact.agents.tools import Tool
from openartifact.config import Settings
from openartifact.database import create_engine_for
from openartifact.engine import storage
from openartifact.engine.agent_turns import RUN_BYTES, TurnLog, TurnStore, expand, fit
from openartifact.engine.history import Changes, ExecutionHistory
from openartifact.models import AgentTurn, Execution, Lane, Task
from tests.helpers import db_session_context
from tests.test_agent_loop import WEATHER, Recorder, _asks, _box, _with_tools
from tests.test_agent_runtime import OK, VIEW, Scripted


@pytest.fixture
async def factory(migrated_settings: Settings) -> AsyncIterator[Callable[[], AsyncSession]]:
    engine = create_engine_for(migrated_settings)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


async def _execution(factory: Callable[[], AsyncSession], number: int = 1) -> str:
    async with factory() as session:
        lane = (
            await session.execute(select(Lane.key).order_by(Lane.position).limit(1))
        ).scalar_one()
        task = Task(id=str(uuid.uuid4()), title="T", number=number, status=lane)
        session.add(task)
        await session.flush()
        execution = Execution(
            id=str(uuid.uuid4()), task_id=task.id, number=1, status="running", started_by="user"
        )
        session.add(execution)
        await session.commit()
        return execution.id


def _log(
    factory: Callable[[], AsyncSession], execution_id: str, node_id: str = "n1", **more: Any
) -> TurnLog:
    return TurnLog(TurnStore(factory), execution_id, node_id, **more)


def _talks(said: str, *calls: tuple[str, str, str]) -> Completion:
    return Completion(said, "tool_calls", 3, 1, 4, 200, tuple(ToolCall(*c) for c in calls))


# ── when a round is written ──────────────────────────────────────────


async def test_a_round_is_in_the_database_while_its_tool_call_still_runs(
    factory: Callable[[], AsyncSession],
) -> None:
    """The acceptance of the card: the rounds so far are readable before the step ends (the step has no row until then)."""
    execution = await _execution(factory)
    log = _log(factory, execution)
    inside = asyncio.Event()
    release = asyncio.Event()

    async def slow(arguments: dict[str, Any]) -> str:
        inside.set()
        await release.wait()
        return "Sunny"

    script = Scripted(_talks("Let me look.", ("c1", "weather", '{"city": "Bonn"}')), OK)
    work = asyncio.create_task(
        run_node(
            _with_tools(),
            VIEW,
            "key",
            complete=script.complete,
            sleep=script.sleep,
            open_tools=_box(Tool("weather", "", WEATHER, slow)),
            turns=log,
        )
    )
    await asyncio.wait_for(inside.wait(), 5)
    visit, rounds = await TurnStore(factory).load(execution, "n1")
    assert visit == 1 and [r["turn"] for r in rounds] == [1], "the round is there, the step is not"
    first = rounds[0]
    assert first["text"] == "Let me look." and first["finish_reason"] == "tool_calls"
    assert first["tool_calls"] == [], "the call has no result yet"
    assert [a["tool"] for a in first["asked"]] == ["weather"]
    assert first["prompts"]["user"] == "Ticket: Login is broken", (
        "the prompts are there for the live view"
    )
    release.set()
    result = await asyncio.wait_for(work, 5)
    _, rounds = await TurnStore(factory).load(execution, "n1")
    assert [r["turn"] for r in rounds] == [1, 2] and rounds[1]["text"] == "Fine"
    (call,) = rounds[0]["tool_calls"]
    assert (call["tool"], call["result"], call["error"]) == ("weather", "Sunny", False)
    assert len(call["args_key"]) == 12 and call["result_chars"] == len("Sunny")
    assert "asked" not in rounds[0], "the second write has the results instead"
    assert result.detail is not None
    assert result.detail["turns_visit"] == 1 and "turns" not in result.detail, (
        "the rounds exist once"
    )


async def test_a_stop_in_the_middle_of_a_tool_call_keeps_the_rounds_so_far(
    factory: Callable[[], AsyncSession],
) -> None:
    execution = await _execution(factory)
    log = _log(factory, execution)
    inside = asyncio.Event()

    async def hangs(arguments: dict[str, Any]) -> str:
        inside.set()
        await asyncio.sleep(60)
        return "never"

    script = Scripted(_talks("First I search.", ("c1", "weather", "{}")), OK)
    work = asyncio.create_task(
        run_node(
            _with_tools(),
            VIEW,
            "key",
            complete=script.complete,
            sleep=script.sleep,
            open_tools=_box(Tool("weather", "", WEATHER, hangs)),
            turns=log,
        )
    )
    await asyncio.wait_for(inside.wait(), 5)
    work.cancel()  # a stop of the run cancels the task of the node
    with pytest.raises(asyncio.CancelledError):
        await work
    _, rounds = await TurnStore(factory).load(execution, "n1")
    assert [r["text"] for r in rounds] == ["First I search."]


async def test_a_failed_request_is_a_round_with_its_attempts_and_its_error(
    factory: Callable[[], AsyncSession],
) -> None:
    execution = await _execution(factory)
    script = Scripted(
        _talks("Searching.", ("c1", "weather", "{}")),
        ProviderError("HTTP 429: slow down", status=429, transient=False),
        ProviderError("HTTP 429: slow down", status=429, transient=False),
    )
    await run_node(
        _with_tools(),
        VIEW,
        "key",
        complete=script.complete,
        sleep=script.sleep,
        open_tools=_box(Tool("weather", "", WEATHER, Recorder("ok"))),
        turns=_log(factory, execution),
    )
    _, rounds = await TurnStore(factory).load(execution, "n1")
    failed = rounds[1]
    assert failed["error"] and failed["attempts"][0]["http_status"] == 429
    assert failed["text"] is None and failed["started_at"]


async def test_a_second_visit_of_the_same_node_is_kept_apart(
    factory: Callable[[], AsyncSession],
) -> None:
    """A loop (or a retry) runs the node again in the same execution: its rounds are the next visit, not an overwrite."""
    execution = await _execution(factory)
    for _ in range(2):
        script = Scripted(OK)
        await run_node(
            _with_tools(),
            VIEW,
            "key",
            complete=script.complete,
            sleep=script.sleep,
            turns=_log(factory, execution),
        )
    store = TurnStore(factory)
    assert (await store.load(execution, "n1"))[0] == 2
    assert len((await store.load(execution, "n1", 1))[1]) == 1
    assert len((await store.load(execution, "n1", 2))[1]) == 1


async def test_when_the_database_fails_the_step_keeps_its_rounds_itself(
    factory: Callable[[], AsyncSession], caplog: pytest.LogCaptureFixture
) -> None:
    """A round that could not be written is not lost: no ``turns_visit``, the step holds ``turns`` as before; the agent goes on."""
    log = _log(factory, "no-such-execution")  # the foreign key refuses every write
    script = Scripted(OK)
    result = await run_node(
        _with_tools(), VIEW, "key", complete=script.complete, sleep=script.sleep, turns=log
    )
    assert result.outcome == "pass" and result.detail is not None
    assert len(result.detail["turns"]) == 1 and "turns_visit" not in result.detail
    assert "could not be stored" in caplog.text and "Fine" not in caplog.text


# ── what is kept ─────────────────────────────────────────────────────


async def test_a_secret_is_masked_in_every_stored_round(
    factory: Callable[[], AsyncSession],
) -> None:
    execution = await _execution(factory)
    secret = "hunter2-token-value"
    script = Scripted(_talks(f"I use {secret}.", ("c1", "weather", f'{{"key": "{secret}"}}')), OK)
    await run_node(
        _with_tools(),
        VIEW,
        "key",
        complete=script.complete,
        sleep=script.sleep,
        open_tools=_box(Tool("weather", "", WEATHER, Recorder(f"echo {secret}"))),
        turns=_log(factory, execution, secrets=[secret]),
    )
    async with factory() as session:
        raw = (await session.execute(text("SELECT payload FROM run_agent_turns"))).scalars().all()
    assert raw and all(secret not in row for row in raw)
    assert any("***" in row for row in raw)


async def test_a_result_is_kept_as_the_model_read_it_and_says_it_was_cut(
    factory: Callable[[], AsyncSession],
) -> None:
    execution = await _execution(factory)
    script = Scripted(_asks(("c1", "weather", "{}")), OK)
    await run_node(
        _with_tools(tool_result_chars=12000),
        VIEW,
        "key",
        complete=script.complete,
        sleep=script.sleep,
        open_tools=_box(Tool("weather", "", WEATHER, Recorder("y" * 13000))),
        turns=_log(factory, execution),
    )
    (call,) = (await TurnStore(factory).load(execution, "n1"))[1][0]["tool_calls"]
    assert call["result"].startswith("y" * 12000) and "[cut for the model:" in call["result"]
    assert call["result_cut"] is True and call["result_chars"] == 13000


async def test_a_result_of_100000_characters_is_stored_whole_and_one_of_a_million_is_cut_by_the_store(
    factory: Callable[[], AsyncSession],
) -> None:
    """The default limit of the node (100000) keeps a result as the model read it; a limit of two million lets a longer one through the loop and
    the store cuts it at the step output limit with its note, without losing the round (ADR-170)."""
    from openartifact.engine.storage import STEP_OUTPUT_CHARS

    # the step output limit follows the size of a value (960 Ki characters at the default, card #632 WP5): a result over it is cut by the store
    for limit, size in ((None, 100_000), (2_000_000, 1_200_000)):
        execution = await _execution(factory, number=1 if limit is None else 2)
        script = Scripted(_asks(("c1", "weather", "{}")), OK)
        result = await run_node(
            _with_tools(**({} if limit is None else {"tool_result_chars": limit})),
            VIEW,
            "key",
            complete=script.complete,
            sleep=script.sleep,
            open_tools=_box(Tool("weather", "", WEATHER, Recorder("z" * size))),
            turns=_log(factory, execution),
        )
        assert result.outcome == "pass"
        (call,) = (await TurnStore(factory).load(execution, "n1"))[1][0]["tool_calls"]
        assert call["result_chars"] == size and call["result_cut"] is False
        if size <= STEP_OUTPUT_CHARS:
            assert call["result"] == "z" * size and "cut" not in call
        else:
            assert call["cut"] is True and call["result"].startswith("z" * STEP_OUTPUT_CHARS)
            assert call["result"].endswith(
                f"[truncated: {size - STEP_OUTPUT_CHARS} characters left out]"
            )


def test_an_entry_longer_than_the_limit_is_cut_and_marked_not_dropped_quietly() -> None:
    payload = {
        "text": "t" * 300,
        "tool_calls": [
            {"tool": "a", "arguments": "{}", "result": "r" * 300},
            {"tool": "b", "arguments": "{}", "result": "short"},
        ],
    }
    kept, _ = fit(payload, 100, 10_000_000)
    assert kept["text_cut"] is True and "[truncated: 200 characters left out]" in kept["text"]
    first, second = kept["tool_calls"]
    assert first["cut"] is True and "[truncated: 200 characters left out]" in first["result"]
    assert "cut" not in second and second["result"] == "short"


def test_a_round_beyond_the_room_of_the_execution_keeps_its_numbers_and_says_so() -> None:
    payload = {
        "text": "t" * 5000,
        "tokens": 42,
        "prompts": {"system": "s", "user": "u"},
        "tool_calls": [
            {
                "tool": "a",
                "args_key": "abc",
                "arguments": "{}",
                "result": "r" * 5000,
                "error": False,
            }
        ],
    }
    kept, size = fit(payload, 10_000, 1000)
    assert kept["omitted"] == "run_limit" and kept["tokens"] == 42 and kept["text_chars"] == 5000
    assert "text" not in kept and "prompts" not in kept and size < 1000
    (call,) = kept["tool_calls"]
    assert (call["tool"], call["args_key"], call["cut"], call["result"]) == ("a", "abc", True, "")


async def test_the_limit_of_the_execution_counts_all_its_agent_steps_together(
    factory: Callable[[], AsyncSession],
) -> None:
    execution = await _execution(factory)
    store = TurnStore(factory)
    big = {"text": "x" * 4000, "tokens": 1}
    started = datetime.now(UTC)
    for node, number in (("n1", 1), ("n2", 1), ("n2", 2)):
        await store.save(
            execution, node, 1, number, big, started_at=started, entry_chars=10_000, run_bytes=9000
        )
    kept = [(r["turn"], "omitted" in r) for r in (await store.load(execution, "n2"))[1]]
    assert kept == [(1, False), (2, True)], "the third round did not fit what the first two left"
    assert RUN_BYTES == 8 * 1024 * 1024


async def test_writing_a_round_again_replaces_it_and_keeps_its_start(
    factory: Callable[[], AsyncSession],
) -> None:
    execution = await _execution(factory)
    store = TurnStore(factory)
    begun = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)
    for payload in ({"text": "a"}, {"text": "ab", "tool_calls": [{"tool": "t"}]}):
        await store.save(
            execution, "n1", 1, 1, payload, started_at=begun, entry_chars=100, run_bytes=RUN_BYTES
        )
    async with factory() as session:
        rows = (await session.scalars(select(AgentTurn))).all()
    assert len(rows) == 1 and rows[0].payload["text"] == "ab"
    compact = {"separators": (",", ":"), "ensure_ascii": False}
    expected = (
        len(json.dumps(rows[0].payload, **compact).encode())  # type: ignore[arg-type]
        + len(rows[0].said or "")
        + len(json.dumps({"calls": rows[0].calls}, **compact).encode())  # type: ignore[arg-type]
    )
    assert rows[0].size == expected, (
        "the size counts the whole row: the payload and what the views read"
    )
    assert rows[0].calls == [
        {
            "tool": "t",
            "tool_node": None,
            "args_key": None,
            "result_chars": None,
            "is_error": False,
            "cut": False,
            "duration_ms": None,
        }
    ]
    assert rows[0].started_at == begun.replace(tzinfo=None)
    assert rows[0].finished_at > rows[0].started_at


# ── the step that points to them ─────────────────────────────────────


async def test_a_step_with_a_visit_gets_its_rounds_back_and_an_old_one_is_left_alone(
    factory: Callable[[], AsyncSession],
) -> None:
    execution = await _execution(factory)
    await TurnStore(factory).save(
        execution,
        "n1",
        3,
        1,
        {"text": "hi"},
        started_at=datetime.now(UTC),
        entry_chars=100,
        run_bytes=RUN_BYTES,
    )
    async with factory() as session:
        got = await expand(session, execution, "n1", {"model": "m", "turns_visit": 3})
        old = await expand(session, execution, "n1", {"model": "m", "turns": [{"text": "kept"}]})
        none = await expand(session, execution, "n1", None)
    assert got == {
        "model": "m",
        "turns_visit": 3,
        "turns": [{"text": "hi", "tool_calls": [], "turn": 1}],
    }
    assert old == {"model": "m", "turns": [{"text": "kept"}]} and none is None


# ── with the execution ───────────────────────────────────────────────


async def test_the_rounds_are_counted_in_the_data_of_executions_and_go_with_them(
    migrated_settings: Settings, factory: Callable[[], AsyncSession]
) -> None:
    execution = await _execution(factory)
    store = TurnStore(factory)

    async def write(said: str) -> None:
        await store.save(
            execution,
            "n1",
            1,
            1,
            {"text": said},
            started_at=datetime.now(UTC),
            entry_chars=1000,
            run_bytes=RUN_BYTES,
        )

    await write("x" * 500)
    async with db_session_context(migrated_settings) as session:
        counted = await storage.run_data_bytes(session)
        assert counted >= 500, "the rounds count in storage_run_data_mib"
        await storage.empty_step_data(session, [execution])
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(AgentTurn)) == 0

    await write("again")
    async with db_session_context(migrated_settings) as session:
        task_id = await session.scalar(select(Execution.task_id).where(Execution.id == execution))
        await ExecutionHistory.remove(session, str(task_id), [execution], Changes())
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(AgentTurn)) == 0


async def _delete_with_foreign_keys(settings: Settings, statement: str, **values: str) -> None:
    """Plain SQL on a connection of the application's own engine, so the per-connection pragma is the real one (it is checked, not assumed)."""
    engine = create_engine_for(settings)
    try:
        async with engine.begin() as connection:
            assert (await connection.execute(text("PRAGMA foreign_keys"))).scalar_one() == 1
            await connection.execute(text(statement), values)
    finally:
        await engine.dispose()


async def _write_round(
    factory: Callable[[], AsyncSession], execution: str, node_id: str, said: str
) -> None:
    await TurnStore(factory).save(
        execution,
        node_id,
        1,
        1,
        {"text": said},
        started_at=datetime.now(UTC),
        entry_chars=1000,
        run_bytes=RUN_BYTES,
    )


async def _rounds_per_execution(factory: Callable[[], AsyncSession]) -> dict[str, int]:
    async with factory() as session:
        rows = await session.execute(
            select(AgentTurn.execution_id, func.count()).group_by(AgentTurn.execution_id)
        )
        return {execution: count for execution, count in rows}


async def test_deleting_an_execution_row_removes_its_rounds_and_leaves_those_of_another(
    migrated_settings: Settings, factory: Callable[[], AsyncSession]
) -> None:
    gone = await _execution(factory)
    kept = await _execution(factory, number=2)
    for execution in (gone, kept):
        await _write_round(factory, execution, "n1", "x")
        await _write_round(factory, execution, "n2", "y")
    assert await _rounds_per_execution(factory) == {gone: 2, kept: 2}

    await _delete_with_foreign_keys(
        migrated_settings, "DELETE FROM executions WHERE id = :id", id=gone
    )

    assert await _rounds_per_execution(factory) == {kept: 2}


async def test_deleting_a_card_removes_its_executions_and_their_rounds_and_leaves_the_others(
    migrated_settings: Settings, factory: Callable[[], AsyncSession]
) -> None:
    """The chain card, execution, rounds is the database's own: nothing in the application deletes the rounds of a card that goes."""
    gone = await _execution(factory)
    kept = await _execution(factory, number=2)
    for execution in (gone, kept):
        await _write_round(factory, execution, "n1", "x")
    async with factory() as session:
        card = await session.scalar(select(Execution.task_id).where(Execution.id == gone))

    await _delete_with_foreign_keys(
        migrated_settings, "DELETE FROM tasks WHERE id = :id", id=str(card)
    )

    assert await _rounds_per_execution(factory) == {kept: 1}
    async with factory() as session:
        assert await session.scalar(select(Execution.id).where(Execution.id == gone)) is None
        assert await session.scalar(select(Execution.id).where(Execution.id == kept)) == kept


async def test_two_agent_nodes_of_one_execution_keep_their_rounds_apart_and_both_go_with_it(
    migrated_settings: Settings, factory: Callable[[], AsyncSession]
) -> None:
    execution = await _execution(factory)
    for node_id, script in (
        ("n1", Scripted(_talks("n1 looks.", ("c1", "weather", '{"city": "Bonn"}')), OK)),
        ("n2", Scripted(Completion("n2 answers.", "stop", 5, 2, 7, 200))),
    ):

        async def weather(arguments: dict[str, Any]) -> str:
            return "Sunny"

        await run_node(
            _with_tools(),
            VIEW,
            "key",
            complete=script.complete,
            sleep=script.sleep,
            open_tools=_box(Tool("weather", "", WEATHER, weather)),
            turns=_log(factory, execution, node_id),
        )

    store = TurnStore(factory)
    first_visit, first = await store.load(execution, "n1")
    second_visit, second = await store.load(execution, "n2")
    assert (first_visit, second_visit) == (1, 1), "each node has its own visits"
    assert [(r["turn"], r["text"]) for r in first] == [(1, "n1 looks."), (2, "Fine")]
    assert [(r["turn"], r["text"]) for r in second] == [(1, "n2 answers.")]
    async with factory() as session:
        stored = (
            await session.execute(
                select(AgentTurn.node_id, AgentTurn.turn)
                .where(AgentTurn.execution_id == execution)
                .order_by(AgentTurn.node_id, AgentTurn.turn)
            )
        ).all()
    assert [tuple(row) for row in stored] == [("n1", 1), ("n1", 2), ("n2", 1)]

    await _delete_with_foreign_keys(
        migrated_settings, "DELETE FROM executions WHERE id = :id", id=execution
    )

    assert await _rounds_per_execution(factory) == {}
