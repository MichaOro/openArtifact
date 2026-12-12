"""The execution history of artifacts: recording, closing, retention and deleting.

One ``Execution`` row exists per start of an artifact. The engine opens it in the transaction that
claims the run and closes it whenever the run stops, fails or ends; this class does the database part
and publishes ``execution.updated`` / ``execution.deleted`` (the callers do that *after* their commit).

Retention (``prune``) is evaluated per artifact over its executions, newest number first, at ``now``:

* the only per-artifact limit is the operator's guard against unbounded growth: the newest
  ``execution_history_default_keep`` executions are kept (``0`` = unlimited). There is no per-artifact policy any
  more (ADR-057): what to keep for how long is the business of the global retention rules (``apply_rules``);
* a running execution is never deleted but counts toward the number kept;
* the newest execution (rank 1) is never deleted by retention, so an artifact always shows what happened
  last. Deleting it by hand is possible.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact import card_watch
from openartifact.activity.recorder import record
from openartifact.activity.schemas import ActivityRead
from openartifact.comments.schemas import Author
from openartifact.engine import retention, run_files
from openartifact.engine.context import RunContext
from openartifact.engine.schemas import ExecutionRead
from openartifact.events import EventBus
from openartifact.graph.publishing import published_numbers
from openartifact.models import (
    UNFINISHED,
    AgentTurn,
    Execution,
    PipelineRun,
    RunNodeResult,
    RunStatus,
    Task,
    WorkbenchFile,
)
from openartifact.notifications import EXECUTIONS_LINK, NOTIFIED, Notifications

#: Rows per ``IN`` list when deleting (SQLite limits the number of variables of a statement).
_CHUNK = 500


def utcnow() -> datetime:
    """The clock of the age check (a single place, so tests can set it)."""
    return datetime.now(UTC)


def labels_of(snapshot: dict[str, Any]) -> dict[str, str]:
    """Node id -> display name for the nodes of a snapshot and of the pipelines it contains."""
    graphs = [snapshot, *snapshot.get("pipelines", {}).values()]
    return {n["id"]: n["label"] for graph in graphs for n in graph["nodes"]}


def _utc(moment: datetime) -> datetime:
    """A timestamp read from the database (naive, UTC) as an aware one."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


#: Who deletes when nobody asked: the operator's per-artifact guard and the global retention rules (ADR-058).
GUARD = Author("system", "operator guard")
RULES = Author("system", "retention rule")
#: A trace of many deleted executions names at most this many numbers; ``count`` has the rest.
TRACE_NUMBERS = 50


async def _trace(
    session: AsyncSession, task_id: str, gone: list[tuple[str, int, datetime]], actor: Author
) -> ActivityRead:
    """The ONE entry a delete action leaves for an artifact: who deleted which executions, and when (now).

    One execution: ``number`` and ``started_at``. Several: ``numbers`` (the first ``TRACE_NUMBERS``) and ``count``.
    Nothing else of them is kept: they cannot be opened any more (ADR-058).
    """
    gone = sorted(gone, key=lambda e: e[1])
    if len(gone) == 1:
        data: dict[str, Any] = {"number": gone[0][1], "started_at": _utc(gone[0][2]).isoformat()}
        execution_id: str | None = gone[0][0]
    else:
        data = {"numbers": [e[1] for e in gone[:TRACE_NUMBERS]], "count": len(gone)}
        execution_id = None
    return await record(session, task_id, "run", actor, data, execution_id=execution_id)


