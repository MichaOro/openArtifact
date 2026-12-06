"""A minimal client of the Docker Engine API over its Unix socket, for the runner only (ADR-113).

Only what the runner needs: create, attach (a hijacked connection that carries stdin in and the multiplexed stdout/stderr out),
start, wait, inspect, kill, remove and list by label. Plain HTTP/1.1 with ``Connection: close`` per call; nothing is pulled,
no image is built, no volume or network is created.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Mapping
from typing import Any
from urllib.parse import quote, urlencode

#: Largest JSON answer of the daemon that is read (an inspect or a list of containers).
MAX_ANSWER_BYTES = 8 * 1024 * 1024


class DockerError(Exception):
    """The daemon refused a call or answered in a way that cannot be used; ``status`` is its HTTP status (0: no answer)."""

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


async def _read_head(reader: asyncio.StreamReader) -> tuple[int, dict[str, str]]:
    line = await reader.readline()
    parts = line.decode("latin-1").split(" ", 2)
    if len(parts) < 2 or not parts[1].isdigit():
        raise DockerError("The Docker daemon did not answer with HTTP")
    status = int(parts[1])
    headers: dict[str, str] = {}
    while True:
        line = await reader.readline()
        if line in (b"\r\n", b"\n", b""):
            return status, headers
        name, _, value = line.decode("latin-1").partition(":")
        headers[name.strip().lower()] = value.strip()


async def _read_body(reader: asyncio.StreamReader, headers: Mapping[str, str]) -> bytes:
    if headers.get("transfer-encoding", "").lower() == "chunked":
        body = bytearray()
        while True:
            size_line = await reader.readline()
            size = int(size_line.split(b";")[0].strip() or b"0", 16)
            if size == 0:
                await reader.readline()
                return bytes(body)
            body += await reader.readexactly(size)
            await reader.readexactly(2)
            if len(body) > MAX_ANSWER_BYTES:
                raise DockerError("The Docker daemon's answer is too large")
    length = headers.get("content-length")
    if length is not None and length.isdigit():
        if int(length) > MAX_ANSWER_BYTES:
            raise DockerError("The Docker daemon's answer is too large")
        return await reader.readexactly(int(length))
    return await reader.read(MAX_ANSWER_BYTES)


class DockerClient:
    """Calls of the Docker Engine API at ``socket_path``."""

    def __init__(self, socket_path: str) -> None:
        self.socket_path = socket_path

    async def _connect(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        try:
            return await asyncio.open_unix_connection(self.socket_path, limit=1024 * 1024)
        except OSError as error:
            raise DockerError(
                f"The Docker daemon cannot be reached ({type(error).__name__})"
            ) from None

    async def call(
        self,
        method: str,
        path: str,
        query: Mapping[str, str] | None = None,
        body: Any = None,
        expect: tuple[int, ...] = (200, 201, 204),
    ) -> Any:
        """One call; the parsed JSON answer (``None`` when empty). :class:`DockerError` for any status not in ``expect``."""
        target = path + (f"?{urlencode(query)}" if query else "")
        payload = json.dumps(body).encode() if body is not None else b""
        reader, writer = await self._connect()
        try:
            head = (
                f"{method} {target} HTTP/1.1\r\nHost: docker\r\nConnection: close\r\n"
                f"Content-Type: application/json\r\nContent-Length: {len(payload)}\r\n\r\n"
            )
            writer.write(head.encode("latin-1") + payload)
            await writer.drain()
            status, headers = await _read_head(reader)
            raw = await _read_body(reader, headers)
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
        if status not in expect:
            message = ""
            with contextlib.suppress(ValueError, AttributeError):
                message = str(json.loads(raw).get("message") or "")
            raise DockerError(f"Docker answered {status} {message[:200]}".strip(), status)
        if not raw.strip():
            return None
        try:
            return json.loads(raw)
        except ValueError:
            raise DockerError("The Docker daemon's answer is not JSON") from None

    async def create(self, definition: Mapping[str, Any]) -> str:
        found = await self.call("POST", "/containers/create", body=definition, expect=(201,))
        if not isinstance(found, dict) or not isinstance(found.get("Id"), str):
            raise DockerError("The Docker daemon did not name the new container")
        return str(found["Id"])

    async def start(self, container: str) -> None:
        await self.call("POST", f"/containers/{quote(container)}/start", expect=(204, 304))

    async def wait(self, container: str) -> int:
        found = await self.call("POST", f"/containers/{quote(container)}/wait", expect=(200,))
        code = found.get("StatusCode") if isinstance(found, dict) else None
        if not isinstance(code, int):
            raise DockerError("The Docker daemon did not say how the container ended")
        return code

    async def inspect(self, container: str) -> dict[str, Any]:
        found = await self.call("GET", f"/containers/{quote(container)}/json", expect=(200,))
        if not isinstance(found, dict):
            raise DockerError("The Docker daemon's inspect answer cannot be read")
        return found

    async def kill(self, container: str) -> None:
        with contextlib.suppress(DockerError):  # already gone or not running: nothing to kill
            await self.call("POST", f"/containers/{quote(container)}/kill", expect=(204,))

    async def remove(self, container: str) -> None:
        await self.call(
            "DELETE",
            f"/containers/{quote(container)}",
            query={"force": "1", "v": "1"},
            expect=(204, 404),
        )

    async def list_labelled(self, label: str) -> list[dict[str, Any]]:
        filters = json.dumps({"label": [label]})
        found = await self.call("GET", "/containers/json", query={"all": "1", "filters": filters})
        return [c for c in found if isinstance(c, dict)] if isinstance(found, list) else []

    async def image_exists(self, image: str) -> bool:
        try:
            await self.call("GET", f"/images/{quote(image, safe='')}/json", expect=(200,))
        except DockerError as error:
            if error.status == 404:
                return False
            raise
        return True

    async def network_internal(self, name: str) -> bool | None:
        """Whether the network has no way out of the host (``Internal``); ``None`` when there is no network of that name."""
        try:
            found = await self.call("GET", f"/networks/{quote(name, safe='')}", expect=(200,))
        except DockerError as error:
            if error.status == 404:
                return None
            raise
        return bool(found.get("Internal")) if isinstance(found, dict) else False

    @contextlib.asynccontextmanager
    async def attach(self, container: str) -> AsyncIterator[Attached]:
        """A hijacked attach connection to a created container: stdin in, the multiplexed stdout and stderr out."""
        reader, writer = await self._connect()
        try:
            query = urlencode({"stream": "1", "stdin": "1", "stdout": "1", "stderr": "1"})
            writer.write(
                (
                    f"POST /containers/{quote(container)}/attach?{query} HTTP/1.1\r\nHost: docker\r\n"
                    "Connection: Upgrade\r\nUpgrade: tcp\r\nContent-Length: 0\r\n\r\n"
                ).encode("latin-1")
            )
            await writer.drain()
            status, _ = await _read_head(reader)
            if status not in (101, 200):
                raise DockerError(f"Docker refused to attach ({status})", status)
            yield Attached(reader, writer)
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()


class Attached:
    """The two directions of an attach connection."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._reader = reader
        self._writer = writer

    async def send_stdin(self, data: bytes) -> None:
        """Write ``data`` to the container's stdin and close it (the container reads to its end)."""
        self._writer.write(data)
        await self._writer.drain()
        if self._writer.can_write_eof():
            self._writer.write_eof()

    async def frames(self) -> AsyncIterator[tuple[int, bytes]]:
        """``(stream, chunk)`` until the container closes its output: stream 1 is stdout, 2 stderr."""
        while True:
            try:
                header = await self._reader.readexactly(8)
            except asyncio.IncompleteReadError:
                return
            size = int.from_bytes(header[4:8], "big")
            try:
                chunk = await self._reader.readexactly(size)
            except asyncio.IncompleteReadError as partial:
                chunk = partial.partial
            yield header[0], chunk
