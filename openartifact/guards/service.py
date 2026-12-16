"""Guards as stored (ADR-060): the library of guard definitions and their attachments.

A **definition** is what a guard is: its trigger, condition, escalation, consequence, fallback and its own action (for
``run_action``, an ordinary action definition edited in the action editor; a definition saved with ``run_action`` and
no action gets an empty one). It may be attached to the scope types it lists. An **attachment** puts a definition on a
pipeline, one of its stages or one of its actions, or on an action definition (the whole action, or one execution node
of it), and is switched on or off there; the graph that holds the scope is the attachment's ``graph_id``. A definition has a draft (its own
columns, what the editor saves) and published versions (``guards/versions.py``, ADR-081): only a published version is in effect, and an
execution freezes it when it starts, so a later change or publication does not reach a running execution. A definition that was never
published watches nothing. Switching an attachment on or off is not part of a version: off acts on running executions at once. A
definition cannot be deleted while it is attached anywhere (409).
Every change publishes ``guards.changed`` (``{"guard_id"}`` and, for an attachment, ``{"graph_id"}``).
"""

from __future__ import annotations

import builtins
import json
import re
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.changes.sites import Entries, differing
from openartifact.comments.schemas import Author
from openartifact.database import SessionOpener
from openartifact.engine.snapshot import definition_data, input_values_of
from openartifact.events import EventBus
from openartifact.exceptions import ArtifactError
from openartifact.graph import readable_references
from openartifact.graph.contract import contract_of, mapping_findings
from openartifact.graph.node_types import SettingError, kind_of, node_type
from openartifact.graph.repository import GraphRepository
from openartifact.guards import search_words
from openartifact.guards import versions as guard_versions
from openartifact.guards.schemas import (
    DEFINITION_SCOPES,
    PIPELINE_SCOPES,
    SCOPES,
    AttachmentCreate,
    AttachmentRead,
    GuardDefinitionCreate,
    GuardDefinitionRead,
    GuardDefinitionWrite,
    GuardGroup,
    GuardPlaceFinding,
    GuardVersionDetail,
    GuardVersionRead,
    PublishedGuard,
)
from openartifact.models import (
    Graph,
    GraphKind,
    GraphNode,
    GuardAttachment,
    GuardDefinition,
    GuardVersion,
    Lane,
    NodeKind,
)
from openartifact.page_tags import listing
from openartifact.page_tags import service as page_tags
from openartifact.page_tags.listing import ListQuery
from openartifact.page_tags.schemas import Page
from openartifact.tasks import lanes as lane_rules
from openartifact.tasks.lanes import LaneError

MAX_GUARDS_PER_PIPELINE = 100  # per graph that holds scopes
MAX_DEFINITIONS = 1000


def _input_values_setting() -> Any:
    """The setting an action node maps the inputs of what it runs with (``action.yaml``, read from the running registry): the mapping of an
    attachment is checked by the same rules (input names, at most 30, texts of up to 100,000 characters, no token in plain text; ADR-177)."""
    return next(s for s in node_type(NodeKind.ACTION).settings if s.key == "input_values")


#: A value of the action that runs (its inputs, its loop): only a guard on a node of an action can map one (ADR-177, 5.6).
_RUN_VALUE = re.compile(r"\$\{(?:input|loop)\.[^}\r\n]{0,80}\}?")


#: What names a graph or a node: ``(holder id) -> (name, kind)``, ``(node id) -> name`` and ``(guard id) -> published number``.
Names = tuple[dict[str, tuple[str, str]], dict[str, str], dict[str, int | None]]
NO_NAMES: Names = ({}, {}, {})


def read_attachment(row: GuardAttachment, name: str, names: Names = NO_NAMES) -> AttachmentRead:
    graphs, nodes, published = names
    holder_name, holder_kind = graphs.get(row.graph_id, ("", "action"))
    if row.scope_type in ("pipeline", "definition"):
        scope_name = holder_name
    else:
        scope_name = nodes.get(row.scope_id, "")
    return AttachmentRead(
        id=row.id,
        guard_id=row.guard_id,
        name=name,
        graph_id=row.graph_id,
        pipeline_id=row.graph_id if row.scope_type in PIPELINE_SCOPES else None,
        holder_kind="pipeline" if row.scope_type in PIPELINE_SCOPES else holder_kind,
        holder_name=holder_name,
        scope_type=row.scope_type,
        scope_id=row.scope_id,
        scope_name=scope_name,
        enabled=row.enabled,
        guard_published=published.get(row.guard_id, 1) is not None,
        created_at=row.created_at,
        input_values=input_values_of(row),
    )


async def names_of(session: AsyncSession, rows: Sequence[GuardAttachment]) -> Names:
    """The names of the graphs that hold the attachments and of the nodes they watch (two queries for any number)."""
    graph_ids = {r.graph_id for r in rows}
    node_ids = {r.scope_id for r in rows if r.scope_type not in ("pipeline", "definition")}
    graphs = (
        {
            g.id: (g.name, g.kind.value if hasattr(g.kind, "value") else str(g.kind))
            for g in await session.scalars(select(Graph).where(Graph.id.in_(graph_ids)))
        }
        if graph_ids
        else {}
    )
    nodes = (
        {
            n.id: n.name
            for n in await session.scalars(select(GraphNode).where(GraphNode.id.in_(node_ids)))
        }
        if node_ids
        else {}
    )
    guard_ids = {r.guard_id for r in rows}
    published: dict[str, int | None] = (
        {
            gid: number
            for gid, number in (
                await session.execute(
                    select(GuardDefinition.id, GuardDefinition.published_number).where(
                        GuardDefinition.id.in_(guard_ids)
                    )
                )
            ).all()
        }
        if guard_ids
        else {}
    )
    return graphs, nodes, published


