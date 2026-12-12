---
id: references-limits
title: Numeric limits
summary: One table per area of the numeric limits of data, pipelines, runs, stored data, the board, the API and access, each with the page that states it.
order: 2510
since: 0.1.0
tags: [limits, sizes, counts, timeouts, ranges, maximum, reference]
---

# Numeric limits

A **limit** is a number the application holds to: a size, a count, a time or a range of a setting. This page collects the limits of data, pipelines, runs, stored data, the board, the API and access; [Numeric limits of nodes, tools, agents and guards](references-limits-nodes.md) has the rest. Every value stands on the page named in its row, with the message the application shows at the limit and the cure; this page is for looking up.

Four things hold for all of them:

- **Sizes** are counted as the page says: KiB is 1024 bytes, MiB is 1024 KiB.
- **Defaults and bounds** that are settings can be changed where the page says (the personal settings, a node, an agent). A bound is the most the setting accepts. The operator's settings are in [Settings areas](references-settings.md).
- **Three sizes are yours to set**, in **Settings > Personal > Execution**, column **Sizes**: the **Content length** (100,000 characters by default, the longest content text), the **Size of a value kept whole** (960 KiB by default) and the **Default size of a Build Context package** (960 KiB by default). 100,000 characters of a content text and 960 KiB, wherever they stand in the handbook, are these defaults. An execution keeps the sizes it started with; [Sizes and limits of data](passing-data-limits.md) says what each one does and what happens when you lower one.
- **Nothing is cut silently** unless the row says so: a limit that is reached fails the node with a message, cuts with a visible mark, or moves the text into a file. See [Sizes and limits of data](passing-data-limits.md).

## Data between nodes

| What | Limit | Page |
|------|-------|------|
| Output of a node kept in the run | 4 KiB | [Sizes and limits of data](passing-data-limits.md) |
| `data` of a Code node | 1048576 characters | [Sizes and limits of data](passing-data-limits.md) |
| Values of an Edit Fields node kept as `data` | 32 KiB | [Sizes and limits of data](passing-data-limits.md) |
| All variables of a run | 32 KiB | [Sizes and limits of data](passing-data-limits.md) |
| Variables of one node | 100 per node | [Sizes and limits of data](passing-data-limits.md) |
| A content text (a setting, a text input, a comment) | the content length, 100,000 characters by default | [Sizes and limits of data](passing-data-limits.md) |
| The inputs of one action together | 8 MiB | [Sizes and limits of data](passing-data-limits.md) |
| The run context | 64 KiB | [Sizes and limits of data](passing-data-limits.md) |
| Files of one node | 50 files, 1 MiB each, 5 MiB together | [Sizes and limits of data](passing-data-limits.md) |
| Files of one execution | 50 MiB | [Sizes and limits of data](passing-data-limits.md) |
| Input files of a Code node | 50 files, 2 MiB together | [Sizes and limits of data](passing-data-limits.md) |
| A list | 200 items, 960 KiB an entry and together | [Sizes and limits of data](passing-data-limits.md) |
| A comment read back | 100,000 characters each, 960 KiB together | [Sizes and limits of data](passing-data-limits.md) |
| A path in a reference | 8 parts deep | [The syntax of a reference](expressions-syntax.md) |

## Pipelines and actions

| What | Limit | Page |
|------|-------|------|
| Name of a pipeline | 1 to 255 characters | [Pipeline messages and limits](pipelines-mistakes.md) |
| Description of a pipeline | 1,000 characters | [Pipeline messages and limits](pipelines-mistakes.md) |
| Tags of a pipeline | 20, each 32 characters | [Pipeline messages and limits](pipelines-mistakes.md) |
| Inputs of a Trigger | 30 | [Pipeline messages and limits](pipelines-mistakes.md) |
| Pipelines that call each other | a chain of 5 | [Pipeline messages and limits](pipelines-mistakes.md) |
| Steps of one execution | 10 to 100,000 | [Pipeline messages and limits](pipelines-mistakes.md) |
| Observe mode | 1 to 365 days, 1 to 100,000 runs | [Pipeline messages and limits](pipelines-mistakes.md) |
| A list input or output of an action | 50 entries | [Typical mistakes and limits of actions](actions-mistakes.md) |
| All outputs of one call, kept as they are | 16 KiB | [Typical mistakes and limits of actions](actions-mistakes.md) |
| Tries of Retry on fail | 2 to 10 tries | [Typical mistakes and limits of actions](actions-mistakes.md) |
| Wait between tries | 0 to 10 minutes | [Typical mistakes and limits of actions](actions-mistakes.md) |
| Waiting for one node, all tries together | 30 minutes | [Typical mistakes and limits of actions](actions-mistakes.md) |

