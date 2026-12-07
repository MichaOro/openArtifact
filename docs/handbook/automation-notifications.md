---
id: automation-notifications
title: Notifications and limits
summary: The short boxes the application shows (who sends them, how long they stay, what they never contain), the limits that stop or hold back runs, and what automation does not exist.
order: 1680
since: 0.1.0
tags: [notifications, limits, run limits, queue, emergency stop, quota, automation]
---

# Notifications and limits

## Notifications

A **notification** is a short box at the bottom right of the page. It tells you something while you work elsewhere. Notifications exist since 0.6.0. A notification is **temporary**: it is shown on the pages that are open at that moment and nothing keeps it. There is no list, no history and no replay. A page that is not open when it is sent never gets it, and a page that is reloaded does not show it again. Where the details matter, the application keeps them somewhere else: the log of the execution, the history of the card.

Every notification has a type, which gives it a colour and a symbol: **Error**, **Success**, **Warning** or **Information**. Its text is plain text of at most 200 characters. It may lead somewhere: a click opens a page of the application, never an address outside it. It never holds a secret or the text of a card or a comment.

### Who sends them

| Sender | Type | Text | A click opens |
|--------|------|------|---------------|
| An execution that ends well | Success | `Execution #<number> successful` | the page **Executions** |
| An execution that fails | Error | `Execution #<number> failed` | the page **Executions** |
| An execution that is stopped | Warning | `Execution #<number> stopped` | the page **Executions** |
| A card rule or retention rule with the action **Notify** | Success | `Rule "NAME" was executed`, or `Rule 2 was executed` for an unnamed rule | the card, or the page of executions |
| A guard with the consequence **Notify** | Success | `Rule "NAME" was executed`, with the name of the guard | the execution |

An execution that a guard has already told you about is not told again when it ends. The number is the number of the execution of the card. The box of a rule that deleted its card opens the board.

Sending never fails what it is about: a notification that cannot be sent is dropped, and the run, the rule or the guard goes on.

### Where you set them

**Settings > Personal > General**, section **Notifications**:

| Setting | What it does | Range | Default |
|---------|--------------|-------|---------|
| Success notifications stay for | How long a success box stays before it fades. | 2 to 60 seconds | 5 |
| Information notifications stay for | The same for information. | 2 to 60 seconds | 5 |
| Warning notifications stay for | The same for warnings. | 2 to 60 seconds | 8 |
| Error notifications stay for | The same for errors. An error never stays for good. | 2 to 60 seconds | 8 |
| Notifications shown at once | How many boxes stand stacked. The others wait and are counted as "+N more", the oldest first. | 1 to 10 | 4 |

Clearing a field gives the default back. **Close notification** closes a box at once.

## Limits of a run

A run that does not come to an end, or takes too long, is stopped by limits. They are set on **Settings > Personal > Execution** and apply to the executions that **start afterwards**: a run keeps the limits it started with.

| Setting | What it limits | Range | Default |
|---------|----------------|-------|---------|
| **Steps per execution** | Every action and every node of its definition is a step. A pipeline that loops fails when it reaches the number. | 10 to 100,000 | 1,000 |
| **Time limit per execution** | How long an execution may run. The node that runs is stopped. The nodes also have time limits of their own. | minutes, 0 (none) to 10,080 | none |
| **Items per list** | The most items a list may have when Split List or Join List takes it in. A longer list fails the node: it is never cut quietly. | 1 to 1,000 | 200 |
| **Rounds per Repeat** | The most rounds a Repeat node runs, whatever its own setting says. | 1 to 1,000 | 100 |
| **Workbench files** | The most files an execution keeps in the Workbench of its card. | 1 to 1,000 | 50 |
| **Workbench file size** | The most text one file holds (KiB). | 1 to 10,240 | 1,024 |
| **Workbench total size** | The most text all files of one execution hold (KiB). | 1 to 102,400 | 5,120 |

The two messages that matter most:

```text result=steps-message
The pipeline does not come to an end: more than 1000 steps (Settings > Personal > Execution)
```

`The execution took longer than its time limit of 30 minutes (Settings > Personal > Execution)` is the other. Both fail the execution. A [guard](guards-basics.md) on **Time in the scope** can pause a run earlier and ask you.

## Limits of starts

| Limit | Where | What it does |
|-------|-------|--------------|
| **Runs at the same time** | The operator, `OPENARTIFACT_MAX_CONCURRENT_RUNS` (8 by default); shown on **Settings > Personal > Execution**, read-only | A real start above the number is queued, not refused. |
| **Limit parallel executions** | **Settings > Personal > General**, section **Execution**, 1 to 999, off by default | The same for your own number. Dry runs are never held back. The stricter limit wins. |
| **Quota** and **Weight of ...** | **Settings > Personal > General**, section **Weighted quota** | The session points that agents may use together. An action with an agent begins only when the weights of the running agents plus its own are at most the quota; otherwise it waits, first in first out. Actions without an agent and dry runs are never held back. Default: off. |
| **Show the emergency stop** | **Settings > Personal > General**, section **Execution** | Offers the emergency stop on the page **Executions**, in the API and in MCP. While it is on, no execution starts and every running one is aborted. |

The queue, the message `The artifact is already queued` and the emergency stop are explained on [Starting a pipeline](pipelines-starting.md).

## What does not exist

This is what the product does **not** do by itself. Each point is checked against the actions the rules and the guards have.

- **No consequence and no rule starts a pipeline.** A guard can pause, abort, continue, run its own guard action, notify or ask you. (The guard action is an ordinary action definition and does what its nodes do.) A card rule can mark, colour, format, set the status or labels, move, archive and delete an archived card. A retention rule can delete and notify. None of these starts a run. A move into a lane does not start a pipeline either. Starting is something you do, or a program does through the interface ([Starting a pipeline](pipelines-starting.md)).
- **No schedule for a pipeline** and no incoming call that starts one ([Starting a pipeline](pipelines-starting.md)). The sweeper of the board, the clean-up of the storage and the checks of an interval guard are the only things that look at the clock. To wait inside a pipeline use a Timer node ([Timer](node-timer.md)).
- **No sound.** A notification has no sound.
- **No notification of the browser or of the desktop.** A notification is a box on the open page and nothing else.
- **No mail and no chat message from the application itself.** To tell something outside, a pipeline can use the HTTP request node ([HTTP request](node-http.md)).
- **No history of notifications.** A box is gone when it fades.
- **A guard cannot watch a guard**, and a guard's own action is not watched by guards.
- **A rule is not a trigger.** Rules of the board look at cards. They do not look at executions, except the retention rules.

Related: [Guards and automation](guards.md), [Card rules](automation-card-rules.md), [Retention rules](automation-retention.md), [How a guard works in a run](guards-runs.md).
