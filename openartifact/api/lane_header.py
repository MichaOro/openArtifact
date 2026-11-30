"""Lane-header routes (ADR-115): what the header of a lane shows, under ``/api/board/lane-header`` for the web page and under ``/api/v1/lane-header`` for
integrations.

The answer is always the whole set: the board's default (``count``, ``sort``, ``add``, ``collapse``: shown or not) and, for every lane in the order of the
lanes, its own choices (``null``: none, it follows the default) and what it ``shown`` after both. A change replaces the set and publishes
``board.lane_header`` (the answer), so open boards draw their headers at once. The context menu of a lane is not configurable: it is always there.
"""

from __future__ import annotations

from enum import Enum

from fastapi import APIRouter

from openartifact.api.contract import GATED, errors
from openartifact.api.deps import ServiceDep
from openartifact.tasks.schemas import LaneHeaderRead, LaneHeaderWrite

__all__ = ["LaneHeaderRead", "build_lane_header_router"]

READ_DESCRIPTION = (
    "What the header of a lane shows. ``default``: the board's default for the elements ``count`` (the number of cards), ``sort`` (the mark of a sorted lane), "
    "``add`` (the plus) and ``collapse`` (the arrow that folds the lane); every element is shown unless it was switched off. ``lanes``: each lane in board "
    "order with its ``id`` (a uuid), its ``name`` (the title), its own choice per element (``true``, ``false`` or ``null``: no choice, it follows the "
    "default) and ``shown``: what it shows after both. The lane's context menu is always shown. When the header is too narrow the browser moves all its "
    "elements together into one popup; nothing of that is stored."
)
WRITE_DESCRIPTION = (
    "Replace the whole set (the answer is what a read gives): ``default`` and ``lanes`` (each lane by ``lane``: its id, its title or its key, with the "
    "elements it decides itself; a lane that is not listed, or an element left out or ``null``, follows the default). 422 for an unknown lane, a lane "
    "named twice, an element that is not a boolean and an element that does not exist (the context menu is not configurable). Publishes "
    "``board.lane_header``."
)


def build_lane_header_router(
    prefix: str, tags: list[str | Enum], *, gated: bool = False
) -> APIRouter:
    """The lane-header routes under ``prefix``; ``gated`` adds the contract's error responses of the web page's own routes."""
    router = APIRouter(prefix=prefix, tags=tags, responses=GATED if gated else None)

    @router.get(
        "",
        response_model=LaneHeaderRead,
        summary="Read what the lane headers show",
        description=READ_DESCRIPTION,
    )
    async def read_lane_header(service: ServiceDep) -> LaneHeaderRead:
        return await service.lane_header()

    @router.put(
        "",
        response_model=LaneHeaderRead,
        summary="Replace what the lane headers show",
        description=WRITE_DESCRIPTION,
        responses=errors(422, write=True, body=True),
    )
    async def replace_lane_header(payload: LaneHeaderWrite, service: ServiceDep) -> LaneHeaderRead:
        return await service.replace_lane_header(payload)

    return router
