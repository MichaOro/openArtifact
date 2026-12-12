"""The pool of tags of each management page and the tags its elements carry (card #633, ADR-176).

Every function works in the caller's session and transaction and never commits: a route or a service that changes an element sets its tags
in the same transaction as the rest of the change. A refusal is an :class:`~openartifact.exceptions.ArtifactError` with a plain message
(404 unknown tag, 409 name taken or a tag in use, 422 a rule).

**One truth:** the rows of ``page_tag_links``. ``graphs.tags`` (the JSON list the graph API has always returned, ADR-069) is kept equal to
them by this module and by no other code: :func:`assign` writes it, a rename or a deletion of a tag writes it for every graph that carries
the tag (without moving ``updated_at``: a change of the pool is no change of the element).
"""

from __future__ import annotations

import unicodedata
import uuid
from collections import defaultdict
from collections.abc import Sequence

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.orm.util import identity_key

from openartifact.exceptions import ArtifactError
from openartifact.models import Graph, GraphKind, PageTag, PageTagLink
from openartifact.page_tags.schemas import (
    MAX_PAGE_TAGS,
    MAX_TAG_LENGTH,
    MAX_TAGS,
    Page,
    PageTagDeleted,
    PageTagRead,
    PageTagsRead,
    tidy_name,
)

#: What an element of each page is called in a message (singular, plural).
_WORDS: dict[Page, tuple[str, str]] = {
    Page.AGENTS: ("agent", "agents"),
    Page.GUARDS: ("guard", "guards"),
    Page.PIPELINES: ("pipeline", "pipelines"),
    Page.ACTIONS: ("action", "actions"),
}


def page_of_graph(kind: GraphKind | str) -> Page:
    """The page of a pipeline or an action."""
    return Page.PIPELINES if str(getattr(kind, "value", kind)) == "pipeline" else Page.ACTIONS


def _column(page: Page) -> InstrumentedAttribute[str | None]:
    """The column of ``page_tag_links`` that names an element of the page."""
    if page == Page.AGENTS:
        return PageTagLink.agent_id
    if page == Page.GUARDS:
        return PageTagLink.guard_id
    return PageTagLink.graph_id


def _elements(page: Page, count: int) -> str:
    singular, plural = _WORDS[page]
    return f"{count} {singular if count == 1 else plural}"


def _clean_name(value: str) -> str:
    text = tidy_name(value)
    if not text:
        raise ArtifactError(422, "A tag needs a name")
    if len(text) > MAX_TAG_LENGTH:
        raise ArtifactError(422, f"A tag has at most {MAX_TAG_LENGTH} characters")
    if any(unicodedata.category(c).startswith("C") for c in text):
        raise ArtifactError(422, "A tag must not contain control characters")
    return text


async def _pool(session: AsyncSession, page: Page) -> list[PageTag]:
    rows = await session.scalars(select(PageTag).where(PageTag.page == page.value))
    return sorted(rows, key=lambda t: (t.name.casefold(), t.name, t.id))


def _pick(pool: Sequence[PageTag], value: str) -> PageTag | None:
    """The tag a name or an id stands for: the name as written, the id, then the name ignoring case (names are unique on a page)."""
    wanted = tidy_name(value)
    exact = next((t for t in pool if t.name == wanted), None)
    if exact is not None:
        return exact
    by_id = next((t for t in pool if t.id.casefold() == wanted.casefold()), None)
    if by_id is not None:
        return by_id
    return next((t for t in pool if t.name.casefold() == wanted.casefold()), None)


async def _find(session: AsyncSession, page: Page, ref: str) -> PageTag:
    found = _pick(await _pool(session, page), ref)
    if found is None:
        raise ArtifactError(404, f"There is no tag {tidy_name(ref)!r} on the {page.value} page")
    return found


async def _counts(session: AsyncSession, page: Page) -> dict[str, int]:
    rows = await session.execute(
        select(PageTagLink.tag_id, func.count())
        .join(PageTag, PageTag.id == PageTagLink.tag_id)
        .where(PageTag.page == page.value)
        .group_by(PageTagLink.tag_id)
    )
    return {tag_id: count for tag_id, count in rows.all()}


async def pool(session: AsyncSession, page: Page) -> PageTagsRead:
    """The tags of a page by name (ignoring case), each with how many elements carry it."""
    counts = await _counts(session, page)
    return PageTagsRead(
        page=page,
        tags=[
            PageTagRead(id=t.id, name=t.name, used_by=counts.get(t.id, 0), created_at=t.created_at)
            for t in await _pool(session, page)
        ],
    )


def _taken(pool: Sequence[PageTag], name: str, own_id: str | None = None) -> PageTag | None:
    return next((t for t in pool if t.name.casefold() == name.casefold() and t.id != own_id), None)


async def create(session: AsyncSession, page: Page, name: str) -> PageTag:
    """A new tag of the page: 1 to 32 characters, no control characters, a name no other tag of the page has (ignoring case, 409), at most
    500 on a page (422)."""
    text = _clean_name(name)
    tags = await _pool(session, page)
    if (other := _taken(tags, text)) is not None:
        raise ArtifactError(409, f"The {page.value} page has a tag {other.name!r} already")
    if len(tags) >= MAX_PAGE_TAGS:
        raise ArtifactError(422, f"A page holds at most {MAX_PAGE_TAGS} tags")
    tag = PageTag(id=str(uuid.uuid4()), page=page.value, name=text)
    session.add(tag)
    await session.flush()
    return tag


