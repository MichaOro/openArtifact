---
id: pipelines-order
title: The way through a pipeline
summary: In what order the stages and the actions of a pipeline run, what decides the first action of a stage, what happens when an action fails, and the limits of one execution.
order: 540
since: 0.1.0
tags: [order, stages, actions, on pass, on error, loop, first action, failure, steps, limits, if, switch, branch]
---

# The way through a pipeline

A pipeline does not run "everything on the canvas". It follows connections, one after the other, from the Trigger on. This page explains the path, and what you see when it goes wrong. The nodes themselves are described in [The nodes of a pipeline](pipelines-nodes.md).

## The line of the pipeline

The run starts at the **Trigger** and follows its **Next** connection to the first **Stage** (or **Pipeline** node), then the **Next** of that one, and so on until it reaches a **Complete**, a node with no further connection, or a node it has already visited. The nodes on that path are the **line** of the pipeline. A stage the line does not reach, however many nodes lead from it, is part of the draft but not of the pipeline: it never runs, the check before publishing warns about it, and a start at its stage is refused with "That stage is not part of the pipeline".

Every output has one connection. Drawing a second connection from the same output replaces the first.

A pipeline whose Trigger leads nowhere cannot be started: the start is refused with "The pipeline has no stages from its trigger on".

The line ends after its last entry. The run does not need a connection to the Complete to finish: when the last stage is done, the run is `done`.

## An If or a Switch between the stages

An **If** or a **Switch** can stand on the line between two stages. It works out its conditions or rules with the values the stages before it made (for example `${node:ACTION.data.classification}`), records a step that names the output it left by, and the line goes on with the node that output is connected to: a stage, a Pipeline node, another If or Switch, or the Complete. Only that way runs.

- **The stages of the other ways** are marked `skipped` in the stage list of the run (`stages`); the stages that ran are `passed`. A run that ends as `done` has none left as `pending`.
- **The place of the run** (`stage_id`, the stage name on the card) is the last stage it was in. An If or a Switch is never the place of a run: the card keeps the stage before it. A start with no stage chosen begins at the Trigger, and when an If or a Switch follows the Trigger, it decides which stage the run begins in.
- **An output that is taken and has no connection** ends the run as `failed` with `"NAME": the port "Else" has no connection`. The stage before the node stays `passed`; the stages that were not reached stay `pending`.
- **A Switch with no rule that holds and the fallback None** ends the run as `done` at the Switch. The stages behind it are `skipped`; the note of the run says `"NAME": no rule held and the fallback is None, so the run ends here`.
- **Two ways to the same node.** Two outputs (or two stages) may lead to the same stage. The stage runs once, whichever way the run took, and nothing waits for the other way; the check before publishing warns about it, because a later reference to an action of the way that was not taken does not work. Every way may end at the **Complete**; the check does not warn about that.
- **A loop.** An output may lead back to a stage the line has already passed, so the run goes round until the node decides otherwise. A stage that runs twice keeps **one** row in the stage list: it is `running` each time it is entered and `passed` when it is left. The step limit (below) ends a loop that does not end. The check before publishing says in its notes that the pipeline has a loop; it is no error.
- **A start behind the node.** A start at a stage that an If or a Switch leads to is a start at that stage: the node does not run. The stages the run cannot reach from there are marked as before the start (`passed` when they passed in the run before, else `skipped`).

## A Timer between the stages

A **Timer** can stand on the line between two stages too. It waits its **Seconds** (1 to 86400) and the line goes on with the node its **Next** is connected to: a stage, a Pipeline node, an If, a Switch, another Timer or the Complete. It is not a way out like an If: it decides nothing, so a way round that only a Timer lies on is no loop, and the run stops where the line comes back to a stage it has run.

