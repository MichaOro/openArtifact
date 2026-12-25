"""Fingerprinted static files, served before the middleware stack and the route matching (ADR-188).

A request for ``/static/<build>/js/main.js`` used to pay the route matching and every middleware layer of the single event loop, about
2.5 ms a file; a page names 200 of them. :class:`StaticIndex` reads the static directories once (the files, their ETags, and a gzip and a brotli of
each text file made once), and :class:`FingerprintedStatic` answers from that memory.

It answers only what the index knows, under the current build. The URL is never turned into a file path: it is a key of a dictionary,
so ``..`` or an absolute path is no file and falls through to the normal stack, which answers as it did before (the mount of
:class:`~openartifact.web.static.RevalidatingStaticFiles`: an older build, the plain URL, a range request, a missing file, a method
other than GET and HEAD).
"""

from __future__ import annotations

import gzip
import hashlib
import mimetypes
import os
import re
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import brotli
from fastapi import FastAPI
from starlette.types import ASGIApp, Receive, Scope, Send

from openartifact.cache.http_cache import IMMUTABLE
from openartifact.web.generated import GeneratedFiles

#: The key of the scope in which :class:`StaticFirst` hands the file it found to the responder behind the guards.
SCOPE_KEY = "openartifact.static_entry"
#: A text file below this size is sent as it is: the gzip header and the round trip of the decision are not worth the few bytes.
MIN_COMPRESS_BYTES = 256
_COMPRESSIBLE_TYPES = frozenset(
    {"application/json", "application/javascript", "application/xml", "image/svg+xml"}
)
_QUALITY = re.compile(r"^\s*q\s*=\s*([0-9.]+)\s*$")


def is_compressible(media_type: str) -> bool:
    """Whether a media type is text that gzip shrinks: ``text/*``, JSON, JavaScript, XML and SVG (not images, fonts or archives)."""
    media = media_type.partition(";")[0].strip().lower()
    return (
        media.startswith("text/")
        or media in _COMPRESSIBLE_TYPES
        or media.endswith(("+json", "+xml"))
    )


def _allows(header: str, names: tuple[str, ...]) -> bool:
    """Whether an ``Accept-Encoding`` header allows a coding: named (or ``*``) and not with a quality of 0."""
    wildcard: bool | None = None
    for part in header.split(","):
        coding, _, params = part.partition(";")
        coding = coding.strip().lower()
        if coding not in (*names, "*"):
            continue
        quality = _QUALITY.match(params)
        try:
            allowed = quality is None or float(quality.group(1)) > 0
        except ValueError:
            allowed = False
        if coding == "*":
            wildcard = allowed
        else:
            return allowed
    return bool(wildcard)


def accepts_gzip(header: str) -> bool:
    """Whether an ``Accept-Encoding`` header allows gzip: named (or ``*``) and not with a quality of 0."""
    return _allows(header, ("gzip", "x-gzip"))


def accepts_brotli(header: str) -> bool:
    """Whether an ``Accept-Encoding`` header allows brotli: named (``*`` does not count, a client that names no ``br`` may not read it)
    and not with a quality of 0."""
    return any(
        part.partition(";")[0].strip().lower() == "br" for part in header.split(",")
    ) and _allows(header, ("br",))


@dataclass
class StaticEntry:
    """One file in memory: its bytes, its gzip when that is smaller, and the headers that go with each."""

    body: bytes
    media_type: str
    etag: str
    gzipped: bytes | None = None
    brotlied: bytes | None = None

    @property
    def content_type(self) -> bytes:
        # the same charset rule as starlette's FileResponse, so the header equals the one of the mount
        suffix = "; charset=utf-8" if self.media_type.startswith("text/") else ""
        return f"{self.media_type}{suffix}".encode()

    def etag_for(self, encoding: str | None) -> str:
        """The ETag of one representation: each encoding has its own, as two bodies of one URL must not share a strong validator."""
        return self.etag[:-1] + f'-{encoding}"' if encoding else self.etag

    def choose(self, accept_encoding: str) -> tuple[str | None, bytes]:
        """The encoding to answer with (``br``, else ``gzip``, else ``None``) and the body in it."""
        if self.brotlied is not None and accepts_brotli(accept_encoding):
            return "br", self.brotlied
        if self.gzipped is not None and accepts_gzip(accept_encoding):
            return "gzip", self.gzipped
        return None, self.body


