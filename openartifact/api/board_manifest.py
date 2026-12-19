"""The board's structure facts (``GET /api/board/manifest``, ADR-190): the lanes with their counts and, for a folded lane, its strip of ``[id, number]``,
and the size of the archive. It is the body the page renders into its HTML (``tasks/manifest.py``), derived on every call."""

from __future__ import annotations

from fastapi import APIRouter

from openartifact.api.contract import GATED
from openartifact.api.deps import ServiceDep
from openartifact.tasks.manifest import BoardManifest

router = APIRouter(prefix="/api/board", tags=["board"], responses=GATED)


@router.get(
    "/manifest",
    response_model=BoardManifest,
    summary="The structure facts of the board",
    description="``lanes`` in board order, each with ``visible_count`` (the cards the board shows: archived ones are not counted), ``artifact_count``, "
    "``deletable`` and, for a folded lane, ``strip``: ``[id, number]`` of its visible cards in board order (``null`` for an open lane). ``archive`` "
    "has ``total`` (the same number as ``X-Total-Count`` of ``GET /api/tasks?archived=only``) and ``page_size`` (the rows of its first page). ``hash`` "
    "is a digest of the rest: it changes when a fact changes, not when a card's title does. Nothing is cached; no card text is read.",
)
async def get_board_manifest(service: ServiceDep) -> BoardManifest:
    return await service.board_manifest()
