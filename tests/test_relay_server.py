"""The listener of the relay: a Unix socket served inside the application's own process and loop, started and stopped with it (ADR-184, 5.4)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import socket
import stat
from collections.abc import Generator
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.relay import tokens as owner
from openartifact.relay.app import RelayApp
from openartifact.relay.limits import RelayLimits
from openartifact.relay.server import RelayServer, RelayStartError, relay_listening
from openartifact.relay.tokens import RelayTokens
from tests.relay_support import MODEL, SSE, Conn, Seen, relay_harness, sse

WAIT = 5.0
TOKEN = "relay-env-token-0123456789abcdef0123"
KEY = "relay-secret-key-fedcba9876543210fedc"
ADMIN = {"Authorization": f"Bearer {TOKEN}"}


def server_at(path: Path) -> tuple[RelayServer, RelayTokens]:
    tokens = RelayTokens()
    return RelayServer(path, RelayApp(tokens, RelayLimits()), tokens), tokens


def over_socket(path: Path) -> httpx.Client:
    return httpx.Client(transport=httpx.HTTPTransport(uds=str(path)), base_url="http://relay")


# ── the socket ───────────────────────────────────────────────────────


async def test_it_serves_over_a_real_unix_socket_that_any_user_can_connect_to(
    tmp_path: Path,
) -> None:
    path = tmp_path / "relay.sock"
    server, _ = server_at(path)
    await server.start()
    try:
        mode = os.stat(path).st_mode
        assert stat.S_ISSOCK(mode)
        assert stat.S_IMODE(mode) == 0o666  # a job's user is random
        async with httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(uds=str(path)), base_url="http://relay"
        ) as client:
            got = await client.get("/v1/models")
        assert got.status_code == 401
        assert (
            got.json()["error"]["message"] == "The relay needs the token of a run that is under way"
        )
    finally:
        await server.stop()


async def test_the_socket_file_is_removed_when_it_stops_and_stopping_twice_is_fine(
    tmp_path: Path,
) -> None:
    path = tmp_path / "relay.sock"
    server, _ = server_at(path)
    await server.start()
    assert path.exists()
    await server.stop()
    assert not path.exists()
    await server.stop()  # nothing to do
    with (
        pytest.raises(OSError),
        socket.socket(socket.AF_UNIX) as probe,
    ):  # and nobody answers any more
        probe.connect(str(path))


async def test_a_second_start_of_the_same_server_is_refused(tmp_path: Path) -> None:
    server, _ = server_at(tmp_path / "relay.sock")
    await server.start()
    try:
        with pytest.raises(RuntimeError, match="already started"):
            await server.start()
    finally:
        await server.stop()


async def test_a_socket_that_is_left_over_from_an_earlier_start_is_replaced(tmp_path: Path) -> None:
    path = tmp_path / "relay.sock"
    stale = socket.socket(socket.AF_UNIX)
    stale.bind(str(path))
    stale.close()  # the file stays, nobody listens
    assert stat.S_ISSOCK(os.stat(path).st_mode)
    server, _ = server_at(path)
    await server.start()
    try:
        with over_socket(path) as client:
            assert (await asyncio.to_thread(client.get, "/v1/models")).status_code == 401
    finally:
        await server.stop()


async def test_a_file_that_is_no_socket_is_never_removed(tmp_path: Path) -> None:
    path = tmp_path / "relay.sock"
    path.write_text("precious")
    server, _ = server_at(path)
    with pytest.raises(RelayStartError, match=r"relay\.sock exists and is not a socket"):
        await server.start()
    assert path.read_text() == "precious"


async def test_a_socket_that_another_process_serves_is_not_taken_over(tmp_path: Path) -> None:
    path = tmp_path / "relay.sock"
    first, _ = server_at(path)
    await first.start()
    try:
        second, _ = server_at(path)
        with pytest.raises(RelayStartError, match="is already served by another process"):
            await second.start()
        with over_socket(path) as client:  # the first one is untouched
            assert (await asyncio.to_thread(client.get, "/v1/models")).status_code == 401
    finally:
        await first.stop()


async def test_a_directory_that_does_not_exist_is_an_error_naming_the_setting(
    tmp_path: Path,
) -> None:
    server, _ = server_at(tmp_path / "missing" / "relay.sock")
    with pytest.raises(
        RelayStartError, match=r"OPENARTIFACT_RELAY_SOCKET: the directory .*missing does not exist"
    ):
        await server.start()


async def test_a_path_that_is_too_long_for_a_unix_socket_is_an_error_not_a_crash(
    tmp_path: Path,
) -> None:
    deep = tmp_path / ("d" * 60) / ("e" * 60)
    deep.mkdir(parents=True)
    server, _ = server_at(deep / "relay.sock")
    with pytest.raises(RelayStartError, match=r"OPENARTIFACT_RELAY_SOCKET: .*cannot be made"):
        await server.start()


@pytest.mark.parametrize(
    "sent", [b"", b"POST /v1/chat/completions HTTP/1.1\r\nHost: relay\r\nX-Slow: "]
)
async def test_a_connection_that_never_completes_its_headers_is_closed(
    tmp_path: Path, sent: bytes
) -> None:
    # nothing at all, or the headers one piece at a time: uvicorn alone would keep either open for ever
    path = tmp_path / "relay.sock"
    tokens = RelayTokens()
    server = RelayServer(path, RelayApp(tokens, RelayLimits()), tokens, keep_alive_seconds=1)
    await server.start()
    try:
        reader, writer = await asyncio.open_unix_connection(str(path))
        writer.write(sent)
        await writer.drain()
        assert await asyncio.wait_for(reader.read(), WAIT) == b""  # the relay closed it
        writer.close()
    finally:
        await server.stop()


async def test_a_connection_that_sends_its_request_in_time_is_served_whatever_the_timer(
    tmp_path: Path,
) -> None:
    path = tmp_path / "relay.sock"
    tokens = RelayTokens()
    server = RelayServer(path, RelayApp(tokens, RelayLimits()), tokens, keep_alive_seconds=1)
    await server.start()
    try:
        reader, writer = await asyncio.open_unix_connection(str(path))
        writer.write(b"GET /v1/models HTTP/1.1\r\nHost: relay\r\n\r\n")
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), WAIT)
        assert head.startswith(b"HTTP/1.1 401 ")
        writer.close()
    finally:
        await server.stop()


# ── beside the main server ───────────────────────────────────────────


async def test_the_signals_of_the_process_stay_with_the_main_server(tmp_path: Path) -> None:
    # a second uvicorn server takes over SIGINT and SIGTERM for the time it runs; this one must not, or a SIGTERM would stop the relay only
    before = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    server, _ = server_at(tmp_path / "relay.sock")
    await server.start()
    try:
        during = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    finally:
        await server.stop()
    after = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    assert before == during == after


async def test_the_relay_runs_inside_the_real_main_server_and_both_stop_together(
    migrated_settings: Settings, tmp_path: Path
) -> None:
    socket_path = tmp_path / "relay.sock"
    settings = migrated_settings.model_copy(
        update={"relay_socket": str(socket_path), "allowed_hosts": "main.test"}
    )
    main_path = tmp_path / "main.sock"
    main = uvicorn.Server(
        uvicorn.Config(
            _create_app(settings), uds=str(main_path), log_config=None, lifespan="on", ws="none"
        )
    )
    task = asyncio.create_task(main.serve())
    try:
        async with asyncio.timeout(30):
            while not main.started:
                assert not task.done(), "the main server stopped"
                await asyncio.sleep(0.05)
        # the main server still holds the signals (the relay did not take them over)
        assert getattr(signal.getsignal(signal.SIGTERM), "__self__", None) is main
        async with (
            httpx.AsyncClient(
                transport=httpx.AsyncHTTPTransport(uds=str(main_path)),
                base_url="http://main.test",
            ) as application,
            httpx.AsyncClient(
                transport=httpx.AsyncHTTPTransport(uds=str(socket_path)),
                base_url="http://relay",
            ) as relay,
        ):
            assert (await application.get("/health")).status_code == 200
            # the relay serves the relay: the application's own paths are not on its socket
            for path in ("/health", "/api/providers", "/"):
                got = await relay.get(path)
                assert got.status_code == 401
                assert got.json()["error"]["message"] == (
                    "The relay needs the token of a run that is under way"
                )
            assert socket_path.exists()
    finally:
        main.should_exit = True
        await asyncio.wait_for(task, 30)
    assert not socket_path.exists()  # stopped with the application


# ── started with the application, and only when asked ────────────────


async def test_nothing_is_listened_on_when_the_setting_is_empty(tmp_path: Path) -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.relay_socket == ""
    before = set(os.listdir(tmp_path))
    async with relay_listening(settings) as relay:
        assert relay is None
        assert set(os.listdir(tmp_path)) == before


def test_the_application_starts_and_stops_the_relay_with_itself(
    migrated_settings: Settings, tmp_path: Path
) -> None:
    path = tmp_path / "relay.sock"
    settings = migrated_settings.model_copy(update={"relay_socket": str(path)})
    with TestClient(_create_app(settings)) as client:
        assert stat.S_ISSOCK(os.stat(path).st_mode)
        assert client.get("/health").status_code == 200
        with over_socket(path) as relay:
            assert relay.get("/v1/models").status_code == 401
            assert relay.get("/health").status_code == 401  # not the application's health
    assert not path.exists()


def test_the_application_has_no_relay_socket_unless_the_setting_is_set(
    migrated_settings: Settings, tmp_path: Path
) -> None:
    assert migrated_settings.relay_socket == ""
    with TestClient(_create_app(migrated_settings)) as client:
        assert client.get("/health").status_code == 200
    assert not [name for name in os.listdir(tmp_path) if name.endswith(".sock")]


def test_an_application_whose_relay_cannot_be_made_still_starts_and_says_why(
    migrated_settings: Settings, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    settings = migrated_settings.model_copy(
        update={"relay_socket": str(tmp_path / "missing" / "relay.sock")}
    )
    with (
        caplog.at_level(logging.ERROR, logger="openartifact"),
        TestClient(_create_app(settings)) as client,
    ):
        assert (
            client.get("/health").status_code == 200
        )  # an own connection and everything else is unaffected
    errors = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert any(
        message.startswith("The relay is not available: OPENARTIFACT_RELAY_SOCKET: the directory")
        for message in errors
    ), errors


@pytest.fixture
def run_token() -> Generator[None, None, None]:
    yield
    owner.registry.close_all()


def test_a_refusal_reaches_the_security_log_of_the_application(
    migrated_settings: Settings, tmp_path: Path, run_token: None
) -> None:
    path = tmp_path / "relay.sock"
    settings = migrated_settings.model_copy(
        update={"relay_socket": str(path), "api_token": TOKEN, "secret_key": KEY}
    )
    with TestClient(_create_app(settings)) as client:
        token = owner.open(
            execution_id="aaaaaaaa-1111-2222-3333-444444444444",
            node_id="bbbbbbbb-1111-2222-3333-444444444444",
            provider_id="p1",
            provider_name="LiteLLM",
            interface="openai_chat",
            upstream_base="https://litellm.example/v1",
            key_header="bearer",
            key="sk-provider-secret-0123456789",
            model=MODEL,
            lifetime_seconds=600,
        )
        with over_socket(path) as relay:
            for _ in range(3):  # three refusals in a minute: one event
                assert (
                    relay.get(
                        "/v1/nothing", headers={"authorization": f"Bearer {token}"}
                    ).status_code
                    == 404
                )
        events = client.get("/api/security-events", headers=ADMIN).json()
    refused = [e for e in events if e["action"] == "relay.refused"]
    assert len(refused) == 1
    assert refused[0]["outcome"] == "refused"
    assert refused[0]["actor"] == "relay"
    assert refused[0]["target"] == "aaaaaaaa/bbbbbbbb"
    assert refused[0]["detail"] == {
        "reason": "unknown_path",
        "provider": "LiteLLM",
        "interface": "openai_chat",
    }
    assert token not in json.dumps(events)


# ── stopping ends the requests on their way ──────────────────────────


async def test_stopping_the_relay_ends_the_streams_on_their_way_and_the_requests_upstream(
    tmp_path: Path,
) -> None:
    async def endless(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        await conn.chunk(sse("first"))
        await conn.gone.wait()

    async with relay_harness(tmp_path, handler=endless) as h:
        token = h.token()
        async with h.client.stream(
            "POST",
            "/v1/chat/completions",
            content=json.dumps({"model": MODEL}).encode(),
            headers={"authorization": f"Bearer {token}"},
        ) as got:
            chunks = got.aiter_bytes()
            assert await asyncio.wait_for(anext(chunks), WAIT) == sse("first")
            await asyncio.wait_for(
                h.server.stop(), 15
            )  # does not wait for the stream to end by itself
            with pytest.raises(httpx.HTTPError):
                await asyncio.wait_for(anext(chunks), WAIT)
        await asyncio.wait_for(h.provider.conns[0].gone.wait(), WAIT)
        assert h.tokens.lookup(token) is None  # every token ended with it
        assert not h.path.exists()