class StaticIndex:
    """The files of the static directories under one build, read once: ``/static/<build>/<path>`` -> :class:`StaticEntry`.

    A file of an earlier directory shadows the same path of a later one, as in the mount. A symbolic link that leaves its directory is
    no entry (the mount refuses it as well).

    ``generated`` are files made at start (``web/generated.py``): they are entries like the others, under the same build and the same
    cache policy. A file of a directory wins over a generated file of the same path."""

    def __init__(
        self,
        directories: Sequence[str | os.PathLike[str]],
        build: str,
        generated: GeneratedFiles | None = None,
    ) -> None:
        self.prefix = f"/static/{build}/"
        self.entries: dict[str, StaticEntry] = {}
        for directory in directories:
            self._read(Path(directory))
        if generated is not None:
            for key, (body, media_type) in generated.items():
                self.entries.setdefault(key, self._entry(body, media_type))

    @staticmethod
    def _entry(body: bytes, media_type: str) -> StaticEntry:
        """The entry of one file: its ETag and, for a text file, the gzip made once when it is smaller."""
        etag = '"' + hashlib.sha256(body).hexdigest()[:20] + '"'
        packed: bytes | None = None
        if is_compressible(media_type) and len(body) >= MIN_COMPRESS_BYTES:
            candidate = gzip.compress(body, compresslevel=9, mtime=0)
            packed = candidate if len(candidate) < len(body) else None
        return StaticEntry(body, media_type, etag, packed)

    def precompress_brotli(self) -> None:
        """Make the brotli of every entry that has a gzip, at the top quality, the largest file first. It costs seconds (about 6 s for
        the 420 files of the application on the development host, the gzip at level 9 takes 0.2 s), so the application runs it in a
        thread (:meth:`start_brotli`) and a file is answered in gzip until its brotli exists. Only a brotli smaller than the gzip is kept."""
        for entry in sorted(self.entries.values(), key=lambda e: len(e.body), reverse=True):
            if entry.gzipped is None:
                continue
            candidate = brotli.compress(entry.body, quality=11)
            if len(candidate) < len(entry.gzipped):
                entry.brotlied = candidate  # one assignment: a request sees the old state or the new, never half

    def start_brotli(self) -> threading.Thread:
        """Run :meth:`precompress_brotli` in a daemon thread (the library leaves the GIL while it compresses) and return it."""
        thread = threading.Thread(target=self.precompress_brotli, name="static-brotli", daemon=True)
        thread.start()
        return thread

    def _read(self, directory: Path) -> None:
        root = directory.resolve()
        for path in sorted(p for p in directory.rglob("*") if p.is_file()):
            key = path.relative_to(directory).as_posix()
            if key in self.entries or not path.resolve().is_relative_to(root):
                continue
            try:
                body = path.read_bytes()
            except OSError:
                continue
            media_type = mimetypes.guess_type(path.name)[0] or "text/plain"
            self.entries[key] = self._entry(body, media_type)

    def lookup(self, path: str) -> StaticEntry | None:
        """The file of a URL path, or ``None`` for anything the index does not hold (other builds, other prefixes, ``..``)."""
        if not path.startswith(self.prefix):
            return None
        return self.entries.get(path[len(self.prefix) :])


def _none_match(header: str, etag: str) -> bool:
    """``If-None-Match`` against one ETag, by the weak comparison that applies to GET."""
    if header.strip() == "*":
        return True
    wanted = etag.removeprefix("W/")
    return any(tag.strip().removeprefix("W/") == wanted for tag in header.split(","))


class FingerprintedStatic:
    """The ASGI application that answers a file of the index: ``200`` or ``304``, ``HEAD`` without a body.

    It sits behind the guards of the stack that matter for a static file (:class:`StaticFirst`), so it adds only what belongs to the
    file: type, length, validator, the immutable cache policy and ``Vary: Accept-Encoding``."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        entry: StaticEntry = scope[SCOPE_KEY]
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        encoding, body = entry.choose(headers.get("accept-encoding", ""))
        etag = entry.etag_for(encoding)
        answer: list[tuple[bytes, bytes]] = [
            (b"cache-control", IMMUTABLE.encode()),
            (b"etag", etag.encode()),
        ]
        if entry.gzipped is not None:
            answer.append((b"vary", b"Accept-Encoding"))
        if _none_match(headers.get("if-none-match", ""), etag) and "if-none-match" in headers:
            await send({"type": "http.response.start", "status": 304, "headers": answer})
            await send({"type": "http.response.body", "body": b""})
            return
        answer += [
            (b"content-type", entry.content_type),
            (b"content-length", str(len(body)).encode()),
        ]
        if encoding:
            answer.append((b"content-encoding", encoding.encode()))
        await send({"type": "http.response.start", "status": 200, "headers": answer})
        await send(
            {"type": "http.response.body", "body": b"" if scope["method"] == "HEAD" else body}
        )


class StaticFirst:
    """Hand a request for a file of the index to :class:`FingerprintedStatic`, before the middleware stack and the routes.

    ``guarded`` is the answering application with the guards a static file still needs around it (the security headers and the host
    check, built by the caller). A request that is not an exact hit (see the module text) returns ``False`` and goes the usual way."""

    def __init__(self, index: StaticIndex, guarded: ASGIApp) -> None:
        self.index = index
        self.guarded = guarded

    def wants(self, scope: Scope) -> bool:
        """Whether this request is one for a file of the index that the fast path may answer in full."""
        if scope["type"] != "http" or scope["method"] not in ("GET", "HEAD"):
            return False
        if not scope["path"].startswith(self.index.prefix):
            return False
        # a range is the mount's business (partial answers); a file the index lacks is its 404
        if any(name == b"range" for name, _ in scope["headers"]):
            return False
        entry = self.index.lookup(scope["path"])
        if entry is None:
            return False
        scope[SCOPE_KEY] = entry
        return True

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.guarded(scope, receive, send)


class StaticFirstApp(FastAPI):
    """The application, with :class:`StaticFirst` in front of Starlette's own ``__call__`` (which builds the middleware stack and
    matches the routes): a request the fast path wants never enters either."""

    static_first: StaticFirst | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        first = self.static_first
        if first is not None and first.wants(scope):
            await first(scope, receive, send)
            return
        await super().__call__(scope, receive, send)
