"""Data storage (ADR-084): what the user may limit, what a cleaning pass does, and how the database file shrinks.

The principle is the owner's: **what a user can see or fetch (the interface, the API, MCP) is removed only by rules and limits the
user knows and has set** (Settings, Personal, *Data storage*, and the retention rules under Executions); only purely technical data,
which nobody can reach, may be cleaned without asking. Defaults change nothing: every limit is empty until the user sets it. Cards, their
comments and their activity are never touched here.

``VISIBLE_TABLES`` and ``TECHNICAL_TABLES`` classify every table (a test fails when a new table is in neither). The only technical things
that grow are the write-ahead log and free pages, which :func:`checkpoint_truncate` and :func:`shrink` deal with.

A pass is a :class:`Plan` made by :func:`plan` (the preview shows it) and carried out by :func:`clean` (it deletes exactly that):
1. executions beyond the number kept per artifact (the user's setting, else the operator's default) and executions the retention rules
   match, with their steps (``ExecutionHistory.remove``);
2. the *outputs and details of the steps* (and the run context) of finished executions older than N days: the execution and its steps
   stay, the heavy text goes and each step says so in ``data.data_pruned``;
3. the same for the oldest finished executions until the data of all executions fits the size limit;
4. the Workbench files of cards archived longer ago than the user's days (ADR-123), never those of a running execution;
5. a write-ahead log checkpoint with ``TRUNCATE`` (technical).
A running execution is never touched.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shutil
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.comments.schemas import Author
from openartifact.engine import retention
from openartifact.engine.history import GUARD, RULES, Changes, ExecutionHistory, utcnow
from openartifact.engine.limits import RunLimits, stored_run_chars, stored_step_chars
from openartifact.engine.limits import current as limits_in_effect
from openartifact.events import EventBus
from openartifact.exceptions import ArtifactError
from openartifact.models.enums import UNFINISHED, RunStatus
from openartifact.models.settings import AppSetting
from openartifact.startup_findings import cleaning_failed

if TYPE_CHECKING:
    from openartifact.startup_findings_service import StartupFindings

logger = logging.getLogger(__name__)

#: Tables whose rows a user can read through the interface, the API or MCP (ADR-084): removed only by the user's own rules and limits.
VISIBLE_TABLES = frozenset(
    {
        "agent_versions",
        "agents",
        "run_agent_turns",  # the rounds of an agent step, written while it works: counted in the data of executions, emptied with the step data, removed with the execution (card #430)
        "assistant_messages",  # the transcript of an assistant session: removed with its session, the newest 50 sessions stay (ADR-127)
        "assistant_sessions",  # the sessions of the assistant: only the cap of 50 removes them (ADR-127)
        "app_settings",
        "artifact_fields",
        "browser_sessions",  # the signed-in browsers, listed for the operator (WP-05)
        "card_labels",  # the labels of the board (ADR-097)
        "card_states",  # the states of the cards (ADR-097)
        "card_watches",  # the cards a person watches and the types they chose: removed with the card or when the person stops watching (ADR-149)
        "credential_events",  # the history of a credential
        "definition_changes",  # the change log of pipelines, actions, guards and agents: only the cap of 500 per object removes entries (ADR-126)
        "credentials",
        "executions",
        "external_credentials",
        "graph_edges",
        "graph_nodes",
        "graph_versions",
        "graphs",
        "guard_attachments",
        "guard_definitions",
        "guard_versions",
        "handbook_pages",  # the pages of the handbook (ADR-124): replaced as a whole by the user's update from the repository; 512 KiB a page, 16 MiB together
        "internal_credentials",
        "internal_tokens",  # the managed tokens, listed on the credentials page
        "lanes",
        "page_tags",  # the tags of the management pages, one pool per page: only the user removes one (ADR-176)
        "page_tag_links",  # which agent, guard, pipeline or action carries which tag: removed with the element or the tag (ADR-176)
        "missed_notifications",  # what happened to a watched card while no page was open: until it is seen, at most 200 per person (ADR-149)
        "llm_models",
        "llm_providers",
        "pipeline_runs",  # the state of a run
        "run_files",  # the files of the nodes of a running execution, removed when it ends (ADR-119)
        "run_node_results",  # the steps of an execution
        "workbench_files",  # the files a user kept with a Workbench node: removed by the days after archiving the card (ADR-123)
        "run_stages",
        "secrets",  # the names, listed by the API and by MCP
        "security_events",  # sign-ins, refused tokens, changes of credentials and settings (WP-06)
        "startup_findings",  # what the start found that was wrong or weak, shown until acknowledged (card #295): unchanged ones are one row, the acknowledged ones are capped at 200
        "task_activity",
        "task_comments",
        "task_labels",  # the labels of a card
        "tasks",
    }
)
#: Tables SQLite derives from a visible table and the application keeps in step with it (they are not models): the FTS5 index of the
#: handbook (``handbook_fts``; the tables ``handbook_fts_*`` SQLite makes for it belong to it). It holds nothing ``handbook_pages`` does not.
DERIVED_TABLES = frozenset({"handbook_fts"})
#: Tables nobody can reach: bookkeeping of the application itself. Nothing in them grows (one row each), except ``create_requests`` (the
#: idempotency keys of ADR-111): a row goes when the next key is stored once it is older than the window, so it never outgrows a few days.
#: ``execution_queue`` (ADR-129) holds one row per queued start: what the start was asked with, read only by the engine; the engine removes the
#: row when the start begins or is cancelled, and the card's deletion removes it, so it holds only what waits right now. ``card_waits`` (ADR-182) holds one row
#: for a card that waits for its children or has a wake remembered, read and written only by the engine and the wake service; a row is removed when it holds
#: nothing any more and with its card.
TECHNICAL_TABLES = frozenset(
    {"alembic_version", "task_number_seq", "create_requests", "execution_queue", "card_waits"}
)

#: The author of the executions deleted by the limit *Executions kept per artifact*.
STORAGE_LIMIT = Author("system", "storage limit")
#: The marker a step carries after its outputs were removed.
PRUNED_FLAG = "data_pruned"
#: The limits of a stored step output and of all outputs of one execution, in characters, at the default size of a value (``engine/runner.py``).
#: They follow the size of a value kept whole (card #632, WP5; ADR-178 addendum 2): a step keeps a whole value (``RunLimits.stored_step_chars``)
#: and an execution at least 1 Mi characters and a whole value with 64 KiB for its other outputs (``RunLimits.stored_run_chars``).
#: Until WP5 a step kept 256 Ki characters, so a whole value of 960 KiB came back cut after the run.
STEP_OUTPUT_CHARS = RunLimits().stored_step_chars
RUN_OUTPUT_CHARS = RunLimits().stored_run_chars
_MIB = 1024 * 1024
#: What the page shows in a field the user has not set (the value stored then is ``None``), and the number a switch gives when it is
#: switched on. The first is what the engine does anyway (the operator's number of executions, today's limits), the second is a
#: suggestion the user changes.
ON_VALUES: dict[str, int] = {
    "storage_step_data_days": 30,
    "storage_workbench_days": 14,
    "storage_run_data_mib": 1024,
    "storage_clean_interval_hours": 24,
    "storage_warn_mib": 1024,
}
_CHUNK = 500
#: ``length`` of a JSON column in bytes; ``null`` (the JSON value) counts as empty.
_DETAIL_BYTES = (
    "CASE WHEN r.detail IS NULL OR CAST(r.detail AS TEXT) = 'null' THEN 0 "
    "ELSE length(CAST(r.detail AS BLOB)) END"
)


# ── the policy: the user's limits ─────────────────────────────────────


def _positive(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


@dataclass(frozen=True)
class StorageLimits:
    """What an execution freezes at its start about what it stores (like the run limits): the user's longest stored output of a step and
    total of all stored outputs of the execution, in characters; ``None`` when the user set none, and the stored output follows the size of a
    value the execution froze (:meth:`step_chars`, :meth:`run_chars`; card #632, WP5)."""

    step_output_chars: int | None = None
    run_output_chars: int | None = None

    def to_data(self) -> dict[str, int | None]:
        return asdict(self)

    def step_chars(self, limits: RunLimits) -> int:
        """The longest output of a step stored whole at the sizes ``limits`` (the run's frozen ones)."""
        return stored_step_chars(limits, self.step_output_chars, self.run_output_chars)

    def run_chars(self, limits: RunLimits) -> int:
        """All stored outputs of the execution together at the sizes ``limits``."""
        return stored_run_chars(limits, self.run_output_chars)

    @classmethod
    def of_snapshot(cls, snapshot: Mapping[str, Any]) -> StorageLimits:
        """The limits a snapshot froze. A snapshot of before card #632 WP5 holds numbers (the user's, or the 256 Ki and 1 Mi characters of then)
        and keeps them; one of before ADR-084, or a value that is no number, follows the size of a value."""
        raw = snapshot.get("storage")
        if not isinstance(raw, Mapping):
            return cls()
        return cls(_positive(raw.get("step_output_chars")), _positive(raw.get("run_output_chars")))


@dataclass(frozen=True)
class StoragePolicy:
    """The *Data storage* settings of the user; ``None`` is empty (the operator's default, the size a stored output follows, or off)."""

    keep_executions: int | None
    step_data_days: int | None
    workbench_days: int | None
    run_data_bytes: int | None
    #: The user's lower limits of a stored output in characters (the settings count KiB of characters); ``None`` follows the size of a value.
    step_output_chars: int | None
    run_output_chars: int | None
    clean_interval_hours: int | None
    warn_bytes: int | None

    @classmethod
    def of(cls, values: Mapping[str, Any]) -> StoragePolicy:
        def number(name: str) -> int | None:
            value = values.get(name)
            return int(value) if isinstance(value, int) and not isinstance(value, bool) else None

        mib, kib = number("storage_run_data_mib"), number("storage_step_output_kib")
        run_kib, warn = number("storage_run_output_kib"), number("storage_warn_mib")
        return cls(
            keep_executions=number("storage_keep_executions"),
            step_data_days=number("storage_step_data_days"),
            workbench_days=number("storage_workbench_days"),
            run_data_bytes=mib * _MIB if mib else None,
            # the most a setting can be is the size of a value (its field's maximum); a run holds it to the size it froze (StorageLimits)
            step_output_chars=kib * 1024 if kib else None,
            run_output_chars=run_kib * 1024 if run_kib else None,
            clean_interval_hours=number("storage_clean_interval_hours"),
            warn_bytes=warn * _MIB if warn else None,
        )

    def limits(self) -> StorageLimits:
        return StorageLimits(self.step_output_chars, self.run_output_chars)

    def keep(self, operator_default: int) -> int:
        """How many executions per artifact stay: the user's number, else the operator's default; ``0`` is all."""
        return operator_default if self.keep_executions is None else self.keep_executions


def output_kib_most() -> dict[str, int]:
    """The default and the most of the settings *Longest stored output of a step* and *of an execution*, in KiB of characters: what a stored
    output follows at the sizes in effect (in a request, the ones stored now; ADR-178). A setting left empty is this, never cut below a whole value."""
    limits = limits_in_effect()
    return {
        "storage_step_output_kib": limits.stored_step_chars // 1024,
        "storage_run_output_kib": limits.stored_run_chars // 1024,
    }


async def load_policy(session: AsyncSession) -> StoragePolicy:
    from openartifact import identity, personal_settings

    # the storage policy is the operator's (the cleaner and the runs have no acting person)
    return StoragePolicy.of(await personal_settings.load(session, identity.OPERATOR))


# ── cutting long text when it is stored ───────────────────────────────


def cut_detail(value: Any, limit: int) -> tuple[Any, int]:
    """``value`` (the JSON ``detail`` of a step) with every text longer than ``limit`` characters cut and marked; and how many were cut."""
    if isinstance(value, str):
        if len(value) <= limit:
            return value, 0
        left = len(value) - limit
        return value[:limit] + f"\n[truncated: {left} characters left out]", 1
    if isinstance(value, list):
        out: list[Any] = []
        count = 0
        for item in value:
            cut, n = cut_detail(item, limit)
            out.append(cut)
            count += n
        return out, count
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        count = 0
        for key, item in value.items():
            cut, n = cut_detail(item, limit)
            result[key] = cut
            count += n
        return result, count
    return value, 0


# ── what the data takes ───────────────────────────────────────────────


@dataclass
class _Row:
    id: str
    task_id: str
    number: int
    status: str
    started_at: datetime
    step_bytes: int
    context_bytes: int
    snapshot_bytes: int
    with_data: int  # steps that still hold an output or a detail


_ROWS = text(
    "SELECT e.id, e.task_id, e.number, e.status, e.started_at, "
    f"COALESCE((SELECT SUM(length(CAST(r.output AS BLOB)) + {_DETAIL_BYTES}) FROM run_node_results r WHERE r.execution_id = e.id), 0) "
    "+ COALESCE((SELECT SUM(t.size) FROM run_agent_turns t WHERE t.execution_id = e.id), 0) AS step_bytes, "
    "length(CAST(e.context AS BLOB)) AS context_bytes, length(CAST(e.snapshot AS BLOB)) AS snapshot_bytes, "
    f"(SELECT COUNT(*) FROM run_node_results r WHERE r.execution_id = e.id AND (r.output != '' OR {_DETAIL_BYTES} > 0)) "
    "+ (SELECT COUNT(*) FROM run_agent_turns t WHERE t.execution_id = e.id) AS with_data "
    "FROM executions e"
)


async def _rows(session: AsyncSession) -> list[_Row]:
    result = await session.execute(_ROWS)
    return [
        _Row(
            r.id,
            r.task_id,
            r.number,
            r.status,
            r.started_at
            if isinstance(r.started_at, datetime)
            else datetime.fromisoformat(str(r.started_at)),
            int(r.step_bytes),
            int(r.context_bytes or 0),
            int(r.snapshot_bytes or 0),
            int(r.with_data),
        )
        for r in result
    ]


async def run_data_bytes(session: AsyncSession) -> int:
    """What the limit *Limit for the data of all executions* measures: outputs, details and contexts of all executions."""
    return sum(r.step_bytes + r.context_bytes for r in await _rows(session))


# ── the plan: the preview and the pass are the same thing ─────────────


@dataclass
class Category:
    key: str
    label: str
    entries: int = 0
    bytes: int = 0


@dataclass
class Plan:
    """What a pass does now: executions to delete (by artifact), executions whose step data is emptied, and what that frees."""

    by_keep: dict[str, list[str]] = field(default_factory=dict)
    by_rules: dict[str, list[str]] = field(default_factory=dict)
    by_age: list[str] = field(default_factory=list)
    by_size: list[str] = field(default_factory=list)
    #: The ids of the Workbench files of cards archived longer ago than the user's days (ADR-123).
    workbench: list[str] = field(default_factory=list)
    categories: list[Category] = field(default_factory=list)

    @property
    def entries(self) -> int:
        return sum(c.entries for c in self.categories)

    @property
    def bytes(self) -> int:
        return sum(c.bytes for c in self.categories)

    def to_data(self) -> dict[str, Any]:
        return {
            "categories": [asdict(c) for c in self.categories],
            "entries": self.entries,
            "bytes": self.bytes,
        }


async def plan(
    session: AsyncSession, policy: StoragePolicy, operator_keep: int, now: datetime | None = None
) -> Plan:
    """What the user's rules and limits hit now (never a running execution)."""
    now = now or utcnow()
    rows = await _rows(session)
    by_id = {r.id: r for r in rows}
    result = Plan()
    # 1. executions beyond the number kept per artifact
    keep = policy.keep(operator_keep)
    doomed: set[str] = set()
    if keep > 0:
        per_task: dict[str, list[_Row]] = {}
        for row in sorted(rows, key=lambda r: r.number, reverse=True):
            per_task.setdefault(row.task_id, []).append(row)
        for task_id, listed in per_task.items():
            ids = [
                row.id
                for rank, row in enumerate(listed, start=1)
                if rank > keep and rank != 1 and row.status not in UNFINISHED
            ]
            if ids:
                result.by_keep[task_id] = ids
                doomed.update(ids)
    # 2. executions the retention rules match (not those already doomed)
    rules = await retention.load_rules(session)
    for task_id, execution_id in await retention.matching_ids(session, rules, now):
        if execution_id not in doomed and by_id[execution_id].status not in UNFINISHED:
            result.by_rules.setdefault(task_id, []).append(execution_id)
            doomed.add(execution_id)

    def total(ids: list[str]) -> int:
        return sum(
            by_id[i].step_bytes + by_id[i].context_bytes + by_id[i].snapshot_bytes for i in ids
        )

    kept = [r for r in rows if r.id not in doomed]
    # 3. step data of finished executions older than N days
    emptied: set[str] = set()
    if policy.step_data_days:
        cutoff = (now - timedelta(days=policy.step_data_days)).replace(tzinfo=None)
        for row in kept:
            if (
                row.status not in UNFINISHED
                and row.started_at.replace(tzinfo=None) < cutoff
                and _heavy(row)
            ):
                result.by_age.append(row.id)
                emptied.add(row.id)
    # 4. step data of the oldest finished executions until all data fits the size limit
    if policy.run_data_bytes:
        current = sum(r.step_bytes + r.context_bytes for r in kept if r.id not in emptied) + sum(
            _EMPTY_CONTEXT for r in kept if r.id in emptied
        )
        for row in sorted(kept, key=lambda r: r.started_at):
            if current <= policy.run_data_bytes:
                break
            if row.id in emptied or row.status in UNFINISHED or not _heavy(row):
                continue
            result.by_size.append(row.id)
            emptied.add(row.id)
            current -= row.step_bytes + row.context_bytes - _EMPTY_CONTEXT
    for key, label, ids in (
        (
            "executions_keep",
            "Executions beyond the number kept per artifact",
            [i for v in result.by_keep.values() for i in v],
        ),
        (
            "executions_rules",
            "Executions matched by a retention rule",
            [i for v in result.by_rules.values() for i in v],
        ),
    ):
        result.categories.append(Category(key, label, len(ids), total(ids)))
    for key, label, ids in (
        ("step_data_age", "Step outputs and details older than the set days", result.by_age),
        ("step_data_size", "Step outputs and details over the size limit", result.by_size),
    ):
        result.categories.append(
            Category(
                key,
                label,
                len(ids),
                sum(by_id[i].step_bytes + by_id[i].context_bytes - _EMPTY_CONTEXT for i in ids),
            )
        )
    result.workbench, workbench_bytes = await _archived_workbench(session, policy, now)
    result.categories.append(
        Category(
            "workbench_archived",
            "Workbench files of archived cards older than the set days",
            len(result.workbench),
            workbench_bytes,
        )
    )
    return result


async def _archived_workbench(
    session: AsyncSession, policy: StoragePolicy, now: datetime
) -> tuple[list[str], int]:
    """The files of the Workbench of every card archived more than ``policy.workbench_days`` days ago (none while the setting is empty), and
    their size in bytes. The files of a running execution are never in it; the files the user uploaded or persisted (no execution) are in it like any
    other (cards #368, #631)."""
    if not policy.workbench_days:
        return [], 0
    cutoff = (now - timedelta(days=policy.workbench_days)).replace(tzinfo=None)
    rows = (
        await session.execute(
            text(
                "SELECT f.id, f.size FROM workbench_files f "
                "JOIN tasks t ON t.id = f.task_id LEFT JOIN executions e ON e.id = f.execution_id "
                "WHERE t.archived_at IS NOT NULL AND t.archived_at < :cutoff "
                "AND (e.id IS NULL OR e.status NOT IN (:queued, :waiting, :running)) "
                "ORDER BY f.id"
            ),
            {
                "cutoff": cutoff,
                "queued": RunStatus.QUEUED.value,
                "waiting": RunStatus.WAITING.value,
                "running": RunStatus.RUNNING.value,
            },
        )
    ).all()
    return [row.id for row in rows], sum(int(row.size) for row in rows)


async def remove_workbench(session: AsyncSession, file_ids: list[str]) -> None:
    """Delete these Workbench files (the pass carries out what :func:`plan` found)."""
    for i in range(0, len(file_ids), _CHUNK):
        await session.execute(
            text("DELETE FROM workbench_files WHERE id IN :ids").bindparams(
                bindparam("ids", expanding=True)
            ),
            {"ids": file_ids[i : i + _CHUNK]},
        )


#: ``"{}"``, what an emptied context holds.
_EMPTY_CONTEXT = 2


def _heavy(row: _Row) -> bool:
    """Whether emptying this execution frees something: a step still holds an output or detail, or the context is more than empty."""
    return row.with_data > 0 or row.context_bytes > _EMPTY_CONTEXT


# ── the pass ──────────────────────────────────────────────────────────


@dataclass
class Report:
    """What a pass did: the categories, how the file changed, and whether the write-ahead log is empty now."""

    plan: dict[str, Any]
    wal: dict[str, Any]
    before: dict[str, int]
    after: dict[str, int]
    at: str


async def empty_step_data(session: AsyncSession, execution_ids: list[str]) -> None:
    """Remove the outputs and details of the steps of these executions and their contexts; each step says so in ``data``."""
    for i in range(0, len(execution_ids), _CHUNK):
        chunk = execution_ids[i : i + _CHUNK]
        await session.execute(
            text(
                "UPDATE run_node_results SET output = '', detail = NULL, data = "
                "CASE WHEN data IS NULL OR CAST(data AS TEXT) = 'null' THEN json_object('data_pruned', json('true')) "
                "ELSE json_set(data, '$.data_pruned', json('true')) END "
                "WHERE execution_id IN :ids AND (output != '' OR detail IS NOT NULL AND CAST(detail AS TEXT) != 'null')"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": chunk},
        )
        # the rounds of the agent steps are step data: they are kept in a table of their own, so they go the same way (card #430)
        await session.execute(
            text("DELETE FROM run_agent_turns WHERE execution_id IN :ids").bindparams(
                bindparam("ids", expanding=True)
            ),
            {"ids": chunk},
        )
        await session.execute(
            text("UPDATE executions SET context = '{}' WHERE id IN :ids").bindparams(
                bindparam("ids", expanding=True)
            ),
            {"ids": chunk},
        )


async def clean(
    session: AsyncSession,
    history: ExecutionHistory,
    policy: StoragePolicy,
    db_path: Path,
) -> Report:
    """Carry out :func:`plan` (one transaction), then truncate the write-ahead log. The caller commits nothing: this does."""
    before = file_sizes(db_path)
    made = await plan(session, policy, history.default_keep)
    changes = Changes()
    for task_id, ids in made.by_keep.items():
        await history.remove(
            session,
            task_id,
            ids,
            changes,
            STORAGE_LIMIT if policy.keep_executions is not None else GUARD,
        )
    await history.note_rules(
        session,
        await retention.load_rules(session),
        utcnow(),
        changes,
        {i for ids in made.by_rules.values() for i in ids},
    )
    for task_id, ids in made.by_rules.items():
        await history.remove(session, task_id, ids, changes, RULES)
    await empty_step_data(session, made.by_age + made.by_size)
    await remove_workbench(session, made.workbench)
    await session.commit()
    history.publish(changes)
    wal = await asyncio.to_thread(checkpoint_truncate, db_path)
    after = file_sizes(db_path)
    report = Report(made.to_data(), wal, before, after, utcnow().isoformat())
    logger.info(
        "Data storage pass: %d entries, %d bytes of data; executions deleted %d (limit %d, rules %d), step data emptied of %d; file %d -> %d bytes, wal truncated %s",
        made.entries,
        made.bytes,
        sum(len(v) for v in made.by_keep.values()) + sum(len(v) for v in made.by_rules.values()),
        sum(len(v) for v in made.by_keep.values()),
        sum(len(v) for v in made.by_rules.values()),
        len(made.by_age) + len(made.by_size),
        before["file_bytes"],
        after["file_bytes"],
        wal.get("truncated"),
    )
    return report


# ── the file: sizes, the log, shrinking ───────────────────────────────


def file_sizes(db_path: Path) -> dict[str, int]:
    """The size of the database file and of its write-ahead log in bytes."""
    wal = db_path.with_name(db_path.name + "-wal")
    return {
        "file_bytes": db_path.stat().st_size if db_path.exists() else 0,
        "wal_bytes": wal.stat().st_size if wal.exists() else 0,
    }


def checkpoint_truncate(db_path: Path) -> dict[str, Any]:
    """Write the log back and cut the file to zero (``PRAGMA wal_checkpoint(TRUNCATE)``): technical, cheap, always allowed.

    ``truncated`` is false when a reader still holds the log (``busy``); the next pass tries again.
    """
    try:
        with sqlite3.connect(db_path, timeout=30) as conn:
            busy, log, checkpointed = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    except sqlite3.Error as error:
        return {"truncated": False, "error": str(error)}
    return {
        "truncated": busy == 0,
        "busy": busy,
        "log_pages": log,
        "checkpointed_pages": checkpointed,
    }


def info(db_path: Path, warn_bytes: int | None = None) -> dict[str, Any]:
    """The size of the file and the log, the pages, and the biggest tables (``dbstat`` when the SQLite build has it, else row counts)."""
    sizes = file_sizes(db_path)
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30) as conn:
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        pages = conn.execute("PRAGMA page_count").fetchone()[0]
        free = conn.execute("PRAGMA freelist_count").fetchone()[0]
        tables: list[dict[str, Any]]
        try:
            rows = conn.execute(
                "SELECT name, SUM(pgsize) AS bytes FROM dbstat WHERE aggregate = TRUE GROUP BY name "
                "HAVING name NOT LIKE 'sqlite_%' ORDER BY bytes DESC LIMIT 8"
            ).fetchall()
            tables = [{"name": n, "bytes": int(b), "rows": None} for n, b in rows]
            source = "dbstat"
        except sqlite3.Error:
            names = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                )
            ]
            counted = [
                {
                    "name": n,
                    "bytes": None,
                    "rows": conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0],
                }
                for n in names
            ]
            tables = sorted(counted, key=lambda t: -int(t["rows"]))[:8]
            source = "rows"
    return {
        **sizes,
        "page_size": page_size,
        "pages": pages,
        "free_pages": free,
        "free_bytes": free * page_size,
        "tables": tables,
        "tables_by": source,
        "warn_bytes": warn_bytes,
        "over_warning": bool(warn_bytes and sizes["file_bytes"] > warn_bytes),
    }


