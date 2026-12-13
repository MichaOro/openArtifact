"""The filter and the order of the lists of the four management pages (card #633, ADR-176), one rule for all of them.

A list route reads its elements as before and hands them here with the request's ``tag``, ``status``, ``q`` and ``sort``:

- ``tag`` (repeatable): an element is kept only when it carries **every** tag given (AND, the owner's decision, like the filters of the
  archive); a name is compared ignoring case. A name the page has no tag of keeps nothing.
- ``status``: ``published`` keeps an element that has a published version equal to its draft; ``unpublished`` one that was never published
  or whose draft has changes since (:func:`is_published`). It is combined with the tags by AND as well.
- ``q``: the text is in the name, the description or a tag (ignoring case), as the pipelines and actions searched before, or in the
  page's own words (``words`` of :func:`apply`: the start of an agent's prompt, its provider and model; a guard's trigger and condition in
  the request's language), which the pages searched in the browser before (ADR-176 addendum 3).
- ``sort``: by name (``name`` A to Z, ``name_desc``), by creation (``created`` newest first, ``created_asc``), by the last change
  (``changed`` newest first, ``changed_asc``); a page may have its own (``used`` of guards, ``nodes`` of pipelines and actions). Without
  ``sort`` the list keeps the order it always had (agents and guards by name, pipelines and actions by the last change).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Literal, Protocol

from fastapi import Query

from openartifact.exceptions import ArtifactError
from openartifact.i18n import DEFAULT_LANGUAGE
from openartifact.page_tags.schemas import MAX_TAG_LENGTH, MAX_TAGS, tidy_name

Status = Literal["published", "unpublished"]


class ListSort(StrEnum):
    """The orders every management list has."""

    NAME = "name"
    NAME_DESC = "name_desc"
    CREATED = "created"
    CREATED_ASC = "created_asc"
    CHANGED = "changed"
    CHANGED_ASC = "changed_asc"


class GuardListSort(StrEnum):
    """The orders of the guards: every list's, and ``used`` (attached in the most places first)."""

    NAME = "name"
    NAME_DESC = "name_desc"
    CREATED = "created"
    CREATED_ASC = "created_asc"
    CHANGED = "changed"
    CHANGED_ASC = "changed_asc"
    USED = "used"


class GraphListSort(StrEnum):
    """The orders of the pipelines and the actions: every list's, and ``nodes`` (the most nodes first)."""

    NAME = "name"
    NAME_DESC = "name_desc"
    CREATED = "created"
    CREATED_ASC = "created_asc"
    CHANGED = "changed"
    CHANGED_ASC = "changed_asc"
    NODES = "nodes"


TAG_DESCRIPTION = (
    "Only the ones that carry every tag given (repeat the parameter for several: AND); a name is compared ignoring case. "
    f"At most {MAX_TAGS}, each at most {MAX_TAG_LENGTH} characters."
)
STATUS_DESCRIPTION = (
    "``published``: only the ones whose published version equals the draft; ``unpublished``: only the ones never published or with "
    "changes in the draft since. Combined with ``tag`` by AND."
)
Q_DESCRIPTION = (
    "Only the ones whose name, description or a tag contains this text (any case); agents also by the start of the user prompt, the "
    "provider and the model, guards also by what fires them and their condition in words (in the language of the request)."
)
SORT_DESCRIPTION = (
    "The order: ``name`` (A to Z), ``name_desc`` (Z to A), ``created`` (newest first), ``created_asc``, ``changed`` (the last "
    "changed first), ``changed_asc``{extra}. Left out: the order the list always had ({default})."
)

TagFilter = Annotated[list[str] | None, Query(description=TAG_DESCRIPTION)]
StatusFilter = Annotated[Status | None, Query(description=STATUS_DESCRIPTION)]
TextFilter = Annotated[str | None, Query(max_length=100, description=Q_DESCRIPTION)]


def sort_description(default: str, extra: str = "") -> str:
    return SORT_DESCRIPTION.format(default=default, extra=extra)


def is_published(published_number: int | None, draft_changed: bool) -> bool:
    """The status of an element of a management page: published while it has a published version and its draft equals it. Agents, guards,
    pipelines and actions all keep ``published_number`` and ``draft_changed``; an agent says ``draft_changed`` also while nothing is
    published, a guard and a graph do not, so the number decides that case for all four."""
    return published_number is not None and not draft_changed


@dataclass(frozen=True)
class ListQuery:
    """What a request asked of a list (see the module)."""

    tags: tuple[str, ...] = ()
    status: Status | None = None
    q: str | None = None
    sort: str | None = None
    #: The language of the request: the words of a page that are texts of the interface (a guard's condition) are searched in it.
    language: str = DEFAULT_LANGUAGE