- **Next without a connection** is an open end: the run ends as `done` there, as it does at a stage whose End has no connection. It does not fail like an output of an If or a Switch.
- **The place of the run** is the stage before the Timer: the card keeps showing it during the wait. The step of the Timer says `Waited 5 s` and spans the wait.
- **The wait counts** for the time limit of the run. A stop (also the emergency stop) ends it at once. A restart of the application interrupts a run that waits: the wait is not kept. A dry run does not wait and says how long it would have (`Dry run: would have waited 5 s`).
- **A Timer as the first node** after the Trigger makes the run begin at the Trigger, as an If does.

## Inside a stage

A stage holds actions. When the line reaches a stage, the run does the following:

1. **Pick the first action.** It is the action the **First action** port of the stage is connected to. When that port has no connection, it is the action that stands furthest to the left in the stage (and, between two at the same distance, the one higher up).
2. **Run the action.** It runs its action definition (see [The nodes of a pipeline](pipelines-nodes.md)). An action without a definition passes at once and leaves no step.
3. **Follow the result.** When the action passes, the run follows **On Pass**. When it fails, the setting **If the action fails** decides (see below).
4. **Repeat** with the action the connection leads to. When the connection leads to the **End** of the stage, the stage is done and the run goes on with the stage's **Next**.

An **If** or a **Switch** may stand between the actions ([The nodes of a pipeline](pipelines-nodes.md)). When the run reaches one, it works out the conditions or rules, records a step that names the output it left by, and follows the connection of that output: to another action, to another If or Switch of the stage, or to the **End**. An output with no connection ends the run as failed with `"NAME": the port "Not pass" has no connection`. A Switch with no matching rule and the fallback **None** ends the stage as passed, and the run goes on with its **Next**. If the node cannot decide (a condition that cannot be read), the setting **If the node fails** of the node decides in the same way as for an action: **Stop the run**, or **Error output** that leads on through **On Fail**.

A **Timer** may stand between the actions too. The run waits its **Seconds**, records a step (`Waited 5 s`) and follows **Next**: to another action, to an If, a Switch or a Timer of the stage, or to the **End**. **Next** without a connection is an open end: the stage ends as passed and the run goes on after it. Unlike an action's **On Pass**, it may stay unconnected.

So the order inside a stage is the order of the connections, not the order on the canvas. An action that no connection reaches never runs. An action may lead back to an earlier action of the same stage: the run then enters the stage again, and goes round until something leaves the loop or the limit of steps (below) ends the run.

An action whose **On Pass** has no connection ends the run as failed with `"NAME" has no On Pass connection`, where NAME is the name of the action definition. Connect it to the next action or to the End of the stage.

## What a reference may read

A node's settings are filled in when it starts, so a reference reads only what ran **before** it in this run; a later node fails it with `node "NAME" has not run yet` (an optional input takes its default). A run that starts at a later stage or action does not run the earlier ones, so nothing they would make is there. The **Mapping** tab judges data only and marks neither. The check before publishing warns when the node a reference names is in front of the reading node on **no** path. It does not know which way was taken, and, as it is built, it is silent about a node that comes later in the **same stage**; one of a later stage is reported.

## When an action fails

The setting **If the action fails** of the action says what a failure means:

| Value | What happens |
|-------|--------------|
| **Stop the run** (default) | The run ends as `failed` with `"NAME" failed: REASON`, where REASON is the reason of the node that failed. |
| **Continue** | The run goes on through **On Pass**. The failure is kept as the data of the action (its field `error`), so a later node can look at it. |
| **Error output** | The run goes on through **On Error**, which appears on the action only with this value. The failure is kept as data in the same way. |

With **Error output** and no connection at **On Error**, the failure is not caught and the run ends as `failed` like **Stop the run**.

**Retry on fail** (Max. tries and Wait between tries) runs the action again before the failure counts. When all tries fail, the reason says "(after N tries)".

## Example: two stages and a rescue

The first stage `Prepare` greets and then shouts; the second stage `Finish` signs. The three action definitions are small Edit Fields definitions:

```text example=greet
Trigger.out -> Hello.in
Hello.pass -> Output.pass
```

```text setting=greet.Hello.fields
message = Hello from ${card.title}
```

```text example=shout
Trigger.out -> Loud.in
Loud.pass -> Output.pass
```

