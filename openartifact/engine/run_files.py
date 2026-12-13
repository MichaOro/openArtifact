"""The carrier of the files of an execution (ADR-119): where the text files a node returned stay while the execution runs.

A Code node's container is gone when the node ends, and the run context holds 64 KiB, so a file a node returns is kept in ``run_files`` for
the later nodes of the **same execution** and removed when that execution ends, for whatever reason (:func:`remove`, called where the execution
is closed; :func:`sweep` at the start of the application for what a crash left behind; the rows also go with the execution, ``ON DELETE CASCADE``).
The content is the text as UTF-8 compressed with zlib: a blob that is never run, never opened as anything but text and not encrypted (ADR-119).

The functions take a session and never commit: the caller's transaction decides.
"""

from __future__ import annotations

import hashlib
import uuid
import zlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.engine.context import file_references
from openartifact.engine.results import FileLimits, ResultFile
from openartifact.models import Execution, RunFile, RunStatus


class FileStoreError(Exception):
    """A file cannot be kept or read; the message is the node's reason."""


def pack(text: str) -> bytes:
    """The text as it is stored: UTF-8, compressed."""
    return zlib.compress(text.encode("utf-8"), 6)


def unpack(blob: bytes, size: int, sha256: str) -> str:
    """The text of a stored file; never more than ``size`` bytes are inflated, and what comes out must be what was stored (size and checksum)."""
    inflater = zlib.decompressobj()
    try:
        raw = inflater.decompress(blob, size + 1)
    except zlib.error:
        raise FileStoreError("A stored file cannot be read (it is damaged)") from None
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != sha256:
        raise FileStoreError("A stored file does not match its checksum (it is damaged)")
    return raw.decode("utf-8")


@dataclass(frozen=True)
class RunFiles:
    """The files a node of an execution may read, as the engine loaded them before the node ran (the references to them are known from
    its settings): the text of each file asked for, and for every node asked about the paths of all its files (to say what exists)."""

    contents: Mapping[tuple[str, str], str] = field(default_factory=dict)
    listing: Mapping[str, list[str]] = field(default_factory=dict)


async def keep(
    session: AsyncSession,
    execution_id: str,
    node_id: str,
    seq: int,
    files: list[ResultFile],
    limits: FileLimits,
) -> None:
    """Take the files of a node's latest step into the carrier, replacing its earlier ones (a node that runs again leaves its newest result).
    :class:`FileStoreError` when the files of the execution would pass the limit; nothing is stored then."""
    earlier = await _bytes_of_others(session, execution_id, node_id)
    sizes = [(item, item.content.encode("utf-8")) for item in files]
    new_total = sum(len(raw) for _, raw in sizes)
    if earlier + new_total > limits.max_execution_bytes:
        raise FileStoreError(
            f"The files of this execution would be more than the {_shown(limits.max_execution_bytes)} an execution may keep "
            f"({_shown(earlier)} are kept by other nodes, this node made {_shown(new_total)}). "
            "OPENARTIFACT_RUN_FILES_MAX_EXECUTION_BYTES is the operator's limit"
        )
    await session.execute(
        delete(RunFile).where(RunFile.execution_id == execution_id, RunFile.node_id == node_id)
    )
    now = datetime.now(UTC)
    for item, raw in sizes:
        session.add(
            RunFile(
                id=str(uuid.uuid4()),
                execution_id=execution_id,
                node_id=node_id,
                seq=seq,
                path=item.path,
                size=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
                content=zlib.compress(raw, 6),
                created_at=now,
            )
        )
    await session.flush()


def _shown(count: int) -> str:
    return f"{count / (1024 * 1024):.1f} MiB" if count >= 1024 * 1024 else f"{count} bytes"


async def _bytes_of_others(session: AsyncSession, execution_id: str, node_id: str) -> int:
    return int(
        await session.scalar(
            select(func.coalesce(func.sum(RunFile.size), 0)).where(
                RunFile.execution_id == execution_id, RunFile.node_id != node_id
            )
        )
        or 0
    )