def list_query(
    tag: Sequence[str] | None,
    status: Status | None,
    q: str | None,
    sort: StrEnum | str | None,
    language: str = DEFAULT_LANGUAGE,
) -> ListQuery:
    """The query of a request, with the tags tidied; more than 20 tags or a longer one is refused (422)."""
    tags: list[str] = []
    for value in tag or []:
        text = tidy_name(value)
        if len(text) > MAX_TAG_LENGTH:
            raise ArtifactError(422, f"A tag has at most {MAX_TAG_LENGTH} characters")
        if text and text.casefold() not in (t.casefold() for t in tags):
            tags.append(text)
    if len(tags) > MAX_TAGS:
        raise ArtifactError(422, f"Filter by at most {MAX_TAGS} tags")
    text = (q or "").strip()
    return ListQuery(
        tuple(tags),
        status,
        text or None,
        None if sort is None else str(getattr(sort, "value", sort)),
        language,
    )


class Listed(Protocol):
    """What the filter and the order read of an element of a list."""

    @property
    def id(self) -> str: ...
    @property
    def name(self) -> str: ...
    @property
    def tags(self) -> list[str]: ...
    @property
    def description(self) -> str: ...


def _text(item: Listed) -> Iterable[str]:
    yield item.name
    yield item.description or ""
    yield from item.tags


def apply[T: Listed](
    items: Sequence[T],
    query: ListQuery,
    *,
    published: Callable[[T], bool],
    sorts: dict[str, Callable[[T], Any]] | None = None,
    words: Callable[[T], Iterable[str | None]] | None = None,
) -> list[T]:
    """The items the query keeps, in its order. ``published`` says the status of an item; ``sorts`` adds a page's own orders (a key
    function, ascending; the name breaks a tie); ``words`` adds what the search ``q`` finds an item by besides its name, description and
    tags (read only while there is a search)."""
    kept = list(items)
    if query.tags:
        wanted = [t.casefold() for t in query.tags]
        kept = [i for i in kept if all(w in {t.casefold() for t in i.tags} for w in wanted)]
    if query.status is not None:
        want = query.status == "published"
        kept = [i for i in kept if published(i) == want]
    if query.q:
        needle = query.q.casefold()
        kept = [
            i
            for i in kept
            if any(needle in part.casefold() for part in _text(i))
            or (words is not None and any(needle in (part or "").casefold() for part in words(i)))
        ]
    return _sorted(kept, query.sort, sorts or {})


def _name_key(item: Listed) -> tuple[str, str, str]:
    return (item.name.casefold(), item.name, item.id)


def _sorted[T: Listed](
    items: list[T], sort: str | None, extra: dict[str, Callable[[T], Any]]
) -> list[T]:
    if sort is None:
        return items
    by_name = sorted(items, key=_name_key)
    if sort == "name":
        return by_name
    if sort == "name_desc":
        return sorted(items, key=_name_key, reverse=True)
    if sort in (
        "created",
        "changed",
    ):  # newest first; a tie keeps the order by name (the sort is stable)
        field = "created_at" if sort == "created" else "updated_at"
        return sorted(by_name, key=lambda i: getattr(i, field), reverse=True)
    if sort in ("created_asc", "changed_asc"):
        field = "created_at" if sort == "created_asc" else "updated_at"
        return sorted(by_name, key=lambda i: getattr(i, field))
    if sort in extra:
        return sorted(by_name, key=extra[sort])
    raise ArtifactError(422, f"Unknown order {sort!r}")


# ── the same filter for the tools (MCP and the assistant) ────────────────────


def tool_query(tags: Any = None, status: Any = None, sort: Any = None) -> ListQuery:
    """The query of a tool call: ``tags`` a list of tag names (every one must be carried, as ``tag`` of the routes), ``status`` and
    ``sort`` as the routes take them. A value of the wrong shape is refused (422) with what is expected."""
    if tags is None:
        names: list[str] = []
    elif isinstance(tags, str):
        names = [tags]
    elif isinstance(tags, list) and all(isinstance(t, str) for t in tags):
        names = list(tags)
    else:
        raise ArtifactError(422, "tags is a list of tag names")
    if status not in (None, "published", "unpublished"):
        raise ArtifactError(422, "status is published or unpublished")
    if sort is not None and not isinstance(sort, str):
        raise ArtifactError(422, "sort is the name of an order")
    return list_query(names, status, None, sort)


def tool_properties(sorts: type[StrEnum]) -> dict[str, Any]:
    """The JSON schema of ``tags``, ``status`` and ``sort`` of a list tool, with the orders of its page."""
    return {
        "tags": {
            "type": "array",
            "items": {"type": "string", "maxLength": MAX_TAG_LENGTH},
            "maxItems": MAX_TAGS,
            "description": "Only the ones that carry every one of these tags of the page (any case).",
        },
        "status": {
            "type": "string",
            "enum": ["published", "unpublished"],
            "description": "published: the published version equals the draft; unpublished: never published or the draft has changes.",
        },
        "sort": {
            "type": "string",
            "enum": [s.value for s in sorts],
            "description": "The order; left out: the order the list always had.",
        },
    }
