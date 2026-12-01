"""What the places that change a definition use to write the change log (ADR-126 addendum 1): the author of the request, the names that
changed, and the entry itself.

A site calls :func:`record_for` in the transaction of its change and :func:`announce` (from the recorder) after the commit. Only names go
into ``data``: of nodes, of fields, of settings, version numbers, never a value.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.changes import recorder
from openartifact.changes.schemas import ChangeRead
from openartifact.comments.schemas import Author
from openartifact.comments.service import author_of
from openartifact.events import EventBus


async def record_for(
    session: AsyncSession,
    object_type: str,
    object_id: str,
    kind: str,
    who: str | Author,
    data: dict[str, Any] | None = None,
) -> ChangeRead:
    """Write an entry for the request's author: ``who`` is the channel the request came in by (``user``, ``api``, ``mcp``; the author is then
    :func:`~openartifact.comments.service.author_of`) or an author already known. In the caller's transaction, not committed."""
    actor = who if isinstance(who, Author) else author_of(who)
    return await recorder.record(session, object_type, object_id, kind, actor, data)


def differing(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    """The keys whose value differs between two states (a key in only one of them counts), sorted: names only, never the values."""
    return sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))


class Entries:
    """The entries one change of a service writes: in its transaction with :meth:`add`, announced after its commit with :meth:`announce`.

    A service takes the author as an optional argument; without one (a caller that is no request, a test of the service alone) nothing is
    written, so the change log only ever holds what a request did.
    """

    def __init__(self, actor: Author | None) -> None:
        self._actor = actor
        self._written: list[ChangeRead] = []

    async def add(
        self,
        session: AsyncSession,
        object_type: str,
        object_id: str,
        kind: str,
        data: dict[str, Any] | None = None,
    ) -> None:
        """Write an entry in the caller's transaction (nothing without an author)."""
        if self._actor is not None:
            self._written.append(
                await record_for(session, object_type, object_id, kind, self._actor, data)
            )

    def announce(self, bus: EventBus) -> None:
        """Publish ``definition.changed`` for every entry written; call it after the commit."""
        for change in self._written:
            recorder.announce(bus, change)
