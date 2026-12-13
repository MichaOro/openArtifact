---
id: executions-states
title: The states of an execution
summary: The six states an execution has, the outcomes of a step and the marks of a node in the flow, the notes that say why an execution ended, and the states that do not exist.
order: 1720
since: 0.1.0
tags: [state, status, queued, waiting, running, done, failed, stopped, note, restart, outcome]
---

# The states of an execution

An execution has exactly one **state** (the stored word is `status`) at any time. It is the chip in the column **Status** of the list and in the header of the flow. This page says what each state means and what the **note** next to it tells.

## The six states

| State | Label | What it means | Ends? |
|-------|-------|---------------|-------|
| `queued` | Queued | The start is accepted but has not begun, because a limit of executions at the same time was reached or others wait first. It has a place in the queue. | no |
| `waiting` | Waiting | A run in the middle of its pipeline waits before an action with an agent, because the weighted quota has no room for it yet. It holds no place while it waits. | no |
| `running` | Running | The engine is walking the pipeline. | no |
| `done` | Done | The run reached the end of its pipeline, or the end of a pipeline it was started in. | yes |
| `failed` | Failed | A node, an action or the run itself failed and nothing took the failure on. The note says why. | yes |
| `stopped` | Stopped | Somebody or something ended the run before its end: **Stop processing**, the emergency stop, a guard that pauses the run, or a restart of the application. The steps already done stay. | yes |

A card whose run is `queued`, `waiting` or `running` is locked; see [Board and cards](board-and-cards.md). Only an execution that has ended (`done`, `failed`, `stopped`) can be rerun or deleted ([Stop, rerun and delete](executions-control.md)). The **Duration** of a queued or waiting execution is empty.

Two flags may stand beside the state: **Dry run** (nothing that writes was executed, see [Dry run and observe mode](pipelines-dry-run.md)) and the flag of an observed run, which is a dry run that observe mode started.

## What `done` does not say

`done` means the pipeline came to its end, not that every node passed. A node whose setting **If the node fails** is **Continue** or **Error output** can fail inside a run that is `done` (see [When a node or an action fails](actions-failures.md)). The step of that node still shows the failure. Open the flow when the result is not what you expected.

## The notes

The **Note** of an execution says why it ended or where it stands.

| Note | When |
|------|------|
| `Queued: position N` | A queued execution. 1 is next. Only the first places are told: further back it says `Queued: it will take a while until it is your turn`. |
| `Waiting: position N` | A waiting execution, in the same way. A first place may add what it waits for, for example `Queued: position 1 · weight 0.75 of quota 2 (in use 1.75)`. |
| `Cancelled while queued` | You stopped a queued start before it began. State `stopped`. |
| `Cancelled while waiting` | You stopped an execution that waited for the quota. State `stopped`. |
| `stopped` | You pressed **Stop processing** on a running execution. |
| `EMERGENCY STOP` | The emergency stop aborted it. |
| `Interrupted by restart` | The application was restarted while it ran. State `stopped`. |
| `"NAME" failed: REASON` | An action named `NAME` failed with `REASON`, the reason of its failed step. State `failed`. |
| `The pipeline does not come to an end: more than 1000 steps (Settings > Personal > Execution)` | The step limit was reached (the number is the limit of that execution). State `failed`. |
| `The execution took longer than its time limit of 5 minutes (Settings > Personal > Execution)` | The time limit was reached. State `failed`. |
| `Internal error` | Something unexpected broke inside the application. State `failed`. |

A note can also be a text a guard or a node chose. The list shows long notes in one line; hover the cell for the whole text.

## The outcome of a step and the marks in the flow

A **step** has an outcome: `pass` (shown **Passed**) or `fail` (**Failed**), and the port it left by (**On Pass**, **On Fail** or **Next**). In the picture of the flow, each node has one of these marks:

| Mark | Meaning |
|------|---------|
| **Passed** | The node ran and passed. |
| **Failed** | The node ran and failed. |
| **Running** | The node is working now. |
| **Stopped here** | The run was stopped while this node worked. |
| **Skipped** | The node lies in front of the place where the run started (the start named a later stage or action), so it counts as done and did not run. |
| **Not run** | The run never reached the node. |

## States that do not exist

- There is **no paused state** and no button to pause and resume an execution. A guard that "pauses" a run ends it as `stopped` with its reason as the note; you start the card again.
- There is **no state for waiting for a person**. A node that asks a question ([The Artifact node and the comments of a card](node-artifact.md)) ends its run as an ordinary finished run; your answer starts a **new** execution that goes on after the node.
- There is no separate state `interrupted`. A restart ends the run as `stopped` with the note `Interrupted by restart`; the application also marks it as ended by the system ([Live updates and monitoring](executions-monitoring.md)).

## Related pages

- [The list of executions](executions-list.md) and [The page of one execution](executions-detail.md).
- [Failures and their kinds](execution-nodes-failures.md): the keyword a failed step carries.
