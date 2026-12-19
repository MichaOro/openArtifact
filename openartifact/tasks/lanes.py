"""Board lanes: the columns artifacts sit in, their titles, order and the rules for changing them.

The lanes are rows of the table ``lanes`` (migration 0030, ADR-011); ``tasks.status`` holds a lane's
``key`` and references it, so the database itself refuses an artifact in a lane that does not exist
and the deletion of a lane that still holds artifacts. Since migration 0096 (card #263, ADR-090 addendum 3) the ``key`` **is** the lane's
id (its uuid): a lane is an id and a title, and "the key" only names the column. The UI never hard-codes lanes: the page renders
them from here and the frontend reads them back from the DOM (``[data-lane]``).
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from typing import Any
from uuid import uuid4

from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models import Lane, Task
from openartifact.tasks import card_rules
from openartifact.tasks.schemas import LaneRead

#: Number of hues in the lane palette (tokens.css: --lane-hue-1 … --lane-hue-N). The lane at board
#: position N uses hue N, cycling when there are more lanes than hues.
LANE_HUES = 8
MAX_LANES = 12
TITLE_MAX_LENGTH = 40
#: How a lane draws its cards; the first is the default.
LANE_STYLES = ("normal", "finished")
NOT_EMPTY_MESSAGE = "A lane can only be deleted when it contains no artifacts."


class LaneError(Exception):
    """A lane change that is refused; ``code`` is the HTTP status the interfaces answer with."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def clean_title(value: str) -> str:
    """The title as stored: trimmed. Raises :class:`LaneError` (422) if it cannot be used."""
    title = value.strip()
    if not title:
        raise LaneError(422, "A lane needs a title.")
    if len(title) > TITLE_MAX_LENGTH:
        raise LaneError(422, f"A lane title has at most {TITLE_MAX_LENGTH} characters.")
    if any(unicodedata.category(c).startswith("C") for c in title):
        raise LaneError(422, "A lane title must not contain control characters.")
    return title


async def _rows(session: AsyncSession) -> list[Lane]:
    return list((await session.scalars(select(Lane).order_by(Lane.position, Lane.key))).all())


async def lane_rows(session: AsyncSession) -> list[Lane]:
    """The lane rows in board order (the sort rules key on a lane's uuid, ADR-107)."""
    return await _rows(session)


async def lane_counts(session: AsyncSession) -> dict[str, tuple[int, int]]:
    """``{lane id: (cards, archived cards)}`` of every lane that holds a card, technical cards left out, from ONE statement. ``cards`` counts the
    archived ones too (they still sit in the lane and keep it from being deleted); what the board shows is ``cards - archived``."""
    archived = func.coalesce(func.sum(case((Task.archived_at.is_not(None), 1), else_=0)), 0)
    rows = await session.execute(
        select(Task.status, func.count(), archived)
        .where(Task.technical.is_(False))
        .group_by(Task.status)
    )
    return {status: (int(total), int(gone)) for status, total, gone in rows.all()}


async def effective_lanes(
    session: AsyncSession, counts: dict[str, tuple[int, int]] | None = None
) -> list[LaneRead]:
    """The lanes in board order with their artifact counts: ``artifact_count`` holds every card of the lane, ``visible_count`` only the ones
    the board shows (not archived). A caller that has read :func:`lane_counts` already passes them in."""
    rows = await _rows(session)
    counts = await lane_counts(session) if counts is None else counts
    meanings = await card_rules.lane_meanings(session)
    reads = []
    for index, lane in enumerate(rows):
        total, archived = counts.get(lane.key, (0, 0))
        reads.append(
            LaneRead(
                id=lane.uuid,
                status=lane.key,
                title=lane.title,
                position=lane.position,
                hue=index % LANE_HUES + 1,
                style=lane.style,
                collapsed=lane.collapsed,
                artifact_count=total,
                visible_count=total - archived,
                deletable=total == 0 and len(rows) > 1,
                meaning=meanings.get(lane.key),
            )
        )
    return reads


async def lane_keys(session: AsyncSession) -> list[str]:
    """The ids of all lanes in board order (what ``tasks.status`` holds)."""
    return [lane.key for lane in await _rows(session)]


def _unknown(value: str, rows: list[Lane]) -> LaneError:
    return LaneError(
        422, f"Unknown lane '{value}'. Lanes: {', '.join(lane.title for lane in rows)}"
    )


