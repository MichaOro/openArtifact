---
id: executions-list
title: The list of executions
summary: The page Executions with the executions of all cards, newest first, its four counters, its columns, the search and filters, the paging and what a row lets you do.
order: 1710
since: 0.1.0
tags: [executions, list, filter, search, counters, columns, paging, status]
---

# The list of executions

The page **Executions** (in the sidebar, address `/executions`) lists the executions of all cards in one table, the newest first. It is the place to look when you do not know which card failed. The history of one card is on the card itself (the tab **History**, see [Board and cards](board-and-cards.md)); this page is the view over all of them.

## The counters

Four tiles stand above the table. Each is a button: press it and the list shows exactly those executions, press it again (or press **Total**) and the filters are cleared.

| Tile | Counts | Filter it sets |
|------|--------|----------------|
| **Running now** | Every execution with the state `running`, dry runs included. | Status: Running |
| **Failed in the last 24 h** | Real runs that started in the last 24 hours and failed. | Status: Failed, Started: 24 hours |
| **Done in the last 24 h** | Real runs that started in the last 24 hours and are done. | Status: Done, Started: 24 hours |
| **Total** | Every execution there is, queued ones included. | none |

The counters ignore the filters you set below them. A dry run is no failure of a pipeline, so it is left out of the two 24-hour counters.

## The columns

| Column | What it shows |
|--------|---------------|
| (check box) | Selects the row for **Rerun** or **Delete selected**. It is off for an execution that has not ended: `A running execution cannot be deleted`. |
| **Status** | The state as a chip: Queued, Waiting, Running, Done, Failed or Stopped. See [The states of an execution](executions-states.md). |
| **Artifact** | `#N` and the title of the card; the link opens the card on the board. |
| **Execution** | `#N`, the number of this execution on its card; the link opens its flow. A flag **Dry run** (or the flag of an observed run) follows it. |
| **Pipeline** | The name the pipeline had at the start; the link opens the editor. A pipeline that was deleted since shows `(deleted)` and no link. |
| **Started** | The start time in your time zone. |
| **Duration** | How long it ran, counted up while it runs. Empty while it is queued or waiting: the wait is not its duration. |
| **Started by** | **User**, **API**, **MCP** or **System**. |
| **Steps** | How many steps it recorded. |
| **Note** | Why it ended, or its place in the queue. |

The last cell of a row has the buttons: a running (or queued, or waiting) execution has **Stop** where a finished one has the bin (**Delete**). On a narrow screen every row becomes a card.

There is no sort order to choose: the list is always sorted by start time, the newest first, and by id when two start at the same moment.

## Search

Two fields stand beside the filter icon.

- **Search** (hint: `Artifact title, #number, note`) finds a text in the title of the card, in the name of the pipeline or in the note, ignoring case, or a card number (written `12` or with a hash in front).
- **Pipeline** (hint: `Name or part of it`) matches the name of the pipeline, or its id exactly.

## Filters

The filter icon opens a small panel. All filters are combined: an execution must pass every one.

| Group | Choices |
|-------|---------|
| **Status** | Queued, Waiting, Running, Done, Failed, Stopped (several may be on). |
| **Started by** | User, API, MCP, System. |
| **Kind** | Any, Real runs, Dry runs, Observed. A dry run that observe mode started is **Observed**, not **Dry runs**: the two are apart ([Dry run and observe mode](pipelines-dry-run.md)). |
| **Ended** | **Ended by the system** (executions the application ended without a stop by you, see [Live updates and monitoring](executions-monitoring.md)) and **Not acknowledged** (of those, the ones you have not marked as seen). |
| **Started** | Last hour, 24 hours, 7 days, All. |

A number next to the icon says how many kinds of filter are on, and **Reset filters** clears them. The filters are in the address of the page: a reload, a link you send and the Back button of the browser bring them back. With no match the page says `No execution matches these filters`; with no execution at all it says `No executions yet` and `Start processing an artifact on the board and its executions appear here.`

## Paging

The page loads 50 executions. The button **Load more** says how many are shown (`Load more (50 of 120 shown)`) and adds the next 50. The count above the table is the number the filters match. A program that reads the list asks for 1 to 200 at a time.

## Select several rows

Tick rows (the box in the header selects all that are shown). A bar appears with the count. When all shown rows are selected and more match, **Select all N executions** extends the choice to everything the filters match. The bar has **Rerun**, **Clear selection** and **Delete selected**; what they do is in [Stop, rerun and delete](executions-control.md).

## The same list as data

The list is `GET /api/executions` for the browser, `GET /api/v1/executions` for a program with an access token and the MCP tool `list_all_executions` for an agent. The filters are query parameters of the names `status`, `started_by`, `pipeline`, `q`, `since`, `until`, `dry_run`, `observed`, `end_cause` and `acknowledged`; `status` and `started_by` take a comma-separated list. An unknown status is refused with `status: unknown NAME (use done, failed, queued, running, stopped, waiting)`. The answer holds the page (`items`), `next_cursor` (null on the last page), `total` and the unfiltered counters (`summary`).

## Related pages

- [The states of an execution](executions-states.md) and [The page of one execution](executions-detail.md).
- [Live updates and monitoring](executions-monitoring.md): the list follows new and changed executions by itself.