async def rename(session: AsyncSession, page: Page, ref: str, name: str) -> PageTag:
    """Give a tag (by name or id) a new name; the elements that carry it carry it under the new name (they point at its id). Another case of
    the same name is allowed; the name of another tag of the page is refused (409)."""
    tag = await _find(session, page, ref)
    text = _clean_name(name)
    if (other := _taken(await _pool(session, page), text, tag.id)) is not None:
        raise ArtifactError(409, f"The {page.value} page has a tag {other.name!r} already")
    if text != tag.name:
        tag.name = text
        await session.flush()
        await _mirror_tag(session, page, tag.id)
    return tag


async def remove(session: AsyncSession, page: Page, ref: str, *, confirm: bool) -> PageTagDeleted:
    """Delete a tag (by name or id). While elements carry it the answer is 409 with how many, unless ``confirm``: then it is taken off them
    and deleted. The answer is the pool as it is now and how many elements lost the tag."""
    tag = await _find(session, page, ref)
    used = (await _counts(session, page)).get(tag.id, 0)
    if used and not confirm:
        raise ArtifactError(
            409,
            f"The tag {tag.name!r} is on {_elements(page, used)}: send confirm=true to take it off them and delete it",
            code="tag_in_use",
            extra={"used_by": used},
        )
    graphs = await _graphs_with(session, page, tag.id)
    await session.execute(delete(PageTagLink).where(PageTagLink.tag_id == tag.id))
    await session.delete(tag)
    await session.flush()
    for graph_id in graphs:
        await _mirror_graph(session, graph_id)
    return PageTagDeleted(**(await pool(session, page)).model_dump(), removed_from=used)


async def resolve(session: AsyncSession, page: Page, names: Sequence[str]) -> list[PageTag]:
    """The tags of the page that ``names`` stand for (each a name, ignoring case), in the order given, without repeats. A name
    the page has no tag of is refused (422) with every such name."""
    tags = await _pool(session, page)
    found: list[PageTag] = []
    unknown: list[str] = []
    for name in names:
        wanted = tidy_name(name).casefold()
        tag = next((t for t in tags if t.name.casefold() == wanted), None)
        if tag is None:
            unknown.append(tidy_name(name))
        elif tag not in found:
            found.append(tag)
    if unknown:
        listed = ", ".join(repr(n) for n in unknown)
        word = "tag" if len(unknown) == 1 else "tags"
        raise ArtifactError(
            422,
            f"The {page.value} page has no {word} {listed}: a tag is chosen from the page's tags, make it there first",
            code="unknown_tag",
        )
    if len(found) > MAX_TAGS:
        raise ArtifactError(422, f"An element carries at most {MAX_TAGS} tags")
    return found


async def tags_of(
    session: AsyncSession, page: Page, element_ids: Sequence[str] | None = None
) -> dict[str, list[str]]:
    """The names of the tags each element of the page carries, in their order (``None``: every element of the page)."""
    column = _column(page)
    query = (
        select(column, PageTag.name)
        .join(PageTag, PageTag.id == PageTagLink.tag_id)
        .where(PageTag.page == page.value, column.is_not(None))
        .order_by(column, PageTagLink.position, PageTag.name)
    )
    if element_ids is not None:
        if not element_ids:
            return {}
        query = query.where(column.in_(list(element_ids)))
    found: dict[str, list[str]] = defaultdict(list)
    for element_id, name in (await session.execute(query)).all():
        if element_id is not None:
            found[element_id].append(name)
    return dict(found)


async def assign(
    session: AsyncSession, page: Page, element_id: str, names: Sequence[str]
) -> list[str]:
    """Set the tags an element carries to ``names`` (tags of the page, see :func:`resolve`), in that order; returns their names as the
    pool spells them. A pipeline or an action gets the same list in ``graphs.tags``."""
    tags = await resolve(session, page, names)
    column = _column(page)
    await session.execute(delete(PageTagLink).where(column == element_id))
    for position, tag in enumerate(tags):
        link = PageTagLink(id=str(uuid.uuid4()), tag_id=tag.id, position=position)
        setattr(link, column.key, element_id)
        session.add(link)
    await session.flush()
    spelt = [t.name for t in tags]
    if page in (Page.PIPELINES, Page.ACTIONS):
        graph = await session.get(Graph, element_id)
        if graph is not None and list(graph.tags or []) != spelt:
            graph.tags = spelt
            await session.flush()
    return spelt


async def _graphs_with(session: AsyncSession, page: Page, tag_id: str) -> list[str]:
    if page not in (Page.PIPELINES, Page.ACTIONS):
        return []
    rows = await session.scalars(
        select(PageTagLink.graph_id).where(
            PageTagLink.tag_id == tag_id, PageTagLink.graph_id.is_not(None)
        )
    )
    return [r for r in rows if r is not None]


async def _mirror_tag(session: AsyncSession, page: Page, tag_id: str) -> None:
    for graph_id in await _graphs_with(session, page, tag_id):
        await _mirror_graph(session, graph_id)


async def _mirror_graph(session: AsyncSession, graph_id: str) -> None:
    """Write ``graphs.tags`` of one graph from its links, leaving ``updated_at`` where it is (the column is named in the statement, so its
    ``onupdate`` does not apply). A graph loaded in this session gets the new list too."""
    rows = await session.execute(
        select(PageTag.name)
        .join(PageTagLink, PageTagLink.tag_id == PageTag.id)
        .where(PageTagLink.graph_id == graph_id)
        .order_by(PageTagLink.position, PageTag.name)
    )
    names = list(rows.scalars())
    await session.execute(
        update(Graph)
        .where(Graph.id == graph_id)
        .values(tags=names, updated_at=Graph.updated_at)
        .execution_options(synchronize_session=False)
    )
    loaded = session.sync_session.identity_map.get(identity_key(Graph, graph_id))
    if loaded is not None:
        set_committed_value(loaded, "tags", names)