def _fits(rows: list[Lane], value: str) -> list[Lane]:
    """The lanes a value names, from the first rule that finds any: the **id** (the uuid), the **title** exactly as typed, the title with trimming and
    case ignored. Titles are unique ignoring case (the unique index), so more than one lane means the data broke that rule."""
    wanted = value.strip()
    for found in (
        [r for r in rows if r.uuid and r.uuid.casefold() == wanted.casefold()],
        [r for r in rows if r.title == wanted],
        [r for r in rows if r.title.casefold() == wanted.casefold()],
    ):
        if found:
            return found
    return []


def pick_lane(rows: list[Lane], value: str) -> Lane | None:
    """The lane a value names, or ``None`` (no lane, or an ambiguous title: never a guess). A lane is named by its **id** or its **title**
    (:func:`_fits`). The old slug **key** (``done``) is not an input (ADR-090 addendum 2) and no longer exists (the key is the id since migration 0096):
    after a rename it named another lane's meaning (``done`` was the lane titled *MVP*), so it is an unknown value like any other."""
    found = _fits(rows, value)
    return found[0] if len(found) == 1 else None


async def resolve_lane(session: AsyncSession, value: str) -> Lane:
    """The lane an id or a name stands for; else a :class:`LaneError` (422) that lists the lanes by name (or says that a title fits several)."""
    rows = await _rows(session)
    found = _fits(rows, value)
    if len(found) > 1:
        titles = ", ".join(lane.title for lane in found)
        raise LaneError(
            422,
            f"'{value}' fits several lanes: {titles}. Use the id or the title exactly as typed.",
        )
    if not found:
        raise _unknown(value, rows)
    return found[0]


async def require_lane(session: AsyncSession, value: str) -> str:
    """The **id** (what ``tasks.status`` holds) of the lane an id or a name stands for; else a :class:`LaneError` (422)."""
    return (await resolve_lane(session, value)).key


async def lane_id_of(session: AsyncSession, value: str) -> str:
    """The id of the lane a name or an id stands for (what a guard's fact ``lane.<id>`` holds); else a :class:`LaneError` (422) with the names."""
    return (await resolve_lane(session, value)).uuid


async def check_rules(
    session: AsyncSession, rules: Iterable[card_rules.Rule], own: str | None = None
) -> None:
    """A rule that tests the lane (``Lane is …``) names it by id or name: each value becomes the lane's **id**; an unknown one is a :class:`LaneError`
    (422) that lists the lane names. The same for the lane a *Move card to lane* action names (card #369); ``own`` is the lane the rules belong to
    (a lane's rule cannot move a card to its own lane: 422), ``None`` for the board's."""
    lanes = await _rows(session)
    for rule in rules:
        for action in rule.of("move"):
            wanted = str(action.params["lane_id"])
            lane = pick_lane(lanes, wanted)
            if lane is None:
                raise _unknown(wanted[:80], lanes)
            if own is not None and lane.key == own:
                raise LaneError(
                    422, f'A rule of the lane "{lane.title}" cannot move a card to its own lane.'
                )
            action.params = {"lane_id": lane.uuid}

    def walk(group: Any) -> Iterable[Any]:
        for item in group.items:
            if item.type == "group":
                yield from walk(item)
            else:
                yield item

    for rule in rules:
        for condition in walk(rule.when):
            if condition.field != "lane":
                continue
            values = condition.value if isinstance(condition.value, list) else [condition.value]
            found = []
            for value in values:
                lane = pick_lane(lanes, str(value))
                if lane is None:
                    raise _unknown(str(value), lanes)
                found.append(lane.uuid)
            condition.value = found if isinstance(condition.value, list) else found[0]


async def first_lane(session: AsyncSession) -> str:
    """The id of the first lane: where an artifact goes when no lane is given."""
    return (await lane_keys(session))[0]