async def fingerprints(session: AsyncSession) -> dict[tuple[str, int], str]:
    """The fingerprint of every published version, ``{(guard id, number): hash}`` (one query, for ``draft_changed`` of a list)."""
    found = await session.execute(
        select(GuardVersion.guard_id, GuardVersion.number, GuardVersion.fingerprint)
    )
    return {(gid, number): digest for gid, number, digest in found.all()}


def _runs(content: Mapping[str, Any]) -> str | None:
    """The action a guard of this content runs: its ``action_id`` when its consequence is ``run_action``, else ``None``."""
    action_id = content.get("action_id")
    return str(action_id) if content.get("consequence") == "run_action" and action_id else None


async def _published_contents(
    session: AsyncSession, guard_ids: Sequence[str] | None = None
) -> dict[str, dict[str, Any]]:
    """The content of the published version of each published guard (``{guard id: content}``, one query; ``guard_ids`` narrows it); a
    content that cannot be read is ``{}``."""
    query = select(GuardVersion.guard_id, GuardVersion.content).join(
        GuardDefinition,
        (GuardDefinition.id == GuardVersion.guard_id)
        & (GuardDefinition.published_number == GuardVersion.number),
    )
    if guard_ids is not None:
        query = query.where(GuardVersion.guard_id.in_(list(guard_ids)))
    found: dict[str, dict[str, Any]] = {}
    for guard_id, content in (await session.execute(query)).all():
        try:
            parsed = json.loads(content)
        except ValueError:
            parsed = {}
        found[guard_id] = parsed if isinstance(parsed, dict) else {}
    return found


async def runs_actions(
    session: AsyncSession, guard_ids: Sequence[str] | None = None
) -> dict[str, str | None]:
    """The action each **published** guard runs where it is attached (``{guard id: action id or None}``, one query; ``guard_ids``
    narrows it), read from its published version: the places map the inputs of that action, not of the draft's (ADR-177)."""
    return {
        guard_id: _runs(content)
        for guard_id, content in (await _published_contents(session, guard_ids)).items()
    }


async def published_fallbacks(
    session: AsyncSession, guard_ids: Sequence[str] | None = None
) -> dict[str, str]:
    """What each **published** guard does when its action fails where it is attached (``{guard id: fallback}``, one query): the fallback of
    its published version, which a run freezes, read as the monitor reads it (``pause`` when the version names none). ADR-177 §5.8."""
    return {
        guard_id: str(content.get("fallback") or "pause")
        for guard_id, content in (await _published_contents(session, guard_ids)).items()
    }


def runs_action_of(row: GuardDefinition, runs: Mapping[str, str | None]) -> str | None:
    """The action ``row`` runs where it is attached: its published version's (``runs``, :func:`runs_actions`), or the draft's while it was
    never published."""
    if row.published_number is None:
        return _runs({"consequence": row.consequence, "action_id": row.action_id})
    return runs.get(row.id)


#: How a place is named in a finding, by its scope (ADR-177 §5.4: "Guard G at stage S of pipeline P").
_PLACE_WORDS = {
    "pipeline": "Guard '{guard}' on pipeline '{holder}'",
    "stage": "Guard '{guard}' at stage '{scope}' of pipeline '{holder}'",
    "action": "Guard '{guard}' at action '{scope}' of pipeline '{holder}'",
    "definition": "Guard '{guard}' on action '{holder}'",
    "node": "Guard '{guard}' at node '{scope}' of action '{holder}'",
}


def place_of(attachment: AttachmentRead) -> str:
    """The place of an attachment in words, for a finding: the guard, the scope it watches and the graph that holds it."""
    words = _PLACE_WORDS.get(attachment.scope_type, _PLACE_WORDS["pipeline"])
    return words.format(
        guard=attachment.name, scope=attachment.scope_name, holder=attachment.holder_name
    )


async def _declared_inputs(session: AsyncSession, action_id: str | None) -> builtins.list[Any]:
    """The inputs the version of ``action_id`` that runs declares (``graph/contract.py``); ``[]`` for no action or one that is gone."""
    contract = await contract_of(session, action_id) if action_id else None
    return builtins.list((contract or {}).get("inputs") or [])


async def places_running(session: AsyncSession, action_id: str) -> builtins.list[dict[str, Any]]:
    """Every place where a guard is attached whose places map the inputs of ``action_id`` (``runs_action_id``: its published version's, a
    never published guard's draft's), switched on or off: ``{"where": words, "input_values": {...}}``. What publishing the action warns about
    (``graph/contract.consumer_findings``, ADR-177 §5.4). Reads only."""
    runs = await runs_actions(session)
    guards = [
        row
        for row in await session.scalars(select(GuardDefinition).order_by(GuardDefinition.name))
        if runs_action_of(row, runs) == action_id
    ]
    found: builtins.list[dict[str, Any]] = []
    for guard in guards:
        rows = await GuardService._attachments_of(session, guard.id)
        names = await names_of(session, rows)
        for row in rows:
            place = read_attachment(row, guard.name, names)
            found.append({"where": place_of(place), "input_values": place.input_values})
    return found


