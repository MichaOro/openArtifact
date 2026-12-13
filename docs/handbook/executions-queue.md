---
id: executions-queue
title: The queue and the limits of a run
summary: Why a start is queued or a run waits, the limit of executions at the same time and the weighted quota as you see them, and the limits one execution has for steps, time and stored data.
order: 1750
since: 0.1.0
tags: [queue, queued, waiting, parallel, quota, limits, steps, time limit, run limits]
---

# The queue and the limits of a run

Some limits hold executions back, others end one that goes on too long. This page lists them and says where each one is set and what you see when it acts. How a start becomes queued is in [Starting a pipeline](pipelines-starting.md); this page shows the queue from the side of the list.

## Why a start is queued

A real start is **queued**, not refused, when one of these is true:

- The operator's number of executions at the same time is reached. It is the setting `OPENARTIFACT_MAX_CONCURRENT_RUNS` of the instance (default 8). It is shown, read only, at the bottom of the tab **Execution** in **Settings > Personal** (`Runs at the same time: 8`) and cannot be changed there.
- Your own limit is reached: the personal setting **Limit parallel executions** (**Settings > Personal**, tab **General**, section **Execution**; 1 to 999; off by default).
- Others are queued already: the queue is first in, first out, so a new start does not pass one that waits.
- The first action of the pipeline has an agent that does not fit the weighted quota (below).

The strictest limit wins. A dry run is never queued and never refused at a limit, but while it runs it counts as an execution for the starts that wait.

## What you see while it waits

The start answers with the state `queued` and the program interface with `202` instead of `201`. In the list the row has the chip **Queued**, an empty **Duration** and the note `Queued: position 1`; position 1 is next. The card is locked, and a second start of it is refused with `The artifact is already queued`. **Stop processing** (or the stop button of the row) cancels the start; it ends as `stopped` with the note `Cancelled while queued`.

Nothing is frozen for a queued start: the pipeline, its version and the card are read when it begins. So a start that waited for an hour runs with what is published and written **then**. The time it waits does not count for the time limit of the run.

The queue is looked at every time an execution ends, and also every 30 seconds as a safety net.

## The weighted quota

Executions with agents can be limited by weight. In **Settings > Personal**, tab **General**, section **Weighted quota**, the switch **Quota** sets the session points that agents may use together, and three numbers set the **Weight** of an agent of each kind (default 1.0 for Claude Code, 0.9 for OpenCode, 0.2 for the internal runner; 0 takes no place). An action with an agent begins only when the weights of the running agents plus its own are at most the quota. Without a quota nothing is held back.

- Before its first action, the start is **queued**.
- In the middle of its pipeline, a run that has no room for its next agent action becomes **waiting**. It gives up its place, keeps its state, and goes on at the same action when there is room; `waiting` runs go before `queued` starts.
- The first places say what they wait for: `Queued: position 1 · weight 0.75 of quota 2 (in use 1.75)`. A weight above the whole quota says `: more than the whole quota, it waits until the quota is raised` and never runs until you change the quota or the weight.

Actions without an agent and dry runs are never held back.

## Limits of one execution

An execution reads these limits **once, when it starts**, and keeps them. A change applies to the executions that start afterwards. They are in **Settings > Personal**, tab **Execution** (the page says: `Limits of one execution. An execution keeps the limits it started with: a change applies to the executions that start afterwards.`).

| Setting | Default | Allowed | What happens at the limit |
|---------|---------|---------|---------------------------|
| **Steps per execution** | 1000 | 10 to 100,000 | The execution fails with `The pipeline does not come to an end: more than 1000 steps (Settings > Personal > Execution)`. Every node of every action counts, so a pipeline that loops for ever ends. |
| **Time limit per execution** | 0 (none) | 0 to 10,080 minutes | The running node is stopped and the execution fails with `The execution took longer than its time limit of 5 minutes (Settings > Personal > Execution)`. The waits of the queue and for the quota do not count. |
| **Items per list** | 200 | 1 to 1,000 | A list node fails with `limit reached`; a list is never cut quietly. |
| **Rounds per Repeat** | 100 | 1 to 1,000 | A Repeat leaves by `Limit reached`; the lower of this and its own setting counts. |
| **Workbench files**, **Workbench file size**, **Workbench total size** | 50 files, 1024 KiB, 5120 KiB | 1 to 1,000 files, 1 to 10,240 KiB, 1 to 102,400 KiB | The Workbench node fails with `limit reached`. |

Besides these, single nodes have time limits of their own (Code, HTTP, Agent). The step and time limits are the same for every start, whoever made it.

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| A start stays `Queued` for long | The limit of executions at the same time is reached, or others wait before it. Stop one that runs, wait, or raise your limit. A queue that does not move with nothing running is a quota that is too small for the weight ([the quota](#the-weighted-quota)). |
| `Queued: it will take a while until it is your turn` | The execution is far back; only the first places are numbered. |
| A run ends `failed` at 1000 steps | A loop with no end. Fix the loop; raise the limit only for a long pipeline that is meant to be long. |
| A long run ends `failed` with the time limit | Set **Time limit per execution** to 0 or a larger number, for the next start. |

## Related pages

- [The states of an execution](executions-states.md): the notes of the queue.
- [The way through a pipeline](pipelines-order.md): the steps of an execution and what fails a run.
- [Messages and limits of executions](executions-mistakes.md).
