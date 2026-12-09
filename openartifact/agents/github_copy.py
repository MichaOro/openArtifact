"""The throw-away copy of a repository for one run of a GitHub MCP node (ADR-166).

The application downloads the archive of the repository from GitHub's REST API (one request, the token of the node as bearer, the
redirect to the download host followed without the token), unpacks it safely into a directory of the run and answers the reads of code
from there. The archive is data from somebody else: only regular files and directories are written, nothing leaves the directory, and
every size is capped. Nothing from the repository is ever run.

:class:`Copies` holds the copies of one node run and throws them away with :meth:`Copies.close`; :func:`sweep` removes what a crash
left, when the application starts.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import gzip
import logging
import os
import secrets
import shutil
import tarfile
import threading
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import quote, urljoin, urlsplit

import httpx2

from openartifact.agents.mcp_client import GuardedTransport
from openartifact.engine.http_runner import AddressRefusedError

logger = logging.getLogger(__name__)

API_BASE = "https://api.github.com"
#: The folder of the data directory that holds the copies, one directory per node run.
FOLDER = "github-copies"
RUN_PREFIX = "run-"
#: The most copies one node run makes (another repository or another ref is another copy).
MAX_COPIES = 3
MAX_REDIRECTS = 3
#: How long a copy that failed for now (the network) is not asked for again.
RETRY_AFTER_SECONDS = 30.0
CHUNK = 64 * 1024

T = TypeVar("T")


@dataclass(frozen=True)
class CopyLimits:
    """The caps of one copy. The archive is read as it comes out of the decompression, not as its headers say."""

    #: The archive as it is downloaded (compressed).
    download_bytes: int = 60 * 1024 * 1024
    #: All files together once unpacked.
    extracted_bytes: int = 250 * 1024 * 1024
    files: int = 20_000
    #: One file: a larger one is left out of the copy (a read of it goes to GitHub).
    file_bytes: int = 5 * 1024 * 1024
    #: The time of the download.
    seconds: float = 60.0


class CopyError(Exception):
    """A copy cannot be made. ``kind``: ``not_found`` (no such repository or ref, or the token cannot see it), ``refused`` (the token or
    the rights), ``too_big``, ``disk`` (the copies of all runs together), ``network``, ``bad_archive``, ``limit`` (the copies of the run), ``closed``, ``stopped``. The message is a
    sentence for the agent and never holds the token."""

    def __init__(self, message: str, kind: str) -> None:
        super().__init__(message)
        self.kind = kind


class Disk:
    """What the copies of every run together use (bytes), in the memory of the process: one process per data directory (ADR-094)."""

    def __init__(self, limit: int = 1024 * 1024 * 1024) -> None:
        self.limit = limit
        self.used = 0
        self._lock = threading.Lock()

    def reserve(self, size: int) -> bool:
        with self._lock:
            if self.used + size > self.limit:
                return False
            self.used += size
            return True

    def release(self, size: int) -> None:
        with self._lock:
            self.used = max(0, self.used - size)


#: The disk of the process.
DISK = Disk()


@dataclass
class Extracted:
    """What an archive gave: the files written (path below the top directory, size), the files left out (path, why) and how many
    entries were refused (a link, a device, a name that leaves the directory)."""

    files: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)
    refused: int = 0
    size: int = 0


@dataclass
class RepositoryCopy:
    """One copy: where it is and what is in it."""

    owner: str
    repo: str
    #: The ref that was asked for ("" is the default branch).
    ref: str
    root: Path
    files: dict[str, int]
    skipped: dict[str, str]
    refused: int
    size: int
    #: How many calls were answered from it.
    served: int = 0

    @property
    def label(self) -> str:
        return f"{self.owner}/{self.repo}"

    @property
    def ref_text(self) -> str:
        return f"ref {self.ref}" if self.ref else "default branch"


class _Counted:
    """The decompressed stream, refused once more than ``limit`` bytes came out of it: a few kilobytes can unpack to gigabytes."""

    def __init__(self, inner: Any, limit: int, message: str) -> None:
        self._inner, self._left, self._message = inner, limit, message

    def read(self, size: int = -1) -> bytes:
        data: bytes = self._inner.read(size if size is not None and size >= 0 else CHUNK)
        self._left -= len(data)
        if self._left < 0:
            raise CopyError(self._message, "too_big")
        return data


def _is_safe(name: str) -> list[str] | None:
    """The parts of ``name`` below the top directory, or ``None`` when the name is absolute, goes up (``..``), has an empty or ``.``
    part or a NUL: such an entry is not written."""
    if not name or name.startswith("/") or "\0" in name:
        return None
    parts = name.rstrip("/").split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    return parts[1:]


def extract_archive(
    archive: Path, dest: Path, limits: CopyLimits, stop: threading.Event | None = None
) -> Extracted:
    """Unpack ``archive`` (a gzip-compressed tar as GitHub serves it) into ``dest`` and say what was written.

    Only regular files are written (mode 0600, ``O_EXCL`` and ``O_NOFOLLOW``) in directories of mode 0700; links, devices, FIFOs, names
    that are absolute or go up, a second entry of a name and an entry below a file are skipped. The first path component (the top
    directory) is dropped. More than ``limits.files`` files or ``limits.extracted_bytes`` bytes ends it with :class:`CopyError`
    (``too_big``); so does an archive that cannot be read (``bad_archive``). The caller removes ``dest`` after an error.
    """
    unpacked = limits.extracted_bytes + limits.files * 2048 + 1024 * 1024
    too_big = f"The archive unpacks to more than {limits.extracted_bytes} bytes"
    result = Extracted()
    members = 0
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with archive.open("rb") as raw, gzip.GzipFile(fileobj=raw) as unzipped:
            counted = _Counted(unzipped, unpacked, too_big)
            with tarfile.open(fileobj=counted, mode="r|") as tar:  # type: ignore[call-overload]
                for member in tar:
                    if stop is not None and stop.is_set():
                        raise CopyError("The copy was stopped", "stopped")
                    members += 1
                    if members > limits.files * 2 + 100:
                        raise CopyError(
                            f"The archive holds more than {limits.files} files", "too_big"
                        )
                    _write_member(tar, member, dest, limits, result, too_big)
    except CopyError:
        raise
    except (tarfile.TarError, EOFError, gzip.BadGzipFile, zlib.error) as error:
        raise CopyError(
            f"The archive of the repository could not be read ({type(error).__name__})",
            "bad_archive",
        ) from None
    except OSError as error:
        raise CopyError(
            f"The archive of the repository could not be written ({type(error).__name__})",
            "bad_archive",
        ) from None
    return result


def _write_member(
    tar: tarfile.TarFile,
    member: tarfile.TarInfo,
    dest: Path,
    limits: CopyLimits,
    result: Extracted,
    too_big: str,
) -> None:
    parts = _is_safe(member.name)
    if parts is None:
        result.refused += 1
        return
    if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE):
        if not member.isdir():  # a link, a device, a FIFO, a sparse file, a pax header of an entry
            result.refused += 1
        return
    if not parts:  # a file at the top: no directory around it, not a repository file
        result.refused += 1
        return
    relative = "/".join(parts)
    if len(result.files) >= limits.files:
        raise CopyError(f"The archive holds more than {limits.files} files", "too_big")
    if member.size > limits.file_bytes:
        result.skipped[relative] = f"larger than {limits.file_bytes} bytes"
        return
    target = dest.joinpath(*parts)
    try:
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except OSError as error:
        if error.errno in (errno.ENOSPC, errno.EDQUOT):
            raise
        result.refused += 1
        return
    written = 0
    source = tar.extractfile(member)
    with os.fdopen(descriptor, "wb") as out:
        while source is not None:
            chunk = source.read(CHUNK)
            if not chunk:
                break
            written += len(chunk)
            result.size += len(chunk)
            if result.size > limits.extracted_bytes:
                raise CopyError(too_big, "too_big")
            out.write(chunk)
    result.files[relative] = written


class _OneTry(GuardedTransport):
    """The transport of the MCP connection without its tries again: a download that fails is not repeated for half a minute, the call
    is answered from GitHub and the next call asks again after a short while."""

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        return await self._send(request)


class Copies:
    """The copies of one node run, in a directory of their own under ``root``; :meth:`close` throws them away.

    ``token`` is the token of the node (the bearer of the one request to the API, never anything else); ``allow_private`` is the
    operator's switch for the addresses the transport may reach; ``base_url`` is the API (a test names its own server).
    """

    def __init__(
        self,
        root: Path,
        token: str | None,
        *,
        base_url: str = API_BASE,
        allow_private: bool = False,
        limits: CopyLimits | None = None,
        disk: Disk | None = None,
        disk_bytes: int | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._root = root
        self._token = token
        self._base = base_url.rstrip("/")
        self._allow_private = allow_private
        self.limits = limits or CopyLimits()
        self.disk = disk or (Disk(disk_bytes) if disk_bytes is not None else DISK)
        self._clock = clock
        self._run: Path | None = None
        self._copies: dict[tuple[str, str, str], RepositoryCopy] = {}
        self._failures: dict[tuple[str, str, str], tuple[CopyError, float]] = {}
        self._locks: dict[tuple[str, str, str], asyncio.Lock] = {}
        self._made = 0
        self._reserved = 0
        self._stops: set[threading.Event] = set()
        self._threads: set[threading.Thread] = set()
        self._closed = False

    # ── the copies ────────────────────────────────────────────────────────────────────────────────────────────────

    @property
    def copies(self) -> list[RepositoryCopy]:
        return list(self._copies.values())

    def peek(self, owner: str, repo: str, ref: str = "") -> RepositoryCopy | None:
        """The copy of this repository and ref when it exists already (nothing is fetched)."""
        return self._copies.get((owner.lower(), repo.lower(), ref))

    async def get(self, owner: str, repo: str, ref: str = "") -> RepositoryCopy:
        """The copy of ``owner/repo`` at ``ref`` ("" is the default branch): made once per run, then kept. Raises :class:`CopyError`
        (the same failure is raised again without a new request, except a network failure, tried again after a while)."""
        if self._closed:
            raise CopyError("The local copies of this run are closed", "closed")
        key = (owner.lower(), repo.lower(), ref)
        if (found := self._copies.get(key)) is not None:
            return found
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            if self._closed:
                raise CopyError("The local copies of this run are closed", "closed")
            if (found := self._copies.get(key)) is not None:
                return found
            if (failed := self._failures.get(key)) is not None and failed[1] > self._clock():
                raise failed[0]
            if len(self._copies) >= MAX_COPIES:
                raise CopyError(
                    f"A run keeps at most {MAX_COPIES} local copies; this one is read from GitHub",
                    "limit",
                )
            try:
                made = await self._make(owner, repo, ref)
            except CopyError as error:
                if error.kind not in ("limit", "closed", "stopped", "disk"):
                    pause = (
                        RETRY_AFTER_SECONDS if error.kind in ("network", "disk") else float("inf")
                    )
                    self._failures[key] = (error, self._clock() + pause)
                raise
            self._copies[key] = made
            return made

    async def _make(self, owner: str, repo: str, ref: str) -> RepositoryCopy:
        self._made += 1
        try:
            directory = self._run_directory() / f"c{self._made}"
            directory.mkdir(mode=0o700)
        except OSError as error:
            raise CopyError(
                f"The local copy could not be stored ({type(error).__name__})", "disk"
            ) from None
        stop = threading.Event()
        self._stops.add(stop)
        archive, tree = directory / "archive.tgz", directory / "tree"
        try:
            await self._download(owner, repo, ref, archive)
            extracted = await self._threaded(
                lambda: extract_archive(archive, tree, self.limits, stop), stop
            )
            archive.unlink(missing_ok=True)
            if not self.disk.reserve(extracted.size):
                raise CopyError(
                    f"The copies of all runs together would use more than {self.disk.limit} bytes",
                    "disk",
                )
            self._reserved += extracted.size
        except BaseException:
            stop.set()
            shutil.rmtree(directory, ignore_errors=True)
            raise
        finally:
            self._stops.discard(stop)
        return RepositoryCopy(
            owner,
            repo,
            ref,
            tree,
            extracted.files,
            extracted.skipped,
            extracted.refused,
            extracted.size,
        )

    def _run_directory(self) -> Path:
        if self._run is None:
            self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._run = self._root / f"{RUN_PREFIX}{secrets.token_hex(6)}"
            self._run.mkdir(mode=0o700)
        return self._run

    async def _threaded(self, work: Callable[[], T], stop: threading.Event) -> T:
        """``work`` in a thread of its own that :meth:`close` can wait for (a cancelled task cannot take a thread back)."""
        loop = asyncio.get_running_loop()
        future: asyncio.Future[T] = loop.create_future()

        def deliver(setter: Callable[[Any], None], value: Any) -> None:
            if not future.done():
                setter(value)

        def run() -> None:
            try:
                value = work()
            except BaseException as error:
                with contextlib.suppress(RuntimeError):  # the loop is closed already
                    loop.call_soon_threadsafe(deliver, future.set_exception, error)
            else:
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(deliver, future.set_result, value)

        thread = threading.Thread(target=run, name="github-copy", daemon=True)
        self._threads.add(thread)
        thread.start()
        try:
            return await future
        except BaseException:
            stop.set()
            thread.join(10)
            raise
        finally:
            if not thread.is_alive():
                self._threads.discard(thread)

    # ── the download ──────────────────────────────────────────────────────────────────────────────────────────────

    async def _download(self, owner: str, repo: str, ref: str, target: Path) -> None:
        url = f"{self._base}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/tarball"
        if ref:
            url += "/" + quote(ref, safe="/")
        cap = self.limits.download_bytes
        transport = _OneTry(self._allow_private, limit=cap + CHUNK)
        try:
            async with (
                asyncio.timeout(self.limits.seconds),
                httpx2.AsyncClient(
                    transport=transport,
                    timeout=httpx2.Timeout(self.limits.seconds),
                    trust_env=False,
                    follow_redirects=False,
                ) as client,
            ):
                await self._fetch(client, url, owner, repo, ref, target)
        except TimeoutError:
            raise CopyError(
                f"The download did not finish within {self.limits.seconds:g} s", "network"
            ) from None
        except CopyError:
            raise
        except (httpx2.HTTPError, AddressRefusedError, OSError) as error:
            raise CopyError(
                f"The download failed ({type(error).__name__}: {str(error)[:120]})", "network"
            ) from None

    async def _fetch(
        self,
        client: httpx2.AsyncClient,
        first: str,
        owner: str,
        repo: str,
        ref: str,
        target: Path,
    ) -> None:
        base = urlsplit(self._base)
        origin = (base.scheme, base.netloc)
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "openartifact",
        }
        url = first
        for hop in range(MAX_REDIRECTS + 1):
            parts = urlsplit(url)
            sent = dict(headers)
            if self._token and (parts.scheme, parts.netloc) == origin:
                sent["Authorization"] = f"Bearer {self._token}"  # to GitHub's API only
            async with client.stream("GET", url, headers=sent) as response:
                status = response.status_code
                if status in (301, 302, 303, 307, 308):
                    if hop >= MAX_REDIRECTS:
                        raise CopyError("The download followed too many redirects", "network")
                    where = urljoin(url, response.headers.get("Location", ""))
                    scheme = urlsplit(where).scheme
                    if scheme not in ("https", base.scheme):
                        raise CopyError(
                            f"The download was redirected to an address that is not followed ({scheme or 'no scheme'})",
                            "network",
                        )
                    url = where
                    continue
                if status == 200:
                    await self._save(response, target)
                    return
                raise self._refusal(status, response.headers, owner, repo, ref)
        raise CopyError("The download followed too many redirects", "network")

    async def _save(self, response: httpx2.Response, target: Path) -> None:
        cap = self.limits.download_bytes
        read = 0
        try:
            with target.open("wb") as out:
                async for chunk in response.aiter_raw():
                    read += len(chunk)
                    if read > cap:
                        raise CopyError(f"The archive is larger than {cap} bytes", "too_big")
                    out.write(chunk)
        except httpx2.HTTPError as error:
            if type(error).__name__ == "ResponseTooLargeError":
                raise CopyError(f"The archive is larger than {cap} bytes", "too_big") from None
            raise

    @staticmethod
    def _refusal(
        status: int, headers: httpx2.Headers, owner: str, repo: str, ref: str
    ) -> CopyError:
        if status == 404:
            what = f"{owner}/{repo}" + (f" at {ref}" if ref else "")
            return CopyError(
                f"The repository {what} was not found, or the token cannot see it", "not_found"
            )
        if status == 401:
            return CopyError("GitHub did not accept the token of the node (HTTP 401)", "refused")
        if status == 403:
            limited = headers.get("x-ratelimit-remaining") == "0"
            return CopyError(
                "GitHub refused the download: its rate limit is used up (HTTP 403)"
                if limited
                else "GitHub refused the download (HTTP 403): the token may lack the right to read the repository",
                "refused",
            )
        return CopyError(f"GitHub answered the download with HTTP {status}", "network")

    # ── what the step says, and the end ───────────────────────────────────────────────────────────────────────────

    def notes(self, label: str) -> list[str]:
        """One line per copy of the run for the step of the node, and one per repository that could not be copied."""
        lines = []
        for copy in self._copies.values():
            line = (
                f"Tool {label}: read from a local copy of {copy.label} ({copy.ref_text}, "
                f"{len(copy.files)} files), {copy.served} call(s) answered locally"
            )
            if copy.skipped:
                line += f"; {len(copy.skipped)} file(s) too large for the copy are read from GitHub"
            lines.append(line)
        for (owner, repo, ref), (error, _) in self._failures.items():
            where = f"{owner}/{repo}" + (f" at {ref}" if ref else "")
            lines.append(f"Tool {label}: no local copy of {where} ({error}); read from GitHub")
        return lines

    def close(self) -> None:
        """Throw every copy away (also from a stop or a failure of the run). It does not wait for the network, and it is safe to call
        again."""
        self._closed = True
        for stop in list(self._stops):
            stop.set()
        for thread in list(self._threads):
            thread.join(10)
        self._threads.clear()
        if self._run is not None:
            shutil.rmtree(self._run, ignore_errors=True)
            self._run = None
        self.disk.release(self._reserved)
        self._reserved = 0
        self._copies.clear()


def sweep(root: Path) -> int:
    """Remove every directory of a node run that a crash left below ``root`` (the start of the application: no run holds a copy
    then). A link is removed, never followed. Returns how many run directories were removed."""
    if not root.is_dir():
        return 0
    removed = 0
    for entry in list(root.iterdir()):
        try:
            if entry.is_symlink() or not entry.is_dir():
                entry.unlink()
            else:
                shutil.rmtree(entry)
                removed += 1
        except OSError:
            logger.warning("The leftover %s of a local copy could not be removed", entry.name)
    return removed
