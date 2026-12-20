"""What can be done with artifacts, once, for every way in.

The browser's REST API, the integration API (``/api/v1``), the MCP server and, later, actions all call
this class, so the rules (validation, the lock while an artifact is processed, events, where a new
artifact came from) exist in one place. Every method opens its own session and commits.
"""

from __future__ import annotations

import asyncio
import json
import logging
import weakref
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, undefer

from openartifact import card_watch, identity, personal_settings
from openartifact.activity.recorder import SYSTEM, record, short
from openartifact.activity.schemas import ActivityRead
from openartifact.artifact_fields import rules as field_rules
from openartifact.artifact_fields.body import (
    PREVIEW_WORDS,
    cut_preview,
    has_references,
    is_longer_than_preview,
    marked_or_none,
    preview_or_none,
    resolved_or_none,
    unknown_references,
)
from openartifact.artifact_fields.service import (
    body_card,
    field_specs,
    values_of_new,
    values_of_update,
)
from openartifact.comments.questions import open_counts
from openartifact.comments.schemas import Author
from openartifact.database import SessionOpener
from openartifact.engine import agent_turns, card_waits, history_query, stop_switch
from openartifact.engine import history as history_module
from openartifact.engine import workbench as workbench_module
from openartifact.engine.chain import pipeline_chain
from openartifact.engine.end_actions import EndAction
from openartifact.engine.flow import build_flow
from openartifact.engine.flow_schemas import ExecutionFlow
from openartifact.engine.history import Changes, labels_of
from openartifact.engine.neighbour_schemas import ExecutionPosition, GraphNeighbours
from openartifact.engine.neighbours import graph_neighbours, position_of
from openartifact.engine.runner import RunEngine
from openartifact.engine.schemas import (
    AgentTurnsRead,
    ExecutionDetail,
    ExecutionList,
    ExecutionRead,
    ExecutionsPage,
    ExecutionStepRead,
    NodeResultRead,
    RunContextRead,
    RunRead,
)
from openartifact.engine.targets import TargetError, resolve_target
from openartifact.events import EventBus
from openartifact.exceptions import ArtifactError
from openartifact.graph.content import graph_of
from openartifact.graph.publishing import graph_for_run, published_numbers
from openartifact.graph.repository import GraphRepository
from openartifact.graph.versions import current_version
from openartifact.models import (
    UNFINISHED,
    ArtifactField,
    CreatedBy,
    Execution,
    Graph,
    GraphKind,
    GuardAttachment,
    Lane,
    PipelineRun,
    RunNodeResult,
    RunStatus,
    StartedBy,
    Task,
    TaskLabel,
)
from openartifact.notifications import Notifications
from openartifact.startup_findings_service import StartupFindings
from openartifact.tasks import (
    card_rules,
    card_sweeper,
    idempotency,
    lane_entry,
    lane_header,
    listing,
    sorting,
    states,
    technical,
)
from openartifact.tasks import labels as label_rules
from openartifact.tasks import lanes as lane_rules
from openartifact.tasks import manifest as board_facts
from openartifact.tasks.card_rules import Rule
from openartifact.tasks.repository import (
    ParentError,
    PlacementError,
    TaskRepository,
    board_order,
)
from openartifact.tasks.rule_moves import RULE_ACTOR, RuleMover, RuleRef
from openartifact.tasks.schemas import (
    ChildLane,
    LabelsRead,
    LaneHeaderRead,
    LaneHeaderWrite,
    LaneRead,
    SortRead,
    SortWrite,
    StatesRead,
    TaskCreate,
    TaskRead,
    TaskUpdate,
)

LANE_GONE = "The lane no longer exists."
#: The run that works on the card asked to delete it at its end (ADR-111): nothing else may be done to it any more.
DELETED_AT_END = "The artifact is deleted: it goes when the run ends"
#: What the service says (409) when a card is refused: it is archived, a run works on it, a start of it waits in the queue (ADR-157). The node of a run says
#: these in words of its own (``tasks/node_gateway.py``); the API and MCP say these.
ARCHIVED = "archived"
BEING_PROCESSED = "The artifact is being processed"
START_WAITING = "A start of this artifact is waiting in the queue: stop it first"
LOCKED_FIELDS = {
    "status",
    "before_id",
    "parent_id",
    "pipeline_id",
    "stage_id",
    "action_id",
    "fields",
}


#: The fields of a task that say where it starts.
TARGET_FIELDS = {"pipeline_id", "stage_id", "action_id"}

#: A lock per card whose field values or labels are being changed, held only while a change runs (weak: an idle card keeps none).
_field_writes: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


def card_field_writes(task_id: str) -> asyncio.Lock:
    """The lock that makes changes to the field values or the labels of one card run one after the other. The values are ONE stored text that a
    change writes whole (the stored values with the change merged in): two changes of different fields in flight would each merge into the text they
    had read, and the one that commits last would take the other's field away. A change of labels adds to the card what it lacks of the wanted set:
    two in flight would each read the labels the card had before them, and the later one was refused when both added the same label (its row was
    there already; CI run 47314314748)."""
    lock = _field_writes.get(task_id)
    if lock is None:
        lock = _field_writes[task_id] = asyncio.Lock()
    return lock


def _target_of(task: Task) -> tuple[str | None, str | None, str | None]:
    return task.pipeline_id, task.stage_id, task.action_id


def _inputs_of(snapshot: str, context: str) -> dict[str, Any] | None:
    """The values a dry run was given for the inputs of its entry, as the run kept them: in the snapshot when they were for the
    action it started at (``entry_inputs``), else in the context as the inputs of the pipeline's own Trigger. ``None`` when it had none."""
    try:
        frozen = json.loads(snapshot or "{}")
        kept = json.loads(context or "{}")
    except ValueError:
        return None
    given = (frozen.get("entry_inputs") or {}).get("values")
    if isinstance(given, dict) and given:
        return dict(given)
    inputs = kept.get("inputs") if isinstance(kept, dict) else None
    return dict(inputs) if isinstance(inputs, dict) and inputs else None


def _snapshot_of(task: Task) -> dict[str, Any]:
    """What the activity compares an artifact with after an update."""
    return {
        "title": task.title,
        "body": task.body,
        "status": task.status,
        "state_id": task.state_id,
        "pinned": task.pinned,
        "parent_id": task.parent_id,
        "target": _target_of(task),
        "fields": json.loads(task.field_values or "{}"),
    }


def requested_target(task: Task, payload: TaskUpdate) -> tuple[str | None, str | None, str | None]:
    """The (pipeline, stage, action) a task update asks for, to be completed by ``resolve_target``.

    A field that is sent wins. A field that is not sent keeps the task's value, except that a new
    pipeline resets the stage and the action, and a new stage resets the action.
    """
    sent = payload.model_fields_set
    pipeline = payload.pipeline_id if "pipeline_id" in sent else task.pipeline_id
    same_pipeline = pipeline == task.pipeline_id
    stage = payload.stage_id if "stage_id" in sent else (task.stage_id if same_pipeline else None)
    if "action_id" in sent:
        action = payload.action_id
    else:
        action = task.action_id if same_pipeline and "stage_id" not in sent else None
    return pipeline, stage, action


