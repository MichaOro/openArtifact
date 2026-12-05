# ADR-136: The state of the run engine has one owner each

**Status:** Accepted  
**Date:** 2026-12-05  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Implemented in:** `openartifact/engine/stop_switch.py` (`StopGate`), `openartifact/engine/quota.py` (`QuotaGate`), `openartifact/engine/slots.py` (`RunSlots`), `openartifact/engine/queue.py` (`QueueMirror`), `openartifact/engine/admission.py` (`Admission`), `openartifact/engine/waker.py` (`Waker`), `openartifact/engine/runner.py` (`RunEngine` holds them), `tests/test_engine_state_owners.py`  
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
| `RunSlots` | `slots.py` | the starts on their way, the jobs, the parked jobs, the cards being stopped, the operator's cap, the user's limit | only the user's limit (a personal setting) |
| `QueueMirror` | `queue.py` | the cards that wait in the queue, the starts being written into it, the runs that wait mid-pipeline | yes: `execution_queue` with the state of the execution, brought in step at every wake-up |
| `Admission` | `admission.py` | no container; the four owners above | — |
| `Waker` | `waker.py` | the lock of the wake-ups, the wake-ups on their way, whether the application shuts down | no |

The rules that hold for all of them:

1. **One place.** An attribute exists in its owner and nowhere else. `RunEngine` has no attribute of the same meaning.
2. **The four leaves do not know each other.** `StopGate`, `QuotaGate`, `RunSlots` and `QueueMirror` import neither each
   other nor the engine. What connects them is in `Admission`: who may start, whether a start must queue, whether the next
   action of a run gets its place in the weighted quota or waits.
3. **Decisions are synchronous.** Every method of a leaf and of `Admission` that takes part in a decision is a plain
   function: no `await`, no lock, no session. `admission.py` contains no `async` at all. The engine decides and registers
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
in `RunEngine` and writes the owners' containers where it did before; so do the end actions, the guard monitors and the
walk.

## 3. Consequences

- A change to the queue, the quota, a limit or the emergency stop has one module to start from, and the rule that keeps a
  place from being given twice is stated where the decision is made.
- `tests/test_engine_state_owners.py` holds the structure: each owner works without an engine, the decision methods are
  not coroutines, `RunEngine` creates none of the moved attributes and touches the old names only inside a forwarding
  property, `Admission` and `Waker` hold the very objects the engine holds, and the modules import only what the rules
  above allow.
- **Old private names stay as properties of `RunEngine`** (`_jobs`, `_starting`, `_parked`, `_parallel_limit`, `_queued`,
  `_waiting`, `_ledger`, `_stopped`, `_wake_lock`) because existing tests read them, change them in place or assign them.
  Each returns the owner's own object, never a copy. The engine's own code does not use them. They are a debt: they can go
  once those tests reach the owners.
- `runner.py` did not become smaller. The aim was who owns the state, not the size of the file. The methods that start,
  resume, stop and recover a run still write the owners' containers directly; the walk, the end actions and the guard
  monitors still live in `RunEngine`.
- More objects are built when the engine is built (six), and a call from the engine to a decision passes through one more
  method.
