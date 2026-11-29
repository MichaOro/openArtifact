"""Sort-rule routes (ADR-107): how the cards of a lane are ordered, under ``/api/board/sort`` for the web page and under ``/api/v1/sort`` for
integrations.

The answer is always the whole set: the board's default rule and the rule of every lane (by its id and its title, in the order of the lanes).
A change replaces the set and publishes ``board.sort`` (the answer), so open boards order their lanes at once. The rules are a view of the board:
the order of the cards that the other routes and the MCP tools list stays the position the user gave by dragging.
"""

from __future__ import annotations

from enum import Enum

from fastapi import APIRouter

from openartifact.api.contract import GATED, errors
from openartifact.api.deps import ServiceDep
from openartifact.tasks.schemas import SortRead, SortWrite
from openartifact.tasks.sorting import CRITERIA

__all__ = ["SortRead", "build_sort_router"]

READ_DESCRIPTION = (
    "The board's default rule (``default``: ``mode`` ``manual`` or ``rule``) and the rule of every lane (``lanes``, in the order of the lanes, each with "
    "its ``id`` (a uuid), its ``name`` (the title), its ``mode`` and its ``criteria``). A lane's ``mode`` is ``default`` (it takes the board's "
    "default, the state of a lane without a rule of its own), ``manual`` (no sorting: the positions) or ``rule``. A rule is a list of "
    f"criteria in order ({', '.join(CRITERIA)}), each with a ``direction`` (``asc`` or ``desc``); ``state``, ``labels`` and ``phase`` carry an ``order`` (the ids "
    "of the values first to last; for ``phase`` the words ``backlog``, ``in_progress``, ``done``). The criteria are kept in every mode; ids of values that were deleted are left out."
)
WRITE_DESCRIPTION = (
    "Replace the whole set (the answer is what a read gives): ``default`` and ``lanes`` (each lane by ``lane``: its id, its title or its key; a "
    "lane that is not listed takes the board's default). 422 for an unknown mode, criterion, direction or lane, a criterion used twice, an "
    "``order`` that names an unknown or a repeated value or sits on a criterion that has none, and a ``rule`` without criteria. Publishes "
    "``board.sort``."
)


def build_sort_router(prefix: str, tags: list[str | Enum], *, gated: bool = False) -> APIRouter:
    """The sort-rule routes under ``prefix``; ``gated`` adds the contract's error responses of the web page's own routes."""
    router = APIRouter(prefix=prefix, tags=tags, responses=GATED if gated else None)

    @router.get(
        "",
        response_model=SortRead,
        response_model_exclude_none=True,
        summary="Read the sort rules",
        description=READ_DESCRIPTION,
    )
    async def read_sort(service: ServiceDep) -> SortRead:
        return await service.sort_rules()

    @router.put(
        "",
        response_model=SortRead,
        response_model_exclude_none=True,
        summary="Replace the sort rules",
        description=WRITE_DESCRIPTION,
        responses=errors(422, write=True, body=True),
    )
    async def replace_sort(payload: SortWrite, service: ServiceDep) -> SortRead:
        return await service.replace_sort_rules(payload)

    return router
