"""The Workbench of a card (card #241, ADR-123): the text files a user chose to keep with a Workbench node.

A file an execution makes lives in ``run_files`` (ADR-119) until the execution ends. What the user wants to keep, the Workbench node writes here
(``workbench_files``): one file per path and card, owned by the execution that wrote it (the row goes when that execution is deleted, and with the
card, ``ON DELETE CASCADE``). Nothing is kept by itself: only the node's operation Add writes, Remove deletes a file, List and Read only look.

The user can also upload a text file in the browser (card #368): it belongs to the card, not to an execution (``source`` ``upload``, empty ``execution_id``; no
row is made in ``executions``), so deleting executions never touches it, and only the card's deletion, the days after archiving and the user remove it.
A taken name is never taken over for an upload: it is refused (``name_taken``) and the window asks for another name. A node cannot replace or remove an
upload; it reads and lists it like any file.

The user can persist a file a node wrote (card #631, ADR-179): it is detached from its execution (``source`` ``persisted``, empty ``execution_id``;
``origin_number`` and ``persisted_at`` keep where it came from) and belongs to the card like an upload, by the same rules: deleting executions never
touches it, a node reads it but cannot replace or remove it, only the user deletes it. Uploads and persisted files together are the user's files of
the card and share the limits of the Workbench. A name is still once per card over all three: a later run that writes a taken name gets ``-1``.

The rules are the owner's: **text only** (UTF-8, no NUL), a path of plain names (``runtime/file_paths.py``, the rules of every file path), and three
limits an execution may reach (files, bytes of one file, bytes of all its files; frozen with the execution, ``RunLimits.workbench_*``). A name that is
taken is never overwritten unless the node says so: the file gets ``name-1.ext``, ``name-2.ext`` and so on, so the run goes on and nothing is lost; a
file that is not text, too large or on a path that is not allowed fails the node with a reason that names the rule. The content is compressed with
zlib (the carrier of ADR-119 does the same), never run, never encrypted, never read as anything but text.

:class:`Workbench` opens a session for each call and commits it: the nodes call it from the engine, the explorer of the card (``api/workbench.py``)
reads through the module functions.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.engine.error_kinds import ErrorKind
from openartifact.engine.limits import WorkbenchLimits
from openartifact.engine.run_files import FileStoreError, pack, unpack
from openartifact.models import Execution, Task, WorkbenchFile
from openartifact.models.enums import UNFINISHED
from openartifact.runtime import file_paths

#: How many names a refusal lists to say what the Workbench holds.
SHOWN_NAMES = 5
#: How often a name that was taken in the meantime (a second node wrote it at the same moment) is looked for again.
NAME_TRIES = 5
#: The longest ``format`` (the ending of the name) that is kept.
FORMAT_MAX = 32
#: ``WorkbenchFile.source`` of a file the user uploaded; a file a node wrote has ``node``.
UPLOAD = "upload"
NODE = "node"
#: ``WorkbenchFile.source`` of a file a node wrote that the user detached from its execution (card #631).
PERSISTED = "persisted"
#: The sources of the user's files of a card: no execution owns them, a node cannot change them, they share the limits of the Workbench.
OWN = (UPLOAD, PERSISTED)
_UPLOADED = "'{path}' was uploaded by the user and cannot be {what} by a node: choose another name, or let the user remove it in the Workbench window"
_PERSISTED = "'{path}' was persisted by the user and cannot be {what} by a node: choose another name, or let the user delete it in the Workbench window"
#: The most ``-N`` a name is given before the node fails (a Workbench of so many equal names is a mistake).
SUFFIX_MAX = 1000


class WorkbenchError(Exception):
    """The Workbench cannot do what the node asked: the message is the node's reason, ``kind`` its error kind (ADR-112). ``code`` is the stable word
    of an upload's refusal (``binary_file``, ``name_taken``, ...) for the route to answer with; ``suggestion`` is a free name for ``name_taken``."""

    def __init__(
        self,
        message: str,
        kind: ErrorKind = "invalid_input",
        code: str | None = None,
        suggestion: str | None = None,
    ) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind
        self.code = code
        self.suggestion = suggestion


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
        raise WorkbenchError(f"The file name is not allowed: {error}", code="bad_name") from None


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


