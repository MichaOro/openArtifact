# ADR-136: The state of the run engine has one owner each

**Status:** Accepted  
**Date:** 2026-12-05  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Implemented in:** `openartifact/engine/stop_switch.py` (`StopGate`), `openartifact/engine/quota.py` (`QuotaGate`), `openartifact/engine/slots.py` (`RunSlots`), `openartifact/engine/queue_mirror.py` (`QueueMirror`, handed out by `queue.py` too), `openartifact/engine/admission.py` (`Admission`), `openartifact/engine/waker.py` (`Waker`), `openartifact/engine/state.py` (`EngineState`), `openartifact/engine/end_actions.py` (`EndActions`), `openartifact/engine/runner.py` (`RunEngine` holds them), `tests/test_engine_state_owners_*.py`, `tests/test_engine_container_ownership.py`, `tests/test_admission_interleavings.py`  
**Relates to:** [ADR-182](182-a-card-waits-for-its-children-and-is-woken-by-them.md) (a state that lives in the database only, with one owner module, `card_waits`)  
**Affected chapters:** [building block view 5.6](../arc42/05-building-block-view/05.06-execution-engine-internals.md#who-owns-which-state), [5.3](../arc42/05-building-block-view/05.03-backend-components.md)

## 1. Context

`RunEngine` decides who may start, who waits and who gets a place, and it executes the graphs. For these decisions it keeps
state in memory, and part of that state repeats what the database says: the emergency stop (ADR-076), the weighted quota
and what is held of it (ADR-128), the user's limit of executions at the same time (ADR-100), the queue and the runs that
wait in the middle of their pipeline (ADR-129, ADR-128). All of it was a set of private attributes of one class, read and
written from many of its methods, next to the code that walks a graph.

Two things made that hard to change safely:

- A copy of the database has to be brought in step at defined points. With the copy spread over one large class, the
  places that write it and the order in which memory and database are written were visible only by reading every method.
- The engine runs in one event loop. A place is never given twice because the check of the room and the registration
  that follows it have **no `await` between them**, not because of a lock. That rule is easy to break by accident when
  the decision and the state it reads are far apart.

## 2. Decision

**Every state of the admission has exactly one owner, a small object that `RunEngine` holds. `RunEngine` keeps its public
interface and reaches that state only through the owner.**

| Owner | Module | Holds | Mirrors the database |
|---|---|---|---|
| `StopGate` | `stop_switch.py` | the emergency stop as this process last saw it | yes: read at startup and when it is asked, written when it is set |
| `QuotaGate` | `quota.py` | the weighted quota, the weights, the ledger of what running actions hold | the quota and the weights (personal settings); the ledger lives in the process |
| `RunSlots` | `slots.py` | the starts on their way, the jobs, the tasks still finishing (`tails`), the jobs whose run has saved its end (`saved`), the parked jobs, the cards being stopped, the operator's cap, the user's limit | only the user's limit (a personal setting) |
| `QueueMirror` | `queue_mirror.py` | the cards that wait in the queue, the starts being written into it, the runs that wait mid-pipeline | yes: `execution_queue` with the state of the execution, brought in step at every wake-up |
| `Admission` | `admission.py` | no container; the four owners above | — |
| `Waker` | `waker.py` | the lock of the wake-ups, the wake-ups on their way (whether the application shuts down is the `EngineState` it sets, see the update of 2026-12-06) | no |
| `EndActions` | `end_actions.py` | what each run asked to be done to its own card when it ends (archive or delete), by card, and which executions are open | no: lives in the process only |

The rules that hold for all of them:

1. **One place.** An attribute exists in its owner and nowhere else. `RunEngine` has no attribute of the same meaning.
2. **The four leaves do not know each other.** `StopGate`, `QuotaGate`, `RunSlots` and `QueueMirror` do not use each other
   and do not import the engine. (The module `queue.py`, which reads and writes the rows of the queue, imports `quota.py` for the
   text of a note; `QueueMirror` is in `queue_mirror.py`, which imports only the standard library.) What connects them is in `Admission`: who may start, whether a start must queue, whether the next
   action of a run gets its place in the weighted quota or waits.
3. **Decisions are synchronous.** Every method of a leaf and of `Admission` that takes part in a decision is a plain
   function: no `await`, no lock, no session. `admission.py` has no `async def` and awaits nothing. The engine decides and registers
   in one step of the event loop.
4. **The wake-ups are a separate owner.** `Waker` is asynchronous and holds a lock, so it is not part of `Admission`. Its
   lock lets one wake-up at a time work on the queue; it is not what keeps a place from being given twice (rule 3 is).
5. **The reconciliation is one operation of the owner.** `QueueMirror.keys` notes the cards before the database is read
   and `QueueMirror.reconcile` takes what was read; the engine opens the session in between. A card added while the
   database was read stays.
6. **Calls back into the engine are looked up when they are made.** `Waker` gets what it needs of `RunEngine` (a session,
   publishing the places, beginning a queued start, letting a waiting run go on) as callables that read the engine's
   attribute at call time, never as bound methods.
7. **The walk asks `Admission` for a place.** The code that executes a graph does not read the quota, the queue or the
   places itself when it asks whether its next action may begin.

Not decided here, and unchanged: the public methods of `RunEngine` and their behaviour, the attributes of `app.state`, what is
stored in the database and when, the events and their order. The code that starts, resumes, stops and recovers a run stays
in `RunEngine` and calls the operations of the owners; so do the end actions (which the engine applies, `EndActions` only
holds the entries), the guard monitors and the walk.

## 3. Consequences

- A change to the queue, the quota, a limit or the emergency stop has one module to start from, and the rule that keeps a
  place from being given twice is stated where the decision is made.
- `tests/test_engine_state_owners_*.py` (one file per owner, and one for how the engine reaches them) hold the structure: each owner works without an engine, the decision methods are
  not coroutines, `RunEngine` creates none of the moved attributes and has no property under the old names, `Admission` and `Waker` hold the very objects the engine holds, and the modules import only what the rules
  above allow.
- `RunEngine` has no second name for the state of an owner: the old private names (`_jobs`, `_starting`, `_parked`,
  `_parallel_limit`, `_queued`, `_waiting`, `_ledger`, `_stopped`, `_wake_lock`) are gone, and a test that reads or changes
  the state does so through the owner (`engine._slots.jobs`, `engine._queue_mirror.queued`).
- `runner.py` did not become smaller. The aim was who owns the state, not the size of the file. The methods that start,
  resume, stop and recover a run call named operations of the owners and write none of their containers; the walk, the
  application of the end actions and the guard monitors still live in `RunEngine`.
- More objects are built when the engine is built (seven), and a call from the engine to a decision passes through one more
  method.

## Update (2026-12-05): what the code does now

The text above is kept as the decision. Four statements in it did not match the code as it was merged, and are corrected in
place:

- The engine has **no forwarding properties**. The first version of this decision kept the old private names as properties
  that returned the owner's own object, so that existing tests could go on reading them. Those tests now go through the
  owners, and the properties were removed; a test checks that `RunEngine` has none. The debt that the first version named
  is paid.
- The start, resume, stop and recovery code **writes none of the owners' containers**; it calls named operations of the
  owner (`begin_start`, `begin_stop`, `take_job`, ...). A test scans `runner.py` for this.
- There are **seven owners**, not six: `EndActions` holds what a run asked to be done to its own card when it ends
  (ADR-111, ADR-137). It is synchronous and imports only the standard library.
- Rule 2 is about the classes: no leaf uses another. The module `queue.py` imports `quota.py` only to write the numbers of
  a note.

One limit that the decision always had is now written down: the owners are objects of **one process**. The state is not
shared, so a second process on the same data directory would not see it; that is why the application takes a lock on the
data directory ([ADR-094](094-one-process-per-data-directory-lock.md)). Moving a decision of the admission to another
process would need the state in the database first.

## Update (2026-12-06): the tasks that are still finishing, and the signal that the application shuts down

Two additions to the state of the engine, both in the process only, neither mirrors the database:

- **`RunSlots.tails`** holds the tasks that left `jobs` while they still run: the end of their run is saved and their card is free, but their
  last steps (close the monitor, remove the files, apply the end action) are not done. A task moves there in the step in which it leaves `jobs`
  (`release_own`, `take_job`, `forget_job`) and a done callback removes it (`tails_snapshot` gives a copy of those still running). `has_room`
  and `busy` do not count `tails`: the card is free on purpose. `RunSlots` also notes the jobs whose run has saved its end while they are still
  registered (`mark_end_saved`, `end_is_saved`), so that the shutdown cancels only the others. `starting_count` gives the number of starts on
  their way. All of it is synchronous, like every other operation of the owner.
- **`EngineState`** (`engine/state.py`) is a small object with one field, `closing`: the application is shutting down. It replaces the flag
  that the `Waker` held. `Waker.close` sets it, and the engine (`RunEngine.start`, the walk that tells an aborted run), the `Waker.wake_soon`
  and `Waker.wake` read it; `wake` starts nothing once it is set. The `Waker` creates the object when it is not given one, and the engine
  takes it from the waker (`engine._state is engine._waker.state`), so the construction call of the waker is unchanged.

Relations: `state.py` imports only the standard library and uses no other owner; `waker.py` imports it, as it imports `admission.py`; the four
leaves do not import it. `RunEngine.shutdown` uses `RunSlots` (through its operations), `Waker.close` and the deadline `_START_WAIT_SECONDS`,
and does not touch a container. The text of the decision above stays: there are seven owners of state in the sense of the table, and
`EngineState` is the shared signal beside them, not an eighth owner of admission state. What the shutdown does with `tails` is in
[ADR-137](137-a-run-aborted-by-the-shutdown-does-not-apply-its-end-action.md#6-the-shutdown-waits-for-the-tail-of-a-run-that-ended-by-itself).

## Update (2026-12-06): the end actions know which executions are open

`EndActions` also keeps the set of open executions (`open`, `close`, `is_open`), in the process only. `RunEngine` opens an execution where its job
begins (`_begin_job`, and `_resume` for the run that goes on after a wait for the quota) and closes it in the step that takes or forgets its entry
(`_apply_end`, and the forget of the shutdown in `_execute`). `defer` answers at once whether the execution is open: then the end of the run takes the
entry, otherwise the run has ended and the caller applies the action with `apply_end`. The artifact service no longer looks at the database for this
(ADR-137, section 5).

## Update (2026-12-06): the admission checks and marks in one step, and the owner of a container is the only one that writes it

Two things in the text above were true only by convention and are now true by construction.

- **A check and its mark are one operation of the admission.** `Admission.try_begin_start(task_id, *, dry_run=False)` checks a start through the API and marks
  the card, and `Admission.try_begin_queued(entry)` does the same for the head of the queue. Both are plain functions: no `await`, no lock. They answer
  `None` (the card is marked as having a start on its way), a `StartRefusal` (nothing is marked; `refusal_error` gives the 409) or, for a real start that
  must wait, `StartRefusal.MUST_QUEUE` (the card is marked as being queued), and for the queue a `WakeHold` (no place, the card is busy, or its stop is on
  its way, which is noted for the stop to wake the queue). The rule of the card itself is made once (`_card_hold`), so a new rule of the admission holds for a
  start through the API and for one from the queue alike. `RunEngine.start` and `Waker.wake` call these and no longer mark anything themselves; the order
  "database first, then memory" is unchanged, and so is the late binding of the engine's `_start`, `_session` and the other callbacks of the waker.
- **No module writes a container that another owner holds.** The owners got the operations the admission and the waker had written by hand:
  `RunSlots.park`, `unpark`, `hold_back`, `release_hold`; `QueueMirror.note_waiting`, `anyone_waits_mid_pipeline`; and `Admission` hides its owners from the
  waker (`stopped`, `end_start`, `queue_snapshot`, `reconcile_queue`). `tests/test_engine_container_ownership.py` reads every module of `engine/` for an
  assignment, an augmented assignment, a `del` or a mutating call (`add`, `discard`, `pop`, `clear`, `update`, `append`, `extend`, `setdefault`, `remove`, ...)
  on a container or a value that another owner keeps, and for a container taken out of its owner under a local name. The table of the owners' attributes is
  in that test; the owner's own class in its own module is the only place that writes them (`EngineState.closing` is set by `Waker.close` only).
  A rule is not met by text: the interleavings that the old comparisons of source text pinned (a card is never started twice from the queue, the room and the
  card are checked after the head was read, the mark goes when a start fails or is cancelled, the last place goes to one start only) are held by behaviour
  tests in `tests/test_admission_interleavings.py`.

Relations: the four leaves still do not know each other, `admission.py` still contains no `async`, and `waker.py` still imports neither the engine nor the
application.

## Update (2026-12-06): the outcome of a start from the queue is a type, and the gates show their state read-only

- **`WakeOutcome`** (`waker.py`, a `StrEnum` with the words `started`, `gone`, `kept`, `blocked`) is what the start of one entry of the queue came to. The loop of
  `Waker.wake` matches every member and ends in `assert_never`, so mypy reports an outcome that it does not handle. An execution that was `gone` is not tried
  again in the same wake-up: its queue row can stay (the start was rolled back), so the head would be the same entry again while the wake-up holds the lock.
- **The gates show their state read-only.** `StopGate.active` can be read but not assigned (it changes through `remember` and `refresh`), and
  `QuotaGate.weights` is a `MappingProxyType` of the weights that `configure` last took.
- **A resume that has committed has its job.** `RunEngine._resume` registers the job of the run, without an `await` after the commit, also when its caller is
  cancelled or the answer cannot be read, as `_begin_job` does for a start; the wake keeps the place that run took.
- The words an end action is asked with (`archive`, `delete`) are the members of `EndAction` (`end_actions.py`); the values are those of the wire and of the activity log.

## Update (2026-12-06): one rule for taking a place, and the queue mirror in its own module

- **One rule for taking a place.** `QuotaGate.try_reserve(key, action_id, kind, *, behind_waiting)` holds the precedence rule: a place is taken when nobody
  waits mid-pipeline and the weight of the kind fits; behind a waiting run the reservation is not even tried. The first place of a start and the place of the
  next action (`Admission.first_place`, `Admission.place_for`) pass whether somebody waits; the run that waits and goes on (`RunEngine._wake_waiting`) passes
  `False`, because it is the waiter itself. What differs stays where it is: which actions need a place at all, and the releases (the ledger is still keyed by
  card, since no second quota is foreseen).
- **`QueueMirror` is in `queue_mirror.py`** and imports only the standard library, as rule 2 says; it knows the two waiting states of an execution as words.
  `queue.py` hands the class out as before, so existing imports hold.
- **A start plan.** `targets.plan_start` returns the snapshot of a start with its pipeline, stage and action (an action by itself is found in its wrapper by
  what it is). `RunEngine._start` and `_start_run` take their arguments by keyword only, so a value for the wrong parameter is an error of the types.
- **A queue row that cannot be cleared is reported.** When a wake-up meets an entry again that it has just left as `gone`, the execution of its row is neither
  queued nor waiting: the wake-up logs one error that names the entry and the execution and says that the row is not removed and holds up the queue behind it
  (first in, first out) until somebody removes it.

## Update (2026-12-06): the text is read against the code

The decision and the earlier updates hold. What was corrected in place because it named a place that has moved or was only partly true: the module of
`QueueMirror` (`queue_mirror.py`, section 2 and the header), the test files that hold the structure (`test_engine_state_owners_*.py`,
`test_engine_container_ownership.py`, `test_admission_interleavings.py`), the jobs whose run has saved its end (`RunSlots.saved`) in the list of what
`RunSlots` holds, the keyword-only `dry_run` of `Admission.try_begin_start`, and rule 2 (the module `queue.py` still imports `quota.py` for the text of a
note; the class `QueueMirror` imports only the standard library). The owners are objects of one process, as the update of 2026-12-05 says
([ADR-094](094-one-process-per-data-directory-lock.md)); the size of `runner.py` and the tests that still reach an owner through a private attribute of the
engine are entries of the risks and debt of the architecture documentation (chapter 11).

## Update (2026-12-13): a state that is only in the database

[ADR-182](182-a-card-waits-for-its-children-and-is-woken-by-them.md) adds a state that the engine does not mirror: a card that waits for its children and the wake that was remembered for it. The table `card_waits` has one owner, `engine/card_waits.py`, which imports no service; every decision reads and changes it in one statement, and nothing of it is held in `RunEngine`. The rule of one owner for each state holds without a new container in memory.
