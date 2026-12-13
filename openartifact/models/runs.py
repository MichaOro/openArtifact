"""Processing and its history: the current run of an artifact, its stages, every execution and its steps."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from openartifact.database import Base


class PipelineRun(Base):
    """The current processing of one artifact in a pipeline (at most one per artifact).

    The history of earlier starts is in ``Execution``; ``execution_id`` points to the current one.

    Attributes:
        status: ``running``, ``stopped``, ``done`` or ``failed``.
        started_by: ``user``, ``api``, ``mcp`` or ``system`` (see :class:`StartedBy`).
        stage_id, action_id: Where the run is (node ids of the frozen pipeline).
        note: Why it stopped or failed.
        snapshot: JSON copy of the pipeline and the action definitions it uses, taken at the start.
        created_at: When the current run began (the row is reused when the artifact is started again).
    """

    __tablename__ = "pipeline_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), unique=True
    )
    pipeline_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("graphs.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16))
    started_by: Mapped[str] = mapped_column(String(16))
    stage_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    snapshot: Mapped[str] = mapped_column(Text)
    execution_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("executions.id", ondelete="SET NULL"), nullable=True, default=None
    )
    #: The current run is a dry run (ADR-086, migration 0066): nothing was written outside it.
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    #: The run was started under the observe mode of its pipeline (ADR-088, migration 0067): it is a dry run that nobody asked for by hand.
    observed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))
    updated_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC)
    )


class Execution(Base):
    """One run attempt of an artifact: every start (and restart) of it in a pipeline, kept as history.

    Attributes:
        number: Per artifact, from 1, never reused (``tasks.execution_seq`` counts).
        pipeline_id, pipeline_name: The pipeline started in; the name is a copy (pipelines change and
            go away). No foreign key: the history outlives the pipeline.
        started_stage_*, started_action_*: Where it started (copies); ``None`` for executions that were
            backfilled from a run of before migration 0023, where this is not known.
        final_stage_name, final_action_name: Where the run was when the execution ended.
        status: ``queued`` (waiting for a place, ADR-129), ``running``, ``done``, ``failed`` or ``stopped`` (``RunStatus``).
        note: Why it stopped or failed.
        started_by: ``user``, ``api``, ``mcp`` or ``system``.
        pipeline_version: The version of the root graph the run read: n, ``0`` for the draft, ``None`` when unknown (migration 0073).
        end_cause, acknowledged_at, acknowledged_by: How the system ended it without a stop by the owner, and when it was acknowledged (migration 0076).
        step_count: Number of steps recorded in ``run_node_results``.
        snapshot: The frozen pipeline (JSON), so the execution can be shown as a graph later; deferred.
        context: The run context (JSON: variables and the results of the nodes that ran), written with
            every step; the only place it is kept (the run reads it through ``pipeline_runs.execution_id``); deferred.
        finished_at: ``None`` while it runs.
    """

    __tablename__ = "executions"
    __table_args__ = (
        Index("ux_executions_task_number", "task_id", "number", unique=True),
        # The global execution list: newest first, with or without a status filter (migration 0025).
        Index("ix_executions_started_at", "started_at", "id"),
        Index("ix_executions_status_started_at", "status", "started_at", "id"),
        # the overlay and the filter for the executions the system ended (migration 0076)
        Index("ix_executions_end_cause", "end_cause", "acknowledged_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("tasks.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    pipeline_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    pipeline_name: Mapped[str] = mapped_column(String(255), default="", server_default="")
    started_stage_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    started_stage_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    started_action_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    started_action_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    final_stage_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    final_action_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(16))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_by: Mapped[str] = mapped_column(String(16))
    #: A dry run (ADR-086, migration 0066): a run under real conditions that skipped everything that writes; the list shows it with a chip and
    #: the counters of real runs leave it out.
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    #: The run was started under the observe mode of its pipeline (ADR-088, migration 0067): it is a dry run that nobody asked for by hand.
    observed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    #: The version the run read of its root graph (migration 0073): the published number n, ``0`` when the draft ran, ``None`` when it is not
    #: known (every execution of before the column). A rerun asks only when this differs from what is published now (ADR-099).
    pipeline_version: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    #: How the SYSTEM ended it, when it did so without a stop by a user, the API or MCP and without the pipeline's own result (ADR-106,
    #: migration 0076): ``restart``, ``lost`` or ``crash``; ``None`` for every other end.
    end_cause: Mapped[str | None] = mapped_column(String(16), nullable=True, default=None)
    #: When the owner acknowledged such an end in the overlay, and through which channel (``user``, ``api``, ``mcp``); ``None``: not yet.
    acknowledged_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)
    acknowledged_by: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    #: When a start that had to wait was put in the queue (ADR-129, migration 0099); ``None`` for an execution that started at once. ``started_at``
    #: is then the moment the processing began, so the wait is ``started_at - queued_at`` and the time limit of the run never counts it.
    queued_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)
    step_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    snapshot: Mapped[str] = mapped_column(Text, default="{}", server_default="{}", deferred=True)
    context: Mapped[str] = mapped_column(Text, default="{}", server_default="{}", deferred=True)
    #: The guards' bookkeeping of the run (ADR-060, migration 0046): counters per scope and per guard, the last
    #: heartbeat and the firings (JSON); written while the run goes, kept with the execution; deferred.
    guard_state: Mapped[str] = mapped_column(Text, default="{}", server_default="{}", deferred=True)
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))
    started_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))
    finished_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)


class ExecutionQueue(Base):
    """A start that waits for a place (ADR-129): one row per queued execution, removed when it starts, is cancelled or its card is deleted.

    ``seq`` is the order of the queue (first in, first out; it only grows, so entries queued in the same instant keep their order).
    ``request`` is what ``RunEngine.start`` was called with, as JSON (pipeline, stage, action, who started it, inputs, version, definition,
    ``retarget``, ``resume``): nothing of the card or of the pipeline is held, both are read when the processing really starts. One entry
    per card (``task_id`` is unique), so a second start of a queued card is the 409 of a card that is being processed.
    """

    __tablename__ = "execution_queue"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("executions.id", ondelete="CASCADE"), unique=True
    )
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), unique=True
    )
    request: Mapped[str] = mapped_column(Text)
    queued_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))


class CardWait(Base):
    """A card that waits for its children, and the wakes that were remembered for it (ADR-182, migration 0110): one row per card, kept only while it
    holds something. ``engine/card_waits.py`` is the only module that reads or writes it.

    Attributes:
        block: The resume block of the node that parked the card (JSON, ``engine/resume.py``); ``None`` while nothing is parked.
        mode: ``all_done`` or ``every_wake``: the setting of the node that parked it.
        execution_id: The execution whose run parked the card. A wake continues the card only if the row still holds the block of this execution.
        parked_at: When it was parked.
        wake_count, wake_from, wake_at: Plain wakes that were remembered because the card was busy: how many, the number of the card that sent the first,
            when. They are taken at the next waiting point, covered by a continuation, or dropped when a run ends without parking again.
        wake_place: The first remembered wake that named a place (JSON: ``pipeline_id``, ``stage_id``, ``action_id``, ``from``): started when the card is free.
        continuing_id: The execution of the start that continues the parked card while it waits in the queue (migration 0111); ``None`` otherwise.
    """

    __tablename__ = "card_waits"

    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    block: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    mode: Mapped[str | None] = mapped_column(String(16), nullable=True, default=None)
    execution_id: Mapped[str | None] = mapped_column(String(36), nullable=True, default=None)
    parked_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)
    wake_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    wake_from: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    wake_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)
    wake_place: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    continuing_id: Mapped[str | None] = mapped_column(String(36), nullable=True, default=None)


class RunStage(Base):
    """The status of one stage in a run: ``pending``, ``running``, ``passed``, ``failed`` or ``skipped``."""

    __tablename__ = "run_stages"

    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pipeline_runs.id", ondelete="CASCADE"), primary_key=True
    )
    stage_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    position: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))


class RunNodeResult(Base):
    """One step of a run inside an action definition: every node the engine executed, in order.

    ``seq`` counts the steps of the execution from 1; ``port`` is the connector the run left the node by
    (``pass``, ``fail`` or ``out``; none for an output node, which ends the action, where
    ``outcome`` says which input was reached). Code and HTTP nodes also carry ``exit_code``,
    ``output`` (text only, bounded), ``reason`` and ``data``; the other nodes leave these empty. An agent
    node also has ``detail`` (the prompts as they were sent and every attempt), which goes with the row.
    The position is given by ``pipeline_id`` (the pipeline whose action this is: the run's own or a
    called one), ``depth`` (0 for the run's own), ``top_stage_id`` (the entry of the run's own
    pipeline it is inside), ``stage_id``, ``action_id`` and ``definition_id`` (the action
    definition ``node_id`` belongs to). Ids point into the frozen snapshot, so there are no foreign
    keys but ``run_id`` and ``execution_id``. A row belongs to the execution that recorded it (migration
    0023) and goes with it (retention, deleting it); a restart of the artifact leaves the rows of its
    earlier executions alone. ``run_id`` is kept for the run that recorded it.
    """

    __tablename__ = "run_node_results"
    __table_args__ = (
        Index("ux_run_node_results_execution_seq", "execution_id", "seq", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pipeline_runs.id", ondelete="CASCADE")
    )
    execution_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("executions.id", ondelete="CASCADE"), nullable=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    pipeline_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    depth: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    top_stage_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    stage_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    definition_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    node_id: Mapped[str] = mapped_column(String(36))
    node_name: Mapped[str] = mapped_column(String(255), default="", server_default="")
    kind: Mapped[str] = mapped_column(String(16))
    outcome: Mapped[str] = mapped_column(String(8))
    port: Mapped[str | None] = mapped_column(String(16), nullable=True)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output: Mapped[str] = mapped_column(Text, default="", server_default="")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    #: What only the step itself shows (an agent's prompts and attempts, migration 0033): never part of
    #: the run context, loaded only when one step is read; deferred.
    detail: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, default=None, deferred=True
    )
    #: How many tries the node took (*Retry on fail*, ADR-073, migration 0059); the failed tries before the last are in ``detail["tries"]``.
    attempts: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    #: Why a failed step failed: a keyword of ``engine/error_kinds.py`` (ADR-112, migration 0080); empty for a step that passed.
    error_kind: Mapped[str] = mapped_column(String(24), default="", server_default="")
    #: The item of a For Each the step ran for, counted from 1 (card #238, migration 0090); ``None`` outside a For Each.
    item_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: The round of a Repeat the step ran in, counted from 1 (card #239, migration 0091); ``None`` outside a Repeat.
    round: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime] = mapped_column()
    finished_at: Mapped[datetime] = mapped_column()


class AgentTurn(Base):
    """One round of an agent step, written while the agent works (card #430, ADR-130): its attempts, the text of the model, the tool calls with
    arguments and results as the model read them, the tokens and the split of the request.

    The step itself is written only when it ends, so a round has no step row to hang on: it belongs to the execution, the node and the
    *visit* (the n-th time this node's agent ran in the execution: a loop or a retry runs it again), and to its own number ``turn`` from 1. The
    finished step says which visit is its own (``detail["turns_visit"]``), and the step read through the API gets its ``detail["turns"]`` back
    from these rows. ``payload`` is the round as JSON, masked for the secrets of the node and cut (every cut says so); ``size`` is its length in
    bytes (what ``storage_run_data_mib`` counts). ``started_at`` is when the request began, ``finished_at`` when the round's last write was made
    (the end of the request, then the end of its tool calls). The rows go with the execution (``ON DELETE CASCADE``) and with the emptying of
    the step data.
    """

    __tablename__ = "run_agent_turns"
    __table_args__ = (
        Index("ux_run_agent_turns_round", "execution_id", "node_id", "visit", "turn", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    execution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("executions.id", ondelete="CASCADE")
    )
    node_id: Mapped[str] = mapped_column(String(36))
    visit: Mapped[int] = mapped_column(Integer)
    turn: Mapped[int] = mapped_column(Integer)
    #: The whole round (JSON, masked and cut). **No guard view reads this column** (ADR-130): it holds the arguments and results of the tools.
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    size: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    #: What the guard views read, and all they read (``engine/guard_views.py``): numbers, names, fingerprints, error signs and the cut text of the
    #: model. They are made from the payload when the round is written (``agent_turns.columns_of``); none of them holds an argument or a result.
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_error: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    finish_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    wrap_up: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cached_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text_chars: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    said: Mapped[str | None] = mapped_column(Text, nullable=True)
    omitted: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: ``[{"tool", "tool_node", "args_key", "result_chars", "is_error", "cut", "duration_ms"}]``: the calls of the round without argument and result.
    calls: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, server_default="[]")
    started_at: Mapped[datetime] = mapped_column()
    finished_at: Mapped[datetime] = mapped_column()


class RunFile(Base):
    """A text file a node made, kept for the later nodes of the execution that made it (ADR-119); gone when the execution ends.

    ``content`` is the text as UTF-8 compressed with zlib, a blob that is never run, never read as anything but text and never encrypted
    (ADR-119 section 3). ``size`` is the length of the text in bytes before compressing, ``sha256`` its checksum. A node's files belong
    to its latest step (``seq``): a node that runs again replaces them. The rows go when the execution ends (``engine/run_files.py``),
    at the start of the application for those a crash left, and with the execution (``ON DELETE CASCADE``).
    """

    __tablename__ = "run_files"
    __table_args__ = (
        Index("ux_run_files_execution_node_path", "execution_id", "node_id", "path", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    execution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("executions.id", ondelete="CASCADE")
    )
    node_id: Mapped[str] = mapped_column(String(36))
    #: The step of the execution that made the file (``run_node_results.seq``).
    seq: Mapped[int] = mapped_column(Integer)
    path: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column()


class WorkbenchFile(Base):
    """A text file in the Workbench of a card (card #241, ADR-123): written by a Workbench node, it belongs to the card and to the execution that
    wrote it; uploaded by the user in the browser (card #368), it belongs to the card only (``source`` ``upload``, no ``execution_id``); a file of a
    run the user persisted (card #631, ADR-179) belongs to the card only too (``source`` ``persisted``, no ``execution_id``; ``origin_number`` and
    ``persisted_at`` say where it came from).

    The path is unique per card (``path_key`` is its lower-case form, so ``A.md`` and ``a.md`` are one file). The rows go with the execution
    that wrote them and with the card (``ON DELETE CASCADE``; an upload goes with the card only), and the Workbench of an archived card goes after the days the user set
    (``engine/storage.py``). ``content`` is the text as UTF-8 compressed with zlib, a blob never run, never read as anything but text and never
    encrypted; ``size`` is its length in bytes before compressing, ``format`` the lower-case ending of the name (``md``, ``json``, empty for none).
    A file that is written again (Overwrite) keeps ``created_at`` and takes a new ``modified_at`` and the new writer.
    """

    __tablename__ = "workbench_files"
    __table_args__ = (
        Index("ux_workbench_files_task_path", "task_id", "path_key", unique=True),
        Index("ix_workbench_files_execution", "execution_id"),
        CheckConstraint(
            "source IN ('node', 'upload', 'persisted')", name="ck_workbench_files_source"
        ),
        CheckConstraint(
            "(source = 'node' AND execution_id IS NOT NULL) "
            "OR (source IN ('upload', 'persisted') AND execution_id IS NULL)",
            name="ck_workbench_files_owner",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("tasks.id", ondelete="CASCADE"))
    #: The execution that wrote the file; empty exactly for an upload and a persisted file, which belong to the card only (cards #368, #631).
    execution_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("executions.id", ondelete="CASCADE"), nullable=True
    )
    #: ``node`` (written by a Workbench node), ``upload`` (put there by the user in the browser, card #368) or ``persisted`` (written by a node,
    #: then detached from its execution by the user, card #631).
    source: Mapped[str] = mapped_column(String(16), default="node", server_default="node")
    node_id: Mapped[str] = mapped_column(String(36))
    #: The name of the writing node as it was (a copy: pipelines change); ``""`` for an upload.
    node_name: Mapped[str] = mapped_column(String(255))
    path: Mapped[str] = mapped_column(String(255))
    path_key: Mapped[str] = mapped_column(String(255))
    format: Mapped[str] = mapped_column(String(32))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column()
    modified_at: Mapped[datetime] = mapped_column()
    #: The number of the execution that wrote a persisted file (``None`` for any other file, and for one of an execution with no number).
    origin_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: When the user persisted the file (``None`` for any other file).
    persisted_at: Mapped[datetime | None] = mapped_column(nullable=True)