#: What the first bytes of a file say it is, though the name may say text: a PDF and the usual images (``check_upload`` refuses them with the hint).
_IMAGE_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "PNG"),
    (b"\xff\xd8\xff", "JPEG"),
    (b"GIF87a", "GIF"),
    (b"GIF89a", "GIF"),
    (b"II*\x00", "TIFF"),
    (b"MM\x00*", "TIFF"),
)
#: What every refusal of a binary file ends with.
BINARY_HINT = "binary file; only text files are accepted"
#: The text of a ``<diagram>`` of a draw.io file; the closing ``/>`` of an empty one is not the end of an opening tag.
_DIAGRAM = re.compile(r"<diagram\b[^>]*?(?<!/)>(.*?)</diagram>", re.DOTALL)
#: The uploaded bytes of a file as base64 are a third longer: the most characters of the base64 text of the largest file the settings allow (10 MiB).
UPLOAD_MAX_BASE64 = 14 * 1024 * 1024


def _binary_kind(data: bytes) -> str | None:
    """What the leading bytes say the file is (``a PDF``, ``an image (PNG)``), or ``None`` when they say nothing."""
    if data.startswith(b"%PDF-"):
        return "a PDF"
    for magic, name in _IMAGE_MAGIC:
        if data.startswith(magic):
            return f"an image ({name})"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "an image (WebP)"
    return None


def compressed_drawio(text: str) -> bool:
    """Whether ``text`` is a draw.io file whose diagram is stored compressed (Base64 of a deflated text inside ``<diagram>``): a model cannot read it."""
    if "<mxfile" not in text:
        return False
    return any(
        inner.strip() and not inner.lstrip().startswith("<") for inner in _DIAGRAM.findall(text)
    )


def check_upload(name: object, data: bytes, limits: WorkbenchLimits) -> tuple[str, bytes]:
    """``(the path, the bytes)`` of a file the user uploads, or :class:`WorkbenchError` with a ``code``: the name by the rules of every file path, the size
    by the limit of one file, and the content by what it is, not by the ending of its name: valid UTF-8 without NUL, no PDF and no image, and a draw.io
    file only when its diagram is not compressed."""
    path = check_name(name)
    if len(data) > limits.max_file_bytes:
        raise WorkbenchError(
            f"'{path}' is {_shown(len(data))}; one file may be at most {_shown(limits.max_file_bytes)} "
            "(Settings > Personal > Execution)",
            "limit_reached",
            "too_large",
        )
    kind = _binary_kind(data)
    if kind is not None:
        raise WorkbenchError(
            f"'{path}' is {kind}: {BINARY_HINT}. A model cannot read it here; put its text into a .txt or .md file and upload that",
            code="binary_file",
        )
    try:
        if b"\x00" in data:
            raise ValueError("NUL")
        text = data.decode("utf-8")
    except ValueError:
        raise WorkbenchError(
            f"'{path}' is not a text file (it is not valid UTF-8, or it holds a NUL character): {BINARY_HINT}",
            code="binary_file",
        ) from None
    if compressed_drawio(text):
        raise WorkbenchError(
            f"'{path}' is a draw.io file with a compressed diagram, which a model cannot read. "
            "Save the diagram uncompressed (File > Properties > Compressed off) and upload it again",
            code="drawio_compressed",
        )
    return path, data


