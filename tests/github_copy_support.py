"""Stand-ins for the tests of the local copy of a repository (ADR-166): archives built in memory (hostile ones too) and a small HTTP
server on the loopback that plays GitHub's API and its download host."""

from __future__ import annotations

import gzip
import io
import tarfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOP = "octo-hello-0123abc"

# ── archives built in memory ──────────────────────────────────────────────────────────────────────────────────────


@dataclass
class Member:
    name: str
    data: bytes = b""
    kind: bytes = tarfile.REGTYPE
    link: str = ""


def tarball(members: list[Member], *, gz: bool = True) -> bytes:
    """What GitHub serves: a pax global header and one top directory, with ``members`` below it (their names are written as they are)."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        top = tarfile.TarInfo(TOP + "/")
        top.type = tarfile.DIRTYPE
        tar.addfile(top)
        for member in members:
            info = tarfile.TarInfo(member.name)
            info.type = member.kind
            info.linkname = member.link
            if member.kind == tarfile.REGTYPE:
                info.size = len(member.data)
                tar.addfile(info, io.BytesIO(member.data))
            else:
                tar.addfile(info)
    data = raw.getvalue()
    return gzip.compress(data) if gz else data


# ── a stand-in for GitHub ─────────────────────────────────────────────────────────────────────────────────────────


@dataclass
class Fake:
    """What the two servers answer (``api``: the REST API, ``dl``: the download host) and what reached them."""

    api: str = ""
    dl: str = ""
    archive: bytes = b""
    api_requests: list[tuple[str, str | None]] = field(default_factory=list)
    dl_requests: list[tuple[str, str | None]] = field(default_factory=list)
    gate: threading.Event | None = None
    #: A path (below ``/repos/``) mapped to what it answers instead of the redirect: (status, headers, body).
    answers: dict[str, tuple[int, dict[str, str], bytes]] = field(default_factory=dict)


def _handler(fake: Fake, role: str) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:  # silence
            pass

        def do_GET(self) -> None:
            auth = self.headers.get("Authorization")
            if role == "dl":
                fake.dl_requests.append((self.path, auth))
                self._send(200, {"Content-Type": "application/x-gzip"}, fake.archive)
                return
            fake.api_requests.append((self.path, auth))
            if fake.gate is not None:
                fake.gate.wait(10)
            if auth == "Bearer bad":
                self._send(401, {}, b'{"message":"Bad credentials"}')
            elif (found := fake.answers.get(self.path)) is not None:
                self._send(*found)
            elif "/nothing/" in self.path:
                self._send(404, {}, b'{"message":"Not Found"}')
            else:
                self._send(302, {"Location": f"{fake.dl}/codeload{self.path}"}, b"")

        def _send(self, status: int, headers: dict[str, str], body: bytes) -> None:
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


@contextmanager
def github(archive: bytes) -> Iterator[Fake]:
    fake = Fake(archive=archive)
    servers = [ThreadingHTTPServer(("127.0.0.1", 0), _handler(fake, r)) for r in ("api", "dl")]
    fake.api = f"http://127.0.0.1:{servers[0].server_address[1]}"
    fake.dl = f"http://127.0.0.1:{servers[1].server_address[1]}"
    threads = [
        threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        for s in servers
    ]
    for thread in threads:
        thread.start()
    try:
        yield fake
    finally:
        if fake.gate is not None:
            fake.gate.set()
        for server in servers:
            server.shutdown()
            server.server_close()