async def places_held(session: AsyncSession, graph_id: str) -> builtins.list[dict[str, Any]]:
    """The places a run of ``graph_id`` would watch with a guard (switched on, of a published guard, as ``engine/snapshot.freeze_guards``
    takes them), each with what the holder's check needs (``graph/preflight.py``, ADR-177 §5.4): ``id``, ``guard`` (its name), ``scope_type``,
    ``scope_id``, ``input_values``, and the action the published version runs (``action_id``, ``action`` its name, ``inputs`` the inputs the
    version of that action that runs declares; ``[]`` when it runs none). Reads only."""
    rows = builtins.list(
        await session.scalars(
            select(GuardAttachment)
            .where(GuardAttachment.graph_id == graph_id, GuardAttachment.enabled.is_(True))
            .order_by(GuardAttachment.created_at, GuardAttachment.id)
        )
    )
    if not rows:
        return []
    guards = {
        g.id: g
        for g in await session.scalars(
            select(GuardDefinition).where(
                GuardDefinition.id.in_({r.guard_id for r in rows}),
                GuardDefinition.published_number.is_not(None),
            )
        )
    }
    runs = await runs_actions(session, builtins.list(guards))
    found: builtins.list[dict[str, Any]] = []
    for row in rows:
        guard = guards.get(row.guard_id)
        if guard is None:
            continue  # a guard never published watches nothing (ADR-081)
        action_id = runs.get(guard.id)
        action = await session.get(Graph, action_id) if action_id else None
        found.append(
            {
                "id": row.id,
                "guard": guard.name,
                "scope_type": row.scope_type,
                "scope_id": row.scope_id,
                "input_values": input_values_of(row),
                "action_id": action_id,
                "action": action.name if action is not None else "",
                "inputs": await _declared_inputs(session, action_id) if action else [],
            }
        )
    return found


def read(
    row: GuardDefinition,
    attachments: Sequence[GuardAttachment],
    names: Names = NO_NAMES,
    stored: dict[tuple[str, int], str] | None = None,
    tags: Sequence[str] = (),
    runs: Mapping[str, str | None] | None = None,
    fallbacks: Mapping[str, str] | None = None,
) -> GuardDefinitionRead:
    """The definition as the editor sees it (its draft) with where it is attached; ``stored`` (``fingerprints``) tells whether the
    draft differs from the published version; ``tags`` are the tags it carries (ADR-176); ``runs`` (:func:`runs_actions`) the action its
    published version runs and ``fallbacks`` (:func:`published_fallbacks`) what that version does when its action fails (ADR-177)."""
    changed = False
    if row.published_number is not None and stored is not None:
        digest = stored.get((row.id, row.published_number))
        changed = digest is not None and digest != guard_versions.fingerprint(
            guard_versions.content_of(row)
        )
    return GuardDefinitionRead.model_validate(
        {
            **definition_data(row),
            "used_by": len(attachments),
            "attachments": [read_attachment(a, row.name, names) for a in attachments],
            "runs_action_id": runs_action_of(row, runs or {}),
            "published_fallback": (
                (fallbacks or {}).get(row.id) if row.published_number is not None else None
            ),
            "published_version": row.published_number,
            "draft_changed": changed,
            "tags": list(tags),
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }
    )


_LOGGED = (
    "name",
    "description",
    "consequence",
    "fallback",
    "fire",
    "action_id",
    "scope_types",
    "trigger",
    "condition",
    "escalation",
)


def _state(row: GuardDefinition) -> dict[str, Any]:
    """The fields of a definition a change is told by (the stored texts, to be compared, never stored in the log)."""
    return {name: getattr(row, name) for name in _LOGGED}


def _field(column: str) -> str:
    """The name of a field as the API calls it (``when`` is stored as ``condition``)."""
    return "when" if column == "condition" else column


async def _tags(session: AsyncSession, guard_id: str) -> builtins.list[str]:
    """The tags a definition carries (ADR-176)."""
    return (await page_tags.tags_of(session, Page.GUARDS, [guard_id])).get(guard_id, [])