def decode_content(content: str) -> bytes:
    """The bytes of the base64 text the browser sent; :class:`WorkbenchError` (``invalid_content``) when it is not base64."""
    try:
        return base64.b64decode(content, validate=True)
    except (binascii.Error, ValueError):
        raise WorkbenchError(
            "The content is not valid base64 text", code="invalid_content"
        ) from None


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
            if row.source in OWN:
                raise WorkbenchError(_refused_to_node(row.source, row.path, "removed"))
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

    async def upload(
        self, *, task_id: str, name: object, data: bytes, limits: WorkbenchLimits
    ) -> dict[str, Any]:
        """Keep a file the user uploaded in the browser (card #368): checked by :func:`check_upload`, owned by the card, never replacing a file. A name that is
        taken (case does not matter) is :class:`WorkbenchError` ``name_taken`` with a free name as ``suggestion``; the user's files of a card (uploads and
        persisted files together) are limited to the files and bytes of one execution (the same limits). Returns the file as the view lists it."""
        path, raw = check_upload(name, data, limits)
        try:
            async with self._session() as session:
                made = await _upload(session, task_id, path, raw, limits)
                await session.commit()
                return made
        except IntegrityError:  # the name was taken a moment ago, or the card went
            async with self._session() as session:
                if await session.get(Task, task_id) is None:
                    raise WorkbenchError("The artifact is gone", "not_found") from None
                keys = set(
                    await session.scalars(
                        select(WorkbenchFile.path_key).where(WorkbenchFile.task_id == task_id)
                    )
                )
            raise _taken(path, keys) from None

    async def remove_upload(self, task_id: str, file_id: str) -> tuple[str, str]:
        """Delete the user's file ``file_id`` of the card, uploaded or persisted (card #631); returns its path and its source. ``not_found`` for none
        of this card, ``not_an_upload`` for a file of an execution (a node wrote it and it is not persisted)."""
        async with self._session() as session:
            row = await session.get(WorkbenchFile, file_id)
            if row is None or row.task_id != task_id:
                raise WorkbenchError("File not found", "not_found")
            if row.source not in OWN:
                raise WorkbenchError(
                    f"'{row.path}' was written by a Workbench node: only a file you uploaded or persisted can be removed here",
                    code="not_an_upload",
                )
            stored, source = row.path, row.source
            await session.delete(row)
            await session.commit()
        return stored, source

    async def persist(self, task_id: str, file_id: str, limits: WorkbenchLimits) -> dict[str, Any]:
        """Detach the file ``file_id`` a node wrote from its execution (card #631): it becomes the user's, like an upload, and stays when the execution
        is deleted. Refused (:class:`WorkbenchError` with a ``code``) for a file of another card (``not_found``), an upload (``not_a_run_file``), a
        file that is persisted already (``already_persisted``), a file of an execution that has not ended (``execution_running``) and when the user's
        files of the card would pass a limit of the Workbench (``limit_reached``, by how much). Returns the file as the view lists it."""
        async with self._session() as session:
            row = await session.get(WorkbenchFile, file_id)
            if row is None or row.task_id != task_id:
                raise WorkbenchError("File not found", "not_found")
            if row.source == UPLOAD:
                raise WorkbenchError(
                    f"'{row.path}' was uploaded by you: it belongs to the card already",
                    code="not_a_run_file",
                )
            if row.source == PERSISTED:
                raise WorkbenchError(f"'{row.path}' is persisted already", code="already_persisted")
            made = await _persist(session, task_id, str(row.execution_id), [row], limits)
            await session.commit()
            return made[0]

    async def persist_execution(
        self, task_id: str, execution_id: str, limits: WorkbenchLimits
    ) -> list[dict[str, Any]]:
        """Persist every file the execution ``execution_id`` of the card wrote, all or none (card #631), by the rules of :meth:`persist`; an
        execution of another card is ``not_found``, one without files ``no_files``. Returns the files as the view lists them."""
        async with self._session() as session:
            execution = await session.get(Execution, execution_id)
            if execution is None or execution.task_id != task_id:
                raise WorkbenchError("Execution not found", "not_found")
            rows = list(
                await session.scalars(
                    select(WorkbenchFile)
                    .where(
                        WorkbenchFile.task_id == task_id,
                        WorkbenchFile.execution_id == execution_id,
                        WorkbenchFile.source == NODE,
                    )
                    .order_by(WorkbenchFile.path)
                )
            )
            if not rows:
                raise WorkbenchError(
                    f"Execution #{execution.number} has no files in the Workbench to persist",
                    code="no_files",
                )
            made = await _persist(session, task_id, execution_id, rows, limits)
            await session.commit()
            return made


def _refused_to_node(source: str, path: str, what: str) -> str:
    """Why a node may not replace or remove the user's file ``path``: it was uploaded, or persisted."""
    return (_PERSISTED if source == PERSISTED else _UPLOADED).format(path=path, what=what)


