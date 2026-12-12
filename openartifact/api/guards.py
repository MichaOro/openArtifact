"""Guards (ADR-060): ``/api/guards`` (the library of definitions) and ``/api/guard-attachments`` (where they watch)
for the editor, the same under ``/api/v1`` for integrations; the editor also gets a preview, the integrations the
heartbeat of a running execution."""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.api.changes import add_changes_route
from openartifact.api.contract import errors
from openartifact.api.deps import get_engine
from openartifact.comments.service import author_of
from openartifact.engine.runner import RunEngine
from openartifact.guards.schemas import (
    AttachmentCreate,
    AttachmentRead,
    GuardDefinitionCreate,
    GuardDefinitionRead,
    GuardDefinitionUpdate,
    GuardEnabled,
    GuardInputs,
    GuardPreview,
    GuardVersionDetail,
    GuardVersionRead,
    HeartbeatRead,
    HeartbeatWrite,
    PreviewRequest,
    PublishedGuard,
)
from openartifact.guards.service import GuardService
from openartifact.i18n.web import language_for
from openartifact.models import GuardDefinition
from openartifact.page_tags import listing

DESCRIPTION = (
    "A guard definition (the library) says what a guard is; it watches nothing until it is attached to a scope "
    "(``/guard-attachments``). ``scope_types``: the kinds of scope it may be attached to (``pipeline``, ``stage``, "
    "``action``, ``definition``, ``node``). ``trigger``: ``event`` (``events``: ``enter``, ``pass``, ``error``, ``leave``, ``fail``; the flow "
    "waits for the guard) or ``interval`` (``every_seconds`` at least the minimum interval, ``for_seconds``: the "
    "condition must hold that long, ``cooldown_seconds``: quiet after firing). ``when``: a condition tree of the "
    "``guard`` schema (``GET /api/rules/schemas/guard``: ``runs``, ``elapsed``, ``idle``, ``errors``, ``passes``, "
    "``guard.runs``, ``last_status``, ``cost``, ``var.NAME``). ``consequence``: ``pause``, ``abort``, ``continue`` or "
    "``run_action`` (the guard's own action, ``action_id``; ending at On Fail of its Output does the ``fallback``) or ``handover`` (ADR-110: the run "
    "is paused and the person is asked on the card whether to go on, yes or no) or ``notify`` (ADR-145: one success notification that names the guard and "
    "leads to the execution; the run goes on, and the notification of the ending of that run is not sent a second time; a dry run sends none). ``escalation``: steps ``from_firing`` k on, every ``every_runs`` rounds "
    "or ``every_seconds``. ``fire``: ``every`` (default: every time its condition holds and the escalation allows) or ``once`` "
    "(only the first time in a run: a run that is continued after an answer is a new run). A guard cannot watch a guard (422). A definition has a draft (the fields here, what a change "
    "saves) and published versions (``published_version``; ``draft_changed``: the draft differs): only the published "
    "version is in effect, on every place it is attached to (``used_by``), for runs that start after the publication; "
    "a run keeps the version it started with. A definition that was never published watches nothing. Switching an "
    "attachment on or off is not part of a version and acts at once."
)
ATTACH_DESCRIPTION = (
    "An attachment puts a guard definition on a scope and switches it on or off there. The graph that holds the scope "
    "is ``graph_id`` (``pipeline_id`` is the same thing under its old name): a pipeline holds ``pipeline`` "
    "(``scope_id`` may be left out), ``stage`` and ``action`` scopes (a node of it); an action definition holds "
    "``definition`` (the whole action, wherever it is used; ``scope_id`` may be left out) and ``node`` (one execution "
    "node of it, a kind whose ``guardable`` is true in ``GET /api/node-types``). 422 when the definition may not watch "
    "that kind of scope (its ``scope_types``), the graph cannot hold it or the scope is not part of the graph; 409 when "
    "it is attached there already. An attachment goes with its graph and with its node. List: ``?pipeline_id=`` is any "
    "graph that holds scopes; ``inner=true`` adds the attachments inside the action definitions the pipeline's action "
    "nodes use. ``input_values``: what the place gives the inputs of the guard's action (ADR-177), see "
    "``PUT /guard-attachments/{id}/inputs``; optional when attaching."
)
INPUTS_DESCRIPTION = (
    'Replaces what this place gives the inputs of the guard\'s action: ``{"input_values": {NAME: text}}`` (``{}`` clears it), the shape '
    "of an action node's ``input_values``: the inputs are those the action's Trigger declares, in the version of the action that runs "
    "(``runs_action_id`` of the guard, ``GET /api/actions/{id}/contract``); each text is up to the content length (100,000 characters unless raised in Settings > Personal > Execution, Content length) and may hold references "
    "(``${card.*}``, ``${var.*}``, ``${now}``, ``${node:NAME.output}``; a node written by its name is stored by its id). ``${input.*}`` and "
    "``${loop.*}`` only on a ``node`` scope (the inputs and loop of the action that runs). A reference to a node that does not exist is "
    "stored (the check of the holder reports it). Refused with 422 (one sentence): a guard that runs no action that takes inputs, a "
    "name the action does not declare, a ``${secret:...}``, ``${input.*}`` or ``${loop.*}`` on another scope, more than 30 inputs or a "
    "longer text. Like attaching it acts at once and is no version: a run uses the mapping it started with. Logged on the guard and "
    "on the holder with the names of the changed inputs, never the texts."
)


