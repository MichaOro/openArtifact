"""The tags of the management pages (card #633, ADR-176): ``/api/tags/{page}`` for the web page and ``/api/v1/tags/{page}`` for integrations.

``page`` is ``agents``, ``guards``, ``pipelines`` or ``actions``: each page has its own pool, the same name on two pages is two tags. A tag
in a path is named by its name or its id. Which tags an element carries is set on the element (``tags`` of creating and changing an agent, a
guard, a pipeline or an action), from the tags of its page, not here.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated

from fastapi import APIRouter, Query, status

from openartifact.api.contract import GATED, errors
from openartifact.api.deps import SessionDep
from openartifact.page_tags import service
from openartifact.page_tags.schemas import (
    MAX_PAGE_TAGS,
    MAX_TAG_LENGTH,
    MAX_TAGS,
    Page,
    PageTagDeleted,
    PageTagsRead,
    PageTagWrite,
)

__all__ = ["build_page_tags_router"]

NAME_RULES = (
    f"The name is trimmed (inner spaces made one), 1 to {MAX_TAG_LENGTH} characters without control characters (else 422), and differs from "
    "the names of the page's other tags ignoring case (else 409)."
)
LIST_DESCRIPTION = (
    "The tags of one management page (``agents``, ``guards``, ``pipelines``, ``actions``) by name: ``id`` (never changes, survives a "
    "rename), ``name``, ``used_by`` (how many elements of the page carry it) and ``created_at``; ``max_tags`` is how many the page may hold "
    f"({MAX_PAGE_TAGS}). A tag belongs to one page only. An element carries at most {MAX_TAGS} of them, set by the element's ``tags``."
)
CREATE_DESCRIPTION = f"Add a tag to the page. {NAME_RULES} At most {MAX_PAGE_TAGS} on a page (422). Returns the page's tags."
UPDATE_DESCRIPTION = f"Rename a tag (by its name or id). {NAME_RULES} The elements that carry it carry it under the new name. Returns the page's tags."
DELETE_DESCRIPTION = (
    "Delete a tag (by its name or id). While elements carry it the answer is 409 with ``used_by`` (how many) unless ``confirm=true``: then "
    "it is taken off them and deleted. Returns the page's tags and ``removed_from`` (how many elements lost it)."
)


def build_page_tags_router(
    prefix: str, tags: list[str | Enum], *, gated: bool = False
) -> APIRouter:
    """The tag routes under ``{prefix}/tags``; ``gated`` adds the contract's error responses of the web page's own routes."""
    router = APIRouter(prefix=f"{prefix}/tags", tags=tags, responses=GATED if gated else None)
    name = "" if gated else "v1_"

    @router.get(
        "/{page}",
        response_model=PageTagsRead,
        name=f"{name}list_page_tags",
        summary="List the tags of a management page",
        description=LIST_DESCRIPTION,
        responses=errors(422),
    )
    async def list_page_tags(page: Page, session: SessionDep) -> PageTagsRead:
        return await service.pool(session, page)

    @router.post(
        "/{page}",
        response_model=PageTagsRead,
        status_code=status.HTTP_201_CREATED,
        name=f"{name}create_page_tag",
        summary="Add a tag to a management page",
        description=CREATE_DESCRIPTION,
        responses=errors(409, 422, write=True, body=True),
    )
    async def create_page_tag(
        page: Page, payload: PageTagWrite, session: SessionDep
    ) -> PageTagsRead:
        await service.create(session, page, payload.name)
        await session.commit()
        return await service.pool(session, page)

    @router.patch(
        "/{page}/{tag}",
        response_model=PageTagsRead,
        name=f"{name}rename_page_tag",
        summary="Rename a tag of a management page",
        description=UPDATE_DESCRIPTION,
        responses=errors(404, 409, 422, write=True, body=True),
    )
    async def rename_page_tag(
        page: Page, tag: str, payload: PageTagWrite, session: SessionDep
    ) -> PageTagsRead:
        await service.rename(session, page, tag, payload.name)
        await session.commit()
        return await service.pool(session, page)

    @router.delete(
        "/{page}/{tag}",
        response_model=PageTagDeleted,
        name=f"{name}delete_page_tag",
        summary="Delete a tag of a management page",
        description=DELETE_DESCRIPTION,
        responses=errors(404, 409, 422, write=True),
    )
    async def delete_page_tag(
        page: Page,
        tag: str,
        session: SessionDep,
        confirm: Annotated[
            bool, Query(description="Take the tag off the elements that carry it and delete it.")
        ] = False,
    ) -> PageTagDeleted:
        answer = await service.remove(session, page, tag, confirm=confirm)
        await session.commit()
        return answer

    return router