def _check_own(rows: list[tuple[str, int]], sizes: list[int], limits: WorkbenchLimits) -> None:
    """Refuse (``limit_reached``) when the user's files of a card, ``rows`` (``(source, size)`` of every file of the card, the user's are counted)
    and the new ones of ``sizes`` together would pass the number of files or the bytes together of the Workbench limits, and say by how much."""
    mine = [size for source, size in rows if source in OWN]
    count = len(mine) + len(sizes)
    if count > limits.max_files:
        raise WorkbenchError(
            f"This card would keep {count} files you uploaded or persisted in the Workbench; the limit is {limits.max_files}, "
            f"{count - limits.max_files} too many (Settings > Personal > Execution). Delete a file or raise the limit",
            "limit_reached",
            "limit_reached",
        )
    kept = sum(mine)
    total = kept + sum(sizes)
    if total > limits.max_total_bytes:
        raise WorkbenchError(
            f"The files you uploaded or persisted in this card would be {_shown(total)}, {_shown(total - limits.max_total_bytes)} more than "
            f"the {_shown(limits.max_total_bytes)} they may be together ({_shown(kept)} are kept already; Settings > Personal > Execution)",
            "limit_reached",
            "limit_reached",
        )


async def _persist(
    session: AsyncSession,
    task_id: str,
    execution_id: str,
    rows: list[WorkbenchFile],
    limits: WorkbenchLimits,
) -> list[dict[str, Any]]:
    """Detach ``rows`` (files a node wrote, all of the execution ``execution_id``) from it, in the caller's transaction, after the checks of
    :meth:`Workbench.persist`; the caller commits."""
    execution = await session.get(Execution, execution_id)
    number = execution.number if execution is not None else None
    if execution is not None and execution.status in UNFINISHED:
        raise WorkbenchError(
            f"Execution #{number} has not ended: persist its files when it is over (a node of it may still change them)",
            code="execution_running",
        )
    for row in rows:
        if row.size > limits.max_file_bytes:
            raise WorkbenchError(
                f"'{row.path}' is {_shown(row.size)}, {_shown(row.size - limits.max_file_bytes)} more than the "
                f"{_shown(limits.max_file_bytes)} one file may be (Settings > Personal > Execution)",
                "limit_reached",
                "limit_reached",
            )
    every = (
        await session.execute(
            select(WorkbenchFile.source, WorkbenchFile.size).where(WorkbenchFile.task_id == task_id)
        )
    ).all()
    _check_own([(r.source, r.size) for r in every], [row.size for row in rows], limits)
    now = datetime.now(UTC)
    for row in rows:
        # only while it is still the execution's file: a node of another run may have replaced it a moment ago (Overwrite moves it to that run)
        done = await session.execute(
            update(WorkbenchFile)
            .where(
                WorkbenchFile.id == row.id,
                WorkbenchFile.source == NODE,
                WorkbenchFile.execution_id == execution_id,
            )
            .values(source=PERSISTED, execution_id=None, origin_number=number, persisted_at=now)
            .execution_options(synchronize_session=False)
        )
        if getattr(done, "rowcount", 0) != 1:
            raise WorkbenchError(
                f"'{row.path}' was changed by a run a moment ago: nothing was persisted, try again",
                "unavailable",
                "changed",
            )
    return [
        {
            **_file_data(
                row.id,
                row.path,
                row.format,
                row.size,
                row.node_name,
                row.created_at,
                row.modified_at,
            ),
            "execution_number": number,
            "persisted": _stamp(now),
        }
        for row in rows
    ]


def _persisted_data(row: Any) -> dict[str, Any]:
    """A persisted file as the view lists it: the fields of every file, the number of the execution it came from and when it was persisted."""
    return {
        **_file_data(
            row.id, row.path, row.format, row.size, row.node_name, row.created_at, row.modified_at
        ),
        "execution_number": row.origin_number,
        "persisted": _stamp(row.persisted_at or row.modified_at),
    }


def _taken(path: str, keys: set[str]) -> WorkbenchError:
    """The refusal of an upload whose name is taken: the reason, the code ``name_taken`` and a free name to offer (none when the clash is a folder)."""
    clash = _conflict(path, keys - {key_of(path)})
    if clash is not None:
        return WorkbenchError(
            f"The name '{path}' cannot be used: it is both a file and a folder of '{clash}' in this Workbench. Choose another name",
            "invalid_input",
            "name_taken",
        )
    try:
        suggestion: str | None = free_path(path, keys)
    except WorkbenchError:
        suggestion = None
    return WorkbenchError(
        f"A file named '{path}' is in the Workbench already (case does not matter). Choose another name; nothing was replaced",
        "invalid_input",
        "name_taken",
        suggestion,
    )


