"""The Workbench of a card (card #241, ADR-123): the text files a user chose to keep with a Workbench node.

A file an execution makes lives in ``run_files`` (ADR-119) until the execution ends. What the user wants to keep, the Workbench node writes here
(``workbench_files``): one file per path and card, owned by the execution that wrote it (the row goes when that execution is deleted, and with the
card, ``ON DELETE CASCADE``). Nothing is kept by itself: only the node's operation Add writes, Remove deletes a file, List and Read only look.

The rules are the owner's: **text only** (UTF-8, no NUL), a path of plain names (``runtime/file_paths.py``, the rules of every file path), and three
limits an execution may reach (files, bytes of one file, bytes of all its files; frozen with the execution, ``RunLimits.workbench_*``). A name that is
taken is never overwritten unless the node says so: the file gets ``name-1.ext``, ``name-2.ext`` and so on, so the run goes on and nothing is lost; a
file that is not text, too large or on a path that is not allowed fails the node with a reason that names the rule. The content is compressed with
zlib (the carrier of ADR-119 does the same), never run, never encrypted, never read as anything but text.

:class:`Workbench` opens a session for each call and commits it: the nodes call it from the engine, the explorer of the card (``api/workbench.py``)
reads through the module functions.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.engine.error_kinds import ErrorKind
from openartifact.engine.limits import WorkbenchLimits
from openartifact.engine.run_files import FileStoreError, pack, unpack
from openartifact.models import Execution, WorkbenchFile
from openartifact.runtime import file_paths

#: How many names a refusal lists to say what the Workbench holds.
SHOWN_NAMES = 5
#: How often a name that was taken in the meantime (a second node wrote it at the same moment) is looked for again.
NAME_TRIES = 5
#: The longest ``format`` (the ending of the name) that is kept.
FORMAT_MAX = 32
#: The most ``-N`` a name is given before the node fails (a Workbench of so many equal names is a mistake).
SUFFIX_MAX = 1000


class WorkbenchError(Exception):
    """The Workbench cannot do what the node asked: the message is the node's reason, ``kind`` its error kind (ADR-112)."""

    def __init__(self, message: str, kind: ErrorKind = "invalid_input") -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind


def _shown(count: int) -> str:
    return f"{count / (1024 * 1024):.1f} MiB" if count >= 1024 * 1024 else f"{count} bytes"


def key_of(path: str) -> str:
    """What two paths are compared by: case does not tell paths apart (``A.md`` and ``a.md`` cannot lie side by side in an archive)."""
    return path.casefold()


def format_of(path: str) -> str:
    """The type of a file as the list shows it: the ending of its name in lower case (``md``, ``json``), empty for a name without one."""
    name = path.rsplit("/", 1)[-1]
    stem, dot, ending = name.rpartition(".")
    if not dot or not stem:  # no ending, or a name such as ``.env`` that is all ending
        return ""
    return ending.lower()[:FORMAT_MAX]


def numbered(path: str, number: int) -> str:
    """``path`` with ``-number`` before its ending: ``reports/a.md`` becomes ``reports/a-1.md``; a name without an ending gets it at the end."""
    folder, slash, name = path.rpartition("/")
    stem, dot, ending = name.rpartition(".")
    if not dot or not stem:
        return f"{folder}{slash}{name}-{number}"
    return f"{folder}{slash}{stem}-{number}.{ending}"


def free_path(path: str, taken: Collection[str]) -> str:
    """``path`` when its key is not in ``taken`` (the keys of the files there are), else the first of ``path-1``, ``path-2`` ... that is free."""
    if key_of(path) not in taken:
        return path
    for number in range(1, SUFFIX_MAX + 1):
        candidate = numbered(path, number)
        if key_of(candidate) not in taken:
            return candidate
    raise WorkbenchError(
        f"The name '{path[:80]}' is taken and so are its {SUFFIX_MAX} numbered forms: use another name",
        "limit_reached",
    )


def check_name(name: object) -> str:
    """The path of a file as the user wrote it, checked by the rules of every file path; :class:`WorkbenchError` says which rule it breaks."""
    text = name.strip() if isinstance(name, str) else name
    try:
        return file_paths.check_path(text)
    except file_paths.FilePathError as error:
        raise WorkbenchError(f"The file name is not allowed: {error}") from None


def check_text(path: str, text: object, limits: WorkbenchLimits) -> bytes:
    """The bytes of a file's text, or :class:`WorkbenchError`: it must be text (a string without NUL that is valid UTF-8) of at most the file limit."""
    if not isinstance(text, str):
        raise WorkbenchError(
            f"The content of '{path}' is not text: the Workbench keeps text files only"
        )
    if "\x00" in text:
        raise WorkbenchError(
            f"The content of '{path}' holds a NUL character: it is not text, and the Workbench keeps text files only"
        )
    try:
        raw = text.encode("utf-8")
    except UnicodeEncodeError:
        raise WorkbenchError(f"The content of '{path}' is not valid Unicode text") from None
    if len(raw) > limits.max_file_bytes:
        raise WorkbenchError(
            f"'{path}' is {_shown(len(raw))}; one file may be at most {_shown(limits.max_file_bytes)} "
            "(Settings > Personal > Execution)",
            "limit_reached",
        )
    return raw


