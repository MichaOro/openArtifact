"""What the server renders into the lane headers of the board, so nothing of their structure changes after the first paint (ADR-115, the
performance initiative: what the server knows, it renders).

The header of a lane draws the elements its configuration allows (:mod:`openartifact.tasks.lane_header`) and the mark of a sorted lane only while a sort
rule orders it (:mod:`openartifact.tasks.sorting`). Both are known when the page is rendered; the page used to learn them from two requests after its
script ran and then added, removed and moved header elements. This module only combines the two answers, the same way the browser does
(``static/js/tasks/sort-model.js`` ``effectiveCriteria``), and has no I/O of its own.
"""

from __future__ import annotations

from dataclasses import dataclass

from openartifact.tasks.schemas import LaneHeaderRead, LaneHeaderShow, SortRead, SortRule


@dataclass(frozen=True)
class LanePaint:
    """What one lane's header shows at first paint: its configured elements and whether a rule orders the lane."""

    shown: LaneHeaderShow
    sorted: bool


def _ordered_by_rule(lane: SortRule, board: SortRule) -> bool:
    """Whether the lane's cards are ordered by a rule: its own, or the board's default while the lane follows it."""
    if lane.mode == "rule":
        return bool(lane.criteria)
    return lane.mode == "default" and board.mode == "rule" and bool(board.criteria)


def lane_paints(header: LaneHeaderRead, sort: SortRead) -> dict[str, LanePaint]:
    """The first-paint state of every lane's header, by the lane's id."""
    sorted_lanes = {lane.id: _ordered_by_rule(lane, sort.default) for lane in sort.lanes}
    return {
        lane.id: LanePaint(shown=lane.shown, sorted=sorted_lanes.get(lane.id, False))
        for lane in header.lanes
    }
