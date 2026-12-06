# ADR-137: A run aborted by the shutdown does not apply its end action

**Status:** Accepted  
**Date:** 2026-12-05  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Implemented in:** `openartifact/engine/end_actions.py` (`EndActions.forget`, `open`, `close`, `defer`), `openartifact/engine/runner.py` (`RunEngine._execute`, `RunEngine.shutdown`, `_Walk.ending`, `_GuardHooks.interrupt`), `openartifact/engine/slots.py` (`RunSlots.tails`, `saved`, `mark_end_saved`), `openartifact/engine/state.py` (`EngineState`), `openartifact/engine/waker.py` (`Waker.close`, `Waker.wake`), `tests/test_start_cancel.py`, `tests/test_shutdown_tail.py`, `tests/test_engine_state_owners_*.py`  
**Affected chapters:** [building block view 5.6](../arc42/05-building-block-view/05.06-execution-engine-internals.md#who-owns-which-state)

## 1. Context

A run may ask to archive or delete its own card when it ends ([ADR-111](111-artifact-node-changes-cards.md)). The request is kept in
the engine's memory, by card, and is applied once by whoever ends the run: the job itself when it ends by itself, a stop when it took
the job, the wake-up that ends a waiting run as lost. The entries are held by `EndActions`, an owner of the kind that
[ADR-136](136-the-state-of-the-run-engine-has-one-owner-each.md) describes. ADR-111 says the action is done "when the run ends (however it ends)" and that a restart interrupts the
run and leaves the card as it was. It does not say what happens when the **application shuts down** while the run is working.

Until now the job applied its end action in its `finally`, also when the shutdown had cancelled it. So a card could be archived, or
deleted, by a run that nobody saw end: the next start of the application then finds the run still marked as running and ends it as
interrupted by the restart. A delete cannot be undone.

## 2. Decision

**A run that is aborted by the shutdown does not apply its end action. The run is interrupted, the card stays as it is, and the entry
is forgotten with the process.**

- The shutdown closes the waker (`Waker.close` sets `closing`) before it cancels the jobs. A job whose last step finds `closing` set
  and the end of its run not saved (see the update below) is aborted by the shutdown. It then calls `EndActions.forget` for its own
  execution instead of applying the action.
- Every other end of a run keeps its rule. A run that ends by itself (done, failed), a run that a guard pauses or aborts, a run that a
  stop ends and a waiting run that is ended as lost still apply their end action once. A stop that takes the job of a run during the
  shutdown still applies it: the job leaves the end action to the stop, as before.
- On the next start `recover` ends the interrupted run as it always did ("Interrupted by restart"). It does not apply any end action,
  because the entries are not stored.

This refines what ADR-111 leaves open. ADR-111 is not changed: its sentence that the entries live in memory and that a restart leaves
the card as it was is exactly what a shutdown now does too.

## 3. Consequences

- A shutdown, a restart or an update of the application can no longer remove or archive a card that nobody saw its run end on. The
  owner of the card sees the card unchanged and the run interrupted, and can run it again.
- A run that was aborted by the shutdown and had asked to delete its card leaves the card; the request is lost. That is intended: a
  delete is applied only after a run was seen to end.
- The signal is the `closing` flag of `EngineState` (set by `Waker.close`) together with the saved end of the run, read at the last step of the
  job: no new setting. A run that ends by itself while the shutdown is already closing the waker, and saves its end, is not aborted and
  applies its end action.
- Not decided here: end actions that survive a restart (ADR-111 does not build them either) and the behaviour of the other ends of a
  run, which stay as they are.

## Update (2026-12-05): the end of a run is a state, and the end action is not stored

The decision above stays. This update fixes one thing that it left to the code, how "aborted by the shutdown" is told, and records the
rules around it: what ends a run, in which order, who applies the end action, what the shutdown waits for, and what is lost when the process
dies. Everything in it holds in the code (see the update of 2026-12-06 for what the changes that followed this text brought).

### 1. "Aborted by the shutdown" is a state, not a path

The text above let the job note that it is aborted in one place: the `except asyncio.CancelledError` branch of `RunEngine._execute`,
which read `closing` there. A cancel that reached the job while it was inside the failure branches (`_fail`, `_pause`, or the
`_save` of a failed run) is raised in a different place, so the note stayed unset and the `finally` applied the end action although the run
was still `running` in the database and nobody saw it end. The rule is about what is true, not about which branch was taken:

> A run is **aborted by the shutdown** when `closing` is set **and the end of this execution was not saved**. The end is saved by the
> commit that closes the execution (`_save` with an end status, `_pause`, or the close of `stop`). Whoever applies the end action asks
> this question at the last step and nothing else: if the end was saved the action is applied, otherwise the entry is forgotten.

The job carries the fact that its end was saved: `RunSlots.saved` holds the job, and `mark_end_saved` sets it as the next step after the
commit returns, before any other `await`; `RunEngine._execute` asks `closing and not end_is_saved(job)` at its last step. A cancel inside the commit itself leaves it unset although the database may have committed: the run then counts
as aborted and its entry is forgotten. A mistake is allowed only in this direction (an action that is not applied), never in the other
(an action for an end nobody saved). Nothing else in this ADR changes: a stop that took the job still applies the action, and a run that
ends by itself while the shutdown is closing the waker still applies it.

### 2. The three moments of the end of a run

A run does not end at one point. The words below are used in this sense in the code and the documentation:

| Moment | What happens | Where it shows | When it happens today |
|---|---|---|---|
| **The end is saved** | one commit closes the run row and its execution | the database; from here the run is over for every reader | `_save` (done, failed), `_pause`, the close in `stop`, `_end_lost` |
| **The card is free** | the job leaves `RunSlots.jobs` (for a task that still runs: it moves to `RunSlots.tails`); `has_room` stops counting it and a new start of the card is let through | memory | for done and failed: in `_save`, right after the commit. For a pause by a guard: in the `finally`, after its awaits (`_pause` does not free the card). For a stop: when the stop is over (`end_stop`) |
| **The task is over** | the steps of the `finally` are done and the end action is applied or forgotten | memory | the end of `_execute` |

"Card free" does not mean "task over": the card is free on purpose as soon as the end is saved, so that a new run is not refused for the
milliseconds the last steps take, and the task of the old run may overlap the new run. What the old task does in that time must not touch
what belongs to the new run (invariant 1). Within the `finally` the steps run in this order, **today**: close the monitor of the guards,
drop the bookkeeping of the questions and the files of the execution, return the place that the run still holds in the weighted quota,
`_release`, wake the queue, apply or forget the end action. The place in the weighted quota goes back before the card can be started
again, by one of three ways: at the end of the action that held it, in `_fail` before the commit that frees the card, or in the `finally`
before `_release`. The ledger knows a place by card, so a release after the card was freed would take the place of the next run.

### 3. States and transitions

```mermaid
stateDiagram-v2
    [*] --> Queued: no place free
    [*] --> Registered: begin_start
    Queued --> Registered: a wake-up begins it
    Registered --> Running: the start commits, the job is registered
    Running --> Waiting: the next action waits for the quota
    Waiting --> Running: a wake-up goes on with it
    Running --> Finalizing: the end is saved
    Running --> Finalizing: cancelled by the shutdown, end not saved
    Waiting --> Finalizing: lost, ended by the wake-up
    Finalizing --> Completed: end action applied if the end was saved, forgotten if not
    Completed --> [*]
```

Inside `Running` a run may be **parked**: it waits for a place inside a called pipeline and keeps its job, which does not count for the
cap. `Finalizing` is the state of a task whose end is saved, or whose abort is settled, and that has not yet done its last steps.

| Transition | Owner | Synchronous or asynchronous | Stored | After a restart |
|---|---|---|---|---|
| start to `Queued` | `Admission` decides; `RunEngine` writes the row; `QueueMirror` notes it after the commit | write asynchronous, note synchronous | database (`execution_queue`) | kept; the first wake-up begins it |
| to `Registered` | `Admission.try_begin_start` (a start through the API) or `Admission.try_begin_queued` (the head of the queue) checks and marks with `RunSlots.begin_start` | synchronous, no `await` between the check and the mark | memory | the marks start empty |
| `Registered` to `Running` | `RunEngine` commits the claim, the execution and the snapshot; then `_begin_job` opens the execution in `EndActions` and registers the job (`RunSlots.register_job`) | commit asynchronous; registration synchronous, directly after it | run row and execution `running` in the database, job in memory | `recover` ends the run as "Interrupted by restart" and applies no end action |
| `Running` to `Waiting` | the job: `_wait_for_room` stores the wait, then the job ends and its `finally` skips the end action | asynchronous | database: execution `waiting`, queue row, snapshot, context | kept; a wake-up goes on with it |
| `Waiting` to `Running` | `Waker`, then `_resume` (entry removed and state `running` in one transaction), then `register_job` | like the start | database | -- |
| parked in `Running` | `Admission.enter_wait`, `unpark`; the parked future is in `RunSlots` | asynchronous write, synchronous marks | queue row in the database, job in memory | the entry is deleted and the run is interrupted |
| `Running` to `Finalizing`, end saved by the job | the job: `_save`, `_pause` | one commit; the memory steps follow it | database | a run that is ended in the database is not touched |
| `Running` to `Finalizing`, end saved by a stop | `RunEngine.stop`: `take_job` (synchronous), cancel and await the job, then the commit | asynchronous | database | -- |
| `Running` to `Finalizing`, cancelled by the shutdown | `RunEngine.shutdown` cancels the jobs in `jobs` whose end is not saved | asynchronous | nothing: the row stays `running` | `recover` ends it as "Interrupted by restart" |
| `Waiting` to `Finalizing`, lost | `RunEngine._end_lost` through `_fail` | asynchronous | database | -- |
| `Finalizing` to `Completed` | the task itself (the `finally` of `_execute`; `stop` and `_end_lost` for the runs they close) | asynchronous steps in the order of section 2 | the end action: memory only | see section 5 |

The decisions that choose between these states stay synchronous, as ADR-136 says. A decision is made and its mark is set with no `await`
between them; only what follows the decision may wait.

### 4. Invariants

| # | Invariant | Held by |
|---|---|---|
| 1 | At most one run of a card is in its walk. The task of the run before may still be finishing when the next run has begun (the card is free after the end is saved, on purpose), but it touches nothing that belongs to the next run: its place in the weighted quota, its marks. | `test_a_new_run_of_a_card_keeps_its_place_while_the_failed_run_before_it_is_still_closing` |
| 2 | "The card is free" does not mean "the end is finished". A task that is finishing does not count for the cap, and a new start of its card is let through. The finishing tasks are held apart from the places (`RunSlots.tails`) and `has_room` does not count them. | the test of invariant 1; `test_a_task_that_is_finishing_does_not_take_a_place_under_the_cap`, `test_a_new_start_of_a_card_is_possible_while_the_task_of_its_last_run_is_finishing` |
| 3 | `shutdown()` does not return while a task of a run that ended by itself is still finishing, or, after a deadline, it returns with a warning that names the number. | `test_shutdown_waits_for_the_task_of_a_run_that_ended_by_itself`, `test_shutdown_ends_at_its_deadline_with_a_warning_that_names_the_number`, `test_shutdown_ends_at_its_deadline_when_a_job_ignores_its_cancel` |
| 4 | A run aborted by the shutdown (section 1) never applies its end action, at every point of its job: in the walk, in the failure (`except Exception` and `_RunFailedError`) and in the pause, for "archive" and "delete". | `test_a_run_aborted_by_the_shutdown_does_not_apply_its_end_action`, `test_a_run_that_the_shutdown_cancels_while_it_ends_but_has_not_saved_its_end_forgets_its_end_action` |
| 5 | No run stays `running` without a job unless the process is going down, or its end write failed (section 9). A guard verdict that arrives while the run is already ending cancels nothing. | `test_a_verdict_of_a_guard_that_comes_while_the_run_ends_does_not_cancel_its_job`; related: `test_a_stop_in_the_same_turn_as_the_interrupt_of_a_guard_leaves_the_run_ended_and_nothing_held` |
| 6 | The place in the quota and the marks of a run are given back once, on every ending: done, failed, paused, stopped, cancelled, shut down. | the tests of invariants 1, 4 and 5 (they assert the job, the place in the quota and the marks afterwards) |
| 7 | An end action is applied at most once per entry, and only for a run whose end was saved. A run whose end was saved before the shutdown still applies it. | `test_a_run_that_ends_by_itself_applies_its_end_action`, `test_a_stop_of_a_run_applies_its_end_action_although_the_shutdown_follows`, `test_only_a_job_the_stop_took_leaves_its_end_action_to_the_stop`, `test_a_run_whose_end_is_saved_applies_its_end_action_although_the_shutdown_cancels_its_job` |

The shutdown cancels only what has not saved its end, and waits for what has (section 6).

### 5. The end action is not stored

**Decision: the end action stays in memory.** No column, no table, no recovery step that applies an action. An entry exists from the ask
of the run until the run's end takes it (`EndActions.take`) or forgets it (`forget`), as before.

The window that follows: the process may die, or a task may be cancelled, between the saved end and the applied action. The entry is lost
with the process, and so is the lock that a card waiting for its deletion carries. The run ended, the card stays as it is, and the user
archives or deletes it again by hand; nothing else is left behind. `recover` ends a run that was `running` as "Interrupted by restart" and
applies no end action, as this ADR decided; for a run whose end was saved it has nothing to apply, because nothing was stored. The same
window covers a wake-up that ends a lost run and is cancelled by the shutdown between its commit and its action, and a stop that is
cancelled after its commit. This is accepted: a store would need a migration and would change the rule above (the end action of an
interrupted run is not applied) for a window that is short and loses nothing but an intention.

The entries are by card, with the execution that asked. `EndActions` also knows which executions are open: `open(execution_id)` when a job begins
(also the job that goes on with a run that waited for the quota), `close(execution_id)` in the step that takes or forgets the entry, and
`defer(...)` answers synchronously whether the execution is open (the entry is kept and the end of the run takes it) or has already ended (the
caller applies the action at once with `apply_end`; the entry is made in both cases, and taking it is what makes the action happen once). A run that waits for the quota keeps its entry and stays open until it really ends. The set is
not stored either: after a restart it is empty and every job that begins opens its execution. The service does not look at the database again
after it has made an entry. An ask that arrives after the close is applied on its own, so a run that asks twice around its own end may cause two
actions; each entry is applied at most once.

### 6. The shutdown waits for the tail of a run that ended by itself

`RunEngine.shutdown` closes the waker, cancels the jobs that have not saved their end, and waits for starts, jobs and finishing tasks together.
A task whose end is saved has left `jobs` (done, failed) but is still running its last steps, among them the end action; the lifecycle closes
the event bus and the database after the shutdown returns, so the shutdown must not return while such a task runs. It does not.

- `RunSlots` holds the finishing tasks apart from the jobs (`tails`): a task that leaves `jobs` while it still runs (`release_own` at the
  end of a run, `take_job` of a stop, `forget_job` of the shutdown) moves to `tails` in one step, and a done callback removes it. `has_room` and `busy` do not count `tails`,
  so a new start of the card is let through while its last run is finishing.
- `shutdown` waits for starts, jobs and `tails` until none is left, with one deadline (`_START_WAIT_SECONDS`, the value `set_stop` already
  uses for the starts on their way; no new setting). It does **not** cancel a task in `tails`: it ended by itself, and its end action is
  applied. Each job is cancelled once, and the cancel is waited for within the same deadline: a job that ignores it cannot hold the shutdown.
  When the deadline is reached it logs one warning with the number of tasks it did not wait for (finishing tasks, jobs that did not end, starts
  that did not finish), and returns.
- A job whose end is saved is not cancelled by the shutdown wherever it is registered. A paused run keeps its job in `jobs` until the
  `finally` frees the card (section 2), so the job marks itself in `RunSlots` (`mark_end_saved`) in the step after the commit that saves
  the end, with no `await` between the commit and the mark; `shutdown` cancels only the jobs that are not marked and waits for the marked ones
  like for the tails. A cancel that arrives inside the commit leaves the job unmarked, the safe direction of section 1. The test is
  `test_a_paused_run_with_a_saved_end_is_waited_for_and_a_run_without_one_is_cancelled`.
- The signal that the application shuts down is one small object, `EngineState` (`engine/state.py`) with `closing`, which the engine, the
  `Waker` and the walk read instead of a flag of the `Waker`; `Waker.close` sets it. `Waker.wake` starts nothing once it is set (it returns 0
  and a wake-up that is working stops at its next turn), whatever the order of the lifecycle steps; `wake_soon` keeps its own check.
  `test_a_wake_up_after_close_starts_nothing_although_an_entry_waits_and_a_place_is_free` holds it.

### 7. A guard verdict that arrives while the run is ending

`_GuardHooks.interrupt` used to cancel the job whenever it was not done, whatever the job was doing. A verdict of an interval guard that
arrived while the job was in `_fail`, `_pause` or `_save` cancelled the end write; the run was then `running` in the database with no job (a
new start of the card was refused as "already being processed" until a stop or a restart). Event guards are awaited inside the walk and are
not concerned.

The walk carries a mark that it is ending (`_Walk.ending`), set by every branch of `_execute` that ends the run before its first `await`
(and again at the start of the `finally`), and `interrupt` cancels the job, and records the verdict, only while it is not set. A verdict
during the walk acts as before. The firing of the guard is still recorded by the
monitor; the run ends as it was ending. A shield around the end write is not used: it would hide the cancel of a stop and of the shutdown as
well.

### 8. The order of the writes

The database comes first, then the memory, for everything that lets others in: the job leaves `jobs` after the commit that saves the end;
a queue copy is changed after the row; a mark that frees a card goes after the database says so. What keeps others out goes the other way:
the mark of a start or of a stop is set before the first `await`, and what a run holds under the name of its card (the place in the quota)
is given back while the job still keeps the card. This is how the engine is written (the order of the queue copies is held by `tests/test_queue_mirror_order.py`), and it is what keeps the
three moments of section 2 in order.

### 9. Failures in the end, and what is made visible

- The steps of the `finally` that wait (the removal of the files, the end action) log their errors and go on, so one failing step does not
  skip the next. A cancel is what can break the chain, and sections 6 and 7 are about who may cancel when.
- **Not decided here:** a failing write of the end itself (the database does not answer in `_save`). **Today** the error leaves the task, the
  `finally` runs, and the run stays `running` without a job until a stop or a restart. It is the state that a verdict cancelling the end
  write used to leave; section 7 closes that way into it, not this one.
- Observability is limited to what helps to diagnose: the warning of the shutdown with the number of tasks it did not wait for, the cards of
  the stops that the emergency stop could not do (`not_stopped` in its answer, and the error in the log), one error naming the card of a stop
  whose closing write failed for good (the run then stays as it is and a second stop closes it). The duration of the last steps is not
  logged. No metrics, no new service.

### 10. What the changes after this text brought

- The change to the abort in the failure branches brought the saved fact and the ending mark (sections 1 and 7) and forgets by state.
- The change to the shutdown brought `tails`, `EngineState`, the deadline with its warning, the `closing` check of `Waker.wake` and the
  mark that protects a paused run, which keeps its job through its last steps, from the cancel (section 6).
- The change to the end actions brought `open`, `close` and the synchronous `defer` (section 5) and removed the compensation in the service.
- ADR-136 names the owners; its dated sections record `tails`, `EngineState` and the new operations of `EndActions`.
- Not changed: the lock of the service on a card whose run processes it, the rule that a restart interrupts the run, the single process
  (ADR-094), and the end action of a stop that took the job.

## Update (2026-12-06): the text above is read against the code

The sections above were first written before the changes they describe were merged; they now describe the code. What was corrected in place:
the parts that said "from this change on" or named a change that "brings" something are written as done (the intro of the update of 2026-12-05
and section 10), the names of the test files and of the operations that mark a start (section 3, header), the one exception to invariant 5
(a failing write of the end, which section 9 leaves open), and the observability list (the duration of the last steps is not logged). The
order of the steps of the `finally` (section 2), the deadline of the shutdown (`_START_WAIT_SECONDS`, section 6) and the entries of
`EndActions` by open execution (section 5) hold as they are written.
