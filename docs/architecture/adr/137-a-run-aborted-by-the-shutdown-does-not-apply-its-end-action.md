# ADR-137: A run aborted by the shutdown does not apply its end action

**Status:** Accepted  
**Date:** 2026-12-05  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Implemented in:** `openartifact/engine/end_actions.py` (`EndActions.forget`), `openartifact/engine/runner.py` (`RunEngine._execute`), `tests/test_start_cancel.py`, `tests/test_engine_state_owners.py`  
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

- The shutdown closes the waker (`Waker.close` sets `closing`) before it cancels the jobs. A job that is cancelled while `closing` is
  set, and that no guard decided on, notes that it is aborted by the shutdown. In its last step it then calls `EndActions.forget` for
  its own execution instead of applying the action.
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
- The signal is the `closing` flag of the waker, read at the moment the job is cancelled: no new state and no new setting. A run that
  ends by itself while the shutdown is already closing the waker but has not yet cancelled its job is not aborted, and applies its end
  action.
- Not decided here: end actions that survive a restart (ADR-111 does not build them either) and the behaviour of the other ends of a
  run, which stay as they are.
