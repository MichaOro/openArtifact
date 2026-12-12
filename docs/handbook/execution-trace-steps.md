---
id: execution-trace-steps
title: Reading the steps of an execution
summary: What a step of an execution holds field by field, the order and positions of steps, passes of loops, times and tries, the run context, an example of a failed step, and how to get all of it as data.
order: 1810
since: 0.1.0
tags: [step, trace, path, outcome, reason, error_kind, attempts, context, api, timing]
---

# Reading the steps of an execution

The record of what a run did is its **steps**. Every node the engine executed leaves one, in the order it ran. The steps are the trace of the run that you can always rely on: they exist for every node kind, they stay with the execution and they are written whether or not anything failed. You see them in the **Path** of the flow ([The page of one execution](executions-detail.md)) and in the tab **History** of the card, and as data through the interface.

## What a step holds

| Field | What it says |
|-------|--------------|
| `seq` | The number of the step in its execution, counted from 1. The Trigger of an action is a step too, so a run of one node has two steps. |
| `node_name`, `kind` | The name you gave the node and its kind (`set`, `script`, `http`, `agent`, `if`, ...). |
| `outcome` | `pass` or `fail`. Shown as **Passed** or **Failed**. |
| `port` | The connector the run left the node by: `pass` (**On Pass**), `fail` (**On Fail**) or `out` (**Next**); an If node leaves by `pass` (**Pass**) or `not_pass` (**Not pass**), a Switch by one of its cases or by `else` (**Else**). Shown as `Port: ...`. |
| `output` | The text the node made, up to the limit the step keeps. A cut output carries `output_truncated` and the line `Output cut at the limit of a step`. |
| `reason` | Why a node failed, in words that name the reference or the setting. Empty for a pass. Shown as `Reason: ...`. |
| `data` | The structured result as JSON. A failed step holds `data.error` with `message`, `mode` (what **If the node fails** said) and `node`. |
| `error_kind` | The keyword of a failure (`timeout`, `invalid_input`, ...), empty for a pass. It shows as a small flag, `Error kind: invalid_input` on hover. The list is in [Failures and their kinds](execution-nodes-failures.md). |
| `exit_code` | The exit code of a command or script, for nodes that have one. Shown as `Exit code: 1`. |
| `attempts` | How many tries the node took with **Retry on fail**. More than 1 shows `2 tries` and a block `Tried 2 times` with the reason of each failed try ([When a node or an action fails](actions-failures.md)). |
| `started_at`, `finished_at` | When the node began and ended. The page shows the difference as the time of the step (`3 s`, `1 min 4 s`). |
| `stage_name`, `action_name` | Where in the pipeline the node ran. |
| `depth`, `pipeline_id`, `definition_id` | Which graph it belongs to: `depth` 0 is the pipeline that was started, a larger number a pipeline it called. |
| `item_index`, `round` | The item of a For Each (`Item 2`) or the round of a Repeat (`Round 3`) the step ran for; empty outside a loop. |
| `detail` | What only the step itself shows: for an agent the prompts and rounds. It is loaded when you ask for the single step, not in lists. |

## Order, passes and called graphs

Steps are listed in the order they ran. A node that ran again (a loop, an error output that leads back, a For Each) has one step per pass, and the panel shows `Pass 2 of 3` with **Previous pass** and **Next pass**. The action node of a stage leaves no step of its own: the steps of the nodes of its definition are the steps of the run. An If, a Switch or a Timer between the actions of a stage is the exception: it leaves a step of its own, with `stage_name` set and no `action_name` or `definition_id`, and its `port` says the way the run took. Nodes of a pipeline that a Pipeline node called have a larger `depth`, and the flow opens the inside when you enter the node. The execution says `step_count`, the number of its steps. The limit of steps an execution may take is in [The queue and the limits of a run](executions-queue.md).

## Example: a failed step

An action `Greet` has two Edit Fields nodes. **Prepare** sets a variable `who`. **Greet** reads a variable `whom`, which nothing set:

```text example=steps
Trigger.out -> Prepare.in
Prepare.pass -> Greet.in
Greet.pass -> Output.pass
```

```text setting=steps.Prepare.fields
who = Ada
```

```text setting=steps.Greet.fields
msg = Hello ${var.whom}
```

The step **Prepare** passed and made:

```text expected=steps step=Prepare
{"who":"Ada"}
```

The step **Greet** failed. Its reason names what is missing:

```text expected-error=steps step=Greet
Field 'msg': ${var.whom}: variable 'whom' is not set
```

and keeps the failure as data:

```json expected-data=steps step=Greet
{"error": {"message": "Field 'msg': ${var.whom}: variable 'whom' is not set", "mode": "fail", "node": "Greet"}}
```

The step also carries `error_kind` `invalid_input`, `outcome` `fail` and `port` `fail`. The execution is `failed` with the note `"Greet" failed: Field 'msg': ${var.whom}: variable 'whom' is not set`; it has three steps: the Trigger, **Prepare** and **Greet**.

## The run context

The register **Context** shows the **Run context**: the variables the run holds and the latest result of every node that ran, with its output cut to 4 KiB (a reference in a setting reads the whole output, not this cut text). For the example it holds the variable `who` that **Prepare** made, and the result of **Prepare**. The whole context is at most 64 KiB; when it is full the oldest results lose their output first ([Variables, expressions and run context](expressions-context.md)). The context shows what the run knew at the end, which is what you need to see why a reference was empty.

## The same as data

All of this is available without the browser. `ID` is the id or the number of the card:

| Request | What it gives |
|---------|---------------|
| `GET /api/tasks/ID/executions` | The newest executions of the card, without steps. |
| `GET /api/tasks/ID/executions/EXECUTION` | One execution with **all** its steps in order and its context. |
| `GET /api/tasks/ID/executions/EXECUTION/steps/STEP` | One step whole, with its `detail`. |
| `GET /api/tasks/ID/executions/EXECUTION/flow` | The frozen graphs and the path (`visits`), without outputs unless `outputs=true`. |
| `GET /api/tasks/ID/executions/EXECUTION/position` | Where the execution is or ended, and which connections lead on. |
| `GET /api/tasks/ID/executions/EXECUTION/context` | The run context. |

The program interface has the same under `/api/v1/artifacts/ID/executions/...`.

## Limits

- A stored output is at most 960 Ki characters for one step and 1024 Ki characters for the whole execution by default (they follow the size of a value kept whole); a longer one is cut and says so ([What the trace keeps and hides](execution-trace-limits.md)).
- Steps live and die with their execution ([What is kept and for how long](executions-retention.md)).

## Related pages

- [Following a failure](execution-trace-find.md): the steps used to find a problem.
- [What the execution shows of an agent](agents-run.md).
