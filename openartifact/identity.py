"""Who is the acting person: the seam between how a request got in and whose settings and name it works under (ADR-131, add. 17).

Authentication is decided by the gates of ``security.py`` (an API token, a session cookie, a managed token). That is unchanged. What this
module adds is one question the application asks once per request, after the gate let it in: *who is the acting person?* The answer is an
:class:`ActingPerson` (a stable id and a display name), kept in a context variable for the request. It is the key of the personal settings
(``personal_settings.py``) and the one place a name for "the person" comes from.

The question is answered in this module and nowhere else, by :func:`default_resolver`: the single operator, whatever way in (the environment
token, a browser session, no token at all), is the person :data:`OPERATOR`; what is no person (a managed token: an integration, an external
agent, MCP) is nobody. It is a seam internal to distribution 0, not a slot of the registry.

The resolver never decides whether a request may come in, only whom it acts as: a resolver that fails, answers something else than a person
or an id outside :data:`PERSON_ID` leaves the request without a person (logged), which grants nothing and refuses writing personal settings.
"""

from __future__ import annotations

import inspect
import logging
import re
from collections.abc import Awaitable, Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

#: What an id of a person looks like: it becomes a part of a key in ``app_settings`` (one segment, no dot), so it is short and plain.
PERSON_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,23}$")


@dataclass(frozen=True)
class ActingPerson:
    """A person: ``id`` is stable (it never changes, it is stored), ``name`` is what is shown."""

    id: str
    name: str

    def __post_init__(self) -> None:
        if not PERSON_ID.match(self.id):
            raise ValueError(
                f"{self.id!r} is no id of a person (letters, digits, '-' and '_'; at most 24)"
            )
        if not self.name.strip():
            raise ValueError("a person has a name")


#: The one operator of distribution 0: the person of the environment token, of a signed-in browser and of an open installation.
OPERATOR = ActingPerson("owner", "Owner")


@dataclass(frozen=True)
class Evidence:
    """What the gate found out about the request that let it in, for the resolver to read.

    ``access`` is how it got in (``admin``, ``session``, ``managed``, ``open``), ``token_name`` the name of a managed token, ``subject`` the
    subject of a single sign-on session, ``headers`` the request headers (lower case names; they carry credentials, the resolver is trusted
    with them)."""

    access: str | None
    token_name: str | None = None
    subject: str | None = None
    headers: Mapping[str, str] = field(default_factory=dict)


Resolver = Callable[[Evidence], "Awaitable[ActingPerson | None] | ActingPerson | None"]


def default_resolver(evidence: Evidence) -> ActingPerson | None:
    """The resolver of distribution 0: one operator for every way in that is a person; a managed token is no person."""
    return OPERATOR if evidence.access in ("admin", "session", "open") else None


#: The person of the current request; ``None``: nobody acts as a person (a managed token, or a request before the gate).
acting_person: ContextVar[ActingPerson | None] = ContextVar("acting_person", default=None)


def current() -> ActingPerson | None:
    """The acting person of the current request, if there is one."""
    return acting_person.get()


def current_or_operator() -> ActingPerson:
    """The acting person, else the operator: for what is read where no person acts (a run, a task of the background, an integration)."""
    return acting_person.get() or OPERATOR


async def resolve(evidence: Evidence) -> ActingPerson | None:
    """Ask the default resolver who acts and check the answer."""
    try:
        answer: Any = default_resolver(evidence)
        if inspect.isawaitable(answer):
            answer = await answer
    except Exception:
        logger.exception("the identity resolver failed: no person acts for this request")
        return None
    if answer is None or isinstance(answer, ActingPerson):
        return answer  # ActingPerson checked its id when it was made
    logger.error(
        "the identity resolver answered %s, not a person: no person acts", type(answer).__name__
    )
    return None
