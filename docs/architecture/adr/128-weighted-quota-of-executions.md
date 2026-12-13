# ADR-128: A weighted quota of executions: a weight per kind of agent, in session points, checked before every action with an agent

**Status:** Accepted  
**Date:** 2026-12-02  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** — (a second rule next to [ADR-100](100-limit-of-parallel-executions.md) and [ADR-129](129-execution-queue.md); it changes none of theirs)  
**Amended by:** —  
**Implemented in:** stage 1: `engine/quota.py` (arithmetic), the personal settings `execution_quota`, `quota_weight_claude_code`, `quota_weight_opencode`, `quota_weight_internal` (`ui/forms/personal.yaml`, `api/settings.py`), the `quota-conversion` widget (`static/js/components/form-widgets.js`, `quota-model.js`). Stage 2 (step B): `engine/quota.py` (`kinds_of_action`, `heaviest`, `Ledger`, `from_settings`), `engine/runner.py` (`_admit`, `_wait_for_room`, `_store_waiting`, `_wake_waiting`, `_resume`, `_unpark`, `wake`, `set_quota`, `refresh_quota`, `_admit_start`, `stop`, `recover`, `_execute`), `engine/queue.py` (entries of both states, the order, the notes), `models/enums.py` (`RunStatus.WAITING`), migration `0100_waiting_executions.py`, `app.py`, `api/settings.py`, `static/js/tasks/history-format.js`, `tests/test_weighted_quota.py`, `tests/test_quota_ledger.py`, `tests/e2e/test_weighted_quota.py`  
**Affected chapters:** guides [API reference](../../guides/api-reference.md), [UI catalog](../../guides/ui-catalog.md), [operations](../../guides/operations.md), [execution history](../../guides/execution-history.md)

## 1. Context

Card #245 (epic): a running agent loads the host very differently by kind. Measured (card #363, internal agent, a foreign model): one agent is about
1 % of the host (4 cores), 14 at once peak at 18 % CPU; for the external coding agents the owner's experience is "2 sessions are good, the third is at
the limit". ADR-100 limits the **number** of executions, which cannot say "6 internal agents or 1 Claude Code and 1 OpenCode".

The owner decided (2026-12-02): **only a weighted budget, no second hard limit of the count.** What fits into the quota starts; what does not fit does not
start. The owner's example ratios are *1 Claude = 0.9 OpenCode* and *1 internal = 0.2 Claude and/or 0.25 OpenCode*. As pair ratios they cannot hold on one
scale (0.2 / 0.9 = 0.22, not 0.25), so the model keeps **one weight per kind** and **derives** every conversion from them.

## 2. Decision

### The model (stage 1, unchanged)

- **Unit: session points.** Weight per kind of agent execution, editable, defaults **Claude Code 1.0, OpenCode 0.9, internal runner 0.2**. A weight is more
  than 0 with at most two decimals (up to 100). The engine also reads a weight of 0 as "takes no place".
- **Quota:** a number of session points (more than 0, at most two decimals, up to 999) or none (off, the default). No second limit of the count.
- **A start fits** when `sum(weights of what is held) + weight(new) <= quota`. A start that ends exactly at the quota fits. A quota that is none fits
  everything. Numbers are exact decimals, never floats (`0.2 + 1.0 + 0.2 <= 1.4`).
- **Derived display:** "1 Claude Code = 1.11 OpenCode = 5 internal runner", "1 internal runner = 0.2 Claude Code = 0.22 OpenCode" from the weights, in
  hundredths; never stored, so it cannot contradict the weights.

### Stage 2 (step B): the owner's decisions, built

1. **Checked before an action with an agent**, at the one place every action passes (`_run_actions`: before the first action of a stage and at every
   transition between two actions, in a pipeline and in a called pipeline). **An action without an agent is never checked** (weight 0). The weight is
   that of **the kind of the agent of the next action**; an action with several agents takes the **greatest** weight (not the sum). The kind of an
   agent node is `frozen["runtime"]` of the snapshot: the agent's own runtime already merged with the runtime override of the node
   (`agents/freeze.py`), `internal` when it is not set; an agent that failed to freeze fails before any request and takes no place
   (`quota.kinds_of_action`).
2. **States.** `queued` = the processing has never begun (before the first action). `running` = an action runs. **New: `waiting`** = in the middle of
   the pipeline, with no capacity for the next action with an agent. (`queued` is not used for this: it would say that the run never began.)
3. **Strictly first in, first out; nobody goes before an entry that cannot go on.** If a heavy entry waits (Claude 0.75 against a quota of 2 with one
   OpenCode 0.75 and four internal agents of 0.25 = 1.75 in use), everyone behind it waits too, even a light one that would still fit. Only when enough
   **ends naturally** does the heavy one go, then the others in their order. **Runs under way (`waiting`) go before new starts (`queued`)**, each group
   in its order. A run that reaches a transition while others wait does not go before them: it waits behind them. The place is held **only while the
   action with the agent runs**: it is given back when the action ends, and the queue is looked at again then (at the next action of the same run, which
   takes the next place before a start that waits, or at the latest when the run ends), not only at the end of the execution.
4. **The same execution goes on** (same row, same number, no new start): the snapshot and the context are in the execution row already; at the wait
   the run stores its position (the action it waits at, `request` of its entry in `execution_queue`), its context, the time it ran and its steps, and the
   job **ends**. When it is its turn the wake-up starts a new job from that position (`_resume`: the model of `_start(queued_execution_id=…)` and of the
   resume at a position of ADR-110), **without** freezing the pipeline or reading the card again. While it waits it holds **no job and no place** of
   `max_concurrent_runs`/`max_parallel_executions` (like a queued start); the card stays *in processing* for every lock (see 6).
