---
id: guards-consequences
title: Consequences
summary: What each consequence of a guard does (pause, abort, continue, run the guard's action, notify, ask the user), the notes they leave, the fallback of the guard's action and the variables it receives.
order: 1640
since: 0.1.0
tags: [guard, consequence, pause, abort, continue, run action, notify, ask the user, fallback]
---

# Consequences

The **consequence** is what a guard does when it fires. You choose it in the section **Then** of the [guard editor](guards-editor.md). There are six, and every one is available:

| Consequence | Key | What happens | Since |
|-------------|-----|--------------|-------|
| **Pause the run** | `pause` | The run stops where it is. The execution ends as `stopped`. | 0.1.0 |
| **Abort the run** | `abort` | The run fails. The execution ends as `failed`. | 0.1.0 |
| **Continue (only record it)** | `continue` | Nothing changes for the run. The firing is recorded. | 0.1.0 |
| **Run the guard's action** | `run_action` | The guard's own action runs. If it passes, the run goes on. If it fails, the **fallback** decides. | 0.1.0 |
| **Notify** | `notify` | A short box tells you the guard fired. The run goes on. | 0.6.0 |
| **Ask the user** | `handover` | The run stops and a yes/no question stands on the card. | 0.1.0 |

A guard never starts a pipeline: there is no consequence for it. The only things a guard can do to the flow are to let it go on, to stop it, or to ask you.

## Pause the run

The run stops at the moment the guard fires. For an event, that is at the event. For an interval guard, the node that is running is stopped. The execution ends as `stopped`, its note says why, and the card keeps its place:

```text result=pause-note
Paused by guard Round limit fired at Stage 1: round 5
```

The note has the form `Paused by guard NAME fired at SCOPE: FACTS`. Start the card again to go on: see [Starting a pipeline](pipelines-starting.md).

## Abort the run

The run fails with the note:

```text result=abort-note
Aborted by guard Round limit fired at Stage 1: round 5
```

A node that is running is stopped. The execution ends as `failed`.

## Continue (only record it)

The guard only records that it fired. This is a way to watch without acting: use it to see how often a condition holds before you let a guard stop anything, together with the preview of the editor.

## Run the guard's action

The guard runs an action definition of its own. The action must be of the type **For guards** (see [Guard actions](actions-guard-actions.md)); a pipeline action is refused with `'NAME' is an action for pipelines: a guard runs a guard action (make one in the actions, or change its type there)`. If you choose this consequence and name no action, saving makes an empty guard action called "NAME (guard)" for you.

**What the action receives.** It runs as a child of the run, on a **copy** of its data. What it changes there is not kept. It receives the facts of the firing as variables, read as `${var.NAME}`:

| Variable | Holds |
|----------|-------|
| `guard_name` | the name of the guard |
| `guard_firing` | how many times this guard fired on this scope, this firing included |
| `guard_runs`, `guard_elapsed`, `guard_idle`, `guard_errors`, `guard_passes`, `guard_last_status` | the facts of the scope with the same names |
| `guard_agent_turns`, `guard_agent_idle`, `guard_agent_repeat` and the other agent facts | the agent facts, when they exist; a dot becomes `_` |
| `guard_lane_ID` | the artifacts in a lane the condition names; the hyphens of the id become `_` |
| `guard_execution`, `guard_task` | the id of the execution and of the card, to look them up with a SQLite node |

The facts that are result fields (`var.NAME`) are not passed; they are in the run's own variables already.

`guard_cost` exists only when the scope has a cost, the agent values only once an agent of the execution did something (`guard_agent_since_tool_call` only once an agent called a tool), and a `guard_lane_ID` only when the condition names a lane. A reference to a value that is not there fails like any variable that is not set.

In the editor of a guard action these values are known: the [Mapping explorer and the suggestions of a field](graph-editor-mapping.md#guard-values-in-an-action-for-guards) list them under **Guard values**, each with its type and text, and the check before publishing does not warn about them (it still warns about a `guard_` name that is none of them, and about any of them in an action for pipelines, which no guard runs).

**What it decides.** The action passing (**On Pass**) lets the run go on. The action failing (**On Error**) does what **If its action fails** says: **Pause the run** (the default), **Abort the run** or **Continue (only record it)**. The record says which: `its action passed: ANSWER` or `its action failed: Exit code 1; pause`.

The steps of the guard's action are **not** steps of the run: they do not count against its step limit and no guard watches them. They have a limit of their own. The action can read the application's data with the SQLite node: see [Guard actions](actions-guard-actions.md) and [The SQLite node](node-sqlite.md).

An action that passed and wrote an answer keeps the first 2,000 characters of it with the firing, and the history of the card shows the start ("It answered: ..."). A guard that always judged "I need more information" can therefore be seen.

The guard's action holds up the flow at an event until it ends, but at most as long as the operator's limit for a guard (600 seconds by default). After that the record says `no answer within 600 s; the flow went on` and the run goes on.

## Notify

A short green box appears on the pages that are open: `Rule "NAME" was executed`, with the name of the guard. A click opens the execution. The box says nothing more than that the guard fired. The run goes on. In a dry run no box appears: the record says `would notify (dry run)`. A box is never stored: a page that is not open does not get it, and a page that is reloaded does not show it again. See [Notifications and limits](automation-notifications.md).

If the box was sent, the box that normally tells you an execution ended is not sent again for that run. If the box could not be sent, the record says `could not notify` and the run goes on.

## Ask the user

The run stops as for **Pause the run**, and a **yes/no question** is written on the card. It names the guard, the place and the facts that made it fire:

```text result=handover-question
Guard "Release check" stopped the run at Check: Rounds of the scope is 1 (limit: at least 1). Now: round 1. Go on?
```

The note of the execution reads `Stopped by guard NAME fired at SCOPE: FACTS: waiting for your answer`. The question is decided on the card with **Approve** or **Reject**.

- **Approve** starts a **new** run that goes on **after the last node that finished**. If the guard fired after an action passed, the run goes on with the next action or stage. A node that was still running when the guard fired had no result and runs again.
- **Reject** stores your answer and starts nothing.

The guard has no counter and no action: when it asks again is decided by its own settings (**Firing**, escalation, interval). A question of the same run that is still unanswered is not asked a second time; the record says `a question of this run is still open` and the run is paused.

Only a person answers: a question is not answered by a tool of an agent.

Some places cannot ask, and the record says why:

| Where | What happens |
|-------|--------------|
| Nothing is left to run (a guard on **Left** at the end of the pipeline) | `nothing follows here: there is nothing to ask about`. The run goes on and ends. |
| Inside a called pipeline | `inside a called pipeline the run cannot go on after an answer: paused without a question`. The run is paused. |
| A dry run | The note says `(dry run: would have asked the user)` and the record `would ask the user`. No question is written. |

## What happens at an interval

An interval guard acts on a run while a node of its scope is running. **Pause** and **Abort** stop that node. **Notify** and **Continue** leave it running. **Run the guard's action** runs the action next to it. **Ask the user** stops the node and asks: an approval runs that node again.

Related: [How a guard works in a run](guards-runs.md), [Conditions and facts](guards-conditions.md), [Guard messages and limits](guards-mistakes.md).
