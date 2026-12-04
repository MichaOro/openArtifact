"""The manual sync of the handbook from the public repository (card #283, ADR-124 addendum).

The user presses *Update handbook* (Personal > Assistant); nothing else calls :func:`sync`: no job, no timer, no call at the start and
no tool of the assistant. One request fetches the archive of the whole branch from ``codeload.github.com`` (the host and the scheme are
fixed in code, and so are the repository and the branch: :data:`SOURCE_REPOSITORY` and :data:`SOURCE_REF`; the user can only press the
button, nothing about the source is a setting). The request is conditional
(``If-None-Match`` with the ETag of the last successful sync), so an unchanged branch costs one ``304``.

The archive is read as a stream and **only** the ``.md`` files below ``<top directory>/docs/handbook/`` are looked at; nothing is
extracted or written anywhere. The whole set is parsed and checked first (:func:`openartifact.handbook.index.parse_page`, the page
contract); only then :func:`openartifact.handbook.store.replace_all` replaces the old set in one transaction. Any error leaves the old
set as it was and is returned as plain words in the :class:`SyncResult`. Limits: the archive 64 MiB, what it unpacks to 256 MiB, one
handbook file 512 KiB, 500 handbook files, 60 seconds.
"""

from __future__ import annotations

import asyncio
import gzip
import io
import re
import sqlite3
import tarfile
import zlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath

from openartifact.handbook.index import COVER_ID, HandbookError, Page, parse_page
from openartifact.handbook.store import (
    PAGE_MAX_BYTES,
    HandbookStoreError,
    SetMeta,
    replace_all,
    sha256_of,
)

#: The only host and scheme the archive is fetched from, and the only repository and branch. Constants, not settings: neither the user
#: nor the assistant can choose another (owner's decision of card #283, 2026-12-01). The ETag is stored with them (``SOURCE``).
HOST = "codeload.github.com"
SOURCE_REPOSITORY = "MichaOro/openArtifact"
SOURCE_REF = "main"
#: The source as shown (read-only) in the state: ``owner/name@branch``.
SOURCE = f"{SOURCE_REPOSITORY}@{SOURCE_REF}"

#: Where the handbook is in the repository.
HANDBOOK_DIR = ("docs", "handbook")

ARCHIVE_MAX_BYTES = 64 * 1024 * 1024
UNPACKED_MAX_BYTES = 256 * 1024 * 1024
FILES_MAX = 500
TIMEOUT_SECONDS = 60

_COMMIT = re.compile(r"^[0-9a-f]{7,40}$")


def archive_url(base: str | None = None) -> str:
    """The address of the archive: built only from the constants. ``base`` (scheme and host) exists for the tests of this card only."""
    return f"{base or f'https://{HOST}'}/{SOURCE_REPOSITORY}/tar.gz/refs/heads/{SOURCE_REF}"


@dataclass(frozen=True)
class SyncSettings:
    """What the sync is told: the ETag of the last successful sync (``None``: none). The source itself is not an input."""

    etag: str | None = None
    #: Scheme and host of the archive; set by the tests only, ``None`` is the fixed host.
    base: str | None = None


@dataclass(frozen=True)
class Download:
    """The answer of the archive request as far as it was read: ``truncated`` means the body went over the limit."""

    status: int
    etag: str | None
    body: bytes
    truncated: bool = False


class FetchError(Exception):
    """The archive could not be fetched; the message is plain words for the user."""


#: ``fetch(url, etag, limit)`` sends the (conditional) GET and returns what came back; it raises :class:`FetchError` or any other error.
Fetch = Callable[[str, str | None, int], Awaitable[Download]]


@dataclass(frozen=True)
class SyncResult:
    """The outcome of one sync. ``status`` is ``updated``, ``up_to_date`` or ``failed``; ``etag`` is the one to keep after ``updated``."""

    status: str
    pages: int = 0
    source_version: str | None = None
    source_ref: str | None = None
    fetched_at: str = ""
    error: str | None = None
    etag: str | None = None

    def public(self) -> dict[str, object]:
        """What is stored as the last result and shown (the ETag is not part of it)."""
        return {
            "status": self.status,
            "pages": self.pages,
            "source_version": self.source_version,
            "source_ref": self.source_ref,
            "fetched_at": self.fetched_at,
            "error": self.error,
        }