class GuardService:
    """The guard library and its attachments, for every way in (browser, ``/api/v1``, MCP)."""

    def __init__(self, session: SessionOpener, bus: EventBus, min_interval_seconds: float) -> None:
        self._session = session
        self._bus = bus
        self.min_interval_seconds = min_interval_seconds

    # ── definitions ──────────────────────────────────────────────────

    async def holders(self, graph_id: str, *, inner: bool = False) -> builtins.list[str]:
        """The graphs whose attachments belong to ``graph_id``: itself and, with ``inner``, the action definitions its
        action nodes use (the guards that sit inside those actions, which the editor mirrors on the action's card)."""
        ids = [graph_id]
        if inner:
            async with self._session() as session:
                used = await session.scalars(
                    select(GraphNode.definition_id)
                    .where(
                        GraphNode.graph_id == graph_id,
                        GraphNode.kind == NodeKind.ACTION,
                        GraphNode.definition_id.is_not(None),
                    )
                    .distinct()
                )
                ids += [i for i in used if i]
        return ids

    async def list(
        self,
        pipeline_id: str | None = None,
        *,
        inner: bool = False,
        filters: ListQuery | None = None,
    ) -> builtins.list[GuardDefinitionRead]:
        """Every definition with its attachments; with ``pipeline_id`` (any graph that holds scopes) only the ones
        attached to that graph, with their attachments there; with ``inner`` also those attached inside the action
        definitions the graph's action nodes use. ``filters`` filters and orders them as every management list does (ADR-176)."""
        holders = await self.holders(pipeline_id, inner=inner) if pipeline_id is not None else None
        async with self._session() as session:
            query = select(GuardAttachment).order_by(GuardAttachment.created_at, GuardAttachment.id)
            if holders is not None:
                query = query.where(GuardAttachment.graph_id.in_(holders))
            attachments = builtins.list(await session.scalars(query))
            names = await names_of(session, attachments)
            by_guard: dict[str, builtins.list[GuardAttachment]] = defaultdict(builtins.list)
            for attachment in attachments:
                by_guard[attachment.guard_id].append(attachment)
            rows = await session.scalars(
                select(GuardDefinition).order_by(GuardDefinition.name, GuardDefinition.id)
            )
            stored = await fingerprints(session)
            tags = await page_tags.tags_of(session, Page.GUARDS)
            runs = await runs_actions(session)
            fallbacks = await published_fallbacks(session)
            reads = [
                read(
                    row,
                    by_guard.get(row.id, []),
                    names,
                    stored,
                    tags.get(row.id, []),
                    runs,
                    fallbacks,
                )
                for row in rows
                if holders is None or row.id in by_guard
            ]
            # the titles of the lanes a condition names ("Artifacts in lane Review"), by the lane's id; read only for a search
            lanes: dict[str, str] = {}
            if filters is not None and filters.q:
                for key, lane_uuid, title in (
                    await session.execute(select(Lane.key, Lane.uuid, Lane.title))
                ).tuples():
                    lanes[key] = lanes[lane_uuid] = title
        if filters is None:
            return reads
        return listing.apply(
            reads,
            filters,
            published=lambda g: listing.is_published(g.published_version, g.draft_changed),
            sorts={"used": lambda g: -g.used_by},
            # what the page showed and searched of a guard: its trigger and its condition in words (ADR-176 addendum 3)
            words=lambda g: [search_words.summary_line(g, filters.language, lanes)],
        )

    async def get(self, guard_id: str) -> GuardDefinitionRead:
        async with self._session() as session:
            row = await self._row(session, guard_id)
            attachments = await self._attachments_of(session, row.id)
            return read(
                row,
                attachments,
                await names_of(session, attachments),
                await fingerprints(session),
                await _tags(session, row.id),
                await runs_actions(session, [row.id]),
                await published_fallbacks(session, [row.id]),
            )

    async def create(
        self, data: GuardDefinitionCreate, actor: Author | None = None
    ) -> GuardDefinitionRead:
        """A new definition: a draft that watches nothing until it is published (ADR-081)."""
        async with self._session() as session:
            count = await session.scalar(select(func.count()).select_from(GuardDefinition))
            if (count or 0) >= MAX_DEFINITIONS:
                raise ArtifactError(422, f"The library holds at most {MAX_DEFINITIONS} guards")
            row = GuardDefinition(id=str(uuid.uuid4()), name=data.name)
            await self._lanes_by_id(session, data)
            self._apply(row, data)
            await self._check(session, row, [])
            if row.consequence == "run_action" and row.action_id is None:
                row.action_id = (await self._new_action(session, f"{row.name} (guard)")).id
            session.add(row)
            await session.flush()  # the links of the tags need the row
            tags = await page_tags.assign(
                session, Page.GUARDS, row.id, getattr(data, "tags", None) or []
            )
            entries = Entries(actor)
            await entries.add(session, "guard", row.id, "created", {"name": row.name})
            await session.commit()
            result = read(row, [], tags=tags)
        entries.announce(self._bus)
        self._changed(guard_id=result.id)
        return result

    async def update(
        self, guard_id: str, data: GuardDefinitionWrite, actor: Author | None = None
    ) -> GuardDefinitionRead:
        """Save the draft. Executions use the published version, so nothing changes for them until it is published."""
        async with self._session() as session:
            row = await self._row(session, guard_id)
            attachments = await self._attachments_of(session, row.id)
            before = _state(row)
            await self._lanes_by_id(session, data)
            self._apply(row, data)
            await self._check(session, row, attachments)
            if row.consequence == "run_action" and row.action_id is None:
                row.action_id = (await self._new_action(session, f"{row.name} (guard)")).id
            had = await _tags(session, row.id)
            tags = had
            wanted = getattr(data, "tags", None)
            if wanted is not None:
                tags = await page_tags.assign(session, Page.GUARDS, row.id, wanted)
                if tags != had:
                    # the tags are the guard's own: a change of them is a change of it
                    row.updated_at = datetime.now(UTC)
            entries = Entries(actor)
            after = _state(row)
            if after["name"] != before["name"]:
                await entries.add(
                    session, "guard", row.id, "renamed", {"from": before["name"], "to": row.name}
                )
            fields = [_field(k) for k in differing(before, after) if k != "name"]
            if tags != had:
                fields.append("tags")
            if fields:
                await entries.add(session, "guard", row.id, "settings_changed", {"fields": fields})
            await session.commit()
            result = read(
                row,
                attachments,
                await names_of(session, attachments),
                await fingerprints(session),
                tags,
                await runs_actions(session, [row.id]),
                await published_fallbacks(session, [row.id]),
            )
        entries.announce(self._bus)
        self._changed(guard_id=result.id)
        return result

    async def delete(self, guard_id: str, actor: Author | None = None) -> None:
        """Delete a definition that is attached nowhere (its own action stays: an action definition like any
        other). 409 while it is attached: detach it first."""
        async with self._session() as session:
            row = await self._row(session, guard_id)
            used = len(await self._attachments_of(session, row.id))
            if used:
                raise ArtifactError(
                    409,
                    f"The guard {row.name!r} is attached in {used} place{'s' if used != 1 else ''}: "
                    "detach it first",
                )
            entries = Entries(actor)
            await entries.add(session, "guard", row.id, "deleted", {"name": row.name})
            await session.delete(row)
            await session.commit()
        entries.announce(self._bus)
        self._changed(guard_id=guard_id)

    # ── versions (ADR-081) ───────────────────────────────────────────

    async def publish(
        self, guard_id: str, via: str = "user", actor: Author | None = None
    ) -> PublishedGuard:
        """Publish the draft as a new version; executions that start from now on use it. 409 when the draft equals the published
        version; 422 when the draft cannot work (a guard that runs an action without one)."""
        async with self._session() as session:
            row = await self._row(session, guard_id)
            attachments = await self._attachments_of(session, row.id)
            await self._check(session, row, attachments)
            if row.consequence == "run_action" and row.action_id is None:
                raise ArtifactError(422, "A guard that runs an action needs that action")
            ran = runs_action_of(row, await runs_actions(session, [row.id]))
            version = await guard_versions.publish(session, row, via)
            entries = Entries(actor)
            await entries.add(session, "guard", row.id, "published", {"version": version.number})
            await session.commit()
            result = PublishedGuard(
                guard=read(
                    row,
                    attachments,
                    await names_of(session, attachments),
                    await fingerprints(session),
                    await _tags(session, row.id),
                    await runs_actions(session, [row.id]),
                    await published_fallbacks(session, [row.id]),
                ),
                version=self._version_read(version, row),
                findings=await self._place_findings(session, row, attachments, ran, version),
            )
        entries.announce(self._bus)
        self._changed(guard_id=guard_id)
        return result

    async def republish(
        self, guard_id: str, number: int, via: str = "user", actor: Author | None = None
    ) -> PublishedGuard:
        """Publish an earlier version again (a rollback); the history stays and the draft is not touched."""
        async with self._session() as session:
            row = await self._row(session, guard_id)
            attachments = await self._attachments_of(session, row.id)
            ran = runs_action_of(row, await runs_actions(session, [row.id]))
            version = await guard_versions.republish(session, row, number, via)
            entries = Entries(actor)
            await entries.add(
                session,
                "guard",
                row.id,
                "republished",
                {"version": version.number, "from_version": number},
            )
            await session.commit()
            result = PublishedGuard(
                guard=read(
                    row,
                    attachments,
                    await names_of(session, attachments),
                    await fingerprints(session),
                    await _tags(session, row.id),
                    await runs_actions(session, [row.id]),
                    await published_fallbacks(session, [row.id]),
                ),
                version=self._version_read(version, row),
                findings=await self._place_findings(session, row, attachments, ran, version),
            )
        entries.announce(self._bus)
        self._changed(guard_id=guard_id)
        return result

    async def discard_draft(
        self, guard_id: str, actor: Author | None = None
    ) -> GuardDefinitionRead:
        """The draft becomes the published version again. 409 while nothing is published and while they are equal; 422 when the
        scope types of that version no longer cover where the guard is attached."""
        async with self._session() as session:
            row = await self._row(session, guard_id)
            attachments = await self._attachments_of(session, row.id)
            await guard_versions.discard_draft(session, row)
            await self._check(session, row, attachments)
            entries = Entries(actor)
            await entries.add(
                session, "guard", row.id, "discarded", {"version": row.published_number}
            )
            await session.commit()
            result = read(
                row,
                attachments,
                await names_of(session, attachments),
                await fingerprints(session),
                await _tags(session, row.id),
                await runs_actions(session, [row.id]),
                await published_fallbacks(session, [row.id]),
            )
        entries.announce(self._bus)
        self._changed(guard_id=guard_id)
        return result

    async def versions(self, guard_id: str) -> builtins.list[GuardVersionRead]:
        """Every published version, newest first (``current``: the one executions use)."""
        async with self._session() as session:
            row = await self._row(session, guard_id)
            return [
                self._version_read(v, row)
                for v in await guard_versions.versions_of(session, row.id)
            ]

    async def version(self, guard_id: str, number: int) -> GuardVersionDetail:
        """One published version with what it held, to show it read-only (404 for an unknown number)."""
        async with self._session() as session:
            row = await self._row(session, guard_id)
            found = await guard_versions.get_version(session, row.id, number)
            if found is None:
                raise ArtifactError(404, f"Version {number} does not exist")
            return GuardVersionDetail(
                **self._version_read(found, row).model_dump(), guard=json.loads(found.content)
            )

    @staticmethod
    async def _place_findings(
        session: AsyncSession,
        row: GuardDefinition,
        attachments: Sequence[GuardAttachment],
        ran: str | None,
        version: GuardVersion,
    ) -> builtins.list[GuardPlaceFinding]:
        """What a publication did to the places of the guard (ADR-177 §5.4): when the action it runs changed (another action, or none since
        the consequence changed), each place whose values no longer fit, with the words of a placement (``graph/contract.mapping_findings``).
        ``ran`` is the action the places mapped before (``runs_action_of`` before publishing). Warnings only, never a refusal."""
        try:
            content = json.loads(version.content)
        except ValueError:
            content = {}
        runs = _runs(content) if isinstance(content, dict) else None
        if runs == ran or not attachments:
            return []
        before = await _declared_inputs(session, ran)
        after = await _declared_inputs(session, runs)
        names = await names_of(session, attachments)
        found: builtins.list[GuardPlaceFinding] = []
        for attachment in attachments:
            place = read_attachment(attachment, row.name, names)
            found.extend(
                GuardPlaceFinding(code=item["code"], where=item["where"], message=item["message"])
                for item in mapping_findings(place_of(place), place.input_values, before, after)
            )
        return found

    @staticmethod
    def _version_read(version: GuardVersion, row: GuardDefinition) -> GuardVersionRead:
        content = json.loads(version.content)
        return GuardVersionRead(
            number=version.number,
            name=str(content.get("name") or ""),
            published_at=version.published_at,
            published_via=version.published_via,
            source_number=version.source_number,
            current=row.published_number == version.number,
        )

    # ── attachments ──────────────────────────────────────────────────

    async def attachments(
        self, pipeline_id: str | None = None, *, inner: bool = False
    ) -> builtins.list[AttachmentRead]:
        """The attachments of a graph (a pipeline or an action definition; with ``inner`` also those inside the action
        definitions a pipeline uses), or every attachment."""
        holders = await self.holders(pipeline_id, inner=inner) if pipeline_id is not None else None
        async with self._session() as session:
            query = (
                select(GuardAttachment, GuardDefinition.name)
                .join(GuardDefinition, GuardDefinition.id == GuardAttachment.guard_id)
                .order_by(GuardDefinition.name, GuardAttachment.created_at, GuardAttachment.id)
            )
            if holders is not None:
                query = query.where(GuardAttachment.graph_id.in_(holders))
            found = (await session.execute(query)).all()
            names = await names_of(session, [row for row, _ in found])
            return [read_attachment(row, name, names) for row, name in found]

    async def attachments_of(self, guard_id: str) -> builtins.list[AttachmentRead]:
        """Where one definition is attached (404 for an unknown definition)."""
        async with self._session() as session:
            row = await self._row(session, guard_id)
            attached = await self._attachments_of(session, row.id)
            names = await names_of(session, attached)
            return [read_attachment(a, row.name, names) for a in attached]

    async def attachment(self, attachment_id: str) -> AttachmentRead:
        async with self._session() as session:
            row, name = await self._attachment(session, attachment_id)
            return read_attachment(row, name, await names_of(session, [row]))

    async def attach(self, data: AttachmentCreate, actor: Author | None = None) -> AttachmentRead:
        """Attach a definition to a scope: 404 for an unknown definition or graph; 422 when the definition may not
        watch that kind of scope, the graph cannot hold it (a pipeline holds ``pipeline``, ``stage`` and ``action``, an
        action definition ``definition`` and ``node``) or the scope is not part of the graph; 409 when it is attached
        there already."""
        async with self._session() as session:
            definition = await self._row(session, data.guard_id)
            holder = await session.get(Graph, data.holder)
            if holder is None or holder.kind not in (GraphKind.PIPELINE, GraphKind.ACTION):
                raise ArtifactError(404, "Pipeline or action definition not found")
            allowed = json.loads(definition.scope_types or "[]")
            if data.scope_type not in allowed:
                raise ArtifactError(
                    422,
                    f"The guard {definition.name!r} watches a {' or '.join(allowed)}, not a {data.scope_type}",
                )
            fits = PIPELINE_SCOPES if holder.kind == GraphKind.PIPELINE else DEFINITION_SCOPES
            if data.scope_type not in fits:
                raise ArtifactError(
                    422,
                    f"A {holder.kind.value if hasattr(holder.kind, 'value') else holder.kind} holds "
                    f"{' and '.join(fits)} scopes, not a {data.scope_type}",
                )
            scope_id = await self._scope_id(session, holder, data)
            count = await session.scalar(
                select(func.count())
                .select_from(GuardAttachment)
                .where(GuardAttachment.graph_id == holder.id)
            )
            if (count or 0) >= MAX_GUARDS_PER_PIPELINE:
                raise ArtifactError(422, f"A graph has at most {MAX_GUARDS_PER_PIPELINE} guards")
            same = await session.scalar(
                select(GuardAttachment.id).where(
                    GuardAttachment.guard_id == definition.id,
                    GuardAttachment.graph_id == holder.id,
                    GuardAttachment.scope_type == data.scope_type,
                    GuardAttachment.scope_id == scope_id,
                )
            )
            if same is not None:
                raise ArtifactError(409, f"The guard {definition.name!r} is attached there already")
            values = await self._checked_inputs(
                session, definition, holder, data.scope_type, data.input_values or {}
            )
            row = GuardAttachment(
                id=str(uuid.uuid4()),
                guard_id=definition.id,
                graph_id=holder.id,
                scope_type=data.scope_type,
                scope_id=scope_id,
                enabled=data.enabled,
                input_values=json.dumps(values),
            )
            session.add(row)
            entries = Entries(actor)
            await self._log_attachment(
                session,
                entries,
                "attached",
                definition,
                holder,
                row,
                {"inputs": sorted(values)} if values else None,
            )
            await session.commit()
            result = read_attachment(row, definition.name, await names_of(session, [row]))
        entries.announce(self._bus)
        self._changed(guard_id=result.guard_id, graph_id=result.graph_id)
        return result

    @staticmethod
    async def _scope_id(session: AsyncSession, holder: Graph, data: AttachmentCreate) -> str:
        """The id the attachment watches; 422 when it is not part of the holder."""
        if data.scope_type in ("pipeline", "definition"):
            return holder.id
        of = "pipeline" if holder.kind == GraphKind.PIPELINE else "action"
        node = await session.get(GraphNode, data.scope_id or "")
        if node is None or node.graph_id != holder.id:
            raise ArtifactError(422, f"The scope is not a {data.scope_type} of this {of}")
        if data.scope_type in ("stage", "action"):
            if node.kind != data.scope_type:
                raise ArtifactError(422, f"The scope is not a {data.scope_type} of this {of}")
        elif not node_type(kind_of(node.kind)).guardable:
            raise ArtifactError(
                422, f"A guard cannot watch a {node.kind} node (it does not run as a step)"
            )
        return node.id

    async def set_enabled(
        self, attachment_id: str, enabled: bool, actor: Author | None = None
    ) -> AttachmentRead:
        """Switch an attachment on or off: off acts on running executions at once, on at the next start."""
        async with self._session() as session:
            row, name = await self._attachment(session, attachment_id)
            entries = Entries(actor)
            if row.enabled != enabled:
                await self._log_attachment(
                    session,
                    entries,
                    "activated" if enabled else "deactivated",
                    await self._row(session, row.guard_id),
                    await session.get(Graph, row.graph_id),
                    row,
                )
            row.enabled = enabled
            await session.commit()
            result = read_attachment(row, name, await names_of(session, [row]))
        entries.announce(self._bus)
        self._changed(guard_id=result.guard_id, graph_id=result.graph_id)
        return result

    async def set_inputs(
        self, attachment_id: str, given: Mapping[str, Any], actor: Author | None = None
    ) -> AttachmentRead:
        """Replace what a place gives the inputs of its guard's action (``{}`` clears it, ADR-177). Like attaching, it acts at once and is
        no version: a run uses the mapping it started with, the next start the new one. A change is logged on both sides with the
        **names** of the inputs that changed (never the texts). 422 with one sentence for what cannot be mapped (:meth:`_checked_inputs`)."""
        async with self._session() as session:
            row, name = await self._attachment(session, attachment_id)
            definition = await self._row(session, row.guard_id)
            holder = await session.get(Graph, row.graph_id)
            if holder is None:
                raise ArtifactError(404, "Pipeline or action definition not found")
            values = await self._checked_inputs(
                session, definition, holder, row.scope_type, dict(given)
            )
            before = input_values_of(row)
            changed = sorted(
                key for key in {*before, *values} if before.get(key) != values.get(key)
            )
            entries = Entries(actor)
            if changed:
                await self._log_attachment(
                    session,
                    entries,
                    "inputs_mapped",
                    definition,
                    holder,
                    row,
                    {"inputs": changed},
                )
                row.input_values = json.dumps(values)
            await session.commit()
            result = read_attachment(row, name, await names_of(session, [row]))
        entries.announce(self._bus)
        self._changed(guard_id=result.guard_id, graph_id=result.graph_id)
        return result

    async def _checked_inputs(
        self,
        session: AsyncSession,
        definition: GuardDefinition,
        holder: Graph,
        scope_type: str,
        given: Any,
    ) -> dict[str, str]:
        """The mapping as it is stored, or 422 with one sentence (ADR-177, 5.2): the texts by the rules of an action node's
        ``input_values``; the guard must run an action that declares inputs (the version that runs, ``runs_action_id``); every name must be
        one of them; no secret; a value of the action that runs (``${input.*}``, ``${loop.*}``) only on a ``node`` scope. A node written by
        the name its card shows is stored by its id (as a node setting is); a reference to a node that does not exist is stored, the
        holder's check reports it. An empty mapping is always taken (it clears)."""
        try:
            values: dict[str, str] = _input_values_setting().validate(given)
        except SettingError as error:
            raise ArtifactError(422, str(error)) from None
        if not values:
            return {}
        action_id = runs_action_of(definition, await runs_actions(session, [definition.id]))
        contract = await contract_of(session, action_id) if action_id else None
        declared = [str(f.get("name")) for f in (contract or {}).get("inputs", [])]
        if action_id is None or not declared:
            raise ArtifactError(
                422, f"The guard {definition.name!r} runs no action that takes inputs"
            )
        unknown = [key for key in values if key not in declared]
        if unknown:
            action = await session.get(Graph, action_id)
            action_name = action.name if action is not None else action_id
            raise ArtifactError(
                422,
                f"The action {action_name!r} declares no input {unknown[0]!r} (its inputs: {', '.join(declared)})",
            )
        for key, text in values.items():
            if "${secret" in text:
                raise ArtifactError(
                    422,
                    f"The input {key!r} cannot name a secret (${{secret:NAME}}): a guard's action reads its own credentials, "
                    "and a mapping is shown and logged",
                )
            if scope_type != "node" and (found := _RUN_VALUE.search(text)):
                raise ArtifactError(
                    422,
                    f"The input {key!r} cannot read {found[0]} on a {scope_type}: only a guard on a node of an action knows "
                    "the inputs and the loop of the action that runs",
                )
        if any("${node:" in text for text in values.values()):
            labels = await GraphRepository(session).readable_labels(holder.id)
            values = {
                key: readable_references.resolve(text, labels) for key, text in values.items()
            }
        return values

    async def detach(self, attachment_id: str, actor: Author | None = None) -> None:
        """Take a definition off a scope (the definition stays in the library)."""
        async with self._session() as session:
            row, _name = await self._attachment(session, attachment_id)
            guard_id, graph_id = row.guard_id, row.graph_id
            entries = Entries(actor)
            await self._log_attachment(
                session,
                entries,
                "detached",
                await self._row(session, guard_id),
                await session.get(Graph, graph_id),
                row,
            )
            await session.delete(row)
            await session.commit()
        entries.announce(self._bus)
        self._changed(guard_id=guard_id, graph_id=graph_id)

    @staticmethod
    async def _log_attachment(
        session: AsyncSession,
        entries: Entries,
        kind: str,
        guard: GuardDefinition,
        holder: Graph | None,
        row: GuardAttachment,
        more: dict[str, Any] | None = None,
    ) -> None:
        """An attachment acts at once and is not versioned (ADR-081), so it is told on both sides: on the guard (where it is attached)
        and on the pipeline or action that holds it (which guard). ``more`` is added to both (the names of mapped inputs, never their
        texts, ADR-126)."""
        place = holder.name if holder is not None else ""
        await entries.add(
            session,
            "guard",
            guard.id,
            kind,
            {
                "holder": place,
                "holder_kind": str(getattr(holder, "kind", "")),
                "scope_type": row.scope_type,
                **(more or {}),
            },
        )
        if holder is not None:
            await entries.add(
                session,
                str(holder.kind.value if hasattr(holder.kind, "value") else holder.kind),
                holder.id,
                f"guard_{kind}",
                {"guard": guard.name, "scope_type": row.scope_type, **(more or {})},
            )

    # ── checks ───────────────────────────────────────────────────────

    @staticmethod
    def _apply(row: GuardDefinition, data: GuardDefinitionWrite) -> None:
        given = data.model_dump(exclude_unset=True)
        for key in ("name", "description", "consequence", "fallback", "fire", "action_id"):
            if key in given and (given[key] is not None or key == "action_id"):
                setattr(row, key, given[key])
        if data.scope_types is not None:
            row.scope_types = json.dumps(data.scope_types)
        if data.trigger is not None:
            row.trigger = json.dumps(data.trigger.model_dump(mode="json"))
        if data.when is not None:
            row.condition = json.dumps(data.when.model_dump(mode="json"))
        if data.escalation is not None:
            row.escalation = json.dumps(
                [s.model_dump(mode="json", exclude_none=True) for s in data.escalation]
            )
        row.description = row.description or ""
        row.scope_types = row.scope_types or json.dumps(list(SCOPES))
        row.consequence = row.consequence or "pause"
        row.fallback = row.fallback or "pause"
        row.fire = row.fire or "every"
        row.condition = row.condition or json.dumps({"type": "group", "mode": "all", "items": []})
        row.escalation = row.escalation or "[]"

    @staticmethod
    async def _lanes_by_id(session: AsyncSession, data: GuardDefinitionWrite) -> None:
        """A condition on ``lane.<x>`` names the lane by its **id** (ADR-090 addendum 3): a title (or an id) is turned into the id, so the guard
        keeps working when the lane is renamed. 422 with the names of the lanes for one that is not there."""
        if data.when is None:
            return

        async def walk(group: GuardGroup) -> None:
            for item in group.items:
                if isinstance(item, GuardGroup):
                    await walk(item)
                elif item.field.startswith("lane."):
                    try:
                        item.field = "lane." + await lane_rules.lane_id_of(
                            session, item.field.removeprefix("lane.")
                        )
                    except LaneError as error:
                        raise ArtifactError(error.code, error.message) from error

        await walk(data.when)

    async def _check(
        self,
        session: AsyncSession,
        row: GuardDefinition,
        attachments: Sequence[GuardAttachment],
    ) -> None:
        """422 unless the interval is not shorter than the minimum, the guard's own action is an action definition
        and the scope types still cover every place it is attached to."""
        trigger = json.loads(row.trigger or "{}")
        every = trigger.get("every_seconds")
        if (
            trigger.get("type") == "interval"
            and every is not None
            and every < self.min_interval_seconds
        ):
            raise ArtifactError(
                422,
                f"An interval guard checks at most every {self.min_interval_seconds:g} s (the minimum interval)",
            )
        if row.action_id is not None:
            graph = await session.get(Graph, row.action_id)
            if graph is None or graph.kind != GraphKind.ACTION:
                raise ArtifactError(422, "The guard's action must be an action definition")
            if graph.purpose != "guard":
                raise ArtifactError(
                    422,
                    f"'{graph.name}' is an action for pipelines: a guard runs a guard action (make one in the actions, or change its type there)",
                )
        allowed = set(json.loads(row.scope_types or "[]"))
        used = sorted({a.scope_type for a in attachments} - allowed)
        if used:
            raise ArtifactError(
                422, f"The guard is attached to a {' and a '.join(used)}: detach it there first"
            )

    @staticmethod
    async def _row(session: AsyncSession, guard_id: str) -> GuardDefinition:
        row = await session.get(GuardDefinition, guard_id)
        if row is None:
            raise ArtifactError(404, "Guard not found")
        return row

    @staticmethod
    async def _attachments_of(
        session: AsyncSession, guard_id: str
    ) -> builtins.list[GuardAttachment]:
        return list(
            await session.scalars(
                select(GuardAttachment)
                .where(GuardAttachment.guard_id == guard_id)
                .order_by(GuardAttachment.created_at, GuardAttachment.id)
            )
        )

    @staticmethod
    async def _attachment(session: AsyncSession, attachment_id: str) -> tuple[GuardAttachment, str]:
        found = (
            await session.execute(
                select(GuardAttachment, GuardDefinition.name)
                .join(GuardDefinition, GuardDefinition.id == GuardAttachment.guard_id)
                .where(GuardAttachment.id == attachment_id)
            )
        ).first()
        if found is None:
            raise ArtifactError(404, "Guard attachment not found")
        return found[0], found[1]

    @staticmethod
    async def _new_action(session: AsyncSession, name: str) -> Graph:
        return await GraphRepository(session).create(name[:255], GraphKind.ACTION, "guard")

    def _changed(self, *, guard_id: str, graph_id: str | None = None) -> None:
        data = {"guard_id": guard_id}
        if graph_id is not None:
            data["graph_id"] = graph_id
            data["pipeline_id"] = graph_id  # the editor's old name for it
        self._bus.publish("guards.changed", data)
