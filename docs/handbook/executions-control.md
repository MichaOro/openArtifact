---
id: executions-control
title: Stop, rerun and delete
summary: What you can do with an execution from the list or from the card, which are stop, rerun and delete, how the emergency stop works, what an answer to a question does, and what there is no button for.
order: 1740
since: 0.1.0
tags: [stop, rerun, delete, emergency stop, abort, answer, bulk, execution]
---

# Stop, rerun and delete

An execution is a record, and a record is mostly read. Three things can be done with it, and each has a rule. [Starting a pipeline](pipelines-starting.md) already explains how a start is made, what **Stop processing** is and what the emergency stop refuses; this page adds what the list of executions offers.

## What is possible when

| The execution is | Stop | Rerun | Delete |
|------------------|------|-------|--------|
| `queued`, `waiting` or `running` | yes | no | no |
| `done`, `failed` or `stopped` | no | yes | yes |

There is **no pause and no resume**. A run goes on until it ends, fails or is stopped; a stopped run is not continued, the card is started again.

## Stop

- **Stop processing** in the window of the card stops the run of that card.
- On the page **Executions**, a row that has not ended has a stop button where a finished row has the bin. It asks `Stop execution #N of #M? It ends as Stopped.` and says `Steps already done stay in its history.` The button is **Stop execution**.

The execution ends as `stopped` with the note `stopped`; a queued or waiting one is cancelled before it begins and says `Cancelled while queued` or `Cancelled while waiting`. If the execution ended a moment before you confirmed, the page says `It is no longer running (it just ended or was just started). The list was refreshed.` The card keeps its stage and action. A program stops a run with `POST /api/tasks/ID/run/stop`; with no run the answer is `409` `The artifact is not being processed`.

## The emergency stop

The emergency stop stops everything: it aborts every running execution at once and refuses every new start until it is switched off. The switch **STOP** stands beside **Retention** on the page **Executions**, and it is there only when the personal setting **Show the emergency stop** is on (**Settings > Personal**, the section **Execution** of the tab **General**; it cannot be switched off while the emergency stop is on).

- Switching on asks `The emergency stop aborts 2 running executions and refuses every start until you switch it off.` (or `No execution is running. The emergency stop refuses every start until you switch it off.`) and notes `Cards, pipelines, actions and the history keep working.`
- The aborted executions are `stopped` with the note `EMERGENCY STOP`.
- Every page shows the banner `Pipeline processing is stopped`, with the button **Switch emergency stop off**.
- A start is refused with `The emergency stop is on: pipeline processing is stopped. Switch it off to start executions.`

## Rerun

A rerun starts the **same card again where the old execution started**, with the **published** version of the pipeline, never with the frozen copy of the old run (a failed run would fail the same way). The old execution is not changed; the new one is a new row with the next number of the card. A dry run stays a dry run and gets the inputs it was given.

Where to rerun:

- On the page **Executions**: select finished rows and press **Rerun** in the bar. The bar says why it is off: `Only finished executions can be rerun`, or `Rerun works on the executions you selected one by one, not on “Select all”`.
- In the tab **History** of a card: open an execution and press **Rerun**.
- In the window of executions the system ended ([Live updates and monitoring](executions-monitoring.md)): **Rerun**.

When the version that ran differs from the published one, the page asks first: `Run again with the published version?` with `This execution ran with version 2. It will run with version 3.` (or `This execution ran with the draft. It will run with version 3.`). After a batch the page says `3 started` and `1 refused`, and the refused rows stay selected, with the reasons in the alert.

A rerun is refused with the usual refusals of a start, and with:

| Message | Code | Cure |
|---------|------|------|
| `The execution is still queued or running: stop it first` | `running` | Stop it, then rerun. |
| `Its pipeline or action no longer exists, so it cannot be rerun` | `pipeline_gone` | The pipeline was deleted. Start another pipeline on the card. |
| `"NAME" has never been published: a rerun runs the published version, so publish it first` | `never_published` | Publish the pipeline ([Draft, versions and publishing](pipelines-versions.md)). |

A rerun can be queued like any start ([The queue and the limits of a run](executions-queue.md)); the program interface then answers `202`.

## Answer a question

A node that asks "yes or no" ends its run; there is no execution that waits for you. Your answer, written on the card, starts a **new** execution that goes on after the asking node ([The Artifact node and the comments of a card](node-artifact.md)). The answer is therefore not an action on the execution list.

## Delete

- The bin of a row deletes one finished execution with all its steps. The window asks `Delete execution #N of #M? This cannot be undone.` and says `Its steps are deleted with it.`
- **Delete selected** deletes the selected finished rows. It asks `Delete the 3 selected executions? This cannot be undone.` and notes `Their steps are deleted with them. A running execution is not deleted.` A running one in the selection is skipped, and the page says `2 executions deleted, 1 running skipped`.
- **Select all N executions** extends the selection to everything the filters match; the question then reads `Delete all 120 executions that match the filters? This cannot be undone.` The page deletes in batches of 500.
- In the tab **History** of a card, **Delete execution** deletes the open one and **Clear finished** deletes every finished execution of that card.

Deleting is for good. It leaves a trace in the activity of the card (`deleted execution #N`, or `deleted 3 executions (#N–#M)`), see [The activity of a card](execution-trace-activity.md). A running execution cannot be deleted: the answer is `409` `The execution is queued or running; stop it first` with the code `running`. A program deletes with `DELETE /api/tasks/ID/executions/EXECUTION` or, for several, `POST /api/executions/delete` with 1 to 500 ids.

## Related pages

- [What is kept and for how long](executions-retention.md): rules that delete by themselves.
- [Messages and limits of executions](executions-mistakes.md).