class ArtifactService:
    """Create, read, change, delete and process artifacts."""

    def __init__(
        self,
        session: SessionOpener,
        bus: EventBus,
        engine: RunEngine,
        findings: StartupFindings | None = None,
    ) -> None:
        self._session = session
        self._bus = bus
        self._engine = engine
        #: What looks at a card after every saved change and makes the moves of the rules (card #369); the loop guard raises its finding through ``findings``.
        self._mover = RuleMover(session, bus, self._move_by_rule, findings)
        engine.on_run_end = (
            self._end_of_run
        )  # what a run asked to be done to its own card at its end (ADR-111)

    # ── reading ───────────────────────────────────────────────────────

    async def list_all(
        self,
        archived: str = "exclude",
        sort: str | None = None,
        order: str | None = None,
        limit: int | None = None,
        offset: int = 0,
        parent: str | None = None,
        labels: list[str] | None = None,
        open_questions: bool = False,
        body: str = "full",
        query: listing.CardQuery | None = None,
    ) -> list[TaskRead]:
        """The artifacts, each with its ``marks`` (card rules, ADR-071); a body with references also carries ``preview``.

        ``body`` ``preview`` (the board's list): a body of more words than a preview shows is left out (``body`` is ``null``) and
        ``preview`` holds its first words, the card itself has the whole text; a shorter body stays as it is. ``full`` (the default, every
        other reader) leaves the bodies as they are.

        ``archived``: ``exclude`` (the board: default), ``only`` (the archive) or ``include`` (both). Board order unless ``sort`` is
        ``archived_at`` (default of the archive, newest first), ``title``, ``created_at`` or ``number`` (``order`` ``asc`` or ``desc``);
        ``limit`` and ``offset`` page. ``parent`` (an id or a number) keeps only the direct children of that card; ``labels`` (names or ids,
        ADR-098) only the cards that carry every one of them (422 for a label that is not defined); ``open_questions`` only the cards with a
        question to the user that has no answer yet (ADR-103); ``query`` the archive's filters and search (ADR-180).
        """
        return (
            await self.list_page(
                archived, sort, order, limit, offset, parent, labels, open_questions, body, query
            )
        )[0]

    async def list_page(
        self,
        archived: str = "exclude",
        sort: str | None = None,
        order: str | None = None,
        limit: int | None = None,
        offset: int = 0,
        parent: str | None = None,
        labels: list[str] | None = None,
        open_questions: bool = False,
        body: str = "full",
        query: listing.CardQuery | None = None,
    ) -> tuple[list[TaskRead], int]:
        """:meth:`list_all` and the number of cards the list holds before paging (``X-Total-Count``), from one reading."""
        async with self._session() as session:
            tasks, total = await self._listed(
                session, archived, sort, order, limit, offset, parent, labels, open_questions, query
            )
            card_marks = await card_rules.marks_for(session, tasks)
            titles = await self._lane_titles(session)
            named = await self._lane_names(session)
            state_names = await self._state_names(session)
            refs = any(has_references(t.body) for t in tasks)
            specs = await field_specs(session) if refs else []
            marks = refs and await personal_settings.marks_resolved_references(session)
            reads = [
                self._read(t, specs, preview=True, marks=marks, shorten=body == "preview")
                for t in tasks
            ]
            archived_children = await self._archived_children(session, {t.id for t in tasks})
            questions = await open_counts(session, [t.id for t in tasks])
            waiting = await card_waits.parked_cards(session, [t.id for t in tasks])
            carried = await label_rules.labels_of(session, [t.id for t in tasks])
            when = await card_rules.moments(session, tasks)
            kids = await card_rules.progress(session, [t.id for t in tasks])
            person = identity.current()
            watched = await card_watch.watched_ids(session, person.id) if person else None
            for read in reads:
                read.watched = None if watched is None else read.id in watched
                read.lane_since, read.last_activity = when[read.id]
                read.labels = carried.get(read.id, [])
                self._set_marks(read, card_marks.get(read.id))
                self._set_progress(read, kids, named)
                read.archived_from_lane = titles.get(read.archived_from_status or "")
                read.lane_id, read.lane_name = named.get(read.status, (None, None))
                read.archived_from_lane_id = named.get(read.archived_from_status or "", (None,))[0]
                read.state_name = state_names.get(read.state_id or "")
                read.archived_children = archived_children.get(read.id, 0)
                read.open_questions = questions.get(read.id, 0)
                self._set_waiting(read, waiting)
            return reads, total

    async def _listed(
        self,
        session: AsyncSession,
        archived: str,
        sort: str | None,
        order: str | None,
        limit: int | None,
        offset: int,
        parent: str | None,
        labels: list[str] | None,
        open_questions: bool,
        query: listing.CardQuery | None,
    ) -> tuple[list[Task], int]:
        """The cards of one page in the asked order and how many the list holds. The filters are SQL (:meth:`_where`); the search and the
        order are Python on the board order (``tasks/listing.py``). A list that is paged reads only the few columns it orders by for every
        card and then the cards of the page; a whole list (the board) reads its cards at once, as it always did."""
        where = await self._where(session, archived, parent, labels, open_questions, query)
        q = query.search if query else ""
        if sort is None and archived == "only":
            sort = "archived_at"
        if limit is None and offset == 0:
            whole = list(
                (
                    await session.scalars(
                        select(Task)
                        .outerjoin(Lane, Lane.key == Task.status)
                        .where(*where)
                        .order_by(*board_order())
                    )
                ).all()
            )
            found = await self._searched(session, whole, q) if q else whole
            return listing.ordered(found, sort, order, q), len(found)
        columns = [Task.id, Task.number, Task.title, Task.archived_at, Task.created_at]
        if listing.reads_text(q):
            columns += [Task.body, Task.field_values]
        rows: list[Any] = list(
            (
                await session.execute(
                    select(*columns)
                    .outerjoin(Lane, Lane.key == Task.status)
                    .where(*where)
                    .order_by(*board_order())
                )
            ).all()
        )
        if q:
            rows = await self._searched(session, rows, q)
        ids = [row.id for row in listing.page(listing.ordered(rows, sort, order, q), limit, offset)]
        loaded: dict[str, Task] = {}
        for start in range(
            0, len(ids), 500
        ):  # chunked: SQLite limits the variables of one statement
            for task in await session.scalars(
                select(Task).where(Task.id.in_(ids[start : start + 500]))
            ):
                loaded[task.id] = task
        return [loaded[i] for i in ids if i in loaded], len(rows)

    @staticmethod
    async def _searched[R](session: AsyncSession, rows: list[R], q: str) -> list[R]:
        """The rows that the archive's search keeps (``listing.matches_search``): number, title and text, as the browser searched. A text that
        holds a reference is also read as its resolved first words (what the browser read as ``preview``); those are made only for a row the
        text itself does not keep."""
        specs: list[field_rules.FieldSpec] | None = None
        kept: list[R] = []
        for row in rows:
            number, title = row.number, row.title  # type: ignore[attr-defined]
            text = (row.body or "") if listing.reads_text(q) else ""  # type: ignore[attr-defined]
            if listing.matches_search(q, number, title, [text]):
                kept.append(row)
                continue
            if not has_references(text):
                continue
            specs = specs if specs is not None else await field_specs(session)
            card = body_card(
                specs,
                row
                if isinstance(row, Task)
                else Task(id=row.id, number=number, title=title, field_values=row.field_values),  # type: ignore[attr-defined]
            )
            preview = preview_or_none(text, card)
            if preview and listing.matches_search(q, number, title, [preview]):
                kept.append(row)
        return kept

    async def _where(
        self,
        session: AsyncSession,
        archived: str,
        parent: str | None,
        labels: list[str] | None,
        open_questions: bool,
        query: listing.CardQuery | None,
    ) -> list[ColumnElement[bool]]:
        """The clauses of a card list: never a technical card (ADR-089), the ``archived`` choice, the parent, every label (AND), the open
        questions, and the archive's filters (:meth:`_query_where`). A name that stands for nothing is a 422 that says what there is."""
        where: list[ColumnElement[bool]] = [Task.technical.is_(False)]
        if archived == "only":
            where.append(Task.archived_at.is_not(None))
        elif archived == "exclude":
            where.append(Task.archived_at.is_(None))
        parent_id = await self._parent_filter(session, parent)
        if parent_id is not None:
            where.append(Task.parent_id == parent_id)
        if labels:
            try:
                wanted = await label_rules.resolve_labels(session, labels)
            except label_rules.LabelError as error:
                raise ArtifactError(error.code, error.message) from error
            for label in wanted:
                where.append(
                    Task.id.in_(select(TaskLabel.task_id).where(TaskLabel.label_id == label.id))
                )
        if open_questions:
            ids = (await session.scalars(select(Task.id).where(Task.technical.is_(False)))).all()
            where.append(Task.id.in_(list(await open_counts(session, ids))))
        if query is not None:
            where += await self._query_where(session, query)
        return where

    async def _query_where(
        self, session: AsyncSession, query: listing.CardQuery
    ) -> list[ColumnElement[bool]]:
        """The clauses of the archive's filters (ADR-180), each one AND: the lane a card was archived from (a lane by name or id, or
        ``deleted``: a lane that no longer exists), the state (name or id), the parent link, the pipeline (id, URL name or name, or ``none``)
        and its stage (id or name, only with a pipeline), and when it was archived (``archived_since`` and ``archived_until``, both included)."""
        where: list[ColumnElement[bool]] = []
        if query.lane is not None:
            lane = next(
                (r for r in await lane_rules.lane_rows(session) if r.uuid == query.lane), None
            )
            if lane is None:
                raise ArtifactError(404, f"No lane with the id '{query.lane}'.")
            where.append(Task.status == lane.key)
        if query.lanes == listing.EXPANDED:
            where.append(Task.status.in_(select(Lane.key).where(Lane.collapsed.is_(False))))
        if query.from_lane == listing.LANE_GONE:
            where += [
                Task.archived_from_status.is_not(None),
                Task.archived_from_status.not_in(select(Lane.key)),
            ]
        elif query.from_lane:
            try:
                lane = await lane_rules.resolve_lane(session, query.from_lane)
            except lane_rules.LaneError as error:
                raise ArtifactError(error.code, error.message) from error
            where.append(Task.archived_from_status == lane.key)
        if query.state:
            try:
                state = await states.resolve_state(session, query.state)
            except states.StateError as error:
                raise ArtifactError(error.code, error.message) from error
            where.append(Task.state_id == state.id)
        if query.relation == "has_parent":
            where.append(Task.parent_id.is_not(None))
        elif query.relation == "no_parent":
            where.append(Task.parent_id.is_(None))
        elif query.relation == "has_children":
            child = aliased(Task)
            where.append(
                select(child.id)
                .where(child.parent_id == Task.id, child.technical.is_(False))
                .exists()
            )
        if query.stage and (not query.pipeline or query.pipeline == listing.NO_PIPELINE):
            raise ArtifactError(
                422, "A stage is chosen within a pipeline: give the pipeline as well."
            )
        if query.pipeline == listing.NO_PIPELINE:
            where.append(Task.pipeline_id.is_(None))
        elif query.pipeline:
            pipeline_id, stage_id = await self._pipeline_filter(
                session, query.pipeline, query.stage
            )
            where.append(Task.pipeline_id == pipeline_id)
            if stage_id is not None:
                where.append(Task.stage_id == stage_id)
        since, until = query.archived_since, query.archived_until
        if (
            since is not None
            and until is not None
            and listing.stored_utc(since) > listing.stored_utc(until)
        ):
            raise ArtifactError(422, "archived_since is after archived_until.")
        if since is not None:
            where.append(Task.archived_at >= listing.stored_utc(since))
        if until is not None:
            where.append(Task.archived_at <= listing.stored_utc(until))
        return where

    @staticmethod
    async def _pipeline_filter(
        session: AsyncSession, pipeline: str, stage: str | None
    ) -> tuple[str, str | None]:
        """The ids of the pipeline (an id, its URL name or its name in any case) and of its stage (an id or a name in any case) a filter names;
        422 with the names there are when one is not there."""
        wanted = pipeline.strip()
        rows = (
            await session.scalars(
                select(Graph).where(Graph.kind == GraphKind.PIPELINE).order_by(Graph.name)
            )
        ).all()
        found = next(
            (g for g in rows if wanted in (g.id, g.slug) or g.name.casefold() == wanted.casefold()),
            None,
        )
        if found is None:
            names = ", ".join(g.name for g in rows) or "none"
            raise ArtifactError(422, f"Unknown pipeline '{wanted[:40]}'. Pipelines: {names}")
        if not stage:
            return found.id, None
        # the stages a run starts in (the published version) and the ones the editor shows (the draft, what the page offers); a stage
        # renamed in the draft is found by both of its names
        stages: list[dict[str, Any]] = []
        for graph in (await graph_for_run(session, found.id), await graph_of(session, found.id)):
            for entry in pipeline_chain(graph["nodes"], graph["edges"]):
                if entry.get("kind", "stage") == "stage" and all(
                    (entry["id"], entry.get("name")) != (s["id"], s.get("name")) for s in stages
                ):
                    stages.append(entry)
        picked = next(
            (
                s
                for s in stages
                if s["id"] == stage.strip()
                or str(s.get("name", "")).casefold() == stage.strip().casefold()
            ),
            None,
        )
        if picked is None:
            names = ", ".join(str(s.get("name", "")) for s in stages) or "none"
            raise ArtifactError(
                422, f"Unknown stage '{stage.strip()[:40]}' of {found.name}. Stages: {names}"
            )
        return found.id, str(picked["id"])

    @staticmethod
    async def _parent_filter(session: AsyncSession, parent: str | None) -> str | None:
        """The id a ``parent`` filter (an id or a number, ``#`` allowed) stands for; an id that names no card matches no card."""
        if parent is None or parent == "":
            return None
        number = parent.lstrip("#")
        if number.isdigit():
            found = await session.scalar(select(Task.id).where(Task.number == int(number)))
            return found or ""
        return parent

    @staticmethod
    async def _archived_children(session: AsyncSession, ids: set[str]) -> dict[str, int]:
        """How many archived cards each of ``ids`` has as direct children (an archived card keeps its parent link, ADR-071)."""
        if not ids:
            return {}
        counts: dict[str, int] = {}
        for start in range(
            0, len(ids), 500
        ):  # chunked: SQLite limits the variables of one statement
            chunk = list(ids)[start : start + 500]
            rows = await session.execute(
                select(Task.parent_id, func.count())
                .where(
                    Task.parent_id.in_(chunk),
                    Task.archived_at.is_not(None),
                    Task.technical.is_(False),
                )
                .group_by(Task.parent_id)
            )
            counts.update({pid: n for pid, n in rows if pid})
        return counts

    async def processing_ids(self) -> set[str]:
        """The ids of the cards that are being processed now (a run of theirs is running)."""
        async with self._session() as session:
            rows = await session.scalars(
                select(PipelineRun.task_id).where(PipelineRun.status == RunStatus.RUNNING)
            )
            return set(rows)

    async def count_cards(
        self,
        archived: str,
        parent: str | None = None,
        labels: list[str] | None = None,
        open_questions: bool = False,
        query: listing.CardQuery | None = None,
    ) -> int:
        """How many cards a list with this ``archived`` value (and the ``parent``, ``labels`` and archive filters) holds in all (before paging)."""
        async with self._session() as session:
            if query is not None and query.search:
                return (
                    await self._listed(
                        session,
                        archived,
                        None,
                        None,
                        None,
                        0,
                        parent,
                        labels,
                        open_questions,
                        query,
                    )
                )[1]
            where = await self._where(session, archived, parent, labels, open_questions, query)
            return await session.scalar(select(func.count()).select_from(Task).where(*where)) or 0

    async def get(self, ref: str) -> TaskRead:
        """One artifact by id, or by its number (``12`` or ``#12``); ``body_resolved`` has the references filled in."""
        async with self._session() as session:
            task = await self._task(session, ref)
            specs = await field_specs(session) if has_references(task.body) else []
            marks = has_references(task.body) and await personal_settings.marks_resolved_references(
                session
            )
            read = self._read(task, specs, resolved=True, marks=marks)
            self._set_marks(read, (await card_rules.marks_for(session, [task])).get(task.id))
            self._set_progress(
                read,
                await card_rules.progress(session, [task.id]),
                await self._lane_names(session),
            )
            read.archived_from_lane = (await self._lane_titles(session)).get(
                task.archived_from_status or ""
            )
            names = await self._lane_names(session)
            read.lane_id, read.lane_name = names.get(task.status, (None, None))
            read.archived_from_lane_id = names.get(task.archived_from_status or "", (None,))[0]
            read.state_name = (await self._state_names(session)).get(task.state_id or "")
            read.labels = (await label_rules.labels_of(session, [task.id])).get(task.id, [])
            read.archived_children = (await self._archived_children(session, {task.id})).get(
                task.id, 0
            )
            read.open_questions = (await open_counts(session, [task.id])).get(task.id, 0)
            self._set_waiting(read, await card_waits.parked_cards(session, [task.id]))
            read.lane_since, read.last_activity = (await card_rules.moments(session, [task]))[
                task.id
            ]
            return read

    @staticmethod
    def forbid_archived(task: Task) -> None:
        """An archived card can only be read (and taken out of the archive): 409 ``archived`` (ADR-071)."""
        if task.archived_at is not None:
            raise ArtifactError(409, ARCHIVED)

    @staticmethod
    def _read(
        task: Task,
        specs: list[field_rules.FieldSpec],
        *,
        resolved: bool = False,
        preview: bool = False,
        marks: bool = False,
        shorten: bool = False,
    ) -> TaskRead:
        """The artifact as read, with what a body's ``${card.x}`` stand for filled in where it is asked for; with
        ``marks`` (the personal setting *Mark resolved references*) also as segments that tell filled in text from written.
        ``shorten`` leaves out a body longer than its preview and says its first words in ``preview`` instead."""
        read = TaskRead.model_validate(task)
        if has_references(task.body) and (resolved or preview):
            card = body_card(specs, task)
            if resolved:
                read.body_resolved = resolved_or_none(task.body, card)
                if marks:
                    read.body_resolved_segments = marked_or_none(task.body, card)
            if preview:
                read.preview = preview_or_none(task.body, card)
                if marks:
                    read.preview_segments = marked_or_none(task.body, card, PREVIEW_WORDS)
        if shorten and is_longer_than_preview(task.body):
            read.preview = read.preview or cut_preview(task.body)
            read.body = None
        return read

    @staticmethod
    def _set_marks(read: TaskRead, marks: card_rules.CardMarks | None) -> None:
        """The marks of a card and what they say about its lane's meaning (``phase``, ADR-109)."""
        read.marks = marks
        read.phase = marks.phase if marks is not None else None

    @staticmethod
    def _set_waiting(read: TaskRead, parked: dict[str, card_waits.Row]) -> None:
        """Whether the card waits for its children and whether a wake is kept for it (``parked``: the rows that hold a parked block, by card id, ADR-182)."""
        row = parked.get(read.id)
        read.waiting_for_children = row is not None
        read.wake_remembered = row is not None and row.remembered

    @staticmethod
    def _set_progress(
        read: TaskRead, found: dict[str, card_rules.Progress], lanes: dict[str, tuple[str, str]]
    ) -> None:
        """The progress of a parent: how many of its children are done and where they stand (``found`` by parent id, ADR-109; ``lanes``: key ->
        (id, title) in the order of the lanes)."""
        mine = found.get(read.id)
        if mine is None:
            read.children_done = read.children_total = 0
            read.all_children_done = False
            read.children_by_lane = []
            return
        read.children_done, read.children_total = mine.done, mine.total
        read.all_children_done = mine.total > 0 and mine.done == mine.total
        read.children_by_lane = [
            ChildLane(lane_id=lanes[key][0], lane=lanes[key][1], count=mine.lanes[key])
            for key in lanes
            if mine.lanes.get(key)
        ]
        if mine.archived:
            read.children_by_lane.append(
                ChildLane(lane="Archived", count=mine.archived, archived=True)
            )

    async def _read_after_save(self, session: AsyncSession, task: Task) -> TaskRead:
        """The artifact after a create or an update: resolved body and preview for the open dialog and the board
        (they travel in the event), and the calm note about a reference that names nothing (never a refusal)."""
        specs = await field_specs(session) if has_references(task.body) else []
        marks = has_references(task.body) and await personal_settings.marks_resolved_references(
            session
        )
        read = self._read(task, specs, resolved=True, preview=True, marks=marks)
        self._set_marks(read, (await card_rules.marks_for(session, [task])).get(task.id))
        self._set_progress(
            read,
            await card_rules.progress(session, [task.id]),
            await self._lane_names(session),
        )
        read.archived_from_lane = (await self._lane_titles(session)).get(
            task.archived_from_status or ""
        )
        names = await self._lane_names(session)
        read.lane_id, read.lane_name = names.get(task.status, (None, None))
        read.archived_from_lane_id = names.get(task.archived_from_status or "", (None,))[0]
        read.state_name = (await self._state_names(session)).get(task.state_id or "")
        read.labels = (await label_rules.labels_of(session, [task.id])).get(task.id, [])
        read.archived_children = (await self._archived_children(session, {task.id})).get(task.id, 0)
        read.open_questions = (await open_counts(session, [task.id])).get(task.id, 0)
        self._set_waiting(read, await card_waits.parked_cards(session, [task.id]))
        read.lane_since, read.last_activity = (await card_rules.moments(session, [task]))[task.id]
        if has_references(task.body):
            read.warnings = unknown_references(task.body, set(body_card(specs, task)))
        return read

    async def lanes(self) -> list[LaneRead]:
        """The board lanes in order."""
        async with self._session() as session:
            return await lane_rules.effective_lanes(session)

    async def board_manifest(self) -> board_facts.BoardManifest:
        """The structure facts of the board (``tasks/manifest.py``), read now."""
        async with self._session() as session:
            return await board_facts.board_manifest(session)

    async def lane(self, value: str) -> LaneRead:
        """The lane an id or a name stands for (ADR-090; the old key is not taken); 422 with the names of the lanes when it is none."""
        async with self._session() as session:
            try:
                key = await lane_rules.require_lane(session, value)
            except lane_rules.LaneError as error:
                raise ArtifactError(error.code, error.message) from error
            return next(x for x in await lane_rules.effective_lanes(session) if x.status == key)

    async def create_lane(self, title: str) -> list[LaneRead]:
        """Append a lane; publishes ``board.lanes``."""
        return await self._change_lanes(lambda session: lane_rules.create_lane(session, title))

    async def update_lane(
        self,
        status: str,
        title: str | None = None,
        style: str | None = None,
        collapsed: bool | None = None,
    ) -> list[LaneRead]:
        """Change a lane's title, style and/or collapsed state; publishes ``board.lanes``."""

        async def change(session: AsyncSession) -> list[LaneRead]:
            try:
                key = (
                    await lane_rules.resolve_lane(session, status)
                ).key  # before a rename in this very call changes the name
            except lane_rules.LaneError:
                key = status  # update_lane below answers the 404
            lanes = await lane_rules.update_lane(
                session, status, title, style, collapsed
            )  # resolved once more inside: the value as given
            if (
                style is not None
            ):  # the old switch is the rule *Set card as done* without a condition (ADR-071)
                await card_rules.set_lane_finished(session, key, style == "finished")
                await session.commit()
            return lanes

        return await self._change_lanes(change)

    async def reorder_lanes(self, values: list[str]) -> list[LaneRead]:
        """Put the lanes in a new order (each named once); publishes ``board.lanes``."""
        return await self._change_lanes(lambda session: lane_rules.reorder_lanes(session, values))

    async def delete_lane(self, status: str) -> list[LaneRead]:
        """Delete a lane that holds no artifacts; publishes ``board.lanes``."""
        return await self._change_lanes(lambda session: lane_rules.delete_lane(session, status))

    async def _change_lanes(
        self, change: Callable[[AsyncSession], Awaitable[list[LaneRead]]]
    ) -> list[LaneRead]:
        async with self._session() as session:
            try:
                lanes = await change(session)
            except lane_rules.LaneError as error:
                raise ArtifactError(error.code, error.message) from error
        self._bus.publish(
            "board.lanes", {"lanes": [lane.model_dump(mode="json") for lane in lanes]}
        )
        return lanes

    async def lane_header(self) -> LaneHeaderRead:
        """What the lane headers show: the board's default and the choices of every lane (ADR-115)."""
        async with self._session() as session:
            return await lane_header.effective_header(session)

    async def replace_lane_header(self, payload: LaneHeaderWrite) -> LaneHeaderRead:
        """Store the whole set (validated); publishes ``board.lane_header`` so open boards draw their headers at once."""
        async with self._session() as session:
            try:
                result = await lane_header.replace_header(session, payload)
            except lane_header.LaneHeaderError as error:
                raise ArtifactError(error.code, error.message) from error
        self._bus.publish("board.lane_header", result.model_dump(mode="json"))
        return result

    async def sort_rules(self) -> SortRead:
        """The board's default sort rule and the rule of every lane (ADR-107)."""
        async with self._session() as session:
            return await sorting.effective_sort(session)

    async def replace_sort_rules(self, payload: SortWrite) -> SortRead:
        """Store the whole set of sort rules (validated); publishes ``board.sort`` so open boards order their lanes at once."""
        async with self._session() as session:
            try:
                result = await sorting.replace_sort(session, payload)
            except sorting.SortError as error:
                raise ArtifactError(error.code, error.message) from error
        self._bus.publish("board.sort", result.model_dump(mode="json", exclude_none=True))
        return result

    async def states(self) -> StatesRead:
        """The title of the state field and its values in order (ADR-097)."""
        async with self._session() as session:
            return await states.effective_states(session)

    async def create_state(
        self,
        name: str,
        tone: str | None = None,
        show_on_card: bool = False,
        hex_value: str | None = None,
    ) -> StatesRead:
        """Add a value; publishes ``board.states``."""
        return await self._change_states(
            lambda session: states.create_state(session, name, tone, show_on_card, hex_value)
        )

    async def update_state(
        self,
        ref: str,
        name: str | None = None,
        tone: str | None = None,
        make_default: bool | None = None,
        show_on_card: bool | None = None,
        hex_value: str | None = None,
    ) -> StatesRead:
        """Change a value's name, tone, default and/or whether it shows on a card; publishes ``board.states``."""
        return await self._change_states(
            lambda session: states.update_state(
                session, ref, name, tone, make_default, show_on_card, hex_value
            )
        )

    async def reorder_states(self, values: list[str]) -> StatesRead:
        """Put the values in a new order (each named once); publishes ``board.states``."""
        return await self._change_states(lambda session: states.reorder_states(session, values))

    async def delete_state(self, ref: str) -> StatesRead:
        """Delete a value no card and no rule uses; publishes ``board.states``."""
        return await self._change_states(lambda session: states.delete_state(session, ref))

    async def rename_state_field(self, title: str) -> StatesRead:
        """Rename the field (what the board calls the state); publishes ``board.states``."""
        return await self._change_states(lambda session: states.set_field_title(session, title))

    async def _change_states(
        self, change: Callable[[AsyncSession], Awaitable[StatesRead]]
    ) -> StatesRead:
        async with self._session() as session:
            try:
                result = await change(session)
            except states.StateError as error:
                raise ArtifactError(error.code, error.message) from error
        self._bus.publish("board.states", result.model_dump(mode="json"))
        self._bus.publish("board.resync", {})  # the names on the cards changed
        return result

    async def labels(self) -> LabelsRead:
        """The labels in order, each with how many cards carry it and how many rules ask for it (ADR-098)."""
        async with self._session() as session:
            return await label_rules.effective_labels(session)

    async def create_label(
        self,
        name: str,
        tone: str | None = None,
        show_on_card: bool = False,
        hex_value: str | None = None,
    ) -> LabelsRead:
        """Add a label; publishes ``board.labels``."""
        return await self._change_labels(
            lambda session: label_rules.create_label(session, name, tone, show_on_card, hex_value)
        )

    async def update_label(
        self,
        ref: str,
        name: str | None = None,
        tone: str | None = None,
        show_on_card: bool | None = None,
        hex_value: str | None = None,
    ) -> LabelsRead:
        """Change a label's name, tone and/or whether it shows on a card; publishes ``board.labels``."""
        return await self._change_labels(
            lambda session: label_rules.update_label(
                session, ref, name, tone, show_on_card, hex_value
            )
        )

    async def reorder_labels(self, values: list[str]) -> LabelsRead:
        """Put the labels in a new order (each named once); publishes ``board.labels``."""
        return await self._change_labels(
            lambda session: label_rules.reorder_labels(session, values)
        )

    async def delete_label(self, ref: str, confirm: bool = False) -> LabelsRead:
        """Delete a label no rule asks for (the cards that carry it lose it, with ``confirm``); publishes ``board.labels``."""
        return await self._change_labels(
            lambda session: label_rules.delete_label(session, ref, confirm=confirm)
        )

    async def _change_labels(
        self, change: Callable[[AsyncSession], Awaitable[LabelsRead]]
    ) -> LabelsRead:
        async with self._session() as session:
            try:
                result = await change(session)
            except label_rules.LabelError as error:
                raise ArtifactError(error.code, error.message) from error
        self._bus.publish("board.labels", result.model_dump(mode="json"))
        self._bus.publish("board.resync", {})  # the names on the cards changed
        return result

    async def pipelines(self) -> list[dict[str, Any]]:
        """The pipelines with their stages in running order and the actions of every stage."""
        async with self._session() as session:
            result = []
            pipelines = (
                (
                    await session.execute(
                        select(Graph).where(Graph.kind == GraphKind.PIPELINE).order_by(Graph.name)
                    )
                )
                .scalars()
                .all()
            )
            for pipeline in pipelines:
                graph = await graph_for_run(
                    session, pipeline.id
                )  # the stages and actions a run would start in (ADR-070)
                result.append(
                    {
                        "id": pipeline.id,
                        "name": pipeline.name,
                        "slug": pipeline.slug,
                        "stages": pipeline_chain(graph["nodes"], graph["edges"]),
                    }
                )
            return result

    async def resolve_target(self, pipeline: str, stage: str, action: str) -> tuple[str, str, str]:
        """A pipeline, a stage and an action given by id, slug or (any case) name as ids; all three are required and must fit together
        (the stage is one of the pipeline's, the action one of the stage's): 422 with what is available when one does not."""

        def named(items: list[dict[str, Any]], wanted: str, what: str) -> dict[str, Any]:
            for item in items:
                if (
                    wanted in (item["id"], item.get("slug"))
                    or str(item.get("name", "")).lower() == wanted.lower()
                ):
                    return item
            names = ", ".join(str(i.get("name", "")) for i in items) or "none"
            raise ArtifactError(422, f"Unknown {what} '{wanted}'. Available: {names}")

        chosen = named(await self.pipelines(), pipeline, "pipeline")
        stage_item = named(chosen["stages"], stage, "stage")
        action_item = named(stage_item["actions"], action, "action")
        return chosen["id"], stage_item["id"], action_item["id"]

    async def check_can_start(
        self,
        ref: str,
        pipeline_id: str,
        stage_id: str | None,
        action_id: str | None,
        resume: Mapping[str, Any] | None = None,
    ) -> None:
        """Raise what would refuse a real start of this artifact there, before anything is stored (ADR-103): an archived card, the emergency
        stop, a run on its way, the limits, or a pipeline/stage/action that cannot start (422 with the first reason)."""
        async with self._session() as session:
            task = await self._task(session, ref)
            self.forbid_archived(task)
            task_id = task.id
        self._engine.check_can_start(task_id)
        problems = await self._engine.check_start(
            task_id, pipeline_id, stage_id, action_id, resume=resume
        )
        if problems:
            raise ArtifactError(
                422 if resume is None else 409,
                problems[0],
                None if resume is None else "resume_gone",
            )

    async def run(self, ref: str) -> RunRead | None:
        """The state of the artifact's processing, or ``None`` if it never ran."""
        async with self._session() as session:
            task = await self._task(session, ref)
            run = await session.scalar(select(PipelineRun).where(PipelineRun.task_id == task.id))
            return None if run is None else await self._engine.read(session, run)

    async def run_results(self, ref: str) -> list[NodeResultRead] | None:
        """Every step of the artifact's run inside action definitions, or ``None`` if it never ran."""
        async with self._session() as session:
            task = await self._task(session, ref)
            run = await session.scalar(select(PipelineRun).where(PipelineRun.task_id == task.id))
            if run is None:
                return None
            return (await self._engine.node_results(session, run.execution_id))[0]

    # ── execution history ─────────────────────────────────────────────

    async def executions(self, ref: str, limit: int = 100) -> ExecutionList:
        """The newest ``limit`` executions of the artifact (newest first), their total."""
        async with self._session() as session:
            task = await self._task(session, ref)
            rows = (
                (
                    await session.execute(
                        select(Execution)
                        .where(Execution.task_id == task.id)
                        .order_by(Execution.number.desc())
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
            total = await session.scalar(
                select(func.count()).select_from(Execution).where(Execution.task_id == task.id)
            )
            numbers = await published_numbers(session, [r.pipeline_id for r in rows])
            return ExecutionList(
                items=[ExecutionRead.of(r, current=numbers.get(r.pipeline_id or "")) for r in rows],
                total=total or 0,
            )

    async def all_executions(
        self,
        *,
        status: str | None = None,
        started_by: str | None = None,
        pipeline: str | None = None,
        q: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = history_query.DEFAULT_LIMIT,
        cursor: str | None = None,
        dry_run: str | None = None,
        observed: str | None = None,
        end_cause: str | None = None,
        acknowledged: str | None = None,
    ) -> ExecutionsPage:
        """The executions of all artifacts, newest first, one page (see ``engine/history_query.py``)."""
        flt = history_query.ExecutionFilter.parse(
            status=status,
            started_by=started_by,
            pipeline=pipeline,
            q=q,
            since=since,
            until=until,
            dry_run=dry_run,
            observed=observed,
            end_cause=end_cause,
            acknowledged=acknowledged,
        )
        async with self._session() as session:
            return await history_query.list_executions(
                session, flt, limit=limit, cursor=cursor, now=history_module.utcnow()
            )

    @staticmethod
    def _named(steps: list[NodeResultRead], snapshot_json: str) -> list[ExecutionStepRead]:
        """The steps with the names of their stage and action, as far as the snapshot knows them."""
        try:
            labels = labels_of(json.loads(snapshot_json))
        except (ValueError, KeyError):
            labels = {}
        return [
            ExecutionStepRead(
                **step.model_dump(),
                stage_name=labels.get(step.stage_id or ""),
                action_name=labels.get(step.action_id or ""),
            )
            for step in steps
        ]

    async def workbench(self, ref: str) -> dict[str, Any]:
        """The Workbench of a card (ADR-123): the executions that wrote files, newest first, the uploads and the persisted files (ADR-179),
        metadata only, as the REST view reads it."""
        async with self._session() as session:
            task = await self._task(session, ref)
            return await workbench_module.explorer(session, task.id)

    async def workbench_file(self, ref: str, file_id: str) -> tuple[Any, str]:
        """One file of the card's Workbench and its text (ADR-123); ``not_found`` for an id the card has not (unknown, of another card, of an
        execution that is deleted), ``damaged`` for a file whose checksum does not match."""
        async with self._session() as session:
            task = await self._task(session, ref)
            try:
                found = await workbench_module.file_of(session, task.id, file_id)
            except workbench_module.WorkbenchError as error:
                raise ArtifactError(409, str(error), code="damaged") from None
            if found is None:
                raise ArtifactError(404, "File not found", code="not_found")
            return found

    async def execution(self, ref: str, execution_id: str) -> ExecutionDetail:
        """One execution with all its steps (names of stage and action filled in from its snapshot)."""
        async with self._session() as session:
            task = await self._task(session, ref)
            row = await self._execution(
                session, task.id, execution_id, with_snapshot=True, with_context=True
            )
            steps, _ = await self._engine.node_results(session, row.id)
            numbers = await published_numbers(session, [row.pipeline_id])
            return ExecutionDetail(
                **ExecutionRead.of(row, current=numbers.get(row.pipeline_id or "")).model_dump(),
                steps=self._named(steps, row.snapshot),
                context=RunContextRead.of(row.context),
            )

    async def execution_context(self, ref: str, execution_id: str) -> RunContextRead:
        """The run context of one execution (variables and the latest result of each node)."""
        async with self._session() as session:
            task = await self._task(session, ref)
            row = await self._execution(session, task.id, execution_id, with_context=True)
            return RunContextRead.of(row.context)

    async def execution_flow(self, ref: str, execution_id: str, outputs: bool) -> ExecutionFlow:
        """The frozen graphs of an execution, its steps (outputs only if asked for) and the path it took."""
        async with self._session() as session:
            task = await self._task(session, ref)
            row = await self._execution(session, task.id, execution_id, with_snapshot=True)
            if (
                row.status == RunStatus.QUEUED
            ):  # nothing is frozen yet: the pipeline is read when the processing begins (ADR-129)
                raise ArtifactError(
                    409,
                    "The execution waits in the queue: its flow can be shown when it begins",
                    "queued",
                )
            steps, _ = await self._engine.node_results(session, row.id)
            guard_state = await session.scalar(
                select(Execution.guard_state).where(Execution.id == row.id)
            )
            return build_flow(
                ExecutionRead.of(row),
                row.snapshot,
                self._named(steps, row.snapshot),
                outputs,
                (row.started_stage_id, row.started_action_id),
                guard_state,
                await self._attachments_enabled(session, row.snapshot),
            )

    async def execution_position(self, ref: str, execution_id: str) -> ExecutionPosition:
        """Where an execution is, from its frozen graphs: the place, what leaves it and the path walked (the flow's data, ADR-069 add. 2)."""
        return position_of(await self.execution_flow(ref, execution_id, False))

    async def graph_neighbours(
        self, kind: GraphKind, ref: str, version: str = "published"
    ) -> GraphNeighbours:
        """The neighbours of a pipeline or an action definition given by id, URL name or name; 404 when there is none (or that version)."""
        async with self._session() as session:
            wanted = ref.strip().lower()
            graph = next(
                (
                    g
                    for g in await GraphRepository(session).list_all(kind)
                    if wanted in (g.id.lower(), (g.slug or "").lower(), g.name.lower())
                ),
                None,
            )
            if graph is None:
                raise ArtifactError(404, f"{kind.value.capitalize()} not found")
            try:
                found = await graph_neighbours(session, graph, version)
            except ValueError as error:
                raise ArtifactError(422, str(error)) from error
            if found is None:
                raise ArtifactError(404, f"Version {version} not found")
            return found

    @staticmethod
    async def _attachments_enabled(session: AsyncSession, snapshot_json: str) -> dict[str, bool]:
        """Whether each guard attachment of a frozen run is switched on now (the engine checks that live), by attachment id."""
        try:
            ids = [g["id"] for g in json.loads(snapshot_json).get("guards", []) if g.get("id")]
        except (ValueError, AttributeError, TypeError):
            return {}
        if not ids:
            return {}
        rows = await session.execute(
            select(GuardAttachment.id, GuardAttachment.enabled).where(GuardAttachment.id.in_(ids))
        )
        return {i: bool(e) for i, e in rows.all()}

    async def execution_step(self, ref: str, execution_id: str, step_id: str) -> ExecutionStepRead:
        """One step of the execution with its complete output; 404 if it is not a step of this execution."""
        async with self._session() as session:
            task = await self._task(session, ref)
            row = await self._execution(session, task.id, execution_id, with_snapshot=True)
            step = await session.scalar(
                select(RunNodeResult)
                .where(RunNodeResult.id == step_id, RunNodeResult.execution_id == row.id)
                .options(undefer(RunNodeResult.detail))
            )
            if step is None:
                raise ArtifactError(404, "Step not found")
            # the rounds of an agent step are kept in a table of their own (card #430): the detail gets them back
            detail = await agent_turns.expand(session, row.id, step.node_id, step.detail)
            return self._named([NodeResultRead.of(step, detail=detail)], row.snapshot)[0]

    async def execution_agent_turns(
        self, ref: str, execution_id: str, node_id: str, after: int = 0
    ) -> AgentTurnsRead:
        """The rounds of the latest visit of an agent node of the execution above round ``after``: also while the node still works, and for a
        node whose run was stopped before its step was written (card #430)."""
        async with self._session() as session:
            task = await self._task(session, ref)
            row = await self._execution(session, task.id, execution_id)
            visit, turns = await agent_turns.rounds_of(session, row.id, node_id, None, after)
            return AgentTurnsRead(visit=visit, turns=turns)

    async def delete_execution(self, ref: str, execution_id: str, actor: Author = SYSTEM) -> None:
        """Delete one execution with its steps (409 while it runs)."""
        async with self._session() as session:
            task = await self._task(session, ref)
            row = await self._execution(session, task.id, execution_id)
            if row.status in UNFINISHED:
                raise ArtifactError(
                    409, "The execution is queued or running; stop it first", "running"
                )
            changes = Changes()
            await self._engine.history.remove(session, task.id, [row.id], changes, actor)
            await session.commit()
        self._engine.history.publish(changes)

    async def acknowledge_executions(self, ids: list[str] | None, channel: str) -> int:
        """Mark executions the system ended without a stop by the owner (``end_cause``, ADR-106) as seen: the ones in ``ids``, or every one
        not acknowledged yet when ``ids`` is ``None``. Returns how many were marked; an execution that is not such an end, is unknown or was
        acknowledged before is not counted, so asking twice is harmless. ``channel`` is ``user``, ``api`` or ``mcp``."""
        async with self._session() as session:
            query = select(Execution.id).where(
                Execution.end_cause.is_not(None), Execution.acknowledged_at.is_(None)
            )
            if ids is not None:
                query = query.where(Execution.id.in_(list(dict.fromkeys(ids))))
            found = list((await session.execute(query)).scalars())
            for start in range(0, len(found), 500):
                await session.execute(
                    update(Execution)
                    .where(Execution.id.in_(found[start : start + 500]))
                    .values(acknowledged_at=history_module.utcnow(), acknowledged_by=channel)
                )
            await session.commit()
        if found:
            self._bus.publish("executions.acknowledged", {"ids": found})
        return len(found)

    async def acknowledge_execution(self, execution_id: str, channel: str) -> int:
        """Acknowledge one execution: 404 when it does not exist, 409 ``not_uncontrolled`` when the system did not end it."""
        async with self._session() as session:
            row = await session.get(Execution, execution_id)
            if row is None:
                raise ArtifactError(404, "Execution not found")
            if row.end_cause is None:
                raise ArtifactError(
                    409,
                    "The system did not end this execution: there is nothing to acknowledge",
                    "not_uncontrolled",
                )
        return await self.acknowledge_executions([execution_id], channel)

    async def delete_executions(self, ids: list[str], actor: Author = SYSTEM) -> tuple[int, int]:
        """Delete the finished ones among these executions, whatever artifact they belong to; returns
        ``(deleted, skipped_running)``. An unknown id is already gone; a running execution is never touched."""
        wanted = list(dict.fromkeys(ids))
        async with self._session() as session:
            rows = (
                await session.execute(
                    select(Execution.id, Execution.task_id, Execution.status).where(
                        Execution.id.in_(wanted)
                    )
                )
            ).all()
            skipped = sum(1 for row in rows if row.status in UNFINISHED)
            by_task: dict[str, list[str]] = {}
            for row in rows:
                if row.status not in UNFINISHED:
                    by_task.setdefault(row.task_id, []).append(row.id)
            changes = Changes()
            for task_id, execution_ids in by_task.items():
                await self._engine.history.remove(session, task_id, execution_ids, changes, actor)
            await session.commit()
        self._engine.history.publish(changes)
        return sum(len(v) for v in by_task.values()), skipped

    async def clear_executions(self, ref: str, actor: Author = SYSTEM) -> int:
        """Delete every finished execution of the artifact (the running one stays); returns how many."""
        async with self._session() as session:
            task = await self._task(session, ref)
            ids = list(
                (
                    await session.scalars(
                        select(Execution.id).where(
                            Execution.task_id == task.id, Execution.status.notin_(UNFINISHED)
                        )
                    )
                ).all()
            )
            changes = Changes()
            await self._engine.history.remove(session, task.id, ids, changes, actor)
            await session.commit()
        self._engine.history.publish(changes)
        return len(ids)

    # ── changing ──────────────────────────────────────────────────────

    async def create(
        self,
        data: TaskCreate,
        created_by: CreatedBy = CreatedBy.USER,
        actor: Author = SYSTEM,
        key: str | None = None,
    ) -> TaskRead:
        """Create an artifact: lane, optional parent, optional pipeline with its first stage and action.

        ``actor`` is who asked (it goes into the activity, ADR-058). ``key`` is the request's idempotency key, with where it came from
        in front (ADR-111): the same key with the same request gives the artifact it made before and makes none.
        """
        recorded: list[ActivityRead] = []
        request_digest = idempotency.digest(data.model_dump(mode="json")) if key else ""
        if key is not None:
            async with self._session() as session:
                found = await idempotency.earlier(session, key, request_digest)
                await session.commit()  # an expired key was removed
            if found is not None:
                return await self.get(found)
        async with self._session() as session:
            try:
                status = (
                    await lane_rules.first_lane(session)
                    if data.status is None
                    else await lane_rules.require_lane(session, data.status)
                )
                state_id = (
                    await states.default_state_id(session)
                    if data.state is None
                    else (await states.resolve_state(session, data.state)).id
                )
                target = await resolve_target(
                    session, data.pipeline_id, data.stage_id, data.action_id
                )
                task = await TaskRepository(session).create(
                    data, status=status, state_id=state_id, created_by=created_by, target=target
                )
                task.field_values = await values_of_new(session, data.fields)
                wanted = await label_rules.resolve_labels(session, data.labels or [])
                lanes = await self._lane_titles(session)
                recorded.append(
                    await record(
                        session, task.id, "created", actor, {"lane": lanes.get(task.status)}
                    )
                )
                added, _ = await label_rules.set_labels(session, task, wanted)
                if added:
                    recorded.append(
                        await record(
                            session, task.id, "labels", actor, {"added": added, "removed": []}
                        )
                    )
                entered, _ = await lane_entry.apply(
                    session, task, keep_state=data.state is not None
                )
                recorded.extend(entered)  # the rules of the lane the card is created in (ADR-109)
                if key is not None:
                    await idempotency.remember(session, key, request_digest, task.id)
                await session.commit()
                self._tell_rules(session)
            except (lane_rules.LaneError, states.StateError, label_rules.LabelError) as error:
                raise ArtifactError(error.code, error.message) from error
            except (TargetError, ParentError) as error:
                raise ArtifactError(422, str(error)) from error
            except IntegrityError as error:
                if (
                    key is not None
                ):  # the same request at the same moment stored the key first: its artifact is the answer
                    await session.rollback()
                    found = await idempotency.earlier(session, key, request_digest)
                    if found is not None:
                        return await self.get(found)
                raise ArtifactError(
                    409, LANE_GONE
                ) from error  # the lane was deleted in the meantime
            created = await self._read_after_save(session, task)
        self._bus.publish("task.created", created.model_dump(mode="json", exclude={"warnings"}))
        self._publish_activity(recorded)
        return await self._after_save(created, {created.status})

    def _tell_rules(self, session: AsyncSession) -> None:
        """The rules with *Notify* that were executed in the transaction that has just committed (the entry rules of a lane) tell it now: a transaction
        that is rolled back tells nothing."""
        card_rules.tell(Notifications(self._bus), session.info.pop(card_rules.NOTICES, []))

    async def _after_save(self, saved: TaskRead, visited: set[str]) -> TaskRead:
        """The card was saved (created, changed, taken out of the archive): its rules that move cards look at it (card #369). ``visited`` is the lanes
        the chain has been in so far. Returns the card as it is after the moves (``saved`` itself when nothing moved it)."""
        if not await self._mover.run(saved.id, visited):
            return saved
        now = await self.get(saved.id)
        now.warnings = saved.warnings
        return now

    async def _move_by_rule(self, task_id: str, lane_id: str, rule: RuleRef) -> None:
        """One move by a rule: the normal change of the lane (events, history under the actor *card rule*, the entry rules of the lane), without
        looking for the next move: the chain of the mover does that."""
        await self._update(
            task_id, TaskUpdate(status=lane_id), RULE_ACTOR, None, rule=rule, chain=False
        )

    async def update(
        self, ref: str, payload: TaskUpdate, actor: Author = SYSTEM, run: str | None = None
    ) -> TaskRead:
        """Edit, move, reorder, re-target, label or archive an artifact: every change that is sent is checked first and then done in ONE
        transaction (ADR-111), so a value that does not fit changes nothing.

        After a change that was saved the rules that move cards look at the card (card #369, ADR-071 addendum 9): the answer is the card where it
        ended up.
        """
        return await self._update(ref, payload, actor, run)

    async def _update(
        self,
        ref: str,
        payload: TaskUpdate,
        actor: Author,
        run: str | None,
        *,
        rule: RuleRef | None = None,
        chain: bool = True,
    ) -> TaskRead:
        """:meth:`update`; ``rule`` is the rule that makes the move (the history then says so), ``chain`` whether the rules look at the card
        afterwards (not for the move of a rule: the chain of the mover does it).

        Lane, order, parent, target and fields are locked while a run works on the card. ``run`` is the execution that asks (only the
        engine gives it, for the Artifact node and an agent's board tools): that run may change its own card. A new target is where the card
        starts NEXT time (the run goes on with what it froze). Archiving the card of the run that asks is done when that run ends.
        Every real change is recorded in the artifact's activity under ``actor`` (ADR-058).
        """
        recorded: list[ActivityRead] = []
        async with AsyncExitStack() as held, self._session() as session:
            repo = TaskRepository(session)
            task = await self._task(session, ref)
            # one change of a card's field values or labels at a time, and it reads what the one before it wrote (the card was read before the lock
            # was got)
            if payload.fields is not None or any(
                change is not None
                for change in (payload.labels, payload.labels_add, payload.labels_remove)
            ):
                await held.enter_async_context(card_field_writes(task.id))
                await session.refresh(task)
            self.forbid_archived(task)
            self._forbid_deleted(task)
            own_run = False
            if payload.model_fields_set & LOCKED_FIELDS or payload.archive:
                own_run = await self._forbid_while_processing(session, task.id, run)
            archive_now = bool(payload.archive) and not own_run
            if payload.status is not None:
                try:
                    payload.status = await lane_rules.require_lane(session, payload.status)
                except lane_rules.LaneError as error:
                    raise ArtifactError(error.code, error.message) from error
            new_state_id = None
            if payload.state is not None:
                try:
                    new_state_id = (await states.resolve_state(session, payload.state)).id
                except states.StateError as error:
                    raise ArtifactError(error.code, error.message) from error
            wanted_labels = None
            try:
                if payload.labels is not None:
                    wanted_labels = await label_rules.resolve_labels(session, payload.labels)
                elif payload.labels_add is not None or payload.labels_remove is not None:
                    wanted_labels = await label_rules.changed_set(
                        session, task, payload.labels_add or [], payload.labels_remove or []
                    )
            except label_rules.LabelError as error:
                raise ArtifactError(error.code, error.message) from error
            start_at = None
            if payload.model_fields_set & TARGET_FIELDS:
                try:
                    start_at = await resolve_target(session, *requested_target(task, payload))
                except TargetError as error:
                    raise ArtifactError(422, str(error)) from error
            values = None
            if payload.fields is not None:
                values = await values_of_update(session, task, payload.fields)
            before = _snapshot_of(task)
            try:
                result = await repo.update(task, payload, start_at=start_at, state_id=new_state_id)
                if values is not None and values != task.field_values:
                    task.field_values = values
                    result.changed.add("fields")
                label_change: tuple[list[str], list[str]] = ([], [])
                if wanted_labels is not None:
                    label_change = await label_rules.set_labels(session, task, wanted_labels)
                    if label_change[0] or label_change[1]:
                        result.changed.add("labels")
                if not result.changed and not result.renumbered and not payload.archive:
                    return await self._read_after_save(session, task)
                recorded = await self._record_changes(
                    session, task, before, actor, labels=label_change, rule=rule
                )
                if (
                    "status" in result.changed
                ):  # the card came into a lane: its rules set the state and labels (ADR-109)
                    entered, by_rule = await lane_entry.apply(
                        session, task, keep_state=new_state_id is not None
                    )
                    recorded.extend(entered)
                    result.changed |= by_rule
                if archive_now:  # after the other changes, in the same transaction
                    recorded.extend(
                        await card_sweeper.archive(session, [task], datetime.now(UTC), actor)
                    )
                await session.commit()
                self._tell_rules(session)
                if archive_now:
                    await session.refresh(task)
            except (PlacementError, ParentError) as error:
                raise ArtifactError(422, str(error)) from error
            except IntegrityError as error:  # the lane was deleted in the meantime
                raise ArtifactError(409, LANE_GONE) from error
            updated = await self._read_after_save(session, task)
        run_ended = (
            False  # the run asked for the archive at its end, and its end has passed already
        )
        if payload.archive and not archive_now and run is not None:
            run_ended = not self._engine.defer_to_end(updated.id, run, EndAction.ARCHIVE, actor)
            updated.warnings.append("The artifact is archived when the run ends")
        # lane/position only -> "moved"; anything touching the content -> "updated"
        moved_only = result.changed <= {"status", "position"} and not archive_now
        self._bus.publish(
            "task.moved" if moved_only else "task.updated",
            updated.model_dump(mode="json", exclude={"warnings"}),
        )
        self._publish_activity(recorded)
        if archive_now:
            self._bus.publish("board.updated", {"archived": 1, "deleted": 0})
        if result.renumbered or archive_now:
            self._bus.publish("board.resync", {})  # the other cards of the lane moved
        if run_ended and run is not None:
            await self._engine.apply_end(updated.id, run)
        if not chain:
            return updated
        return await self._after_save(updated, {before["status"], updated.status})

    async def delete(self, ref: str, by_rule: bool = False, run: str | None = None) -> str:
        """Delete an artifact (not while it runs, not an archived one unless a board rule does it); its children become
        parentless. Returns its id.

        ``run`` (only the engine gives it, ADR-111): the run that works on the card deletes it. That is done when the run ends, and until
        then nothing else may be done to the card. Whether a run may delete a card at all is the caller's rule (the node: the card of the run,
        or another card when the user allowed it, ADR-157). A run does not delete a card a start of which waits in the queue (409); by hand
        that card goes with its queue entry."""
        async with self._session() as session:
            task = await self._task(session, ref)
            if not by_rule:
                self.forbid_archived(task)
            self._forbid_deleted(task)
            if run is not None and await self._forbid_while_processing(session, task.id, run):
                if not self._engine.defer_to_end(task.id, run, EndAction.DELETE):
                    await self._engine.apply_end(task.id, run)
                return task.id
            await self._forbid_while_processing(session, task.id)
            if (
                run is not None
            ):  # a run deletes a card nobody looks at: a start that waits for it is not lost without a word (by hand it is, ADR-129)
                await self._forbid_while_queued(session, task.id)
            task_id = task.id
            detached = await TaskRepository(session).delete(task)
            await session.commit()
        self._engine.forget_queued(task_id)  # its queued start went with it (ADR-129)
        self._bus.publish("task.deleted", {"id": task_id})
        if detached:
            self._bus.publish("board.resync", {})  # the children lost their parent
        return task_id

    async def archive(self, ref: str, actor: Author = SYSTEM, run: str | None = None) -> TaskRead:
        """Archive a card by hand: it leaves the board, remembers its lane and can only be read until it is taken out again.
        409 ``archived`` when it already is, 409 while it is being processed. Its children stay on the board.

        ``run`` (only the engine gives it, ADR-111): the run that works on the card archives it when it ends."""
        if run is not None:
            return await self.update(ref, TaskUpdate(archive=True), actor=actor, run=run)
        async with self._session() as session:
            task = await self._task(session, ref)
            self.forbid_archived(task)
            self._forbid_deleted(task)
            await self._forbid_while_processing(session, task.id)
            now = datetime.now(UTC)
            await card_sweeper.archive(session, [task], now, actor)
            await session.commit()
            await session.refresh(task)
            read = await self._read_after_save(session, task)
        self._bus.publish("task.updated", read.model_dump(mode="json", exclude={"warnings"}))
        self._bus.publish("board.updated", {"archived": 1, "deleted": 0})
        self._bus.publish("board.resync", {})
        return read

    async def unarchive(self, ref: str, actor: Author = SYSTEM) -> TaskRead:
        """Take a card out of the archive: back into the lane it came from at the very top (the first lane when that lane is
        gone), ``archived_at`` and ``archived_from_status`` cleared. 409 ``not archived`` for a visible card."""
        async with self._session() as session:
            task = await self._task(session, ref)
            if task.archived_at is None:
                raise ArtifactError(409, "not archived")
            keys = await lane_rules.lane_keys(session)
            lane = task.archived_from_status if task.archived_from_status in keys else keys[0]
            top = await session.scalar(
                select(func.min(Task.position)).where(Task.status == lane, Task.id != task.id)
            )
            titles = await self._lane_titles(session)
            task.status = lane
            task.position = (top - 1.0) if top is not None else 0.0
            task.archived_at = None
            task.archived_from_status = None
            entry = await record(
                session,
                task.id,
                "unarchived",
                actor,
                {"to": titles.get(lane)},
            )
            entered, _ = await lane_entry.apply(
                session, task
            )  # a card back in a lane gets what the lane gives (ADR-109)
            await session.commit()
            self._tell_rules(session)
            await session.refresh(task)
            read = await self._read_after_save(session, task)
        self._bus.publish("task.updated", read.model_dump(mode="json", exclude={"warnings"}))
        self._publish_activity([entry, *entered])
        self._bus.publish("board.updated", {"archived": 0, "deleted": 0, "restored": 1})
        self._bus.publish("board.resync", {})
        return await self._after_save(read, {read.status})

    # ── card rules (ADR-071) ──────────────────────────────────────────

    async def card_rules(self) -> card_rules.CardRules:
        """Every card rule: per lane and for the board."""
        async with self._session() as session:
            return await card_rules.load_rules(session)

    async def lane_card_rules(self, lane: str) -> list[Rule]:
        """The rules of one lane (404 for an unknown lane)."""
        async with self._session() as session:
            try:
                key = await lane_rules.require_lane(session, lane)
            except lane_rules.LaneError as error:
                raise ArtifactError(404, error.message) from error
            return (await card_rules.load_rules(session)).lanes.get(key, [])

    async def save_lane_rules(self, lane: str, rules: list[Rule]) -> list[Rule]:
        """Replace the rules of one lane (404 for an unknown lane, 422 for an action a lane does not offer); a sweep follows."""
        async with self._session() as session:
            try:
                lane = await lane_rules.require_lane(session, lane)
                try:
                    await lane_rules.check_rules(session, rules, own=lane)
                except (
                    lane_rules.LaneError
                ) as error:  # the rule is wrong, not the lane it is put on
                    raise ArtifactError(error.code, error.message) from error
                await states.check_rules(session, rules)
                await label_rules.check_rules(session, rules)
                stored = await card_rules.save_lane_rules(session, lane, rules)
            except lane_rules.LaneError as error:
                raise ArtifactError(
                    404 if error.code == 422 else error.code, error.message
                ) from error
            except (states.StateError, label_rules.LabelError) as error:
                raise ArtifactError(error.code, error.message) from error
            except ValueError as error:
                raise ArtifactError(422, str(error)) from error
            await session.commit()
            lanes = await lane_rules.effective_lanes(session)
        self._bus.publish("board.lanes", {"lanes": [x.model_dump(mode="json") for x in lanes]})
        await self._rules_changed()
        return stored.lanes.get(lane, [])

    async def save_board_rules(self, rules: list[Rule]) -> list[Rule]:
        """Replace the rules of the board (422 for an action the board does not offer); a sweep follows."""
        async with self._session() as session:
            try:
                await lane_rules.check_rules(session, rules)
                await states.check_rules(session, rules)
                await label_rules.check_rules(session, rules)
                stored = await card_rules.save_board_rules(session, rules)
            except (lane_rules.LaneError, states.StateError, label_rules.LabelError) as error:
                raise ArtifactError(error.code, error.message) from error
            except ValueError as error:
                raise ArtifactError(422, str(error)) from error
            await session.commit()
        await self._rules_changed()
        return stored.board

    async def _rules_changed(self) -> None:
        self._bus.publish("cards.rules.changed", {})
        await self.sweep()
        self._bus.publish("board.resync", {})  # the marks of the cards follow the rules

    async def preview_rule(self, rule: Rule, lane: str | None) -> card_sweeper.Preview:
        """How many cards a rule would hit now (``lane``: one lane; ``None``: the board); ``delete``: archived ones only."""
        async with self._session() as session:
            if lane is not None:
                try:
                    lane = await lane_rules.require_lane(session, lane)
                except lane_rules.LaneError as error:
                    raise ArtifactError(404, error.message) from error
            try:
                await lane_rules.check_rules(session, [rule])
            except lane_rules.LaneError as error:
                raise ArtifactError(error.code, error.message) from error
            return await card_sweeper.preview(session, rule, lane)

    async def sweep(self, dry_run: bool = False) -> card_sweeper.Plan:
        """Do what the rules say to the data: archive cards, delete archived ones (never one with children or a run that is
        running; every deletion is logged). ``dry_run`` only reports. Publishes ``board.updated`` when something changed."""
        now = datetime.now(UTC)
        async with self._session() as session:
            rules = await card_rules.load_rules(session)
            todo = await card_sweeper.plan(session, rules, now)
            if dry_run or not (todo.archive or todo.delete):
                return todo
            entries = await card_sweeper.archive(session, todo.archive, now)
            await session.commit()
        self._publish_activity(entries)
        told = Notifications(self._bus)
        for task in todo.archive:
            card_rules.tell(told, todo.notices.get(task.id, []))
        for task in todo.delete:
            try:
                await self.delete(task.id, by_rule=True)
            except ArtifactError:  # it started to run in the meantime: not now
                continue
            card_rules.tell(told, todo.notices.get(task.id, []))
            async with self._session() as session:
                lane = await session.get(Lane, task.status)
                await card_rules.append_log(
                    session,
                    [
                        card_sweeper.log_entry(
                            task,
                            todo.rule_of.get(task.id, "delete"),
                            now,
                            lane.title if lane else "",
                        )
                    ],
                )
                await session.commit()
            logging.getLogger(__name__).info(
                "Card rule deleted #%s %r (%s)",
                task.number,
                task.title[:80],
                todo.rule_of.get(task.id),
            )
        if todo.archive or todo.delete:
            self._bus.publish(
                "board.updated", {"archived": len(todo.archive), "deleted": len(todo.delete)}
            )
            self._bus.publish("board.resync", {})
        return todo

    async def deletion_log(self) -> list[dict[str, Any]]:
        """What the card rules deleted lately (the last 100): number, title, lane, rule and time."""
        async with self._session() as session:
            return await card_rules.read_log(session)

    # ── processing ────────────────────────────────────────────────────

    @staticmethod
    async def _graph_of_ref(session: AsyncSession, ref: str) -> Graph:
        """A pipeline or an action definition by id, slug or name (what the integration API and MCP are given)."""
        wanted = ref.strip().lower()
        for kind in (GraphKind.PIPELINE, GraphKind.ACTION):
            for graph in await GraphRepository(session).list_all(kind):
                if wanted in (graph.id.lower(), (graph.slug or "").lower(), graph.name.lower()):
                    return graph
        raise ArtifactError(404, "Pipeline or action not found")

    async def dry_run_card(self, graph_ref: str) -> tuple[str | None, int | None]:
        """The hidden card the card-less dry runs of this graph belong to, as (id, number), or (None, None) while none was made (ADR-089)."""
        async with self._session() as session:
            graph = await self._graph_of_ref(session, graph_ref)
            card = await technical.existing_card_of_graph(session, graph.id)
            return (card.id, card.number) if card else (None, None)

    async def check_dry_run(
        self,
        graph_ref: str,
        *,
        task_ref: str | None = None,
        stage_id: str | None = None,
        action_id: str | None = None,
        inputs: Mapping[str, Any] | None = None,
        version: str | None = None,
    ) -> list[str]:
        """What would refuse the dry run of this pipeline or action (by itself) started like this, in plain words; reads only."""
        async with self._session() as session:
            graph = await self._graph_of_ref(session, graph_ref)
            task_id = (await self._task(session, task_ref)).id if task_ref else None
            by_itself = graph.kind == GraphKind.ACTION
        return await self._engine.check_start(
            task_id,
            graph.id,
            None if by_itself else stage_id,
            None if by_itself else action_id,
            inputs,
            version or "draft",
            definition_id=graph.id if by_itself else None,
        )

    async def start_dry_run(
        self,
        graph_ref: str,
        *,
        task_ref: str | None = None,
        stage_id: str | None = None,
        action_id: str | None = None,
        inputs: Mapping[str, Any] | None = None,
        version: str | None = None,
        started_by: StartedBy = StartedBy.USER,
    ) -> RunRead:
        """A dry run (ADR-086) of a pipeline, or of an action definition by itself (ADR-089: its own nodes up to its Output), on the card
        ``task_ref`` or, without one, on the hidden card of the graph, made when it is first needed. ``version`` is ``draft`` or
        ``published`` (the caller's default)."""
        async with self._session() as session:
            graph = await self._graph_of_ref(session, graph_ref)
            if task_ref:
                task = await self._task(session, task_ref)
                self.forbid_archived(task)
            else:
                task = await technical.card_of_graph(session, graph)
                await session.commit()
            task_id, by_itself = task.id, graph.kind == GraphKind.ACTION
        return await self.start(
            task_id,
            graph.id,
            None if by_itself else stage_id,
            None if by_itself else action_id,
            started_by,
            dry_run=True,
            inputs=inputs,
            version=version,
            definition_id=graph.id if by_itself else None,
        )

    async def start(
        self,
        ref: str,
        pipeline_id: str | None = None,
        stage_id: str | None = None,
        action_id: str | None = None,
        started_by: StartedBy = StartedBy.USER,
        *,
        dry_run: bool = False,
        inputs: Mapping[str, Any] | None = None,
        version: str | None = None,
        definition_id: str | None = None,
        retarget: bool = True,
        resume: Mapping[str, Any] | None = None,
    ) -> RunRead:
        """Start processing; without a choice, with the pipeline, stage and action the artifact has. A dry run (ADR-086) skips what
        writes and leaves the artifact's own target as it is; with ``definition_id`` it runs that action by itself (ADR-089).
        ``retarget=False`` does the same for a real run (the answer to a question starts elsewhere without moving the card, ADR-103). ``resume`` is the
        answer to a yes/no question (ADR-105, see ``RunEngine.start``)."""
        async with self._session() as session:
            task = await self._task(session, ref)
            self.forbid_archived(task)
            if definition_id is not None:
                pipeline_id = definition_id
            if pipeline_id is None:
                pipeline_id = task.pipeline_id
                stage_id = stage_id or task.stage_id
                action_id = action_id or task.action_id
            task_id = task.id
            before = _target_of(task)
            waiting = task_id in await card_waits.parked_cards(session, [task_id])
        if pipeline_id is None:
            raise ArtifactError(422, "Choose a pipeline first")
        run = await self._engine.start(
            task_id,
            pipeline_id,
            stage_id,
            action_id,
            started_by,
            dry_run=dry_run,
            inputs=inputs,
            version=version,
            definition_id=definition_id,
            retarget=retarget,
            resume=resume,
        )
        # the engine re-targets the artifact in the transaction that claims its run; a card that waited for its children waits no more (ADR-182)
        async with self._session() as session:
            task = await self._task(session, task_id)
            if _target_of(task) != before or (waiting and not dry_run):
                read = await self._read_after_save(session, task)
                self._bus.publish(
                    "task.updated", read.model_dump(mode="json", exclude={"warnings"})
                )
        return run

    async def announce(self, ref: str) -> None:
        """Tell the open pages how the card stands now (``task.updated`` with the card as it is read): nothing in the card was changed, what a read
        derives from another table was (ADR-182: the card waits for its children, a wake is kept for it)."""
        async with self._session() as session:
            task = await self._task(session, ref)
            read = await self._read_after_save(session, task)
        self._bus.publish("task.updated", read.model_dump(mode="json", exclude={"warnings"}))

    async def execution_id_of(self, ref: str, number: int) -> str:
        """The id of execution number ``number`` of the artifact ``ref`` (404 when there is none)."""
        async with self._session() as session:
            task = await self._task(session, ref)
            found = await session.scalar(
                select(Execution.id).where(Execution.task_id == task.id, Execution.number == number)
            )
        if found is None:
            raise ArtifactError(404, f"Execution #{number} not found")
        return found

    async def rerun_execution(
        self, execution_id: str, started_by: StartedBy = StartedBy.USER
    ) -> RunRead:
        """Rerun a finished execution (ADR-099): a NEW execution of the same artifact, the old one stays as it is.

        It runs the PUBLISHED version of the pipeline (or action) and never the frozen copy of the old run, which for a failed run would
        fail the same way: 409 ``never_published`` when there is none. It starts where the old one started (pipeline, stage, action) and,
        for a dry run, with the inputs it was given. A dry run stays a dry run (it still writes nothing). A real run, and an observed
        run (which was a start nobody asked to be a dry run), start as a normal start: the observe mode of the pipeline decides, as for
        any start. The rules of a start stay: a running, archived or locked artifact refuses with its own 409, and so does the emergency
        stop. 409 ``running`` for an execution that has not finished, 409 ``pipeline_gone`` when its pipeline was deleted."""
        async with self._session() as session:
            row = await session.get(
                Execution,
                execution_id,
                options=[undefer(Execution.snapshot), undefer(Execution.context)],
            )
            if row is None:
                raise ArtifactError(404, "Execution not found")
            if row.status in UNFINISHED:
                raise ArtifactError(
                    409, "The execution is still queued or running: stop it first", "running"
                )
            graph = await session.get(Graph, row.pipeline_id) if row.pipeline_id else None
            if graph is None:
                raise ArtifactError(
                    409,
                    "Its pipeline or action no longer exists, so it cannot be rerun",
                    "pipeline_gone",
                )
            if await current_version(session, graph) is None:
                raise ArtifactError(
                    409,
                    f'"{graph.name}" has never been published: a rerun runs the published version, so publish it first',
                    "never_published",
                )
            task = await self._task(session, row.task_id)
            self.forbid_archived(task)
            task_id, graph_id, by_itself = task.id, graph.id, graph.kind == GraphKind.ACTION
            stage_id, action_id = row.started_stage_id, row.started_action_id
            manual_dry_run = row.dry_run and not row.observed
            inputs = _inputs_of(row.snapshot, row.context) if manual_dry_run else None
        if by_itself or manual_dry_run:
            return await self.start_dry_run(
                graph_id,
                task_ref=task_id,
                stage_id=stage_id,
                action_id=action_id,
                inputs=inputs,
                version="published",
                started_by=started_by,
            )
        return await self.start(task_id, graph_id, stage_id, action_id, started_by)

    async def stop(self, ref: str) -> RunRead:
        """Stop processing; the artifact keeps its stage and action."""
        async with self._session() as session:
            task_id = (await self._task(session, ref)).id
        return await self._engine.stop(task_id)

    # ── the emergency stop (ADR-076) ─────────────────────────────────────

    async def stop_switch_state(self) -> stop_switch.StopState:
        """Whether the emergency stop is on, since when, whether the switch is offered and how many executions run."""
        async with self._session() as session:
            active, since = await stop_switch.load(session)
            available = await personal_settings.stop_switch_available(session)
        return stop_switch.StopState(
            active=active,
            since=since,
            available=available,
            running=await self._engine.running_count(),
        )

    async def set_stop_switch(self, active: bool) -> stop_switch.StopState:
        """Switch the emergency stop on (aborts every running execution) or off. On needs the personal setting *Show the emergency stop*.

        Off is always allowed, so a stop can never get stuck behind a hidden switch. Publishes ``settings.changed``
        with ``stop``.
        """
        state = await self.stop_switch_state()
        if active and not state.available:
            raise ArtifactError(
                409,
                'The emergency stop is switched off: switch on "Show the emergency stop" in the personal settings first',
                "stop_unavailable",
            )
        if active == state.active:
            return state
        not_stopped: list[str] = []
        aborted = await self._engine.set_stop(active, not_stopped)
        state = (await self.stop_switch_state()).model_copy(
            update={"aborted": aborted, "not_stopped": not_stopped}
        )
        self._bus.publish("settings.changed", {"stop": state.model_dump(mode="json")})
        return state

    async def refuse_hiding_active_stop(self) -> None:
        """409 while the emergency stop is on: the switch cannot be hidden then, a stop is never cleared by a settings change."""
        if await self._engine.stop_active():
            raise ArtifactError(
                409,
                "The emergency stop is on: switch it off before you hide it",
                "stop_active",
            )

    # ── helpers ───────────────────────────────────────────────────────

    def _publish_activity(self, entries: list[ActivityRead]) -> None:
        for entry in entries:
            self._bus.publish("activity.created", entry.model_dump(mode="json"))

    @staticmethod
    async def _lane_titles(session: AsyncSession) -> dict[str, str]:
        return {lane.status: lane.title for lane in await lane_rules.effective_lanes(session)}

    @staticmethod
    async def _lane_names(session: AsyncSession) -> dict[str, tuple[str, str]]:
        """Storage key -> (id, name) of every lane: how a card says which lane it is in (ADR-090)."""
        return {
            lane.status: (lane.id, lane.title) for lane in await lane_rules.effective_lanes(session)
        }

    @staticmethod
    async def _state_names(session: AsyncSession) -> dict[str, str]:
        """Id -> name of every state: how a card says which state it is in (ADR-097)."""
        return {row.id: row.name for row in await states.ensure_default(session)}

    @staticmethod
    async def _title_of(session: AsyncSession, task_id: str | None) -> str | None:
        task = None if task_id is None else await session.get(Task, task_id)
        return None if task is None else task.title

    @staticmethod
    async def _names_of(
        session: AsyncSession, pipeline_id: str | None, *node_ids: str | None
    ) -> tuple[str | None, list[str | None]]:
        """The name of a pipeline and the labels of some of its nodes (``None`` where unknown)."""
        if pipeline_id is None:
            return None, [None] * len(node_ids)
        graph = await graph_for_run(session, pipeline_id)
        labels = {n["id"]: n["label"] for n in graph["nodes"]}
        return graph["name"] or None, [labels.get(i) if i else None for i in node_ids]

    async def _record_changes(
        self,
        session: AsyncSession,
        task: Task,
        before: dict[str, Any],
        actor: Author,
        labels: tuple[list[str], list[str]] = ([], []),
        rule: RuleRef | None = None,
    ) -> list[ActivityRead]:
        """One activity entry per real change between ``before`` and the task now (in the caller's transaction). ``rule``: the rule that made the
        move, which the entry of the lane names (the actor is then the *card rule*)."""
        entries: list[ActivityRead] = []

        async def add(kind: str, data: dict[str, Any]) -> None:
            entries.append(await record(session, task.id, kind, actor, data))

        if task.status != before["status"]:
            lanes = await self._lane_titles(session)
            moved: dict[str, Any] = {
                "from": lanes.get(before["status"]),
                "to": lanes.get(task.status),
            }
            if rule is not None:
                moved["rule"] = rule.data(lanes)
            await add("lane", moved)
        if task.state_id != before["state_id"]:
            names = await self._state_names(session)
            await add(
                "state",
                {"from": names.get(before["state_id"] or ""), "to": names.get(task.state_id or "")},
            )
        if labels[0] or labels[1]:
            await add("labels", {"added": labels[0], "removed": labels[1]})
        if task.pinned != before["pinned"]:
            await add("pinned" if task.pinned else "unpinned", {})
        if task.title != before["title"]:
            await add("title", {"from": short(before["title"]), "to": short(task.title)})
        if task.body != before["body"]:
            await add("description", {})
        if task.parent_id != before["parent_id"]:
            await add(
                "parent",
                {
                    "from": await self._title_of(session, before["parent_id"]),
                    "to": await self._title_of(session, task.parent_id),
                },
            )
        if _target_of(task) != before["target"]:
            old_pipeline, new_pipeline = before["target"][0], task.pipeline_id
            if old_pipeline != new_pipeline:
                name, _ = await self._names_of(session, new_pipeline)
                await add("pipeline", {"to": name})
            elif task.stage_id != before["target"][1]:
                name, (stage,) = await self._names_of(session, new_pipeline, task.stage_id)
                await add("stage", {"to": stage, "pipeline": name})
            else:
                name, (action,) = await self._names_of(session, new_pipeline, task.action_id)
                await add("action", {"to": action, "pipeline": name})
        now = json.loads(task.field_values or "{}")
        for name in sorted(set(before["fields"]) | set(now)):
            if before["fields"].get(name) == now.get(name):
                continue
            field_row = await session.get(ArtifactField, name)
            await add(
                "field",
                {
                    "field": name,
                    "label": field_row.label if field_row else name,
                    "from": short(before["fields"].get(name)),
                    "to": short(now.get(name)),
                },
            )
        return entries

    @staticmethod
    async def _task(session: AsyncSession, ref: str) -> Task:
        repo = TaskRepository(session)
        number = ref.lstrip("#")
        task = None
        if number.isdigit():
            task = await session.scalar(select(Task).where(Task.number == int(number)))
        if task is None:
            task = await repo.get(ref)
        if task is None:
            raise ArtifactError(404, "Artifact not found")
        return task

    @staticmethod
    async def _execution(
        session: AsyncSession,
        task_id: str,
        execution_id: str,
        *,
        with_snapshot: bool = False,
        with_context: bool = False,
    ) -> Execution:
        query = select(Execution).where(Execution.id == execution_id, Execution.task_id == task_id)
        if with_snapshot:
            query = query.options(undefer(Execution.snapshot))
        if with_context:
            query = query.options(undefer(Execution.context))
        row = await session.scalar(query)
        if row is None:
            raise ArtifactError(404, "Execution not found")
        return row

    @staticmethod
    async def _forbid_while_processing(
        session: AsyncSession, task_id: str, run: str | None = None
    ) -> bool:
        """409 while a run works on the card, unless that run is ``run`` (the execution that asks, ADR-111). ``True`` when it is (the caller
        is the card's own run), ``False`` when no run works on the card."""
        running = (
            await session.execute(
                select(PipelineRun.id, PipelineRun.execution_id).where(
                    PipelineRun.task_id == task_id, PipelineRun.status == RunStatus.RUNNING
                )
            )
        ).first()
        if running is None:
            return False
        if run is not None and running[1] == run:
            return True
        raise ArtifactError(409, BEING_PROCESSED)

    @staticmethod
    async def _forbid_while_queued(session: AsyncSession, task_id: str) -> None:
        """409 while a start of the card waits in the queue (an execution ``queued`` that holds no run yet, ADR-129): deleting the card would drop it."""
        waiting = await session.scalar(
            select(Execution.id)
            .where(Execution.task_id == task_id, Execution.status == RunStatus.QUEUED)
            .limit(1)
        )
        if waiting is not None:
            raise ArtifactError(409, START_WAITING)

    def agent_asks(self, execution_id: str, text: str, agent: str) -> str | None:
        """An agent of the execution asks its one yes/no question (ADR-111); the refusal in words for the agent, or ``None``."""
        return self._engine.agent_asks(execution_id, text, agent)

    def deferred_end(self, task_id: str) -> EndAction | None:
        """The end action the run that works on the card asked for at its end (ADR-111), else ``None``."""
        return self._engine.deferred(task_id)

    def _forbid_deleted(self, task: Task) -> None:
        """409 when the run of the card asked to delete it at its end (ADR-111)."""
        if self._engine.deferred(task.id) == EndAction.DELETE:
            raise ArtifactError(409, DELETED_AT_END)

    async def _end_of_run(self, task_id: str, action: EndAction, actor: Author | None) -> None:
        """What a run asked to be done to its own card, now that it has ended (ADR-111): archive or delete it. A card that is gone or
        already archived is left as it is."""
        async with self._session() as session:
            task = await session.get(Task, task_id)
            if task is None or task.archived_at is not None:
                return
        if action == EndAction.DELETE:
            await self.delete(task_id)
        else:
            await self.archive(task_id, actor or SYSTEM)
