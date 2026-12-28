"""The execution engine.

``start`` records a run for an artifact and walks it through its pipeline in a background task:
trigger, then stage by stage, action by action, along *On Pass* / *On Error*, until the last stage
is done. Every step is saved and published (``run.updated``), so a restart or a second browser
sees the same state. ``stop`` cancels the task. Starting and stopping are the same for a user
and for the system (``started_by``); the artifact is locked while its run is running.

The run row is the *current* state of an artifact and is reused by every start; each start also
opens an ``Execution`` (see ``history.py``) that keeps its steps and its end result for good.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact import identity, personal_settings
from openartifact.activity import recorder as activity
from openartifact.artifact_fields.service import card_of, card_of_new
from openartifact.comments.schemas import Author
from openartifact.database import SessionOpener
from openartifact.engine import (
    admission,
    card_waits,
    code_registry,
    decimal_separator,
    dry_run,
    end_actions,
    needed_fields,
    quota,
    run_files,
    slots,
    stop_switch,
    wait_runner,
    waker,
)
from openartifact.engine import limits as size_limits
from openartifact.engine import queue as run_queue
from openartifact.engine import resume as resume_block
from openartifact.engine.agent_prompt_files import attach_prompt_files, prompt_files_wanted
from openartifact.engine.branching import port_text
from openartifact.engine.chain import (
    Line,
    LoopRule,
    decides,
    edge_from,
    is_branch,
    locate,
    open_end,
    pipeline_chain,
)
from openartifact.engine.context import (
    GONE_CUT,
    GONE_DELETED,
    GONE_REMOVED,
    ContextError,
    NodeIndex,
    RunContext,
    RunView,
    bind_given,
    bind_inputs,
    build_outputs,
    check_card,
    depends_on_skipped,
    evicted_references,
    file_references,
    referenced_entries,
    spilled_references,
)
from openartifact.engine.decimal_separator import DEFAULT as DECIMAL_SEPARATOR_DEFAULT
from openartifact.engine.end_actions import EndAction
from openartifact.engine.error_kinds import kind_for_application_status
from openartifact.engine.executors import EXECUTORS, Limits, Registered
from openartifact.engine.history import Changes, ExecutionHistory, utcnow
from openartifact.engine.limits import RunLimits, load_limits
from openartifact.engine.long_values import OUTPUT_PREFIX, spill
from openartifact.engine.loops import LOOP_KINDS, Arrival
from openartifact.engine.results import NodeResult, ResultFile, failed
from openartifact.engine.retry import retry_of, tried
from openartifact.engine.schemas import (
    ExecutionRead,
    NodeResultRead,
    RunBoardRead,
    RunRead,
    RunStageRead,
)
from openartifact.engine.snapshot import NestingError, build_snapshot
from openartifact.engine.storage import (
    RUN_OUTPUT_CHARS,
    STEP_OUTPUT_CHARS,
    StorageLimits,
    cut_detail,
    load_policy,
)
from openartifact.engine.targets import (
    TargetError,
    load_pipeline,
    pick_start,
    plan_start,
    starts_at_trigger,
)
from openartifact.engine.telemetry import TelemetrySource
from openartifact.engine.waker import WakeOutcome
from openartifact.events import EventBus
from openartifact.exceptions import ArtifactError
from openartifact.graph import observe_state, preflight
from openartifact.graph.effects import writes
from openartifact.graph.node_types import FailureMode, Ports, kind_of
from openartifact.graph.publishing import published_numbers, version_for_run
from openartifact.guards import variables as guard_variables
from openartifact.guards.monitor import (
    FiringFailedError,
    GuardSettings,
    Monitor,
    Verdict,
    inputs_shown,
)
from openartifact.models import (
    Execution,
    ExecutionQueue,
    Graph,
    GuardAttachment,
    Lane,
    NodeKind,
    PipelineRun,
    RunNodeResult,
    RunStage,
    RunStatus,
    StageStatus,
    StartedBy,
    Task,
)
from openartifact.notifications import NOTIFIED, Notifications

logger = logging.getLogger(__name__)

#: All outputs of one execution together; when it is exceeded the oldest outputs are removed. The value at the default size of a value: an
#: execution reads the one it froze, ``walk.storage.run_chars(walk.limits)`` (at least 1 Mi, a whole value and 64 KiB; card #632 WP5).
RUN_OUTPUT_LIMIT_CHARS = RUN_OUTPUT_CHARS
#: Longest output stored for one node, at the default size of a value: an execution reads ``walk.storage.step_chars(walk.limits)``, a whole value,
#: so a value kept whole while the run lasts is whole in its step after it (card #632 WP5; it was 256 Ki).
RESULT_OUTPUT_LIMIT_CHARS = STEP_OUTPUT_CHARS
REMOVED_OUTPUT = "[output removed: the results of this execution are limited]"
OUTPUT_CUT_MARK = "[output truncated]"
#: The note of a run (and its execution) that was still running when the application restarted (``recover``, ADR-013).
INTERRUPTED_NOTE = "Interrupted by restart"
#: How the SYSTEM ended an execution that nobody stopped (``executions.end_cause``, ADR-106): the application was restarted while it ran;
#: an execution no run pointed to any more; an unexpected internal error.
END_RESTART = "restart"
END_LOST = "lost"
END_CRASH = "crash"
#: Steps a run read carries (the newest); ``results`` of the run has them all.
RUN_READ_RESULTS = 200
#: How a time limit in minutes becomes seconds (one place, so a test can make a minute short).
SECONDS_PER_MINUTE = 60
_UNSET: Any = object()
#: How long ``set_stop`` waits for starts that are on their way (they take milliseconds), and how long ``shutdown`` waits for starts, for jobs
#: and for the tasks that are finishing (close the monitor, remove the files, apply the end action: database writes of milliseconds each).
#: One value for both: what is not over within it is not going to be, and the shutdown must end.
_START_WAIT_SECONDS = 10.0
#: How often ``stop`` tries its closing write when the database is locked (the connection already waited for its own timeout), and how long
#: it pauses between the tries.
_STOP_WRITE_TRIES = 3
_STOP_WRITE_PAUSE_SECONDS = 0.2

#: The ``code`` of the 409 a start of a card that waits in the queue gets (ADR-129), like a card that is being processed.
QUEUED_CODE = admission.QUEUED_CODE
#: The note of a run that was stopped by hand (``stop`` without a reason of its own).
STOPPED_NOTE = "stopped"
#: What the 409 of a refused stop says, by the reason the owner gave: a start on its way, a stop on its way (it answers for the card) or the
#: caller being the card's own job (an agent of the run that stops its own card would cancel and await itself).
_STOP_REFUSED = {
    slots.StopRefusal.STARTING: "The artifact is just being started",
    slots.StopRefusal.STOPPING: "The artifact is already being stopped",
    slots.StopRefusal.OWN_JOB: "A run cannot stop its own card",
}


def _declared(graph: Mapping[str, Any], kind: NodeKind, key: str) -> list[dict[str, Any]]:
    """The inputs (of its Trigger) or outputs (of its Output or Complete) an action or pipeline declares; ``[]`` when it declares none (ADR-083)."""
    for node in graph["nodes"]:
        if node["kind"] == kind:
            value = (node.get("config") or {}).get(key)
            return [dict(f) for f in value] if isinstance(value, list) else []
    return []


async def _restore_whole_outputs(
    session: AsyncSession,
    execution_id: str,
    context: RunContext,
    entries: Iterable[Mapping[str, Any]] | None = None,
    keep: Iterable[Mapping[str, Any]] = (),
) -> None:
    """Put the whole output and the data of the nodes back into a context that was read from its stored text (ADR-174, addendum 4): the context holds
    only the capped output of a node (``truncated``) and none of the data it had to shed to fit its limit; the step of the execution holds both whole.
    A step whose output the run let go (:data:`REMOVED_OUTPUT`) leaves the capped output.

    A result that was carried over from a question or a handover (``restored``, ADR-105, ADR-110) is not a step of this execution: its whole output and its
    data are in the steps of the execution it came from (``held_in``, ``engine/resume.py``), and are put back from there. When that execution has been
    deleted the result stays as the block held it; it says so (``data_left_out``) and a reference to its data fails with the reason.

    ``entries`` (some results of ``context``) puts back only those: the results a node is about to read that the run let go of from memory
    (``context.evicted_references``, card #632 WP5). The steps keep them whole up to the size of a value the execution froze. ``keep`` are all
    results that node reads by reference (``context.referenced_entries``): none of them is let go of to fit the bound (card #645)."""
    sources: dict[str, list[Mapping[str, Any]]] = {}
    for entry in context.nodes.values() if entries is None else entries:
        if not isinstance(entry.get("id"), str):
            continue
        held = entry.get("held_in")
        source = held if entry.get("restored") and isinstance(held, str) else execution_id
        sources.setdefault(source, []).append(entry)
    outputs: list[tuple[Mapping[str, Any], str]] = []
    data: list[tuple[Mapping[str, Any], Any]] = []
    gone: list[tuple[Mapping[str, Any], str]] = []
    for source, held_entries in sources.items():
        found_outputs, found_data, found_gone = await _put_back(session, source, held_entries)
        outputs += found_outputs
        data += found_data
        gone += found_gone
    # one batch: what a node is about to read is let go of last (card #632 WP5); what no step keeps whole says why (card #645)
    context.put_back(outputs, data, keep=keep, gone=gone)


async def _put_back(
    session: AsyncSession, source_id: str, entries: list[Mapping[str, Any]]
) -> tuple[
    list[tuple[Mapping[str, Any], str]],
    list[tuple[Mapping[str, Any], Any]],
    list[tuple[Mapping[str, Any], str]],
]:
    """The whole outputs and the data of ``entries`` (results of a context) the steps of the execution ``source_id`` keep: ``(outputs, data, gone)``,
    each a list of ``(entry, value)``; ``gone`` holds the entries whose whole output no step keeps, with the reason (card #645): the step's output was
    removed (:data:`REMOVED_OUTPUT`), it was stored cut (``output_truncated`` in its data, the user's lower limit) or there is no step (the execution
    was deleted). A reference to such an output fails with the reason instead of reading the capped text."""
    cut = {str(entry["id"]): entry for entry in entries if entry.get("truncated")}
    bare = {str(entry["id"]): entry for entry in entries if entry.get("data") is None}
    if not cut and not bare:
        return [], [], []
    rows = await session.execute(
        select(RunNodeResult.node_id, RunNodeResult.output, RunNodeResult.data)
        .where(
            RunNodeResult.execution_id == source_id,
            RunNodeResult.node_id.in_([*cut, *bare]),
        )
        .order_by(RunNodeResult.seq)
    )
    latest = {
        node_id: (text, data) for node_id, text, data in rows.all()
    }  # the later step of a node replaces the earlier one
    outputs: list[tuple[Mapping[str, Any], str]] = []
    data: list[tuple[Mapping[str, Any], Any]] = []
    gone: list[tuple[Mapping[str, Any], str]] = []
    for node_id, entry in cut.items():
        if node_id not in latest:
            gone.append((entry, GONE_DELETED))
            continue
        text, step_data = latest[node_id]
        if text == REMOVED_OUTPUT:
            gone.append((entry, GONE_REMOVED))
        elif isinstance(step_data, Mapping) and step_data.get("output_truncated"):
            gone.append(
                (entry, GONE_CUT)
            )  # the store cut it (``_cut``): the head is no whole value
        else:  # the step's output is the whole one, however short (an output the context replaced by its mark)
            outputs.append((entry, text or ""))
    for node_id, entry in bare.items():
        found = latest.get(node_id, (None, None))[1]
        if found is not None:
            data.append((entry, found))
    return outputs, data, gone


def _mapped_outputs(walk: _Walk) -> frozenset[str]:
    """The nodes whose output a reference of the execution's frozen pipeline names (node settings, the mappings of placements and of guards, Output,
    Complete, If and Switch: ``resume.references_needed``), worked out once: their latest step is stored whole (card #645)."""
    if walk.mapped_outputs is None:
        ids, _names = resume_block.references_needed(walk.snapshot, "", "", ("output",))
        walk.mapped_outputs = frozenset(ids)
    return walk.mapped_outputs


def _cut(result: NodeResult, limit: int | None = None) -> NodeResult:
    """``result`` with its output cut to the limit of a step (the size of a value the execution froze, or the user's lower one: ADR-084,
    card #632 WP5), marked in the text, the data and the reason."""
    limit = RESULT_OUTPUT_LIMIT_CHARS if limit is None else limit
    note = f"Note: the output was cut at {limit // 1024} Ki characters"
    return replace(
        result,
        output=result.output[: limit - len(OUTPUT_CUT_MARK) - 1] + f"\n{OUTPUT_CUT_MARK}",
        data={**(result.data or {}), "output_truncated": True},
        reason=f"{result.reason}; {note[6:]}" if result.reason else note,
    )


#: The failure of a node that asks a question inside a loop: the answer would start a new run, which has no loop (card #238).
IN_A_LOOP = "A question cannot be asked inside a loop"
WAIT_IN_A_LOOP = "Wait for children cannot be used inside a loop (the wake starts a new run, which does not have the loop)"


def _item_index(context: RunContext) -> int | None:
    """The item (from 1) of the innermost For Each the walk is in, for the step that is recorded; ``None`` outside one."""
    frame = context.frame("each")
    index = frame.get("index") if frame else None
    return index if isinstance(index, int) else None


def _round(context: RunContext) -> int | None:
    """The round (from 1) of the innermost Repeat the walk is in, for the step that is recorded; ``None`` outside one."""
    frame = context.frame("repeat")
    number = frame.get("round") if frame else None
    return number if isinstance(number, int) else None


def _failed_message(node: Mapping[str, Any], reason: str) -> str:
    """Why a run stops at a failed action: its name and, when the last node said one, the reason."""
    base = f'"{node["label"]}" failed'
    return f"{base}: {reason}" if reason else base


def _in_stage(node: Mapping[str, Any]) -> bool:
    """Whether the walk of a stage goes on in this node: an action, or an If or a Switch of the stage (ADR-168). The end of the stage is none."""
    return node["kind"] == NodeKind.ACTION or node.get("stage_id") is not None


def _node_failed(node: Mapping[str, Any], result: NodeResult) -> tuple[NodeResult, str]:
    """The result and the connector of a node that failed, by its setting *If the node fails* (ADR-061).

    Whatever the setting, the failure is data of the step (``data.error`` with the message, the setting's value and the
    node), so a later node and the run's view can read it. ``fail``: the way on is the (hidden) error output, which has no
    connection, so the action ends as failed; ``continue``: On Pass (fail open: the step keeps its failure and reason);
    ``error_output``: On Fail.
    """
    mode = (node.get("config") or {}).get("on_failure") or FailureMode.FAIL
    message = result.reason or "The node failed"
    error = {"message": message, "mode": mode, "node": node["name"]}
    data = {**(result.data or {}), "error": error}
    if mode == FailureMode.CONTINUE:
        return (
            replace(result, data=data, reason=f"{message} (continued through On Pass)"),
            Ports.PASS,
        )
    return replace(
        result, data=data
    ), Ports.FAIL  # error_output follows the connection, stop has none


async def _unknown_kind(node: dict[str, Any], limits: Limits, view: Any = None) -> NodeResult:
    """What runs for a node of a kind that is not registered (ADR-131, addendum 7): the step fails with a clear reason."""
    return failed(
        f"The node kind '{node['kind']}' is not registered in this installation "
        "(the distribution that adds it is missing); the node is kept but cannot run",
        kind="unknown",
    )


class _RunFailedError(Exception):
    """The run cannot go on (shown as the note of a failed run)."""


class _ObservationEndedError(Exception):
    """An observed run (ADR-088) reached a node that needs what a skipped write would have produced: it cannot be observed any further, so
    the run ends there as done, with this text as its note. It is not a failure and it does not take On Fail."""


def _not_observable(name: str) -> _ObservationEndedError:
    return _ObservationEndedError(
        f"Observed up to '{name}': from there on the run needs what a skipped step would have produced, so it cannot be observed any further"
    )


class _RunPausedError(Exception):
    """A guard paused the run: it ends ``stopped`` with the reason as its note and can be started again."""


class _QueueEntryGoneError(Exception):
    """A queued start was cancelled (or its card deleted) while its processing was about to begin: nothing is started."""


class _NeedsQueueError(Exception):
    """A start that could go on at once finds no room for its first action with an agent in the weighted quota: it is queued instead (ADR-128)."""


class _QuotaFullError(Exception):
    """The queued start at the head of the queue finds no room for its first action with an agent: it stays queued; ``kind`` is what it waits for."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


class _RunSuspendedError(Exception):
    """The run waits in the middle of its pipeline for the weighted quota (ADR-128): its state is stored, the job ends here and the wake-up starts it
    again at the same action. It is neither a failure nor an end."""


class _RunWaitingError(Exception):
    """The run asked a question (the Artifact node's *Ask yes or no*, ADR-105, or *Ask the user*, ADR-150) and ends here as an ordinary finished run: the answer starts a NEW
    run that goes on after the node. Nothing is suspended and no slot is held; the text is the note of the finished run."""


@dataclass
class _Walk:
    """What one execution of a run carries along: its snapshot, the steps taken and where it is."""

    task_id: str
    execution_id: str | None
    snapshot: dict[str, Any]
    steps: int = 0
    #: The entry of the outermost pipeline the run is in (the walk may be deeper, in a called one).
    top_entry: str | None = None
    #: The run of the outermost pipeline is at a branch node between the stages: a failure there is no failure of the stage before it.
    at_branch: bool = False
    #: Where the run is while it executes an action (stored with every step it records).
    pipeline_id: str | None = None
    depth: int = 0
    stage_id: str | None = None
    action_id: str | None = None
    seq: int = 0
    #: The context of the execution (kept in ``executions.context``, written with every step).
    context: RunContext = field(default_factory=RunContext)
    index: NodeIndex = field(default_factory=NodeIndex)
    #: The limits the execution froze at its start (Settings > Personal > Execution).
    limits: RunLimits = field(default_factory=RunLimits)
    #: What the execution stores of its steps, frozen at its start (the user's *Data storage* limits, ADR-084).
    storage: StorageLimits = field(default_factory=StorageLimits)
    #: The decimal mark of the numbers in conditions, frozen at its start (the user's *Decimal separator*, card #454).
    decimal_separator: str = DECIMAL_SEPARATOR_DEFAULT
    #: The guards of the execution (ADR-060) and the path of pipeline nodes that leads to where the walk is.
    monitor: Monitor | None = None
    path: str = ""
    #: What an interval guard decided while the flow ran (the job was cancelled for it).
    interrupt: Verdict | None = None
    #: The task that walks this run (the job); an interval guard cancels this one, not whatever job the card has when it decides.
    job: asyncio.Task[None] | None = None
    #: The walk is over and the job is ending the run (its failure, its pause, its close, the last steps): a verdict that comes now has nothing
    #: left to stop, and a cancel from it would break the write that ends the run. Set before the first ``await`` of each way the run ends.
    ending: bool = False
    #: The outputs the Output node of the action definition that just ended handed back (ADR-083); ``None`` when it declares none.
    outputs: dict[str, Any] | None = None
    #: The run is a dry run (ADR-086): what writes is skipped, a timer does not wait, the tools of an agent that change something answer
    #: that it was a dry run.
    dry_run: bool = False
    #: The run was started by the observe mode of its pipeline (ADR-088): also a dry run; a node that waits for a skipped write ends it as done.
    observed: bool = False
    #: The values given at the start for the inputs of the entry action (``{"action_id", "values"}``, already checked), used once.
    entry_inputs: dict[str, Any] | None = None
    #: The run is the answer to a question (ADR-105, ADR-150): ``{"node_id", "action_id", "definition_id", "approved", "text"}`` (``approved`` is ``None`` for the text answer of *Ask the user*); the action walks on after the node.
    resume: dict[str, Any] | None = None
    #: The asking node of this run has written its question: the run ends right after the step is recorded.
    waiting: bool = False
    #: What the run that ends at a node that waits says as its note, when it is not a question (the node *Wait for children*, ADR-182).
    waiting_note: str = ""
    #: Where the run stands, for the handover of a guard (ADR-110): ``"open"`` while the action runs, ``"passed"`` once it has passed; the graph of
    #: the actions of the stage and the stage, to work out what follows; the last node of the action that completed (``definition_id``, ``node_id``,
    #: ``port``); and where the run began (a guard may fire before the first stage).
    action_state: str = "open"
    action_graph: dict[str, Any] | None = None
    last_done: dict[str, Any] | None = None
    begin: tuple[str | None, str | None] = (None, None)
    #: The error kind (ADR-112) of the node that failed last in this walk: the kind an action takes when it ends as failed, and a failed step
    #: that has no result of its own (an Output reached by its fail input).
    last_error_kind: str = ""
    #: The last try of the action that runs now failed at its entry: its inputs could not be bound, no node of its definition ran (set and
    #: cleared by ``_run_action``; the failure is recorded as a step of the definition's Trigger, ``_record_failed_entry``).
    entry_failed: bool = False
    #: Which nodes of the frozen pipeline read files of which (``run_files.file_users``), worked out when the first node made files.
    file_users: dict[str, set[str]] | None = None
    #: Which files of which node a setting refers to (``run_files.paths_read``), worked out when the first agent step ended.
    file_paths: dict[str, set[str]] | None = None
    #: An action with an agent ended and gave its place back: the queue is looked at again at the next action (a run that goes on takes the next
    #: place before a start that waits), or when the run ends.
    wake_pending: bool = False
    #: The nodes whose output a reference of the frozen pipeline names (:func:`_mapped_outputs`), worked out at the first stored output.
    mapped_outputs: frozenset[str] | None = None
    #: The run holds a place in the weighted quota for the action it is in (the ledger says which).
    holding: bool = False
    #: The seconds the execution ran before its last wait (they count for the time limit, the wait does not) and when this stretch began.
    elapsed_before: float = 0.0
    began: float = 0.0
    #: The time limit of the execution, to be stopped while a run waits inside a called pipeline.
    deadline: asyncio.Timeout | None = None

    def elapsed(self) -> float:
        """The seconds the execution has run (the waits are not in it)."""
        return self.elapsed_before + (time.monotonic() - self.began)

    def step(self) -> None:
        """Count a step; actions and the nodes of their definitions count against the same limit, so a
        pipeline that loops for ever fails instead of running for ever."""
        self.steps += 1
        if self.steps > self.limits.max_steps:
            raise _RunFailedError(
                f"The pipeline does not come to an end: more than {self.limits.max_steps} steps "
                "(Settings > Personal > Execution)"
            )


def _run_view(walk: _Walk, view: RunView | None = None, *, record: bool = True) -> RunView:
    """The view a node of the run reads: ``view`` (a guard's own copy of the run) or the run's context, with what the execution froze at its start
    (the limits of lists, loops and the Workbench, the decimal separator, the user's limit of a stored text). A node that is given the bare
    ``RunView`` reads numbers with the default separator and judges lists by the default limit. ``record`` is false for the action of a guard,
    which is no step of the run and keeps no files."""
    return replace(
        view or RunView(walk.context, walk.index, walk.task_id, walk.execution_id, walk.dry_run),
        keeps_files=record
        and walk.execution_id is not None,  # a guard's own action is no step of the run (ADR-154)
        list_max_items=walk.limits.list_max_items,  # the limit the execution froze (card #237)
        loop_max_rounds=walk.limits.loop_max_rounds,  # likewise (card #239)
        workbench=walk.limits.workbench(),  # likewise (card #241)
        decimal_separator=walk.decimal_separator,  # likewise (card #454)
        turn_entry_chars=walk.storage.step_chars(
            walk.limits
        ),  # the limit of a stored text: the size of a value the execution froze, or the user's lower one (card #430, card #632 WP5)
    )


class _GuardHooks:
    """What the engine does for the guard monitor of one execution."""

    def __init__(self, engine: RunEngine, walk: _Walk) -> None:
        self._engine = engine
        self._walk = walk

    async def run_body(
        self,
        guard: Mapping[str, Any],
        facts: Mapping[str, Any],
        *,
        event: str = "",
        given: list[dict[str, Any]] | None = None,
    ) -> tuple[bool, str]:
        """The guard's own action, as a child of the run: a copy of the run's context with the facts as
        ``${var.guard_*}``; what it does to that copy is not kept.

        When the action declares inputs (ADR-177), they are bound from the mapping of the place the guard is attached to, in the copy, before
        anything else: the action reads ``${input.NAME}`` and nothing of the inputs of the action it watches. An input that cannot be bound
        (required and without a value, of the wrong type, a reference that cannot be resolved, a file that is damaged) is a failure of the action,
        ``(False, why)``, so the guard's fallback applies; the action does not run. An action that declares no inputs runs as it always did."""
        walk = self._walk
        definition_id = str(guard.get("definition_id") or "")
        definition = walk.snapshot.get("guard_definitions", {}).get(definition_id)
        if definition is None:
            raise RuntimeError("the guard has no action to run")
        context = (
            walk.context.copy()
        )  # taken at once, between two awaits: one consistent picture of the run
        declared = _declared(definition, NodeKind.TRIGGER, "inputs")
        if declared:
            try:
                with size_limits.frozen(
                    walk.limits
                ):  # bound within the run's sizes, like the action itself below (ADR-178)
                    context.inputs = await self._bind(guard, definition, declared, context, event)
            except ContextError as error:
                if walk.observed and depends_on_skipped(str(error)):
                    # it needs what a skipped write would have made: no decision of the action and no stop of the run (ADR-088)
                    raise FiringFailedError(f"not observable: {error}; the flow went on") from error
                return False, str(error)
            if given is not None:
                given.extend(inputs_shown(declared, context.inputs))
        # the names are those of the one list of guard values (guards/variables.py, ADR-177): the check and the editor read the same list
        inputs: dict[str, Any] = {guard_variables.NAME: str(guard.get("name", ""))}
        for key, value in facts.items():
            name = guard_variables.variable_of(key)  # None for `var.NAME`: a run variable already
            if name is not None:
                inputs[name] = value
        # where the guard looks (a SQLite node of the guard action reads the run through these, ADR-068)
        inputs[guard_variables.EXECUTION] = walk.execution_id or ""
        inputs[guard_variables.TASK] = walk.task_id
        context.set_vars(inputs)
        view = RunView(
            context,
            NodeIndex.of_graphs([definition]),
            walk.task_id,
            walk.execution_id,
            walk.dry_run,
        )
        with size_limits.frozen(
            walk.limits
        ):  # the run's sizes, also when the guard decides outside the run's task (ADR-178)
            return await self._engine._run_definition(definition_id, definition, walk, view)

    async def _bind(
        self,
        guard: Mapping[str, Any],
        definition: Mapping[str, Any],
        declared: list[dict[str, Any]],
        context: RunContext,
        event: str,
    ) -> dict[str, Any]:
        """The inputs of the guard's own action, bound from the place's mapping (``input_values`` of the attachment, frozen with the run) with the
        rules of a placement (``bind_inputs``, ADR-083, ADR-171). Only ``context``, the guard's copy, is read and changed: the card in it is read as it
        is now (the run's own context is changed between nodes only, and an interval guard fires in the middle of one); at ``fail`` its inputs are
        emptied first (the action that failed has restored the earlier ones, which belong to no one here). The references read the run's nodes (the
        run's index) and a value the run keeps in a file arrives whole (ADR-142, ADR-146). :class:`ContextError` says why it cannot be bound."""
        walk, engine = self._walk, self._engine
        await engine._refresh_card(walk, context, strict=False)
        if event == "fail":
            context.inputs = {}
        place = {
            "kind": NodeKind.ACTION,
            "config": {"input_values": dict(guard.get("input_values") or {})},
        }
        name = str(definition.get("name") or "")
        view = RunView(context, walk.index, walk.task_id, walk.execution_id, walk.dry_run)
        try:
            view = await engine._view_with_files(walk, view, place)
        except _RunFailedError as error:  # a file of the run is damaged: this firing cannot read it, the run itself goes on
            raise ContextError(f"{name}: {error}") from error
        return bind_inputs(place, name, declared, view, engine._limits.inputs_max_bytes)

    def _position(self) -> dict[str, Any] | None:
        """Where the run goes on after an approval of a handover (ADR-110), as the arguments of ``resume.build_after`` (``stage_id``, ``action_id`` and, for
        a node, ``definition_id``, ``node`` and ``port``); ``None`` when nothing follows. The rule: after the last node of the action that completed (a node
        that was running when the guard fired has no result and runs again); when the action has passed, with the next action or stage; when no node of it
        completed, from the trigger of the action."""
        walk = self._walk
        snapshot = walk.snapshot
        chain = pipeline_chain(snapshot["nodes"], snapshot["edges"])
        if walk.stage_id is None:  # before the first stage: the run began where it was started
            stage_id, action_id = walk.begin
            if stage_id is None:
                return None  # a branch node after the Trigger decides where the run goes: the handover does not guess it (ADR-168)
            entry = next((e for e in chain if e["id"] == stage_id), chain[0] if chain else None)
            if entry is None:
                return None
            return {
                "stage_id": entry["id"],
                "action_id": action_id or entry.get("first_action_id"),
            }
        if walk.action_state == "passed":
            graph = walk.action_graph or snapshot
            edge = edge_from(graph["edges"], str(walk.action_id), Ports.PASS)
            if edge is None:
                return None
            nodes = {n["id"]: n for n in graph["nodes"]}
            target = nodes.get(edge["target_id"])
            if target is not None and target["kind"] == NodeKind.ACTION:
                return {"stage_id": walk.stage_id, "action_id": target["id"]}
            if target is not None and _in_stage(target):
                return None  # an If or a Switch decides what follows: the handover does not guess the branch (ADR-168)
            line = Line(snapshot["nodes"], snapshot["edges"])
            if (
                line.has_branch()
            ):  # the line is a graph: the node after the stage is what its end leads to
                stage = line.by_id.get(str(walk.stage_id))
                after = line.after(stage, Ports.END) if stage is not None else None
                if after is None or is_branch(after) or not line.on_line(after):
                    return None  # a branch node decides what follows: the handover does not guess the branch (ADR-168)
                following = line.entry(after)
            else:
                at = next((i for i, e in enumerate(chain) if e["id"] == walk.stage_id), -1)
                if at < 0 or at + 1 >= len(chain):
                    return None
                following = chain[at + 1]
            return {"stage_id": following["id"], "action_id": following.get("first_action_id")}
        done = walk.last_done
        if done is not None and walk.action_id is not None:
            definition = walk.snapshot["definitions"].get(str(done["definition_id"]))
            node = next(
                (n for n in (definition or {}).get("nodes", []) if n["id"] == done["node_id"]), None
            )
            if node is not None:
                return {
                    "stage_id": walk.stage_id,
                    "action_id": walk.action_id,
                    "definition_id": done["definition_id"],
                    "node": node,
                    "port": done["port"],
                }
        return {"stage_id": walk.stage_id, "action_id": walk.action_id}

    async def notify(self, guard: Mapping[str, Any]) -> str:
        """The consequence ``notify`` (ADR-145): one notification that names the guard and leads to this execution (see ``Hooks.notify``). A dry run
        and a hidden card tell nothing; a failure is swallowed, the run goes on."""
        walk = self._walk
        if walk.dry_run:
            return "dry_run"
        try:
            async with self._engine._session() as session:
                task = await session.get(Task, walk.task_id)
            if task is None or task.technical or walk.execution_id is None:
                return "not_sent"
            sent = Notifications(self._engine._bus).rule_executed(
                str(guard.get("name") or ""),
                1,
                link=f"/artifacts/{task.number}/executions/{walk.execution_id}",
            )
        except Exception:
            logger.debug("The notification of a guard was not sent", exc_info=True)
            return "not_sent"
        return NOTIFIED if sent else "not_sent"

    async def ask_user(self, guard: Mapping[str, Any], text: str) -> str:
        """The consequence ``handover`` (ADR-110): the yes/no question on the card with where an approval goes on (see ``Hooks.ask_user``)."""
        walk = self._walk
        if walk.dry_run:
            return "dry_run"  # a dry run asks nothing
        if walk.path or walk.depth != 0:
            return "unsupported"  # a called pipeline cannot be started at; the run only pauses
        position = self._position()
        if position is None:
            return "nothing_follows"
        gateway = self._engine._limits.comments
        if gateway is None:
            return "unsupported"
        author = Author("run", str(guard.get("name") or "Guard"), walk.execution_id)
        guard_id = str(guard.get("id") or "")
        for earlier in await gateway.comments(walk.task_id):
            if not (
                earlier.kind == "question"
                and earlier.approval
                and not earlier.answered
                and earlier.author == author.name
            ):
                continue
            # the name only narrows it down: two guards may be called alike, the question is this guard's when its block says so
            block_of = await gateway.resume_of(walk.task_id, earlier.id)
            if block_of is not None and block_of.get("guard_id") == guard_id:
                return "open"  # the question of an earlier stop of this guard is still waiting: it is not asked twice
        try:
            block = resume_block.build_after(
                walk.context,
                walk.snapshot,
                pipeline_id=str(walk.snapshot["id"]),
                execution_id=walk.execution_id,
                files=await self._engine._variable_files(walk),
                **position,
            )
            block["guard_id"] = guard_id
            await gateway.add(walk.task_id, text, author, kind="question", resume=block)
        except (resume_block.ResumeError, run_files.FileStoreError, ArtifactError) as error:
            logger.warning("The handover of a guard could not ask: %s", error)
            return "unsupported"
        return "asked"

    async def interrupt(self, verdict: Verdict) -> None:
        if self._walk.ending:
            return  # the run is ending: what it ends as is decided, the job is not cancelled for a verdict that came too late
        self._walk.interrupt = verdict
        job = self._walk.job
        if job is not None and not job.done():
            job.cancel()

    def _latest(self, state: str) -> str:
        """The state of the monitor as it is now. ``state`` was dumped before the awaits that came after it; it is what is stored only when there
        is no monitor to ask."""
        monitor = self._walk.monitor
        return monitor.dump() if monitor is not None else state

    async def fired(self, firing: Mapping[str, Any], state: str) -> None:
        """An activity entry of the artifact (kind ``guard``, the guard as the actor, the facts) and the state."""
        walk = self._walk
        data = {k: v for k, v in firing.items() if k not in ("at", "scope_id")}
        async with (
            self._engine._guard_state_lock(walk.execution_id),
            self._engine._session() as session,
        ):
            entry = await activity.record(
                session,
                walk.task_id,
                "guard",
                Author("system", str(firing["guard"])),
                data,
                execution_id=walk.execution_id,
            )
            if walk.execution_id is not None:
                await session.execute(
                    update(Execution)
                    .where(Execution.id == walk.execution_id)
                    .values(guard_state=self._latest(state))
                )
            await session.commit()
        self._engine._bus.publish("activity.created", entry.model_dump(mode="json"))
        self._engine._bus.publish(
            "guard.fired", {"task_id": walk.task_id, "execution_id": walk.execution_id, **firing}
        )

    async def persist(self, state: str) -> None:
        await self._engine._store_guard_state(self._walk.execution_id, lambda: self._latest(state))


class RunEngine:
    """Starts, stops and executes runs."""

    def __init__(
        self,
        bus: EventBus,
        session: SessionOpener,
        max_runs: int = 8,
        limits: Limits | None = None,
        history_default_keep: int = 50,
        guards: GuardSettings | None = None,
        telemetry: TelemetrySource | None = None,
    ) -> None:
        self._bus = bus
        #: What the agents of a running execution do (the ``agent.*`` facts of the guards); ``None``: nothing is known.
        self._telemetry = telemetry
        self.history = ExecutionHistory(bus, history_default_keep)
        self._session = session
        self._limits = limits or Limits()
        #: The places: the starts on their way, the running jobs, the jobs parked inside a called pipeline, the cards being stopped, the
        #: operator's cap (``max_runs``) and the user's limit (ADR-100).
        self._slots = slots.RunSlots(max_runs)
        #: The copies of the queue (ADR-129, ADR-128): the cards that wait in it, the starts being written into it and the runs that wait in the
        #: middle of their pipeline for the weighted quota (the database has the truth; :meth:`wake` reads it again).
        self._queue_mirror = run_queue.QueueMirror()
        #: What the running actions with an agent hold of the weighted quota (ADR-128), the quota (``None``: off) and the weights as this process
        #: last saw them in the personal settings.
        self._quota_gate = quota.QuotaGate()
        #: The emergency stop (ADR-076) as this process last saw it: no execution starts while it is on.
        self._stop_gate = stop_switch.StopGate()
        #: The decisions that read the four owners above together: who may start, whether a start must queue, the place of an action.
        self._admission = admission.Admission(
            self._stop_gate, self._quota_gate, self._slots, self._queue_mirror
        )
        #: The wake-ups of the queue: one at a time, none once the application shuts down. It calls back into the engine through lambdas that
        #: look the attribute up when they are called (tests put their own ``_session`` and ``_start`` on the engine).
        self._waker = waker.Waker(
            self._admission,
            open_session=lambda: self._session(),
            publish_places=lambda: self._publish_places(),
            start_entry=lambda entry: self._start_entry(entry),
            wake_waiting=lambda entry: self._wake_waiting(entry),
            quiet_wake=lambda: self._wake_quietly(),
        )
        #: What the engine, the waker and the walk of a run share about the life of the application (it is shutting down); the waker holds it.
        self._state = self._waker.state
        self.guard_settings = guards or GuardSettings()
        #: The guard monitor of every execution that runs, by execution id (heartbeats, previews).
        self.monitors: dict[str, tuple[str, Monitor]] = {}
        #: One write of ``executions.guard_state`` at a time per execution (see :meth:`_guard_state_lock`).
        self._guard_state_locks: dict[str, asyncio.Lock] = {}
        #: What a run asked to be done to its own card when it ends (ADR-111). Kept in memory: a restart interrupts the run, and the card
        #: stays as it was.
        self._ends = end_actions.EndActions()
        #: Does an end action (``(task id, action, who asked)``); the artifact service sets it, the engine does not know how to archive or delete.
        self.on_run_end: Callable[[str, EndAction, Any], Awaitable[None]] | None = None
        #: Told ``(task id, execution id)`` when a run is over, after its end action (ADR-182): the wake service looks at the wakes that were remembered for the card
        #: while the run went on. The wake service sets it; the engine does not know who is woken.
        self.on_run_over: Callable[[str, str], Awaitable[None]] | None = None
        #: The yes/no question an agent asked through its board tools (ADR-111), by execution: ``(text, agent)``, written when its node ends;
        #: and the executions that asked one (one each).
        self._agent_questions: dict[str, tuple[str, str]] = {}
        self._asked_executions: set[str] = set()

    # ── reading ───────────────────────────────────────────────────────

    async def read(self, session: AsyncSession, run: PipelineRun) -> RunRead:
        """The run as the API returns it: where it is, in names, and the status of every stage."""
        snapshot = json.loads(run.snapshot)
        graphs = [snapshot, *snapshot.get("pipelines", {}).values()]
        labels = {n["id"]: n["label"] for graph in graphs for n in graph["nodes"]}
        stages = (
            await session.execute(
                select(RunStage).where(RunStage.run_id == run.id).order_by(RunStage.position)
            )
        ).scalars()
        results, results_cut = await self.node_results(session, run.execution_id, preview=True)
        execution_number, context_size, status = None, 0, RunStatus(run.status)
        if run.execution_id is not None:
            row = (
                await session.execute(
                    select(
                        Execution.number, func.length(Execution.context), Execution.status
                    ).where(Execution.id == run.execution_id)
                )
            ).one_or_none()
            if row is not None:
                execution_number, context_size = row[0], row[1] or 0
                if row[2] == RunStatus.WAITING:
                    status = RunStatus.WAITING  # the run row stays ``running`` (the card is in processing); the run says it waits (ADR-128)
        where = locate(snapshot, run.stage_id)
        nested = where["pipeline_id"] is not None
        return RunRead(
            id=run.id,
            task_id=run.task_id,
            root_pipeline_id=run.pipeline_id,
            root_pipeline_name=snapshot["name"],
            pipeline_id=where["pipeline_id"] or run.pipeline_id,
            pipeline_name=where["pipeline_name"],
            resume_stage_id=where["entry_id"],
            resume_action_id=None if nested else run.action_id,
            status=status,
            started_by=StartedBy(run.started_by),
            dry_run=bool(run.dry_run),
            observed=bool(run.observed),
            note=run.note,
            stage_id=run.stage_id,
            stage_name=labels.get(run.stage_id or ""),
            action_id=run.action_id,
            action_name=labels.get(run.action_id or ""),
            stages=[
                RunStageRead(id=s.stage_id, name=s.name, status=StageStatus(s.status))
                for s in stages
            ],
            node_results=results,
            node_results_truncated=results_cut,
            execution_id=run.execution_id,
            execution_number=execution_number,
            context_size=context_size,
            updated_at=run.updated_at,
        )

    @staticmethod
    async def node_results(
        session: AsyncSession, execution_id: str | None, *, preview: bool = False
    ) -> tuple[list[NodeResultRead], bool]:
        """The steps of the execution in order and whether older ones were left out.

        ``preview`` is what a run read carries: the last ``RUN_READ_RESULTS`` steps with long
        outputs cut. Without it: all steps, complete.
        """
        if execution_id is None:
            return [], False
        query = select(RunNodeResult).where(RunNodeResult.execution_id == execution_id)
        if not preview:
            rows = (await session.execute(query.order_by(RunNodeResult.seq))).scalars().all()
            return [NodeResultRead.of(row) for row in rows], False
        newest = (
            (
                await session.execute(
                    query.order_by(RunNodeResult.seq.desc()).limit(RUN_READ_RESULTS + 1)
                )
            )
            .scalars()
            .all()
        )
        cut = len(newest) > RUN_READ_RESULTS
        rows = list(reversed(newest[:RUN_READ_RESULTS]))
        return [NodeResultRead.of(row, preview=True) for row in rows], cut

    async def list_all(self, session: AsyncSession) -> list[RunRead]:
        """Every run."""
        runs = (await session.execute(select(PipelineRun))).scalars().all()
        return [await self.read(session, run) for run in runs]

    async def list_board(self, session: AsyncSession) -> list[RunBoardRead]:
        """Every run as the board reads it: the same values as :meth:`list_all` for these fields, without the stages and the steps, and
        with one statement for the state of all executions instead of three per run."""
        runs = (await session.execute(select(PipelineRun))).scalars().all()
        ids = [run.execution_id for run in runs if run.execution_id is not None]
        waiting = (
            set(
                (
                    await session.execute(
                        select(Execution.id).where(
                            Execution.id.in_(ids), Execution.status == RunStatus.WAITING
                        )
                    )
                ).scalars()
            )
            if ids
            else set()
        )
        rows = []
        for run in runs:
            snapshot = json.loads(run.snapshot)
            graphs = [snapshot, *snapshot.get("pipelines", {}).values()]
            labels = {n["id"]: n["label"] for graph in graphs for n in graph["nodes"]}
            where = locate(snapshot, run.stage_id)
            nested = where["pipeline_id"] is not None
            rows.append(
                RunBoardRead(
                    task_id=run.task_id,
                    root_pipeline_id=run.pipeline_id,
                    pipeline_name=where["pipeline_name"],
                    resume_stage_id=where["entry_id"],
                    resume_action_id=None if nested else run.action_id,
                    status=RunStatus.WAITING
                    if run.execution_id in waiting
                    else RunStatus(run.status),
                    stage_name=labels.get(run.stage_id or ""),
                    action_name=labels.get(run.action_id or ""),
                )
            )
        return rows

    async def _publish(self, task_id: str) -> None:
        async with self._session() as session:
            run = await self._run_of(session, task_id)
            if run is not None:
                self._bus.publish(
                    "run.updated", (await self.read(session, run)).model_dump(mode="json")
                )

    @staticmethod
    async def _published_now(session: AsyncSession, graph_id: str | None) -> int | None:
        """The published version number of the graph now (what a rerun would use; ADR-099)."""
        return (await published_numbers(session, [graph_id])).get(graph_id or "")

    @staticmethod
    async def _run_of(session: AsyncSession, task_id: str) -> PipelineRun | None:
        return await session.scalar(select(PipelineRun).where(PipelineRun.task_id == task_id))

    # ── starting and stopping ─────────────────────────────────────────

    async def start(
        self,
        task_id: str,
        pipeline_id: str,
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
        """Start (or restart) the artifact in a pipeline, at a stage and action (default: the first).

        ``definition_id`` (a dry run only, ADR-089): run that action definition by itself, from its Trigger to its Output, instead of a
        pipeline (``pipeline_id`` is then the definition's id too, it names what ran).

        Stages before the starting stage count as done: those the artifact has passed keep that
        status, the others are marked ``skipped``.

        ``dry_run`` (ADR-086): a run under real conditions that skips what writes; it leaves the artifact's own target (pipeline, stage,
        action) as it is. ``version`` (``draft`` or ``published``, dry runs only) says which version of the graphs it freezes:
        ``None`` is the published one. ``inputs`` are values for the declared inputs of the entry: the action's when ``action_id`` is
        given, else the pipeline's own (dry runs only). A real start keeps the pipeline, stage and action it was started with on the artifact
        (``retarget``, the default); ``retarget=False`` leaves the artifact's own target as it is, as a dry run does: the answer to a question
        (ADR-103) starts a run elsewhere without moving the card. ``resume`` (ADR-105, ``{"block", "approved", "text"}``): the answer to a question (``approved`` is ``None`` for the text answer of *Ask the user*, ADR-150);
        the run starts at the action that asked, puts the carried results into its context and goes on after the asking node.

        A real start that meets a limit (the operator's ``max_concurrent_runs``, the user's parallel executions) or finds others waiting is not
        refused but queued (ADR-129): an execution with the status ``queued`` is stored and the answer is a :class:`RunRead` with that status and its
        ``queue_position``; the queued starts begin in the order they were queued, one wake-up of the queue at a time, and a wake-up looks at the
        head only. A start that finds nobody waiting and a free place begins at once; one that is still being written into the queue is not
        counted among those that wait. A dry run is interactive: it always starts at once, never
        queued and never refused at a limit, but while it runs it counts as an execution for the starts that wait.
        """
        if not dry_run and (inputs is not None or version is not None):
            raise ArtifactError(422, "inputs and version are for a dry run")
        if not dry_run and definition_id is not None:
            raise ArtifactError(422, "an action to run by itself is for a dry run")
        if version not in (None, "draft", "published"):
            raise ArtifactError(422, "version is draft or published")
        # Everything up to the registration of the background task happens for one artifact at a time:
        # the check below runs before the first await, so a second start cannot slip in.
        if self._state.closing:
            raise ArtifactError(
                409, "The application is shutting down", admission.SHUTTING_DOWN_CODE
            )
        request = {
            "pipeline_id": pipeline_id,
            "stage_id": stage_id,
            "action_id": action_id,
            "started_by": str(started_by),
            "retarget": retarget,
            "resume": dict(resume) if resume is not None else None,
        }
        # the check and the mark of the card are one step of the admission: a refusal marks nothing, a start that must queue is marked as being
        # queued, any other is marked as having a start on its way
        refusal = self._admission.try_begin_start(task_id, dry_run=dry_run)
        if refusal is admission.StartRefusal.MUST_QUEUE:
            return await self._enqueue_guarded(task_id, request)
        if refusal is not None:
            raise admission.refusal_error(refusal)
        try:
            return await self._start(
                task_id,
                pipeline_id=pipeline_id,
                stage_id=stage_id,
                action_id=action_id,
                started_by=started_by,
                dry_run=dry_run,
                inputs=inputs,
                version=version,
                definition_id=definition_id,
                retarget=retarget,
                resume=resume,
            )
        except _NeedsQueueError:
            self._queue_mirror.begin_queuing(
                task_id
            )  # before the mark of the start is let go: no second start of the card can slip in between
        finally:
            self._slots.end_start(task_id)
        # the first action with an agent finds no room in the weighted quota (ADR-128): the start waits in the queue like one at a limit
        try:
            return await self._enqueue(task_id, request)
        finally:
            self._queue_mirror.end_queuing(task_id)

    async def _enqueue_guarded(self, task_id: str, request: dict[str, Any]) -> RunRead:
        """Queue a start (a limit is reached or others wait): the admission marked the card as being queued, the mark goes when the start is
        written."""
        try:
            return await self._enqueue(task_id, request)
        finally:
            self._queue_mirror.end_queuing(task_id)

    # ── the queue (ADR-129) ───────────────────────────────────────────

    async def _enqueue(self, task_id: str, request: dict[str, Any]) -> RunRead:
        """Keep a real start that has to wait: an execution ``queued`` and its entry in the queue, in one transaction.

        Everything that can be told now is told now (an unknown pipeline, stage or action, a node of an answer that is gone, a card too large:
        422 or 409 as for a start). Nothing is frozen: the pipeline and the card are read when the processing begins, so the card stays as
        changeable as it is. The answer is the queued execution with its place; a wake-up follows, because a place may have become free while
        this was being written.
        """
        pipeline_id, stage_id, action_id = (
            request["pipeline_id"],
            request["stage_id"],
            request["action_id"],
        )
        resume = request["resume"]
        async with self._session() as session:
            task = await session.get(Task, task_id)
            if task is None:
                raise ArtifactError(404, "Artifact not found")
            try:
                snapshot = await build_snapshot(session, await load_pipeline(session, pipeline_id))
                chain = pipeline_chain(snapshot["nodes"], snapshot["edges"])
                _index, entry, first_action = pick_start(chain, stage_id, action_id)
                at_trigger = starts_at_trigger(
                    snapshot["nodes"], snapshot["edges"], stage_id, action_id
                )
            except (TargetError, NestingError) as error:
                raise ArtifactError(
                    422, str(error), None if resume is None else resume_block.PLACE_GONE_CODE
                ) from error
            if resume is not None:
                try:
                    resume_block.check(snapshot, resume["block"])
                except resume_block.ResumeError as error:
                    raise ArtifactError(409, str(error), "resume_gone") from error
            try:
                check_card(await card_of(session, task))
            except ContextError as error:
                raise ArtifactError(422, str(error)) from error
            execution = await self.history.open(
                session,
                task,
                pipeline_id=pipeline_id,
                snapshot=snapshot,
                stage_id=None if at_trigger else entry["id"],
                action_id=None
                if at_trigger
                else (first_action if entry["kind"] == NodeKind.STAGE else None),
                started_by=request["started_by"],
                context=None,
                queued=True,
            )
            try:
                position = await run_queue.add(session, execution.id, task_id, request)
            except IntegrityError as error:
                raise ArtifactError(409, "The artifact is already queued", QUEUED_CODE) from error
            execution.note = run_queue.note_of(position)
            changes = Changes()
            changes.updated.append(ExecutionRead.of(execution))
            await self.history.prune(session, task, changes)
            if await self._stop_gate.blocks(session):
                raise ArtifactError(409, stop_switch.MESSAGE, stop_switch.CODE)
            await session.commit()
            result = self._queued_read(execution, position)
        self._queue_mirror.note_queued(task_id, execution.id)
        self.history.publish(changes)
        self.wake_soon()
        return result

    @staticmethod
    def _queued_read(execution: Execution, position: int | None) -> RunRead:
        """What a start answers when it was queued (and what a cancelled queued start answers): there is no run row yet, so the answer is
        built from the execution (``id`` is the execution's id, no stages)."""
        return RunRead(
            id=execution.id,
            task_id=execution.task_id,
            root_pipeline_id=execution.pipeline_id,
            root_pipeline_name=execution.pipeline_name,
            pipeline_id=execution.pipeline_id,
            pipeline_name=execution.pipeline_name,
            resume_stage_id=execution.started_stage_id,
            resume_action_id=execution.started_action_id,
            status=RunStatus(execution.status),
            started_by=StartedBy(execution.started_by),
            note=execution.note,
            stage_id=execution.started_stage_id,
            stage_name=execution.started_stage_name,
            action_id=execution.started_action_id,
            action_name=execution.started_action_name,
            stages=[],
            execution_id=execution.id,
            execution_number=execution.number,
            queue_position=position,
            updated_at=execution.finished_at or execution.queued_at or utcnow(),
        )

    def _standing(self) -> run_queue.Standing:
        """What the notes of the entries say about the quota: the quota, what is held and the weights."""
        return self._admission.standing()

    async def _renumber(self, session: AsyncSession) -> list[ExecutionRead]:
        """Write the places (and what each waits for) into the notes after the queue changed; the executions that moved, for the events."""
        ids = await run_queue.renumber(session, self._standing())
        if not ids:
            return []
        rows = (
            await session.execute(
                select(Execution)
                .where(Execution.id.in_(ids[: run_queue.EVENT_LIMIT]))
                .execution_options(populate_existing=True)
            )
        ).scalars()
        return [ExecutionRead.of(row) for row in rows]

    def wake_soon(self) -> None:
        """Ask for :meth:`wake` without waiting for it (the end of an execution, a changed limit, a new entry); without a running loop nothing
        happens."""
        self._waker.wake_soon()

    async def _wake_quietly(self) -> None:
        """A wake-up nobody waits for: a failure is logged (the check every 30 seconds tries again), it never ends as a lost task exception."""
        try:
            await self.wake()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("The execution queue could not be woken")

    async def wake(self) -> int:
        """Start what waits as far as places are free, oldest first; returns how many began. Safe to call at any time and from many places at
        once: one wake-up works at a time, and the check of the room and the registration of the start happen without an await between them,
        so no place is given twice."""
        return await self._waker.wake()

    async def _publish_places(self) -> None:
        """Make the notes of the queued executions say their places (a card deleted from the queue, or a missed change, moved them)."""
        async with self._session() as session:
            changes = Changes()
            changes.updated.extend(await self._renumber(session))
            await session.commit()
        self.history.publish(changes)

    async def _start_entry(self, entry: run_queue.Entry) -> WakeOutcome:
        """Begin one queued start: ``started``, ``gone`` (cancelled meanwhile, or failed and ended with its reason), ``kept`` (it stays queued:
        the emergency stop came on, or the database did not answer)."""
        request = entry.request
        try:
            await self._start(
                entry.task_id,
                pipeline_id=request["pipeline_id"],
                stage_id=request["stage_id"],
                action_id=request["action_id"],
                started_by=StartedBy(request["started_by"]),
                retarget=bool(request["retarget"]),
                resume=request["resume"],
                queued_execution_id=entry.execution_id,
            )
        except _QueueEntryGoneError:
            self._queue_mirror.drop_queued(entry.task_id)
            return WakeOutcome.GONE
        except _QuotaFullError as full:
            await self._note_blocked(entry, full.kind)
            return WakeOutcome.BLOCKED
        except ArtifactError as error:
            if error.code == stop_switch.CODE:
                return WakeOutcome.KEPT
            return await self._end_unstarted(entry, error.message)
        except Exception:
            logger.exception("The queued start of artifact %s failed", entry.task_id)
            return await self._end_unstarted(entry, "Internal error", crash=True)
        return WakeOutcome.STARTED

    async def _note_blocked(self, entry: run_queue.Entry, kind: str) -> None:
        """The head of the queue finds no room in the quota: its note says for which weight (written once, the places follow)."""
        try:
            async with self._session() as session:
                changes = Changes()
                if entry.kind != kind:
                    await run_queue.set_request(session, entry.execution_id, kind=kind)
                changes.updated.extend(await self._renumber(session))
                await session.commit()
            self.history.publish(changes)
        except Exception:
            logger.exception(
                "The note of the queued start of artifact %s was not written", entry.task_id
            )

    async def _wake_waiting(self, entry: run_queue.Entry) -> WakeOutcome:
        """Let the run that waits at the head of the queue go on if the quota has room for its next action: ``started``, ``blocked`` (no room, or no
        place for a job: nobody behind it goes on), ``gone`` (it was ended meanwhile) or ``kept`` (it stays, the database did not answer)."""
        kind, task_id = entry.kind, entry.task_id
        action_id = str(entry.request.get("action_id") or "")
        weight = self._quota_gate.weight_for(kind)
        taken = False
        if self._quota_on() and kind is not None and weight > 0:
            # the run that waits is the one that goes on, so it is behind nobody
            if not self._quota_gate.try_reserve(task_id, action_id, kind, behind_waiting=False):
                # the weights may have changed since: the entry says the kind, not the weight
                return WakeOutcome.BLOCKED
            taken = True
        try:
            if entry.parked:
                await self._unpark(entry)
            else:
                await self._resume(entry)
        except _QueueEntryGoneError:
            if taken:
                self._quota_gate.release(task_id)
            await self._end_lost(entry)
            return WakeOutcome.GONE
        except ArtifactError:  # the emergency stop came on meanwhile: it stays and the stop ends it
            if taken:
                self._quota_gate.release(task_id)
            return WakeOutcome.KEPT
        except Exception:
            logger.exception("The run of artifact %s could not go on after its wait", task_id)
            if taken and not self._resumed(entry):
                self._quota_gate.release(task_id)
            return WakeOutcome.KEPT
        except BaseException:
            # cancelled (the wake-ups are closed): a run that did not go on holds nothing; one whose resume had committed has its job and keeps
            # its place
            if taken and not self._resumed(entry):
                self._quota_gate.release(task_id)
            raise
        return WakeOutcome.STARTED

    def _resumed(self, entry: run_queue.Entry) -> bool:
        """Whether the run of a waiting entry has its job again: a resume that failed or was cancelled after its commit registered the job, and a
        parked job that was let go."""
        if entry.parked:
            released = self._slots.parked_future(entry.execution_id)
            return released is not None and released.done()
        return self._slots.has_job(entry.task_id)

    async def _end_lost(self, entry: run_queue.Entry) -> None:
        """A waiting entry that cannot go on although nobody cancelled it (its run row or its job is gone): its row is removed and the execution
        ends as failed, so the queue behind it moves. A run that was cancelled meanwhile is already ended: nothing is done."""
        self._queue_mirror.drop_waiting(entry.task_id)
        try:
            async with self._session() as session:
                await run_queue.take(session, entry.execution_id)
                state = await session.scalar(
                    select(Execution.status).where(Execution.id == entry.execution_id)
                )
                await session.commit()
            if state == RunStatus.WAITING:
                await self._fail(
                    entry.task_id, "The run was lost while it waited", None, end_cause=END_LOST
                )
                await self._apply_end(
                    entry.task_id, entry.execution_id
                )  # like any failed run: its job is gone, so it is applied here
        except Exception:
            logger.exception("The waiting run of artifact %s could not be ended", entry.task_id)

    async def _resume(self, entry: run_queue.Entry) -> None:
        """Start the job of a run that waited, from where it stopped (ADR-128): the same execution row and the same run row; its snapshot and its
        context are in them already, so nothing of the pipeline or of the card is read again. The state goes back to ``running`` in one
        transaction with the removal of the entry."""
        task_id, execution_id, request = entry.task_id, entry.execution_id, entry.request
        async with self._session() as session:
            if not await run_queue.take(session, execution_id):
                raise _QueueEntryGoneError  # cancelled while this was on its way
            execution = await session.get(Execution, execution_id)
            run = await self._run_of(session, task_id)
            if (
                execution is None
                or execution.status != RunStatus.WAITING
                or run is None
                or run.execution_id != execution_id
                or run.status != RunStatus.RUNNING
            ):
                raise _QueueEntryGoneError
            execution.status = RunStatus.RUNNING
            execution.note = None
            changes = Changes()
            changes.updated.extend(await self._renumber(session))
            changes.updated.append(
                ExecutionRead.of(
                    execution, current=await self._published_now(session, execution.pipeline_id)
                )
            )
            if await self._stop_gate.blocks(session):
                raise ArtifactError(409, stop_switch.MESSAGE, stop_switch.CODE)
            await session.commit()
            # the run goes on with a job (also after a restart emptied the open executions): its end takes the entry asked for it
            self._ends.open(execution_id)
            try:
                result = await self.read(session, run)
            except BaseException:
                # The run is ``running`` since the commit, so it gets its job also when the caller is cancelled (the shutdown) or the answer
                # cannot be read, as a start that has committed does (:meth:`_begin_job`). Nothing is awaited from here to the registration.
                try:
                    self.history.publish(changes)
                finally:
                    self._queue_mirror.drop_waiting(task_id)
                    self._slots.register_job(
                        task_id,
                        asyncio.create_task(
                            self._execute(
                                task_id,
                                execution_id,
                                elapsed=float(request.get("elapsed") or 0.0),
                                steps=int(request.get("steps") or 0),
                                seq=int(request.get("seq") or 0),
                            )
                        ),
                    )
                raise
        self._queue_mirror.drop_waiting(task_id)
        try:
            self._bus.publish("run.updated", result.model_dump(mode="json"))
            self.history.publish(changes)
        finally:  # the run is ``running`` since the commit: it has its job whatever the news of it does
            self._slots.register_job(
                task_id,
                asyncio.create_task(
                    self._execute(
                        task_id,
                        execution_id,
                        elapsed=float(request.get("elapsed") or 0.0),
                        steps=int(request.get("steps") or 0),
                        seq=int(request.get("seq") or 0),
                    )
                ),
            )

    async def _unpark(self, entry: run_queue.Entry) -> None:
        """Let go a run that waited inside a called pipeline: its job is still there, waiting for this."""
        execution_id = entry.execution_id
        parked = self._slots.parked_future(execution_id)
        async with self._session() as session:
            if not await run_queue.take(session, execution_id):
                raise _QueueEntryGoneError
            execution = await session.get(Execution, execution_id)
            if execution is None or execution.status != RunStatus.WAITING or parked is None:
                raise _QueueEntryGoneError
            execution.status = RunStatus.RUNNING
            execution.note = None
            changes = Changes()
            changes.updated.extend(await self._renumber(session))
            changes.updated.append(ExecutionRead.of(execution))
            await session.commit()
            # the release is committed: the job goes on, whatever the news of it does (no await between the commit and this)
            if not parked.done():
                parked.set_result(None)
        self._queue_mirror.drop_waiting(entry.task_id)
        self.history.publish(changes)
        await self._publish(entry.task_id)

    async def _end_unstarted(
        self, entry: run_queue.Entry, note: str, crash: bool = False
    ) -> WakeOutcome:
        """A queued start that cannot begin (the pipeline was deleted, the card lacks what it needs, ...) ends as ``failed`` with the reason."""
        try:
            async with self._session() as session:
                execution = await session.get(Execution, entry.execution_id)
                await run_queue.take(session, entry.execution_id)
                changes = Changes()
                if execution is not None and execution.status == RunStatus.QUEUED:
                    execution.status = RunStatus.FAILED
                    execution.note = note
                    execution.finished_at = utcnow()
                    if crash:
                        execution.end_cause = END_CRASH
                    changes.updated.append(ExecutionRead.of(execution))
                changes.updated.extend(await self._renumber(session))
                await session.commit()
        except Exception:
            logger.exception("The queued start of artifact %s could not be ended", entry.task_id)
            return WakeOutcome.KEPT
        self._queue_mirror.drop_queued(entry.task_id)
        self.history.publish(changes)
        return WakeOutcome.GONE

    async def cancel_queued(
        self, task_id: str, note: str = run_queue.CANCELLED_NOTE
    ) -> RunRead | None:
        """Cancel the queued start of a card: its execution ends as ``stopped`` with ``note``, it never ran. ``None`` when the card does not wait;
        409 when its processing is just beginning."""
        async with self._session() as session:
            entry = await session.scalar(
                select(ExecutionQueue)
                .join(Execution, Execution.id == ExecutionQueue.execution_id)
                .where(
                    ExecutionQueue.task_id == task_id, Execution.status == RunStatus.QUEUED
                )  # a run that waits in the middle of its pipeline is stopped like a running one
            )
            if entry is None:
                return None
            execution = await session.get(Execution, entry.execution_id)
            if not await run_queue.take(session, entry.execution_id):
                raise ArtifactError(409, "The artifact is just being started")
            changes = Changes()
            result = None
            if execution is not None:
                execution.status = RunStatus.STOPPED
                execution.note = note
                execution.finished_at = utcnow()
                changes.updated.append(ExecutionRead.of(execution))
                result = self._queued_read(execution, None)
            changes.updated.extend(await self._renumber(session))
            await session.commit()
        self._queue_mirror.drop_queued(task_id)
        self.history.publish(changes)
        return result

    async def _cancel_all_queued(self, note: str) -> int:
        """Cancel every queued start (the emergency stop); returns how many."""
        async with self._session() as session:
            ids = await run_queue.take_all(session)
            changes = Changes()
            for i in range(0, len(ids), 500):
                chunk = ids[i : i + 500]
                await session.execute(
                    update(Execution)
                    .where(Execution.id.in_(chunk), Execution.status == RunStatus.QUEUED)
                    .values(status=RunStatus.STOPPED, note=note, finished_at=utcnow())
                )
            if ids:
                rows = (
                    await session.execute(
                        select(Execution)
                        .where(Execution.id.in_(ids[: run_queue.EVENT_LIMIT]))
                        .execution_options(populate_existing=True)
                    )
                ).scalars()
                changes.updated.extend(ExecutionRead.of(row) for row in rows)
            await session.commit()
        self._queue_mirror.drop_all_queued()
        self.history.publish(changes)
        return len(ids)

    def forget_queued(self, task_id: str) -> None:
        """The card was deleted: its queue entry went with it (the foreign key); forget it in memory and let the places behind it move up."""
        if self._queue_mirror.drop_queued(task_id):
            self.wake_soon()

    async def watch_queue(self, interval: float = run_queue.CHECK_SECONDS) -> None:
        """Wake the queue now (the start of the application: entries that waited through a restart begin) and then every ``interval`` seconds,
        in case a wake-up was missed. Runs until it is cancelled; a failed pass is logged and the loop goes on."""
        while True:
            try:
                await self.wake()
            except Exception:
                logger.exception("The execution queue could not be checked")
            await asyncio.sleep(interval)

    def check_can_start(self, task_id: str) -> None:
        """Raise what would refuse a start of this artifact right now (the emergency stop, a run that is on its way or running or a start that
        waits in the queue); reads memory only and starts nothing. :meth:`start`
        makes the same checks, and marks the card in the same step, so a caller that must not store anything before a start would be refused (the answer to a question, ADR-103)
        can ask here beforehand. A real start that meets a limit is queued, not refused, and a dry run is never held back by a limit (ADR-129),
        so the limits are not asked here."""
        self._admission.check_can_start(task_id)

    def _must_wait(self) -> bool:
        """Whether a new real start has to queue: no place is free, or others wait already (the queue is read in its order, and a run that
        waits mid-pipeline goes before every new start; a start that is being written into the queue does not count yet)."""
        return self._admission.must_wait()

    # ── the weighted quota (ADR-128) ──────────────────────────────────

    def _quota_on(self) -> bool:
        return self._quota_gate.on()

    def set_quota(self, values: Mapping[str, Any]) -> None:
        """Remember the quota and the weights of the personal settings (``execution_quota``, ``quota_weight_*``); the queue is looked at again at
        once, a changed quota or weight may let what waits go on."""
        self._quota_gate.configure(values)
        self.wake_soon()

    async def refresh_quota(self) -> None:
        """Read the quota and the weights from the personal settings (at startup) and remember them. It does not wake the queue: the first
        wake-up of the application is the first pass of :meth:`watch_queue`, after the views of the guards are made."""
        async with self._session() as session:
            self._quota_gate.configure(await personal_settings.load(session, identity.OPERATOR))

    def _admit_start(
        self,
        task_id: str,
        snapshot: Mapping[str, Any],
        entry: Mapping[str, Any],
        first_action: str | None,
        queued: bool,
    ) -> None:
        """The place for the first action of a start, taken before the run is made real (ADR-128): a start whose first action has no agent, or
        a quota that is off, takes none. When it does not fit the start is queued (a new start) or stays queued (the head of the queue)."""
        kind = self._admission.first_place(task_id, snapshot, entry, first_action)
        if kind is None:
            return
        raise _QuotaFullError(kind) if queued else _NeedsQueueError(kind)

    def set_parallel_limit(self, limit: int | None) -> None:
        """Remember the user's limit of executions at the same time (``None``: none); a start that is on its way is not touched."""
        self._slots.set_parallel_limit(limit)
        self.wake_soon()  # a higher limit (or none) may let queued starts begin (ADR-129)

    async def refresh_parallel_limit(self) -> int | None:
        """Read the user's limit from the personal settings (at startup) and remember it."""
        async with self._session() as session:
            value = (await personal_settings.load(session, identity.OPERATOR))[
                "max_parallel_executions"
            ]
        self._slots.set_parallel_limit(value if isinstance(value, int) else None)
        return self._slots.parallel_limit

    async def _start(
        self,
        task_id: str,
        *,
        pipeline_id: str,
        stage_id: str | None,
        action_id: str | None,
        started_by: StartedBy,
        dry_run: bool = False,
        inputs: Mapping[str, Any] | None = None,
        version: str | None = None,
        definition_id: str | None = None,
        retarget: bool = True,
        resume: Mapping[str, Any] | None = None,
        queued_execution_id: str | None = None,
    ) -> RunRead:
        """Begin the processing (see :meth:`_start_run`). The place in the weighted quota that the first action took (ADR-128) is given back when
        the start does not end in a job. Everything is handed on by name, so that a value for the wrong parameter is an error of the types."""
        try:
            return await self._start_run(
                task_id,
                pipeline_id=pipeline_id,
                stage_id=stage_id,
                action_id=action_id,
                started_by=started_by,
                dry_run=dry_run,
                inputs=inputs,
                version=version,
                definition_id=definition_id,
                retarget=retarget,
                resume=resume,
                queued_execution_id=queued_execution_id,
            )
        except BaseException:
            if not self._slots.has_job(task_id):
                self._quota_gate.release(task_id)
            raise

    async def _start_run(
        self,
        task_id: str,
        *,
        pipeline_id: str,
        stage_id: str | None,
        action_id: str | None,
        started_by: StartedBy,
        dry_run: bool = False,
        inputs: Mapping[str, Any] | None = None,
        version: str | None = None,
        definition_id: str | None = None,
        retarget: bool = True,
        resume: Mapping[str, Any] | None = None,
        queued_execution_id: str | None = None,
    ) -> RunRead:
        """Begin the processing: freeze the pipeline and the card, claim the run row, open the execution, register the job.

        ``queued_execution_id`` (ADR-129): the execution that waited in the queue; it takes its place in the same transaction (the entry is
        removed, the row becomes ``running`` with the pipeline and the card of NOW), instead of a new execution being opened.

        A real run whose first action has an agent takes its place in the weighted quota before anything is written (ADR-128): when there is no
        room a new start is queued (:class:`_NeedsQueueError`), the head of the queue stays (:class:`_QuotaFullError`).
        """
        execution_id = (
            ""  # set when the transaction is committed: the run row says ``running`` from then on
        )
        changes = Changes()
        result: RunRead | None = None
        try:
            async with self._session() as session:
                task = await session.get(Task, task_id)
                if task is None:
                    raise ArtifactError(404, "Artifact not found")
                if queued_execution_id is not None:
                    if not await run_queue.take(session, queued_execution_id):
                        raise _QueueEntryGoneError  # cancelled or deleted while this start was on its way
                    if task.archived_at is not None:
                        raise ArtifactError(
                            409, "The card was archived while it was queued", "archived"
                        )
                run = await self._run_of(session, task_id)
                if run is not None and run.status == RunStatus.RUNNING:
                    raise ArtifactError(409, "The artifact is already being processed")
                try:
                    plan = await plan_start(
                        session,
                        pipeline_id=pipeline_id,
                        stage_id=stage_id,
                        action_id=action_id,
                        definition_id=definition_id,
                        inputs=inputs,
                        draft=version == "draft",
                    )  # one action by itself runs its own nodes up to its Output (ADR-089)
                    pipeline_id, snapshot = plan.pipeline_id, plan.snapshot
                    stage_id, action_id = plan.stage_id, plan.action_id
                    snapshot["limits"] = (await load_limits(session))[
                        0
                    ].to_data()  # frozen for this run
                    snapshot["storage"] = (await load_policy(session)).limits().to_data()
                    snapshot[decimal_separator.SNAPSHOT_KEY] = decimal_separator.of_value(
                        (await personal_settings.load(session, identity.OPERATOR))[
                            "decimal_separator"
                        ]
                    )  # frozen for this run (card #454)
                    chain = pipeline_chain(snapshot["nodes"], snapshot["edges"])
                    _index, entry, first_action = pick_start(chain, stage_id, action_id)
                    at_trigger = starts_at_trigger(
                        snapshot["nodes"], snapshot["edges"], stage_id, action_id
                    )  # a branch node after the Trigger decides where the run begins (ADR-168)
                except (TargetError, NestingError) as error:
                    raise ArtifactError(
                        422, str(error), None if resume is None else resume_block.PLACE_GONE_CODE
                    ) from error
                if (
                    resume is not None
                ):  # the answer to a yes/no question: the published pipeline must still have the node that asked (ADR-105)
                    try:
                        resume_block.check(snapshot, resume["block"])
                    except resume_block.ResumeError as error:
                        raise ArtifactError(409, str(error), "resume_gone") from error
                    if resume["block"].get("node_id") is not None:
                        snapshot["resume"] = {
                            "kind": resume["block"].get("kind"),
                            "node_id": resume["block"]["node_id"],
                            "action_id": resume["block"]["action_id"],
                            "definition_id": resume["block"]["definition_id"],
                            "port": resume["block"].get("port"),
                            # ``None``: the answer to *Ask the user* is a text and a wake has none, there is no decision (ADR-150, ADR-182)
                            "approved": resume_block.decision_of(resume),
                            "text": str(resume.get("text") or ""),
                            **(
                                {"wake": dict(resume.get("wake") or {})}
                                if resume["block"].get("answer") == resume_block.WAKE
                                else {}
                            ),
                            # an agent asked through its board tools (ADR-111): its node runs again, it is not answered in its place
                            "rerun": bool(resume["block"].get("rerun")),
                        }
                start_inputs: dict[str, Any] | None = None
                if inputs is not None:
                    start_inputs = self._entry_inputs(snapshot, inputs, action_id)

                observed = False
                if not dry_run:  # a start that is not a manual dry run is observed when the pipeline's published version says so (ADR-088)
                    graph = await session.get(Graph, pipeline_id)
                    if graph is not None:
                        observed = await observe_state.admit(session, graph)
                dry_run = (
                    dry_run or observed
                )  # an observed run is a dry run nobody asked for by hand
                if observed:
                    snapshot["observed"] = True
                if (
                    not dry_run and not at_trigger
                ):  # a dry run is never held back and takes no place (ADR-128)
                    self._admit_start(
                        task_id, snapshot, entry, first_action, queued_execution_id is not None
                    )

                card = await card_of(session, task)
                try:
                    check_card(card)  # a card too large for a run is refused here, not cut
                except ContextError as error:
                    raise ArtifactError(422, str(error)) from error
                needed = needed_fields.needed_fields(snapshot)
                if not dry_run and (found := needed_fields.check(needed, card)):
                    # a run that would fail at its first node for a missing repository is not started (ADR-116, addendum 3); a dry run clones nothing
                    raise ArtifactError(
                        422,
                        "\n".join(message for _name, message in found),
                        needed_fields.CODE,
                        {"fields": [name for name, _message in found]},
                    )
                if needed:  # a record of what the start saw; the check above is the gate, a node reads the card as it is when the node starts
                    snapshot["needed_fields"] = needed_fields.values_of(needed, card)
                start_context = (
                    RunContext({"card": dict(card), "inputs": start_inputs})
                    if start_inputs and action_id is None
                    else RunContext.initial(card)
                )
                if (
                    resume is not None
                ):  # what the carried results and the answer make of the context of the new run
                    try:
                        if resume["block"].get("kind") == resume_block.AFTER:
                            resume_block.seed_after(
                                start_context, resume["block"]
                            )  # a guard's handover (ADR-110): no node is answered
                        else:
                            resume_block.seed(
                                start_context,
                                resume["block"],
                                approved=resume_block.decision_of(resume),
                                text=str(resume.get("text") or ""),
                                now=datetime.now(UTC).isoformat(),
                                wake=dict(resume.get("wake") or {})
                                if resume["block"].get("answer") == resume_block.WAKE
                                else None,
                            )
                    except ContextError as error:
                        raise ArtifactError(422, str(error)) from error

                run, previous = await self._claim(session, task_id, run, pipeline_id, started_by)
                if not dry_run:  # a real start continues the card that waits for its children, or ends that waiting (ADR-182)
                    await self._settle_waiting(session, task_id, resume, changes)
                if run.dry_run:
                    previous = {}  # the stage states of a dry run say nothing about what the artifact has passed
                # the artifact keeps what it was started with, so the next start offers the same; a dry run leaves it as it is
                at_action = first_action if entry["kind"] == NodeKind.STAGE else None
                at_entry: str | None = entry["id"]
                if (
                    at_trigger
                ):  # no stage yet: the run row says where the run is once it is in a stage
                    at_entry = at_action = None
                if not dry_run and retarget:
                    task.pipeline_id, task.stage_id, task.action_id = (
                        pipeline_id,
                        at_entry,
                        at_action,
                    )
                root_version = await version_for_run(session, pipeline_id, draft=version == "draft")
                run.dry_run = dry_run
                run.observed = observed
                run.pipeline_id = pipeline_id
                run.created_at = datetime.now(UTC)  # the row is reused: this is when this run began
                run.status = RunStatus.RUNNING
                run.started_by = started_by
                run.stage_id = at_entry
                run.action_id = at_action
                run.note = None
                run.snapshot = json.dumps(snapshot)
                await session.flush()
                if queued_execution_id is None:
                    execution = await self.history.open(
                        session,
                        task,
                        pipeline_id=pipeline_id,
                        snapshot=snapshot,
                        stage_id=at_entry,
                        action_id=at_action,
                        started_by=started_by,
                        context=start_context,
                        dry_run=dry_run,
                        observed=observed,
                        pipeline_version=root_version,
                    )
                else:
                    queued_row = await session.get(Execution, queued_execution_id)
                    if queued_row is None or queued_row.status != RunStatus.QUEUED:
                        raise _QueueEntryGoneError
                    execution = queued_row
                    await self.history.begin(
                        session,
                        execution,
                        pipeline_id=pipeline_id,
                        snapshot=snapshot,
                        stage_id=at_entry,
                        action_id=at_action,
                        context=start_context,
                        dry_run=dry_run,
                        observed=observed,
                        pipeline_version=root_version,
                    )
                    for changed in await self._renumber(session):  # the places behind it move up
                        changes.updated.append(changed)
                run.execution_id = execution.id
                if (
                    resume is not None
                ):  # the files the variables of the block name end with the execution that made them: keep them again here
                    try:
                        for owner, carried in resume_block.carried_files(resume["block"]).items():
                            await run_files.keep(
                                session, execution.id, owner, 0, carried, self._limits.files
                            )
                    except run_files.FileStoreError as error:
                        raise ArtifactError(422, str(error)) from error
                changes.updated.append(
                    ExecutionRead.of(
                        execution, current=await self._published_now(session, pipeline_id)
                    )
                )
                ahead = Line(snapshot["nodes"], snapshot["edges"]).entries_ahead(
                    chain, None if at_trigger else entry["id"]
                )
                for i, stage in enumerate(chain):
                    if stage["id"] in ahead:
                        state = StageStatus.PENDING
                    elif previous.get(stage["id"]) == StageStatus.PASSED:
                        state = StageStatus.PASSED
                    else:
                        state = StageStatus.SKIPPED
                    session.add(
                        RunStage(
                            run_id=run.id,
                            stage_id=stage["id"],
                            name=stage["name"],
                            position=i,
                            status=state,
                        )
                    )
                await self.history.prune(session, task, changes)
                await self.history.apply_rules(session, changes)
                # The last word before the run is real: STOP (ADR-076) is read in this very transaction, so a start that is
                # on its way when the switch goes on either sees it here (nothing is written) or is a run that the switch
                # aborts, because ``set_stop`` waits for the starts on their way before it looks for runs.
                if await self._stop_gate.blocks(session):
                    raise ArtifactError(409, stop_switch.MESSAGE, stop_switch.CODE)
                await session.commit()
                execution_id = execution.id  # the start is complete from here: its job is made, whatever happens to the caller
                result = await self.read(session, run)
        except BaseException:
            # The start has committed, so it is complete: its job is made and registered also when the caller is cancelled (its time limit,
            # the stop of the assistant) or the answer cannot be read. A cancel here then acts like one a moment after the registration.
            if execution_id and not self._slots.has_job(task_id):
                self._begin_job(task_id, execution_id, changes, result)
            raise
        self._begin_job(task_id, execution_id, changes, result)
        return result

    @staticmethod
    async def _settle_waiting(
        session: AsyncSession, task_id: str, resume: Mapping[str, Any] | None, changes: Changes
    ) -> None:
        """What a real start does to a card that waits for its children (ADR-182), in the transaction of the claim. The start that continues it (the answer kind
        ``wake``) removes what it was parked with only if that is still there: ``409 wake_gone`` otherwise, another start came first. Any other start ends the
        waiting and says so in the history of the card; the wakes that were remembered stay."""
        if resume is not None and resume["block"].get("answer") == resume_block.WAKE:
            if not await card_waits.claim_continuation(
                session, task_id, str(resume["block"].get("execution_id") or "")
            ):
                raise ArtifactError(409, card_waits.GONE_MESSAGE, card_waits.GONE_CODE)
        elif await card_waits.release(session, task_id):
            changes.traces.append(
                await activity.record(
                    session,
                    task_id,
                    card_waits.ACTIVITY_KIND,
                    activity.SYSTEM,
                    {"outcome": card_waits.RELEASED},
                )
            )

    def _begin_job(
        self, task_id: str, execution_id: str, changes: Changes, result: RunRead | None
    ) -> None:
        """The end of a start that has committed, with no await: announce the run and the execution, then make and register the job (the job
        is registered even when an announcement fails). ``result`` is ``None`` when the caller was cancelled before the answer was read."""
        # the run has a job from here on: its end takes the entry asked for it
        self._ends.open(execution_id)
        try:
            if result is not None:
                self._bus.publish("run.updated", result.model_dump(mode="json"))
            self.history.publish(changes)
        finally:
            self._slots.register_job(
                task_id, asyncio.create_task(self._execute(task_id, execution_id))
            )
            self._queue_mirror.drop_queued(task_id)

    async def check_start(
        self,
        task_id: str | None,
        pipeline_id: str,
        stage_id: str | None = None,
        action_id: str | None = None,
        inputs: Mapping[str, Any] | None = None,
        version: str | None = None,
        definition_id: str | None = None,
        resume: Mapping[str, Any] | None = None,
    ) -> list[str]:
        """What would refuse a dry run started like this, in plain words (empty: nothing found). Reads only and starts nothing: the same
        build of the snapshot, the same choice of the start, the same check of the inputs as :meth:`start`, and for the draft the check
        before publishing (ADR-082) of every graph the run would use, so the editor can say it before the click (ADR-086)."""
        if version not in (None, "draft", "published"):
            return ["version is draft or published"]
        async with self._session() as session:
            task = await session.get(Task, task_id) if task_id else None
            if task is None and task_id:
                raise ArtifactError(404, "Artifact not found")
            try:
                plan = await plan_start(
                    session,
                    pipeline_id=pipeline_id,
                    stage_id=stage_id,
                    action_id=action_id,
                    definition_id=definition_id,
                    inputs=inputs,
                    draft=version == "draft",
                )
                pipeline_id, snapshot = plan.pipeline_id, plan.snapshot
                stage_id, action_id = plan.stage_id, plan.action_id
                chain = pipeline_chain(snapshot["nodes"], snapshot["edges"])
                pick_start(chain, stage_id, action_id)
            except (TargetError, NestingError) as error:
                return [str(error)]
            found: list[str] = []
            if (
                resume is not None
            ):  # the answer to a yes/no question needs the node that asked (ADR-105)
                try:
                    resume_block.check(snapshot, resume)
                except resume_block.ResumeError as error:
                    return [str(error)]
            if inputs is not None:
                try:
                    self._entry_inputs(snapshot, inputs, action_id)
                except ArtifactError as error:
                    found.append(error.message)
            if task is not None:  # without a card (ADR-089) there is nothing to be too large
                try:
                    check_card(await card_of(session, task))
                except ContextError as error:
                    found.append(str(error))
            if version == "draft":
                used = [pipeline_id, *snapshot["definitions"], *snapshot["pipelines"]]
                for graph_id in dict.fromkeys(used):
                    for finding in await preflight.check(session, graph_id):
                        # the values given for the entry action stand in for what its placement maps (they are checked above)
                        given = finding.code == "input_not_given" and finding.node_id == action_id
                        if finding.level == "error" and not (given and inputs is not None):
                            found.append(f"{finding.node_name}: {finding.message}")
            return found

    async def card_needs(
        self, task_id: str | None, pipeline_id: str, version: str | None = None
    ) -> list[dict[str, Any]]:
        """The card fields the pipeline needs, with what this card has for each (``engine/needed_fields.py``): the answer of the card dialog's
        rail, built from the same snapshot a start would freeze. ``task_id`` ``None``: a card that is not made yet, which has what the fields
        default to (the dialog that creates one asks so). Reads only."""
        async with self._session() as session:
            task = None if task_id is None else await session.get(Task, task_id)
            if task_id is not None and task is None:
                raise ArtifactError(404, "Artifact not found")
            try:
                snapshot = await build_snapshot(
                    session, await load_pipeline(session, pipeline_id), draft=version == "draft"
                )
            except (TargetError, NestingError) as error:
                raise ArtifactError(422, str(error)) from error
            card = await card_of(session, task) if task is not None else await card_of_new(session)
            return needed_fields.report(needed_fields.needed_fields(snapshot), card)

    def _entry_inputs(
        self, snapshot: dict[str, Any], inputs: Mapping[str, Any], action_id: str | None
    ) -> dict[str, Any]:
        """The values a dry run was given for the inputs of its entry, checked like a mapping (ADR-086, ADR-083): of the action it starts at
        when one is named (kept in the snapshot, used by that action once), else of the pipeline's own Trigger (returned, they become the
        inputs of the context). 422 when the entry declares no inputs, a name is unknown, a required input is missing or a value does not fit."""
        try:
            if action_id is not None:
                node = next((n for n in snapshot["nodes"] if n["id"] == action_id), None)
                definition = snapshot["definitions"].get((node or {}).get("definition_id") or "")
                if definition is None:
                    raise ContextError("that action has no definition to give inputs to")
                declared = _declared(definition, NodeKind.TRIGGER, "inputs")
                if not declared:
                    raise ContextError(f"{definition['name']} declares no inputs")
                bound = bind_given(
                    definition["name"], declared, inputs, self._limits.inputs_max_bytes
                )
                snapshot["entry_inputs"] = {"action_id": action_id, "values": bound}
                return bound
            declared = _declared(snapshot, NodeKind.TRIGGER, "inputs")
            if not declared:
                raise ContextError(f"{snapshot['name']} declares no inputs")
            return bind_given(snapshot["name"], declared, inputs, self._limits.inputs_max_bytes)
        except ContextError as error:
            raise ArtifactError(422, str(error)) from error

    async def _claim(
        self,
        session: AsyncSession,
        task_id: str,
        run: PipelineRun | None,
        pipeline_id: str,
        started_by: StartedBy,
    ) -> tuple[PipelineRun, dict[str, str]]:
        """Take the artifact's run row for a new start, and drop its stages.

        The database decides who starts first (a second server process included): the first run is
        inserted unless one exists, a restart changes a run that is not running. Returns the row and
        the status its stages had if it was a run of the same pipeline. The steps of the earlier
        executions stay: they belong to those executions.
        """
        existing = run is not None
        now = datetime.now(UTC)
        if run is None:
            claimed = await session.execute(
                insert(PipelineRun)
                .values(
                    id=str(uuid.uuid4()),
                    task_id=task_id,
                    pipeline_id=pipeline_id,
                    status=RunStatus.RUNNING,
                    started_by=started_by,
                    snapshot="{}",
                    created_at=now,
                    updated_at=now,
                )
                .on_conflict_do_nothing(index_elements=["task_id"])
            )
            run = await self._run_of(session, task_id)
        else:
            claimed = await session.execute(
                update(PipelineRun)
                .where(PipelineRun.id == run.id, PipelineRun.status != RunStatus.RUNNING)
                .values(status=RunStatus.RUNNING)
            )
        if cast(CursorResult[Any], claimed).rowcount != 1 or run is None:
            raise ArtifactError(409, "The artifact is already being processed")
        previous: dict[str, str] = {}
        if existing:
            if run.pipeline_id == pipeline_id:
                rows = await session.execute(select(RunStage).where(RunStage.run_id == run.id))
                previous = {r.stage_id: r.status for r in rows.scalars()}
            await session.execute(delete(RunStage).where(RunStage.run_id == run.id))
        return run, previous

    async def stop(self, task_id: str, note: str = STOPPED_NOTE) -> RunRead:
        """Stop a running artifact; it stays at its stage and action and can be started again.

        ``note`` is what the run and its execution say about the end (the emergency stop gives its own). What the run asked to be done to its
        card at its end (ADR-111) is done after the run is closed.
        """
        # the checks and the mark are one step of the owner, with no await before it: until the stop is over, a wake-up does not begin
        # the card and a start is refused
        refusal = self._slots.begin_stop(task_id)
        if refusal is not None:
            raise ArtifactError(409, _STOP_REFUSED[refusal])
        wakes_itself = False  # the stop took a waiting entry and wakes the queue itself
        owed: str | None = None  # the end action of a job the stop took after its run had ended
        try:
            if not self._slots.has_job(task_id):
                cancelled = await self.cancel_queued(
                    task_id
                )  # a start that waits in the queue (ADR-129)
                if cancelled is not None:
                    return cancelled
            job = self._slots.take_job(task_id)
            if job is not None:
                job.cancel()
                await asyncio.gather(job, return_exceptions=True)
            for attempt in range(1, _STOP_WRITE_TRIES + 1):
                try:
                    async with self._session() as session:
                        run = await self._run_of(session, task_id)
                        if run is None or run.status != RunStatus.RUNNING:
                            if job is not None and run is not None:
                                owed = run.execution_id  # who took the job owes its end action
                            raise ArtifactError(409, "The artifact is not being processed")
                        waiting = False
                        if (
                            run.execution_id is not None
                        ):  # a run that waits for the weighted quota (ADR-128): its entry in the queue goes
                            state = await session.scalar(
                                select(Execution.status).where(Execution.id == run.execution_id)
                            )
                            waiting = state == RunStatus.WAITING
                            if waiting:
                                await run_queue.take(session, run.execution_id)
                        run.status = RunStatus.STOPPED
                        run.note = (
                            run_queue.CANCELLED_WAITING_NOTE
                            if waiting and note == STOPPED_NOTE
                            else note
                        )
                        execution_id = run.execution_id
                        await self._pause_running_stages(session, run.id)
                        changes = await self._close_execution(session, run)
                        if waiting:
                            changes.updated.extend(
                                await self._renumber(session)
                            )  # the places behind it move up
                        await session.commit()
                        wakes_itself = waiting
                except OperationalError as error:
                    # a write that found the database locked after its own wait is tried again (the session rolled back, the run row is read afresh);
                    # any other error, and the last try, go on as they are
                    if attempt == _STOP_WRITE_TRIES or "database is locked" not in str(error):
                        logger.error(
                            "The run of artifact %s could not be stopped: the closing write failed (%s); the run stays as it is and a second stop closes it",
                            task_id,
                            error,
                        )
                        raise
                    logger.warning(
                        "The stop of artifact %s found the database locked (try %d of %d)",
                        task_id,
                        attempt,
                        _STOP_WRITE_TRIES,
                    )
                    await asyncio.sleep(_STOP_WRITE_PAUSE_SECONDS)
                else:
                    break
            assert run is not None  # the loop ends by the commit of the stop of this run
            result = await self._read_stopped(run)
        finally:
            if owed is not None:
                # the job was cancelled in its last steps, before it gave its place back, and this stop ends in a refusal: who took the job
                # gives the place back (before the mark ends: no start of the card can take a place in between) and wakes the queue for it,
                # as the job would have
                self._quota_gate.release(task_id)
                self.wake_soon()
            if self._slots.end_stop(task_id) and not wakes_itself:
                self.wake_soon()  # a wake-up stopped at the card being stopped: what it held back may begin now
            if owed is not None:
                await self._apply_end(task_id, owed)
        self._queue_mirror.drop_waiting(task_id)
        self._quota_gate.release(task_id)
        if waiting:
            self.wake_soon()  # what was behind it may go on now
        self._bus.publish("run.updated", result.model_dump(mode="json"))
        self.history.publish(changes)
        if execution_id is not None:
            await self._apply_end(task_id, execution_id)
        return result

    async def _read_stopped(self, run: PipelineRun) -> RunRead:
        """The run a stop has committed, as the API returns it. A database that is locked is waited out here: the stop is written and is never
        repeated (a second try would find the run stopped and refuse)."""
        for attempt in range(1, _STOP_WRITE_TRIES + 1):
            try:
                async with self._session() as session:
                    return await self.read(session, run)
            except OperationalError as error:
                if attempt == _STOP_WRITE_TRIES or "database is locked" not in str(error):
                    raise
                logger.warning(
                    "The answer of the stop of artifact %s found the database locked (try %d of %d)",
                    run.task_id,
                    attempt,
                    _STOP_WRITE_TRIES,
                )
                await asyncio.sleep(_STOP_WRITE_PAUSE_SECONDS)
        raise AssertionError("unreachable: the last try returns or raises")

    # ── what a run does to its own card at its end (ADR-111) ────────────

    def defer_to_end(
        self, task_id: str, execution_id: str, action: EndAction | str, actor: Any = None
    ) -> bool:
        """Remember that the run ``execution_id`` asked (as ``actor``) to archive or delete its own card when it ends; a delete wins over an
        archive. ``True``: the run is open and its end applies the action. ``False``: the run has ended, so the caller applies it at once
        (:meth:`apply_end`)."""
        return self._ends.defer(task_id, execution_id, action, actor)

    def deferred(self, task_id: str) -> EndAction | None:
        """The end action the run that works on the card asked for at its end, else ``None``."""
        return self._ends.deferred(task_id)

    async def apply_end(self, task_id: str, execution_id: str) -> None:
        """Do the end action of the run ``execution_id`` now, if its entry is still there. For the caller whose :meth:`defer_to_end` answered
        that the run had ended: whoever takes the entry applies it, so it is done once."""
        await self._apply_end(task_id, execution_id)

    async def _apply_end(self, task_id: str, execution_id: str) -> None:
        """Do the end action of the run ``execution_id`` (if it asked for one); a failure is logged, the run is over either way. The execution is
        closed in the same step that takes its entry, with no await between."""
        found = self._ends.take(task_id, execution_id)
        self._ends.close(execution_id)
        if found is not None and self.on_run_end is not None:
            action, actor = found
            try:
                await self.on_run_end(task_id, action, actor)
            except Exception as error:
                logger.exception("The end action %s of artifact %s failed", action, task_id)
                await self._note_failed_end(task_id, execution_id, action, error)
        if self.on_run_over is not None:
            try:
                await self.on_run_over(task_id, execution_id)
            except Exception:
                logger.exception(
                    "The wakes remembered for artifact %s could not be looked at", task_id
                )

    async def _note_failed_end(
        self, task_id: str, execution_id: str, action: EndAction, error: Exception
    ) -> None:
        """Leave an activity entry (kind ``end_action``) on the card that is still there: which action did not happen and why. Only the
        message of a refusal (``ArtifactError``) is shown, any other error says "internal error" (the details are in the log). The run's
        status is not touched and nothing is retried; if the entry cannot be written either, it stays with the log line."""
        reason = str(error) if isinstance(error, ArtifactError) else "internal error, see the log"
        try:
            async with self._session() as session:
                entry = await activity.record(
                    session,
                    task_id,
                    "end_action",
                    Author("system", "system"),
                    {"action": action, "outcome": "failed", "reason": reason[:300]},
                    execution_id=execution_id,
                )
                await session.commit()
            self._bus.publish("activity.created", entry.model_dump(mode="json"))
        except Exception:
            logger.exception(
                "The failed end action %s of artifact %s could not be noted", action, task_id
            )

    # ── the emergency stop (ADR-076) ─────────────────────────────────────

    async def stop_active(self) -> bool:
        """Whether the emergency stop is on (read from the database; this also refreshes what the process remembers)."""
        async with self._session() as session:
            await self._stop_gate.refresh(session)
        return self._stop_gate.active

    async def running_count(self) -> int:
        """How many executions run now."""
        async with self._session() as session:
            return int(
                await session.scalar(
                    select(func.count())
                    .select_from(PipelineRun)
                    .where(PipelineRun.status == RunStatus.RUNNING)
                )
                or 0
            )

    async def set_stop(self, active: bool, not_stopped: list[str] | None = None) -> int:
        """Switch the emergency stop on or off; on: cancel what waits in the queue and stop every run that has a job or is ``running``. Returns
        how many were aborted (the cancelled queue entries and the stopped runs). A run whose end is saved and whose job only finishes is
        over already: its card is free and nothing is stopped there (the shutdown, not this, waits for such a task).

        A stop that fails (a database that stays locked, any other error) is logged and does not end the loop: the other runs are stopped
        all the same, and the cards whose stop failed are appended to ``not_stopped`` when the caller gives a list. Such a run stays as it is
        (still ``running``); a second stop closes it.

        Order matters for the race with a start that is on its way: the state is written first, then the process
        remembers it, then the starts that have not finished are waited for (each of them either refuses itself or
        has registered its run), and only then the runs are looked for and stopped.
        """
        async with self._session() as session:
            await stop_switch.store(session, active, utcnow())
            await session.commit()
        self._stop_gate.remember(active)
        if not active:
            return 0
        deadline = time.monotonic() + _START_WAIT_SECONDS
        while self._slots.any_starting() and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        queued = await self._cancel_all_queued(
            stop_switch.NOTE
        )  # what waits does not start after the switch (ADR-129)
        async with self._session() as session:
            running = set(
                (
                    await session.execute(
                        select(PipelineRun.task_id).where(PipelineRun.status == RunStatus.RUNNING)
                    )
                ).scalars()
            )
        aborted = queued
        for task_id in sorted(running | self._slots.job_ids()):
            job = self._slots.jobs_snapshot().get(task_id)
            if job is not None and self._slots.end_is_saved(job):
                continue  # its end is saved (a paused run in its last steps): it is over, and cutting its last steps short would stop nothing
            try:
                await self.stop(task_id, note=stop_switch.NOTE)
                aborted += 1
            except ArtifactError:  # the card cannot be stopped now (it ended by itself, a start or another stop is on its way)
                continue
            except Exception:
                logger.exception(
                    "The emergency stop could not stop the run of artifact %s", task_id
                )
                if not_stopped is not None:
                    not_stopped.append(task_id)
        return aborted

    async def recover(self) -> None:
        """After a restart no run is running any more; the ones that were are stopped. Each owner restores its part, in this order:

        1. the code processes an earlier, hard-killed application left behind are ended (not an owner's state);
        2. ``QuotaGate``: its ledger is emptied, because nothing holds a place after a restart (what ran was interrupted, what waits is
           looked at again);
        3. the database is brought in line in one session: the runs that waited inside a called pipeline lose their entry (their job was
           parked in this process), the runs that ran are stopped as interrupted (a run that waits for the weighted quota is kept), the
           executions no run points to are closed, the files of ended executions are swept, and everything is committed;
        4. ``QueueMirror``: the copies of the queue are read from the database (``sync_queued``), so the entries that survived the restart
           are in them before the first request is served; ``RunSlots`` has nothing to restore, its registry is empty in a new process;
        5. what the system ended is published, and ``StopGate`` reads the switch again (STOP survives a restart until somebody switches it
           off).
        """
        killed = await asyncio.to_thread(code_registry.cleanup_leftovers)
        logger.info("Cleaned up %d leftover code process(es)", killed)
        self._quota_gate.clear()  # nothing holds a place after a restart: what ran was interrupted, what waits is looked at again
        async with self._session() as session:
            kept = await self._recover_waiting_entries(session)
            uncontrolled = await self._recover_runs(session, kept)
            # executions that no run points to any more (a crash in between) are closed the same way
            uncontrolled.extend(await self._recover_orphans(session))
            # the files of executions that ended without the application removing them (ADR-119): a crash in between, an older version
            swept = await run_files.sweep(session)
            if swept:
                logger.info("Removed %d file(s) left by executions that had ended", swept)
            await session.commit()
        await self._waker.sync_queued()  # the entries that survived the restart are in the copies before the first request is served
        if uncontrolled:
            # the system ended executions nobody stopped: an open page shows them at once (ADR-106)
            self._bus.publish("executions.uncontrolled", {"ids": uncontrolled})
        await (
            self.stop_active()
        )  # STOP survives the restart: the switch stays on until somebody switches it off

    async def _recover_waiting_entries(self, session: AsyncSession) -> set[str]:
        """A run that waited in the middle of its pipeline (ADR-128) survives: its snapshot, context and place are in the database and the first
        wake-up goes on with it; one that waited inside a called pipeline had its job parked in this process, which is gone, and its entry is
        removed. Returns the executions that are kept."""
        kept: set[str] = set()
        lost: list[str] = []
        for execution_id, request in (
            await session.execute(
                select(ExecutionQueue.execution_id, ExecutionQueue.request)
                .join(Execution, Execution.id == ExecutionQueue.execution_id)
                .where(Execution.status == RunStatus.WAITING)
            )
        ).all():
            if json.loads(request).get("parked"):
                lost.append(execution_id)
            else:
                kept.add(execution_id)
        if lost:
            await session.execute(
                delete(ExecutionQueue).where(ExecutionQueue.execution_id.in_(lost))
            )
        return kept

    async def _recover_runs(self, session: AsyncSession, kept: set[str]) -> list[str]:
        """Stop the runs that were running (but not the ones in ``kept``, which wait for the quota): interrupted by the restart. Returns the
        executions that ended this way."""
        runs = (
            (
                await session.execute(
                    select(PipelineRun).where(PipelineRun.status == RunStatus.RUNNING)
                )
            )
            .scalars()
            .all()
        )
        uncontrolled: list[str] = []
        for run in runs:
            if run.execution_id in kept:
                continue
            run.status = RunStatus.STOPPED
            run.note = INTERRUPTED_NOTE
            await self._pause_running_stages(session, run.id)
            if run.execution_id is not None:
                await session.execute(
                    update(Execution)
                    .where(Execution.id == run.execution_id)
                    .values(end_cause=END_RESTART)
                )
                uncontrolled.append(run.execution_id)
            await self._close_execution(session, run)
        return uncontrolled

    @staticmethod
    async def _recover_orphans(session: AsyncSession) -> list[str]:
        """Close the executions that are still running and that no run points to any more. Returns their ids."""
        orphans = (
            (
                await session.execute(
                    select(Execution.id).where(Execution.status == RunStatus.RUNNING)
                )
            )
            .scalars()
            .all()
        )
        await session.execute(
            update(Execution)
            .where(Execution.status == RunStatus.RUNNING)
            .values(
                status=RunStatus.STOPPED,
                note=INTERRUPTED_NOTE,
                finished_at=utcnow(),
                end_cause=END_LOST,
            )
        )
        return list(orphans)

    async def _close_execution(self, session: AsyncSession, run: PipelineRun) -> Changes:
        """Bring the run's execution in line with the run, then apply the retention policy."""
        changes = Changes()
        await self.history.close(session, run, changes)
        task = await session.get(Task, run.task_id)
        if task is not None:
            await self.history.prune(session, task, changes)
        await self.history.apply_rules(session, changes)
        return changes

    @staticmethod
    async def _pause_running_stages(session: AsyncSession, run_id: str) -> None:
        """A stage that was running when its run stopped waits for the next start."""
        await session.execute(
            update(RunStage)
            .where(RunStage.run_id == run_id, RunStage.status == StageStatus.RUNNING)
            .values(status=StageStatus.PENDING)
        )

    async def shutdown(self) -> None:
        """Close the waker (the wake-ups of the queue that are on their way are cancelled), cancel the jobs whose run has not saved its end, and
        wait for starts, jobs and the tasks that are finishing until none is left. A start that is on its way is waited for: the job it makes
        is cancelled too. A run whose end is saved (it ended by itself, or a guard paused it) is not cancelled: its last steps run on and its
        end action is applied. The wait has one deadline, ``_START_WAIT_SECONDS``; when it is reached one warning names how many tasks were
        not waited for, and this returns, so a task that does not end (it ignores the cancel, or hangs in its last steps) cannot hold up the
        application. Otherwise no job and no tail is left when this returns."""
        await self._waker.close()
        deadline = time.monotonic() + _START_WAIT_SECONDS
        cancelled: set[asyncio.Task[None]] = (
            set()
        )  # a task is cancelled once: a second cancel would break the steps it is doing
        while self._slots.anything_runs():
            jobs = self._slots.jobs_snapshot()
            for job in jobs.values():
                if job not in cancelled and not self._slots.end_is_saved(job):
                    cancelled.add(job)
                    job.cancel()
            waiting = {
                task for task in (*jobs.values(), *self._slots.tails_snapshot()) if not task.done()
            }
            if (
                waiting or not jobs
            ):  # the turn's tasks are not over (or only starts are on their way): look again soon
                if time.monotonic() >= deadline:
                    logger.warning(
                        "The shutdown did not wait for %d task(s) that were still running",
                        len(waiting) + self._slots.starting_count(),
                    )
                    return
                if waiting:
                    await asyncio.wait(waiting, timeout=0.02, return_when=asyncio.FIRST_COMPLETED)
                else:
                    await asyncio.sleep(0.02)
                continue
            await asyncio.gather(*jobs.values(), return_exceptions=True)
            for task_id, job in jobs.items():
                self._slots.forget_job(task_id, job)

    # ── executing ─────────────────────────────────────────────────────

    async def _save(
        self,
        task_id: str,
        *,
        status: RunStatus | None = None,
        stage_id: Any = _UNSET,
        action_id: Any = _UNSET,
        note: str | None = None,
        stage_state: tuple[str, StageStatus] | None = None,
        skipped: Collection[str] = (),
        end_cause: str | None = None,
    ) -> None:
        async with self._session() as session:
            run = await self._run_of(session, task_id)
            if run is None:
                return
            if end_cause is not None and run.execution_id is not None:
                await session.execute(
                    update(Execution)
                    .where(Execution.id == run.execution_id)
                    .values(end_cause=end_cause)
                )
            if status is not None:
                run.status = status
            if stage_id is not _UNSET:
                run.stage_id = stage_id
            if action_id is not _UNSET:
                run.action_id = action_id
            if note is not None:
                run.note = note
            if stage_state is not None:
                await session.execute(
                    update(RunStage)
                    .where(RunStage.run_id == run.id, RunStage.stage_id == stage_state[0])
                    .values(status=stage_state[1])
                )
            if skipped:  # the stages a branch node left behind: the rows that are still waiting are not going to run
                await session.execute(
                    update(RunStage)
                    .where(
                        RunStage.run_id == run.id,
                        RunStage.stage_id.in_(skipped),
                        RunStage.status == StageStatus.PENDING,
                    )
                    .values(status=StageStatus.SKIPPED)
                )
            changes = await self._close_execution(session, run) if status is not None else None
            await session.commit()
            if status is not None:
                self._slots.mark_end_saved(
                    task_id
                )  # no await since the commit: the shutdown does not cancel a run that has ended
        if status in (RunStatus.DONE, RunStatus.FAILED):
            self._release(
                task_id
            )  # the run is over in the database: the artifact may start again now
        await self._publish(task_id)
        if changes is not None:
            self.history.publish(changes)

    def _release(self, task_id: str) -> None:
        """Forget the job of a run that is over, if the caller is that job.

        Without this the artifact stayed refused ("already being processed") for the few
        milliseconds that publishing the final events takes, although its status already says
        done or failed. A stopped run is removed by :meth:`stop`, not here.
        """
        self._slots.release_own(task_id)

    # ── guards (ADR-060) ──────────────────────────────────────────────

    def _monitor(self, walk: _Walk) -> Monitor:
        """The guard monitor of an execution: the frozen guards, the engine's effects, the run's variables."""

        async def enabled(guard_id: str) -> bool:
            async with self._session() as session:
                return bool(
                    await session.scalar(
                        select(GuardAttachment.enabled).where(GuardAttachment.id == guard_id)
                    )
                )

        async def board() -> dict[str, int]:
            """The artifacts in each lane (``lane.<id>`` facts; an empty lane has 0): looked up only when a guard's condition names one."""
            async with self._session() as session:
                rows = await session.execute(
                    select(Lane.key, func.count(Task.id))
                    .select_from(Lane)
                    .outerjoin(Task, (Task.status == Lane.key) & Task.technical.is_(False))
                    .group_by(Lane.key)
                )
                return {f"lane.{lane}": count for lane, count in rows}

        async def lane_titles() -> dict[str, str]:
            async with self._session() as session:
                return dict((await session.execute(select(Lane.key, Lane.title))).all())

        telemetry = self._telemetry
        return Monitor(
            list(walk.snapshot.get("guards", [])),
            _GuardHooks(self, walk),
            self.guard_settings,
            variables=lambda: walk.context.vars,
            enabled=enabled,
            agent=(lambda: telemetry.facts(walk.execution_id)) if telemetry else dict,
            board=board,
            lane_titles=lane_titles,
        )

    @staticmethod
    async def _guarded(verdict_of: Awaitable[Verdict]) -> None:
        """Wait for the guards of an event in the flow and do what they decided."""
        verdict = await verdict_of
        if verdict.kind == "pause":
            raise _RunPausedError(verdict.note)
        if verdict.kind == "abort":
            raise _RunFailedError(verdict.note)

    async def _pause(self, task_id: str, note: str) -> None:
        """A guard paused the run: it is stopped with the reason and stays where it is, to be started again."""
        async with self._session() as session:
            run = await self._run_of(session, task_id)
            if run is None:
                return
            run.status = RunStatus.STOPPED
            run.note = note
            await self._pause_running_stages(session, run.id)
            changes = await self._close_execution(session, run)
            await session.commit()
            self._slots.mark_end_saved(
                task_id
            )  # no await since the commit: the job keeps its place until its last steps, but is not cancelled
        await self._publish(task_id)
        self.history.publish(changes)

    async def heartbeat(self, execution_id: str, note: str | None) -> dict[str, Any]:
        """An agent or tool says the execution still makes progress: its stall clock starts again (ADR-060)."""
        held = self.monitors.get(execution_id)
        if held is None:
            async with self._session() as session:
                found = await session.scalar(
                    select(Execution.status).where(Execution.id == execution_id)
                )
            if found is None:
                raise ArtifactError(404, "Execution not found")
            if found != RunStatus.RUNNING:
                raise ArtifactError(409, "The execution is not running")
            # it has just started and its guards are not watching yet: nothing to restart
            return {"execution_id": execution_id, "at": utcnow(), "count": 0}
        _, monitor = held
        last = (monitor.heartbeat or {}).get("at")
        spacing = self.guard_settings.heartbeat_spacing_seconds
        if last and (utcnow() - datetime.fromisoformat(last)).total_seconds() < spacing:
            raise ArtifactError(429, f"At most one heartbeat per {spacing:g} s")
        monitor.progress(note, heartbeat=True)
        await self._store_guard_state(execution_id, monitor.dump)
        heartbeat = monitor.heartbeat or {}
        return {"execution_id": execution_id, "at": heartbeat["at"], "count": heartbeat["count"]}

    def _guard_state_lock(self, execution_id: str | None) -> asyncio.Lock:
        """The lock of the writes of ``executions.guard_state`` of one execution. Two writes that overlap would end in the order the database
        gets them, not in the order the states were taken; one at a time, each takes its state when it is its turn."""
        return self._guard_state_locks.setdefault(execution_id or "", asyncio.Lock())

    async def _store_guard_state(self, execution_id: str | None, state: Callable[[], str]) -> None:
        """Store the guard state of an execution; ``state`` is asked for it once the write is at its turn, so it is never older than a write
        that was stored before it."""
        if execution_id is None:
            return
        async with self._guard_state_lock(execution_id), self._session() as session:
            await session.execute(
                update(Execution).where(Execution.id == execution_id).values(guard_state=state())
            )
            await session.commit()

    def preview_guard(self, guard: dict[str, Any]) -> tuple[int, list[dict[str, Any]]]:
        """Which running scopes a guard would fire on now (its condition only): how many run, and the matches."""
        from openartifact.guards.schemas import GuardGroup
        from openartifact.rules import tree

        when = GuardGroup.model_validate(guard["when"])
        running, matches = 0, []
        for execution_id, (task_id, monitor) in list(self.monitors.items()):
            for scope in monitor.active():
                if scope.type != guard["scope_type"] or scope.id != guard.get("scope_id"):
                    continue
                running += 1
                facts = monitor.facts(scope)
                count = monitor.counts.get(f"{guard.get('id') or ''}|{scope.key}")
                facts["guard.runs"] = count.runs if count else 0
                if tree.evaluate(when, facts):
                    matches.append(
                        {
                            "task_id": task_id,
                            "execution_id": execution_id,
                            "scope_name": scope.name,
                            "facts": facts,
                        }
                    )
        return running, matches

    async def _execute(
        self,
        task_id: str,
        execution_id: str,
        *,
        elapsed: float = 0.0,
        steps: int = 0,
        seq: int = 0,
    ) -> None:
        """Walk the run from where its row says it is. ``elapsed``, ``steps`` and ``seq`` are what an earlier stretch of the same execution used,
        before a wait for the weighted quota (ADR-128): the time limit and the step limit count the stretches together, the wait is not in it,
        and the numbering of the recorded steps goes on."""
        walk: _Walk | None = None
        suspended = False

        def ending() -> None:
            if walk is not None:
                walk.ending = True

        try:
            async with self._session() as session:
                run = await self._run_of(session, task_id)
                if run is None:
                    return
                walk = _Walk(
                    task_id, execution_id, json.loads(run.snapshot), pipeline_id=run.pipeline_id
                )
                walk.job = asyncio.current_task()
                walk.limits = RunLimits.of_snapshot(walk.snapshot)
                # the sizes this execution froze are the ones in effect in its task and every task it starts (ADR-178); the task ends with the run
                size_limits.enter(walk.limits)
                walk.steps, walk.seq = steps, seq
                walk.elapsed_before, walk.began = elapsed, time.monotonic()
                walk.holding = self._quota_gate.has(
                    task_id
                )  # the place of the first action was taken before the job was made
                walk.storage = StorageLimits.of_snapshot(walk.snapshot)
                walk.decimal_separator = decimal_separator.of_snapshot(walk.snapshot)
                walk.dry_run = bool(run.dry_run)
                walk.observed = bool(run.observed)
                walk.entry_inputs = walk.snapshot.get("entry_inputs")
                walk.resume = walk.snapshot.get("resume")
                stage_id, action_id, run_pipeline = run.stage_id, run.action_id, run.pipeline_id
                walk.begin = (stage_id, action_id)
                walk.context = RunContext.loads(
                    await session.scalar(
                        select(Execution.context).where(Execution.id == execution_id)
                    )
                )
                await _restore_whole_outputs(session, execution_id, walk.context)
                walk.index = NodeIndex.of_snapshot(walk.snapshot)
            walk.monitor = self._monitor(walk)
            self.monitors[execution_id] = (task_id, walk.monitor)
            chain = pipeline_chain(walk.snapshot["nodes"], walk.snapshot["edges"])
            minutes = walk.limits.time_limit_minutes
            deadline = asyncio.timeout(
                max(0.0, minutes * SECONDS_PER_MINUTE - elapsed) if minutes else None
            )
            walk.deadline = deadline
            try:
                async with (
                    deadline
                ):  # when it expires, the running node is cancelled like a stopped run's
                    root = walk.snapshot
                    await self._guarded(walk.monitor.enter("pipeline", root["id"], root["name"]))
                    await self._walk(
                        walk, walk.snapshot, chain, stage_id, action_id, 0, run_pipeline
                    )  # no stage: the run begins at the Trigger
                    await self._guarded(walk.monitor.leave("pipeline", root["id"]))
            except TimeoutError:
                if not deadline.expired():
                    raise  # a timeout of something inside, not the run's: the handler below decides
                raise _RunFailedError(
                    f"The execution took longer than its time limit of {minutes} minutes "
                    "(Settings > Personal > Execution)"
                ) from None
            # it rests where it ended, even inside a called pipeline
            ending()
            await self._save(task_id, status=RunStatus.DONE)
        except asyncio.CancelledError:
            ending()
            interrupt = walk.interrupt if walk else None
            current = asyncio.current_task()
            if interrupt is None or current is None:
                raise
            current.uncancel()  # an interval guard stopped the running node: the run ends as it decided
            if interrupt.kind == "pause":
                await self._pause(task_id, interrupt.note)
            else:
                await self._fail(task_id, interrupt.note, walk)
        except (
            _ObservationEndedError
        ) as end:  # not a failure: what could be observed was observed (ADR-088)
            ending()
            await self._save(task_id, status=RunStatus.DONE, note=str(end))
        except _RunWaitingError as waiting:
            ending()
            await self._save(task_id, status=RunStatus.DONE, note=str(waiting))
        except _RunSuspendedError:
            ending()
            suspended = True  # it waits for the quota: its state is stored, the wake-up goes on with it (ADR-128)
        except _RunPausedError as paused:
            ending()
            await self._pause(task_id, str(paused))
        except _RunFailedError as failure:
            ending()
            if walk is not None and walk.monitor is not None:
                await walk.monitor.fail()
            await self._fail(task_id, str(failure), walk)
        except Exception:
            ending()
            logger.exception("Run of artifact %s failed", task_id)
            await self._fail(task_id, "Internal error", walk, end_cause=END_CRASH)
        finally:
            ending()
            if walk is not None and walk.monitor is not None:
                await walk.monitor.close()
            self.monitors.pop(execution_id, None)
            self._guard_state_locks.pop(execution_id, None)
            if (
                not suspended
            ):  # a run that waits goes on: its question, its files and its end action stay
                self._agent_questions.pop(
                    execution_id, None
                )  # a question of a node that did not end well is not asked
                self._asked_executions.discard(execution_id)
                await self._drop_files(
                    execution_id
                )  # the execution is over, however it ended (ADR-119)
            # a stopped run must not remove the bookkeeping of the run that replaced it
            if (
                walk is None or walk.holding
            ):  # what this run holds goes back (never what a run that replaced it holds)
                self._quota_gate.release(task_id)
            self._release(task_id)
            self.wake_soon()  # a place is free: what waits in the queue may begin (ADR-129, ADR-128)
            if not suspended and not self._slots.took_job(
                task_id, asyncio.current_task()
            ):  # a stop that took this job does it after it has closed the run
                if (
                    self._state.closing
                    and not (
                        walk is not None
                        and walk.job is not None
                        and self._slots.end_is_saved(walk.job)
                    )
                ):  # the shutdown began and this run never saved its end: it is interrupted, the card is left as it is
                    self._ends.forget(task_id, execution_id)
                    self._ends.close(execution_id)
                else:
                    await self._apply_end(task_id, execution_id)

    async def _drop_files(self, execution_id: str) -> None:
        """Remove the files of an execution that has ended. Closing the execution does it already (``ExecutionHistory.close``); this is the second
        hand for a run whose row is gone, and never fails the end of a run."""
        try:
            async with self._session() as session:
                await run_files.remove(session, execution_id)
                await session.commit()
        except Exception:
            logger.exception("The files of execution %s could not be removed", execution_id)

    async def _walk(
        self,
        walk: _Walk,
        graph: dict[str, Any],
        chain: list[dict[str, Any]],
        start: str | None,
        action_id: str | None,
        depth: int,
        pipeline_id: str | None,
    ) -> None:
        """Run a pipeline along its line from ``start`` (the id of a stage or a pipeline node; ``None``: from the Trigger) to the end of the line.

        A stage or a pipeline node runs and the line goes on by its end or its output; a branch node (an If or a Switch between the stages, ADR-168)
        decides by its port, and a port that is taken and not connected ends the run as failed. The line ends at a Complete or an open end. A pipeline
        node runs its pipeline the same way. A line without a branch node is a path and is walked as it always was: a connection back to a node that
        was run, or that lies before ``start``, ends it. With a branch node a loop is valid, as long as a decision lies on it; the step limit ends one
        that does not end.

        Only the entries of the outermost pipeline have a status of their own (``run_stages``); inside a called pipeline the run shows the stage and
        action that are current. A stage that runs twice has one row: it is ``running`` again each time it is entered.
        """
        top = depth == 0
        line = Line(graph["nodes"], graph["edges"])
        entries = {e["id"]: e for e in chain}
        if start is not None and start not in entries:
            raise _RunFailedError("The stage the run starts at is not part of the pipeline")
        rule = LoopRule(line, chain, start)
        node = line.by_id[start] if start is not None else line.first()
        while node is not None and line.on_line(node):
            if not rule.enter(node["id"]):
                break
            if is_branch(node):
                walk.step()
                walk.pipeline_id, walk.depth, walk.at_branch = pipeline_id, depth, top
                port, reason = await self._run_branch_node(walk, node)
                if decides(node):
                    rule.decide()
                target = line.after(node, port) if port is not None else None
                if port is not None and target is None and not open_end(port):
                    raise _RunFailedError(  # the run is at the node, not in the stage before it: its row stays as it is
                        _failed_message(node, reason)
                        if port == Ports.FAIL
                        else f'"{node["label"]}": the port "{port_text(node, port)}" has no connection'
                    )
                walk.at_branch = False
                if top:
                    await self._leave_behind(walk, line, node, port)
                if (
                    port is None
                ):  # a Switch with no rule that holds and the fallback None: the pipeline ends here as passed
                    if top:
                        await self._save(
                            walk.task_id,
                            note=f'"{node["label"]}": no rule held and the fallback is None, so the run ends here',
                        )
                    break
                node = target
                continue
            entry = entries[node["id"]]
            if top:
                walk.top_entry = entry["id"]
            running = (entry["id"], StageStatus.RUNNING) if top else None
            if entry["kind"] == NodeKind.PIPELINE:
                called = walk.snapshot["pipelines"].get(entry["pipeline_id"] or "")
                if called is None:
                    raise _RunFailedError(f'"{entry["name"]}" has no pipeline chosen')
                await self._save(
                    walk.task_id, stage_id=entry["id"], action_id=None, stage_state=running
                )
                await self._check_called_observation(entry["pipeline_id"])
                inner = pipeline_chain(called["nodes"], called["edges"])
                outer, walk.path = walk.path, f"{walk.path}/{entry['id']}"
                monitor = cast(Monitor, walk.monitor)
                await self._guarded(
                    monitor.enter("pipeline", called["id"], called["name"], walk.path)
                )
                await self._walk_called(walk, graph, entry, called, inner, depth)
                await self._guarded(monitor.leave("pipeline", called["id"], walk.path))
                walk.path = outer
                port = Ports.OUT
            else:
                first = action_id or entry["first_action_id"]
                action_id = None
                walk.stage_id, walk.pipeline_id, walk.depth = entry["id"], pipeline_id, depth
                walk.action_id, walk.action_state, walk.last_done = first, "open", None
                walk.action_graph = graph
                await self._save(
                    walk.task_id, stage_id=entry["id"], action_id=first, stage_state=running
                )
                monitor = cast(Monitor, walk.monitor)
                await self._guarded(monitor.enter("stage", entry["id"], entry["name"], walk.path))
                await self._run_actions(walk, graph, first, entry)
                await self._guarded(monitor.leave("stage", entry["id"], walk.path))
                port = Ports.END
            if top:
                await self._save(walk.task_id, stage_state=(entry["id"], StageStatus.PASSED))
            node = line.after(node, port)

    async def _leave_behind(
        self, walk: _Walk, line: Line, node: dict[str, Any], port: str | None
    ) -> None:
        """A branch node of the outermost pipeline decided: the rows of the stages that only the outputs not taken lead to become ``skipped``
        (``port`` ``None``: no output is taken). A row that is not ``pending`` is left as it is: a stage that ran before, in a loop, stays what it
        was."""
        taken = line.after(node, port) if port is not None else None
        kept = {n["id"] for n in line.reach([taken]) if not is_branch(n)}
        left = line.reach([line.after(node, p) for p in line.ports(node) if p != port])
        gone = {n["id"] for n in left if not is_branch(n)} - kept
        if gone:
            await self._save(walk.task_id, skipped=gone)

    async def _check_called_observation(self, pipeline_id: str | None) -> None:
        """A called pipeline whose observation has ended waits for the owner's decision like a start does (ADR-088): the call fails with that
        reason. Its own mode is not read otherwise: a called pipeline follows the run that calls it."""
        if not pipeline_id:
            return
        async with self._session() as session:
            graph = await session.get(Graph, pipeline_id)
            if graph is None:
                return
            setting = await observe_state.published_setting(session, graph)
            found = observe_state.status_of(graph, setting) if setting is not None else None
        if found is not None and found["ended"]:
            raise _RunFailedError(str(found["reason"]))

    async def _walk_called(
        self,
        walk: _Walk,
        graph: dict[str, Any],
        entry: dict[str, Any],
        called: dict[str, Any],
        inner: list[dict[str, Any]],
        depth: int,
    ) -> None:
        """Run a called pipeline (ADR-083): with a contract its inputs are the ones the pipeline node maps, its Complete's outputs are the
        result of the pipeline node; without one it is walked as it always was."""
        declared_in = _declared(called, NodeKind.TRIGGER, "inputs")
        declared_out = _declared(called, NodeKind.COMPLETE, "outputs")
        if not declared_in and not declared_out:
            await self._walk(walk, called, inner, None, None, depth + 1, entry["pipeline_id"])
            return
        node = next((n for n in graph["nodes"] if n["id"] == entry["id"]), entry)
        # the pipeline node's mapping reads ``${card.x}`` as it is when the pipeline is called
        await self._refresh_card(walk, walk.context)
        view = RunView(walk.context, walk.index, walk.task_id, walk.execution_id, walk.dry_run)
        try:
            bound = bind_inputs(
                node,
                called["name"],
                declared_in,
                # what the mapping reads whole is put back from the steps first, as for any node (card #645)
                await self._view_with_files(walk, view, node),
                self._limits.inputs_max_bytes,
            )
        except ContextError as error:
            if walk.observed and depends_on_skipped(str(error)):
                raise _not_observable(node["name"]) from error
            await self._place_result(walk, node, False, str(error), None)
            raise _RunFailedError(str(error)) from error
        earlier, walk.context.inputs = walk.context.inputs, bound
        try:
            await self._walk(walk, called, inner, None, None, depth + 1, entry["pipeline_id"])
            complete = {"kind": NodeKind.COMPLETE, "config": {"outputs": declared_out}}
            outputs = build_outputs(
                declared_out, await self._view_with_files(walk, view, complete)
            )  # where the pipeline ends, with its own inputs
        except ContextError as error:
            if walk.observed and depends_on_skipped(str(error)):
                raise _not_observable(node["name"]) from error
            await self._place_result(walk, node, False, str(error), None)
            raise _RunFailedError(str(error)) from error
        finally:
            walk.context.inputs = earlier
        passed, why = await self._place_result(walk, node, True, "", outputs)
        if not passed:
            raise _RunFailedError(why)

    async def _run_actions(
        self,
        walk: _Walk,
        graph: dict[str, Any],
        action: str | None,
        stage: dict[str, Any] | None = None,
    ) -> None:
        """Run the actions of a stage from ``action`` on, along *On Pass* / *On Error*, until the
        flow leaves the stage. A loop back to the stage's entry action enters the stage again (its guards
        count a round)."""
        nodes = {n["id"]: n for n in graph["nodes"]}
        monitor = cast(Monitor, walk.monitor)
        first = True
        while action is not None:
            walk.step()
            node = nodes[action]
            if node["kind"] != NodeKind.ACTION:  # an If or a Switch between the actions (ADR-168)
                port, reason = await self._run_branch_node(walk, node)
                if (
                    port is None
                ):  # a Switch with no rule that holds and the fallback None: the stage ends here as passed
                    return
                edge = edge_from(graph["edges"], action, port)
                if edge is None and open_end(port):
                    return  # the output of a Timer with no connection: the stage ends here as passed
                if edge is None:
                    raise _RunFailedError(
                        _failed_message(node, reason)
                        if port == Ports.FAIL
                        else f'"{node["label"]}": the port "{port_text(node, port)}" has no connection'
                    )
                target = nodes[edge["target_id"]]
                action = target["id"] if _in_stage(target) else None
                continue
            if stage is not None and not first and action == stage.get("first_action_id"):
                await self._guarded(monitor.enter("stage", stage["id"], stage["name"], walk.path))
            first = False
            await self._admit(
                walk, node, action
            )  # an action with an agent needs room in the weighted quota (ADR-128)
            walk.action_id, walk.action_state, walk.last_done = action, "open", None
            walk.action_graph = graph
            await self._save(walk.task_id, action_id=action)
            await self._guarded(monitor.enter("action", action, node["label"], walk.path))
            # the guards of the action's definition watch it wherever it is used: their counters are keyed by the
            # action node that runs it (the path), so two stages that use one definition count apart
            definition_id = node.get("definition_id")
            inside = f"{walk.path}>{action}"
            watched = bool(definition_id) and monitor.watches("definition", str(definition_id))
            if watched:
                await self._guarded(
                    monitor.enter("definition", str(definition_id), node["label"], inside)
                )
            began = datetime.now(UTC)
            try:
                (passed, reason), earlier = await tried(
                    partial(self._run_action, node, walk),
                    lambda r: None if r[0] else (r[1] or "The action failed"),
                    retry_of(node)
                    if node.get("definition_id")
                    else None,  # Retry on fail (ADR-073)
                )
            finally:
                if walk.holding:  # the place ends with the action, not with the execution (ADR-128)
                    walk.holding = False
                    walk.wake_pending = self._quota_gate.release(walk.task_id)
            if earlier and not passed:
                reason = (
                    f"{reason} (after {len(earlier) + 1} tries)"
                    if reason
                    else f"after {len(earlier) + 1} tries"
                )
            if passed:
                walk.action_state = "passed"  # a guard that fires from here on is asked about what follows (ADR-110)
            await self._guarded(
                monitor.ended(action, passed, str(definition_id) if watched else None)
            )
            if watched:
                await self._guarded(monitor.leave("definition", str(definition_id), inside))
            await self._guarded(monitor.leave("action", action, walk.path))
            port = Ports.PASS
            if not passed:
                if (
                    walk.entry_failed
                ):  # no node of the action ran: the step is the only trace of why
                    await self._record_failed_entry(walk, node, reason, began)
                port = self._action_failed(node, reason, walk)
            edge = edge_from(graph["edges"], action, port)
            if edge is None:
                raise _RunFailedError(
                    f'"{node["label"]}" has no On Pass connection'
                    if port == Ports.PASS
                    else _failed_message(node, reason)
                )
            target = nodes[edge["target_id"]]
            action = target["id"] if _in_stage(target) else None

    async def _run_branch_node(self, walk: _Walk, node: dict[str, Any]) -> tuple[str | None, str]:
        """Run an If or a Switch that sits between the actions of a stage (ADR-168): the port the run leaves by and, for a failed node, why. The
        executor of the kind decides (the same code an action's definition uses), a failure follows the setting *If the node fails* (``fail``:
        the port has no connection and the caller ends the run), the step is recorded without an action around it, and the caller counts it
        against the step limit. The port is ``None`` when the node ended the stage as passed (a Switch with no rule that holds and the fallback
        None). A node that needs what a skipped write would have made ends an observed run as done."""
        try:
            executor = EXECUTORS.get(kind_of(node["kind"]))
        except ValueError:  # a kind nobody registers: the step fails, nothing runs
            executor = Registered(_unknown_kind)
        if executor is None:
            raise _RunFailedError(f'"{node["label"]}" cannot run here')
        started = datetime.now(UTC)
        timer = time.monotonic()
        await self._refresh_card(walk, walk.context)
        view = await self._view_with_files(walk, _run_view(walk), node)
        runner = executor.run
        if view.dry_run and writes(str(node["kind"]), node.get("config")):
            runner = (
                dry_run.skipped
            )  # what writes is not run; the step says what it would have done (ADR-086)
        result = await runner(node, self._limits, view)
        result.duration_ms = int((time.monotonic() - timer) * 1000)  # the result contract (ADR-072)
        if walk.observed and result.outcome == "fail" and depends_on_skipped(result.reason):
            result = NodeResult(
                "pass",
                reason=f"Not observable from here: {result.reason}",
                data={"not_observable": True},
                attempts=result.attempts,
                duration_ms=result.duration_ms,
            )
            await self._record(walk, None, node, "pass", None, result, started)
            raise _not_observable(node["name"])
        port = result.port or (
            (Ports.PASS if result.outcome == "pass" else Ports.FAIL)
            if executor.by_outcome
            else Ports.OUT
        )
        ended_here = result.ends_action and result.outcome == "pass"
        if port == Ports.FAIL:
            result, port = _node_failed(node, result)
        walk.last_error_kind = result.error_kind
        await self._record(walk, None, node, result.outcome, port, result, started)
        return (None if ended_here else port), result.reason or ""

    # ── the weighted quota between two actions (ADR-128) ──────────────

    async def _admit(self, walk: _Walk, node: dict[str, Any], action: str) -> None:
        """The place for the action that is about to begin, taken once for every action of every walk (a loop and the way out of an error come
        through here again). An action without an agent, a dry run and a quota that is off take nothing and wait for nothing. Otherwise the
        place is taken at once when it fits and nobody waits already; if not, the run waits (first in first out, nobody goes before it). The place
        ends with the action (:meth:`_run_actions`)."""
        pending, walk.wake_pending = walk.wake_pending, False
        # the check and the reservation have no await between them: two runs on the last place cannot both get it
        place, kind = self._admission.place_for(
            walk.task_id,
            action,
            walk.snapshot,
            node,
            counted=not walk.dry_run and walk.execution_id is not None,
        )
        if place is admission.Place.NONE:
            if pending:
                self.wake_soon()
            return
        if place is admission.Place.TAKEN:
            walk.holding = True
            if pending:
                self.wake_soon()
            return
        await self._wait_for_room(walk, action, cast(str, kind))
        walk.holding = True

    async def _wait_for_room(self, walk: _Walk, action: str, kind: str) -> None:
        """The run waits for the place its next action needs: its state and place are stored, then the job ends (``_RunSuspendedError``) and the
        wake-up starts it again at this action. Inside a called pipeline the job cannot be started again at that place: it stays and waits for
        the wake-up to let it go, and its time limit stands still meanwhile."""
        task_id, execution_id = walk.task_id, str(walk.execution_id)
        top = walk.depth == 0 and not walk.path
        loop = asyncio.get_running_loop()
        parked: asyncio.Future[None] | None = None
        if not top:
            parked = loop.create_future()
        self._admission.enter_wait(
            task_id, execution_id, parked
        )  # at once: whoever comes after this goes after it
        try:
            await self._store_waiting(walk, action, kind, parked=not top)
        except BaseException:
            self._admission.leave_wait(task_id, execution_id)
            raise
        self.wake_soon()  # the place may have been freed while this was written
        if parked is None:
            raise _RunSuspendedError
        deadline, left = walk.deadline, None
        if deadline is not None and deadline.when() is not None:
            left = cast(float, deadline.when()) - loop.time()
            deadline.reschedule(None)
        try:
            await parked
        finally:
            self._admission.unpark(execution_id)
            if deadline is not None and left is not None:
                deadline.reschedule(loop.time() + max(left, 0.0))

    async def _store_waiting(self, walk: _Walk, action: str, kind: str, *, parked: bool) -> None:
        """Write what a waiting run needs to go on: the context, the action it waits at, the entry in the queue (with the kind it waits for, how long
        it ran and its steps) and the state ``waiting`` of its execution; the run row stays ``running``, so the card stays in processing."""
        async with self._session() as session:
            run = await self._run_of(session, walk.task_id)
            execution = await session.get(Execution, walk.execution_id)
            if run is None or execution is None:
                raise _RunFailedError("The run was lost while it was about to wait")
            execution.context = walk.context.dumps()
            execution.status = RunStatus.WAITING
            if not parked:
                run.action_id = action
                if (
                    walk.resume is None
                ):  # the answer to a question was used: a run that goes on after its wait does not use it again
                    walk.snapshot.pop("resume", None)
                    run.snapshot = json.dumps(walk.snapshot)
            request = {
                "kind": kind,
                "action_id": action,
                "stage_id": walk.stage_id,
                "elapsed": walk.elapsed(),
                "steps": max(
                    walk.steps - 1, 0
                ),  # the step of this action is counted again when it begins
                "seq": walk.seq,
                "parked": parked,
            }
            await run_queue.add(session, execution.id, walk.task_id, request)
            changes = Changes()
            changes.updated.extend(await self._renumber(session))
            await session.commit()
            result = await self.read(session, run)
        self._bus.publish("run.updated", result.model_dump(mode="json"))
        self.history.publish(changes)

    async def _fail(
        self, task_id: str, note: str, walk: _Walk | None, end_cause: str | None = None
    ) -> None:
        execution_id: str | None = None
        async with self._session() as session:
            run = await self._run_of(session, task_id)
            current = run.stage_id if run else None
            execution_id = run.execution_id if run else None
        top = (
            None
            if walk is not None and walk.at_branch
            else (walk.top_entry if walk else None) or current
        )
        if walk is not None and walk.holding:
            # the card is free for a new start once the failure is saved, and the ledger knows a place by card: what this run holds goes back
            # while its job still keeps the card, so that no later release can take the place of a run that follows it
            walk.holding = False
            self._quota_gate.release(task_id)
        await self._save(
            task_id,
            status=RunStatus.FAILED,
            note=note,
            stage_state=(top, StageStatus.FAILED) if top else None,
            end_cause=end_cause,
        )
        if end_cause is not None and execution_id is not None:
            self._bus.publish("executions.uncontrolled", {"ids": [execution_id]})

    async def _run_action(self, node: dict[str, Any], walk: _Walk) -> tuple[bool, str]:
        """Run an action's definition from its trigger: (passed, the reason of the last node).

        Every node on the way is recorded as a step of the run. A node that has an executor is run and
        leaves by the port of its outcome (or by the port it chose itself). An action that is not linked to a definition is an empty
        shell and passes at once (and has no steps).
        """
        walk.entry_failed = False
        if not node["definition_id"]:
            return True, ""
        definition = walk.snapshot["definitions"][node["definition_id"]]
        declared_in = _declared(definition, NodeKind.TRIGGER, "inputs")
        declared_out = _declared(definition, NodeKind.OUTPUT, "outputs")
        if (
            not declared_in and not declared_out
        ):  # no contract: the nodes read the run context as before
            return await self._run_definition(node["definition_id"], definition, walk, None)
        # the mapping of the inputs reads ``${card.x}`` as it is when the action begins
        await self._refresh_card(walk, walk.context)
        view = RunView(walk.context, walk.index, walk.task_id, walk.execution_id, walk.dry_run)
        try:
            given = walk.entry_inputs
            if given is not None and given["action_id"] == node["id"]:
                bound = dict(
                    given["values"]
                )  # a dry run's own values for the entry action, used once
                walk.entry_inputs = None
            else:
                bound = bind_inputs(
                    node,
                    definition["name"],
                    declared_in,
                    await self._view_with_files(walk, view, node),
                    self._limits.inputs_max_bytes,
                )
        except ContextError as error:
            if walk.observed and depends_on_skipped(str(error)):
                raise _not_observable(node["name"]) from error
            walk.last_error_kind = "invalid_input"
            walk.entry_failed = True
            await self._place_result(walk, node, False, str(error), None)
            return False, str(error)
        earlier, walk.context.inputs, walk.outputs = walk.context.inputs, bound, None
        try:
            passed, reason = await self._run_definition(
                node["definition_id"], definition, walk, None
            )
            outputs = walk.outputs if passed else None
        finally:
            walk.context.inputs, walk.outputs = earlier, None
        return await self._place_result(walk, node, passed, reason, outputs)

    async def _place_result(
        self,
        walk: _Walk,
        node: dict[str, Any],
        passed: bool,
        reason: str,
        outputs: dict[str, Any] | None,
    ) -> tuple[bool, str]:
        """Store the result of an action node that runs a definition with a contract (ADR-083): its outputs are the ``data``, read by the
        node's id (``${node:ID.data.name}``); the context is written at once, a later step may be far away. Returns whether the node passed
        and why not: it does not when a text left in a file would pass the limit of the files of the execution."""
        files: list[ResultFile] = []
        if passed and outputs and walk.execution_id is not None:
            # a text that does not fit the data the run keeps is a file of this node (ADR-142): the output says which
            outputs, files = spill(
                [
                    {"name": name, "type": "text" if isinstance(value, str) else "list"}
                    for name, value in outputs.items()
                    if isinstance(value, str | list)
                ],
                outputs,
                prefix=OUTPUT_PREFIX,
            )
        if files:
            try:
                async with self._session() as session:
                    await run_files.keep(
                        session,
                        walk.execution_id or "",
                        str(node["id"]),
                        walk.seq + 1,
                        files,
                        self._limits.files,
                    )
                    await session.commit()
            except run_files.FileStoreError as error:
                passed, reason, outputs, files = False, str(error), None, []
                walk.last_error_kind = "result_invalid"
            else:
                listed: list[dict[str, Any]] = [
                    {
                        "path": f.path,
                        "size": len(f.content.encode("utf-8")),
                        "sha256": hashlib.sha256(f.content.encode("utf-8")).hexdigest(),
                    }
                    for f in files
                ]
                outputs = {**(outputs or {})}
                outputs.setdefault("files", listed)  # an output called files stays what it is
        result = NodeResult(
            "pass" if passed else "fail",
            reason=None if passed else (reason or None),
            data=outputs,
            error_kind="" if passed else walk.last_error_kind,
        )
        walk.context.record(node, result, Ports.PASS if passed else Ports.FAIL)
        if walk.execution_id is not None:
            async with self._session() as session:
                await session.execute(
                    update(Execution)
                    .where(Execution.id == walk.execution_id)
                    .values(context=walk.context.dumps())
                )
                await session.commit()
        return passed, reason

    async def _record_failed_entry(
        self, walk: _Walk, node: dict[str, Any], reason: str, started: datetime
    ) -> None:
        """The step of an action whose inputs could not be bound (ADR-146): a failed step of the Trigger of its definition, the node that declares
        the inputs, with the reason and the error kind ``invalid_input``. The flow and the execution view then show a visit of the action that
        failed, the edge it leaves by and the reason at the node, like any other failure. The context already holds the failure (``_place_result``)."""
        definition = walk.snapshot["definitions"].get(node["definition_id"])
        trigger = next(
            (n for n in (definition or {}).get("nodes", []) if n["kind"] == NodeKind.TRIGGER), None
        )
        if trigger is not None:
            await self._record(
                walk, node["definition_id"], trigger, "fail", None, None, started, reason
            )

    def _action_failed(self, node: dict[str, Any], reason: str, walk: _Walk) -> str:
        """The connector a failed action leaves by, by its setting *If the action fails* (ADR-061): ``fail`` stops the
        run (a failure is raised), ``continue`` goes on through On Pass, ``error_output`` through On Error. The failure is kept
        in the run context as the action's data (``${(Action).data.error}``) except when the run stops."""
        mode = (node.get("config") or {}).get("on_failure") or FailureMode.FAIL
        if mode == FailureMode.FAIL:
            raise _RunFailedError(_failed_message(node, reason))
        port = Ports.PASS if mode == FailureMode.CONTINUE else Ports.ERROR
        error = {"message": reason or "The action failed", "mode": mode, "node": node["name"]}
        walk.context.record(
            node,
            NodeResult(
                "fail",
                reason=reason,
                data={"error": error},
                error_kind=walk.last_error_kind,
            ),
            port,
        )
        return port

    async def _run_definition(
        self,
        definition_id: str,
        definition: dict[str, Any],
        walk: _Walk,
        view: RunView | None,
    ) -> tuple[bool, str]:
        """Walk an action definition from its trigger to its output: (passed, the reason of the last node).

        With ``view`` it is a guard's own action (ADR-060): it reads and writes that view's context, its steps are not
        recorded and count against a limit of their own, not the run's.

        A loop of the definition (For Each, card #238) lives only as long as the definition runs: its frame and what it kept are in the context,
        and they are emptied where the walk ends, whatever way it ends. A definition starts with no loop (a context that was stored in the middle
        of one, by a run that was interrupted, brings no frame in). A guard's own action keeps the frames it was given: it may read the item the
        run was at when the guard fired, and what it does to its copy of the context is not kept."""
        if view is None:
            walk.context.end_loops()
        try:
            return await self._walk_definition(definition_id, definition, walk, view)
        finally:
            (view.context if view is not None else walk.context).end_loops()

    async def _walk_definition(
        self,
        definition_id: str,
        definition: dict[str, Any],
        walk: _Walk,
        view: RunView | None,
    ) -> tuple[bool, str]:
        """The walk of :meth:`_run_definition`."""
        record = view is None
        run_view = _run_view(walk, view, record=record)
        nodes = {n["id"]: n for n in definition["nodes"]}
        current = next(n for n in definition["nodes"] if n["kind"] == NodeKind.TRIGGER)
        now = datetime.now(UTC)
        port = Ports.OUT
        resume = walk.resume
        #: The node the walk starts at instead of following a connection: the agent that asked, run again after the answer (ADR-111).
        rerun_node: dict[str, Any] | None = None
        here = (
            record
            and resume is not None
            and walk.depth == 0
            and definition_id == resume["definition_id"]
            and walk.action_id == resume["action_id"]
        )
        if here and resume is not None and resume.get("rerun"):
            # an agent asked through its board tools (ADR-111): everything before it counts as run, and the agent runs again with the
            # fixed addendum to its prompt; it reads the answer itself (list_comments, list_open_questions)
            walk.resume = None
            rerun_node = {**nodes[resume["node_id"]], "resumed_question": True}
            await self._record(walk, definition_id, current, "pass", Ports.OUT, None, now)
        elif here and resume is not None and resume.get("kind") == resume_block.AFTER:
            # a guard's handover was approved (ADR-110): everything up to this completed node counts as run (its result is among the carried ones);
            # the walk goes on from the port it left by
            walk.resume = None  # used once: a loop back to this action runs it from its trigger
            current = nodes[resume["node_id"]]
            port = str(resume.get("port") or Ports.OUT)
            walk.last_done = {
                "definition_id": definition_id,
                "node_id": current["id"],
                "port": port,
            }
        elif here and resume is not None:
            # the answer to a yes/no question (ADR-105): everything up to the asking node counts as run; the walk goes on from its On Pass connection
            walk.resume = None  # used once: a loop back to this action runs it from its trigger
            current = nodes[resume["node_id"]]
            answer_output, answer_data = resume_block.answer_result(
                resume["approved"], resume["text"], resume.get("wake")
            )
            answered = NodeResult(
                "pass",
                output=answer_output,
                data={
                    **answer_data,
                    **({"answer_to_question": True} if resume.get("wake") is None else {}),
                    "restored": sorted(
                        str(entry.get("name"))
                        for entry in walk.context.nodes.values()
                        if entry.get("restored")
                    ),
                },
                attempts=1,
                duration_ms=0,
            )
            await self._record(walk, definition_id, current, "pass", Ports.PASS, answered, now)
            port = Ports.PASS
            walk.last_done = {
                "definition_id": definition_id,
                "node_id": current["id"],
                "port": port,
            }
        elif record:
            await self._record(walk, definition_id, current, "pass", Ports.OUT, None, now)
            walk.last_done = {
                "definition_id": definition_id,
                "node_id": current["id"],
                "port": port,
            }
        reason = ""
        #: A guard's own action: what the last node that said anything wrote (its output, else its reason), whole (card #432). The guard
        #: monitor cuts it and says so; ``reason`` stays the short tail it always was, and a failure is told with that.
        answer = ""
        own_steps = 0
        #: The error kind of the node of a guard's own action that failed last: the run's ``walk.last_error_kind`` is the job's, a guard's action
        #: runs next to it and does not write it.
        own_error_kind = ""
        #: The node that ran last ended the action there as passed (a Switch with the fallback *None*, ADR-167): a connection that is not there is then no dead end.
        ended_here = False
        while True:
            if record:
                walk.step()
            else:
                own_steps += 1
                if own_steps > walk.limits.max_steps:
                    raise RuntimeError(
                        f"the guard's action took more than {walk.limits.max_steps} steps"
                    )
            if rerun_node is not None:
                current, rerun_node = rerun_node, None
                edge = None
            else:
                edge = edge_from(definition["edges"], current["id"], port)
                if edge is None:
                    # a dead end: the action did not come to its output; unless the node ended it there on purpose
                    return ended_here, reason
                current = nodes[edge["target_id"]]
            ended_here = False
            started = datetime.now(UTC)
            # the card as it is when this node starts (ADR-064, addendum 2026-12-12): an Artifact node of this run, an agent's board tool or a
            # person may have changed it since the node before
            await self._refresh_card(walk, run_view.context, strict=record)
            node_view = run_view
            if current["kind"] in LOOP_KINDS and edge is not None:
                # a loop node has to know how the walk came to it: at its start, or back from the end of its branch (card #238)
                node_view = replace(
                    run_view,
                    arrival=Arrival(
                        target_port=str(edge["target_port"]),
                        source_port=port,
                        reason=reason,
                        connected=frozenset(
                            str(e["source_port"])
                            for e in definition["edges"]
                            if e["source_id"] == current["id"]
                        ),
                        error_kind=walk.last_error_kind if record else own_error_kind,
                    ),
                )
            if current["kind"] == NodeKind.OUTPUT and edge is not None:
                passed = edge["target_port"] == Ports.PASS
                says_why: str | None = (
                    None  # the step says why only when the outputs could not be worked out: a failure that came in is the failed node's
                )
                if record and passed:
                    try:  # what the action hands back (ADR-083): worked out where it ends, inside its own inputs
                        walk.outputs = build_outputs(
                            _declared(definition, NodeKind.OUTPUT, "outputs"),
                            await self._view_with_files(walk, run_view, current),
                        )
                    except ContextError as error:
                        if walk.observed and depends_on_skipped(str(error)):
                            raise _not_observable(current["name"]) from error
                        passed, reason = False, str(error)
                        says_why = reason
                        walk.last_error_kind = "invalid_input"
                outcome = "pass" if passed else "fail"
                if record:
                    await self._record(
                        walk,
                        definition_id,
                        current,
                        outcome,
                        None,
                        None,
                        started,
                        says_why,
                    )
                return bool(passed), (answer or reason) if passed and not record else reason
            try:
                executor = EXECUTORS.get(kind_of(current["kind"]))
            except ValueError:  # a kind nobody registers (its distribution was removed): the step fails, nothing runs
                executor = Registered(_unknown_kind)
            if executor is None:
                port = Ports.OUT
                if record:
                    await self._record(walk, definition_id, current, "pass", port, None, started)
                    walk.last_done = {
                        "definition_id": definition_id,
                        "node_id": current["id"],
                        "port": port,
                    }
                continue
            monitor = walk.monitor if record else None  # a guard's own action is not watched
            inside = f"{walk.path}>{walk.action_id}"
            node_watched = monitor is not None and monitor.watches("node", current["id"])
            if node_watched:
                assert monitor is not None
                await self._guarded(
                    monitor.enter(
                        "node", current["id"], current["name"], inside, definition["name"]
                    )
                )
            timer = time.monotonic()
            runner = executor.run
            mock_used = run_view.dry_run and executor.by_outcome and dry_run.has_mock(current)
            if mock_used:
                runner = dry_run.mocked  # the stored result stands in; nothing is run (ADR-087)
            elif run_view.dry_run and writes(str(current["kind"]), current.get("config")):
                runner = (
                    dry_run.skipped
                )  # what writes is not run; the step says what it would have done (ADR-086)
            node_view = (
                await self._view_with_files(walk, node_view, current) if record else node_view
            )
            result, earlier = await tried(
                partial(runner, current, self._limits, node_view),
                lambda r: (r.reason or "The node failed") if r.outcome == "fail" else None,
                retry_of(current)
                if executor.by_outcome and not mock_used
                else None,  # Retry on fail (ADR-073)
            )
            result.attempts = len(earlier) + 1
            if earlier:  # the failed tries before the last: what only the step shows
                result.detail = {**(result.detail or {}), "tries": earlier}
            result.duration_ms = int(
                (time.monotonic() - timer) * 1000
            )  # the result contract (ADR-072)
            if record:
                result = await self._keep_files(walk, current, result)
            if (
                record
                and result.outcome == "pass"
                and result.data
                and "approval_text" in result.data
            ):  # *Ask yes or no* (ADR-105), *Ask the user* (ADR-150): the engine writes the question with what the answer needs and ends the run after this step
                result = (
                    failed(IN_A_LOOP, kind="invalid_input")
                    if run_view.context.loop  # the answer starts a new run, in which the loop is not there (card #238)
                    else await self._ask_yes_or_no(walk, definition_id, current, result)
                )
            elif (
                result.outcome == "pass"
                and current["kind"] == NodeKind.WAIT_CHILDREN
                and result.data
                and wait_runner.MARK in result.data
            ):  # *Wait for children* (ADR-182): the engine parks the card and ends the run after this step, or lets it pass
                result = (
                    failed(WAIT_IN_A_LOOP, kind="invalid_input")
                    if run_view.context.loop  # the wake starts a new run, in which the loop is not there
                    else await self._wait_for_children(
                        walk, definition_id, current, result, record=record
                    )
                )
            elif (
                not record
                and result.outcome == "pass"
                and result.data
                and result.data.get("free_text")
            ):  # the action a guard runs is no step of the run: there is nothing to end, the question is a plain one (ADR-103)
                result = await self._ask_plainly(walk, current, result)
            asked = (
                self._agent_questions.pop(walk.execution_id, None)
                if record and current["kind"] == NodeKind.AGENT and walk.execution_id
                else None
            )
            if asked is not None and result.outcome == "pass" and run_view.context.loop:
                result = failed(
                    IN_A_LOOP, kind="invalid_input"
                )  # as above: it cannot be asked in a loop
            elif asked is not None and result.outcome == "pass":
                # the agent asked its one yes/no question (ADR-111): written now, the run ends after this step, the answer runs the agent again
                result = await self._agent_asked(walk, definition_id, current, result, asked)
            if (
                record
                and walk.observed
                and result.outcome == "fail"
                and depends_on_skipped(result.reason)
            ):  # it needed what a skipped write would have produced: an observed run ends here as done (ADR-088)
                result = NodeResult(
                    "pass",
                    reason=f"Not observable from here: {result.reason}",
                    data={"not_observable": True},
                    attempts=result.attempts,
                    duration_ms=result.duration_ms,
                )
                await self._record(walk, definition_id, current, "pass", None, result, started)
                raise _not_observable(current["name"])
            if result.outcome == "pass" and result.variables:
                try:
                    run_view.context.set_vars(result.variables)
                except ContextError as error:
                    result = replace(
                        result,
                        outcome="fail",
                        reason=f"Invalid vars: {error}",
                        error_kind="invalid_input",
                    )
            port = result.port or (
                (Ports.PASS if result.outcome == "pass" else Ports.FAIL)
                if executor.by_outcome
                else Ports.OUT
            )
            ended_here = result.ends_action and result.outcome == "pass"
            if port == Ports.FAIL:
                result, port = _node_failed(current, result)
            reason = result.reason or (result.output or "").strip()[-200:]
            if not record and result.outcome == "pass":
                answer = (result.output or "").strip() or (result.reason or "").strip() or answer
            if not record:
                own_error_kind = result.error_kind
            if record:
                walk.last_error_kind = result.error_kind
                await self._record(
                    walk, definition_id, current, result.outcome, port, result, started
                )
                if (
                    result.outcome == "pass"
                ):  # a handover of a guard goes on after the last node that completed (ADR-110)
                    walk.last_done = {
                        "definition_id": definition_id,
                        "node_id": current["id"],
                        "port": port,
                    }
            if node_watched:
                assert monitor is not None
                await self._guarded(
                    monitor.node_ended(current["id"], inside, result.outcome == "pass")
                )
                await self._guarded(monitor.leave("node", current["id"], inside))
            if (
                record and walk.waiting
            ):  # the question is the job's: a guard's action does not end the run with it
                raise _RunWaitingError(
                    walk.waiting_note
                    or f'Waiting for the answer to the question asked by "{current["name"]}"'
                )
            if run_view.context is not walk.context:
                run_view.context.record(current, result, port)

    async def _refresh_card(self, walk: _Walk, context: RunContext, *, strict: bool = True) -> None:
        """Put the card as it is NOW into ``context`` (``${card.x}``, ADR-064, addendum 2026-12-12): called before every node, action input, branch node and
        called pipeline's inputs, so a node sees the same card an Artifact node or an agent's board tool would read at that moment. One read of the card.

        Every value of the card is read as it is now, whatever the name of its field: nothing is kept from the start, not even the fields a pipeline
        needs (ADR-116 addendum 3: those are checked at the start only). The context is changed between nodes only, so a node sees one card from its
        start to its end. A dry run reads the card as well (it never writes one, so it sees what the store has, which a skipped write left as it was).

        A card that is gone (deleted), or cannot be read now, leaves the copy the context has: the run goes on. A card that has grown over the bound of a
        start (``check_card``) is not taken and not cut: the run fails with the same plain message (``strict``; a guard's own action keeps its copy)."""
        try:
            async with self._session() as session:
                task = await session.get(Task, walk.task_id)
                if task is None:
                    return
                card = await card_of(session, task)
        except Exception:  # an unreadable card does not fail the run: its last copy stays
            logger.warning(
                "The card of artifact %s could not be read again", walk.task_id, exc_info=True
            )
            return
        try:
            check_card(card)
        except ContextError as error:
            if strict:
                raise _RunFailedError(str(error)) from error
            return
        context.card = card

    async def _variable_files(self, walk: _Walk) -> dict[tuple[str, str], str]:
        """The files of this execution that the variables of the run name by a marker (a long value of an Edit Fields node, ADR-142 third pass), as
        ``(node id, path)`` -> text: what a question or a handover carries with the variables, because the files end with the execution. Nothing for a run
        that has no such variable or no execution. :class:`run_files.FileStoreError` for a file that is damaged."""
        wanted = walk.context.spilled_variable_files()
        if not wanted or walk.execution_id is None:
            return {}
        async with self._session() as session:
            return dict((await run_files.load(session, walk.execution_id, wanted)).contents)

    async def _view_with_files(
        self, walk: _Walk, view: RunView, node: Mapping[str, Any]
    ) -> RunView:
        """``view`` with the files the settings of ``node`` refer to (``${node:ID.file:PATH}``, ADR-119) loaded from the carrier; the view itself
        when the node refers to none or the walk has no execution. A file that is damaged ends the run with that reason.

        First the whole values its references read that the run let go of from memory are put back from the steps (card #632 WP5): a step keeps
        them whole up to the size of a value, so a reference never reads the capped text because the run had held other large values meanwhile."""
        config = node.get("config")
        if walk.execution_id is not None and (
            let_go := evicted_references(config, view.context, view.index)
        ):
            async with self._session() as session:
                await _restore_whole_outputs(
                    session,
                    walk.execution_id,
                    view.context,
                    let_go,
                    referenced_entries(config, view.context, view.index),
                )
        wanted = file_references(config) | spilled_references(config, view.context, view.index)
        # a Code node reads the whole context (``context.json``): the files its marked data stands for come along, within a bound (ADR-174 addendum 6)
        in_context = (
            view.context.spilled_files()
            if str(node["kind"]) in (NodeKind.CODE, NodeKind.SCRIPT)
            else set()
        ) - wanted
        if not (wanted or in_context) or walk.execution_id is None:
            return view
        try:
            async with self._session() as session:
                files = (
                    await run_files.load(session, walk.execution_id, wanted)
                    if wanted
                    else run_files.RunFiles()
                )
                if in_context:
                    extra = await run_files.load_within(
                        session, walk.execution_id, in_context, walk.limits.restore_bytes
                    )
                    files = run_files.RunFiles(
                        {**extra.contents, **files.contents}, {**extra.listing, **files.listing}
                    )
        except run_files.FileStoreError as error:
            raise _RunFailedError(str(error)) from error
        return replace(view, files=files, mark_files=str(node["kind"]) == NodeKind.AGENT)

    async def _keep_files(
        self, walk: _Walk, node: Mapping[str, Any], result: NodeResult
    ) -> NodeResult:
        """Take the files a passing node returned into the carrier of the execution (a node that ran before is replaced by its newest result),
        and say in the step when nothing in the action uses them (ADR-119). A result that would pass the execution's limit fails."""
        if walk.execution_id is None or result.outcome != "pass":
            return result
        if (
            node["kind"] == NodeKind.AGENT
        ):  # the prompts of the step, when a node of the pipeline reads them (ADR-139)
            if walk.file_paths is None:
                walk.file_paths = run_files.paths_read(run_files.graphs_of_snapshot(walk.snapshot))
            result = attach_prompt_files(
                result,
                prompt_files_wanted(node, walk.file_paths),
                walk.storage.step_chars(walk.limits),
            )
        handed_over = [
            (other, made) for other, made in result.recorded if made.files
        ]  # the texts a Hand Over Tool left in files belong to the tool node (ADR-142, second pass)
        if not result.files and not handed_over and str(node["kind"]) != NodeKind.SCRIPT:
            return result
        try:
            async with self._session() as session:
                if result.files or str(node["kind"]) == NodeKind.SCRIPT:
                    await run_files.keep(
                        session,
                        walk.execution_id,
                        str(node["id"]),
                        walk.seq + 1,
                        result.files,
                        self._limits.files,
                    )
                for other, made in handed_over:
                    await run_files.keep(
                        session,
                        walk.execution_id,
                        str(other["id"]),
                        walk.seq + 1,
                        made.files,
                        self._limits.files,
                    )
                await session.commit()
        except run_files.FileStoreError as error:
            return failed(str(error), kind="result_invalid", duration=result.duration)
        if result.files:
            if walk.file_users is None:
                walk.file_users = run_files.file_users(run_files.graphs_of_snapshot(walk.snapshot))
            if (
                not walk.file_users.get(str(node["id"]))
                and str(node["kind"])
                not in (
                    NodeKind.AGENT,
                    NodeKind.SET,
                    NodeKind.ARTIFACT,
                )
            ):  # the note of an agent, of an Edit Fields node and of an Artifact node names its file
                result.reason = run_files.unused_note(result.files)
        return result

    async def _ask_yes_or_no(
        self, walk: _Walk, definition_id: str, node: dict[str, Any], result: NodeResult
    ) -> NodeResult:
        """The question of an *Ask yes or no* or *Ask the user* node (ADR-105, ADR-150): written as a comment of the kind ``question`` that carries where it was
        asked and the earlier results that later nodes refer to (``engine/resume.py``). It is a node of the pipeline that was started, not of one it calls. The
        run ends right after the step (``walk.waiting``), as an ordinary finished run."""
        text = str((result.data or {})["approval_text"])
        free_text = bool((result.data or {}).get("free_text"))
        if walk.depth != 0 or walk.stage_id is None or walk.action_id is None:
            return failed(
                f"{'Ask the user' if free_text else 'Ask yes or no'} works in the pipeline that was started, not in a pipeline it calls",
                kind="invalid_input",
            )
        gateway = self._limits.comments
        if gateway is None:
            return failed("Comments are not available here", kind="unavailable")
        try:
            block = resume_block.build(
                walk.context,
                walk.snapshot,
                pipeline_id=str(walk.snapshot["id"]),
                stage_id=walk.stage_id,
                action_id=walk.action_id,
                definition_id=definition_id,
                node=node,
                answer=resume_block.TEXT if free_text else None,
                execution_id=walk.execution_id,
                files=await self._variable_files(walk),
            )
            made = await gateway.add(
                walk.task_id,
                text,
                Author("run", str(node["name"]), walk.execution_id),
                kind="question",
                resume=block,
            )
        except resume_block.ResumeError as error:
            return failed(str(error), kind="invalid_input")
        except run_files.FileStoreError as error:
            return failed(str(error), kind="result_invalid")
        except ArtifactError as error:
            return failed(error.message, kind=kind_for_application_status(error.status))
        walk.waiting = True
        return NodeResult(
            "pass",
            output=f"Question asked as {node['name']}: the run ends here until it is answered",
            data={"id": made.id, "waiting": True},
            attempts=result.attempts,
            duration_ms=result.duration_ms,
        )

    async def _wait_for_children(
        self,
        walk: _Walk,
        definition_id: str,
        node: dict[str, Any],
        result: NodeResult,
        *,
        record: bool,
    ) -> NodeResult:
        """The node *Wait for children* (ADR-182, ``engine/wait_runner.py``): it passes at once (every child is done, or a wake was remembered while the card was
        busy), or the card is parked: the resume block is stored with its execution (``engine/card_waits.py``) and the run ends right after the step, as an
        ordinary finished run. Refused where the run cannot end for it: in a called pipeline and in the action a guard runs."""
        mode = str((result.data or {})[wait_runner.MARK])
        if not record or walk.depth != 0 or walk.stage_id is None or walk.action_id is None:
            return failed(
                "Wait for children works in the pipeline that was started, not in a pipeline it calls or in the action of a guard",
                kind="invalid_input",
            )
        progress = self._limits.children_progress
        if progress is None:
            return failed("The children of a card are not available here", kind="unavailable")

        async def make_block() -> dict[str, Any]:
            return resume_block.build(
                walk.context,
                walk.snapshot,
                pipeline_id=str(walk.snapshot["id"]),
                stage_id=str(walk.stage_id),
                action_id=str(walk.action_id),
                definition_id=definition_id,
                node=node,
                answer=resume_block.WAKE,
                execution_id=walk.execution_id,
                files=await self._variable_files(walk),
            )

        try:
            reached = await wait_runner.reach(
                self._session, walk.task_id, str(walk.execution_id), mode, progress, make_block
            )
        except resume_block.ResumeError as error:
            return failed(str(error), kind="invalid_input")
        except run_files.FileStoreError as error:
            return failed(str(error), kind="result_invalid")
        arrival = reached.arrival
        if arrival.passes:
            output, data = arrival.output, arrival.data
        else:
            walk.waiting = True
            walk.waiting_note = wait_runner.waiting_note(
                str(node["name"]), reached.done, reached.total
            )
            output = walk.waiting_note
            data = {"waiting": True, "mode": mode, "done": reached.done, "total": reached.total}
        return NodeResult(
            "pass",
            output=output,
            data=data,
            attempts=result.attempts,
            duration_ms=result.duration_ms,
        )

    async def _ask_plainly(
        self, walk: _Walk, node: dict[str, Any], result: NodeResult
    ) -> NodeResult:
        """The question of an *Ask the user* node that is no step of the run (the action a guard runs): a plain comment of the kind ``question`` without a block,
        answered by a new run where the person says (ADR-103); the node passes on."""
        gateway = self._limits.comments
        if gateway is None:
            return failed("Comments are not available here", kind="unavailable")
        try:
            made = await gateway.add(
                walk.task_id,
                str((result.data or {})["approval_text"]),
                Author("run", str(node["name"]), walk.execution_id),
                kind="question",
            )
        except ArtifactError as error:
            return failed(error.message, kind=kind_for_application_status(error.status))
        return NodeResult(
            "pass",
            output=f"Question added as {node['name']}",
            data={"id": made.id},
            attempts=result.attempts,
            duration_ms=result.duration_ms,
        )

    # ── the one question of an agent (ADR-111) ──────────────────────────

    def agent_asks(self, execution_id: str, text: str, agent: str) -> str | None:
        """An agent of the running execution asks its one yes/no question through its board tools: kept until its node ends, then written
        (:meth:`_agent_asked`). The refusal, in words for the agent, or ``None``."""
        if execution_id not in self.monitors:
            return "The question can only be asked while the run is going on"
        if execution_id in self._asked_executions:
            return "You have already asked your one question in this run; finish your work without another"
        self._asked_executions.add(execution_id)
        self._agent_questions[execution_id] = (text, agent)
        return None

    async def _agent_asked(
        self,
        walk: _Walk,
        definition_id: str,
        node: dict[str, Any],
        result: NodeResult,
        asked: tuple[str, str],
    ) -> NodeResult:
        """Write the agent's question (named for the agent) with what the agent needs to run again, and end the run after the step. The
        agent's own result stays the step's; a question that cannot be written fails the step."""
        text, _agent = asked
        written = await self._write_question(walk, definition_id, node, text, rerun=True)
        if isinstance(written, NodeResult):
            return written
        walk.waiting = True
        return replace(
            result,
            output=f"{result.output}\n\n(Question asked: the run ends here until it is answered)".lstrip(),
            data={**(result.data or {}), "question_id": written, "waiting": True},
        )

    async def _write_question(
        self, walk: _Walk, definition_id: str, node: dict[str, Any], text: str, *, rerun: bool
    ) -> str | NodeResult:
        """Write a yes/no question of ``node`` with its resume block (ADR-105, ADR-111 for ``rerun``): the comment's id, or the failed result."""
        if walk.depth != 0 or walk.stage_id is None or walk.action_id is None:
            return failed(
                "A yes or no question works in the pipeline that was started, not in a pipeline it calls",
                kind="invalid_input",
            )
        gateway = self._limits.comments
        if gateway is None:
            return failed("Comments are not available here", kind="unavailable")
        try:
            block = resume_block.build(
                walk.context,
                walk.snapshot,
                pipeline_id=str(walk.snapshot["id"]),
                stage_id=walk.stage_id,
                action_id=walk.action_id,
                definition_id=definition_id,
                node=node,
                rerun=rerun,
                execution_id=walk.execution_id,
                files=await self._variable_files(walk),
            )
            made = await gateway.add(
                walk.task_id,
                text,
                Author("run", str(node["name"]), walk.execution_id),
                kind="question",
                resume=block,
            )
        except resume_block.ResumeError as error:
            return failed(str(error), kind="invalid_input")
        except run_files.FileStoreError as error:
            return failed(str(error), kind="result_invalid")
        except ArtifactError as error:
            return failed(error.message, kind=kind_for_application_status(error.status))
        return made.id

    async def _record(
        self,
        walk: _Walk,
        definition_id: str | None,
        node: dict[str, Any],
        outcome: str,
        port: str | None,
        result: NodeResult | None,
        started: datetime,
        reason: str | None = None,
    ) -> None:
        """Store one step of the run (never logged but as id, kind and outcome: the output may hold anything). A step with no result of its
        own (the Output of an action) may still say why it failed with ``reason``. A step of a node of a pipeline (an If or a Switch between the
        actions of a stage, ADR-168) has no definition and belongs to no action: ``definition_id`` is ``None`` and so is its ``action_id``."""
        logger.info(
            "Node %s (%s) of artifact %s: %s", node["id"], node["kind"], walk.task_id, outcome
        )
        walk.seq += 1
        # what the run kept whole beside its context, at the size of a value it froze; the user's lower Data storage limit when set (card #632 WP5)
        step_limit = walk.storage.step_chars(walk.limits)
        if result is not None and len(result.output) > step_limit:
            result = _cut(
                result, step_limit
            )  # never silently: the text, the data and the reason say so
        if result is not None and result.detail:
            detail, cut = cut_detail(result.detail, step_limit)
            if (
                cut
            ):  # a long text of the step's details (a prompt, a tool result) is cut and says so
                result = replace(
                    result, detail=detail, data={**(result.data or {}), "detail_truncated": cut}
                )
        output = result.output if result else ""
        changes: dict[str, Any] = {"step_count": Execution.step_count + 1}
        if result is not None:  # the context is the node's result, as it is stored (masked, capped)
            walk.context.record(node, result, port)
            changes["context"] = walk.context.dumps()
        if walk.monitor is not None:  # every step is progress for the guards' stall clock
            walk.monitor.progress()
            cost = (result.data or {}).get("cost") if result is not None else None
            if isinstance(cost, int | float) and not isinstance(cost, bool):
                walk.monitor.add_cost(float(cost))
        async with self._session() as session:
            run = await self._run_of(session, walk.task_id)
            if run is None:
                return
            session.add(
                RunNodeResult(
                    id=str(uuid.uuid4()),
                    run_id=run.id,
                    execution_id=walk.execution_id,
                    seq=walk.seq,
                    pipeline_id=walk.pipeline_id,
                    depth=walk.depth,
                    top_stage_id=walk.top_entry,
                    stage_id=walk.stage_id if definition_id is not None else node.get("stage_id"),
                    action_id=walk.action_id if definition_id is not None else None,
                    definition_id=definition_id,
                    node_id=node["id"],
                    node_name=node["name"],
                    kind=node["kind"],
                    outcome=outcome,
                    port=port,
                    exit_code=result.exit_code if result else None,
                    output=output,
                    reason=result.reason if result else reason,
                    data=result.data if result else None,
                    detail=result.detail if result else None,
                    attempts=result.attempts if result else 1,
                    error_kind=(result.error_kind if result else walk.last_error_kind)
                    if outcome == "fail"
                    else "",
                    item_index=_item_index(walk.context),
                    round=_round(walk.context),
                    started_at=started,
                    finished_at=datetime.now(UTC),
                )
            )
            await session.flush()
            await session.execute(
                update(Execution).where(Execution.id == walk.execution_id).values(**changes)
            )
            if output and walk.execution_id is not None:
                await self._trim_outputs(
                    session,
                    walk.execution_id,
                    walk.storage.run_chars(walk.limits),
                    _mapped_outputs(walk),
                )
            await session.commit()
        if result is not None:  # the steps without output show up with the next save of the run
            await self._publish(walk.task_id)

    @staticmethod
    async def _trim_outputs(
        session: AsyncSession,
        execution_id: str,
        limit: int = RUN_OUTPUT_LIMIT_CHARS,
        mapped: Collection[str] = frozenset(),
    ) -> None:
        """Keep the outputs of the execution within ``limit`` (what the execution froze, ``StorageLimits.run_chars``): the oldest go first.

        The latest step of a node in ``mapped`` (the nodes whose output a reference of the frozen pipeline names, :func:`_mapped_outputs`) is never
        removed and not counted: what a later node may still read whole by reference stays whole in its step (card #645, ADR-178 addendum 2).
        The earlier rounds of such a node in a loop are counted and removed like any output; a reference reads only the latest."""
        rows = (
            (
                await session.execute(
                    select(RunNodeResult)
                    .where(RunNodeResult.execution_id == execution_id)
                    .order_by(RunNodeResult.seq)
                )
            )
            .scalars()
            .all()
        )
        latest = {row.node_id: n for n, row in enumerate(rows)}
        kept = {n for node_id, n in latest.items() if node_id in mapped}
        total = sum(len(r.output) for n, r in enumerate(rows) if n not in kept)
        for n, row in enumerate(rows[:-1]):
            if total <= limit:
                break
            if n in kept or row.output == REMOVED_OUTPUT:
                continue
            total -= len(row.output) - len(REMOVED_OUTPUT)
            row.output = REMOVED_OUTPUT
        # the newest is never cut here: a step is at most the bound of the execution (``StorageLimits.step_chars``), and what is left over are the
        # notes of the removed ones (it cut the newest silently before card #645)