## Starting, queue and run limits

| What | Limit | Page |
|------|-------|------|
| Time limit per execution | 0 to 10,080 minutes | [The queue and the limits of a run](executions-queue.md) |
| Items per list | 1 to 1,000 | [The queue and the limits of a run](executions-queue.md) |
| Rounds per Repeat | 1 to 1,000 | [The queue and the limits of a run](executions-queue.md) |
| Workbench files | 1 to 1,000 files | [The queue and the limits of a run](executions-queue.md) |
| Workbench file size | 1 to 10,240 KiB | [The queue and the limits of a run](executions-queue.md) |
| Workbench total size | 1 to 102,400 KiB | [The queue and the limits of a run](executions-queue.md) |
| Content length | 100,000 to 250,000 characters | [Sizes and limits of data](passing-data-limits.md) |
| Size of a value kept whole | 960 to 2,048 KiB | [Sizes and limits of data](passing-data-limits.md) |
| Default size of a Build Context package | 1 KiB up to the size of a value kept whole | [The Build Context node](node-context.md) |
| Limit parallel executions | 1 to 999 | [The queue and the limits of a run](executions-queue.md) |
| Executions at the same time (operator) | default 8 | [The queue and the limits of a run](executions-queue.md) |
| The queue is looked at every | 30 seconds | [The queue and the limits of a run](executions-queue.md) |

## What is stored and kept

| What | Limit | Page |
|------|-------|------|
| Stored output of one step | 960 Ki characters | [What the trace keeps and hides](execution-trace-limits.md) |
| Stored outputs of one execution | 1024 Ki characters | [What the trace keeps and hides](execution-trace-limits.md) |
| Agent rounds of one execution | 8 MiB | [What the trace keeps and hides](execution-trace-limits.md) |
| A value in the activity and the change log | 80 characters | [What the trace keeps and hides](execution-trace-limits.md) |
| Executions kept per card | newest 50 executions | [What is kept and for how long](executions-retention.md) |
| Empty step outputs after | 1 to 36,500 days | [What is kept and for how long](executions-retention.md) |
| Executions asked for at a time | 1 to 200 | [Messages and limits of executions](executions-mistakes.md) |

## Board, API and access

| What | Limit | Page |
|------|-------|------|
| Lanes of a board | at most 12 lanes | [Board and cards](board-and-cards.md) |
| Title of a lane | at most 40 characters | [Board and cards](board-and-cards.md) |
| Title of a card | at most 255 characters | [Board and cards](board-and-cards.md) |
| Body of a card | 100,000 characters | [Board and cards](board-and-cards.md) |
| A label | at most 24 characters | [Board and cards](board-and-cards.md) |
| Labels of a board | at most 100 | [Board and cards](board-and-cards.md) |
| Cards in one answer of the list | 1 to 500 | [Cards, lanes and comments](api-cards.md) |
| Idempotency-Key | 1 to 160 characters | [Cards, lanes and comments](api-cards.md) |
| Cards in one bulk call of the MCP server | 50 cards | [The tools of the MCP server](api-mcp-tools.md) |
| Text of a notification | 200 characters | [Notifications and limits](automation-notifications.md) |
| Request body of the API | 8 MiB by default | [Errors and status codes](api-errors.md) |
| Access token of the installation | at least 32 characters | [Getting in: tokens and checks](api-access.md) |
| A session | 30 days | [Sign-in and access](security-access.md) |
| Idle time of a session | 7 days | [Sign-in and access](security-access.md) |
| A credential value | 8 KiB | [The credentials page](security-credentials.md) |
| Name of a credential | 64 characters | [The credentials page](security-credentials.md) |
| Open live streams | default 50 | [Live updates and monitoring](executions-monitoring.md) |

## Related pages

[Numeric limits of nodes, tools, agents and guards](references-limits-nodes.md), [Settings areas](references-settings.md), [Technical references and glossary](references.md).