```text setting=shout.Loud.fields
loud = ${var.message}!
```

```text example=sign
Trigger.out -> Mark.in
Mark.pass -> Output.pass
```

```text setting=sign.Mark.fields
signed = ${var.loud} - done
```

The pipeline is drawn like this. The action `Greet` runs the definition `greet` and so on; the names on the left of the dot are the names of the stages and of the action definitions:

```text example=walk
Trigger.out -> Prepare.start
Prepare.start -> Greet.in
Greet.pass -> Shout.in
Shout.pass -> Prepare.end
Prepare.end -> Finish.start
Finish.start -> Sign.in
Sign.pass -> Finish.end
Finish.end -> Complete.in
```

Started on the card `Release notes`, the steps run in this order, and variables set by one action are there for the next:

```text expected=walk step=Hello
{"message":"Hello from Release notes"}
```

```text expected=walk step=Loud
{"loud":"Hello from Release notes!"}
```

```text expected=walk step=Mark
{"signed":"Hello from Release notes! - done"}
```

Now an action that can fail. The definition `Risky` reads a variable nobody set; the definition `Rescue` makes a value:

```text example=risky
Trigger.out -> Check.in
Check.pass -> Output.pass
```

```text setting=risky.Check.fields
x = ${var.missing}
```

```text example=recover
Trigger.out -> Recover.in
Recover.pass -> Output.pass
```

```text setting=recover.Recover.fields
recovered = yes
```

In the pipeline the setting **If the action fails** of `Risky` is **Error output** (stored as `error_output`), and **On Error** leads to the action `Rescue`:

```text example=rescue
Trigger.out -> Work.start
Work.start -> Risky.in
Risky.pass -> Work.end
Risky.error -> Rescue.in
Rescue.pass -> Work.end
Work.end -> Complete.in
```

```text setting=rescue.Risky.on_failure
error_output
```

The step `Check` fails with this reason and the run carries on:

```text expected-error=rescue step=Check
Field 'x': ${var.missing}: variable 'missing' is not set
```

```text expected=rescue step=Recover
{"recovered":"yes"}
```

The run ends `done`; the execution shows the failed step and the rescue.

## Limits

- **Steps per execution.** Actions, the nodes inside them and the If and Switch nodes (of a stage and between the stages) count against one limit, 1,000 by default, so that a loop that never ends fails instead of running for ever. The run then ends with `The pipeline does not come to an end: more than N steps (Settings > Personal > Execution)`. The limit can be set from 10 to 100,000 in **Settings > Personal > Execution**; a changed value affects the executions that start afterwards.
- **Time.** By default an execution has no time limit; the same settings page can give one.
- **One run per card.** A card is processed by one run at a time; a second start is refused with "The artifact is already being processed". See [Starting a pipeline](pipelines-starting.md).
- **Nesting.** Pipelines that call each other through Pipeline nodes form a chain of at most 5, the outer one included.

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| `"NAME" has no On Pass connection` | The action's On Pass leads nowhere. Connect it to the next action or to the End of the stage. |
| `"NAME" failed: ...` | The action failed and **If the action fails** is **Stop the run**. Open the failed step: its reason says why. |
| The run is `done` but an action did not run | No connection reaches it, or the stage is not on the line, or the action has no definition, or the If or Switch before its stage took another way. |
| `"NAME": the port "Not pass" has no connection` | An If or a Switch left by an output that leads nowhere. Connect that output to an action or to the End of the stage when the node is in a stage, or to a stage, a Pipeline node or the Complete when it is between the stages. |
| `The pipeline does not come to an end: more than 1000 steps ...` | A loop has no way out. Add the connection that leaves it, or raise the limit in the settings if the loop is meant. |
| "The pipeline has no stages from its trigger on" | The Trigger is not connected to a stage. |

## Related pages

- [Starting a pipeline](pipelines-starting.md): how a run begins and what it freezes.
- [Variables and references](variables-and-references.md): how a node reads what an earlier node made.
