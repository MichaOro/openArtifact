"""The small answers a page always asks first, written into its first HTML (``components/first_data.html``).

A page asks for a few small things the moment its script runs: the board its personal settings, states, labels, sort rules, lanes, what the lane
headers show and the artifact fields; a management page the tags of its pool; the guards page the guard schema, the guard actions and the lanes; the
General tab of Settings > Personal its values and its form. Each one used to cost a request that left after the page's script had run and came back
over the link before the page could draw. The server now reads them with the page and writes each as ``<script type="application/json"
data-first-get="/api/...">``; ``static/js/http.js`` hands a block to the first identical GET of the document, then removes the node.

Each block is the answer of its own route, made by the same function (``read_personal``, ``ArtifactService.states``, ``page_tags.service.pool``,
``read_form`` and so on), dumped the way the route's response model dumps it, so the page and the route cannot say different things
(``tests/test_first_data_in_the_document.py`` compares each one). Only what is small is here (about 3 KB gzip a page); the lists that grow (the
cards, the runs, the guards themselves) stay requests.

Safety: a block is written only for a request that is allowed to read the routes itself (a signed-in browser, the operator's token, or open mode:
``is_operator``; a managed token gets none), the page is ``no-store`` (ADR-194; a test asserts it), ``json_in_order`` writes the JSON safe for a script
element (``<``, ``>``, ``&``, ``'``, U+2028 and U+2029 escaped) and there is no secret value in any of these answers. A block that cannot be read
is left out, and the page asks for it as it always did.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from fastapi import Request
from jinja2.utils import htmlsafe_json_dumps
from markupsafe import Markup
from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.api.deps import FieldsDep, ServiceDep, SessionDep
from openartifact.api.forms import FormRead, read_form
from openartifact.api.graphs import list_graph_reads
from openartifact.api.rules import RuleSchemaRead, schema_data
from openartifact.api.settings import PersonalSettingsRead, read_personal
from openartifact.artifact_fields.schemas import ArtifactFieldsRead
from openartifact.artifact_fields.service import ArtifactFieldService
from openartifact.graph.schemas import GraphListRead
from openartifact.models import GraphKind
from openartifact.page_tags import listing
from openartifact.page_tags import service as page_tags
from openartifact.page_tags.schemas import Page, PageTagsRead
from openartifact.security import is_operator
from openartifact.tasks.schemas import (
    LabelsRead,
    LaneHeaderRead,
    LaneRead,
    SortRead,
    StatesRead,
)
from openartifact.tasks.service import ArtifactService

logger = logging.getLogger(__name__)


def json_in_order(value: Any) -> Markup:
    """``tojson`` without the sorting of keys (the template filter of the blocks). The keys keep the order of the route's answer: the page compares a
    block with a later answer as text, and takes the order of a choice it offers from it."""
    return htmlsafe_json_dumps(value, dumps=json.dumps)


@dataclass(frozen=True)
class Parts:
    """What a resolver may read from: the request, its database session and the two services the board's routes use."""

    request: Request
    session: AsyncSession
    service: ArtifactService
    fields: ArtifactFieldService


@dataclass(frozen=True)
class FirstGet:
    """One block: the URL the page asks for (the key the client finds it by), the value the route would answer and how the route dumps it."""

    url: str
    read: Callable[[Parts], Awaitable[Any]]
    model: Any = None
    exclude_none: bool = False


def dump(value: Any, model: Any, *, exclude_none: bool = False) -> Any:
    """``value`` as FastAPI writes it for a route with ``response_model=model`` (validated, then dumped by alias, as JSON)."""
    adapter = TypeAdapter(model)
    return adapter.dump_python(
        adapter.validate_python(value), mode="json", by_alias=True, exclude_none=exclude_none
    )


async def _lanes(parts: Parts) -> Any:
    return await parts.service.lanes()


async def _states(parts: Parts) -> Any:
    return await parts.service.states()


async def _labels(parts: Parts) -> Any:
    return await parts.service.labels()


async def _sort(parts: Parts) -> Any:
    return await parts.service.sort_rules()


async def _lane_header(parts: Parts) -> Any:
    return await parts.service.lane_header()


async def _artifact_fields(parts: Parts) -> Any:
    return await parts.fields.list_fields()


async def _personal(parts: Parts) -> Any:
    return await read_personal(parts.session)


async def _guard_schema(parts: Parts) -> Any:
    return schema_data("guard")


async def _guard_actions(parts: Parts) -> Any:
    return await list_graph_reads(
        parts.session, GraphKind.ACTION, "guard", listing.list_query(None, None, None, None)
    )


async def _personal_form(parts: Parts) -> Any:
    return await read_form(parts.request, parts.session, "personal")


def _tags(page: Page) -> FirstGet:
    async def read(parts: Parts) -> Any:
        return await page_tags.pool(parts.session, page)

    return FirstGet(f"/api/tags/{page.value}", read, PageTagsRead)


_PERSONAL = FirstGet("/api/settings/personal", _personal, PersonalSettingsRead)
_LANES = FirstGet("/api/lanes", _lanes, list[LaneRead])

PAGES: dict[str, tuple[FirstGet, ...]] = {
    "board": (
        _PERSONAL,
        FirstGet("/api/board/states", _states, StatesRead),
        FirstGet("/api/board/labels", _labels, LabelsRead),
        FirstGet("/api/board/sort", _sort, SortRead, exclude_none=True),
        _LANES,
        FirstGet("/api/board/lane-header", _lane_header, LaneHeaderRead),
        FirstGet("/api/artifact-fields", _artifact_fields, ArtifactFieldsRead),
    ),
    "guards": (
        _tags(Page.GUARDS),
        FirstGet("/api/rules/schemas/guard", _guard_schema, RuleSchemaRead),
        FirstGet("/api/actions?purpose=guard", _guard_actions, list[GraphListRead]),
        _LANES,
    ),
    "personal": (
        _PERSONAL,
        FirstGet("/api/forms/personal", _personal_form, FormRead, exclude_none=True),
    ),
    "pipelines": (_tags(Page.PIPELINES),),
    "actions": (_tags(Page.ACTIONS),),
}


async def read_first_data(
    request: Request, parts: Parts, gets: tuple[FirstGet, ...]
) -> dict[str, Any]:
    """The blocks of a page by URL, in order; one that cannot be read is left out (the page then asks for it)."""
    found: dict[str, Any] = {}
    for get in gets:
        try:
            found[get.url] = dump(await get.read(parts), get.model, exclude_none=get.exclude_none)
        except Exception:
            logger.warning(
                "first data: %s could not be read; the page asks for it", get.url, exc_info=True
            )
    return found


def first_data(page: str) -> Callable[..., Awaitable[None]]:
    """Dependency of a page that carries first data: put the blocks of ``page`` into ``request.state.first_data`` for the template."""

    async def load(
        request: Request,
        session: SessionDep,
        service: ServiceDep,
        fields: FieldsDep,
    ) -> None:
        request.state.first_data = {}
        if not is_operator(request.app.state.settings.api_token):
            return  # a managed token reads the routes as its own scope allows; its page asks
        parts = Parts(request, session, service, fields)
        request.state.first_data = await read_first_data(request, parts, PAGES[page])

    return load


def context_processor(request: Request) -> dict[str, Any]:
    """The blocks for the template (``first_data``, URL to value); empty on a page that did not load any."""
    return {"first_data": getattr(request.state, "first_data", None) or {}}
