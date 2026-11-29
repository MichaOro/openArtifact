"""The sort rules of the board (ADR-107): how the cards of a lane are ordered, as a view.

A rule is an ordered list of criteria, each ascending or descending; a tie falls to the next criterion and finally to the position the user
gave by dragging. The rule of a lane is its own (``rule``), ``manual`` (no sorting: the positions) or the board's default (``default``). The
server keeps ``tasks.position`` as it is and the APIs keep listing the cards in that order: the browser applies the rule when it draws a lane
(``static/js/tasks/sort-model.js``). The rules are one JSON row of ``app_settings`` (no migration), keyed by the lane's uuid; a rule that names
a state or a label that was deleted since ignores it, and the read leaves it out.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models import AppSetting, CardLabel, CardState
from openartifact.tasks import lanes as lane_rules
from openartifact.tasks.schemas import (
    LaneSortRead,
    SortCriterion,
    SortRead,
    SortRule,
    SortWrite,
)

SETTING_KEY = "board.sort"
#: The criteria a rule can use. ``state`` and ``labels`` carry a custom order; the others have none.
CRITERIA = (
    "title",
    "number",
    "state",
    "labels",
    "updated",
    "created",
    "in_lane",
    "waiting",
    "running",
    "last_activity",
    "phase",
)
CUSTOM = ("state", "labels", "phase")
#: The values of the criterion ``phase`` (what a lane can mean, ADR-109); its custom order names some of them.
PHASES = ("backlog", "in_progress", "done")
DIRECTIONS = ("asc", "desc")
LANE_MODES = ("manual", "rule", "default")
BOARD_MODES = ("manual", "rule")


class SortError(Exception):
    """A set of rules that is refused; ``code`` is the HTTP status the interfaces answer with."""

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


def _rule(value: Any, *, lane: bool) -> SortRule:
    """A stored rule as a model; a stored value that makes no sense is the neutral one."""
    modes = LANE_MODES if lane else BOARD_MODES
    neutral = "default" if lane else "manual"
    if not isinstance(value, dict):
        return SortRule(mode=neutral)
    mode = value.get("mode") if value.get("mode") in modes else neutral
    criteria: list[SortCriterion] = []
    for raw in value.get("criteria") or []:
        try:
            criteria.append(SortCriterion.model_validate(raw))
        except ValueError:
            continue
    return SortRule(mode=str(mode), criteria=criteria)


def _without_stale(rule: SortRule, states: set[str], labels: set[str]) -> SortRule:
    """The same rule without the ids of values that were deleted since."""
    kept: list[SortCriterion] = []
    for criterion in rule.criteria:
        if criterion.order is not None:
            known = (
                set(PHASES)
                if criterion.key == "phase"
                else states
                if criterion.key == "state"
                else labels
            )
            criterion = criterion.model_copy(
                update={"order": [i for i in criterion.order if i in known]}
            )
        kept.append(criterion)
    return rule.model_copy(update={"criteria": kept})


async def _definitions(session: AsyncSession) -> tuple[set[str], set[str]]:
    states = set((await session.scalars(select(CardState.id))).all())
    labels = set((await session.scalars(select(CardLabel.id))).all())
    return states, labels


async def effective_sort(session: AsyncSession) -> SortRead:
    """The board's default and the rule of every lane, in the order of the lanes."""
    stored = await _load(session)
    states, labels = await _definitions(session)
    lanes = await lane_rules.lane_rows(session)
    raw_lanes = stored.get("lanes")
    own: dict[str, Any] = raw_lanes if isinstance(raw_lanes, dict) else {}
    return SortRead(
        default=_without_stale(_rule(stored.get("default"), lane=False), states, labels),
        lanes=[
            LaneSortRead(
                id=lane.uuid,
                name=lane.title,
                **_without_stale(_rule(own.get(lane.uuid), lane=True), states, labels).model_dump(),
            )
            for lane in lanes
        ],
    )


def _check_rule(
    rule: SortRule, *, where: str, lane: bool, states: set[str], labels: set[str]
) -> None:
    allowed = LANE_MODES if lane else BOARD_MODES
    if rule.mode not in allowed:
        raise SortError(422, f"The mode of {where} is one of {', '.join(allowed)}.")
    seen: set[str] = set()
    for criterion in rule.criteria:
        if criterion.key not in CRITERIA:
            raise SortError(
                422,
                f"{where}: unknown criterion '{criterion.key}'. The criteria are {', '.join(CRITERIA)}.",
            )
        if criterion.key in seen:
            raise SortError(422, f"{where}: the criterion '{criterion.key}' is used twice.")
        seen.add(criterion.key)
        if criterion.direction not in DIRECTIONS:
            raise SortError(422, f"{where}: the direction of '{criterion.key}' is asc or desc.")
        if criterion.order is not None:
            if criterion.key not in CUSTOM:
                raise SortError(422, f"{where}: only state, labels and phase have a custom order.")
            known = (
                set(PHASES)
                if criterion.key == "phase"
                else states
                if criterion.key == "state"
                else labels
            )
            unknown = [i for i in criterion.order if i not in known]
            if unknown:
                raise SortError(
                    422,
                    f"{where}: the order of '{criterion.key}' names an unknown value ({unknown[0]}).",
                )
            if len(set(criterion.order)) != len(criterion.order):
                raise SortError(
                    422, f"{where}: the order of '{criterion.key}' names a value twice."
                )
    if rule.mode == "rule" and not rule.criteria:
        raise SortError(422, f"{where}: a rule needs at least one criterion.")


async def replace_sort(session: AsyncSession, payload: SortWrite) -> SortRead:
    """Store the whole set of rules (validated); the answer is what a read gives."""
    states, labels = await _definitions(session)
    rows = await lane_rules.lane_rows(session)
    _check_rule(
        payload.default, where="the board default", lane=False, states=states, labels=labels
    )
    stored_lanes: dict[str, Any] = {}
    for item in payload.lanes:
        lane = lane_rules.pick_lane(rows, item.lane)
        if lane is None:
            raise SortError(422, f"There is no lane '{item.lane}'.")
        if lane.uuid in stored_lanes:
            raise SortError(422, f"The lane '{lane.title}' is listed twice.")
        rule = SortRule(mode=item.mode, criteria=item.criteria)
        _check_rule(rule, where=f"the lane '{lane.title}'", lane=True, states=states, labels=labels)
        if rule.mode != "default" or rule.criteria:
            stored_lanes[lane.uuid] = rule.model_dump()
    value = json.dumps({"default": payload.default.model_dump(), "lanes": stored_lanes})
    row = await session.get(AppSetting, SETTING_KEY)
    if row is None:
        session.add(AppSetting(key=SETTING_KEY, value=value))
    else:
        row.value = value
    await session.commit()
    return await effective_sort(session)


def summary(rule: SortRule) -> str:
    """The rule as a short text: ``state asc, created desc``."""
    return ", ".join(f"{c.key} {c.direction}" for c in rule.criteria)
