---
id: execution-trace-find
title: Following a failure
summary: A walk through a failed run from the list of executions to the reason, using the note, the failure bar, the node, the path and the context, with a built example, and what to do when the trace does not show the cause.
order: 1850
since: 0.1.0
tags: [failure, debugging, trace, walk-through, steps, context, reason, example]
---

# Following a failure

A failed run is not a mystery: it left a trace, and the trace is read in a fixed order, from the whole to the single node. This page walks through one failure from the first look to the fix. The example is small on purpose; the way of reading is the same for a run of fifty nodes.

## The example

A pipeline has two stages, each with one action. The action **Collect** sets a variable `who`:

```text example=find-collect
Trigger.out -> Who.in
Who.pass -> Output.pass
```

```text setting=find-collect.Who.fields
who = Ada
```

The action **Compose** should greet the person. Its author wrote `whom` where the variable is called `who`:

```text example=find-compose
Trigger.out -> Hello.in
Hello.pass -> Output.pass
```

```text setting=find-compose.Hello.fields
msg = Hello ${var.whom}
```

The pipeline is started on a card **Write the release notes**.

## Step 1: the list

Open **Executions** ([The list of executions](executions-list.md)). The tile **Failed in the last 24 h** says `1`. Press it: the list shows only the failures of the last day. The row has the chip **Failed**, the card, the pipeline, and a **Note** that names the action and the reason. The reason is that of the failed step **Hello**:

```text expected-error=find-compose step=Hello
Field 'msg': ${var.whom}: variable 'whom' is not set
```

The row says `"Compose" failed: Field 'msg': ${var.whom}: variable 'whom' is not set` and `5` in **Steps**. Already the note names the action (`Compose`) and what is missing (`whom`). For many failures this is the whole answer.

## Step 2: the flow

Press the number of the execution. The header shows the chip **Failed** and a bar with `The run failed: ...` and the same text. A text longer than 100 characters would be a short line with **Show error**.

The canvas shows the pipeline: **Stage 1** passed, **Stage 2** is marked **Failed**. Enter the stage and the action (**Enter**, or the button **Open ...**): the node **Hello** has the mark **Failed** and under it `This step failed.` with the reason. The mark tells you **where**; the reason tells you **why**.

## Step 3: the path and the step

The register **Overview** lists the **Path** in the order the nodes ran: the Trigger, **Who** and Output of the first action, then the Trigger and **Hello** of the second. The five steps are `seq` 1 to 5. Select **Hello**: **Details** shows `Port: On Fail`, the **Reason**, and the **Data** with `data.error.message` and `node`. The flag on the step reads `Error kind: invalid_input`: a reference or an input that cannot be resolved ([Failures and their kinds](execution-nodes-failures.md)).

## Step 4: the context

Open the register **Context**. It holds the variables of the run at its end: `who` with the value `Ada`, and the result of **Who**. There is no `whom`. That is the answer: the node asked for a variable that was never made, and the context shows the one that was.

If the context had **no** variable at all, the earlier node would be the one to look at: select it in the path and read its output.

## Step 5: fix and start again

Correct the setting of **Hello**:

```text example=find-fixed
Trigger.out -> Hello.in
Hello.pass -> Output.pass
```

```text setting=find-fixed.Hello.fields
msg = Hello ${var.who}
```

Press **Start processing** on the card again ([Starting a pipeline](pipelines-starting.md)). A rerun runs the **published** version, so rerun only after you published. The new execution is `done`; the step **Hello** made:

```text expected=find-fixed step=Hello
{"msg":"Hello Ada"}
```

The first execution stays in the list as it was: the failed one and the done one side by side, with their steps, until the retention rules remove them ([What is kept and for how long](executions-retention.md)).

## When the trace does not show the cause

| What you see | Where to look next |
|--------------|--------------------|
| The reason is empty and the note says `stopped` | Somebody stopped it. The activity of the card and the notification tell when ([The activity of a card and the change log of a definition](execution-trace-activity.md)). |
| `Interrupted by restart` | The application restarted; rerun ([Live updates and monitoring](executions-monitoring.md)). |
| The step failed but the reason is a long text | **Show error** opens the whole text; **Copy** copies it. |
| An agent answered badly | The register **Trace** of its node: read the **User prompt** and the rounds ([The rounds of an agent in the trace](execution-trace-rounds.md)). |
| The node passed but the value is wrong | Open its **Output** and **Data** and compare with what the next node read ([Variables and references](variables-and-references.md)). |
| Nothing ran and the run is `done` | An action without a definition passes at once and leaves no step ([Getting started](getting-started.md), "When it does not work"). |
| It worked yesterday | Open **Changes** of the pipeline and the action and see who changed what since. |

## Related pages

- [Reading the steps of an execution](execution-trace-steps.md).
- [When a node or an action fails](actions-failures.md).
