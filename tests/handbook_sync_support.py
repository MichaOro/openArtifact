"""Helpers for the tests of the handbook sync (card #283): an archive built from fixture pages and a local fake server that serves it.

The fake server stands for ``codeload.github.com``: it answers ``GET /<owner>/<name>/tar.gz/refs/heads/<ref>`` with the archive and an ETag,
with ``304`` for the matching ``If-None-Match``. No test reaches the real network.
"""

from __future__ import annotations

import gzip
import io
import tarfile
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOP = "openArtifact-main"
PATH = "/MichaOro/openArtifact/tar.gz/refs/heads/main"


def page(
    id: str,
    title: str = "A page",
    body: str = "Some text.",
    order: int = 1,
    since: str = "0.1.0",
    summary: str = "One sentence.",
) -> str:
    return f"---\nid: {id}\ntitle: {title}\nsummary: {summary}\norder: {order}\nsince: {since}\n---\n\n{body}\n"


def index(version: str = "0.2.0") -> str:
    return (
        f"---\nid: index\ntitle: Handbook\nsummary: The cover.\norder: 0\nsince: 0.1.0\n"
        f"handbook_version: {version}\n---\n\nWelcome.\n"
    )


def pages(
    extra: Mapping[str, str | bytes] | None = None, version: str = "0.2.0"
) -> dict[str, str | bytes]:
    """Three pages of the contract (``index`` and two chapters) plus ``extra`` files by their name below ``docs/handbook/``."""
    return {
        "index.md": index(version),
        "getting-started.md": page(
            "getting-started", "Getting started", "Create a pipeline and run it with a zebra.", 1
        ),
        "explicit.md": page(
            "explicit", "Explicit instead of implicit", "Nothing happens by itself.", 2
        ),
        **(extra or {}),
    }


def archive(
    files: Mapping[str, str | bytes],
    top: str = TOP,
    others: Mapping[str, bytes] | None = None,
    members: Callable[[tarfile.TarFile], None] | None = None,
) -> bytes:
    """A ``tar.gz`` like GitHub's: everything below ``top``; ``files`` are below ``docs/handbook/``, ``others`` are other files of the
    repository, ``members`` adds hand-made members (a symlink, a ``..`` path)."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        everything: dict[str, str | bytes] = {
            **{f"docs/handbook/{name}": data for name, data in files.items()},
            **(others or {}),
        }
        for name, data in everything.items():
            payload = data.encode() if isinstance(data, str) else data
            info = tarfile.TarInfo(f"{top}/{name}")
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        if members:
            members(tar)
    return gzip.compress(raw.getvalue())


def symlink(name: str, target: str = "/etc/passwd") -> Callable[[tarfile.TarFile], None]:
    def add(tar: tarfile.TarFile) -> None:
        info = tarfile.TarInfo(name)
        info.type = tarfile.SYMTYPE
        info.linkname = target
        tar.addfile(info)

    return add


def raw_member(name: str, data: bytes = b"x") -> Callable[[tarfile.TarFile], None]:
    def add(tar: tarfile.TarFile) -> None:
        info = tarfile.TarInfo(name)
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))

    return add


class FakeCodeload:
    """The archive server. ``body`` and ``etag`` are what it serves now; ``status`` forces another answer (404, 500); ``hold`` (an event)
    makes it wait before it answers, so a test can start a second request meanwhile."""

    def __init__(self, body: bytes) -> None:
        self.body = body
        self.etag = '"v1"'
        self.status: int | None = None
        self.hold: threading.Event | None = None
        self.arrived = threading.Event()
        self.requests: list[tuple[str, str | None]] = []  # (path, If-None-Match)
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                fake.requests.append((self.path, self.headers.get("If-None-Match")))
                fake.arrived.set()
                if fake.hold is not None:
                    fake.hold.wait(10)
                if fake.status is not None:
                    self.send_response(fake.status)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                elif self.path != PATH:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                elif self.headers.get("If-None-Match") == fake.etag:
                    self.send_response(304)
                    self.send_header("ETag", fake.etag)
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-gzip")
                    self.send_header("ETag", fake.etag)
                    self.send_header("Content-Length", str(len(fake.body)))
                    self.end_headers()
                    self.wfile.write(fake.body)

            def log_message(self, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@contextmanager
def fake_codeload(body: bytes) -> Iterator[FakeCodeload]:
    server = FakeCodeload(body)
    try:
        yield server
    finally:
        server.close()