@dataclass(frozen=True)
class Saved:
    """What Add did: the path it was kept under, the path asked for, its size, and whether it renamed (the name was taken) or replaced a file."""

    path: str
    requested: str
    size: int
    renamed: bool
    replaced: bool


@dataclass(frozen=True)
class Listed:
    """One file of the Workbench as the node's List gives it: metadata, never the content."""

    path: str
    size: int
    format: str
    written: str
    modified: str

    def to_data(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "size": self.size,
            "format": self.format,
            "written": self.written,
            "modified": self.modified,
        }


def _stamp(moment: datetime) -> str:
    """A moment the way a list says it: ISO 8601 in UTC with a ``Z`` (the text sorts like the time does)."""
    aware = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
    return aware.isoformat(timespec="seconds").replace("+00:00", "Z")


def _conflict(path: str, keys: Collection[str]) -> str | None:
    """The path of a file that cannot lie beside ``path`` because one of them is a folder of the other (``a`` and ``a/b``), or ``None``."""
    key = key_of(path)
    for other in keys:
        if other.startswith(key + "/") or key.startswith(other + "/"):
            return other
    return None


class Workbench:
    """The operations of the Workbench node on the files of one card; every call is one transaction."""

    def __init__(self, session_factory: Callable[[], AsyncSession]) -> None:
        self._session = session_factory

    async def add(
        self,
        *,
        task_id: str,
        execution_id: str,
        node_id: str,
        node_name: str,
        path: str,
        text: object,
        overwrite: bool,
        limits: WorkbenchLimits,
    ) -> Saved:
        """Keep ``text`` as ``path`` in the Workbench of the card. A taken name gets ``-1``, ``-2`` ... unless ``overwrite`` (then the file is
        replaced: it keeps its time of writing and gets a new time of change and the new writer)."""
        path = check_name(path)
        raw = check_text(path, text, limits)
        for _ in range(NAME_TRIES):
            try:
                async with self._session() as session:
                    saved = await _add(
                        session,
                        task_id,
                        execution_id,
                        node_id,
                        node_name,
                        path,
                        raw,
                        overwrite,
                        limits,
                    )
                    await session.commit()
                    return saved
            except IntegrityError:
                continue  # the name was taken by another node a moment ago (or the card went): look again
        raise WorkbenchError(
            "The file could not be kept: its name keeps being taken, or the card is gone",
            "unavailable",
        )

    async def remove(self, task_id: str, path: str) -> str:
        """Delete the file ``path`` of the card (case does not matter); returns the path it had. :class:`WorkbenchError` (``not_found``) when none."""
        path = check_name(path)
        async with self._session() as session:
            row = await _find(session, task_id, path)
            stored = row.path
            await session.delete(row)
            await session.commit()
        return stored

    async def listing(self, task_id: str) -> list[Listed]:
        """The files of the card with their metadata, by path; no content is read."""
        async with self._session() as session:
            rows = (
                await session.execute(
                    select(
                        WorkbenchFile.path,
                        WorkbenchFile.size,
                        WorkbenchFile.format,
                        WorkbenchFile.created_at,
                        WorkbenchFile.modified_at,
                    )
                    .where(WorkbenchFile.task_id == task_id)
                    .order_by(WorkbenchFile.path)
                )
            ).all()
        return [
            Listed(r.path, r.size, r.format, _stamp(r.created_at), _stamp(r.modified_at))
            for r in rows
        ]

    async def read(self, task_id: str, path: str) -> tuple[str, str]:
        """``(the path it has, its text)`` of the file ``path`` of the card; :class:`WorkbenchError` (``not_found``) when none, or when it is damaged."""
        path = check_name(path)
        async with self._session() as session:
            row = await _find(session, task_id, path)
            try:
                return row.path, unpack(row.content, row.size, row.sha256)
            except FileStoreError as error:
                raise WorkbenchError(str(error), "unavailable") from None


async def _find(session: AsyncSession, task_id: str, path: str) -> WorkbenchFile:
    row = await session.scalar(
        select(WorkbenchFile).where(
            WorkbenchFile.task_id == task_id, WorkbenchFile.path_key == key_of(path)
        )
    )
    if row is not None:
        return row
    names = (
        await session.scalars(
            select(WorkbenchFile.path)
            .where(WorkbenchFile.task_id == task_id)
            .order_by(WorkbenchFile.path)
            .limit(SHOWN_NAMES + 1)
        )
    ).all()
    if not names:
        raise WorkbenchError(
            f"There is no file '{path}': the Workbench of this card is empty", "not_found"
        )
    shown = ", ".join(names[:SHOWN_NAMES]) + (", ..." if len(names) > SHOWN_NAMES else "")
    raise WorkbenchError(
        f"There is no file '{path}' in the Workbench (it has: {shown})", "not_found"
    )


