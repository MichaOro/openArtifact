"""Label routes (ADR-098): the labels a card can carry, under ``/api/board/labels`` for the web page and under ``/api/v1/labels`` for integrations.

A label is named by its name or its id wherever a path or a request names one; the answer is always the whole list, as the state and lane routes
answer theirs. Changes publish ``board.labels`` (the answer) and ``board.resync`` (the names on the cards changed). Which labels a card carries is
set on the card (``labels`` of ``POST``/``PATCH /api/tasks``), not here.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated

from fastapi import APIRouter, Query, status

from openartifact.api.contract import GATED, errors
from openartifact.api.deps import ServiceDep
from openartifact.tasks.labels import MAX_LABELS, NAME_MAX_LENGTH, USED_MESSAGE
from openartifact.tasks.schemas import (
    LabelOrder,
    LabelRead,
    LabelsRead,
    LabelUpdate,
    LabelWrite,
)

__all__ = ["LabelRead", "build_labels_router"]

NAME_RULES = (
    f"The name is trimmed, 1 to {NAME_MAX_LENGTH} characters, without control characters, and differs from the other labels' names "
    "(ignoring case), else 422."
)
LIST_DESCRIPTION = (
    "The labels in order: ``id`` (a uuid: never changes, says nothing, survives a rename; cards and rules point at it), ``name``, ``tone`` (green, "
    "red, yellow, blue, neutral or ``custom``: then ``hex`` is the colour as ``#RRGGBB``), ``position``, ``show_on_card`` (whether the board draws it as a chip on the cards that carry it; off for a label "
    "that is made now), ``artifact_count`` and ``rule_count`` (how many cards carry it and how many rules ask for it) "
    "and ``deletable`` (no rule asks for it). A card carries any number of them. A label means nothing to the board: it is the user's own word "
    "(Needs review, a project). Wherever a label is named (a card's ``labels``, the label in a path or in the ``label`` filter) its name or its "
    "``id`` is taken, in that order. These are the *stored* labels; the chips that a rule's action draws are *marks* (``marks.labels`` of a card)."
)
CREATE_DESCRIPTION = (
    f"Append a label (``name``, optional ``tone``, default neutral, or ``custom`` with a ``hex`` colour (``#RGB`` or ``#RRGGBB``; ``hex`` only goes with ``custom``, else 422), optional ``show_on_card``, default false). {NAME_RULES} At most {MAX_LABELS} labels (422). Returns the labels and "
    "publishes ``board.labels``."
)
UPDATE_DESCRIPTION = (
    f"Change a label's ``name``, ``tone`` (``custom`` needs ``hex``), ``hex`` and/or ``show_on_card``; at least one is required (422). {NAME_RULES} Rules and cards follow a rename (they point at the id). "
    "Returns the labels and publishes ``board.labels``."
)
ORDER_DESCRIPTION = (
    "Put the labels in a new order: ``labels`` lists every label exactly once, each by its name or its ``id``, first to last (422 when one is unknown, "
    "named twice or missing). Returns the labels and publishes ``board.labels``."
)
DELETE_DESCRIPTION = (
    f'Delete a label. 409 with "{USED_MESSAGE}" (and how many rules) while a rule asks for it. While cards carry it the answer is 409 too (with the '
    "number of cards) unless ``confirm=true``: then the label is taken off those cards and deleted. Returns the labels and publishes ``board.labels``."
)


def build_labels_router(prefix: str, tags: list[str | Enum], *, gated: bool = False) -> APIRouter:
    """The label routes under ``prefix``; ``gated`` adds the contract's error responses of the web page's own routes."""
    router = APIRouter(prefix=prefix, tags=tags, responses=GATED if gated else None)

    @router.get(
        "",
        response_model=LabelsRead,
        summary="List the labels",
        description=LIST_DESCRIPTION,
    )
    async def list_labels(service: ServiceDep) -> LabelsRead:
        return await service.labels()

    @router.post(
        "",
        response_model=LabelsRead,
        status_code=status.HTTP_201_CREATED,
        summary="Add a label",
        description=CREATE_DESCRIPTION,
        responses=errors(422, write=True, body=True),
    )
    async def create_label(payload: LabelWrite, service: ServiceDep) -> LabelsRead:
        return await service.create_label(
            payload.name, payload.tone, payload.show_on_card, payload.hex
        )

    @router.post(
        "/order",
        response_model=LabelsRead,
        summary="Put the labels in a new order",
        description=ORDER_DESCRIPTION,
        responses=errors(422, write=True, body=True),
    )
    async def order_labels(payload: LabelOrder, service: ServiceDep) -> LabelsRead:
        return await service.reorder_labels(payload.labels)

    @router.put(
        "/{label}",
        response_model=LabelsRead,
        summary="Change a label",
        description=UPDATE_DESCRIPTION,
        responses=errors(404, 422, write=True, body=True),
    )
    async def update_label(label: str, payload: LabelUpdate, service: ServiceDep) -> LabelsRead:
        return await service.update_label(
            label, payload.name, payload.tone, payload.show_on_card, payload.hex
        )

    @router.delete(
        "/{label}",
        response_model=LabelsRead,
        summary="Delete a label",
        description=DELETE_DESCRIPTION,
        responses=errors(404, 409, 422, write=True),
    )
    async def delete_label(
        label: str,
        service: ServiceDep,
        confirm: Annotated[
            bool, Query(description="Take the label off the cards that carry it and delete it.")
        ] = False,
    ) -> LabelsRead:
        return await service.delete_label(label, confirm)

    return router
