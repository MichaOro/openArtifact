"""A stand-in model provider for the tests of the relay (ADR-184): an HTTP/1.1 server in the test's own event loop.

It records what it was sent (method, target, headers, body) and answers as the test's handler says, with a plain body or a chunked stream
that the test paces. ``Conn.gone`` is set when the client closed its side of the connection, which is how a test sees that the relay
let go of the provider (the client of the provider is the relay).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from openartifact.relay.app import RelayApp
from openartifact.relay.limits import RelayLimits
from openartifact.relay.server import RelayServer
from openartifact.relay.tokens import RelayRecord, RelayTokens

SSE = "text/event-stream"


@dataclass
class Seen:
    """One request the provider got; the header names are lower case."""

    method: str
    target: str
    headers: dict[str, str]
    body: bytes

    @property
    def path(self) -> str:
        return self.target.partition("?")[0]


@dataclass
class Conn:
    """One connection of the provider: answer with :meth:`reply`, or with :meth:`start` and :meth:`chunk`."""

    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    gone: asyncio.Event = field(default_factory=asyncio.Event)
    _watch: asyncio.Task[None] | None = None

    def watch(self) -> None:
        async def until_eof() -> None:
            with contextlib.suppress(ConnectionError, asyncio.IncompleteReadError):
                while await self.reader.read(1024):
                    pass
            self.gone.set()

        self._watch = asyncio.create_task(until_eof())

    async def reply(
        self, status: int = 200, headers: dict[str, str] | None = None, body: bytes = b""
    ) -> None:
        head = {"content-length": str(len(body)), "connection": "close", **(headers or {})}
        self.writer.write(_head(status, head) + body)
        await self.writer.drain()

    async def start(self, status: int = 200, headers: dict[str, str] | None = None) -> None:
        head = {"transfer-encoding": "chunked", "connection": "close", **(headers or {})}
        self.writer.write(_head(status, head))
        await self.writer.drain()

    async def chunk(self, data: bytes) -> None:
        self.writer.write(b"%x\r\n" % len(data) + data + b"\r\n")
        await self.writer.drain()

    async def end(self) -> None:
        self.writer.write(b"0\r\n\r\n")
        await self.writer.drain()

    def stop(self) -> None:
        if self._watch is not None:
            self._watch.cancel()


def _head(status: int, headers: dict[str, str]) -> bytes:
    lines = [f"HTTP/1.1 {status} Stand-in"] + [f"{k}: {v}" for k, v in headers.items()]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")


Handler = Callable[[Seen, Conn], Awaitable[None]]


async def json_ok(seen: Seen, conn: Conn) -> None:
    await conn.reply(200, {"content-type": "application/json"}, b'{"ok": true}')


def sse(data: str, event: str | None = None) -> bytes:
    return ((f"event: {event}\n" if event else "") + f"data: {data}\n\n").encode()


class StandInProvider:
    """``async with StandInProvider() as provider``: ``provider.url`` is its address, ``provider.seen`` what it was sent."""

    def __init__(self, handler: Handler = json_ok) -> None:
        self.handler = handler
        self.seen: list[Seen] = []
        self.conns: list[Conn] = []
        self.port = 0
        self._server: asyncio.Server | None = None
        self._tasks: set[asyncio.Task[Any]] = set()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def __aenter__(self) -> StandInProvider:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc: Any) -> None:
        assert self._server is not None
        self._server.close()
        for (
            task
        ) in self._tasks:  # a handler that still waits for the client must not hold the test up
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for conn in self.conns:
            conn.writer.close()
        await self._server.wait_closed()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._tasks.add(task)
        try:
            await self._handle(reader, writer)
        finally:
            self._tasks.discard(task)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, ConnectionError):
            writer.close()
            return
        first, *lines = head.decode("latin-1").split("\r\n")
        method, target, _ = first.split(" ", 2)
        headers: dict[str, str] = {}
        for line in lines:
            if ":" in line:
                name, _, value = line.partition(":")
                headers[name.strip().lower()] = value.strip()
        size = int(headers.get("content-length") or 0)
        body = await reader.readexactly(size) if size else b""
        seen = Seen(method, target, headers, body)
        conn = Conn(reader, writer)
        conn.watch()
        self.seen.append(seen)
        self.conns.append(conn)
        try:
            await self.handler(seen, conn)
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            conn.stop()
            with contextlib.suppress(ConnectionError):
                writer.close()


# ── the relay under test ──────────────────────────────────────────────

KEY = "sk-provider-secret-0123456789"
MODEL = "gpt-x"
EXECUTION = "11111111-aaaa-bbbb-cccc-000000000001"
NODE = "22222222-aaaa-bbbb-cccc-000000000002"


class Clock:
    """The time of the tokens, moved by the test."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@dataclass