class _ArchiveError(Exception):
    """An archive that is not accepted; the message is the reason in plain words."""


class _Capped(io.RawIOBase):
    """The unpacked bytes of the archive, counted: more than the limit is a refused archive (a small file that expands to gigabytes)."""

    def __init__(self, source: io.BufferedIOBase, limit: int) -> None:
        self._source = source
        self._left = limit

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: bytearray | memoryview) -> int:  # type: ignore[override]
        data = self._source.read(len(buffer))
        self._left -= len(data)
        if self._left < 0:
            raise _ArchiveError(
                f"the archive unpacks to more than {UNPACKED_MAX_BYTES // (1024 * 1024)} MiB"
            )
        buffer[: len(data)] = data
        return len(data)


def _clean_path(name: str) -> tuple[str, ...]:
    """The parts of a member's path; ``..`` and an absolute path refuse the archive."""
    if name.startswith(("/", "\\")) or "\\" in name or "\x00" in name:
        raise _ArchiveError(f"the archive has an unsafe path ('{name[:80]}')")
    parts = tuple(p for p in PurePosixPath(name).parts if p not in ("", "."))
    if ".." in parts:
        raise _ArchiveError(f"the archive has an unsafe path ('{name[:80]}')")
    return parts


def _source_ref(ref: str, top: str, header: object) -> str:
    """The branch, with the start of the commit when the archive tells it (the pax header ``comment`` of GitHub, or a top directory
    ``<name>-<commit>``)."""
    commit = str(header or "").strip().lower()
    if not _COMMIT.match(commit):
        tail = top.rpartition("-")[2].lower()
        commit = tail if _COMMIT.match(tail) else ""
    return f"{ref}@{commit[:7]}" if commit else ref


def read_archive(body: bytes, ref: str) -> tuple[list[Page], str]:
    """The pages of the archive and the ``source_ref``. Nothing is written: only members under ``<top>/docs/handbook/`` that end in
    ``.md`` are read, in memory. Raises :class:`_ArchiveError` or :class:`HandbookError` (the reason in words)."""
    pages: dict[str, Page] = {}
    top: str | None = None
    header: object = None
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as unpacked:
            stream = io.BufferedReader(_Capped(unpacked, UNPACKED_MAX_BYTES))
            with tarfile.open(fileobj=stream, mode="r|") as archive:
                for member in archive:
                    parts = _clean_path(member.name)
                    if not parts:
                        continue
                    header = archive.pax_headers.get("comment", header)
                    if top is None:
                        top = parts[0]
                    elif parts[0] != top:
                        raise _ArchiveError("the archive has more than one top directory")
                    inner = parts[1:]
                    if inner[: len(HANDBOOK_DIR)] != HANDBOOK_DIR or len(inner) <= len(
                        HANDBOOK_DIR
                    ):
                        continue  # not the handbook: not read, not written
                    relative = "/".join(inner[len(HANDBOOK_DIR) :])
                    if member.isdir():
                        continue
                    if not member.isfile():
                        raise _ArchiveError(
                            f"'{relative}' in the handbook is a link or a special file, not a file"
                        )
                    if not relative.endswith(".md"):
                        continue
                    if len(pages) >= FILES_MAX:
                        raise _ArchiveError(f"the handbook has more than {FILES_MAX} files")
                    if member.size > PAGE_MAX_BYTES:
                        raise _ArchiveError(
                            f"'{relative}' is {member.size} bytes, over the limit of {PAGE_MAX_BYTES} (512 KiB) a file"
                        )
                    handle = archive.extractfile(member)
                    raw = handle.read(PAGE_MAX_BYTES + 1) if handle else b""
                    try:
                        text = raw.decode("utf-8")
                    except UnicodeDecodeError:
                        raise HandbookError(f"{relative}: the file is not UTF-8 text") from None
                    page = parse_page(text, relative)
                    if page.id in pages:
                        raise HandbookError(
                            f"{relative}: id '{page.id}' is also used by {pages[page.id].file}"
                        )
                    pages[page.id] = page
    except (tarfile.TarError, gzip.BadGzipFile, EOFError, zlib.error, OSError) as error:
        raise _ArchiveError(f"the answer is not a valid archive ({type(error).__name__})") from None
    if COVER_ID not in pages or pages[COVER_ID].file != f"{COVER_ID}.md":
        raise _ArchiveError("docs/handbook/index.md is missing in the repository")
    return list(pages.values()), _source_ref(ref, top or "", header)


