---
id: guards-basics
title: What a guard is
summary: What a guard watches (pipeline, stage, action, action definition, node), when it can fire, how the library, attaching and the shield work, and a first complete guard that pauses a loop.
order: 1610
since: 0.1.0
tags: [guard, scope, event, library, attach, shield, draft, published]
---

# What a guard is

A **guard** watches a part of a pipeline while a run goes through it. It counts what happens there, tests a **condition** now and then, and when the condition holds it **fires**: it pauses the run, aborts it, asks you, tells you, or runs a small action of its own. A guard is not a node of the canvas. The run does not wait for it, except at an **event** (below), and it does nothing while nothing runs.

Use a guard for the questions you would otherwise ask by watching: "has this loop gone round too often?", "has nothing happened for 15 minutes?", "did this agent call the same tool ten times?". For a check that belongs to the flow itself, such as "is the answer empty?", use an **If** node: see [Execution nodes](execution-nodes.md).

A guard never starts a pipeline. It can only act on the run it watches.

## The library and the places

A guard has two parts.

- The **definition** lives in the **library**, the page **Guards** (under **Pipeline**, next to **Actions**). It holds the trigger, the condition and the consequence. There is one definition for all the places that use it, so a change reaches all of them.
- An **attachment** puts the definition on one place. You can switch an attachment on or off, and detach it, on its own.

A guard definition can be attached at most 100 times to one pipeline or action definition, and the library holds at most 1,000 definitions.

## What a guard can watch

| Scope | Where it is attached | It is active |
|-------|----------------------|--------------|
| **Pipeline** | the whole pipeline | from the trigger until the run is done (a called pipeline: until it returns) |
| **Stage** | one stage | from before its first action starts, and again every time a loop brings the run back to the entry of the stage, until the run leaves the stage |
| **Action** | one action of a stage | from before it runs until it has ended by **On Pass** or **On Error** |
| **Action definition** | a whole action definition, in the action editor | every time an action that runs this definition is active, in every pipeline that uses it |
| **Node** | one execution node of an action definition | before the node runs, every time a loop brings the run back to it, until it ended |

A guard watches only while its scope is active. A guard cannot watch a guard. A node can be watched when it runs as a step: the trigger, the output and the tool nodes cannot be.

## Events and intervals

A guard fires in one of two ways, chosen in its **Trigger**.

**On an event.** The run waits for the guard at that moment, and goes on as the guard decides. The events are:

| Event | Shown as | Meaning |
|-------|----------|---------|
| `enter` | Entered (each round) | The scope is entered, and again each time a loop brings the run back to it. |
| `pass` | An action passed | An action in the scope ended by **On Pass**. |
| `error` | An action erred | An action in the scope ended by **On Error**. |
| `leave` | Left | The run leaves the scope. |
| `fail` | The run fails | The run fails while it is in the scope. The run fails whatever the guard says. |

**Every few seconds.** The guard looks at the scope at a fixed spacing while it is active. The running action keeps running meanwhile. If the guard pauses or aborts, the running node is stopped. See [How a guard works in a run](guards-runs.md).

## Attach a guard

You can attach a guard from the place itself. The same entries exist in the pipeline editor and in the action editor.

1. Open the pipeline in its editor. Press the `+` of the canvas and choose **Guard** to watch the pipeline. Press the `+` of a stage and choose **Guard** to watch the stage. Open the menu of an action and choose **Add guard** to watch the action. In the action editor the `+` of the canvas watches the whole definition, and the menu of a node watches that node.
2. The small window **Add a guard** opens. **Attach guard** (left) chooses one from the library: a field with a search by name, then **Attach**. It is disabled with the note "No other guard to attach." when every guard of the library is attached there already.
3. **New guard** (right) opens the guard editor for a new definition, and attaches it to that place when you save it.

Below the buttons, **Attached here** lists the guards of the place with their switch and an **x** that detaches. Detaching does not delete the definition. A guard whose action takes inputs also has **Inputs**, where this place fills them ([The guard editor](guards-editor.md#the-inputs-of-the-guards-action-where-it-is-attached)); the attach dialog shows the same rows as soon as you choose such a guard.

Deleting a stage or an action detaches the guards that were on it. The definitions stay.

## The shield

A place with at least one guard shows a **shield**: next to the `+` of the canvas for the pipeline, in the header of a stage, in the corner of an action or node. Its tooltip counts them ("2 guards configured"). A click opens the guards of that place with their switches. A guard that sits inside the definition of an action is shown on the card of the action in the pipeline, with the line "This guard belongs to the action ... and watches it in every pipeline that uses it", but it can be switched off and detached only in the action editor.

## Draft and published

A new guard is a **draft** and watches **nothing** until you publish it. You can attach it before. The window says "Not published yet: it watches nothing until it is published." Saving changes the draft only. **Publish** makes a numbered version, and runs that start from then on use it. A run that already goes on keeps the version it started with. Switching an attachment off acts at once, also on running runs. The details are on [The guard editor](guards-editor.md).

## A first guard

A loop that never ends is the first thing to guard against. This guard pauses a run in the stage on its fifth round:

```json guard=round-limit
{
  "name": "Round limit",
  "description": "Pauses the run when the stage is entered for the fifth time.",
  "trigger": {"type": "event", "events": ["enter"]},
  "when": {
    "type": "group",
    "mode": "all",
    "items": [{"type": "condition", "field": "runs", "op": "at_least", "value": 5}]
  },
  "consequence": "pause"
}
```

In the editor this is: **Trigger** On an event, **Events** Entered (each round); **Condition** Rounds of the scope is at least 5; **Consequence** Pause the run. Publish it and attach it to the stage that loops.

When a run goes round that stage, the fifth entry fires the guard. The execution ends as `stopped` with the note:

```text result=round-limit-note
Paused by guard Round limit fired at Stage 1: round 5
```

The history of the card shows one entry with a shield for the firing (see [How a guard works in a run](guards-runs.md)). The card keeps its place; how to start it again is in [Starting a pipeline](pipelines-starting.md).

Related: [The guard editor](guards-editor.md), [Conditions and facts](guards-conditions.md), [Consequences](guards-consequences.md), [Guard actions](actions-guard-actions.md).
