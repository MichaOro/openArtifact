"""The board's structure facts (ADR-190): what the server knows about the board before a single card is read.

For every lane in board order: its place, its colour, whether it is folded, how many cards the board shows in it (``visible_count``: the
archived ones are not counted) and, for a folded lane, the strip of its cards as ``[id, number]`` pairs in board order. Besides the lanes the
archive's size, so its list can draw its rows before the first page arrives. The page renders these facts into its HTML
(``web/routes.py``) and ``GET /api/board/manifest`` answers the same body; both come from :func:`board_manifest`, so they cannot differ.

There is no cache and nothing is kept between two calls: the facts are derived from the tables on every call, in at most four statements
whatever the number of cards (the lanes, the counts per lane, the lane rules, the strip of the folded lanes), and ``hash`` is a digest of the
body, so it moves exactly when a fact moves (a card's title is no fact).
"""

from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models import Lane, Task
from openartifact.tasks import lanes as lane_rules
from openartifact.tasks.repository import board_order

#: The rows of the archive's first page before the browser has measured its room: the smallest page of a list (static/js/components/page-size.js
#: ``MINIMUM``). The browser's own size replaces it when it fits more.
ARCHIVE_PAGE_SIZE = 12


class ManifestLane(BaseModel):
    """One lane of the manifest. ``strip`` is ``[[id, number], ...]`` in board order for a folded lane and ``null`` for an open one (its cards
    come with their text)."""

    id: str
    title: str
    position: int
    hue: int
    style: str
    collapsed: bool
    visible_count: int
    artifact_count: int
    deletable: bool
    meaning: str | None = None
    strip: list[tuple[str, int]] | None = None


class ArchiveFacts(BaseModel):
    """The archive in two numbers: how many cards it holds (``X-Total-Count`` of ``GET /api/tasks?archived=only``) and the size of its first page."""

    total: int
    page_size: int


class BoardManifest(BaseModel):
    lanes: list[ManifestLane]
    archive: ArchiveFacts
    #: A digest of ``lanes`` and ``archive``.
    hash: str


async def _strips(session: AsyncSession, folded: list[str]) -> dict[str, list[tuple[str, int]]]:
    """The ``(id, number)`` of every visible card of the folded lanes, by lane, each in board order: one statement."""
    strips: dict[str, list[tuple[str, int]]] = {key: [] for key in folded}
    if not folded:
        return strips
    rows = await session.execute(
        select(Task.status, Task.id, Task.number)
        .outerjoin(Lane, Lane.key == Task.status)
        .where(Task.technical.is_(False), Task.archived_at.is_(None), Task.status.in_(folded))
        .order_by(*board_order())
    )
    for status, task_id, number in rows.all():
        strips[status].append((task_id, number))
    return strips


async def board_manifest(session: AsyncSession) -> BoardManifest:
    """The structure facts of the board, read now (no cache)."""
    counts = await lane_rules.lane_counts(session)
    lanes = await lane_rules.effective_lanes(session, counts)
    strips = await _strips(session, [lane.status for lane in lanes if lane.collapsed])
    facts = [
        ManifestLane(
            **lane.model_dump(),
            visible_count=lane.visible_count,
            strip=strips[lane.status] if lane.collapsed else None,
        )
        for lane in lanes
    ]
    archive = ArchiveFacts(
        total=sum(archived for _, archived in counts.values()), page_size=ARCHIVE_PAGE_SIZE
    )
    body = {
        "lanes": [lane.model_dump(mode="json") for lane in facts],
        "archive": archive.model_dump(mode="json"),
    }
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
    return BoardManifest(lanes=facts, archive=archive, hash=digest)