class Harness:
    """A relay on a real Unix socket in a temporary directory, with a stand-in provider behind it and a client in front of it."""

    tokens: RelayTokens
    provider: StandInProvider
    path: Path
    clock: Clock
    refused: list[tuple[str, str]]
    client: httpx.AsyncClient
    app: RelayApp
    server: RelayServer
    #: Iterators of open responses that a test keeps alive (one that is dropped closes its response).
    kept: list[Any] = field(default_factory=list)

    def token(self, interface: str = "openai_chat", **changes: Any) -> str:
        """A token for the stand-in provider (its address is ``http``, so the provider allows it)."""
        values: dict[str, Any] = {
            "execution_id": EXECUTION,
            "node_id": NODE,
            "provider_id": "p1",
            "provider_name": "LiteLLM",
            "interface": interface,
            "upstream_base": f"{self.provider.url}/v1"
            if interface == "openai_chat"
            else self.provider.url,
            "key_header": "bearer" if interface == "openai_chat" else "x-api-key",
            "key": KEY,
            "model": MODEL,
            "lifetime_seconds": 600,
            "allow_http": True,
        }
        values.update(changes)
        return self.tokens.open(**values)

    async def post(
        self,
        path: str,
        token: str,
        payload: dict[str, Any] | bytes | None = None,
        *,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """A POST with the token as a bearer; the payload defaults to a request for the model of the run."""
        body = (
            payload
            if isinstance(payload, bytes)
            else json.dumps({"model": MODEL, "messages": [], **(payload or {})}).encode()
        )
        sent = {"authorization": f"Bearer {token}", "content-type": "application/json"}
        return await self.client.post(path, content=body, headers={**sent, **(headers or {})})

    async def get(self, path: str, token: str) -> httpx.Response:
        return await self.client.get(path, headers={"authorization": f"Bearer {token}"})


@contextlib.asynccontextmanager
async def relay_harness(
    directory: Path,
    *,
    handler: Handler = json_ok,
    limits: RelayLimits | None = None,
) -> AsyncIterator[Harness]:
    clock = Clock()
    tokens = RelayTokens(clock=clock)
    refused: list[tuple[str, str]] = []

    async def on_refused(record: RelayRecord, reason: str) -> None:
        refused.append((record.execution_id, reason))

    app = RelayApp(tokens, limits or RelayLimits(), on_refused=on_refused)
    path = directory / "relay.sock"
    server = RelayServer(path, app, tokens)
    async with StandInProvider(handler) as provider:
        await server.start()
        client = httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(uds=str(path)),
            base_url="http://relay",
            timeout=httpx.Timeout(10.0),
        )
        try:
            yield Harness(tokens, provider, path, clock, refused, client, app, server)
        finally:
            await client.aclose()
            await server.stop()


async def raw_request(
    path: Path, data: bytes, *, wait: float = 5.0
) -> tuple[int, dict[str, str], bytes]:
    """Send bytes to the socket as they are and read one answer (status, headers, body): for what a client library would not send."""
    reader, writer = await asyncio.open_unix_connection(str(path))
    try:
        writer.write(data)
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), wait)
        first, *lines = head.decode("latin-1").split("\r\n")
        headers = {}
        for line in lines:
            if ":" in line:
                name, _, value = line.partition(":")
                headers[name.strip().lower()] = value.strip()
        size = int(headers.get("content-length") or 0)
        body = await asyncio.wait_for(reader.readexactly(size), wait) if size else b""
        return int(first.split(" ")[1]), headers, body
    finally:
        writer.close()
        with contextlib.suppress(ConnectionError):
            await writer.wait_closed()
