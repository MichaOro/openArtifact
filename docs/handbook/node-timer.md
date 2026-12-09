---
id: node-timer
title: Timer
summary: Wait a number of seconds before the run goes on, with the limits of the wait, what a dry run and a stop do, and when another node is better.
order: 850
since: 0.1.0
tags: [timer, wait, pause, seconds, flow]
---

# Timer

The **Timer** node (group Flow) waits for a number of seconds and then lets the run go on. It does nothing else: its result is empty, it never fails and it has no second output.

## When to use it

- Use a Timer to give something outside the run time before the next node asks for it: a service that needs a moment, or a rate limit you must not exceed.
- Put a Timer in the branch of a [Repeat](node-repeat.md) to wait between two rounds.
- Put a Timer in a pipeline to wait between two actions of a stage, or between two stages (see below).
- Do not use it to wait for a person or for another card: the Timer waits for time only, not for an event.
- Do not use it for waits of hours: the run holds its place, and a restart of the application ends it (see Limits).

## Settings, ports and result

<!-- node-reference: timer -->
Found in the + menu under Flow.

In a pipeline it goes in a stage or between stages.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Seconds | `seconds` | whole number, 1 to 86400 | 5 | Core | — |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | Next | `out` | always |

**Result**

- The node leaves an output and data that later nodes can refer to.
<!-- /node-reference -->

The Timer has no **If the node fails** and no **Retry on fail**, because it cannot fail. The caption of the card shows the wait, for example `5 s`.

## In a pipeline

A Timer may stand between the actions of a stage and on the line between the stages ([The nodes of a pipeline](pipelines-nodes.md)). It waits the same way as in an action and then follows its **Next**; it runs no definition and does no other work.

- **In a stage**, add it with the `+` in the header of the stage, connect an action's **On Pass** to its **Input** and **Next** to another action of the stage or to the **End** of the stage. **Next** without a connection is an open end: the stage ends as passed and the run goes on after it, as it does for a stage whose End has no connection. An action's **On Pass** without a connection still fails the run.
- **Between the stages**, add it with the `+` menu of the editor, connect the End of a stage to its **Input** and **Next** to the **Start** of a stage, a Pipeline node, an If, a Switch, another Timer or the Complete. **Next** without a connection ends the run as `done` there.
- The step of a Timer in a pipeline says `Waited 5 s` and spans the wait. A Timer between the stages is never the place of the run: the card still shows the stage before it.
- It holds no place in the weighted quota while it waits; a stop (also the emergency stop) ends the wait at once, and a restart of the application ends the run as interrupted.

The first node of a stage stays an action, a Timer cannot be moved between a stage and the line (it is made where it belongs), and a loop that only a Timer lies on is no loop: the run stops where the line comes back to a node it has run.

## What it waits for

The node waits for exactly the time of **Seconds**, counted from the moment the run reaches it, and then leaves by **Next**. Nothing else is waited for: no other node runs in the meantime, because a run follows one path at a time ([The action editor](actions-editor.md)). The step says how long it waited (`Waited 5 s`) and spans the wait.

## Step by step

1. Add a **Timer** from the group Flow and put it between two nodes: connect the node before it to **Input** and **Next** to the node after it.
2. Set **Seconds**, a whole number from 1 to 86400 (one day). The default is 5.

## Example: wait one second

The node **Wait** pauses the run for one second between two Edit Fields nodes. The second one runs after the pause, and the step of **Wait** takes at least that long.

```text example=timer-wait
Trigger.out -> First.in
First.pass -> Wait.in
Wait.out -> Second.in
Second.pass -> Output.pass
```

```text setting=timer-wait.First.fields
step = 1
```

```text setting=timer-wait.Second.fields
step = 2
```

```text expected=timer-wait step=Second
{"step":"2"}
```

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| The editor will not take 0 or 100000 | **Seconds** is from 1 to 86400. | Use a value in that range. For longer waits, start the run again later instead. |
| `The execution took longer than its time limit of 10 minutes (Settings > Personal > Execution)` | The time limit per execution is lower than the wait. | Shorten the wait or raise **Time limit per execution**; 0 means no limit, and it is 0 by default. |
| The run ends with `Interrupted by restart` | The application was restarted during the wait. | Start the run again: a wait does not continue after a restart. |

## Limits

| Limit | Value |
|-------|-------|
| Seconds | 1 to 86400 |
| Time limit per execution | **Settings > Personal > Execution**; 0 (the default) is no limit. The wait counts like any other time of the run. |
| Stop | A run that you stop ends during the wait. |
| Dry run | A dry run does not wait: the step says `Dry run: would have waited 5 s` and keeps the number of seconds in `data.skipped_seconds`. |

Related pages: [Repeat](node-repeat.md), [The action editor](actions-editor.md), [Typical mistakes and limits](actions-mistakes.md).