def get_guards(request: Request) -> GuardService:
    service: GuardService = request.app.state.guards
    return service


GuardsDep = Annotated[GuardService, Depends(get_guards)]
EngineDep = Annotated[RunEngine, Depends(get_engine)]


def build_guards_router(prefix: str, tags: list[str | Enum], *, editor: bool) -> APIRouter:
    """The guard routes under ``{prefix}/guards`` and ``{prefix}/guard-attachments``; ``editor`` adds the preview."""
    router = APIRouter(prefix=prefix, tags=tags)
    name = "" if editor else "v1_"
    via = "user" if editor else "api"

    @router.get(
        "/guards",
        response_model=list[GuardDefinitionRead],
        name=f"{name}list_guards",
        summary="List the guard library",
        description=DESCRIPTION
        + " With ``pipeline_id`` (a pipeline or an action definition): only the guards attached to that graph, with "
        "their attachments there; ``inner=true`` adds those attached inside the action definitions the pipeline uses. "
        "``tag`` (every one given), ``status`` and ``q`` filter and ``sort`` orders the list as on every management page (ADR-176).",
        responses=errors(422),
    )
    async def list_guards(
        request: Request,
        service: GuardsDep,
        pipeline_id: Annotated[str | None, Query(max_length=36)] = None,
        inner: bool = False,
        q: listing.TextFilter = None,
        tag: listing.TagFilter = None,
        status_: Annotated[
            listing.Status | None, Query(alias="status", description=listing.STATUS_DESCRIPTION)
        ] = None,
        sort: Annotated[
            listing.GuardListSort | None,
            Query(
                description=listing.sort_description(
                    "by name", ", ``used`` (attached in the most places first)"
                )
            ),
        ] = None,
    ) -> list[GuardDefinitionRead]:
        return await service.list(
            pipeline_id,
            inner=inner,
            filters=listing.list_query(tag, status_, q, sort, language_for(request)),
        )

    @router.post(
        "/guards",
        response_model=GuardDefinitionRead,
        status_code=status.HTTP_201_CREATED,
        name=f"{name}create_guard",
        summary="Create a guard definition",
        description=DESCRIPTION
        + " ``tags`` (optional): tags of the guards page (``GET /api/tags/guards``; an unknown one is refused with 422).",
        responses=errors(422, write=True, body=True),
    )
    async def create_guard(
        payload: GuardDefinitionCreate, service: GuardsDep
    ) -> GuardDefinitionRead:
        return await service.create(payload, author_of(via))

    if editor:

        @router.post(
            "/guards/preview",
            response_model=GuardPreview,
            summary="Which running scopes a guard would fire on now",
            description=(
                "Evaluates a condition over the facts of every running scope the definition (``guard_id``) is "
                "attached to (no trigger, escalation or cap is applied and nothing is fired). Without ``guard_id`` "
                "nothing runs that it watches."
            ),
            responses=errors(422, write=True, body=True),
        )
        async def preview_guard(
            payload: PreviewRequest, service: GuardsDep, engine: EngineDep
        ) -> GuardPreview:
            running, matches = 0, []
            if payload.guard_id:
                when = payload.when.model_dump(mode="json")
                for place in await service.attachments_of(payload.guard_id):
                    count, found = engine.preview_guard(
                        {
                            "id": place.id,
                            "scope_type": place.scope_type,
                            "scope_id": place.scope_id,
                            "when": when,
                        }
                    )
                    running += count
                    matches += found
            return GuardPreview(running_scopes=running, matching=len(matches), matches=matches)

    @router.get(
        "/guards/{guard_id}",
        response_model=GuardDefinitionRead,
        name=f"{name}get_guard",
        summary="Get a guard definition",
        responses=errors(404, 422),
    )
    async def get_guard(guard_id: str, service: GuardsDep) -> GuardDefinitionRead:
        return await service.get(guard_id)

    @router.patch(
        "/guards/{guard_id}",
        response_model=GuardDefinitionRead,
        name=f"{name}update_guard",
        summary="Change a guard definition",
        description=DESCRIPTION
        + " A field that is left out keeps its value. Narrowing ``scope_types`` below where it is attached is "
        "refused (422). ``tags``: all the tags it carries from now on, tags of the guards page (``GET /api/tags/guards``; an "
        "unknown one is refused with 422); they are not part of the draft or of a version.",
        responses=errors(404, 422, write=True, body=True),
    )
    async def update_guard(
        guard_id: str, payload: GuardDefinitionUpdate, service: GuardsDep
    ) -> GuardDefinitionRead:
        return await service.update(guard_id, payload, author_of(via))

    @router.get(
        "/guards/{guard_id}/versions",
        response_model=list[GuardVersionRead],
        name=f"{name}list_guard_versions",
        summary="List the published versions of a guard definition",
        description="Newest first (``current``: the one executions use; ``source_number``: a version made by publishing an "
        "earlier one again). A definition that was never published has none and watches nothing.",
        responses=errors(404, 422),
    )
    async def list_guard_versions(guard_id: str, service: GuardsDep) -> list[GuardVersionRead]:
        return await service.versions(guard_id)

    @router.get(
        "/guards/{guard_id}/versions/{number}",
        response_model=GuardVersionDetail,
        name=f"{name}get_guard_version",
        summary="Get one published version of a guard definition",
        description="What the version held (``guard``: name, description, scope types, trigger, ``when``, consequence, "
        "fallback, escalation, ``action_id``), to show it read-only.",
        responses=errors(404, 422),
    )
    async def get_guard_version(
        guard_id: str, number: int, service: GuardsDep
    ) -> GuardVersionDetail:
        return await service.version(guard_id, number)

    @router.post(
        "/guards/{guard_id}/publish",
        response_model=PublishedGuard,
        name=f"{name}publish_guard",
        summary="Publish the draft of a guard definition",
        description="Makes the draft a new version; runs that start from now on use it. 409 when the draft equals the "
        "published version; 422 when a guard that runs an action has none.",
        responses=errors(404, 409, 422, write=True),
    )
    async def publish_guard(guard_id: str, service: GuardsDep) -> PublishedGuard:
        return await service.publish(guard_id, via, author_of(via))

    @router.post(
        "/guards/{guard_id}/versions/{number}/republish",
        response_model=PublishedGuard,
        name=f"{name}republish_guard",
        summary="Publish an earlier version of a guard definition again",
        description="A new version with the content of that one (a rollback); the history stays and the draft is not touched. "
        "409 when it is the published one already.",
        responses=errors(404, 409, 422, write=True),
    )
    async def republish_guard(guard_id: str, number: int, service: GuardsDep) -> PublishedGuard:
        return await service.republish(guard_id, number, via, author_of(via))

    @router.post(
        "/guards/{guard_id}/draft/discard",
        response_model=GuardDefinitionRead,
        name=f"{name}discard_guard_draft",
        summary="Throw the changes of a guard's draft away",
        description="The draft becomes the published version again. 409 while nothing is published and while the draft equals "
        "the published version; 422 when that version's scope types no longer cover where the guard is attached.",
        responses=errors(404, 409, 422, write=True),
    )
    async def discard_guard_draft(guard_id: str, service: GuardsDep) -> GuardDefinitionRead:
        return await service.discard_draft(guard_id, author_of(via))

    @router.delete(
        "/guards/{guard_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        name=f"{name}delete_guard",
        summary="Delete a guard definition",
        description="Refused with 409 while it is attached anywhere. Its own action stays (an action definition).",
        responses=errors(404, 409, 422, write=True),
    )
    async def delete_guard(guard_id: str, service: GuardsDep) -> Response:
        await service.delete(guard_id, author_of(via))
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get(
        "/guard-attachments",
        response_model=list[AttachmentRead],
        name=f"{name}list_guard_attachments",
        summary="List where guards are attached",
        description=ATTACH_DESCRIPTION,
        responses=errors(422),
    )
    async def list_attachments(
        service: GuardsDep,
        pipeline_id: Annotated[str | None, Query(max_length=36)] = None,
        inner: bool = False,
    ) -> list[AttachmentRead]:
        return await service.attachments(pipeline_id, inner=inner)

    @router.post(
        "/guard-attachments",
        response_model=AttachmentRead,
        status_code=status.HTTP_201_CREATED,
        name=f"{name}attach_guard",
        summary="Attach a guard to a pipeline, stage, action, action definition or node",
        description=ATTACH_DESCRIPTION,
        responses=errors(404, 409, 422, write=True, body=True),
    )
    async def attach_guard(payload: AttachmentCreate, service: GuardsDep) -> AttachmentRead:
        return await service.attach(payload, author_of(via))

    @router.get(
        "/guard-attachments/{attachment_id}",
        response_model=AttachmentRead,
        name=f"{name}get_guard_attachment",
        summary="Get a guard attachment",
        responses=errors(404, 422),
    )
    async def get_attachment(attachment_id: str, service: GuardsDep) -> AttachmentRead:
        return await service.attachment(attachment_id)

    @router.put(
        "/guard-attachments/{attachment_id}/enabled",
        response_model=AttachmentRead,
        name=f"{name}set_guard_enabled",
        summary="Switch a guard on or off where it is attached",
        description="Off acts on running executions at once (the guard no longer fires there); on acts on the next start.",
        responses=errors(404, 422, write=True, body=True),
    )
    async def set_guard_enabled(
        attachment_id: str, payload: GuardEnabled, service: GuardsDep
    ) -> AttachmentRead:
        return await service.set_enabled(attachment_id, payload.enabled, author_of(via))

    @router.put(
        "/guard-attachments/{attachment_id}/inputs",
        response_model=AttachmentRead,
        name=f"{name}set_guard_inputs",
        summary="Map the inputs of a guard's action where it is attached",
        description=INPUTS_DESCRIPTION,
        responses=errors(404, 422, write=True, body=True),
    )
    async def set_guard_inputs(
        attachment_id: str, payload: GuardInputs, service: GuardsDep
    ) -> AttachmentRead:
        return await service.set_inputs(attachment_id, payload.input_values, author_of(via))

    @router.delete(
        "/guard-attachments/{attachment_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        name=f"{name}detach_guard",
        summary="Detach a guard",
        description="The guard no longer watches that scope; its definition stays in the library.",
        responses=errors(404, 422, write=True),
    )
    async def detach_guard(attachment_id: str, service: GuardsDep) -> Response:
        await service.detach(attachment_id, author_of(via))
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    if editor:  # the change log is read in the editor, not through the integration API (ADR-126)

        async def _guard_id(session: AsyncSession, guard_id: str) -> str | None:
            guard = await session.get(GuardDefinition, guard_id)
            return guard.id if guard is not None else None

        add_changes_route(
            router, "guard", "guard_id", _guard_id, name="list_guard_changes", collection="/guards"
        )

    return router


def build_heartbeat_router(prefix: str, tags: list[str | Enum]) -> APIRouter:
    router = APIRouter(prefix=prefix, tags=tags)

    @router.post(
        "/executions/{execution_id}/heartbeat",
        response_model=HeartbeatRead,
        summary="Say that a running execution still makes progress",
        description=(
            "Restarts the stall clock of a running execution (the ``idle`` fact of its guards), with an optional short "
            "``note`` (200 characters). Recorded in the execution's guard state (the last one and a count), not in the "
            "activity. 404: no such execution; 409: it is not running; 429: closer than the minimum spacing."
        ),
        responses=errors(404, 409, 422, 429, write=True, body=True),
    )
    async def heartbeat(
        execution_id: str, payload: HeartbeatWrite, engine: EngineDep
    ) -> dict[str, Any]:
        return await engine.heartbeat(execution_id, payload.note)

    return router
