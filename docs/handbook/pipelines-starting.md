---
id: pipelines-starting
title: Starting a pipeline
summary: Every way a pipeline is started on a card, what happens at the start, which messages refuse a start and what to do, and what does not start a pipeline by itself.
order: 560
since: 0.1.0
tags: [start, run, start processing, api, mcp, rerun, queue, refused, stop, emergency stop]
---

# Starting a pipeline

A pipeline never runs by itself. It runs when someone or something **starts** it **on a card**: the start makes a **run** for the card and a new **execution** in its history. This page lists the ways to start, says what happens in the first moment and explains the messages that refuse a start. The first start is in [Getting started](getting-started.md); this page goes behind it.

## The ways to start

| Way | Who | Notes |
|-----|-----|-------|
| **Start processing** in the card window | You, in the browser | Uses the entries **Pipeline**, **Stage** and **Action** of the card. Recorded as started by `user`. |
| The REST interface (`POST /api/v1/artifacts/REF/run`) | A program with an access token | With no body it starts with what the card has chosen; a body names `pipeline_id`, `stage_id`, `action_id`. Recorded as `api`. |
| The MCP server (tool `start_processing`) | An MCP client | The same rules. Recorded as `mcp`. |
| The assistant (tool `start_pipeline`) | The assistant of the application | Only after you confirmed in the window, once per confirmation, and only a pipeline that has a published version. Recorded as `mcp`. |
| **Rerun** in the lists of executions and in the history of a card | You | Starts a new execution of the same card where the old one started, with the published version. See [Draft, versions and publishing](pipelines-versions.md). |
| The answer to a question | You | A run that asked "yes or no" with an Artifact node ends; your answer starts a new run. |
| An agent's board tools | An agent inside a run | An agent given the tool `start_processing` can start a pipeline on a card. Recorded as `system`. |

Things that do **not** start a pipeline: moving a card into a lane (the rules of a lane can set a state, labels, a colour and move or archive cards, but they do not start a pipeline), creating a card, a clock or a schedule (there is none), or an incoming call from another system (the product has no webhook). The **Trigger** of a pipeline is the place where its path begins, not a starter. The **Timer** node waits inside an action; it does not start anything.

## The choice at the start: pipeline, stage, action

A start needs a pipeline. It may also say a **stage** and an **action** to begin with; without them the run begins at the first stage and the first action of that stage, or at the Trigger when an If or a Switch follows it and decides where the run goes on (see [The way through a pipeline](pipelines-order.md)). Stages before the starting stage count as done; a stage that the line does not lead to from the starting stage (the other ways of an If or a Switch) is `passed` when it passed in the run before, else `skipped`.

In the card window the entries are filled with the card's last choice. A start by hand keeps its choice on the card, so the next start offers the same; a dry run and an answer to a question leave the choice alone. When the instance has exactly one pipeline the entries are filled for you.

A pipeline may also begin at a Pipeline node: the entry is then the called pipeline, and there is no action to choose.

## What happens at the start

1. **The admission.** The start is refused when the emergency stop is on, when the card is already processed or queued, when the card is archived or when the application is shutting down. When the number of executions at the same time reaches its limit, the start is not refused: it is **queued** (below).
2. **The pipeline is frozen.** The pipeline, the pipelines it calls, the action definitions its actions run and the agents and guards they use are copied into the execution, each in its published version (its draft where nothing is published). The limits of a run (**Settings > Personal > Execution**) are frozen too.
3. **The pipeline is checked** against the start: the line must have a stage, the chosen stage and action must belong to it, no pipeline may call itself, and a chain of pipelines that call each other holds at most 5 pipelines.
4. **The card is checked**: it must not be too large for a run, and the fields the pipeline needs must have values.
5. **The run begins.** The card is locked while it runs (see [Board and cards](board-and-cards.md)), the card remembers the target, and the execution gets its number. The answer of the start is the run with the status `running`.

The details of what a run looks like while it works are in the chapters about executions.

## Queued starts

An operator can limit how many executions run at the same time, and a user can limit parallel executions in the settings. When the limit is reached, or others already wait, a real start is not refused: it becomes an execution with the status `queued` and a place in the queue. The REST interface answers `202` instead of `201`. The queued starts begin one after the other, first in first out. Nothing is frozen for a queued start: the pipeline and the card are read when it begins. A queued card cannot be started again ("The artifact is already queued"); **Stop processing** cancels the queued start. A dry run is never queued.

## Messages that refuse a start

| Message | Cause and cure |
|---------|----------------|
| `Choose a pipeline first` | The card has no pipeline and the start named none. Choose one. |
| `That pipeline does not exist` | The id is not that of a pipeline (an action definition is not one). |
| `That stage is not part of the pipeline` | The stage is not on the line of the pipeline. Connect it or choose another. |
| `That action is not in the stage` | The action belongs to another stage. |
| `The pipeline has no stages from its trigger on` | The Trigger leads to no stage. Connect it. |
| `The pipeline calls itself` / `Pipelines are nested too deeply` | A Pipeline node leads back, or the chain of called pipelines is longer than 5. |
| `The artifact is already being processed` | The card has a run. Wait, or **Stop processing**. |
| `The artifact is already queued` | The card waits in the queue already. |
| `The emergency stop is on: pipeline processing is stopped. Switch it off to start executions.` | The emergency stop. Nothing starts until it is switched off. |
| `archived` | The card is in the archive. Take it out first. |
| The start was refused: the card has no value for a field the pipeline needs | An external agent needs a repository field of the card. See [Getting started](getting-started.md). |
| `inputs and version are for a dry run` | A real start was given inputs or a version. Those belong to a dry run. |

A failure *after* a start is a run that ends `failed`, not a refusal; its reason is on the step, for example `"NAME" has no pipeline chosen` for a Pipeline node without a pipeline.

## Stop

**Stop processing** (the button changes its label while a run works) stops the run. The card keeps its stage and action. A queued start is cancelled and its execution ends as `stopped` with the note "Cancelled while queued". The emergency stop aborts every running execution at once and refuses new starts.

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| The button is grey | The entries Pipeline and Stage are not both set. |
| The card did what an older version did | You started before you published, or the start was queued and began later with the version that was published when it began. |
| Nothing happens when I move the card | Moving a card never starts a pipeline. Press **Start processing**. |

## Limits

- One run per card at a time; a card with a run is locked.
- Pipelines that call each other: a chain of 5, the outer one included.
- The number of executions at the same time and the steps of one execution are set in the settings (see [The way through a pipeline](pipelines-order.md)).

## Related pages

- [Dry run and observe mode](pipelines-dry-run.md): a start that writes nothing.
- [Board and cards](board-and-cards.md): the card lock.
