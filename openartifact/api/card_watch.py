"""Watching a card (ADR-149): ``/api/tasks/{ref}/watch`` for the browser and ``/api/v1/artifacts/{ref}/watch`` for the integration API.

The watch belongs to the acting person (ADR-131): a request that no person acts for (a managed token) is refused with 403. The routes only
read and set the watch; what happens to a watched card is told through ``notification.sent`` (ADR-143) and, with no page open, kept as
``GET /api/notifications/missed``.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from openartifact import card_watch, identity
from openartifact.api.contract import errors
from openartifact.exceptions import ArtifactError

WatchType = Literal[
    "run",
    "lane",
    "state",
    "title",
    "description",
    "labels",
    "parent",
    "comment",
    "field",
    "archived",
    "pinned",
    "guard",
]

NO_PERSON = "No person acts for this request: a card cannot be watched"

WATCH_DESCRIPTION = (
    "Whether the acting person watches the card, and for which ``types``. When something of a chosen type happens to a watched card, "
    "a notification is sent (``notification.sent``, the link leads to the card's history): ``run`` (an execution of the card ended), the kinds of "
    "the card's history ``lane``, ``state``, ``title``, ``description``, ``labels``, ``parent``, ``comment``, ``field``, ``archived`` (archived or "
    "taken out of the archive), ``pinned`` (pinned or unpinned) and ``guard`` (a guard acted). What the user does themselves in the browser tells "
    "nothing; agents, rules, pipelines, the API and MCP do. ``available`` lists the types, ``default`` the ones that are chosen when watching "
    "starts in the browser."
)
SET_DESCRIPTION = (
    "Watch the card for ``types`` (at least one; a second call changes the types). 422 for a type that does not exist and for none: to stop, "
    "delete the watch. While no page is connected, what happens to the card is kept (``GET /api/notifications/missed``) until it has been seen. "
    "403 when no person acts for the request (a managed token)."
)


class WatchWrite(BaseModel):
    """The types to be told about."""

    model_config = ConfigDict(extra="forbid")

    types: Annotated[list[WatchType], Field(min_length=1)]


class WatchRead(BaseModel):
    """Whether the card is watched, and for which types."""

    watching: bool
    types: list[WatchType]
    available: list[WatchType]
    default: list[WatchType]


def person_id() -> str:
    """The id of the acting person; 403 when nobody acts as a person."""
    person = identity.current()
    if person is None:
        raise ArtifactError(403, NO_PERSON)
    return person.id


PersonDep = Annotated[str, Depends(person_id)]


def _read(types: list[str] | None) -> WatchRead:
    return WatchRead.model_validate(
        {
            "watching": types is not None,
            "types": types or [],
            "available": list(card_watch.WATCH_TYPES),
            "default": list(card_watch.DEFAULT_TYPES),
        }
    )


def build_card_watch_router(prefix: str, tags: list[str | Enum]) -> APIRouter:
    """The routes under ``prefix`` (``{ref}``: the id or the number of the card)."""
    router = APIRouter(prefix=prefix, tags=tags)
    tag = "v1_" if "v1" in prefix or "artifacts" in prefix else ""

    def service(request: Request) -> card_watch.CardWatch:
        found: card_watch.CardWatch = request.app.state.card_watch
        return found

    @router.get(
        "/{ref}/watch",
        response_model=WatchRead,
        name=f"{tag}get_card_watch",
        summary="Read the watch of a card",
        description=WATCH_DESCRIPTION,
        responses=errors(403, 404, 422),
    )
    async def get_watch(ref: str, request: Request, person: PersonDep) -> WatchRead:
        return _read(await service(request).get(person, ref))

    @router.put(
        "/{ref}/watch",
        response_model=WatchRead,
        name=f"{tag}set_card_watch",
        summary="Watch a card",
        description=SET_DESCRIPTION,
        responses=errors(404, 422, write=True, body=True),
    )
    async def set_watch(
        ref: str, payload: WatchWrite, request: Request, person: PersonDep
    ) -> WatchRead:
        return _read(await service(request).watch(person, ref, list(payload.types)))

    @router.delete(
        "/{ref}/watch",
        status_code=204,
        name=f"{tag}delete_card_watch",
        summary="Stop watching a card",
        description="Stop watching the card. What was missed on it stays until it has been seen. Nothing happens when the card was not watched.",
        responses=errors(404, 422, write=True),
    )
    async def delete_watch(ref: str, request: Request, person: PersonDep) -> Response:
        await service(request).unwatch(person, ref)
        return Response(status_code=204)

    return router