async def _upload(
    session: AsyncSession, task_id: str, path: str, raw: bytes, limits: WorkbenchLimits
) -> dict[str, Any]:
    if await session.get(Task, task_id) is None:
        raise WorkbenchError("The artifact is gone", "not_found")
    rows = (
        await session.execute(
            select(WorkbenchFile.path_key, WorkbenchFile.source, WorkbenchFile.size).where(
                WorkbenchFile.task_id == task_id
            )
        )
    ).all()
    keys = {r.path_key for r in rows}
    if key_of(path) in keys or _conflict(path, keys) is not None:
        raise _taken(path, keys)
    _check_own([(r.source, r.size) for r in rows], [len(raw)], limits)
    now = datetime.now(UTC)
    row = WorkbenchFile(
        id=str(uuid.uuid4()),
        task_id=task_id,
        execution_id=None,
        source=UPLOAD,
        node_id="",
        node_name="",
        path=path,
        path_key=key_of(path),
        format=format_of(path),
        size=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
        content=pack(raw.decode("utf-8")),
        created_at=now,
        modified_at=now,
    )
    session.add(row)
    await session.flush()
    return _file_data(row.id, row.path, row.format, row.size, "", now, now)


def _file_data(
    file_id: str,
    path: str,
    ending: str,
    size: int,
    node: str,
    written: datetime,
    modified: datetime,
) -> dict[str, Any]:
    return {
        "id": file_id,
        "path": path,
        "format": ending,
        "size": size,
        "node": node,
        "written": _stamp(written),
        "modified": _stamp(modified),
    }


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
                WorkbenchFile.source,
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
    if existing is not None and overwrite and existing.source in OWN:
        raise WorkbenchError(_refused_to_node(existing.source, path, "replaced"))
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
                source=NODE,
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
    """The files of a card for the view at the card: those a node wrote grouped by the execution that wrote them, newest execution first
    (``executions``), those the user uploaded (``uploads``) and those the user persisted (``persisted``, card #631, with the number of the
    execution they came from and when); the last two are owned by the card, in no execution. Metadata only."""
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
            .where(WorkbenchFile.task_id == task_id, WorkbenchFile.source == NODE)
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
            _file_data(r.id, r.path, r.format, r.size, r.node_name, r.created_at, r.modified_at)
        )
    uploaded = (
        await session.execute(
            select(
                WorkbenchFile.id,
                WorkbenchFile.path,
                WorkbenchFile.format,
                WorkbenchFile.size,
                WorkbenchFile.created_at,
                WorkbenchFile.modified_at,
            )
            .where(WorkbenchFile.task_id == task_id, WorkbenchFile.source == UPLOAD)
            .order_by(WorkbenchFile.path)
        )
    ).all()
    persisted = (
        await session.execute(
            select(
                WorkbenchFile.id,
                WorkbenchFile.path,
                WorkbenchFile.format,
                WorkbenchFile.size,
                WorkbenchFile.node_name,
                WorkbenchFile.created_at,
                WorkbenchFile.modified_at,
                WorkbenchFile.origin_number,
                WorkbenchFile.persisted_at,
            )
            .where(WorkbenchFile.task_id == task_id, WorkbenchFile.source == PERSISTED)
            .order_by(WorkbenchFile.path)
        )
    ).all()
    total = await session.scalar(
        select(func.coalesce(func.sum(WorkbenchFile.size), 0)).where(
            WorkbenchFile.task_id == task_id
        )
    )
    return {
        "executions": list(groups.values()),
        "uploads": [
            _file_data(r.id, r.path, r.format, r.size, "", r.created_at, r.modified_at)
            for r in uploaded
        ],
        "persisted": [_persisted_data(r) for r in persisted],
        "files": len(rows) + len(uploaded) + len(persisted),
        "bytes": int(total or 0),
    }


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