5. **A weight greater than the whole quota** is not refused and does not run alone: the entry stays (`queued` or `waiting`) with the note
   `… weight x of quota y: more than the whole quota, it waits until the quota is raised`. When the quota or a weight is changed (saving the settings),
   everything is checked again at once. Because the order is strict, such an entry also holds back everything behind it until it is changed.
6. **Notes.** `Queued: position N` / `Waiting: position N` for the first ten (`NOTE_PLACES`), then the fixed texts; for the first ten also what the entry
   waits for: `Waiting: position 1 · weight 0.75 of quota 2 (in use 1.75)`. The browser shows them in the language of the page.
7. **The time in the queue and in `waiting` does not count** for the time limit of the run: the time it ran before the wait is kept in the entry and the
   limit of the next stretch is what is left.
8. **Dry runs always go**: they do not pass the check and take no place.
9. **Loops and the way out of an error** (an On Error back to an earlier action, a loop back to the stage's first action) pass the check at every round
   and can wait again; there is no optimisation.
10. **The quota off (the default, or empty): nothing is checked** and nothing is counted: the behaviour of before step B.
11. **Restart.** `waiting` and `queued` entries survive it; `recover()` ends only what was `running`. The ledger of the places is in memory and empty after
    the start; what was running was "Interrupted by restart"; the first check runs at once (`watch_queue`). A run that waited **inside a called pipeline**
    keeps its job alive in the process (it cannot be started again in the middle of a called pipeline); it does not survive a restart and is ended like a
    running run.
12. **Cancelling.** Stop (`POST …/run/stop`) and the emergency stop end a waiting run (`stopped`, note `Cancelled while waiting` or the stop's own),
    free its entry and wake the queue; the card cannot be deleted, archived or started again while its run waits (like a running run: **a waiting run is a
    run in processing**, so it cannot lose its snapshot and its place under it; stop it first).
13. **Relation to the other limits.** `max_concurrent_runs` (operator) and `max_parallel_executions` (personal) apply in addition; the strictest limit
    wins. A waiting run holds no job, so it does not count against them; the runner's own `max_parallel` (default 4) stays below all of this.

### What the run keeps and what it loses at a wait

Kept: execution and run row, snapshot, context (written before the wait), the step numbering, the steps already recorded, the files of its nodes, the
time it ran, the step count. **Not kept (a limit of the design, not of the owner's decision):** the state of the guard monitor of the run (counters,
timers of scopes) begins again when the run goes on.

## 3. Consequences

- A burst of agent actions queues instead of overloading the host; a long pipeline may stand still between two actions without holding a job.
- `Ledger` keeps one entry per card (a run has one action at a time). The weights of what is held are fixed when the place is taken, the weight of what
  waits is looked up again at every check (a changed weight lets it through at once).
- A run with a Claude Code action behind a quota that is already full waits at every such transition; nothing times out (a maximum waiting time is #235).
- Not built: a maximum waiting time, priorities, the Kanban view of the queue, an estimate of the wait, `waiting` for guard actions (a guard's own action
  is not checked).
- Not tested against the real coding agents (Claude Code, OpenCode): the kinds are read from the snapshot and the tests stand in for the agents.

## 4. Addendum: a weight of 0 (card #435)

The owner's decision: a weight may be **0**, for every kind (the internal runner is the use case). 0 means "takes no place".

- **Validation** (server `api/settings.py` with `engine/quota.check_weight`, form `personal.yaml` `min: 0`): a weight is a number of at least 0 with at
  most two decimals, up to 100; negative numbers stay refused. The quota itself stays "off" or more than 0 (`check_quota`). Defaults are unchanged
  (1.0, 0.9, 0.2).
- **Engine** (it already read 0 this way, now pinned by tests): an action whose agent has weight 0 is never checked, never waits and holds no place
  in the ledger, also not when the quota is full or was lowered below what is held, and it does not hold back or get held back by a waiting run
  in the middle of a pipeline. It does not count in the mix. With all weights 0 nothing is ever held back; a single weight above the whole quota
  still waits as before. A *new start* still stands in the one first-in-first-out queue behind starts that are already queued (ADR-129): the queue
  is shared with the limits of parallel executions, and the kind of the first action is only known after the pipeline is frozen.
- **Conversion line** (`quota-model.js` and `conversion_table`, same arithmetic): nothing is divided by 0. A kind of weight 0 is shown as
  "takes no place" (German "belegt keinen Platz") instead of numbers, and it is left out of the lines of the other kinds (no "1 Claude = infinity
  internal"); in Python `conversion_table[a][b]` is `None` where either weight is 0 and `takes_no_place(kind, weights)` names the kind. The
  hundredths arithmetic is unchanged, so there is no float error; a test runs the same weights through node and Python and compares.

## 5. Update (2026-12-12): the node after the wait reads the card

Point 4 of section 2 says the run goes on "without freezing the pipeline or reading the card again". The first part holds as written: the snapshot is the one of the start. The second holds for the wake-up itself only: since the update of [ADR-064](064-the-card-is-a-source-of-the-run.md) of the same day, `${card.*}` is the card as it is when a node starts, so the first node that runs after the wait reads the card again (`RunEngine._refresh_card`: "a run that waited for the quota and goes on reads at its next node"), and a card renamed while its run waited is read with its new title.