async def reorder_lanes(session: AsyncSession, values: list[str]) -> list[LaneRead]:
    """Put the lanes in the order of ``values`` (each a name or an id, ADR-090): every lane exactly once, else a :class:`LaneError`
    (422) that says what is wrong. ``position`` becomes 0..n-1 in one commit. The first lane is where a new card goes."""
    rows = await _rows(session)
    chosen: list[Lane] = []
    for value in values:
        lane = pick_lane(rows, value)
        if lane is None:
            raise _unknown(value, rows)
        if lane in chosen:
            raise LaneError(422, f'The lane "{lane.title}" is named twice.')
        chosen.append(lane)
    missing = [lane.title for lane in rows if lane not in chosen]
    if missing:
        raise LaneError(
            422, f"Every lane must be named exactly once; missing: {', '.join(missing)}."
        )
    for index, lane in enumerate(chosen):
        lane.position = index
    await session.commit()
    return await effective_lanes(session)


def _check_unique(lanes: list[Lane], title: str, *, ignoring: str | None = None) -> None:
    for other in lanes:
        if other.key != ignoring and other.title.casefold() == title.casefold():
            raise LaneError(422, f'Another lane is already called "{other.title}".')


async def create_lane(session: AsyncSession, title: str) -> list[LaneRead]:
    """Append a lane (at most :data:`MAX_LANES`). Raises :class:`LaneError` (422) for a bad title or limit."""
    chosen = clean_title(title)
    lanes = await _rows(session)
    if len(lanes) >= MAX_LANES:
        raise LaneError(422, f"A board has at most {MAX_LANES} lanes.")
    _check_unique(lanes, chosen)
    new_id = str(uuid4())  # the id is the key: no slug of the title (ADR-090 addendum 3)
    session.add(
        Lane(
            key=new_id,
            uuid=new_id,
            title=chosen,
            position=max((lane.position for lane in lanes), default=-1) + 1,
        )
    )
    try:
        await session.commit()
    except IntegrityError as error:  # the same title created at the same time (the unique index)
        await session.rollback()
        raise LaneError(422, f'Another lane is already called "{chosen}".') from error
    return await effective_lanes(session)


async def update_lane(
    session: AsyncSession,
    key: str,
    title: str | None,
    style: str | None,
    collapsed: bool | None = None,
) -> list[LaneRead]:
    """Change a lane's title, style and/or collapsed state (its id stays).

    Raises :class:`LaneError`: 404 unknown, 422 for nothing to change, a bad title or an unknown style.
    """
    lanes = await _rows(session)
    lane = pick_lane(lanes, key)
    if lane is None:
        raise LaneError(404, f"Unknown lane '{key}'")
    key = lane.key
    if title is None and style is None and collapsed is None:
        raise LaneError(422, "Give a title, a style, a collapsed state, or several.")
    if style is not None and style not in LANE_STYLES:
        raise LaneError(422, f"Unknown style '{style}'. Valid styles: {', '.join(LANE_STYLES)}")
    chosen = lane.title
    if title is not None:
        chosen = clean_title(title)
        _check_unique(lanes, chosen, ignoring=key)
        lane.title = chosen
    if style is not None:
        lane.style = style
    if collapsed is not None:
        lane.collapsed = collapsed
    try:
        await session.commit()
    except IntegrityError as error:
        await session.rollback()
        raise LaneError(422, f'Another lane is already called "{chosen}".') from error
    return await effective_lanes(session)


async def delete_lane(session: AsyncSession, key: str) -> list[LaneRead]:
    """Delete an empty lane. Raises :class:`LaneError`: 404 unknown, 409 not empty or the last lane.

    The foreign key ``ON DELETE RESTRICT`` is the safety net when an artifact moves in concurrently.
    """
    lanes = await _rows(session)
    lane = pick_lane(lanes, key)
    if lane is None:
        raise LaneError(404, f"Unknown lane '{key}'")
    key = lane.key
    if len(lanes) == 1:
        raise LaneError(409, "The last lane cannot be deleted.")
    in_lane = await session.scalar(
        select(func.count()).select_from(Task).where(Task.status == key, Task.technical.is_(False))
    )
    if in_lane:
        raise LaneError(409, NOT_EMPTY_MESSAGE)
    # the hidden cards of dry runs go to another lane with the lane that holds them (ADR-089)
    other = next((row.key for row in lanes if row.key != key), None)
    if other is not None:
        await session.execute(
            update(Task).where(Task.status == key, Task.technical.is_(True)).values(status=other)
        )
    await session.delete(lane)
    try:
        await session.commit()
    except IntegrityError as error:
        await session.rollback()
        raise LaneError(409, NOT_EMPTY_MESSAGE) from error
    return await effective_lanes(session)
