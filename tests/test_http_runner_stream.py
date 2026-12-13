"""``guarded_stream``: the guarded path of the HTTP node, with the answer handed on in chunks (ADR-184, section 5.3).

The checks are those of ``guarded_exchange`` (the address vetted, the connection pinned to it, no redirect, no proxy); what differs is
that the body is not read whole. The provider is a stand-in in the test's own loop that sends a stream the test paces.
"""

from __future__ import annotations

import asyncio
import gzip
from typing import Any

import httpx
import pytest

from openartifact.engine.http_runner import (
    AddressRefusedError,
    ConnectFailedError,
    ConnectTimedOutError,
    guarded_stream,
)
from tests.relay_support import SSE, Conn, Seen, StandInProvider, json_ok, sse

WAIT = 5.0  # a test that waits for an event fails after this, it never hangs


def _open(url: str, **changes: Any) -> Any:
    options: dict[str, Any] = {
        "connect_timeout": 2.0,
        "idle_timeout": 5.0,
        "allow_private": True,
    }
    options.update(changes)
    headers = options.pop("headers", {"Content-Type": "application/json"})
    body = options.pop("body", b'{"model": "m"}')
    method = options.pop("method", "POST")
    return guarded_stream(method, url, headers, body, **options)


async def test_chunks_are_handed_on_as_they_come_not_when_the_answer_is_complete() -> None:
    second_may_follow = asyncio.Event()

    async def stream(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        await conn.chunk(sse('{"n": 1}'))
        await (
            second_may_follow.wait()
        )  # the provider sends the second event only after the test has the first
        await conn.chunk(sse('{"n": 2}'))
        await conn.end()

    async with StandInProvider(stream) as provider, _open(f"{provider.url}/v1/messages") as got:
        assert got.status == 200
        assert got.headers["content-type"] == SSE
        received: list[bytes] = []
        chunks = got.chunks()
        received.append(await asyncio.wait_for(anext(chunks), WAIT))
        assert received == [
            sse('{"n": 1}')
        ]  # the first event is here while the stream is still open
        second_may_follow.set()
        async for chunk in chunks:
            received.append(chunk)
        assert b"".join(received) == sse('{"n": 1}') + sse('{"n": 2}')


async def test_a_status_that_is_no_success_is_handed_on_with_its_body() -> None:
    async def refuse(seen: Seen, conn: Conn) -> None:
        await conn.reply(429, {"retry-after": "7"}, b'{"error": "slow down"}')

    async with StandInProvider(refuse) as provider, _open(f"{provider.url}/x") as got:
        assert got.status == 429
        assert got.headers["retry-after"] == "7"
        assert b"".join([c async for c in got.chunks()]) == b'{"error": "slow down"}'


async def test_the_request_goes_out_as_given_with_the_host_name_and_no_compression() -> None:
    async with StandInProvider(json_ok) as provider:
        url = f"http://localhost:{provider.port}/v1/chat/completions?beta=true"
        async with _open(url, headers={"Content-Type": "application/json", "X-Test": "1"}) as got:
            assert got.status == 200
            [seen] = provider.seen
    assert (seen.method, seen.target) == ("POST", "/v1/chat/completions?beta=true")
    assert seen.body == b'{"model": "m"}'
    assert seen.headers["accept-encoding"] == "identity"
    assert seen.headers["x-test"] == "1"
    # the connection went to the vetted address, the name stays the host the request is for
    assert seen.headers["host"] == f"localhost:{provider.port}"


async def test_an_answer_that_is_compressed_in_spite_of_identity_is_decoded() -> None:
    async def zipped(seen: Seen, conn: Conn) -> None:
        await conn.reply(200, {"content-encoding": "gzip"}, gzip.compress(b"hello model"))

    async with StandInProvider(zipped) as provider, _open(provider.url) as got:
        assert b"".join([c async for c in got.chunks()]) == b"hello model"


async def test_a_redirect_is_a_status_and_is_not_followed() -> None:
    async def redirect(seen: Seen, conn: Conn) -> None:
        await conn.reply(302, {"location": "http://169.254.169.254/latest"})

    async with StandInProvider(redirect) as provider, _open(f"{provider.url}/v1/x") as got:
        assert got.status == 302
        assert [c async for c in got.chunks()] == []
        assert len(provider.seen) == 1


async def test_a_proxy_in_the_environment_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9")
    async with StandInProvider(json_ok) as provider, _open(provider.url) as got:
        assert (
            got.status == 200
        )  # sent straight to the provider, not to the proxy that would refuse


async def test_a_private_address_is_refused_unless_it_is_allowed() -> None:
    async with StandInProvider(json_ok) as provider:
        with pytest.raises(AddressRefusedError, match=r"private network address"):
            async with _open(provider.url, allow_private=False):
                pytest.fail("the address was called")
        assert provider.seen == []


async def test_a_cloud_metadata_address_is_refused_whatever_is_allowed() -> None:
    with pytest.raises(AddressRefusedError, match=r"cloud metadata address"):
        async with _open("http://169.254.169.254/latest/meta-data", allow_private=True):
            pytest.fail("the address was called")


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("ftp://provider.example/v1", "Only http and https"),
        ("http://user:pw@provider.example/v1", "user name or password"),
        ("http:///v1", "no host"),
    ],
)
async def test_an_address_that_is_no_http_address_is_a_value_error(url: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        async with _open(url):
            pytest.fail("the address was called")


async def test_a_connection_that_is_refused_is_a_connect_failure() -> None:
    async with StandInProvider(json_ok) as provider:
        dead = provider.url  # the port is closed again below
    with pytest.raises(ConnectFailedError, match=r"The connection failed \(ConnectError\)"):
        async with _open(dead):
            pytest.fail("the connection was made")


async def test_connect_and_idle_times_are_the_ones_asked_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    timeouts: list[dict[str, float | None]] = []

    async def send(
        self: httpx.AsyncClient, request: httpx.Request, **kwargs: Any
    ) -> httpx.Response:
        timeouts.append(dict(request.extensions["timeout"]))
        raise httpx.ConnectTimeout("no answer")

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(ConnectTimedOutError, match=r"did not answer within 2\.5 s") as caught:
        async with _open("http://127.0.0.1:9/x", connect_timeout=2.5, idle_timeout=7.0):
            pytest.fail("the connection was made")
    assert isinstance(caught.value, ConnectFailedError)  # one handler serves both
    assert timeouts == [{"connect": 2.5, "read": 7.0, "write": 7.0, "pool": 2.5}]


async def test_a_pause_between_two_chunks_longer_than_the_idle_time_ends_the_stream() -> None:
    async def stalls(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        await conn.chunk(sse("first"))
        await conn.gone.wait()  # never a second chunk

    async with StandInProvider(stalls) as provider, _open(provider.url, idle_timeout=0.3) as got:
        chunks = got.chunks()
        assert await asyncio.wait_for(anext(chunks), WAIT) == sse("first")
        with pytest.raises(httpx.ReadTimeout):
            await asyncio.wait_for(anext(chunks), WAIT)


async def test_a_ping_counts_as_a_chunk_and_keeps_a_slow_stream_alive() -> None:
    async def pings(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        for _ in range(5):
            await asyncio.sleep(
                0.15
            )  # each pause is shorter than the idle time, the whole is longer
            await conn.chunk(b": ping\n\n")
        await conn.end()

    async with StandInProvider(pings) as provider, _open(provider.url, idle_timeout=0.4) as got:
        assert b"".join([c async for c in got.chunks()]) == b": ping\n\n" * 5


async def test_leaving_the_block_early_closes_the_connection_to_the_provider() -> None:
    async def endless(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        await conn.chunk(sse("first"))
        await conn.gone.wait()

    async with StandInProvider(endless) as provider:
        async with _open(provider.url) as got:
            assert await asyncio.wait_for(anext(got.chunks()), WAIT) == sse("first")
        # the CLI went away: the relay leaves the block, and the provider sees its client go
        await asyncio.wait_for(provider.conns[0].gone.wait(), WAIT)


async def test_cancelling_the_task_closes_the_connection_to_the_provider() -> None:
    first_seen = asyncio.Event()

    async def endless(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        await conn.chunk(sse("first"))
        await conn.gone.wait()

    async with StandInProvider(endless) as provider:

        async def relay() -> None:
            async with _open(provider.url) as got:
                async for _ in got.chunks():
                    first_seen.set()

        task = asyncio.create_task(relay())
        await asyncio.wait_for(first_seen.wait(), WAIT)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(provider.conns[0].gone.wait(), WAIT)
