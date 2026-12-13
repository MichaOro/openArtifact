"""The limits of the relay and the settings that set them (ADR-184, section 5.3): in flight, per minute, per run, bytes, idle, refusals."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from openartifact.config import Settings
from openartifact.relay.limits import RelayLimits
from tests.relay_support import (
    EXECUTION,
    MODEL,
    SSE,
    Conn,
    Harness,
    Seen,
    raw_request,
    relay_harness,
    sse,
)

WAIT = 5.0
MIB = 1024 * 1024


async def until(condition: Callable[[], bool]) -> None:
    async def poll() -> None:
        while not condition():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), WAIT)


async def ok(seen: Seen, conn: Conn) -> None:
    await conn.reply(200, {"content-type": "application/json"}, b'{"ok": true}')


def held(release: asyncio.Event) -> Callable[[Seen, Conn], Any]:
    """A provider that starts a stream and keeps it open until the test says so (or the client goes)."""

    async def handler(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        await conn.chunk(sse("first"))
        waiting = asyncio.ensure_future(release.wait())
        gone = asyncio.ensure_future(conn.gone.wait())
        await asyncio.wait({waiting, gone}, return_when=asyncio.FIRST_COMPLETED)
        waiting.cancel()
        gone.cancel()
        await conn.end()

    return handler


async def open_streams(h: Harness, token: str, count: int) -> list[Any]:
    """``count`` streams that have begun (their first chunk is read) and stay open; the caller closes the context managers.
    The iterators are kept: an iterator that is dropped closes its response."""
    streams = []
    for _ in range(count):
        context = h.client.stream(
            "POST",
            "/v1/chat/completions",
            content=json.dumps({"model": MODEL}).encode(),
            headers={"authorization": f"Bearer {token}"},
        )
        got = await context.__aenter__()
        assert got.status_code == 200
        chunks = got.aiter_bytes()
        assert await asyncio.wait_for(anext(chunks), WAIT) == sse("first")
        h.kept.append(chunks)
        streams.append(context)
    return streams


# ── the settings ─────────────────────────────────────────────────────


def test_the_defaults_are_the_numbers_of_the_adr_and_the_settings_have_the_same() -> None:
    assert RelayLimits() == RelayLimits(
        max_request_bytes=32 * MIB,
        in_flight_per_token=4,
        in_flight_total=16,
        per_minute=120,
        per_run=5000,
        response_bytes_per_run=256 * MIB,
        idle_seconds=120,
        connect_seconds=10,
        max_refusals=20,
        unknown_per_minute=120,
    )
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert RelayLimits.from_settings(settings) == RelayLimits()
    assert settings.relay_socket == ""  # off unless it is set
    assert settings.relay_deadline_grace_seconds == 120


@pytest.mark.parametrize(
    ("variable", "value", "field", "expected"),
    [
        ("OPENARTIFACT_RELAY_MAX_REQUEST_BYTES", "2097152", "max_request_bytes", 2 * MIB),
        ("OPENARTIFACT_RELAY_IN_FLIGHT_PER_TOKEN", "2", "in_flight_per_token", 2),
        ("OPENARTIFACT_RELAY_IN_FLIGHT_TOTAL", "8", "in_flight_total", 8),
        ("OPENARTIFACT_RELAY_REQUESTS_PER_MINUTE", "30", "per_minute", 30),
        ("OPENARTIFACT_RELAY_REQUESTS_PER_RUN", "100", "per_run", 100),
        ("OPENARTIFACT_RELAY_RESPONSE_BYTES_PER_RUN", "1048576", "response_bytes_per_run", MIB),
        ("OPENARTIFACT_RELAY_IDLE_SECONDS", "30", "idle_seconds", 30),
        ("OPENARTIFACT_RELAY_CONNECT_SECONDS", "3", "connect_seconds", 3),
        ("OPENARTIFACT_RELAY_MAX_REFUSALS", "5", "max_refusals", 5),
        ("OPENARTIFACT_RELAY_UNKNOWN_TOKENS_PER_MINUTE", "10", "unknown_per_minute", 10),
    ],
)
def test_every_limit_is_an_environment_setting(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str, field: str, expected: int
) -> None:
    monkeypatch.setenv(variable, value)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert getattr(RelayLimits.from_settings(settings), field) == expected


@pytest.mark.parametrize(
    ("variable", "value", "field"),
    [
        ("OPENARTIFACT_RELAY_MAX_REQUEST_BYTES", "1000", "relay_max_request_bytes"),
        ("OPENARTIFACT_RELAY_IN_FLIGHT_PER_TOKEN", "0", "relay_in_flight_per_token"),
        ("OPENARTIFACT_RELAY_IN_FLIGHT_TOTAL", "0", "relay_in_flight_total"),
        ("OPENARTIFACT_RELAY_REQUESTS_PER_MINUTE", "0", "relay_requests_per_minute"),
        ("OPENARTIFACT_RELAY_IDLE_SECONDS", "0", "relay_idle_seconds"),
        ("OPENARTIFACT_RELAY_CONNECT_SECONDS", "0", "relay_connect_seconds"),
        ("OPENARTIFACT_RELAY_MAX_REFUSALS", "0", "relay_max_refusals"),
        ("OPENARTIFACT_RELAY_DEADLINE_GRACE_SECONDS", "-1", "relay_deadline_grace_seconds"),
    ],
)
def test_a_limit_outside_its_bounds_stops_the_start_and_names_the_setting(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str, field: str
) -> None:
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValidationError, match=field):
        Settings(_env_file=None)  # type: ignore[call-arg]


# ── in flight ────────────────────────────────────────────────────────


async def test_requests_in_flight_for_a_token_are_limited_and_the_next_is_a_429_with_retry_after(
    tmp_path: Path,
) -> None:
    release = asyncio.Event()
    async with relay_harness(
        tmp_path, handler=held(release), limits=RelayLimits(in_flight_per_token=2)
    ) as h:
        token = h.token()
        streams = await open_streams(h, token, 2)
        got = await h.post("/v1/chat/completions", token)
        assert got.status_code == 429
        assert got.headers["retry-after"] == "1"
        assert got.json()["error"]["message"] == "2 requests of the run are in flight"
        assert got.json()["error"]["type"] == "rate_limit_error"
        release.set()
        for context in streams:
            await context.__aexit__(None, None, None)
        record = h.tokens.lookup(token)
        assert record is not None
        await until(lambda: record.in_flight == 0)
        # the places are given back: the run goes on
        assert (await h.post("/v1/chat/completions", token)).status_code == 200


async def test_requests_in_flight_for_the_relay_as_a_whole_are_limited_across_runs(
    tmp_path: Path,
) -> None:
    release = asyncio.Event()
    async with relay_harness(
        tmp_path,
        handler=held(release),
        limits=RelayLimits(in_flight_per_token=4, in_flight_total=2),
    ) as h:
        first, second = h.token(node_id="a"), h.token(node_id="b")
        streams = await open_streams(h, first, 1) + await open_streams(h, second, 1)
        got = await h.post("/v1/chat/completions", h.token(node_id="c"))
        assert got.status_code == 429
        assert got.headers["retry-after"] == "1"
        assert got.json()["error"]["message"] == "2 requests of the relay are in flight"
        release.set()
        for context in streams:
            await context.__aexit__(None, None, None)


# ── rate and count ───────────────────────────────────────────────────


async def test_requests_a_minute_are_limited_and_the_429_names_the_seconds_to_wait(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=ok, limits=RelayLimits(per_minute=2)) as h:
        token = h.token()
        assert (await h.post("/v1/chat/completions", token)).status_code == 200
        h.clock.now += 20
        assert (await h.post("/v1/chat/completions", token)).status_code == 200
        got = await h.post("/v1/chat/completions", token)
        assert got.status_code == 429
        assert got.headers["retry-after"] == "40"  # the first request leaves the minute in 40 s
        assert got.json()["error"]["message"] == "More than 2 requests in a minute"
        h.clock.now += 40
        assert (await h.post("/v1/chat/completions", token)).status_code == 200
        assert len(h.provider.seen) == 3  # the refused one was never forwarded


async def test_the_requests_of_a_run_are_limited_then_403_and_the_token_stays_for_its_counters(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=ok, limits=RelayLimits(per_run=2)) as h:
        token = h.token()
        for _ in range(2):
            assert (await h.post("/v1/chat/completions", token)).status_code == 200
            h.clock.now += 120  # the minute is no obstacle
        for _ in range(2):
            got = await h.post("/v1/chat/completions", token)
            assert got.status_code == 403
            assert "retry-after" not in got.headers  # waiting does not help
            assert got.json()["error"]["message"] == (
                "The request count of the run is used up (2 requests)"
            )
        counters = h.tokens.counters(token)
        assert counters is not None and counters.requests == 2


async def test_the_answers_of_a_run_are_ended_at_its_budget(tmp_path: Path) -> None:
    async def three(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        for _ in range(3):
            await conn.chunk(b"x" * 60)
        await conn.gone.wait()

    async with relay_harness(
        tmp_path, handler=three, limits=RelayLimits(response_bytes_per_run=100)
    ) as h:
        token = h.token()
        async with h.client.stream(
            "POST",
            "/v1/chat/completions",
            content=json.dumps({"model": MODEL}).encode(),
            headers={"authorization": f"Bearer {token}"},
        ) as got:
            chunks = got.aiter_bytes()
            assert await asyncio.wait_for(anext(chunks), WAIT) == b"x" * 60
            with pytest.raises(httpx.RemoteProtocolError):  # a dropped connection, not a clean end
                await asyncio.wait_for(anext(chunks), WAIT)
        await asyncio.wait_for(h.provider.conns[0].gone.wait(), WAIT)
        counters = h.tokens.counters(token)
        assert (
            counters is not None and counters.bytes_out == 60
        )  # what was passed on, not what was sent to the relay


# ── time ─────────────────────────────────────────────────────────────


async def test_a_stream_whose_pings_come_in_time_is_not_idle_however_long_it_runs(
    tmp_path: Path,
) -> None:
    async def pings(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        for _ in range(5):
            await asyncio.sleep(
                0.15
            )  # each pause is shorter than the idle time, all of them together are longer
            await conn.chunk(b": ping\n\n")
        await conn.end()

    async with relay_harness(tmp_path, handler=pings, limits=RelayLimits(idle_seconds=0.4)) as h:
        got = await h.post("/v1/chat/completions", h.token())
        assert got.status_code == 200
        assert got.content == b": ping\n\n" * 5


# ── the size of a request ────────────────────────────────────────────


def _body(size: int) -> bytes:
    """A JSON object for the model of the run that is exactly ``size`` bytes long."""
    head = b'{"model": "gpt-x", "pad": "'
    tail = b'"}'
    return head + b"p" * (size - len(head) - len(tail)) + tail


async def test_a_body_of_exactly_the_limit_goes_through_and_one_byte_more_is_a_413(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=ok, limits=RelayLimits(max_request_bytes=1000)) as h:
        token = h.token()
        assert (await h.post("/v1/chat/completions", token, _body(1000))).status_code == 200
        got = await h.post("/v1/chat/completions", token, _body(1001))
        assert got.status_code == 413
        assert (
            got.headers["connection"] == "close"
        )  # the rest of the body is not read, so the connection ends
        assert got.json()["error"]["message"] == "The body is larger than 1000 bytes"
        assert len(h.provider.seen) == 1


async def test_a_body_that_says_nothing_of_its_size_is_cut_at_the_limit_too(
    tmp_path: Path,
) -> None:
    async def pieces() -> AsyncIterator[bytes]:
        body = _body(3000)
        for start in range(0, len(body), 500):
            yield body[start : start + 500]

    async with relay_harness(tmp_path, handler=ok, limits=RelayLimits(max_request_bytes=1000)) as h:
        got = await h.client.post(
            "/v1/chat/completions",
            content=pieces(),  # no Content-Length: chunked
            headers={"authorization": f"Bearer {h.token()}"},
        )
        assert got.status_code == 413
        assert h.provider.seen == []


async def test_a_body_that_stops_arriving_is_a_408_after_the_idle_time(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=ok, limits=RelayLimits(idle_seconds=0.3)) as h:
        token = h.token()
        request = (
            b"POST /v1/chat/completions HTTP/1.1\r\nHost: relay\r\n"
            + f"Authorization: Bearer {token}\r\n".encode()
            + b"Content-Type: application/json\r\nContent-Length: 100\r\n\r\n"
            + b'{"model": "gpt'  # and then nothing
        )
        status, headers, body = await raw_request(h.path, request)
        assert status == 408
        assert headers["connection"] == "close"
        assert (
            json.loads(body)["error"]["message"] == "The body of the request did not arrive in time"
        )
        assert h.provider.seen == []


# ── refusals ─────────────────────────────────────────────────────────


async def test_a_token_that_is_refused_too_often_is_revoked_for_good(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=ok, limits=RelayLimits(max_refusals=3)) as h:
        token = h.token()
        for _ in range(3):
            assert (await h.get("/v1/nothing", token)).status_code == 404
        # the third refusal revoked it: even a request that is fine is now a request with an unknown token
        got = await h.post("/v1/chat/completions", token)
        assert got.status_code == 401
        assert h.tokens.lookup(token) is None
        assert h.provider.seen == []


async def test_a_rate_limit_is_no_sign_of_a_loop_and_never_revokes(tmp_path: Path) -> None:
    async with relay_harness(
        tmp_path, handler=ok, limits=RelayLimits(per_minute=1, max_refusals=3)
    ) as h:
        token = h.token()
        assert (await h.post("/v1/chat/completions", token)).status_code == 200
        for _ in range(10):
            assert (await h.post("/v1/chat/completions", token)).status_code == 429
        h.clock.now += 60
        assert (await h.post("/v1/chat/completions", token)).status_code == 200
        counters = h.tokens.counters(token)
        assert counters is not None and counters.refused == 10


async def test_guessing_tokens_is_limited_for_the_relay_as_a_whole_and_does_not_touch_a_run(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=ok, limits=RelayLimits(unknown_per_minute=3)) as h:
        known = h.token()
        statuses = []
        for guess in range(5):
            got = await h.client.post(
                "/v1/chat/completions",
                content=b"{}",
                headers={"authorization": f"Bearer oar_guess-{guess}"},
            )
            statuses.append(got.status_code)
        assert statuses == [401, 401, 401, 429, 429]
        assert got.headers["retry-after"] == "60"
        assert got.json()["error"]["message"] == (
            "Too many requests with a token the relay does not know"
        )
        # a run with its token is not held up by what others guess
        assert (await h.post("/v1/chat/completions", known)).status_code == 200
        h.clock.now += 60
        again = await h.client.post(
            "/v1/chat/completions", content=b"{}", headers={"authorization": "Bearer oar_x"}
        )
        assert again.status_code == 401


# ── the security event of a refusal ──────────────────────────────────


async def test_a_refusal_is_a_security_event_at_most_once_a_minute_for_a_token(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=ok) as h:
        token, other = h.token(), h.token(execution_id="other-execution")
        await h.get("/v1/nothing", token)  # unknown path
        await h.post("/v1/messages", token)  # wrong interface
        await h.post("/v1/chat/completions", token, {"model": "x"})  # wrong model
        assert h.refused == [(EXECUTION, "unknown_path")]
        await h.get("/v1/nothing", other)  # another token has its own minute
        assert [reason for _, reason in h.refused] == ["unknown_path", "unknown_path"]
        h.clock.now += 60
        await h.post("/v1/messages", token)
        assert [reason for _, reason in h.refused] == [
            "unknown_path",
            "unknown_path",
            "wrong_interface",
        ]
        assert token not in json.dumps(h.refused)
