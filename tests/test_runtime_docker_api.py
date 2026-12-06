"""The runner's Docker client against a small fake daemon on a Unix socket: the calls it makes, the answers it accepts, and the
answers it refuses (ADR-113). The real daemon is used in ``tests/sandbox``."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncGenerator, Callable
from pathlib import Path

import pytest

from openartifact.runtime.docker_api import MAX_ANSWER_BYTES, DockerClient, DockerError

Reply = Callable[[str, str, bytes], bytes]


def _http(status: int, body: bytes = b"", *, chunked: bool = False, length: bool = True) -> bytes:
    head = f"HTTP/1.1 {status} X\r\nContent-Type: application/json\r\n"
    if chunked:
        middle = len(body) // 2
        parts = [body[:middle], body[middle:]]
        payload = (
            b"".join(f"{len(p):x}\r\n".encode() + p + b"\r\n" for p in parts if p) + b"0\r\n\r\n"
        )
        return (head + "Transfer-Encoding: chunked\r\n\r\n").encode() + payload
    if length:
        head += f"Content-Length: {len(body)}\r\n"
    return (head + "\r\n").encode() + body


class FakeDaemon:
    def __init__(self, reply: Reply) -> None:
        self.reply = reply
        self.requests: list[tuple[str, str, bytes]] = []

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        line = (await reader.readline()).decode()
        method, target, _ = line.split(" ", 2)
        length = 0
        while (header := await reader.readline()) not in (b"\r\n", b""):
            name, _, value = header.decode().partition(":")
            if name.lower() == "content-length":
                length = int(value.strip())
        body = await reader.readexactly(length) if length else b""
        self.requests.append((method, target, body))
        if "/attach" in target:
            writer.write(b"HTTP/1.1 101 UPGRADED\r\nConnection: Upgrade\r\nUpgrade: tcp\r\n\r\n")
            await writer.drain()
            stdin = await reader.read()  # until the client closes its side
            for kind, chunk in ((1, b"got " + stdin), (2, b"warn")):
                writer.write(bytes([kind, 0, 0, 0]) + len(chunk).to_bytes(4, "big") + chunk)
            await writer.drain()
            writer.close()
            return
        writer.write(self.reply(method, target, body))
        await writer.drain()
        writer.close()


@pytest.fixture
async def daemon() -> AsyncGenerator[tuple[FakeDaemon, DockerClient], None]:
    path = Path("/tmp") / f"oa-d-{os.getpid()}-{id(object())}.sock"
    fake = FakeDaemon(lambda m, t, b: _http(200, b"{}"))
    server = await asyncio.start_unix_server(fake.handle, path=str(path))
    yield fake, DockerClient(str(path))
    server.close()
    path.unlink(missing_ok=True)


async def test_create_sends_the_definition_and_reads_the_id(
    daemon: tuple[FakeDaemon, DockerClient],
) -> None:
    fake, client = daemon
    fake.reply = lambda m, t, b: _http(201, b'{"Id": "abc123"}')
    assert await client.create({"Image": "img"}) == "abc123"
    method, target, body = fake.requests[-1]
    assert (method, target, json.loads(body)) == ("POST", "/containers/create", {"Image": "img"})


async def test_a_chunked_answer_is_read(daemon: tuple[FakeDaemon, DockerClient]) -> None:
    fake, client = daemon
    fake.reply = lambda m, t, b: _http(
        200, json.dumps([{"Id": "a"}, {"Id": "b"}]).encode(), chunked=True
    )
    assert [c["Id"] for c in await client.list_labelled("x=y")] == ["a", "b"]
    assert "filters=" in fake.requests[-1][1] and "all=1" in fake.requests[-1][1]


async def test_wait_inspect_start_kill_remove_and_image(
    daemon: tuple[FakeDaemon, DockerClient],
) -> None:
    fake, client = daemon
    answers = {
        "/containers/c/wait": _http(200, b'{"StatusCode": 3}'),
        "/containers/c/json": _http(200, b'{"State": {"OOMKilled": true}}'),
        "/containers/c/start": _http(204),
        "/containers/c/kill": _http(409, b'{"message": "not running"}'),
        "/images/img%3Atag/json": _http(404, b'{"message": "no such image"}'),
    }
    fake.reply = lambda m, t, b: answers.get(t.split("?")[0], _http(204))
    assert await client.wait("c") == 3
    assert (await client.inspect("c"))["State"]["OOMKilled"] is True
    await client.start("c")
    await client.kill("c")  # a container that is not running any more is no error
    await client.remove("c")
    assert "force=1" in fake.requests[-1][1]
    assert await client.image_exists("img:tag") is False


async def test_a_network_is_internal_when_the_daemon_says_so_and_unknown_when_it_is_not_there(
    daemon: tuple[FakeDaemon, DockerClient],
) -> None:
    fake, client = daemon
    fake.reply = lambda m, t, b: _http(200, b'{"Name": "agents", "Internal": true}')
    assert await client.network_internal("agents") is True
    assert fake.requests[-1][:2] == ("GET", "/networks/agents")
    fake.reply = lambda m, t, b: _http(200, b'{"Name": "agents", "Internal": false}')
    assert await client.network_internal("agents") is False
    fake.reply = lambda m, t, b: _http(
        200, b'{"Name": "agents"}'
    )  # a daemon that leaves the field out: not internal
    assert await client.network_internal("agents") is False
    fake.reply = lambda m, t, b: _http(404, b'{"message": "network x not found"}')
    assert await client.network_internal("x") is None
    fake.reply = lambda m, t, b: _http(500, b'{"message": "boom"}')
    with pytest.raises(DockerError, match="boom"):
        await client.network_internal("agents")


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (_http(500, b'{"message": "boom"}'), "Docker answered 500 boom"),
        (b"garbage\r\n\r\n", "The Docker daemon did not answer with HTTP"),
        (_http(200, b"not json"), "The Docker daemon's answer is not JSON"),
        (_http(201, b'{"Warnings": []}'), "The Docker daemon did not name the new container"),
    ],
)
async def test_an_answer_that_cannot_be_used_is_a_docker_error(
    daemon: tuple[FakeDaemon, DockerClient], answer: bytes, message: str
) -> None:
    fake, client = daemon
    fake.reply = lambda m, t, b: answer
    with pytest.raises(DockerError, match=message):
        await (client.create({}) if "name" in message else client.call("GET", "/x"))


async def test_a_too_large_answer_is_refused(daemon: tuple[FakeDaemon, DockerClient]) -> None:
    fake, client = daemon
    fake.reply = lambda m, t, b: (
        f"HTTP/1.1 200 OK\r\nContent-Length: {MAX_ANSWER_BYTES + 1}\r\n\r\n".encode()
    )
    with pytest.raises(DockerError, match="too large"):
        await client.call("GET", "/x")


async def test_an_unreachable_daemon_is_a_docker_error(tmp_path: Path) -> None:
    with pytest.raises(DockerError, match="cannot be reached"):
        await DockerClient(str(tmp_path / "none.sock")).call("GET", "/x")


async def test_attach_sends_stdin_closes_it_and_reads_the_two_streams(
    daemon: tuple[FakeDaemon, DockerClient],
) -> None:
    _, client = daemon
    async with client.attach("c") as attached:
        await attached.send_stdin(b"the job")
        frames = [frame async for frame in attached.frames()]
    assert frames == [(1, b"got the job"), (2, b"warn")]


async def test_attach_that_is_refused_is_a_docker_error() -> None:
    async def refuse(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readline()
        writer.write(_http(404, b'{"message": "no such container"}'))
        await writer.drain()
        writer.close()

    path = Path("/tmp") / f"oa-a-{os.getpid()}.sock"
    server = await asyncio.start_unix_server(refuse, path=str(path))
    try:
        with pytest.raises(DockerError, match="refused to attach"):
            async with DockerClient(str(path)).attach("c"):
                pass
    finally:
        server.close()
        path.unlink(missing_ok=True)
