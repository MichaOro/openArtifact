"""``POST /api/notifications`` and ``POST /api/v1/notifications``: send a short, temporary notification to the user.

The same route for the browser and for the integration API (a script, an agent through MCP's twin ``send_notification``). It publishes
the event ``notification.sent`` and stores nothing (``openartifact/notifications.py``): a page that is not open now never gets it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from openartifact.api.card_watch import PersonDep, WatchType
from openartifact.api.contract import GATED, errors
from openartifact.notifications import LINK_LIMIT, TEXT_LIMIT, Notifications
from openartifact.schemas_common import UtcDateTime

SEND_DESCRIPTION = (
    "Send a short notification that every open page of the browser shows for a moment (bottom right, with the colour and symbol of its "
    "``type``). It is only temporary: nothing is stored, a page that is not open now never gets it and a reload does not show it again. "
    f"``text`` is plain text, at most {TEXT_LIMIT} characters (a longer one is cut). ``link`` is optional: a path of the application "
    f"(``/executions``, at most {LINK_LIMIT} characters) that a click on the box opens; an address outside the application is refused with "
    "422, as is another ``type``. A notification never needs a secret: do not put one in the text. Publishes ``notification.sent``."
)


class NotificationWrite(BaseModel):
    """A notification to send."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["error", "success", "warning", "info"]
    text: Annotated[str, Field(min_length=1)]
    link: str | None = None


MISSED_DESCRIPTION = (
    "What happened to the cards the acting person watches while no page was connected, grouped by card, the card with the newest first "
    "(``number``, ``count``, ``types``, ``last_at``). It is the only thing about notifications that is kept (ADR-149): the card, the type, the "
    "time and a short hint, never a text of a card or a comment; at most 200 entries per person, the oldest drop, and an entry stays until it "
    "has been seen (``POST /api/notifications/missed/seen``). ``total`` is the number of entries. 403 when no person acts for the request."
)
SEEN_DESCRIPTION = (
    "The acting person has seen what was missed: forget it. With ``numbers`` only the entries of those cards, without it all of them. "
    "Answers how many entries were forgotten."
)


class MissedCardRead(BaseModel):
    """What was missed on one card."""

    number: int
    count: int
    types: list[WatchType]
    last_at: UtcDateTime


class MissedRead(BaseModel):
    """What was missed, grouped by card."""

    total: int
    cards: list[MissedCardRead]


class MissedSeen(BaseModel):
    """Which cards were seen; none given means all."""

    model_config = ConfigDict(extra="forbid")

    numbers: Annotated[list[int] | None, Field(max_length=500)] = None


class MissedSeenRead(BaseModel):
    """How many entries were forgotten."""

    forgotten: int


async def missed_for(card_watch: Any, person: str) -> MissedRead:
    """The answer of ``GET /api/notifications/missed``, also what the first HTML of a page carries (``web/shell_state.py``)."""
    cards = await card_watch.missed(person)
    return MissedRead(
        total=sum(card.count for card in cards),
        cards=[
            MissedCardRead(
                number=card.number, count=card.count, types=card.types, last_at=card.last_at
            )
            for card in cards
        ],
    )


class NotificationRead(BaseModel):
    """What was sent: the event's data."""

    type: Literal["error", "success", "warning", "info"]
    kind: str
    params: dict[str, Any]
    text: str
    link: str | None
    at: str


def build_notifications_router(
    prefix: str, tags: Sequence[str], dependencies: Sequence[Any] = ()
) -> APIRouter:
    router = APIRouter(
        prefix=f"{prefix}/notifications",
        tags=list(tags),
        dependencies=list(dependencies),
        responses=GATED,
    )
    tag = "v1_" if "v1" in prefix else ""

    @router.post(
        "",
        response_model=NotificationRead,
        name=f"{tag}send_notification",
        summary="Send a notification",
        description=SEND_DESCRIPTION,
        responses=errors(422, write=True, body=True),
    )
    async def send_notification(payload: NotificationWrite, request: Request) -> NotificationRead:
        try:
            sent = Notifications(request.app.state.event_bus).send(
                payload.type, payload.text, link=payload.link
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return NotificationRead(**sent.data())

    @router.get(
        "/missed",
        response_model=MissedRead,
        name=f"{tag}get_missed_notifications",
        summary="Read what was missed on watched cards",
        description=MISSED_DESCRIPTION,
        responses=errors(403),
    )
    async def get_missed(request: Request, person: PersonDep) -> MissedRead:
        return await missed_for(request.app.state.card_watch, person)

    @router.post(
        "/missed/seen",
        response_model=MissedSeenRead,
        name=f"{tag}see_missed_notifications",
        summary="Acknowledge what was missed",
        description=SEEN_DESCRIPTION,
        responses=errors(422, write=True, body=True),
    )
    async def see_missed(
        request: Request, person: PersonDep, payload: MissedSeen | None = None
    ) -> MissedSeenRead:
        numbers = payload.numbers if payload else None
        forgotten = await request.app.state.card_watch.seen(person, numbers)
        return MissedSeenRead(forgotten=forgotten)

    return router
