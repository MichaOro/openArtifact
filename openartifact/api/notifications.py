"""``POST /api/notifications`` and ``POST /api/v1/notifications``: send a short, temporary notification to the user.

The same route for the browser and for the integration API (a script, an agent through MCP's twin ``send_notification``). It publishes
the event ``notification.sent`` and stores nothing (``openartifact/notifications.py``): a page that is not open now never gets it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from openartifact.api.contract import GATED, errors
from openartifact.notifications import LINK_LIMIT, TEXT_LIMIT, Notifications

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

    return router
