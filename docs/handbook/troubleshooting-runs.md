---
id: troubleshooting-runs
title: A run fails, stops or hangs
summary: What to do when a run ends failed, ends stopped, is interrupted, takes very long or seems to hang, with the notes of an execution, the causes in order and the page that has the cure.
order: 2430
since: 0.1.0
tags: [troubleshooting, run, failed, stopped, interrupted, hang, slow, limit, time limit, steps]
---

# A run fails, stops or hangs

A run has begun; this page is for what happens next. Start with the state of the execution and its **Note** ([The states of an execution](executions-states.md)), then find the row below. To read a failed step, see [Diagnosing a problem](troubleshooting-diagnose.md).

## The run ends `failed`

The note reads `"NAME" failed: REASON`: the action `NAME` failed, and the reason is that of its failed step. Open the flow, enter the action, and select the node with the mark **Failed**. The causes, in the order in which they are found most often:

1. **A reference or a setting cannot be used** (kind `invalid_input`). The reason names the setting and the reference, for example `Field 'a': ${var.token}: variable 'token' is not set`. Go to [A value is empty, wrong or missing](troubleshooting-data.md).
2. **A call to the outside failed** (kinds `permission_denied`, `not_found`, `refused`, `unavailable`, `timeout`). Go to [A call to the outside fails](troubleshooting-connections.md).
3. **An agent failed.** Go to [An agent does not do what it should](troubleshooting-agents.md).
4. **A command or script failed** (kind `script_failed`): `Exit code 3`, a reason the script gave, or `Timeout after 1 s`. Read the output of the step ([Execute Command](node-code.md)).
5. **The path ended at a node with nothing connected.** The note is `"Greet" failed: ` followed by the output of the last node, with no reason of its own. A **dead end** is a port that has no connection. Connect it, or connect the node to the Output ([Typical mistakes and limits of actions](actions-mistakes.md)).
6. **The action passed, but nothing follows it.** The reason is `"Greet" has no On Pass connection`: connect the **On Pass** of the action to the end of the stage ([The way through a pipeline](pipelines-order.md)).
7. **A Pipeline node has no pipeline.** The reason is `"NAME" has no pipeline chosen`: choose one in **Calls** ([The nodes of a pipeline](pipelines-nodes.md)).

When you want a failure to be handled instead of ending the run, set **If the node fails** to **Continue** or **Error output**, or **Retry on fail** for a service that is only sometimes down ([When a node or an action fails](actions-failures.md)).

## The run ends `failed` at a limit

| Note | Cause | Cure |
|------|-------|------|
| `The pipeline does not come to an end: more than 1000 steps (Settings > Personal > Execution)` | A loop without an exit, or a pipeline that is meant to be long. Every node of every action counts. | Fix the loop (a Repeat that has a connection at **Limit reached**, a connection that leads back by mistake). Raise **Steps per execution** only for a long pipeline. |
| `The execution took longer than its time limit of 5 minutes (Settings > Personal > Execution)` | The personal setting **Time limit per execution** is set and the run needed more. | Set it to 0 (no limit) or to a larger number; the new value counts for the next start. |
| A list node fails with `limit reached` | More items than **Items per list**. A list is never cut quietly. | Work in pieces, or raise the setting ([The queue and the limits of a run](executions-queue.md)). |

The number in the note is the limit that execution started with. The settings are frozen at the start.

## The run ends `stopped`

`stopped` is not a failure of a node. The **Note** says who ended it:

| Note | What happened | What to do |
|------|---------------|------------|
| `stopped` | Someone pressed **Stop processing** or the stop button of the row. | Start again if it was by mistake. |
| `EMERGENCY STOP` | The emergency stop of the instance aborted it. | Switch it off, then rerun ([Stop, rerun and delete](executions-control.md)). |
| `Interrupted by restart` | The application was restarted while the run worked. | Rerun it. A wait does not continue after a restart ([Live updates and monitoring](executions-monitoring.md)). |
| A text of a guard | A guard that "pauses" a run ends it as `stopped` with its reason as the note. | Read the guard ([Guard messages and limits](guards-mistakes.md)); the run is not continued, the card is started again. |
| `Cancelled while queued` / `Cancelled while waiting` | The start was cancelled before it began or before its next agent action. | Start again. |

An execution that the system ended shows a window with **Rerun** ([Live updates and monitoring](executions-monitoring.md)). `Internal error` is a `failed` run for which the application itself broke: rerun it, and if it repeats, collect what [Diagnosing a problem](troubleshooting-diagnose.md) lists.

## The run seems to hang

A run that is `running` and shows no progress is waiting for something. Open its flow: the node with the mark **Running** is where it waits.

| The node that runs | What it waits for | Limit |
|--------------------|-------------------|-------|
| Timer | The number of seconds you set | 1 to 86400 seconds; **Stop processing** ends it |
| HTTP request, GitHub, Postgres | The answer of the service | **Timeout (seconds)**, 1 to 120, 30 by default |
| Execute Command | The command | **Timeout (seconds)**, 1 to 600, 30 by default |
| Agent | The model, the tools, the next round | **Request timeout**, **Retries** with waits of 3 to 60 seconds, **Time limit** of the node ([When a request fails](llm-providers-errors.md)) |
| Any node with **Retry on fail** | The wait between tries | Up to 30 minutes of waiting for one node |
| A For Each or Repeat | Every round of its branch | Items per list, Rounds per Repeat |
| (the run is `waiting`) | A place in the weighted quota before the next agent action | [The queue and the limits of a run](executions-queue.md) |

If the wait is longer than you want, press **Stop processing**; the steps already done stay. Then lower the limit of that node, or set **Time limit per execution** to stop any run that lasts too long.

## The run lasts too long

A run that finishes but takes longer than expected has one of these causes:

- **A retry**: a node that fails and is tried again waits between the tries. The step shows how many tries it took ([When a node or an action fails](actions-failures.md)).
- **A slow model**: an agent makes one request for every round. Look at the register **Trace** for the number of rounds and the duration of each.
- **A long loop**: a For Each over many items runs the whole branch for each one.
- **A Timer** in the path.
- **A queue before it began.** The time a start waited does not count for the run, but you see it in the list.

The header of the execution shows its **Duration**, and the steps are read in [Reading the steps of an execution](execution-trace-steps.md).

## Related pages

- [Messages and limits of executions](executions-mistakes.md): the full table of notes and numbers.
- [Index of messages](troubleshooting-messages.md).
