"""Notifications: the one place through which the application tells the user something short while they work elsewhere.

A notification is only temporary. It is one event of the bus (``notification.sent``) that every open page of the browser shows for a while
and that nothing keeps: there is no table, no history and no replay, so a page that is not open when it is sent never gets it and a
reloaded page does not show it again. Where the application already logs what happened (the log of an execution, the history of a card)
that stays the place to read the details.

An event carries the ``type`` (``error``, ``success``, ``warning`` or ``info``: a colour and a symbol on the page), a ``kind`` with its
``params`` (the page builds the text from them in its own language: ``execution.failed`` with the number of the card), a finished English
``text`` (the fallback, and the text of a message that was sent freely) and an optional ``link``: a path of the application the box opens.
The text is plain text, cut to :data:`TEXT_LIMIT` characters; the page shows it as text, never as markup. A notification never carries a
secret, and no text of a card or of a comment: what an ending execution says is the number of the card and nothing else.

Sending never fails the caller that is busy with something else: :meth:`Notifications.execution_ended` and
:meth:`Notifications.rule_executed` swallow every error.

The action *Notify* of the rules (the rules of a lane and of the board, the retention rules and the guards) sends one notification per execution
of a rule, always a ``success`` that says which rule was executed and leads to what it concerned; it tells nothing of what the rule did.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from openartifact import i18n
from openartifact.events import EventBus

logger = logging.getLogger(__name__)

#: The name of the event on the bus and on the stream of ``GET /api/events``.
EVENT = "notification.sent"
TYPES = ("error", "success", "warning", "info")
#: The longest text, in characters; a longer one is cut.
TEXT_LIMIT = 200
LINK_LIMIT = 500
#: The page an ending execution leads to (the overview of the executions).
EXECUTIONS_LINK = "/executions"
#: What the firing of a guard with the consequence *Notify* says in its ``detail`` when the user was told: the ending of the run is then not told again.
NOTIFIED = "notified"

#: What a path of the application may hold: no space, no control character, no backslash (a browser reads ``/\host`` as ``//host``).
_LINK = re.compile(r"/[^\s\\\x00-\x1f\x7f]*")

#: The statuses that end an execution -> (type, kind, the word of the English text).
_ENDINGS = {
    "done": ("success", "execution.done", "successful"),
    "failed": ("error", "execution.failed", "failed"),
    "stopped": ("warning", "execution.stopped", "stopped"),
}


def clean_link(link: object) -> str:
    """``link`` when it is a path of the application (``/executions``); :class:`ValueError` otherwise. Never an address outside the
    application: it has to start with one ``/`` (not ``//``), and ``http:``, ``javascript:`` and the like are no path."""
    if (
        not isinstance(link, str)
        or not 0 < len(link) <= LINK_LIMIT
        or link.startswith("//")
        or not _LINK.fullmatch(link)
    ):
        raise ValueError(
            f"The link must be a path of the application that starts with one / (at most {LINK_LIMIT} characters, no spaces)"
        )
    return link


@dataclass(frozen=True)
class Notification:
    """One notification as the event carries it."""

    type: str
    text: str
    kind: str = "message"
    params: dict[str, Any] = field(default_factory=dict)
    link: str | None = None
    at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def data(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "kind": self.kind,
            "params": self.params,
            "text": self.text,
            "link": self.link,
            "at": self.at.isoformat().replace("+00:00", "Z"),
        }


class Notifications:
    """Sends notifications on the bus of the application. It holds nothing but the bus."""

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus

    def send(
        self,
        type: str,
        text: str,
        *,
        kind: str = "message",
        params: dict[str, Any] | None = None,
        link: str | None = None,
    ) -> Notification:
        """Publish a notification. :class:`ValueError` (its message says which part) for a type that does not exist, a text that is empty
        and a link that is not a path of the application; a longer text is cut to :data:`TEXT_LIMIT`."""
        if not isinstance(type, str) or type not in TYPES:
            raise ValueError(f"The type must be one of: {', '.join(TYPES)}")
        text = str(text).strip()[:TEXT_LIMIT].strip()
        if not text:
            raise ValueError("The text must not be empty")
        notification = Notification(
            type=type,
            text=text,
            kind=kind,
            params=dict(params or {}),
            link=None if link is None else clean_link(link),
        )
        self._bus.publish(EVENT, notification.data())
        return notification

    def execution_ended(
        self,
        status: str,
        number: int | None,
        execution_id: str,
        *,
        link: str = EXECUTIONS_LINK,
    ) -> None:
        """An execution ended with ``status`` (``done``, ``failed`` or ``stopped``): tell the user the number of its card and nothing else
        about it. The box leads to ``link``: the executions, or the history of the card when the user watches it (ADR-149). Any error is
        swallowed (logged at debug): a notification must never fail or delay the run it is about."""
        try:
            ending = _ENDINGS.get(str(status))
            if ending is None or number is None:
                return
            kind_type, kind, word = ending
            self.send(
                kind_type,
                f"Execution #{number} {word}",
                kind=kind,
                params={"number": number, "execution_id": execution_id},
                link=link,
            )
        except Exception:
            logger.debug("The notification of an ended execution was not sent", exc_info=True)

    def rule_executed(self, name: str | None, position: int, *, link: str) -> bool:
        """A rule with the action *Notify* was executed: one ``success`` that names it and leads to ``link``. A rule without a name is called what
        the list of rules calls it (*Rule N*, ``position`` counted from one in its list), so the box says what the list says. Nothing of what the
        rule did and nothing of the card is in it. Any error is swallowed (logged at debug): a rule never fails because it could not tell. Returns
        whether the notification was sent."""
        try:
            given = (name or "").strip()
            if given:
                self.send(
                    "success",
                    f'Rule "{given}" was executed',
                    kind="rule.executed",
                    params={"name": given},
                    link=link,
                )
            else:
                self.send(
                    "success",
                    f"{i18n.t('components.rule_set.rule', number=position)} was executed",
                    kind="rule.executed_unnamed",
                    params={"number": position},
                    link=link,
                )
            return True
        except Exception:
            logger.debug("The notification of an executed rule was not sent", exc_info=True)
            return False
