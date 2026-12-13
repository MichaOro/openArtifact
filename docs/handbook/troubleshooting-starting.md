---
id: troubleshooting-starting
title: The pipeline does not start
summary: What to do when the start button is grey or does nothing, when a start is refused, when a run stays queued and when a run begins but nothing seems to happen, each with its causes in order and the page that has the cure.
order: 2420
since: 0.1.0
tags: [troubleshooting, start, refused, queued, grey button, emergency stop, needed fields]
---

# The pipeline does not start

A pipeline never starts by itself: someone or something starts it on a card ([Starting a pipeline](pipelines-starting.md)). If you pressed **Start processing** and nothing ran, find your symptom below. Each one lists the causes in the order in which they are most likely, how to tell them apart, and the cure.

## The button is grey

The button **Start processing** is disabled when one of two things is true. Hold the pointer over it: the tooltip says which.

| Tooltip | Cause | Cure |
|---------|-------|------|
| `Choose a pipeline first` | The entries **Pipeline** and **Stage** of the card are not both set. | Choose a pipeline and a stage in the card window. With exactly one pipeline the entries are filled for you. |
| `Emergency stop is on: processing is stopped` | The emergency stop of the instance is on. Nothing starts until it is off. | Switch it off with **Switch emergency stop off** in the banner ([Stop, rerun and delete](executions-control.md)). |

If the card says `The pipelines could not be loaded.`, the list of pipelines was not read: reload the page. If there is no pipeline yet, make one ([Pipelines and the pipeline editor](pipelines.md)).

## The button looks ready but a click does nothing

The pipeline reads a field of the card that has no value. The button then does not react, and the entry **Needed fields** on the card names the field. Fill it in and start again. If the application still refuses it says:

`The start was refused: the card has no value for a field the pipeline needs. See Needed fields.`

Another case: the button says **Stop processing**. The card has a run already (it is locked), and a click stops that run instead of starting a new one.

## The start is refused with a message

A refused start answers at once and makes no execution. Find the message in the order of the check that the start makes:

| Message | Most likely cause | Cure |
|---------|-------------------|------|
| `Choose a pipeline first` | The card has no pipeline and the start (an API call, an MCP client) named none. | Name one, or choose one on the card. |
| `The emergency stop is on: pipeline processing is stopped. Switch it off to start executions.` | The emergency stop. | Switch it off. |
| `The artifact is already being processed` | The card has a run. | Wait for it, or press **Stop processing**. |
| `The artifact is already queued` | The card waits in the queue. | Stop the queued one in the list **Executions**. |
| `That stage is not part of the pipeline` / `That action is not in the stage` | The stage or action chosen on the card belongs to another pipeline or is not on its line. | Choose the entries again. |
| `The pipeline has no stages from its trigger on` | The Trigger is connected to no stage. | Connect it ([Connections and ports](graph-editor-connections.md)). |
| `The pipeline calls itself` / `Pipelines are nested too deeply` | A Pipeline node leads back, or the chain of called pipelines is longer than 5. | Choose another pipeline in **Calls**. |
| `inputs and version are for a dry run` | A real start was given inputs or a version. | Leave them out, or start a dry run. |

The whole table, with the messages for the other ways of starting, is in [Starting a pipeline](pipelines-starting.md). The emergency stop is in [Stop, rerun and delete](executions-control.md).

## The run stays queued

The card shows `Queued: position N. It starts by itself when a place is free.` and the execution has the chip **Queued**. A queued start is not an error: it waits for a place. The causes, in order:

1. **The limit of executions at the same time is reached.** The instance has a limit (shown read only at the bottom of **Settings > Personal**, tab **Execution**), and you can set a lower one with **Limit parallel executions**. Look at the list **Executions**: runs with the chip **Running** are using the places.
2. **Others wait before you.** The queue is first in, first out.
3. **The first action has an agent that does not fit the weighted quota.** The row says what it waits for.
4. **The queue does not move and nothing runs.** The weight of the agent is above the whole quota. The row then says `: more than the whole quota, it waits until the quota is raised`. Raise the quota or lower the weight in **Settings > Personal**, tab **General**, section **Weighted quota**.

Cure: wait, stop a run that is not needed, or raise your own limit. A queue is looked at every time an execution ends and every 30 seconds. See [The queue and the limits of a run](executions-queue.md). A queued execution can be cancelled: it ends as `stopped` with the note `Cancelled while queued`.

## The run began and nothing seems to have happened

The execution is `done`, and it has few or no steps. Look at the flow of the execution:

| What you see | Cause | Cure |
|--------------|-------|------|
| An action has no steps and passed at once | The action is not linked to an action definition. | Open the action in the pipeline and choose its definition ([Actions and action definitions](actions.md)). |
| The first stages are marked **Skipped** | The start named a later stage or action; the earlier ones count as done. | Start from the stage you want. |
| The run did what an older version did | You started before you published, or the start was queued and began later. A run uses the **published** version; the draft only while nothing is published. | Publish, then start again ([Draft, versions and publishing](pipelines-versions.md)). |
| The result is not what you expected, but nothing failed | A node set to **Continue** failed inside a run that is `done`. | Open the failed step ([Diagnosing a problem](troubleshooting-diagnose.md)). |

## Moving a card does not start anything

Moving a card into a lane never starts a pipeline: the rules of a lane can set a state, labels or a colour, move or archive cards, but they start nothing. There is also no clock, schedule or incoming call that starts a pipeline. Press **Start processing**, or call the start through the interface ([Starting a pipeline](pipelines-starting.md)).

## Related pages

- [A run fails, stops or hangs](troubleshooting-runs.md): the run started and then went wrong.
- [Index of messages](troubleshooting-messages.md).
