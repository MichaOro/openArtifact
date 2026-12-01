"""The change log route of a definition (ADR-124): ``GET /api/{pipelines|actions|guards|agents}/{id}/changes``. Read only.

The route is added to the router of each kind of object (:func:`add_changes_route`), so it has the same prefix, the same gating and the
same ``404`` for an unknown object as the routes beside it. The entries of a deleted object stay (no foreign key), so an id that no longer
names an object but still has entries is answered with them; an id that never existed has none and is a 404.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.api.contract import errors
from openartifact.api.deps import SessionDep
from openartifact.changes import service
from openartifact.changes.schemas import PAGE_DEFAULT, PAGE_MAX, ChangePage
from openartifact.exceptions import ArtifactError

DESCRIPTION = (
    "What changed on the definition and who did it, newest first, in pages: ``kind`` (what kind of change), ``actor_kind`` "
    "(``user``, ``api``, ``mcp``, ``run``, ``system`` or ``assistant``) and ``actor_name`` say who, ``data`` holds the names of "
    "the nodes and fields concerned, never values, secrets or long texts. At most 500 entries are kept per object. The entries of "
    "a deleted object stay. ``next`` is the ``before`` cursor of the next, older page."
)

#: Finds the id of the object a path names, or ``None`` when no such object exists (an agent is named by id or by name).
Resolver = Callable[[AsyncSession, str], Awaitable[str | None]]


def add_changes_route(
    router: APIRouter,
    object_type: str,
    parameter: str,
    resolve: Resolver,
    *,
    name: str,
    collection: str = "",
) -> None:
    """Add ``GET {collection}/{parameter}/changes`` for ``object_type`` to ``router`` (``collection``: the part of the path in front when the
    router's prefix does not end in it)."""

    async def list_changes(
        ref: str,
        session: SessionDep,
        limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = PAGE_DEFAULT,
        before: Annotated[str | None, Query(max_length=200)] = None,
    ) -> ChangePage:
        object_id = await resolve(session, ref)
        if object_id is None:
            if not await service.has_entries(session, object_type, ref):
                raise ArtifactError(404, f"{object_type.capitalize()} not found")
            object_id = ref
        return await service.page(session, object_type, object_id, limit, before)

    # the path parameter has the name the other routes of the object give it (``graph_id``); the function reads it as ``ref``
    list_changes.__annotations__["ref"] = Annotated[
        str, Path(alias=parameter, max_length=200, description=f"The {object_type}'s id.")
    ]
    router.add_api_route(
        f"{collection}/{{{parameter}}}/changes",
        list_changes,
        methods=["GET"],
        response_model=ChangePage,
        name=name,
        summary=f"List the changes of a {object_type}",
        description=DESCRIPTION,
        responses=errors(404, 422),
    )