async def _add(
    session: AsyncSession,
    task_id: str,
    execution_id: str,
    node_id: str,
    node_name: str,
    path: str,
    raw: bytes,
    overwrite: bool,
    limits: WorkbenchLimits,
) -> Saved:
    rows = (
        await session.execute(
            select(
                WorkbenchFile.id,
                WorkbenchFile.path_key,
                WorkbenchFile.execution_id,
                WorkbenchFile.size,
            ).where(WorkbenchFile.task_id == task_id)
        )
    ).all()
    keys = {r.path_key for r in rows}
    clash = _conflict(path, keys - {key_of(path)})
    if clash is not None:
        raise WorkbenchError(
            f"The path '{path}' cannot be used: it is both a file and a folder of '{clash}' in this Workbench"
        )
    existing = next((r for r in rows if r.path_key == key_of(path)), None)
    replaced = existing is not None and overwrite
    target = path if replaced or existing is None else free_path(path, keys)
    if target != path and (clash := _conflict(target, keys)) is not None:
        raise WorkbenchError(
            f"The path '{target}' cannot be used: it is both a file and a folder of '{clash}' in this Workbench"
        )
    mine = [
        r
        for r in rows
        if r.execution_id == execution_id and not (replaced and existing and r.id == existing.id)
    ]
    if len(mine) + 1 > limits.max_files:
        raise WorkbenchError(
            f"This execution would keep {len(mine) + 1} files in the Workbench; the limit is {limits.max_files} "
            "(Settings > Personal > Execution). Remove a file or raise the limit",
            "limit_reached",
        )
    kept = sum(r.size for r in mine)
    if kept + len(raw) > limits.max_total_bytes:
        raise WorkbenchError(
            f"The files of this execution would be {_shown(kept + len(raw))}, more than the {_shown(limits.max_total_bytes)} "
            f"an execution may keep ({_shown(kept)} are kept already; Settings > Personal > Execution)",
            "limit_reached",
        )
    now = datetime.now(UTC)
    ending = format_of(target)
    digest = hashlib.sha256(raw).hexdigest()
    content = pack(raw.decode("utf-8"))
    if replaced and existing is not None:
        row = await session.get(WorkbenchFile, existing.id)
        assert row is not None
        row.path, row.format = target, ending
        row.execution_id, row.node_id, row.node_name = execution_id, node_id, node_name[:255]
        row.size, row.sha256, row.content, row.modified_at = len(raw), digest, content, now
    else:
        if await session.get(Execution, execution_id) is None:
            raise WorkbenchError("The file could not be kept: the execution is gone", "not_found")
        session.add(
            WorkbenchFile(
                id=str(uuid.uuid4()),
                task_id=task_id,
                execution_id=execution_id,
                node_id=node_id,
                node_name=node_name[:255],
                path=target,
                path_key=key_of(target),
                format=ending,
                size=len(raw),
                sha256=digest,
                content=content,
                created_at=now,
                modified_at=now,
            )
        )
    await session.flush()
    return Saved(target, path, len(raw), target != path, replaced)


# ── what the card's view reads ───────────────────────────────────────


async def explorer(session: AsyncSession, task_id: str) -> dict[str, Any]:
    """The files of a card grouped by the execution that wrote them, newest execution first, for the view at the card: metadata only."""
    rows = (
        await session.execute(
            select(
                WorkbenchFile.id,
                WorkbenchFile.execution_id,
                WorkbenchFile.node_name,
                WorkbenchFile.path,
                WorkbenchFile.format,
                WorkbenchFile.size,
                WorkbenchFile.created_at,
                WorkbenchFile.modified_at,
                Execution.number,
                Execution.status,
                Execution.started_at,
            )
            .join(Execution, Execution.id == WorkbenchFile.execution_id)
            .where(WorkbenchFile.task_id == task_id)
            .order_by(Execution.number.desc(), WorkbenchFile.path)
        )
    ).all()
    groups: dict[str, dict[str, Any]] = {}
    for r in rows:
        group = groups.setdefault(
            r.execution_id,
            {
                "execution_id": r.execution_id,
                "number": r.number,
                "status": r.status,
                "started_at": _stamp(r.started_at),
                "files": [],
            },
        )
        group["files"].append(
            {
                "id": r.id,
                "path": r.path,
                "format": r.format,
                "size": r.size,
                "node": r.node_name,
                "written": _stamp(r.created_at),
                "modified": _stamp(r.modified_at),
            }
        )
    total = await session.scalar(
        select(func.coalesce(func.sum(WorkbenchFile.size), 0)).where(
            WorkbenchFile.task_id == task_id
        )
    )
    return {"executions": list(groups.values()), "files": len(rows), "bytes": int(total or 0)}


async def file_of(
    session: AsyncSession, task_id: str, file_id: str
) -> tuple[WorkbenchFile, str] | None:
    """A file of the card and its text, or ``None`` when the card has no such file; :class:`WorkbenchError` when it is damaged."""
    row = await session.get(WorkbenchFile, file_id)
    if row is None or row.task_id != task_id:
        return None
    try:
        return row, unpack(row.content, row.size, row.sha256)
    except FileStoreError as error:
        raise WorkbenchError(str(error), "unavailable") from None