def _now() -> str:
    return datetime.now(UTC).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")


def loaded(conn: sqlite3.Connection) -> tuple[int, str | None, str | None, str | None]:
    """(number of pages, source_version, source_ref, fetched_at) of the set in the table; 0 pages and ``None`` when empty."""
    count = int(conn.execute("SELECT count(*) FROM handbook_pages").fetchone()[0])
    row = conn.execute(
        "SELECT source_version, source_ref, fetched_at FROM handbook_pages LIMIT 1"
    ).fetchone()
    return (count, *row) if row else (0, None, None, None)


def _holds(conn: sqlite3.Connection, extra: Sequence[Page]) -> bool:
    """True when the table has every page of ``extra`` with the text it has now (and nothing of a distribution that is gone is checked: the
    next change of the repository replaces the set)."""
    have = dict(conn.execute("SELECT id, sha256 FROM handbook_pages").fetchall())
    return all(have.get(page.id) == sha256_of(page.text) for page in extra)


async def sync(
    conn: sqlite3.Connection,
    settings: SyncSettings,
    fetch: Fetch,
    extra: Sequence[Page] = (),
) -> SyncResult:
    """Fetch the archive and make it the handbook, or say why not. ``conn`` is a connection to the database with
    ``isolation_level=None`` (``replace_all`` needs it) and ``check_same_thread=False`` (the write runs in a worker thread). Never raises for a fault of the fetch, the archive or the pages: the old set stays and
    the result is ``failed`` with the reason."""
    stamp = _now()

    def refuse(
        reason: str,
    ) -> SyncResult:  # not the engine's failed(): a sync outcome, no node error kind
        return SyncResult("failed", fetched_at=stamp, error=reason)

    url = archive_url(settings.base)
    count, version, ref, _ = loaded(conn)
    # an empty table is filled, whatever the ETag says; so is a set that does not hold the pages of the distributions as they are now
    etag = settings.etag if count and _holds(conn, extra) else None
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            got = await fetch(url, etag, ARCHIVE_MAX_BYTES)
    except FetchError as error:
        return refuse(str(error))
    except TimeoutError:
        return refuse(f"the repository did not answer within {TIMEOUT_SECONDS} seconds")
    except Exception as error:
        return refuse(f"the repository could not be reached ({type(error).__name__})")
    if got.status == 304:
        return SyncResult(
            "up_to_date", pages=count, source_version=version, source_ref=ref, fetched_at=stamp
        )
    if got.status == 404:
        return refuse(
            f"the repository or the branch was not found ({SOURCE_REPOSITORY}, {SOURCE_REF})"
        )
    if got.status != 200:
        return refuse(f"the repository answered with status {got.status}")
    if got.truncated or len(got.body) > ARCHIVE_MAX_BYTES:
        return refuse(
            f"the archive is larger than the limit of {ARCHIVE_MAX_BYTES // (1024 * 1024)} MiB"
        )
    try:
        repository, source_ref = await asyncio.to_thread(read_archive, got.body, SOURCE_REF)
        pages = [*repository, *extra]
        cover = next(p for p in repository if p.id == COVER_ID)
        meta = SetMeta(cover.handbook_version, source_ref, fetched_at=stamp)
        written = await asyncio.to_thread(replace_all, conn, pages, meta)
    except (_ArchiveError, HandbookError, HandbookStoreError) as error:
        return refuse(str(error))
    except sqlite3.Error as error:
        return refuse(f"the handbook could not be stored ({type(error).__name__})")
    return SyncResult(
        "updated",
        pages=written,
        source_version=cover.handbook_version,
        source_ref=source_ref,
        fetched_at=stamp,
        etag=got.etag,
    )


__all__ = [
    "ARCHIVE_MAX_BYTES",
    "FILES_MAX",
    "HOST",
    "SOURCE",
    "SOURCE_REF",
    "SOURCE_REPOSITORY",
    "UNPACKED_MAX_BYTES",
    "Download",
    "Fetch",
    "FetchError",
    "SyncResult",
    "SyncSettings",
    "archive_url",
    "loaded",
    "read_archive",
    "sync",
]
