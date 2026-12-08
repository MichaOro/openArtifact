# ADR-129: A start that meets a limit is queued, not refused: the state `queued`, the table `execution_queue`, first in first out

**Status:** Accepted  
**Date:** 2026-12-02  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-100](100-limit-of-parallel-executions.md) (a start above the limit waits instead of being refused with `parallel_limit`; a dry run is no longer refused at a limit), [ADR-013](013-execution-engine-and-runs.md) (the operator's `OPENARTIFACT_MAX_CONCURRENT_RUNS` queues instead of `429`), [ADR-105](105-yes-no-question-resumes-the-pipeline.md) (an answer at the limit is queued; the technique is the model for the later `waiting`)  
**Amended by:** [ADR-157](157-the-artifact-node-archives-and-deletes-a-card.md)  
**Implemented in:** migration `0099_execution_queue.py` (`executions.queued_at`, table `execution_queue`), `models/runs.py` (`ExecutionQueue`), `models/enums.py` (`RunStatus.QUEUED`, `UNFINISHED`), `engine/queue.py` (the database side, the places in the notes), `engine/runner.py` (`start`, `_enqueue`, `_start(queued_execution_id=…)`, `wake`, `wake_soon`, `watch_queue`, `cancel_queued`, `_cancel_all_queued`, `set_stop`, `stop`), `engine/history.py` (`open(queued=True)`, `begin`), `engine/schemas.py` (`RunRead.queue_position`, `ExecutionRead.queued_at`), `api/contract.py` (`accepted_if_queued`), `api/runs.py`, `api/v1.py`, `api/executions.py`, `api/comments.py` (202), `api/board_tools.py`, `assistant/tools_start.py`, `app.py` (the watcher), `engine/storage.py` (`execution_queue` is a technical table), `static/js/tasks/history-format.js` (`noteText`, `isOpen`, `durationText`), `static/js/executions/*`, `tests/test_execution_queue.py`, `tests/e2e/test_execution_queue.py`  
**Affected chapters:** guides [execution history](../../guides/execution-history.md), [API reference](../../guides/api-reference.md), [operations](../../guides/operations.md), [integration](../../guides/integration.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

A start that met `OPENARTIFACT_MAX_CONCURRENT_RUNS` got `429`, one that met the user's *Limit parallel executions* got `409 parallel_limit` (ADR-100): the user had to try
again. The owner decided (cards #366, #235, #365): such a start waits and begins by itself. This card is the **core**: the state, the table, the order, the waking, the
restart, cancelling and the display. The weights and the quota (#365 stage 2) and the state `waiting` (an execution in the middle of its pipeline without capacity) come after it and
need this.

## 2. Decision

- **A new state `queued`** of an *execution* (`executions.status`, a free string of 16 characters: no check constraint, no rebuild of the table): the processing has never begun. The
  run row (`pipeline_runs`) is made when it really begins, so it never says `queued`. `RunStatus.UNFINISHED` (`queued`, `running`) is what retention, the deletes and the reruns
  leave alone.
- **Where it waits: the table `execution_queue`** (one row per queued execution: `seq` as the order, `execution_id`, `task_id` unique, `request` as JSON, `queued_at`) and the
  execution row with the status `queued` and the new column `executions.queued_at`. A separate table was chosen over a JSON column of the execution because the order needs a
  value that only grows (`seq`: a stable first in first out even when two starts have the same instant), the request is read by the engine only, and the row disappears when the wait
  is over, so the executions stay as they were. `task_id` is unique: one entry per card; the second start of a queued card is `409` with `code: queued`, like a card that is being processed. The
  table is classified as technical in `engine/storage.py` (nothing a user reads, only what waits right now). Both are created with `CREATE`/`ADD COLUMN`; the guard views are dropped
  before and made again at the start (the project's rule), the downgrade ends the waiting executions as `stopped` ("Cancelled while queued") and drops the table.
- **What is stored: the request, not the card.** `request` has the pipeline, stage, action, who started it, `retarget` and the `resume` block. Nothing of the card, the pipeline or
  the limits is frozen when it is queued: the snapshot of the pipeline, the limits and the card fields (card #221) are made when the processing **really begins**. What can be told at
  once is told at once: an unknown pipeline, stage or action (`422`), the node of an answer that is gone (`409 resume_gone`), a card that is too large (`422`). What depends on the card
  at the moment of the start (the fields a pipeline needs, `needed_fields`; an observed pipeline whose observation has ended; an archived card) is checked at the start: the queued
  execution then ends as `failed` with that reason as its note, and the queue goes on.
- **The card stays changeable while its start waits.** The locks of a card that is processed (lane, parent, pipeline, delete, archive) look at a *running* run. A queued start is not a
  run: the user may still change the card or even delete it (the entry goes with it, the foreign keys cascade). Defensive where it matters: an archived card never begins; the card fields are read at the start, so what the user changed while waiting is what the run sees.
- **Which starts queue.** A real start (browser, API, MCP, assistant, the answer to a question, a rerun, an agent that calls `start_processing`) queues when the operator's cap or the
  user's limit is reached, **or when others already wait** (first in first out: nobody goes ahead of the line). The answer is **`202`** with the execution (`status: queued`, `queue_position`, `execution_number`,
  `note`); a start that begins at once keeps `201`. MCP and the assistant tool return the same body (`status: queued`, `queue_position`; the assistant adds `queued: true`, `started: false`). The answer to a
  question stores its comment and the new run waits (`202`); the check before storing (ADR-103) no longer asks the limits.
- **A dry run always goes (owner's decision).** It is never queued and never refused at a limit (the `429` and `409 parallel_limit` of a dry run are gone). A running dry run counts as an execution
  for the starts that wait (`_has_room` counts the starts on their way and the running jobs), but is never blocked itself.
- **Order and places.** First in first out by `seq`. The capacity is *starts on their way + running jobs* against `max_concurrent_runs` and the user's limit; a queued start does not count. A place is taken
  in one step: the check of the room and the registration of the start have no `await` between them, and one wake-up at a time works (an `asyncio.Lock`), so two starts for the last place,
  or an end and a wake-up at once, never give it twice. The entry is removed in the same transaction that makes the run (`take` returns whether the row was still there: a cancel that came first wins).
- **Waking.** `wake()` is idempotent and is called at the end of **every** execution (done, failed, stopped, cancelled, the emergency stop, a crash: the `finally` of the job),
  after a changed limit (`set_parallel_limit`), after every new entry, when a queued card is deleted, at the start of the application and **every 30 seconds** (`watch_queue`, a safety net for a
  missed wake-up, `CHECK_SECONDS`). Each wake-up starts as many entries as fit, oldest first, and writes the places again.
- **Restart.** `recover()` ends only `running` executions ("Interrupted by restart"); what is `queued` stays, the watcher begins it after the start of the application. The emergency stop survives the restart as before: while it is on nothing begins.
- **The note** says where an execution stands: `Queued: position N` for the first **10** (`NOTE_PLACES`; owner's decision), `Queued: it will take a while until it is your turn` for the rest, until it moves up. One `UPDATE … FROM`
  (a window function) after every change of the queue writes the notes and touches only the rows whose text changes, so a change costs one statement however long the queue is; at most 200 `execution.updated`
  events per change are sent. The notes are stored in English; the page shows them in the language of the interface (`noteText`).
- **Cancelling.** `POST …/run/stop` on a queued card ends the execution as `stopped` with the note `Cancelled while queued` (no run was ever made, no `end_cause`); the emergency stop ends all waiting executions with its note
  `EMERGENCY STOP` and counts them as aborted; deleting the card removes its entry. A queued execution cannot be deleted by hand or by the retention (`409`: stop it first).
- **Time.** `started_at` of an execution that waited is the moment its processing began, `queued_at` the moment it was queued: the wait is `started_at - queued_at`, and it is **not** in the duration. The time limit of the run
  (`asyncio.timeout` in the job) begins with the job, so the time in the queue never counts; the limits are frozen at the start, not at the queueing.
- **Display.** The Executions list, its status filter (`status=queued`), the chip *Queued* (*In Warteschlange*), the History tab of a card and the page of an execution show the status and the note; a queued row has no duration, no trash and no
  checkbox, and a stop button (it cancels). The card dialog answers a queued start with its place and keeps its Start button.

## 3. Consequences

- A burst of starts (a rule, an agent, a rerun of many) no longer fails; it forms a line. A start can wait for a long time: nothing limits the wait (a maximum waiting time is #235).
- `max_concurrent_runs` stays the technical cap; the personal limit is a lower one; both queue.
- The same execution row serves the later steps. For **#365 stage 2** (`waiting`, the quota): the mechanism that begins a queued execution (`_start(queued_execution_id=…)`, the `request` in `execution_queue`, the wake-up,
  the places in the note) is the one to reuse. A pause *between two actions* can keep the same execution row if the pause stores what the next action needs (see the report of card #366): the frozen pipeline and the run context are already
  kept on the execution (`snapshot`, `context`), and the position is a block like the guard's handover in ADR-110 (`resume` with `kind: after`). ADR-105 itself ends the run and starts a **new** execution (and carries only the results that later nodes
  refer to by name); that is not needed for a pause.
- Not built (stay with #235): the Kanban view of the queue, `claimed`, re-ordering, an estimated wait, notifications, a maximum waiting time, priority for answers and reruns. The summary above the list counts `running` only.
- The queue holds one user's starts. There is no fairness between sources: first come, first served.

## 4. Addendum (card #365 step B, [ADR-128](128-weighted-quota-of-executions.md)): the state `waiting`

The state `waiting` is the second state of the queue: an execution in the **middle of its pipeline** that has no capacity in the weighted quota for its next action with an agent. It uses the table and the order of this ADR:

- `execution_queue` holds its entry too (no schema change; migration `0100` only takes `waiting` executions out on a downgrade). The entry's `request` is not a start but the position (`kind` of the agent it waits for, `action_id`, `stage_id`, the seconds it ran, its steps and step numbering).
- The order is **waiting before queued**, each by `seq`; `head()` returns the first `waiting` entry or else the first `queued` one; the places in the notes count in that order (`Waiting: position N`).
- The run row stays `running` (every lock of a card in processing keeps working); the run read says `waiting` because its execution does. The job ends at the wait; `_resume` starts a new job at the stored position, **without** `build_snapshot` and without reading the card again; it reads the snapshot and the context from the rows.
- A wait inside a called pipeline keeps the job parked (`_parked`, a future the wake-up resolves) because a run cannot be started again in the middle of a called pipeline; a restart ends such a run.
- `RunStatus.WAITING` is part of `UNFINISHED` (retention, deleting, rerun and the sweep of files treat it like `running`); the Executions list has the filter and the chip *Waiting* (*Wartet*); stop cancels a waiting run (`Cancelled while waiting`), `take_all` of the emergency stop leaves its entry to `stop()`.
- The summary above the Executions list is unchanged: *Running now* counts `running` only; `queued` and `waiting` have their filter and chip, no counter of their own.

## 5. Update (2026-12-06): the row of an ended execution is removed

A row whose execution is neither `queued` nor `waiting` (the execution ended while its row stayed) used to stop the queue: every wake-up met it as the head, said so, and nothing behind it began until somebody deleted the row. The start of a queued entry finds such an execution gone and rolls back, so the row is still there when the wake-up reads the head again. The wake-up now removes that row (`queue.drop_orphan`) and goes on with the entries behind it in the same wake-up, and the notes get their places again. The state is checked in the same statement that deletes, so the row of a start or a run that is still alive is never removed; only the row goes, the execution (already ended) is not touched. It says once at `WARNING` which entry and execution it removed and what state it found. When the row cannot be removed (the execution is alive after all, or the database refuses) the old behaviour stays: the wake-up says so once at `ERROR` and ends at the entry, and the next wake-up tries once more.

## Update (2026-12-08): a run does not delete a card whose start waits

Deleting a card removes its queue entry (section 3). A delete asked for by a run (the Artifact node of the second shape, ADR-157) is now refused with 409 while an execution of the card is `queued`: nobody looks at the queue when an action deletes another card. A delete by hand is unchanged and still drops the waiting start with the card.
