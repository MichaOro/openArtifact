"""Which cards a list asks for and in which order (``GET /api/tasks``; the archive's filter, order and pages, ADR-180).

The filters are clauses of SQL, so a list of thousands of archived cards reads only the few columns it orders by and then the cards of ONE
page (``limit``/``offset``), never every card with its text. What SQL cannot say the way the archive always said it stays in Python, on those
few columns: the search (``q``) folds case like the browser did, also beyond ASCII, and reads the resolved first words of a text that holds a
reference; the orders are the same keys the list always sorted by (a stable sort over the board order, so a tie keeps the board's order).

    query = CardQuery(q="#12", from_lane="Done", state="Open", relation="no_parent", pipeline="none", archived_since=..., archived_until=...)
    matches_search(query.q, number, title, texts)  # the archive's search, as the browser did it (ADR-071 addendum 2, ADR-091)
    ordered(rows, sort, order, q)                  # the rows in the asked order, the card whose number is typed first
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

#: ``from_lane=deleted``: the cards whose lane was deleted after they were archived (their ``archived_from_status`` names no lane).
LANE_GONE = "deleted"
#: ``pipeline=none``: the cards that have no pipeline.
NO_PIPELINE = "none"
#: ``relation``: the card has a parent, has none, or is the parent of at least one card (on the board or in the archive).
RELATIONS = ("has_parent", "no_parent", "has_children")
#: The orders of ``sort``; the order each has without ``order``: the archive's time, the creation and the number newest (highest) first, the
#: title A to Z.
SORTS = ("archived_at", "title", "created_at", "number")
DEFAULT_ORDER = {"archived_at": "desc", "title": "asc", "created_at": "desc", "number": "desc"}

#: ``lanes=expanded``: only the cards of the lanes the board shows open.
EXPANDED = "expanded"

_HASHED = re.compile(r"#([0-9]+)")
_DIGITS = re.compile(r"[0-9]+")


@dataclass(frozen=True)
class CardQuery:
    """The filters of a card list besides ``archived``, ``parent``, ``label`` and ``open_questions`` (which the list had before). Every one
    that is given narrows the list (AND). Names are resolved by the service: a lane, a state and a pipeline by name or id."""

    q: str | None = None
    from_lane: str | None = None
    state: str | None = None
    relation: str | None = None
    pipeline: str | None = None
    stage: str | None = None
    archived_since: datetime | None = None
    archived_until: datetime | None = None
    #: ``expanded``: only the cards of the lanes that are not folded (the board's first load).
    lanes: str | None = None
    #: Only the cards of this lane, by its id (the lane a folded lane is opened to).
    lane: str | None = None

    @property
    def search(self) -> str:
        """The typed search, trimmed (empty: no search)."""
        return (self.q or "").strip()


def stored_utc(moment: datetime) -> datetime:
    """A moment as the database keeps it: UTC without a zone. A moment without a zone is taken as UTC (as every time of the API)."""
    return moment.astimezone(UTC).replace(tzinfo=None) if moment.tzinfo else moment


def matches_search(query: str, number: int | None, title: str, texts: Iterable[str]) -> bool:
    """Whether a card stays for a typed search, as the archive's search always did it in the browser (``archive-model.js``):

    - ``#123`` is the card with exactly that number (a card that only mentions "#123" in its text does not stay);
    - plain digits (``123``) are the card with that number and the cards whose TITLE contains the digits (the board's rule, ADR-091), never
      the text;
    - anything else is looked for, case ignored, in "#number title text" as one line: the number, the title and the text.

    ``texts`` are the texts the card is read with: the body, and for a body that holds a reference also its resolved first words (what the
    browser had as ``preview``); the card stays when one of them holds the words."""
    typed = query.strip()
    if not typed:
        return True
    hashed = _HASHED.fullmatch(typed)
    if hashed:
        return number == int(hashed.group(1))
    if _DIGITS.fullmatch(typed):
        return number == int(typed) or typed in (title or "")
    wanted = typed.lower()
    return any(wanted in f"#{number} {title} {text}".lower() for text in texts)


def reads_text(query: str) -> bool:
    """Whether a search reads the text of a card: a search of a number (``#12``, ``12``) reads the number and the title only."""
    typed = query.strip()
    return bool(typed) and not _HASHED.fullmatch(typed) and not _DIGITS.fullmatch(typed)


def number_first(query: str, number: int | None) -> int:
    """The place of a card for a search of plain digits: 0 for the card with that number, 1 for every other (lower comes first)."""
    typed = query.strip()
    return 0 if _DIGITS.fullmatch(typed) and number == int(typed) else 1


class Listed(Protocol):
    """What the order reads of a card (a card, or a row of a few of its columns)."""

    @property
    def number(self) -> int | None: ...

    @property
    def title(self) -> str: ...

    @property
    def archived_at(self) -> datetime | None: ...

    @property
    def created_at(self) -> datetime: ...


def ordered[T: Listed](
    rows: Sequence[T], sort: str | None, order: str | None, q: str = ""
) -> list[T]:
    """The rows (in board order) in the asked order. Python's sort is stable, so cards that tie keep the board's order, in both directions.

    ``archived_at`` (the archive's default, newest first) and ``title`` (A to Z) are sorted as they always were; ``created_at`` and
    ``number`` are newest (highest) first without ``order``. Without ``sort`` the board order stays. A search of plain digits puts the card
    with that number first (the archive's rank)."""
    out = list(rows)
    descending = (order or DEFAULT_ORDER.get(sort or "", "asc")) == "desc"
    if sort == "archived_at":
        out.sort(
            key=lambda t: (t.archived_at is None, t.archived_at or datetime.min), reverse=descending
        )
    elif sort == "title":
        out.sort(key=lambda t: t.title.lower(), reverse=descending)
    elif sort == "created_at":
        out.sort(key=lambda t: t.created_at, reverse=descending)
    elif sort == "number":
        out.sort(key=lambda t: t.number or 0, reverse=descending)
    if q.strip():
        out.sort(key=lambda t: number_first(q, t.number))
    return out


def page[T](rows: Sequence[T], limit: int | None, offset: int) -> list[T]:
    """One page of the rows (``limit`` ``None``: all from ``offset``)."""
    return list(rows[offset : offset + limit] if limit is not None else rows[offset:])
