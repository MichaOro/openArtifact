---
id: guards-runs
title: How a guard works in a run
summary: What a run freezes of its guards, how counters, events and intervals work, when a guard fires and when it does not, the cap, fail open, what the history and the flow of an execution show, and the heartbeat.
order: 1650
since: 0.1.0
tags: [guard, run, counters, interval, escalation, cap, fail open, history, flow, heartbeat]
---

# How a guard works in a run

This page follows a guard through one run: what the run takes with it at the start, what is counted, when a guard fires and when it does not, and where you read what happened.

## At the start

A run freezes the **published version** of every guard that applies to its pipeline, and the places they are attached to. For the rest of that run these are the guards it has:

- A change you publish later, a guard you attach later and one you detach later do not reach a run that is already going.
- A guard that was never published watches nothing.
- **Switching an attachment off** is the exception. It acts at once, also on a run that is going. A guard that is switched on later is not in a run that started without it.

A [dry run](pipelines-dry-run.md) is watched like any other run. **Notify** says only that it would notify, and **Ask the user** only that it would ask.

## What is counted

For every scope, per run, the engine counts:

| Counter | Counted when |
|---------|--------------|
| rounds (`runs`) | the scope is entered; a loop that brings the run back to a stage or a node enters it again |
| passes and errors | an action in the scope ends by **On Pass** or **On Error**; a node counts itself in the same way, also when its failure setting turns a failure into something else |
| the last action | the same moment |
| the time in the scope and without progress | all the time; every step of the run and every heartbeat counts as progress |
| firings of each guard | the guard fires on that scope |

The counters are never reset inside a run. A scope that is entered in a **loop** keeps counting. A called pipeline counts per call, so a pipeline that is called twice has two sets of counters. An action definition that is used in two stages has one set for each use, and a node of a definition that runs again in a loop counts apart in each use.

## When a guard fires

A guard fires only when **all** of this is true:

1. Its trigger matches: the event happened, or it is the moment of an interval check.
2. Its **condition** holds, tested against the facts of that moment ([Conditions and facts](guards-conditions.md)).
3. Its **escalation** says it is due. Without steps it is always due.
4. Its attachment is **switched on**.
5. For an interval guard, the condition has held at every check for **Held for** seconds, and the last firing is longer ago than **Quiet after firing**.
6. If **Firing** is **First time only**, it has not fired in this run.
7. It has not reached the **cap**: a guard fires at most 20 times on one scope in one run (the operator can change this). After the 20th firing, the next time it would fire is recorded once as "reached its cap of firings at SCOPE and stays quiet in this run", and the guard does nothing more on that scope in that run.

Several guards on one scope are asked in turn. When an action or a node ends (**An action passed**, **An action erred**), the **innermost** scope is asked first: the node, then its action, then the stage, then the pipeline. The first guard that pauses or aborts decides, and the guards after it are not asked.

### Escalation

An escalation step slows a guard down. The step that applies to its next firing is the last one whose **From firing** it has reached; it says "every N rounds" or "every N seconds", counted from the last firing of the guard (before its first firing, from the entry of the scope). With steps 1: every 5 rounds and 2: every 3 rounds, a guard on a loop fires in round 5, then in round 8, then in round 11.

### Intervals

An interval guard is a watch that starts when the scope is entered and ends when the scope is left. It checks every **Check every** seconds, but never faster than the operator's minimum interval (30 seconds by default). While it checks, the running action keeps running. When the guard pauses or aborts, the run is stopped from outside. The record of such a firing has the event `interval`.

## Fail open

A guard must never make a run worse by being broken. A guard that raises an error, that cannot be read, or that gives no answer within the time limit for a guard (600 seconds by default) is recorded as **failed** and the run **goes on**. The history says "failed at SCOPE and the run went on: REASON". A consequence that is not available says "fired at SCOPE, but its consequence is not available yet; the run went on".

A value the guard's action cannot be given is not such a fault: the action fails, and **If its action fails** decides as for any failure of the action ([The inputs of a guard's action](guards-inputs.md#when-the-guard-fires)).

## What a run shows

| Where | What you see |
|-------|--------------|
| The note of the execution | For a pause, an abort or a question: `Paused by guard NAME fired at SCOPE: FACTS`, `Aborted by guard ...`, `Stopped by guard ...: waiting for your answer`. |
| The **History** of the card | One entry with a shield for each firing, under the executions. Text: `NAME fired at SCOPE: paused the run (round 8, 14 min without progress)`. The words after the colon are "paused the run", "aborted the run" or "the run went on". For an action that passed, the start of its answer follows: "It answered: ...". |
| **Open flow** of an execution | Under the header, **What the guards did** lists the firings with the counters. |
| The shield in the flow | On every stage, action or node a guard watches. It is **green and pulses** while a guard is watching that place right now (the run goes, the place is being worked on and a guard there is switched on) and **grey** otherwise. Its tooltip says "2 guards, 1 active", the names, and "Fired in this run: ...". |
| The activity of the card | Each firing is an entry of the kind `guard` with the facts, the outcome and a detail. The actor is the guard. |

A node is named in a firing as `node 'X' of action 'Y'`.

The facts in the entry are the ones of the moment of firing: `runs`, `elapsed`, `idle`, `errors`, `passes`, `last_status`, `guard.runs` and the agent and lane facts the condition names. The outcome is `pause`, `abort`, `continue`, `capped`, `failed` or `unavailable`. The version of the guard is named too ("Round limit v3"). A run that started before versions existed names none.

## The heartbeat

An agent or a tool that works for a long time inside **one** action records no steps, so a guard on **Time without progress** would see nothing and fire. A heartbeat tells the application that the run is alive and restarts that clock. It is a call of the application's interface, for programs:

```text
POST /api/v1/executions/{execution_id}/heartbeat   {"note": "optional, 200 characters at most"}
```

(the tool `heartbeat(execution_id, note?)` of the MCP server does the same). It needs the access token like every call of that interface. It answers the time and a count. At most one heartbeat is taken per second (the operator can change this): a closer one answers 429 `At most one heartbeat per 1 s`. An unknown execution answers 404 `Execution not found`; one that is not running answers 409 `The execution is not running`. The last heartbeat and a count are kept with the execution, not in its history.

## After a restart

A restart ends the runs that were going ("Interrupted by restart"), so nothing is watched afterwards. The counters of the run stay with it.

Related: [Consequences](guards-consequences.md), [Guard messages and limits](guards-mistakes.md), [The guard editor](guards-editor.md).
