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

**What the action receives.** It runs as a child of the run, on a **copy** of its data. What it changes there is not kept, and the run itself is not touched, also when an interval guard fires while a node is running. It receives two kinds of values: its **inputs**, filled by the place where the guard is attached, and the facts of the firing as variables.

**Its inputs.** The inputs the action declares on its Trigger (see [Inputs and outputs of an action](actions-inputs-outputs.md)) are filled from the values the place where the guard is attached maps onto them, read as `${input.NAME}`. A value is a text with references, as the mapping of an action card in a pipeline: a node of the run (`${node:(Summarise).data.log}`), the card (`${card.body}`), a variable of the run, `${now}`, a fixed text; on a node of an action also the inputs and the loop of that action (`${input.NAME}`, `${loop.item}`). The values are read when the guard fires, with the same rules as a placement:

- an input that is not mapped takes its default, or has no value when it is optional;
- an optional input that names a node that has not run yet takes its default, or has no value;
- a value is read as the input's type (a number, true or false, a choice, a list);
- a long value arrives whole, also when the run keeps it in a file (up to 100,000 characters for a text).

The action reads only its own inputs: nothing of the inputs of the action it watches reaches it. An action that declares no inputs gets none, as before. Each place keeps its own values: the same guard attached to two stages can give its action two different values. You fill the values where the guard is attached: in the pipeline or action editor, when you attach it or later with **Inputs** in the popup of its shield ([The guard editor](guards-editor.md#the-inputs-of-the-guards-action-where-it-is-attached)). The API does the same (`PUT /api/guard-attachments/ID/inputs` with `{"input_values": {"history": "${node:(Summarise).data.log}"}}`, see the [guide of guards](../guides/guards.md)).

An input that **cannot be given** counts as the action failing: the action does not run, **If its action fails** decides, and the record names the input. A guard that should stop a run that goes round in circles is therefore not silenced by a missing value; if you prefer the run to go on, set **If its action fails** to **Continue (only record it)**. The causes are a required input without a value and without a default, a value of the wrong type, a reference that cannot be read (a node that does not exist, a node of a dry run that was skipped) and a file of the run that is damaged:

```text result=input-missing
its action failed: Logic Health Guard: input 'history' is required and has no value; pause
```

At the event **The run fails** the action that failed has already given back its inputs: a mapped `${input.NAME}` then fails with `there is no input 'NAME' here (the inputs are: none)`. In an observed run (see [Observe mode](pipelines-dry-run.md#observe-mode)) a value that only a skipped write would have made ends the firing as `failed` with `not observable: ...`, and the run goes on.

The record of a firing keeps, for each input, its name, its type, its length and the first 300 characters: the history of the card names them (`Its action was given: history (14 characters)`), and the flow page of the execution shows the start of each value under the line of the firing on demand.

**Its variables.** It receives the facts of the firing as variables, read as `${var.NAME}`:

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

**What it decides.** The action passes when its walk reaches the Output through **On Pass**: the run goes on. It fails when it reaches the Output through **On Fail** (the Output's second input, there when **On Fail** is switched on), when it stops before the Output, or when an input cannot be given: then **If its action fails** decides: **Pause the run** (the default), **Abort the run** or **Continue (only record it)**. The record says which: `its action passed: ANSWER` or `its action failed: Exit code 1; pause`.

**The record of the last rounds.** A guard on a node that fires at the fifth round in a row often wants to judge what happened in those rounds, but a reference to a node reads only its newest result. Two ways give the action that record:

- **Built by the watched action and mapped.** A Code node of the watched action adds the line of each round to its own earlier data (it reads them from `context.json`) and returns the whole list; the place maps it: `history` ← `${node:(Keep record).data.log}`. A long record arrives whole. (An Edit Fields variable works too, but all the variables of a run share 32 KiB.)
- **Read by the guard's action.** A SQLite node of the guard's action reads `v_guard_steps` (one row for each visit of a node, with its outcome and reason) for `${var.guard_execution}`, with no mapping at all.

Its own If or Switch then decides, and routes to **On Pass** (go on) or **On Fail** (the fallback).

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
