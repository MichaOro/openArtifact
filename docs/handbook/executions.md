---
id: executions
title: Executions and monitoring
summary: What an execution is, the pages of this chapter about the list of executions, their states, the detail page, stopping, rerunning and deleting, the queue, retention and live monitoring, and where to look first.
order: 1700
since: 0.1.0
tags: [execution, executions, history, monitoring, state, queue, retention, chapter]
---

# Executions and monitoring

Every start of a pipeline on a card leaves an **execution**: the record of what happened. This chapter is about reading that record and about the few things you can do with it: stop a running execution, rerun a finished one, delete one, and decide how many are kept. [Starting a pipeline](pipelines-starting.md) explains how a start is made; this chapter starts where it ends.

## The words of this chapter

| Word | What it is |
|------|-----------|
| Execution | The record of one start of a card in a pipeline: its state, its time, who started it, a note and its steps. It stays after the run is over. |
| Run | The card's current way through its pipeline. A card has at most one run, and a run belongs to one execution at a time. |
| Step | One node that the engine executed, with its outcome, output and reason. The first node of every action, its Trigger, is a step too. |
| State | The status of an execution: `queued`, `waiting`, `running`, `done`, `failed` or `stopped`. |
| Note | A short text on the execution that says why it ended, or where it stands in the queue. |
| Flow | The read-only picture of one execution: the pipeline as it was frozen at the start, with what happened at each node. |
| Retention | The rules and limits that delete old executions. |

## The pages of this chapter

- [The list of executions](executions-list.md): the page **Executions** with its counters, columns, search, filters and paging.
- [The states of an execution](executions-states.md): what each state means, what a step outcome is, and which states do not exist.
- [The page of one execution](executions-detail.md): header, flow, errors at the node, the path, outputs and files.
- [Stop, rerun and delete](executions-control.md): what you can do with an execution, and the emergency stop.
- [The queue and the limits of a run](executions-queue.md): parallel executions, the quota, steps and time per execution.
- [What is kept and for how long](executions-retention.md): the number kept per card, retention rules and data storage.
- [Live updates and monitoring](executions-monitoring.md): what updates by itself, notifications, executions the system ended, and the API.
- [Messages and limits of executions](executions-mistakes.md): the exact messages with their cures, and the numbers.

The trace of an execution, the activity of a card and the change log of a definition are in the next chapter, [Execution trace and activity](execution-trace.md).

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Find the execution that failed, whatever the card | [The list of executions](executions-list.md), sections "Filters" and "Search" |
| Know what `waiting` or `stopped` means | [The states of an execution](executions-states.md) |
| Find out why a run failed | [The page of one execution](executions-detail.md), sections "The error at the node" and "The path" |
| Read the whole text of a long error | [The page of one execution](executions-detail.md), section "The error at the node" |
| Stop a run, or all runs | [Stop, rerun and delete](executions-control.md) |
| Run an execution again | [Stop, rerun and delete](executions-control.md), section "Rerun" |
| Understand why my start is queued | [The queue and the limits of a run](executions-queue.md) |
| Raise the number of steps an execution may take | [The queue and the limits of a run](executions-queue.md), section "Limits of one execution" |
| Keep fewer or more executions | [What is kept and for how long](executions-retention.md) |
| See executions that the application ended after a restart | [Live updates and monitoring](executions-monitoring.md), section "Executions the system ended" |
| Look up a message | [Messages and limits of executions](executions-mistakes.md) |