def _vacuum(db_path: Path) -> None:
    with sqlite3.connect(db_path, timeout=120) as conn:
        conn.isolation_level = None
        conn.execute("VACUUM")


async def shrink(db_path: Path) -> dict[str, Any]:
    """``VACUUM`` the database (rewrites the file; the user asked for it): refused when the disk has less free space than the file
    and its log take, because VACUUM needs about that much; then the log is truncated."""
    sizes = file_sizes(db_path)
    needed = int((sizes["file_bytes"] + sizes["wal_bytes"]) * 1.1)
    free = shutil.disk_usage(db_path.parent).free
    if free < needed:
        raise ArtifactError(
            409,
            f"Shrinking needs about {needed // _MIB + 1} MiB of free disk space and {free // _MIB} MiB are free",
            code="not_enough_space",
        )
    await asyncio.to_thread(_vacuum, db_path)
    wal = await asyncio.to_thread(checkpoint_truncate, db_path)
    after = file_sizes(db_path)
    logger.info("Database shrunk: file %d -> %d bytes", sizes["file_bytes"], after["file_bytes"])
    return {"before": sizes, "after": after, "wal": wal}


# ── the service: preview, pass, shrink, status and the background cleaner ──

LAST_KEY = "storage.last_clean"
#: How often the background loop looks whether a pass is due (the interval itself is the user's setting).
LOOP_CHECK_SECONDS = 60


