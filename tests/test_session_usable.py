"""``SessionService.usable``, ``GET /api/session`` and the check of the event stream (ADR-194).

The check is read only: it re-reads the row on every call, writes nothing and never moves ``last_seen_at``, so a tab that is
open and idle still reaches the idle limit. The stream takes the check as a plain callable; the core knows nothing of sessions.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.events import EventBus, event_stream
from openartifact.sessions import SEEN_EVERY

TOKEN = "s3cure-token-" + "x" * 30
SECRET = "k" * 40


@pytest.fixture
def make(migrated_settings: Settings) -> Generator[Callable[..., TestClient], None, None]:
    clients: list[TestClient] = []

    def build(secured: bool = True, **changes: Any) -> TestClient:
        base = {"api_token": TOKEN, "secret_key": SECRET} if secured else {}
        client = TestClient(_create_app(migrated_settings.model_copy(update=base | changes)))
        client.__enter__()
        clients.append(client)
        return client

    yield build
    for client in reversed(clients):
        client.__exit__(None, None, None)


def _sign_in(client: TestClient) -> str:
    response = client.post("/login", data={"token": TOKEN, "next": "/"}, follow_redirects=False)
    return str(response.cookies["oa_session"])


def _db(client: TestClient) -> sqlite3.Connection:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    return sqlite3.connect(settings.data_dir / settings.database_filename)


def _row(client: TestClient) -> tuple[str, str]:
    """``(id, last_seen_at)`` of the only session."""
    with _db(client) as db:
        found = db.execute("SELECT id, last_seen_at FROM browser_sessions").fetchall()
    assert len(found) == 1
    return str(found[0][0]), str(found[0][1])


def _long_ago(client: TestClient) -> None:
    """The last use is older than the interval of ``verify``: any write of a later request would show."""
    with _db(client) as db:
        db.execute("UPDATE browser_sessions SET last_seen_at = datetime('now', '-30 seconds')")
        db.execute(
            "UPDATE browser_sessions SET last_seen_at = datetime('now', ?)",
            (f"-{int(SEEN_EVERY.total_seconds()) + 30} seconds",),
        )


def _call(client: TestClient, method: str, *args: Any) -> Any:
    sessions = client.app.state.sessions  # type: ignore[attr-defined]
    return client.portal.call(getattr(sessions, method), *args)  # type: ignore[union-attr]


# ── SessionService.usable ──


def test_usable_is_true_for_a_live_session_and_false_once_it_is_revoked_or_unknown(
    make: Callable[..., TestClient],
) -> None:
    client = make()
    _sign_in(client)
    session_id, _ = _row(client)
    assert _call(client, "usable", session_id) is True
    assert _call(client, "usable", "no-such-session") is False
    assert _call(client, "revoke", session_id) is True
    assert _call(client, "usable", session_id) is False  # read again: no cached answer


def test_usable_follows_the_idle_limit_and_the_longest_age(make: Callable[..., TestClient]) -> None:
    client = make(session_idle_minutes=60)
    _sign_in(client)
    session_id, _ = _row(client)
    with _db(client) as db:
        db.execute("UPDATE browser_sessions SET last_seen_at = datetime('now', '-61 minutes')")
    assert _call(client, "usable", session_id) is False
    with _db(client) as db:
        db.execute("UPDATE browser_sessions SET last_seen_at = datetime('now')")
        db.execute("UPDATE browser_sessions SET expires_at = datetime('now', '-1 second')")
    assert _call(client, "usable", session_id) is False


def test_usable_never_writes_the_last_use(make: Callable[..., TestClient]) -> None:
    client = make()
    _sign_in(client)
    session_id, _ = _row(client)
    _long_ago(client)
    before = _row(client)
    for _ in range(3):
        assert _call(client, "usable", session_id) is True
    assert _row(client) == before


def test_a_session_ended_after_the_stream_opened_is_seen_by_the_check_the_stream_holds(
    make: Callable[..., TestClient],
) -> None:
    """The check re-reads the row: a row read once at open could not see the later revoke."""
    client = make()
    _sign_in(client)
    session_id, _ = _row(client)

    async def check() -> bool:
        return bool(await client.app.state.sessions.usable(session_id))  # type: ignore[attr-defined]

    async def run() -> list[str]:
        bus = EventBus()
        frames: list[str] = []
        stream = event_stream(bus, heartbeat=0.001, check=check)
        frames.append(await anext(stream))  # the retry frame: the stream is open
        frames.append(await anext(stream))  # a ping: the session is usable
        await client.app.state.sessions.revoke(session_id)  # type: ignore[attr-defined]
        async for frame in stream:  # ends at the next heartbeat
            frames.append(frame)
        return frames

    frames = client.portal.call(run)  # type: ignore[union-attr]
    assert frames[0].startswith("retry:") and frames[1] == ": ping\n\n"
    assert len(frames) < 50  # it ended; it did not run until a limit of the test


def test_token_and_open_mode_have_no_row_and_are_always_usable(
    make: Callable[..., TestClient],
) -> None:
    """The stream of a bearer token or of an open instance has no session id: the endpoint passes no check at all."""
    from openartifact.api.events import _session_check

    class Fake:
        app = type("A", (), {"state": type("S", (), {"sessions": object()})()})()

    assert _session_check(Fake()) is None  # type: ignore[arg-type]
    client = make(secured=False)
    assert client.get("/api/session").status_code == 204


# ── GET /api/session ──


def test_the_session_check_answers_204_for_a_session_and_401_without_or_after_the_end(
    make: Callable[..., TestClient],
) -> None:
    client = make()
    assert client.get("/api/session").status_code == 401
    assert client.get("/api/session").headers["cache-control"] == "no-store"
    _sign_in(client)
    answer = client.get("/api/session")
    assert answer.status_code == 204
    assert answer.headers["cache-control"] == "no-store"
    assert answer.content == b""
    client.post("/logout", follow_redirects=False)
    assert client.get("/api/session").status_code == 401


def test_the_session_check_is_served_outside_the_gate_and_writes_nothing(
    make: Callable[..., TestClient],
) -> None:
    """The gate's ``verify`` would note a last use; the idle tab that asks must not keep its own session alive."""
    client = make()
    _sign_in(client)
    _long_ago(client)
    before = _row(client)
    for _ in range(3):
        assert client.get("/api/session").status_code == 204
    assert _row(client) == before
    assert client.get("/api/tasks").status_code == 200  # an ordinary request does write it
    assert _row(client) != before


def test_the_session_check_refuses_a_bearer_token_that_has_no_cookie_and_an_expired_session(
    make: Callable[..., TestClient],
) -> None:
    client = make(session_idle_minutes=60)
    _sign_in(client)
    with _db(client) as db:
        db.execute("UPDATE browser_sessions SET last_seen_at = datetime('now', '-61 minutes')")
    assert client.get("/api/session").status_code == 401
    other = make()
    assert (
        other.get("/api/session", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 401
    )


def test_the_session_check_is_not_the_operators_list(make: Callable[..., TestClient]) -> None:
    client = make()
    _sign_in(client)
    assert isinstance(client.get("/api/sessions").json(), list)
    assert client.get("/api/session").status_code == 204


def test_the_session_check_in_open_mode_is_204(make: Callable[..., TestClient]) -> None:
    client = make(secured=False)
    assert client.get("/api/session").status_code == 204
    assert client.get("/api/session").headers["cache-control"] == "no-store"
