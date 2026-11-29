"""State routes (ADR-097): the values of the card state and the title of the field, under ``/api/board/states`` for the web page and under
``/api/v1/states`` for integrations.

A value is named by its name or its id wherever a path or a request names one; the answer is always the whole list (title and values), as the
lane routes answer the lanes. Changes publish ``board.states`` (the answer) and ``board.resync`` (the names on the cards changed).
"""

from __future__ import annotations

from enum import Enum

from fastapi import APIRouter, status

from openartifact.api.contract import GATED, errors
from openartifact.api.deps import ServiceDep
from openartifact.tasks.schemas import (
    StateOrder,
    StateRead,
    StatesRead,
    StateTitle,
    StateUpdate,
    StateWrite,
)
from openartifact.tasks.states import (
    DEFAULT_TITLE,
    MAX_STATES,
    NAME_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    USED_MESSAGE,
)

__all__ = ["StateRead", "build_states_router"]

NAME_RULES = (
    f"The name is trimmed, 1 to {NAME_MAX_LENGTH} characters, without control characters, and differs from the other states' names "
    "(ignoring case), else 422."
)
LIST_DESCRIPTION = (
    f"The title of the field (``title``: ``{DEFAULT_TITLE}`` unless the owner renamed it, shown as typed in every language) and the states "
    "in order: ``id`` (a uuid: never changes, says nothing, survives a rename; cards and rules point at it), ``name``, ``tone`` (green, red, "
    "yellow, blue, neutral or ``custom``: then ``hex`` is the colour as ``#RRGGBB``), ``position``, ``is_default`` (what a new card gets; exactly one), ``show_on_card`` (whether the board draws a chip for the value on a card; off for a "
    "value that is made now), ``artifact_count`` and ``rule_count`` (how "
    "many cards and rules use it) and ``deletable`` (not the default and used by nothing). A state means nothing to the board: it is the "
    "user's own word (Open, MVP, a repository). Wherever a state is named (a card's ``state``, the state in a path) its name or its ``id`` is "
    "taken, in that order."
)
CREATE_DESCRIPTION = (
    f"Append a state (``name``, optional ``tone``, default neutral, or ``custom`` with a ``hex`` colour (``#RGB`` or ``#RRGGBB``; ``hex`` only goes with ``custom``, else 422), optional ``show_on_card``, default false). {NAME_RULES} At most {MAX_STATES} states (422). Returns the title and "
    "the states and publishes ``board.states``."
)
UPDATE_DESCRIPTION = (
    "Change a state's ``name``, ``tone`` (``custom`` needs ``hex``), ``hex``, ``show_on_card`` and/or make it the default (``default: true``; the previous default stops being one); at least one "
    f"is required (422). {NAME_RULES} Rules and cards follow a rename (they point at the id). The default cannot be unset, only moved. "
    "Returns the title and the states and publishes ``board.states``."
)
ORDER_DESCRIPTION = (
    "Put the states in a new order: ``states`` lists every state exactly once, each by its name or its ``id``, first to last (422 when one is "
    "unknown, named twice or missing). Returns the title and the states and publishes ``board.states``."
)
DELETE_DESCRIPTION = (
    f'Delete a state. 409 with "{USED_MESSAGE}" (and how many cards and rules use it) while a card or a rule uses it, for the default and '
    "for the last one. Returns the title and the states and publishes ``board.states``."
)
TITLE_DESCRIPTION = (
    f"Rename the field (``title``, trimmed, 1 to {TITLE_MAX_LENGTH} characters, no control characters): the board shows it as typed, in every "
    "language. Returns the title and the states and publishes ``board.states``."
)


def build_states_router(prefix: str, tags: list[str | Enum], *, gated: bool = False) -> APIRouter:
    """The state routes under ``prefix``; ``gated`` adds the contract's error responses of the web page's own routes."""
    router = APIRouter(prefix=prefix, tags=tags, responses=GATED if gated else None)

    @router.get(
        "",
        response_model=StatesRead,
        summary="List the states",
        description=LIST_DESCRIPTION,
    )
    async def list_states(service: ServiceDep) -> StatesRead:
        return await service.states()

    @router.post(
        "",
        response_model=StatesRead,
        status_code=status.HTTP_201_CREATED,
        summary="Add a state",
        description=CREATE_DESCRIPTION,
        responses=errors(422, write=True, body=True),
    )
    async def create_state(payload: StateWrite, service: ServiceDep) -> StatesRead:
        return await service.create_state(
            payload.name, payload.tone, payload.show_on_card, payload.hex
        )

    @router.post(
        "/order",
        response_model=StatesRead,
        summary="Put the states in a new order",
        description=ORDER_DESCRIPTION,
        responses=errors(422, write=True, body=True),
    )
    async def order_states(payload: StateOrder, service: ServiceDep) -> StatesRead:
        return await service.reorder_states(payload.states)

    @router.put(
        "/title",
        response_model=StatesRead,
        summary="Rename the state field",
        description=TITLE_DESCRIPTION,
        responses=errors(422, write=True, body=True),
    )
    async def rename_field(payload: StateTitle, service: ServiceDep) -> StatesRead:
        return await service.rename_state_field(payload.title)

    @router.put(
        "/{state}",
        response_model=StatesRead,
        summary="Change a state",
        description=UPDATE_DESCRIPTION,
        responses=errors(404, 422, write=True, body=True),
    )
    async def update_state(state: str, payload: StateUpdate, service: ServiceDep) -> StatesRead:
        return await service.update_state(
            state, payload.name, payload.tone, payload.default, payload.show_on_card, payload.hex
        )

    @router.delete(
        "/{state}",
        response_model=StatesRead,
        summary="Delete a state",
        description=DELETE_DESCRIPTION,
        responses=errors(404, 409, 422, write=True),
    )
    async def delete_state(state: str, service: ServiceDep) -> StatesRead:
        return await service.delete_state(state)

    return router