class Cleaner:
    """One cleaning pass at a time (a second request is ``409 busy``), the numbers the page shows, and the loop that runs a pass every
    *Clean automatically every N hours* (off when the setting is empty)."""

    def __init__(
        self,
        session_factory: Callable[[], Any],
        history: ExecutionHistory,
        db_path: Path,
        bus: EventBus | None = None,
        check_seconds: float = LOOP_CHECK_SECONDS,
        findings: StartupFindings | None = None,
    ) -> None:
        self._findings = findings
        self._session = session_factory
        self.history = history
        self.db_path = db_path
        self._bus = bus
        self._lock = asyncio.Lock()
        self._check = check_seconds
        self._started = utcnow()

    async def preview(self) -> Plan:
        async with self._session() as session:
            return await plan(session, await load_policy(session), self.history.default_keep)

    async def clean(self) -> Report:
        if self._lock.locked():
            raise ArtifactError(409, "A cleaning pass is already running", code="busy")
        async with self._lock, self._session() as session:
            policy = await load_policy(session)
            report = await clean(session, self.history, policy, self.db_path)
            value = json.dumps(
                {"at": report.at, "entries": report.plan["entries"], "bytes": report.plan["bytes"]}
            )
            row = await session.get(AppSetting, LAST_KEY)
            if row is None:
                session.add(AppSetting(key=LAST_KEY, value=value))
            else:
                row.value = value
            await session.commit()
        if self._findings is not None:
            try:
                await self._findings.withdraw("cleaning_failed")
            except Exception:  # the pass itself worked
                logger.exception("The finding of a failed pass could not be withdrawn")
        if self._bus is not None:
            self._bus.publish(
                "storage.cleaned", {"at": report.at, "entries": report.plan["entries"]}
            )
        return report

    async def shrink(self) -> dict[str, Any]:
        if self._lock.locked():
            raise ArtifactError(409, "A cleaning pass is already running", code="busy")
        async with self._lock:
            return await shrink(self.db_path)

    async def status(self) -> dict[str, Any]:
        async with self._session() as session:
            policy = await load_policy(session)
            row = await session.get(AppSetting, LAST_KEY)
            data = await run_data_bytes(session)
        try:
            last = json.loads(row.value) if row is not None else None
        except ValueError:
            last = None
        interval = policy.clean_interval_hours
        since = self._started
        if last is not None:
            with contextlib.suppress(ValueError, KeyError, TypeError):
                since = datetime.fromisoformat(last["at"])
        return {
            "db": await asyncio.to_thread(info, self.db_path, policy.warn_bytes),
            "run_data_bytes": data,
            "last_clean": last,
            "interval_hours": interval,
            "next_clean_at": (since + timedelta(hours=interval)).isoformat() if interval else None,
            "defaults": {
                "storage_keep_executions": self.history.default_keep,
                **output_kib_most(),
            },
            # the most the two limits of a stored output can be: the size of a value stored now (they count KiB of characters)
            "maxima": output_kib_most(),
            "on_values": dict(ON_VALUES),
        }

    async def due(self, now: datetime | None = None) -> bool:
        """Whether the interval the user set has passed since the last pass (or since the start)."""
        async with self._session() as session:
            policy = await load_policy(session)
            row = await session.get(AppSetting, LAST_KEY)
        if not policy.clean_interval_hours:
            return False
        last = self._started
        if row is not None:
            with contextlib.suppress(ValueError, KeyError):
                last = datetime.fromisoformat(json.loads(row.value)["at"])
        return (now or utcnow()) - last >= timedelta(hours=policy.clean_interval_hours)

    async def loop(self) -> None:
        """Run a pass whenever one is due; a failed pass is logged and tried again at the next check."""
        while True:
            await asyncio.sleep(self._check)
            try:
                if await self.due():
                    await self.clean()
            except Exception as error:  # a failed pass must not end the loop
                logger.exception("The data storage pass could not be done")
                await self._report_failure(error)

    async def _report_failure(self, error: Exception) -> None:
        """A failed pass becomes a finding in the system window (card #294, owner's decision); that must not end the loop either."""
        if self._findings is None:
            return
        try:
            await self._findings.raise_one(cleaning_failed(error))
        except Exception:
            logger.exception("The failed data storage pass could not be reported")
