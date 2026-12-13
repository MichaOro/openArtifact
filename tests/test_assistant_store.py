"""The storage of assistant sessions (card #258, ADR-127): the tables, the service, the cap, the cut and the migration. No run, no route."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Awaitable, Callable, Generator
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Table, UniqueConstraint, text
from sqlalchemy.exc import IntegrityError

from alembic import command
from openartifact.app import _create_app
from openartifact.assistant import store
from openartifact.config import Settings
from openartifact.engine.storage import VISIBLE_TABLES
from openartifact.models import AssistantMessage, AssistantSession
from openartifact.schemas_common import BODY_MAX_LENGTH
from tests.helpers import alembic_config

T0 = datetime(2026, 12, 1, 8, 0, 0)

FROZEN = {
    "provider": {
        "id": "p1",
        "name": "Main",
        "base_url": "https://llm.example/v1",
        "secret_name": "MAIN_KEY",
    },
    "model": "m-1",
    "limits": {"max_iterations": 100, "token_budget": 50000},
    "tools": ["search_docs", "read_doc"],
    "allow_writes": False,
    "settings": {"system_prompt": "the fixed prompt"},
}


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings)) as test_client:
        yield test_client


def _run[T](client: TestClient, work: Callable[[Any], Awaitable[T]]) -> T:
    """Run ``work(db_session)`` in one committed transaction."""
    opener = client.app.state.engine._session  # type: ignore[attr-defined]

    async def go() -> T:
        async with opener() as db:
            result = await work(db)
            await db.commit()
        return result

    return client.portal.call(go)  # type: ignore[union-attr]


def _make(
    client: TestClient, first: str = "help me", at: datetime | None = None
) -> store.SessionRead:
    return _run(
        client, lambda db: store.create_session(db, store.snapshot_of(FROZEN), first, at=at)
    )


def test_a_session_is_created_running_with_origin_assistant_and_a_title_from_the_first_message(
    client: TestClient,
) -> None:
    made = _make(client, "  How do I\nbuild a pipeline?  ")
    assert (made.status, made.origin, made.ended_at, made.error) == (
        "running",
        "assistant",
        None,
        None,
    )
    assert made.title == "How do I build a pipeline?"
    assert (made.tokens_in, made.tokens_out) == (0, 0)
    got = _run(client, lambda db: store.get_session(db, made.id))
    assert got.id == made.id and got.messages == []


def test_a_long_first_message_is_cut_to_a_short_title(client: TestClient) -> None:
    made = _make(client, "word " * 100)
    assert len(made.title) == store.TITLE_MAX and made.title.endswith("…")


def test_the_snapshot_holds_the_provider_name_model_limits_and_tools_and_nothing_else(
    client: TestClient,
) -> None:
    made = _make(client)
    assert made.definition == {
        "provider": "Main",
        "model": "m-1",
        "limits": {"max_iterations": 100, "token_budget": 50000},
        "tools": ["search_docs", "read_doc"],
        "allow_writes": False,
    }
    stored = _run(client, lambda db: db.scalar(text("SELECT definition FROM assistant_sessions")))
    for leaked in ("MAIN_KEY", "llm.example", "fixed prompt"):
        assert leaked not in stored


def test_a_value_under_a_secret_name_in_the_definition_is_hidden(client: TestClient) -> None:
    made = _run(
        client,
        lambda db: store.create_session(
            db, {"model": "m", "api_key": "sk-abc", "extra": {"Password": "hunter2", "ok": "yes"}}
        ),
    )
    assert made.definition == {
        "model": "m",
        "api_key": "***",
        "extra": {"Password": "***", "ok": "yes"},
    }
    assert "sk-abc" not in _run(
        client, lambda db: db.scalar(text("SELECT definition FROM assistant_sessions"))
    )


def test_messages_get_the_next_seq_in_order_with_tokens_and_tool_calls(client: TestClient) -> None:
    sid = _make(client).id
    first = _run(client, lambda db: store.append_message(db, sid, "user", "hi", tokens=3, at=T0))
    second = _run(
        client,
        lambda db: store.append_message(
            db,
            sid,
            "assistant",
            "",
            tool_calls=[{"name": "read_doc", "arguments": {"path": "a.md"}, "ok": True}],
            tokens=9,
            at=T0 + timedelta(seconds=1),
        ),
    )
    third = _run(
        client,
        lambda db: store.append_message(db, sid, "tool", "done", at=T0 + timedelta(seconds=2)),
    )
    assert [m.seq for m in (first, second, third)] == [1, 2, 3]
    got = _run(client, lambda db: store.get_session(db, sid))
    assert got.messages is not None
    assert [(m.seq, m.role, m.text, m.tokens) for m in got.messages] == [
        (1, "user", "hi", 3),
        (2, "assistant", "", 9),
        (3, "tool", "done", 0),
    ]
    assert got.messages[1].tool_calls == [
        {"name": "read_doc", "arguments": '{"path": "a.md"}', "ok": True}
    ]
    assert got.messages[0].tool_calls == []


def test_a_text_is_kept_whole_up_to_the_standard_length_of_a_content_string(
    client: TestClient,
) -> None:
    """A model answer of 30,000 characters was cut at 20,000 and came back cut on the next turn; the bound is the standard length (ADR-142) now."""
    assert store.TEXT_MAX == store.USER_TEXT_MAX == BODY_MAX_LENGTH
    sid = _make(client).id
    answer = "ü" * 30_000
    kept = _run(client, lambda db: store.append_message(db, sid, "assistant", answer))
    assert kept.text == answer


def test_a_long_text_is_cut_with_a_marker_and_a_short_one_is_kept(client: TestClient) -> None:
    sid = _make(client).id
    long = _run(
        client, lambda db: store.append_message(db, sid, "assistant", "x" * (store.TEXT_MAX + 500))
    )
    exact = _run(
        client, lambda db: store.append_message(db, sid, "assistant", "y" * store.TEXT_MAX)
    )
    assert len(long.text) == store.TEXT_MAX and long.text.endswith(store.CUT_MARKER)
    assert long.text.startswith("x" * 100)
    assert exact.text == "y" * store.TEXT_MAX


def test_tool_call_arguments_hide_secrets_and_are_cut(client: TestClient) -> None:
    sid = _make(client).id
    calls: list[dict[str, Any]] = [
        {
            "name": "http",
            "arguments": {
                "url": "https://a.example",
                "Authorization": "Bearer abc123",
                "api_key": "k",
            },
        },
        {"name": "other", "arguments": json.dumps({"token": "tok-999", "n": 1}), "ok": False},
        {"name": "n" * 200, "arguments": "plain " + "z" * 500},
    ]
    message = _run(
        client, lambda db: store.append_message(db, sid, "assistant", "", tool_calls=calls)
    )
    first, second, third = message.tool_calls
    assert json.loads(first["arguments"]) == {
        "url": "https://a.example",
        "Authorization": "***",
        "api_key": "***",
    }
    assert json.loads(second["arguments"]) == {"token": "***", "n": 1} and second["ok"] is False
    assert len(third["name"]) == store.TOOL_NAME_MAX
    assert len(third["arguments"]) == store.ARGUMENTS_MAX and third["arguments"].endswith("…")
    raw = _run(client, lambda db: db.scalar(text("SELECT tool_calls FROM assistant_messages")))
    assert "abc123" not in raw and "tok-999" not in raw


def test_an_unknown_role_session_or_status_is_refused(client: TestClient) -> None:
    sid = _make(client).id
    with pytest.raises(ValueError, match="unknown role 'system'"):
        _run(client, lambda db: store.append_message(db, sid, "system", "x"))
    with pytest.raises(store.SessionNotFoundError, match="no assistant session 'nope'"):
        _run(client, lambda db: store.append_message(db, "nope", "user", "x"))
    with pytest.raises(ValueError, match="a session ends as one of"):
        _run(client, lambda db: store.finish_session(db, sid, "running"))
    with pytest.raises(ValueError, match="a session ends as one of"):
        _run(client, lambda db: store.finish_session(db, sid, "bogus"))
    with pytest.raises(store.SessionNotFoundError, match="no assistant session 'nope'"):
        _run(client, lambda db: store.get_session(db, "nope"))


def test_finish_sets_status_end_totals_and_a_cut_error(client: TestClient) -> None:
    sid = _make(client).id
    done = _run(
        client,
        lambda db: store.finish_session(
            db, sid, "limit", tokens_in=120, tokens_out=45, error="e" * 500, at=T0
        ),
    )
    assert (done.status, done.ended_at, done.tokens_in, done.tokens_out) == ("limit", T0, 120, 45)
    assert done.error == "e" * store.ERROR_MAX
    again = _run(client, lambda db: store.get_session(db, sid))
    assert again.status == "limit" and again.error == done.error


def test_a_message_keeps_the_split_of_the_tokens_of_its_round_and_an_older_one_has_none(
    client: TestClient,
) -> None:
    sid = _make(client).id
    _run(client, lambda db: store.append_message(db, sid, "user", "hi"))
    _run(
        client,
        lambda db: store.append_message(
            db, sid, "assistant", "ok", tokens=18, prompt_tokens=11, completion_tokens=7
        ),
    )
    got = _run(client, lambda db: store.get_session(db, sid))
    assert [(m.tokens, m.prompt_tokens, m.completion_tokens) for m in got.messages or []] == [
        (0, None, None),  # a message without a round says nothing about one
        (18, 11, 7),
    ]


def test_the_calls_of_a_message_are_completed_in_place_when_their_results_are_in(
    client: TestClient,
) -> None:
    sid = _make(client).id
    first = _run(
        client,
        lambda db: store.append_message(
            db, sid, "assistant", "looking", tool_calls=[{"name": "read_doc", "arguments": ""}]
        ),
    )
    _run(
        client,
        lambda db: store.update_tool_calls(
            db, sid, first.seq, [{"name": "read_doc", "arguments": {"path": "a.md"}, "ok": False}]
        ),
    )
    got = _run(client, lambda db: store.get_session(db, sid))
    assert [(m.seq, m.text) for m in got.messages or []] == [(1, "looking")]
    assert (got.messages or [])[0].tool_calls == [
        {"name": "read_doc", "arguments": '{"path": "a.md"}', "ok": False}
    ]
    with pytest.raises(LookupError, match="no message 9"):
        _run(client, lambda db: store.update_tool_calls(db, sid, 9, []))


def test_the_totals_of_a_session_grow_by_the_round_and_the_end_does_not_set_them_back(
    client: TestClient,
) -> None:
    sid = _make(client).id
    _run(client, lambda db: store.add_tokens(db, sid, 11, 7))
    _run(client, lambda db: store.add_tokens(db, sid, 5, 3))
    mid = _run(client, lambda db: store.get_session(db, sid))
    assert (mid.status, mid.tokens_in, mid.tokens_out) == ("running", 16, 10)
    # the end without numbers leaves them, one with smaller numbers does not lower them, one with bigger ones raises them
    done = _run(client, lambda db: store.finish_session(db, sid, "done"))
    assert (done.tokens_in, done.tokens_out) == (16, 10)
    done = _run(client, lambda db: store.finish_session(db, sid, "done", tokens_in=2, tokens_out=1))
    assert (done.tokens_in, done.tokens_out) == (16, 10)
    done = _run(
        client, lambda db: store.finish_session(db, sid, "done", tokens_in=20, tokens_out=12)
    )
    assert (done.tokens_in, done.tokens_out) == (20, 12)


def test_sessions_are_listed_newest_first_with_paging_and_without_messages(
    client: TestClient,
) -> None:
    ids = [_make(client, f"s{i}", at=T0 + timedelta(minutes=i)).id for i in range(5)]
    _run(client, lambda db: store.append_message(db, ids[0], "user", "hi"))
    page = _run(client, lambda db: store.list_sessions(db, limit=2))
    assert [s.id for s in page] == [ids[4], ids[3]] and all(s.messages is None for s in page)
    nxt = _run(client, lambda db: store.list_sessions(db, limit=2, offset=2))
    assert [s.id for s in nxt] == [ids[2], ids[1]]
    last = _run(client, lambda db: store.list_sessions(db, limit=2, offset=4))
    assert [s.id for s in last] == [ids[0]]
    everything = _run(client, lambda db: store.list_sessions(db, limit=10_000))
    assert [s.id for s in everything] == ids[::-1]


def test_delete_removes_the_session_and_its_messages(client: TestClient) -> None:
    keep, gone = _make(client, "keep").id, _make(client, "gone").id
    for sid in (keep, gone):
        _run(client, partial(store.append_message, session_id=sid, role="user", text="a"))
        _run(client, partial(store.append_message, session_id=sid, role="assistant", text="b"))
    _run(client, lambda db: store.delete_session(db, gone))
    counts = _run(
        client,
        lambda db: db.execute(
            text("SELECT session_id, count(*) FROM assistant_messages GROUP BY session_id")
        ),
    )
    assert [tuple(r) for r in counts] == [(keep, 2)], (
        "the cascade took the messages of the deleted session"
    )
    with pytest.raises(store.SessionNotFoundError, match=f"no assistant session '{gone}'"):
        _run(client, lambda db: store.delete_session(db, gone))


def test_delete_finished_removes_every_ended_session_with_its_messages_and_keeps_a_running_one(
    client: TestClient,
) -> None:
    ended = {status: _make(client, status).id for status in store.STATUSES if status != "running"}
    running = _make(client, "still running").id
    for status, sid in ended.items():
        _run(client, partial(store.append_message, session_id=sid, role="user", text="a"))
        _run(client, partial(store.finish_session, session_id=sid, status=status))
    _run(client, partial(store.append_message, session_id=running, role="user", text="b"))

    removed = _run(client, store.delete_finished)

    assert removed == len(ended)
    left = _run(client, lambda db: store.list_sessions(db, limit=50))
    assert [(s.id, s.status) for s in left] == [(running, "running")]
    counts = _run(
        client,
        lambda db: db.execute(
            text("SELECT session_id, count(*) FROM assistant_messages GROUP BY session_id")
        ),
    )
    assert [tuple(r) for r in counts] == [(running, 1)], (
        "the messages of the removed went with them"
    )
    assert _run(client, store.delete_finished) == 0, "nothing finished is left to remove"


def test_creating_beyond_the_cap_removes_the_oldest_session_and_its_messages(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store, "MAX_SESSIONS", 3)
    ids = []
    for i in range(3):
        ids.append(_make(client, f"s{i}", at=T0 + timedelta(minutes=i)).id)
        _run(client, partial(store.append_message, session_id=ids[-1], role="user", text="hello"))
    newest = _make(client, "s3", at=T0 + timedelta(minutes=3)).id
    listed = _run(client, lambda db: store.list_sessions(db))
    assert [s.id for s in listed] == [newest, ids[2], ids[1]]
    left = _run(
        client,
        lambda db: db.scalar(
            text("SELECT count(*) FROM assistant_messages WHERE session_id = :s").bindparams(
                s=ids[0]
            )
        ),
    )
    assert left == 0, "the messages of the pruned session are gone"
    total = _run(client, lambda db: db.scalar(text("SELECT count(*) FROM assistant_messages")))
    assert total == 2


def test_the_default_cap_is_50() -> None:
    assert store.MAX_SESSIONS == 50


def test_a_second_message_with_the_same_seq_is_refused_by_the_table(client: TestClient) -> None:
    sid = _make(client).id
    _run(client, lambda db: store.append_message(db, sid, "user", "a"))

    async def duplicate(db: Any) -> None:
        db.add(AssistantMessage(session_id=sid, seq=1, role="user", text="again"))
        await db.flush()

    with pytest.raises(
        IntegrityError,
        match=r"UNIQUE constraint failed: assistant_messages\.session_id, assistant_messages\.seq",
    ):
        _run(client, duplicate)


def test_the_tables_are_visible_for_the_cleaning_pass() -> None:
    assert {"assistant_sessions", "assistant_messages"} <= VISIBLE_TABLES


# ── the migration ─────────────────────────────────────────────────────


def test_migration_0094_makes_both_tables_with_the_guard_views_installed_and_the_downgrade_drops_them(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0093")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        views = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert views and not {"assistant_sessions", "assistant_messages"} & tables, (
        "the test has guard views installed"
    )
    command.upgrade(alembic_config(), "0094")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        sessions = [r[1] for r in conn.execute("PRAGMA table_info(assistant_sessions)")]
        assert sessions == [
            "id", "started_at", "ended_at", "status", "origin", "title", "definition", "tokens_in", "tokens_out", "error",
        ]  # fmt: skip
        messages = [r[1] for r in conn.execute("PRAGMA table_info(assistant_messages)")]
        assert messages == [
            "id", "session_id", "seq", "role", "text", "tool_calls", "tokens", "created_at",
        ]  # fmt: skip
        [fk] = list(conn.execute("PRAGMA foreign_key_list(assistant_messages)"))
        assert (fk[2], fk[3], fk[4], fk[6]) == ("assistant_sessions", "session_id", "id", "CASCADE")
        conn.execute(
            "INSERT INTO assistant_sessions (id, started_at) VALUES ('s', '2026-12-01 08:00:00')"
        )
        assert conn.execute("SELECT status, origin, title, definition, tokens_in FROM assistant_sessions").fetchone() == (
            "running", "assistant", "", "{}", 0,
        )  # fmt: skip
        insert = "INSERT INTO assistant_messages (session_id, seq, role, created_at) VALUES ('s', 1, 'user', '2026-12-01 08:00:00')"
        conn.execute(insert)
        with pytest.raises(
            sqlite3.IntegrityError,
            match=r"UNIQUE constraint failed: assistant_messages\.session_id, assistant_messages\.seq",
        ):
            conn.execute(insert)
        conn.execute("DELETE FROM assistant_sessions")
        assert conn.execute("SELECT count(*) FROM assistant_messages").fetchone() == (0,)
        assert views <= {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
        }
    command.downgrade(alembic_config(), "0093")
    with sqlite3.connect(db) as conn:
        assert not {"assistant_sessions", "assistant_messages"} & {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    command.upgrade(alembic_config(), "head")


def test_the_models_name_the_tables_the_index_and_the_unique_key_of_the_migration() -> None:
    assert (AssistantSession.__tablename__, AssistantMessage.__tablename__) == (
        "assistant_sessions",
        "assistant_messages",
    )
    [index] = AssistantSession.__table__.indexes  # type: ignore[attr-defined]
    assert index.name == "ix_assistant_sessions_started" and [c.name for c in index.columns] == [
        "started_at"
    ]
    uniques = cast(
        list[UniqueConstraint],
        [
            c
            for c in cast(Table, AssistantMessage.__table__).constraints
            if c.name == "uq_assistant_messages_session_seq"
        ],
    )
    assert [[c.name for c in u.columns] for u in uniques] == [["session_id", "seq"]]


def test_utc_is_what_the_clock_gives(client: TestClient) -> None:
    before = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=5)
    made = _make(client)
    assert made.started_at.replace(tzinfo=None) >= before


def test_migration_0105_adds_the_two_token_columns_and_keeps_every_old_row_with_none(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0104")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO assistant_sessions (id, started_at) VALUES ('s', '2026-12-01 08:00:00')"
        )
        conn.execute(
            "INSERT INTO assistant_messages (session_id, seq, role, tokens, created_at) "
            "VALUES ('s', 1, 'assistant', 18, '2026-12-01 08:00:00')"
        )
        assert views_of(conn)
    command.upgrade(alembic_config(), "0105")
    with sqlite3.connect(db) as conn:
        columns = [r[1] for r in conn.execute("PRAGMA table_info(assistant_messages)")]
        assert columns[-2:] == ["prompt_tokens", "completion_tokens"]
        assert conn.execute(
            "SELECT tokens, prompt_tokens, completion_tokens FROM assistant_messages"
        ).fetchall() == [(18, None, None)]  # no back-fill: an old message shows none
        conn.execute("UPDATE assistant_messages SET prompt_tokens = 11, completion_tokens = 7")
    command.downgrade(alembic_config(), "0104")
    with sqlite3.connect(db) as conn:
        columns = [r[1] for r in conn.execute("PRAGMA table_info(assistant_messages)")]
        assert "prompt_tokens" not in columns and "completion_tokens" not in columns
        assert conn.execute("SELECT seq, tokens FROM assistant_messages").fetchall() == [(1, 18)]
    command.upgrade(alembic_config(), "head")


def views_of(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