@dataclass
class Changes:
    """What a transaction did to the history; ``ExecutionHistory.publish`` announces it after the commit."""

    updated: list[ExecutionRead] = field(default_factory=list)
    deleted: dict[str, list[str]] = field(default_factory=dict)  # task id -> execution ids
    traces: list[ActivityRead] = field(default_factory=list)  # what deleted executions leave behind
    #: The endings to tell the user about (status, number of the card, execution id): real executions of a card of the board only.
    ended: list[tuple[str, int | None, str]] = field(default_factory=list)
    #: The ids of the ended executions whose card is watched for the end of a run: the box of their ending leads to the history of the card (ADR-149).
    watched: set[str] = field(default_factory=set)
    #: The retention rules with *Notify* that deleted something (name, place in the list of rules): told once, whatever they deleted (ADR-145).
    rules_executed: list[tuple[str | None, int]] = field(default_factory=list)


class ExecutionHistory:
    """Opens, closes and prunes executions; see the module docstring for the retention rules."""

    def __init__(self, bus: EventBus, default_keep: int = 50) -> None:
        self._bus = bus
        self._notifications = Notifications(bus)
        self.default_keep = default_keep

    # ── recording ─────────────────────────────────────────────────────

    @staticmethod
    async def open(
        session: AsyncSession,
        task: Task,
        *,
        pipeline_id: str,
        snapshot: dict[str, Any],
        stage_id: str | None,
        action_id: str | None,
        started_by: str,
        context: RunContext | None,
        dry_run: bool = False,
        observed: bool = False,
        pipeline_version: int | None = None,
        queued: bool = False,
    ) -> Execution:
        """Add a running execution with the next number of the artifact and its first context (not committed).

        ``queued`` (ADR-129): the start has to wait. The row says ``queued`` with the moment it was queued, and holds neither the frozen pipeline nor a
        context (``snapshot`` and ``context`` stay empty): both are made when the processing begins (:meth:`begin`), so nothing of the card or of the
        pipeline is held while it waits.
        """
        labels = labels_of(snapshot)
        now = utcnow()
        task.execution_seq += 1
        execution = Execution(
            id=str(uuid.uuid4()),
            task_id=task.id,
            number=task.execution_seq,
            pipeline_id=pipeline_id,
            pipeline_name=snapshot["name"],
            started_stage_id=stage_id,
            started_stage_name=labels.get(stage_id or ""),
            started_action_id=action_id,
            started_action_name=labels.get(action_id or ""),
            final_stage_name=labels.get(stage_id or ""),
            final_action_name=labels.get(action_id or ""),
            status=RunStatus.QUEUED if queued else RunStatus.RUNNING,
            started_by=started_by,
            dry_run=dry_run,
            observed=observed,
            pipeline_version=pipeline_version,
            snapshot="{}" if queued else json.dumps(snapshot),
            context="{}" if context is None else context.dumps(),
            created_at=now,
            started_at=now,
            queued_at=now if queued else None,
        )
        session.add(execution)
        await session.flush()
        return execution

    @staticmethod
    async def begin(
        session: AsyncSession,
        execution: Execution,
        *,
        pipeline_id: str,
        snapshot: dict[str, Any],
        stage_id: str | None,
        action_id: str | None,
        context: RunContext,
        dry_run: bool,
        observed: bool,
        pipeline_version: int | None,
    ) -> None:
        """A queued execution begins to run (ADR-129): it takes the frozen pipeline, the first context and where it starts now, and
        ``started_at`` becomes this moment (``queued_at`` keeps the earlier one), so the wait is not part of its duration (not committed)."""
        labels = labels_of(snapshot)
        execution.status = RunStatus.RUNNING
        execution.pipeline_id = pipeline_id
        execution.pipeline_name = snapshot["name"]
        execution.started_stage_id = stage_id
        execution.started_stage_name = labels.get(stage_id or "")
        execution.started_action_id = action_id
        execution.started_action_name = labels.get(action_id or "")
        execution.final_stage_name = labels.get(stage_id or "")
        execution.final_action_name = labels.get(action_id or "")
        execution.dry_run = dry_run
        execution.observed = observed
        execution.pipeline_version = pipeline_version
        execution.snapshot = json.dumps(snapshot)
        execution.context = context.dumps()
        execution.note = None
        execution.started_at = utcnow()
        await session.flush()

    async def close(
        self,
        session: AsyncSession,
        run: PipelineRun,
        changes: Changes,
        *,
        status: str | None = None,
    ) -> None:
        """Bring the run's execution in line with the run (status, note, where it ended, steps).

        The first end of an execution sets ``finished_at``; it is not touched again.
        """
        if run.execution_id is None:
            return
        execution = await session.get(Execution, run.execution_id)
        if execution is None:
            return
        before = execution.status
        execution.status = status or run.status
        execution.note = run.note
        if before in UNFINISHED and execution.status not in UNFINISHED and not execution.dry_run:
            # the one place an execution that ran gets its final status: it is told once per ending (a run that goes on and ends again is
            # told again), never a dry run and never a hidden card
            task = await session.get(Task, execution.task_id)
            if (
                task is not None
                and not task.technical
                and not await self._guard_told(session, execution.id)
            ):
                changes.ended.append((str(execution.status), task.number, execution.id))
                if await card_watch.run_ended(session, task.id, str(execution.status)):
                    changes.watched.add(execution.id)
        if execution.status == RunStatus.RUNNING:
            execution.finished_at = None
        else:
            if execution.finished_at is None:
                execution.finished_at = utcnow()
            # the files its nodes made lived for this execution only: it ended (done, failed, stopped, a question, a restart) (ADR-119)
            await run_files.remove(session, execution.id)
        try:
            labels = labels_of(json.loads(run.snapshot))
        except (ValueError, KeyError):
            labels = {}
        execution.final_stage_name = labels.get(run.stage_id or "", execution.final_stage_name)
        execution.final_action_name = labels.get(run.action_id or "", execution.final_action_name)
        execution.step_count = (
            await session.scalar(
                select(func.count())
                .select_from(RunNodeResult)
                .where(RunNodeResult.execution_id == execution.id)
            )
            or 0
        )
        numbers = await published_numbers(session, [execution.pipeline_id])
        changes.updated.append(
            ExecutionRead.of(execution, current=numbers.get(execution.pipeline_id or ""))
        )

    @staticmethod
    async def _guard_told(session: AsyncSession, execution_id: str) -> bool:
        """Whether a guard with the consequence *Notify* told the user about this execution already: its notification stands for the run, so the ending
        of the run is not told a second time (ADR-145). The firings of the run are kept with it (``guard_state``), so nothing more is stored."""
        state = await session.scalar(
            select(Execution.guard_state).where(Execution.id == execution_id)
        )
        try:
            firings = json.loads(state or "{}").get("firings", [])
        except (ValueError, AttributeError):
            return False
        return any(
            isinstance(f, dict) and f.get("consequence") == "notify" and f.get("detail") == NOTIFIED
            for f in firings
        )

    # ── retention and deleting ────────────────────────────────────────

    async def prune(self, session: AsyncSession, task: Task, changes: Changes) -> int:
        """Delete the executions beyond the number kept per artifact (the user's setting *Executions kept per artifact*, else the
        operator's guard ``default_keep``; the newest stay); returns how many."""
        from openartifact.engine.storage import STORAGE_LIMIT, load_policy

        policy = await load_policy(session)
        keep_last = policy.keep(self.default_keep)
        if keep_last <= 0:
            return 0
        rows = (
            await session.execute(
                select(Execution.id, Execution.status, Execution.started_at)
                .where(Execution.task_id == task.id)
                .order_by(Execution.number.desc())
            )
        ).all()
        doomed = [
            row.id
            for rank, row in enumerate(rows, start=1)
            if rank > keep_last and rank != 1 and row.status not in UNFINISHED
        ]
        await self.remove(
            session,
            task.id,
            doomed,
            changes,
            GUARD if policy.keep_executions is None else STORAGE_LIMIT,
        )
        return len(doomed)

    async def apply_rules(self, session: AsyncSession, changes: Changes) -> int:
        """Delete the finished executions the global retention rules match (see ``engine/retention.py``)."""
        rules = await retention.load_rules(session)
        now = utcnow()
        found = await retention.matching_ids(session, rules, now)
        await self.note_rules(session, rules, now, changes)
        by_task: dict[str, list[str]] = {}
        for task_id, execution_id in found:
            by_task.setdefault(task_id, []).append(execution_id)
        for task_id, ids in by_task.items():
            await self.remove(session, task_id, ids, changes, RULES)
        return len(found)

    @staticmethod
    async def note_rules(
        session: AsyncSession,
        rules: retention.Rules,
        now: datetime,
        changes: Changes,
        within: set[str] | None = None,
    ) -> None:
        """Note, for ``publish``, each rule with *Notify* that matches an execution (of ``within`` when given: what a pass is about to delete):
        a run of the rules is one execution of a rule, however many executions it deletes. Call it before the executions are deleted."""
        for index, rule in enumerate(rules.rules):
            if not rule.has("notify"):
                continue
            found = await retention.matching_of(session, rule, now)
            if any(within is None or execution_id in within for _, execution_id in found):
                changes.rules_executed.append((rule.name, index + 1))

    @staticmethod
    async def remove(
        session: AsyncSession,
        task_id: str,
        ids: list[str],
        changes: Changes,
        actor: Author = RULES,
    ) -> None:
        """Delete executions with their steps in this transaction (never a running one: the callers check).

        The whole action leaves ONE trace in the artifact's activity (ADR-058): who deleted, which numbers, when.
        """
        gone: list[tuple[str, int, datetime]] = []
        for i in range(0, len(ids), _CHUNK):
            chunk = ids[i : i + _CHUNK]
            rows = await session.execute(
                select(Execution.id, Execution.number, Execution.started_at).where(
                    Execution.id.in_(chunk)
                )
            )
            gone.extend((row.id, row.number, row.started_at) for row in rows)
            await session.execute(
                delete(RunNodeResult).where(RunNodeResult.execution_id.in_(chunk))
            )
            # the rounds of its agent steps (card #430; the foreign key says the same)
            await session.execute(delete(AgentTurn).where(AgentTurn.execution_id.in_(chunk)))
            # the files its Workbench nodes kept belong to it and go with it (card #241, ADR-123; the foreign key says the same); a file the
            # user persisted has no execution any more and stays (card #631, ADR-179)
            await session.execute(
                delete(WorkbenchFile).where(WorkbenchFile.execution_id.in_(chunk))
            )
            await session.execute(
                update(PipelineRun)
                .where(PipelineRun.execution_id.in_(chunk))
                .values(execution_id=None)
            )
            await session.execute(delete(Execution).where(Execution.id.in_(chunk)))
        if gone:
            changes.traces.append(await _trace(session, task_id, gone, actor))
        if ids:
            changes.deleted.setdefault(task_id, []).extend(ids)

    # ── events ────────────────────────────────────────────────────────

    def publish(self, changes: Changes) -> None:
        """Announce what a committed transaction changed."""
        for execution in changes.updated:
            self._bus.publish(
                "execution.updated",
                {"task_id": execution.task_id, "execution": execution.model_dump(mode="json")},
            )
        for task_id, ids in changes.deleted.items():
            for execution_id in ids:
                self._bus.publish("execution.deleted", {"task_id": task_id, "id": execution_id})
        for trace in changes.traces:
            self._bus.publish("activity.created", trace.model_dump(mode="json"))
        for status, number, execution_id in changes.ended:
            self._notifications.execution_ended(
                status,
                number,
                execution_id,
                link=card_watch.history_link(number)
                if number is not None and execution_id in changes.watched
                else EXECUTIONS_LINK,
            )
        for name, position in changes.rules_executed:
            self._notifications.rule_executed(name, position, link=EXECUTIONS_LINK)