async def load(
    session: AsyncSession, execution_id: str, wanted: Iterable[tuple[str, str]]
) -> RunFiles:
    """The text of the files ``wanted`` (``(node id, path)``) that the execution has, and the paths of every file of the nodes named.
    A file that is not there is simply missing from ``contents``: the reference says so when it is resolved."""
    pairs = set(wanted)
    if not pairs:
        return RunFiles()
    nodes = {node for node, _ in pairs}
    rows = (
        await session.execute(
            select(RunFile.node_id, RunFile.path, RunFile.size, RunFile.sha256, RunFile.content)
            .where(RunFile.execution_id == execution_id, RunFile.node_id.in_(nodes))
            .order_by(RunFile.path)
        )
    ).all()
    listing: dict[str, list[str]] = {node: [] for node in nodes}
    contents: dict[tuple[str, str], str] = {}
    for node_id, path, size, sha, blob in rows:
        listing[node_id].append(path)
        if (node_id, path) in pairs:
            contents[(node_id, path)] = unpack(blob, size, sha)
    return RunFiles(contents, listing)


async def load_within(
    session: AsyncSession, execution_id: str, wanted: Iterable[tuple[str, str]], max_bytes: int
) -> RunFiles:
    """Like :func:`load`, but only as many of the files ``wanted`` as fit ``max_bytes`` of text together (the smallest first); a file that does not fit is
    simply not loaded. The sizes are read first, so a file that is left out is never inflated. The files of the context file of a Code node (ADR-174
    addendum 6) are read this way."""
    pairs = set(wanted)
    if not pairs:
        return RunFiles()
    rows = (
        await session.execute(
            select(RunFile.node_id, RunFile.path, RunFile.size).where(
                RunFile.execution_id == execution_id,
                RunFile.node_id.in_({node for node, _ in pairs}),
            )
        )
    ).all()
    chosen: set[tuple[str, str]] = set()
    total = 0
    for node_id, path, size in sorted(
        (r for r in rows if (r[0], r[1]) in pairs), key=lambda r: r[2]
    ):
        if total + size > max_bytes:
            break
        chosen.add((node_id, path))
        total += size
    return await load(session, execution_id, chosen)


async def remove(session: AsyncSession, execution_id: str) -> int:
    """Remove every file of an execution (it has ended); returns how many rows went."""
    done = await session.execute(delete(RunFile).where(RunFile.execution_id == execution_id))
    return int(getattr(done, "rowcount", 0) or 0)


async def sweep(session: AsyncSession) -> int:
    """Remove the files of executions that are not running (any more): what an ending left behind when the application died in between.
    Called when the application starts, after the executions that were running have been closed; returns how many rows went."""
    running = select(Execution.id).where(
        Execution.status.in_([RunStatus.RUNNING, RunStatus.WAITING])
    )  # a run that waits for the quota goes on: its files stay
    done = await session.execute(delete(RunFile).where(RunFile.execution_id.not_in(running)))
    return int(getattr(done, "rowcount", 0) or 0)


def file_users(graphs: Iterable[Mapping[str, Any]]) -> dict[str, set[str]]:
    """Which node reads files of which: ``{owner node id: {ids of the other nodes whose settings refer to one of its files}}`` (ADR-119). Only
    what is written in a setting is found (``${node:ID.file:PATH}``), never what a script or a node builds at run time: a static answer, on
    purpose (a node that reads a file and is itself unused still counts as a user)."""
    users: dict[str, set[str]] = {}
    for graph in graphs:
        for node in graph.get("nodes", []):
            for owner, _path in file_references(node.get("config")):
                if owner != node.get("id"):
                    users.setdefault(owner, set()).add(str(node.get("id")))
    return users


def paths_read(graphs: Iterable[Mapping[str, Any]]) -> dict[str, set[str]]:
    """Which files of which node a setting refers to: ``{owner node id: {paths}}`` (``${node:ID.file:PATH}``); a static answer like :func:`file_users`."""
    paths: dict[str, set[str]] = {}
    for graph in graphs:
        for node in graph.get("nodes", []):
            for owner, path in file_references(node.get("config")):
                paths.setdefault(owner, set()).add(path)
    return paths


def graphs_of_snapshot(snapshot: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Every graph of a frozen pipeline: the pipeline, the pipelines it calls and the action definitions."""
    return [
        snapshot,
        *snapshot.get("pipelines", {}).values(),
        *snapshot.get("definitions", {}).values(),
    ]


def unused_note(files: Sequence[ResultFile]) -> str:
    """The note for a step whose files no node of the action refers to: names and sizes, never the content, and what that means."""
    shown = [f"{item.path} ({len(item.content.encode('utf-8'))} bytes)" for item in files[:10]]
    more = f", and {len(files) - 10} more" if len(files) > 10 else ""
    return (
        f"Files made but used nowhere in this action: {', '.join(shown)}{more}. No setting of another node refers to them "
        "(${node:...file:PATH}), so they are gone when the execution ends"
    )
