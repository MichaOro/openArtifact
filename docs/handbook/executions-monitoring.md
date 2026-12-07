---
id: executions-monitoring
title: Live updates and monitoring
summary: Which pages follow executions by themselves, what happens when the live connection is lost, the notifications at the end of an execution, the window for executions the system ended, and the counters and interfaces that exist for monitoring.
order: 1770
since: 0.1.0
tags: [live, events, notifications, monitoring, health, counters, restart, acknowledge, uncontrolled]
---

# Live updates and monitoring

You do not have to reload to watch a run. The pages listen to one stream of events from the application and change what they show. This page says what follows by itself, what happens when the stream breaks, and what else there is to watch the system with. There is **no dashboard** of charts, no cost or usage page and no log viewer; what exists is below.

## What updates by itself

| Page | What follows |
|------|--------------|
| **Executions** (the list) | A row you see changes in place (state, duration, steps, note). The counters are read again about 0.3 seconds after a change. An execution that is new or was changed out of sight does **not** push rows around under your cursor: a button appears, `1 new execution`, and pressing it reads the list again. An empty list shows a new execution at once. A deleted execution (by hand, by a rule, from another tab) disappears. |
| The page of one execution | The marks of the nodes, the path, the duration and the header follow the run. Tool calls of an agent show as they start and end, and the register **Trace** shows its rounds as they come ([The rounds of an agent in the trace](execution-trace-rounds.md)). A deleted execution is replaced by `This execution was deleted.` |
| The card and the board | The card shows its run, locks and unlocks. |
| Every page | The banner of the emergency stop, the notifications, and the window for executions the system ended. |

## When the connection breaks

The browser reconnects by itself. Events that happened meanwhile are **not replayed**, so after a loss the list shows `The list may have changed. Reload it` (press it to read the list again). If the connection is refused, for instance because your sign-in ran out, the page says `Live updates stopped. Reload the page or sign in again.`

The instance accepts a limited number of open streams (one per browser tab; default 50, set by `OPENARTIFACT_MAX_SSE_SUBSCRIBERS`). A further one is refused with `503` `Too many open event streams`: close a tab.

## Notifications

Since 0.6.0, when an execution of a card ends, a short box appears at the bottom right of every open page: `Execution #N successful`, `Execution #N failed` or `Execution #N stopped`. A dry run and a hidden card send none. The box is shown only on pages that are open: it is not stored and a reload does not bring it back. **Settings > Personal**, section **Notifications** of the tab **General**, sets how long each kind stays and how many stand at once. A retention rule with **Notify** adds `Rule "NAME" was executed` ([What is kept and for how long](executions-retention.md)).

## Executions the system ended

An execution that **the application** ended, not you, the API or MCP, is not a failure of your pipeline and should not go unnoticed. There are three causes, stored as `end_cause`:

| `end_cause` | What happened |
|-------------|---------------|
| `restart` | The application was restarted while the run was working: `stopped`, note `Interrupted by restart`. |
| `lost` | An execution that no run points to any more was closed. |
| `crash` | An internal error ended it: `failed`, note `Internal error`. |

A window `Executions the system ended (N)` reports them on the next page you open. It says `The system ended these executions, not you, the API or MCP: the application was restarted while they ran, or an internal error ended them. Open one, run it again, or acknowledge it. An acknowledged one is not shown again.` Each row has **Open**, **Rerun** and **Acknowledge**; the window has **Acknowledge all** and **Show in the overview**, which opens the list filtered to **Ended by the system**. Clicking a card, **Show in the overview**, **Acknowledge all** and the close button count as seen; a reload does not. An execution acknowledged in one browser is acknowledged in all of them.

Programs read the same with `end_cause=any` (or one of the three) and `acknowledged=false` on `GET /api/executions`, and acknowledge with `POST /api/executions/acknowledge` (`ids`, or `all`) and `POST /api/executions/ID/acknowledge`. Acknowledging an execution that the system did not end is refused with `409` and the code `not_uncontrolled`.

## What there is to monitor with

- The four **counters** of the page **Executions** ([The list of executions](executions-list.md)): running now, failed and done in the last 24 hours, total. They are also in `summary` of `GET /api/executions`.
- `GET /api/runs`: the current run of every card with its state and the newest 200 steps.
- `GET /health`: `200` while the application runs, with `status`, `application`, `version` and `uptime_status`. It needs no token; the container health check uses it.
- The event stream `GET /api/events` for a program that wants to follow executions: `execution.updated` (the summary of an execution when it starts and whenever its state changes), `execution.deleted`, `run.updated`, and for agents `agent.turn` and `agent.tool_call`.
- Tokens of agents: the step of an Agent node holds the numbers the provider reported ([What the execution shows of an agent](agents-run.md)). There are no prices and no cost per run.

## Related pages

- [The states of an execution](executions-states.md).
- [Messages and limits of executions](executions-mistakes.md).
