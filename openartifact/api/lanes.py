"""Lane routes (prefix ``/api/lanes``): the lanes of the board, adding, renaming and deleting them.

A lane is addressed by its ``id`` (a uuid, for programs and the web page) or its ``title`` (for people); the key it was once made from
is storage only (ADR-090, addendum 2) and no longer an input.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from openartifact.api.contract import GATED, errors
from openartifact.api.deps import ServiceDep
from openartifact.tasks.lanes import LANE_STYLES, MAX_LANES, NOT_EMPTY_MESSAGE, TITLE_MAX_LENGTH
from openartifact.tasks.schemas import LaneOrder, LaneRead, LaneUpdate, LaneWrite

router = APIRouter(prefix="/api/lanes", tags=["lanes"], responses=GATED)

TITLE_RULES = (
    f"The title is trimmed, 1 to {TITLE_MAX_LENGTH} characters, without control characters, and "
    "differs from the other lanes' titles (ignoring case), else 422."
)
LANES_DESCRIPTION = (
    "The lanes in board order: ``id`` (a uuid: never changes, says nothing, survives a rename; the address for programs), ``title`` (the name the user gives), "
    "``position``, ``hue``, ``style`` (``normal`` or ``finished``: how its cards are drawn), ``collapsed`` (the board shows it folded), "
    "``artifact_count``, ``deletable`` (empty and not the last lane) and ``meaning``. Wherever a lane is named (a card's ``status`` on create and update, "
    "the lane in a path) its ``id`` is taken, then its title exactly as typed, then its title ignoring case and spaces at the ends; "
    "anything else (the key a lane was made from, like ``done``) is 422 with the lanes' names."
)
CREATE_DESCRIPTION = (
    f"Append a lane. {TITLE_RULES} A board has at most {MAX_LANES} lanes (422). Returns the lanes "
    "and publishes ``board.lanes``."
)
UPDATE_DESCRIPTION = (
    "Change a lane's ``title``, ``style`` and/or ``collapsed`` (its ``id`` stays); at least one is required "
    f"(422). {TITLE_RULES} ``style`` is one of {', '.join(f'``{s}``' for s in LANE_STYLES)}: in a "
    "``finished`` lane the card titles are struck through and dimmed, nothing else changes. ``collapsed`` (a boolean) folds the lane to a strip of "
    "number icons on the board, the same on every device; it changes no card. Returns "
    "the lanes and publishes ``board.lanes``."
)
ORDER_DESCRIPTION = (
    "Put the lanes in a new order: ``lanes`` lists every lane exactly once, each by its ``id`` or its title, first to last. "
    "422 when a lane is unknown, named twice or missing. ``position`` becomes 0 to n-1, ``hue`` follows the place. The FIRST lane is where an "
    "artifact goes when no lane is given. Returns the lanes and publishes ``board.lanes``."
)
DELETE_DESCRIPTION = (
    f'Delete a lane. 409 with "{NOT_EMPTY_MESSAGE}" while it holds artifacts, and for the last '
    "lane. Returns the remaining lanes and publishes ``board.lanes``."
)


@router.get(
    "", response_model=list[LaneRead], summary="List the lanes", description=LANES_DESCRIPTION
)
async def list_lanes(service: ServiceDep) -> list[LaneRead]:
    return await service.lanes()


@router.post(
    "",
    response_model=list[LaneRead],
    status_code=status.HTTP_201_CREATED,
    summary="Add a lane",
    description=CREATE_DESCRIPTION,
    responses=errors(422, write=True, body=True),
)
async def create_lane(payload: LaneWrite, service: ServiceDep) -> list[LaneRead]:
    return await service.create_lane(payload.title)


@router.post(
    "/order",
    response_model=list[LaneRead],
    summary="Put the lanes in a new order",
    description=ORDER_DESCRIPTION,
    responses=errors(422, write=True, body=True),
)
async def order_lanes(payload: LaneOrder, service: ServiceDep) -> list[LaneRead]:
    return await service.reorder_lanes(payload.lanes)


@router.put(
    "/{lane}",
    response_model=list[LaneRead],
    summary="Change a lane",
    description=UPDATE_DESCRIPTION,
    responses=errors(404, 422, write=True, body=True),
)
async def update_lane(lane: str, payload: LaneUpdate, service: ServiceDep) -> list[LaneRead]:
    return await service.update_lane(lane, payload.title, payload.style, payload.collapsed)


@router.delete(
    "/{lane}",
    response_model=list[LaneRead],
    summary="Delete a lane",
    description=DELETE_DESCRIPTION,
    responses=errors(404, 409, 422, write=True),
)
async def delete_lane(lane: str, service: ServiceDep) -> list[LaneRead]:
    return await service.delete_lane(lane)
