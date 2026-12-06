"""The run of an assistant session (card #268, ADR-127 addendum): the loop against a fake model, the transcript, the limits, stop and
emergency stop, one session at a time, the recovery after a restart, the allow-list and the secret."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Awaitable, Callable, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import database
from openartifact.api.board_tools import BoardTools
from openartifact.app import _create_app
from openartifact.assistant import session as run
from openartifact.assistant import store
from openartifact.assistant.config import AssistantError
from openartifact.assistant.freeze import freeze_assistant
from openartifact.assistant.prompt import SYSTEM_PROMPT
from openartifact.assistant.session import AssistantBusyError, AssistantStateError
from openartifact.comments.schemas import Author
from openartifact.config import Settings
from openartifact.models.enums import CreatedBy, StartedBy
from tests.agent_support import (
    API_KEY,
    HEADERS,
    SECURE,
    FakeLlm,
    completion,
    fake_llm,
    make_provider,
)
from tests.helpers import wait_until

URL = "/api/settings/assistant"


def tool_call(name: str, arguments: dict[str, Any] | str, call_id: str = "c1") -> dict[str, Any]:
    body = completion("", finish="tool_calls")
    body["choices"][0]["message"]["tool_calls"] = [
        {
            "id": call_id,
            "type": "function",
            "function": {
                "name": name,
                "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments),
            },
        }
    ]
    return body


@pytest.fixture
def llm() -> Generator[FakeLlm, None, None]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def api(migrated_settings: Settings, llm: FakeLlm) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS) as c:
        provider = make_provider(c, llm)
        response = c.put(
            URL,
            json={
                "provider_id": provider["id"],
                "model": "small",
                "enabled_tools": ["list_pipelines", "list_comments", "create_artifact"],
            },
        )
        assert response.status_code == 200, response.text
        yield c


def call[T](client: TestClient, work: Callable[[], Awaitable[T]]) -> T:
    assert client.portal is not None
    return client.portal.call(work)


def start(client: TestClient, text: str = "What pipelines exist?") -> str:
    return call(client, lambda: run.start_session(client.app, text))  # type: ignore[arg-type]


def read(client: TestClient, session_id: str) -> store.SessionRead:
    async def go() -> store.SessionRead:
        async with database.new_session() as db:
            return await store.get_session(db, session_id)

    return call(client, go)


def finished(client: TestClient, session_id: str, timeout: float = 15) -> store.SessionRead:
    return wait_until(
        lambda: read(client, session_id), lambda found: found.status != "running", timeout
    )


def publishes(client: TestClient) -> list[tuple[str, dict[str, Any]]]:
    seen: list[tuple[str, dict[str, Any]]] = []
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish

    def spy(event_type: str, data: dict[str, Any]) -> Any:
        seen.append((event_type, data))
        return original(event_type, data)

    bus.publish = spy
    return seen


def test_a_session_with_one_tool_call_and_an_answer(api: TestClient, llm: FakeLlm) -> None:
    llm.script = [
        (200, tool_call("list_pipelines", {})),
        (200, completion("There are none yet.")),
    ]
    seen = publishes(api)
    session_id = start(api)
    done = finished(api, session_id)
    assert done.status == "done" and done.error is None
    messages = done.messages or []
    assert [m.role for m in messages] == ["user", "assistant", "tool", "assistant"]
    assert messages[0].text == "What pipelines exist?"
    assert [(c["name"], c["ok"]) for c in messages[1].tool_calls] == [("list_pipelines", True)]
    assert messages[3].text == "There are none yet." and messages[3].tokens == 18
    assert done.tokens_in == 22 and done.tokens_out == 14
    # the model got the fixed prompt, the user's message and only the tools of the allow-list
    first = llm.completions()[0]["json"]
    assert first["messages"][0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert first["messages"][1] == {"role": "user", "content": "What pipelines exist?"}
    assert {t["function"]["name"] for t in first["tools"]} == {"list_pipelines", "list_comments"}
    types = [t for t, _ in seen if t.startswith("assistant.")]
    assert types.count("assistant.turn") == 4 and types.count("assistant.tool_call") == 2


def test_the_events_carry_no_arguments_and_no_texts(api: TestClient, llm: FakeLlm) -> None:
    llm.script = [
        (200, tool_call("list_comments", {"artifact": "needle-argument"})),
        (200, completion("needle-answer")),
    ]
    seen = publishes(api)
    session_id = start(api, "needle-question")
    finished(api, session_id)
    events = [(t, d) for t, d in seen if t.startswith("assistant.")]
    assert events
    assert all(d["session_id"] == session_id for _, d in events)
    assert "needle" not in json.dumps(events)
    assert {k for t, d in events if t == "assistant.tool_call" for k in d} <= {
        "session_id",
        "turn",
        "state",
        "tool",
        "ok",
        "duration_ms",
    }


def test_a_finished_round_is_published_with_the_split_of_its_tokens(
    api: TestClient, llm: FakeLlm
) -> None:
    llm.script = [
        (200, tool_call("list_pipelines", {})),
        (200, completion("There are none yet.")),
    ]
    seen = publishes(api)
    finished(api, start(api))
    rounds = [d for t, d in seen if t == "assistant.turn" and d["state"] == "finished"]
    assert [
        (d["turn"], d["tokens"], d["prompt_tokens"], d["completion_tokens"], d["total_tokens"])
        for d in rounds
    ] == [(1, 18, 11, 7, 18), (2, 18, 11, 7, 36)]
    assert {k for t, d in seen if t == "assistant.turn" for k in d} <= {
        "session_id",
        "turn",
        "state",
        "finish_reason",
        "tokens",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "tool_calls",
        "wrap_up",
        "error",
    }


def test_the_iteration_limit_ends_it_as_limit(api: TestClient, llm: FakeLlm) -> None:
    api.put(URL, json={"max_iterations": 1})
    llm.script = [
        (200, tool_call("list_pipelines", {})),
        (200, completion("From what I found: nothing.")),
    ]
    done = finished(api, start(api))
    assert done.status == "limit"
    assert (done.messages or [])[-1].text == "From what I found: nothing."
    assert "tools" not in llm.completions()[1]["json"]  # the final request is made without tools


def test_the_time_limit_ends_it_as_limit(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.put(URL, json={"total_timeout_seconds": 1})

    async def slow(self: BoardTools) -> list[dict[str, Any]]:
        await asyncio.sleep(1.2)
        return []

    monkeypatch.setattr(BoardTools, "list_pipelines", slow)
    llm.script = [
        (200, tool_call("list_pipelines", {})),
        (200, completion("I ran out of time.")),
    ]
    done = finished(api, start(api))
    assert done.status == "limit"
    assert (done.messages or [])[-1].text == "I ran out of time."


def test_stop_ends_it_as_stopped_and_keeps_the_transcript(api: TestClient, llm: FakeLlm) -> None:
    llm.script = [(200, tool_call("list_pipelines", {})), (200, completion("late"), None, 5)]
    session_id = start(api)
    wait_until(lambda: len(llm.completions()), lambda n: n == 2)
    assert call(api, lambda: run.stop_session(api.app, session_id)) is True  # type: ignore[arg-type]
    done = read(api, session_id)
    assert done.status == "stopped" and done.error is None and done.ended_at is not None
    # what was done before the stop is kept: the user's message, the first request with its tool call and the result
    assert [m.role for m in done.messages or []] == ["user", "assistant", "tool"]
    assert call(api, lambda: run.stop_session(api.app, session_id)) is False  # type: ignore[arg-type]


def test_the_emergency_stop_ends_a_running_session(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run, "WATCH_SECONDS", 0.05)
    llm.script = [(200, completion("late"), None, 5)]
    session_id = start(api)
    wait_until(lambda: len(llm.completions()), lambda n: n == 1)
    call(api, lambda: api.app.state.engine.set_stop(True))  # type: ignore[attr-defined]
    try:
        done = finished(api, session_id)
        assert done.status == "stopped" and done.error == "Emergency stop"
        with pytest.raises(AssistantError, match="emergency stop is on"):
            start(api)  # while it is on, no session starts
    finally:
        call(api, lambda: api.app.state.engine.set_stop(False))  # type: ignore[attr-defined]


def test_a_second_start_while_one_runs_is_busy(api: TestClient, llm: FakeLlm) -> None:
    llm.script = [(200, completion("slow"), None, 1.5)]
    session_id = start(api)
    with pytest.raises(AssistantBusyError):
        start(api, "another")
    assert finished(api, session_id).status == "done"
    assert finished(api, start(api, "after")).status == "done"  # free again


def after_shutdown(settings: Settings, session_id: str) -> tuple[str, str | None]:
    """The stored status and error of a session, read from the file once the application is down."""
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        row = db.execute(
            "SELECT status, error FROM assistant_sessions WHERE id = ?", (session_id,)
        ).fetchone()
    return (row[0], row[1])


def test_the_end_of_the_application_ends_a_running_session_before_the_database_closes(
    migrated_settings: Settings, llm: FakeLlm
) -> None:
    llm.script = [(200, completion("slow"), None, 3)]
    with TestClient(
        _create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS
    ) as client:
        provider = make_provider(client, llm)
        assert (
            client.put(URL, json={"provider_id": provider["id"], "model": "small"}).status_code
            == 200
        )
        session_id = start(client)
        task = client.app.state.assistant_run.task  # type: ignore[attr-defined]
        wait_until(lambda: len(llm.completions()), lambda n: n >= 1, 15)
    # the shutdown waited for the run: it did not live on to open a connection after the engine was disposed
    assert task.done()
    assert after_shutdown(migrated_settings, session_id) == ("failed", "Interrupted by restart")


def test_a_session_left_running_is_closed_at_the_start(api: TestClient) -> None:
    async def make() -> str:
        async with database.new_session() as db:
            created = await store.create_session(db, {"provider": "P"}, "left behind")
            await db.commit()
            return created.id

    left = call(api, make)
    assert read(api, left).status == "running"
    assert call(api, run.recover) == 1
    after = read(api, left)
    assert (after.status, after.error) == ("failed", "Interrupted by restart")
    assert after.ended_at is not None


def test_a_tool_outside_the_allow_list_is_neither_offered_nor_callable(
    api: TestClient, llm: FakeLlm
) -> None:
    # create_artifact is enabled but Allow writes is off; get_artifact is a read tool that is not enabled
    llm.script = [
        (200, tool_call("create_artifact", {"title": "x"}, "c1")),
        (200, tool_call("get_artifact", {"artifact": "1"}, "c2")),
        (200, completion("I could not.")),
    ]
    done = finished(api, start(api))
    offered = {t["function"]["name"] for t in llm.completions()[0]["json"]["tools"]}
    assert offered == {"list_pipelines", "list_comments"}
    tools = [m for m in done.messages or [] if m.role == "tool"]
    assert [t.text for t in tools] == [
        "Error: there is no tool named create_artifact",
        "Error: there is no tool named get_artifact",
    ]
    assert [c["ok"] for m in done.messages or [] for c in m.tool_calls] == [False, False]


def test_the_toolbox_is_the_allow_list_only(api: TestClient) -> None:
    def built() -> tuple[list[str], list[str]]:
        async def names() -> tuple[list[str], list[str]]:
            async with database.new_session() as db:
                frozen = await freeze_assistant(db)
            # names that slip into a definition by hand: a run-only tool and an unknown name
            frozen["tools"] = [*frozen["tools"], "ask_yes_no", "not_a_tool"]
            return run.allowed_names(frozen), list(run.build_toolbox(api.app, frozen)._tools)  # type: ignore[arg-type]

        return call(api, names)

    # the setting enables list_pipelines, list_comments and create_artifact; a write tool needs Allow writes
    assert built() == (["list_pipelines", "list_comments"],) * 2
    api.put(URL, json={"allow_writes": True})
    assert built() == (["list_pipelines", "list_comments", "create_artifact"],) * 2


def test_the_secret_is_in_no_transcript_no_event_and_no_error(
    api: TestClient, llm: FakeLlm
) -> None:
    seen = publishes(api)
    llm.script = [
        (200, tool_call("list_comments", {"note": API_KEY})),
        (200, completion(f"My key is {API_KEY}")),
    ]
    done = finished(api, start(api))
    assert done.status == "done"
    assert API_KEY not in json.dumps(done.model_dump(mode="json"))
    assert "***" in (done.messages or [])[-1].text
    assert API_KEY not in json.dumps(seen)
    # an error that the provider echoes
    llm.script = [(401, {"error": {"message": f"bad key {API_KEY}", "code": 401}})]
    failed = finished(api, start(api, "again"))
    assert failed.status == "failed" and failed.error
    assert API_KEY not in json.dumps(failed.model_dump(mode="json"))
    assert API_KEY not in json.dumps(seen)
    # and the key itself went to the provider
    assert llm.completions()[0]["headers"]["authorization"] == f"Bearer {API_KEY}"


def test_a_message_continues_a_finished_session(api: TestClient, llm: FakeLlm) -> None:
    llm.script = [(200, completion("First answer.")), (200, completion("Second answer."))]
    session_id = start(api, "first question")
    assert finished(api, session_id).status == "done"
    call(api, lambda: run.send_message(api.app, session_id, "second question"))  # type: ignore[arg-type]
    done = finished(api, session_id)
    assert [(m.role, m.text) for m in done.messages or []] == [
        ("user", "first question"),
        ("assistant", "First answer."),
        ("user", "second question"),
        ("assistant", "Second answer."),
    ]
    sent = llm.completions()[1]["json"]["messages"]
    assert [m["content"] for m in sent[1:]] == [
        "first question",
        "First answer.",
        "second question",
    ]
    assert done.tokens_in == 22  # the totals of both turn-sequences
    with pytest.raises(store.SessionNotFoundError):
        call(api, lambda: run.send_message(api.app, "nope", "hi"))  # type: ignore[arg-type]


def test_a_message_to_a_running_session_is_refused(api: TestClient, llm: FakeLlm) -> None:
    llm.script = [(200, completion("slow"), None, 1.5)]
    session_id = start(api)
    with pytest.raises(AssistantBusyError):
        call(api, lambda: run.send_message(api.app, session_id, "more"))  # type: ignore[arg-type]
    finished(api, session_id)

    async def stale() -> str:
        async with database.new_session() as db:
            created = await store.create_session(db, {"provider": "P"}, "left")
            await db.commit()
            return created.id

    left = call(api, stale)
    with pytest.raises(AssistantStateError, match="still running"):
        call(api, lambda: run.send_message(api.app, left, "more"))  # type: ignore[arg-type]


def test_the_assistant_channel_acts_as_the_assistant_and_has_no_run() -> None:
    tools = BoardTools(None, None, None, None, channel="assistant", agent="Assistant")  # type: ignore[arg-type]
    assert tools._actor() == Author("assistant", "Assistant")
    assert tools._actor("someone else") == Author(
        "assistant", "Assistant"
    )  # a name the model gives is not taken
    assert (
        tools._run is None
    )  # a card that is being processed is locked for it, like for the MCP channel
    assert tools._created_by == CreatedBy.MCP and tools._started_by == StartedBy.MCP


# ── the rounds are written while the session runs ─────────────────────


def second_request_running(client: TestClient, llm: FakeLlm) -> None:
    """Wait until the model is asked the second time: the first round, its call and its result are done by then."""
    wait_until(lambda: len(llm.completions()), lambda n: n >= 2, 15)


def test_a_reader_sees_the_finished_rounds_while_the_session_still_runs(
    api: TestClient, llm: FakeLlm
) -> None:
    llm.script = [
        (200, tool_call("list_pipelines", {})),
        (200, completion("late"), None, 30),
    ]
    session_id = start(api)
    second_request_running(api, llm)
    try:
        mid = read(api, session_id)
        assert mid.status == "running" and mid.ended_at is None
        messages = mid.messages or []
        assert [m.role for m in messages] == ["user", "assistant", "tool"]
        first = messages[1]
        assert [(c["name"], c["ok"]) for c in first.tool_calls] == [("list_pipelines", True)]
        assert (first.tokens, first.prompt_tokens, first.completion_tokens) == (18, 11, 7)
        assert (mid.tokens_in, mid.tokens_out) == (
            11,
            7,
        )  # the totals grow by round, not at the end
        assert messages[0].prompt_tokens is None and messages[2].completion_tokens is None
    finally:
        assert call(api, lambda: run.stop_session(api.app, session_id)) is True  # type: ignore[arg-type]
    done = read(api, session_id)
    assert done.status == "stopped"
    assert (done.tokens_in, done.tokens_out) == (11, 7)  # the end does not set them back
    assert [m.role for m in done.messages or []] == ["user", "assistant", "tool"]


def test_the_end_of_the_application_keeps_every_round_written_so_far(
    migrated_settings: Settings, llm: FakeLlm
) -> None:
    llm.script = [(200, tool_call("list_pipelines", {})), (200, completion("late"), None, 30)]
    with TestClient(
        _create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS
    ) as client:
        provider = make_provider(client, llm)
        assert (
            client.put(
                URL,
                json={
                    "provider_id": provider["id"],
                    "model": "small",
                    "enabled_tools": ["list_pipelines"],
                },
            ).status_code
            == 200
        )
        session_id = start(client)
        second_request_running(client, llm)
    with sqlite3.connect(migrated_settings.data_dir / migrated_settings.database_filename) as db:
        rows = db.execute(
            "SELECT role, tokens, prompt_tokens, completion_tokens FROM assistant_messages "
            "WHERE session_id = ? ORDER BY seq",
            (session_id,),
        ).fetchall()
        totals = db.execute(
            "SELECT status, error, tokens_in, tokens_out FROM assistant_sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
    assert rows == [("user", 0, None, None), ("assistant", 18, 11, 7), ("tool", 0, None, None)]
    assert totals == ("failed", "Interrupted by restart", 11, 7)


def test_a_process_that_dies_leaves_the_rounds_that_were_written(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing runs after the loop here, as after a kill: what a reader finds is what the sink wrote while the loop worked."""

    async def nothing(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(run, "_close", nothing)
    llm.script = [(200, tool_call("list_pipelines", {})), (200, completion("Done for now."))]
    session_id = start(api)
    wait_until(
        lambda: read(api, session_id),
        lambda found: (
            [m.role for m in found.messages or []] == ["user", "assistant", "tool", "assistant"]
        ),
        15,
    )
    left = read(api, session_id)
    assert left.status == "running"  # never closed
    assert (left.tokens_in, left.tokens_out) == (22, 14)
    assert call(api, run.recover) == 1  # the next start closes it, with the rounds in place
    assert [m.role for m in read(api, session_id).messages or []] == [
        "user",
        "assistant",
        "tool",
        "assistant",
    ]


def test_the_secret_is_masked_in_the_rows_while_the_session_runs(
    api: TestClient, llm: FakeLlm
) -> None:
    first = tool_call("list_comments", {"note": API_KEY})
    first["choices"][0]["message"]["content"] = f"I will use {API_KEY}"
    llm.script = [(200, first), (200, completion("late"), None, 30)]
    session_id = start(api)
    second_request_running(api, llm)
    try:
        mid = read(api, session_id)
        assert [m.role for m in mid.messages or []] == ["user", "assistant", "tool"]
        assert API_KEY not in json.dumps(mid.model_dump(mode="json"))
        assert "***" in (mid.messages or [])[1].text
    finally:
        call(api, lambda: run.stop_session(api.app, session_id))  # type: ignore[arg-type]


async def made_session(first: str = "question") -> str:
    async with database.new_session() as db:
        created = await store.create_session(db, {"provider": "P"}, first)
        await store.append_message(db, created.id, "user", first)
        await db.commit()
        return created.id


def sink_of(session_id: str, secrets: list[str]) -> Any:
    from openartifact.assistant.turn_log import SessionTurnLog

    return SessionTurnLog(session_id, secrets)


def asked_round(text: str, calls: list[str]) -> dict[str, Any]:
    """A round as the loop hands it over when the model has answered: the calls are only asked for."""
    return {
        "text": text,
        "finish_reason": "tool_calls" if calls else "stop",
        "tool_calls": [],
        "asked": [{"tool": name, "args_key": "k"} for name in calls],
        "tokens": 18,
        "prompt_tokens": 11,
        "completion_tokens": 7,
    }


def done_call(name: str, arguments: str, result: str, error: bool = False) -> dict[str, Any]:
    return {"tool": name, "arguments": arguments, "result": result, "error": error}


def test_the_sink_writes_the_message_at_the_first_write_and_completes_it_at_the_second(
    api: TestClient,
) -> None:
    async def scenario() -> tuple[store.SessionRead, store.SessionRead]:
        session_id = await made_session()
        sink = sink_of(session_id, [API_KEY])
        round_one = asked_round(f"Let me look {API_KEY}", ["list_pipelines", "list_comments"])
        await sink(1, round_one)
        async with database.new_session() as db:
            after_first = await store.get_session(db, session_id)
        await sink(
            1,
            {
                **round_one,
                "tool_calls": [
                    done_call("list_pipelines", "{}", "[]"),
                    done_call(
                        "list_comments", f'{{"note": "{API_KEY}"}}', f"Error: {API_KEY}", True
                    ),
                ],
            },
        )
        async with database.new_session() as db:
            return after_first, await store.get_session(db, session_id)

    first, second = call(api, scenario)
    assert [(m.role, m.text) for m in first.messages or []][1:] == [
        ("assistant", "Let me look ***")
    ]
    assert [c["name"] for c in (first.messages or [])[1].tool_calls] == [
        "list_pipelines",
        "list_comments",
    ]
    assert (first.tokens_in, first.tokens_out) == (11, 7)
    got = second.messages or []
    assert [m.role for m in got] == ["user", "assistant", "tool", "tool"]
    assert [(c["name"], c["ok"]) for c in got[1].tool_calls] == [
        ("list_pipelines", True),
        ("list_comments", False),
    ]
    assert [m.text for m in got[2:]] == ["[]", "Error: ***"]  # in the order of the calls
    assert (second.tokens_in, second.tokens_out) == (11, 7)  # the second write adds nothing
    assert API_KEY not in json.dumps(second.model_dump(mode="json"))


def test_a_round_that_failed_writes_no_message_and_no_tokens(api: TestClient) -> None:
    async def scenario() -> store.SessionRead:
        session_id = await made_session()
        sink = sink_of(session_id, [])
        await sink(1, {"text": None, "tool_calls": [], "error": "The request failed"})
        async with database.new_session() as db:
            return await store.get_session(db, session_id)

    got = call(api, scenario)
    assert [m.role for m in got.messages or []] == ["user"]
    assert (got.tokens_in, got.tokens_out) == (0, 0)


def test_a_stop_in_the_middle_of_the_calls_keeps_the_calls_that_were_done(api: TestClient) -> None:
    async def scenario() -> store.SessionRead:
        session_id = await made_session()
        sink = sink_of(session_id, [])
        round_one = asked_round("", ["list_pipelines", "list_comments"])
        await sink(1, round_one)
        await sink(1, {**round_one, "tool_calls": [done_call("list_pipelines", "{}", "[]")]})
        async with database.new_session() as db:
            return await store.get_session(db, session_id)

    got = call(api, scenario).messages or []
    assert [m.role for m in got] == ["user", "assistant", "tool"]
    # the call that never ran is still named, and is not an answered one
    assert [(c["name"], c["ok"]) for c in got[1].tool_calls] == [
        ("list_pipelines", True),
        ("list_comments", False),
    ]


def test_a_sink_that_cannot_write_never_raises_and_stops_writing(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> store.SessionRead:
        session_id = await made_session()
        sink = sink_of(session_id, [])

        async def broken(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("the disk is full")

        monkeypatch.setattr(store, "append_message", broken)
        await sink(1, asked_round("one", []))  # must not raise: the run goes on
        monkeypatch.undo()
        await sink(2, asked_round("two", []))  # after a failure nothing more is written
        async with database.new_session() as db:
            return await store.get_session(db, session_id)

    assert [m.role for m in call(api, scenario).messages or []] == ["user"]
