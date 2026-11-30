"""What a lane header shows (ADR-115, card #213): a default of the board and a choice per lane, kept like the sort rules (ADR-107).

The configurable elements are the card count, the mark of a sorted lane, *Add* and the collapse arrow; the lane's context menu is always there. Every
element is shown unless it was switched off: the default of the board says it for the lanes that make no choice of their own, a lane can say it for
itself. The choices are one JSON row of ``app_settings`` (no migration), keyed by the lane's uuid, holding only the choices that were made; the choice of
a lane that was deleted since is ignored on read. The header's overflow popup is the browser's: nothing of it is stored.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models import AppSetting
from openartifact.tasks import lanes as lane_rules
from openartifact.tasks.schemas import (
    LaneHeaderLaneRead,
    LaneHeaderRead,
    LaneHeaderShow,
    LaneHeaderWrite,
)

SETTING_KEY = "board.lane_header"
ELEMENTS = ("count", "sort", "add", "collapse")


class LaneHeaderError(Exception):
    """A set that is refused; ``code`` is the HTTP status the interfaces answer with."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


async def _load(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(AppSetting, SETTING_KEY)
    if row is None:
        return {}
    try:
        value = json.loads(row.value)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _choices(value: Any) -> dict[str, bool]:
    """The choices stored for one place: only the known elements with a real boolean."""
    if not isinstance(value, dict):
        return {}
    return {key: value[key] for key in ELEMENTS if isinstance(value.get(key), bool)}


async def effective_header(session: AsyncSession) -> LaneHeaderRead:
    """The board's default and, for every lane in board order, its own choices and what it shows."""
    stored = await _load(session)
    default = {key: _choices(stored.get("default")).get(key, True) for key in ELEMENTS}
    raw_lanes = stored.get("lanes")
    own = raw_lanes if isinstance(raw_lanes, dict) else {}
    lanes = []
    for lane in await lane_rules.lane_rows(session):
        mine = _choices(own.get(lane.uuid))
        lanes.append(
            LaneHeaderLaneRead(
                id=lane.uuid,
                name=lane.title,
                shown=LaneHeaderShow(**{key: mine.get(key, default[key]) for key in ELEMENTS}),
                **{key: mine.get(key) for key in ELEMENTS},
            )
        )
    return LaneHeaderRead(default=LaneHeaderShow(**default), lanes=lanes)


async def replace_header(session: AsyncSession, payload: LaneHeaderWrite) -> LaneHeaderRead:
    """Store the whole set (validated); the answer is what a read gives. A lane that is not listed has no choice of its own."""
    rows = await lane_rules.lane_rows(session)
    stored_lanes: dict[str, Any] = {}
    seen: set[str] = set()
    for item in payload.lanes:
        lane = lane_rules.pick_lane(rows, item.lane)
        if lane is None:
            raise LaneHeaderError(422, f"There is no lane '{item.lane}'.")
        if lane.uuid in seen:
            raise LaneHeaderError(422, f"The lane '{lane.title}' is listed twice.")
        seen.add(lane.uuid)
        mine = {key: getattr(item, key) for key in ELEMENTS if getattr(item, key) is not None}
        if mine:
            stored_lanes[lane.uuid] = mine
    value = json.dumps({"default": payload.default.model_dump(), "lanes": stored_lanes})
    row = await session.get(AppSetting, SETTING_KEY)
    if row is None:
        session.add(AppSetting(key=SETTING_KEY, value=value))
    else:
        row.value = value
    await session.commit()
    return await effective_header(session)
