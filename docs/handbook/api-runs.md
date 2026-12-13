---
id: api-runs
title: Pipelines, runs and executions
summary: The calls of /api/v1 to list pipelines, start a run on a card, follow it, stop it, read results and executions, rerun and dry-run, with the answers, the queue (status 202) and the refusals, and a complete start-and-wait example.
order: 2030
since: 0.1.0
tags: [api, run, start, stop, execution, executions, rerun, dry run, queue, accepted, results, pipelines, curl, polling]
---

# Pipelines, runs and executions

A pipeline runs on a card. A program starts it with one call, follows the **run** (where the card is now) and reads the **executions** (the record of each start). The words are those of [Getting started](getting-started.md); every way to start and the reasons a start is refused are on [Starting a pipeline](pipelines-starting.md). Authentication is on [Getting in](api-access.md); `$OA` and `$TOKEN` are as there.

## The calls

| Call | What it does |
|------|--------------|
| `GET /api/v1/pipelines` | The pipelines, each with `id`, `name`, `slug` and its `stages` in running order; a stage has `id`, `name`, `first_action_id` and its `actions` (`id`, `name`). These are the ids to start with. |
| `POST /api/v1/artifacts/{ref}/run` | Starts the card. The body is optional. Status 201, or 202 when the start is queued. The answer is the run. |
| `GET /api/v1/artifacts/{ref}/run` | The run of the card: status, where it is, the status of every stage. |
| `POST /api/v1/artifacts/{ref}/run/stop` | Stops the run; a queued start is cancelled. The card keeps its stage and action. |
| `GET /api/v1/artifacts/{ref}/run/results` | Every step of the run inside action definitions, in order, with complete outputs. |
| `GET /api/v1/artifacts/{ref}/executions` | The executions of the card, newest first, without steps. Query `limit` 1 to 500 (default 100); `total` says how many exist. |
| `GET /api/v1/artifacts/{ref}/executions/{execution_id}` | One execution with all its steps and its `context`. Also `.../context`, `.../flow` (the graphs as they were at the start and the path walked), `.../position` (where it is now) and `.../steps/{step_id}`. |
| `DELETE /api/v1/artifacts/{ref}/executions/{execution_id}` | Deletes one finished execution; status 204. |
| `GET /api/v1/executions` | The executions of **all** cards with filters and paging, below. |
| `POST /api/v1/executions/{execution_id}/rerun` | Starts the same card again where the old execution started, with the **published** version; a dry run stays a dry run. Status 201 or 202. |
| `POST /api/v1/graphs/{ref}/dry-run` | A dry run of a pipeline or an action definition (`ref`: id, URL name or name), on a card or on a hidden card of the graph. |

## Start a run

Without a body the card starts with the pipeline, stage and action it has chosen. A body may name others:

```json
{"pipeline_id": "ID", "stage_id": "ID", "action_id": "ID"}
```

The stage and the action may be left out: the run begins at the first stage and its first action. The body takes four more keys for a **dry run**: `dry_run` (true: everything that writes is skipped, the card stays as it is; see [Dry run and observe mode](pipelines-dry-run.md)), `inputs` (values for the declared inputs), `version` (`published`, the default, or `draft`) and `definition_id` (run one action definition by itself). A dry run is never queued.

**The answer** is the run: `id`, `task_id`, `pipeline_id`, `pipeline_name`, `status`, `started_by` (`api` for a start here), `dry_run`, `observed`, `note`, `stage_id`, `stage_name`, `action_id`, `action_name`, `stages` (each with its `status`), `node_results`, `execution_id`, `execution_number` and `queue_position`.

**The statuses.** A run is `running`, `done`, `failed` or `stopped`. An **execution** may also be `queued` (it has not begun, because the limit of executions at the same time is reached) or `waiting` (it is in the middle of its pipeline and waits for room for an agent).

### The queue

When the limit of executions at the same time (`OPENARTIFACT_MAX_CONCURRENT_RUNS`, default 8, and the personal setting for parallel executions) is reached, a start is **not refused**: it is queued. The answer has status **202**, `"status": "queued"`, `"queue_position"` (1 is next) and the note "Queued: position 1". It begins by itself, first in first out. A second start of a queued card is 409 with `"code": "queued"` and the text "The artifact is already queued". `POST .../run/stop` cancels it ("Cancelled while queued").

### Wait for the result

There is no call that waits. Poll the run: send `GET /api/v1/artifacts/{ref}/run` until `status` is no longer `running`, `queued` or `waiting`, then read `.../run/results` or the execution. Ask at intervals of a second or more. The answer of the start carries `execution_id`, so a program can also read exactly this execution.

## Filters of the list of all executions

`GET /api/v1/executions` takes, all optional and combined with AND: `status` and `started_by` (comma separated lists, for example `done,failed` and `user,api,mcp,system`), `pipeline` (the id, or part of the name), `q` (part of a title, pipeline name or note, or a card number), `since` and `until` (ISO 8601, UTC when no offset), `dry_run` (`only` or `exclude`), `observed` (`only` or `exclude`), `end_cause` and `acknowledged`, `limit` (1 to 200, default 50) and `cursor`. The answer has `items`, `next_cursor` (null on the last page; pass it as `cursor`), `total` and `summary`. A value that does not fit is 422.

## A complete example

A pipeline `Flow` with one stage is published. A card is made for it, started, and read.

```
curl -s -H "Authorization: Bearer $TOKEN" $OA/api/v1/pipelines
```

```json
[{"name": "Flow", "slug": "flow", "stages": [{"name": "Stage 1", "actions": [{"name": "Action"}]}]}]
```

```
curl -s -X POST $OA/api/v1/artifacts/1/run -H "Authorization: Bearer $TOKEN"
```

Status 201, with the keys:

```json
{"status": "running", "started_by": "api", "dry_run": false, "execution_number": 1, "queue_position": null}
```

```
curl -s -H "Authorization: Bearer $TOKEN" $OA/api/v1/artifacts/1/run
```

A moment later the status is `done`, and the execution is in the list of the card:

```json
{"number": 1, "status": "done", "started_by": "api", "dry_run": false, "pipeline_name": "Flow", "pipeline_version": 1}
```

## Typical mistakes

| Status and text | Cause and cure |
|-----------------|----------------|
| 422 `Choose a pipeline first` | The card has no pipeline and the body names none. Send `pipeline_id`, or set one on the card. |
| 409 `The artifact is already being processed` | A run works on the card. Wait, or stop it. |
| 409 `The artifact is already queued` (`"code": "queued"`) | Its start is in the queue. |
| 409 `The emergency stop is on: pipeline processing is stopped. Switch it off to start executions.` (`"code": "stopped"`) | The emergency stop of the application is on. Switch it off. |
| 404 `The artifact was never processed` | `GET .../run` or `.../run/results` of a card that never ran. |
| 409 `The artifact is not being processed` | A stop of a card with no run. |
| 409 on a rerun | The execution still runs, its pipeline was never published or no longer exists, or the card runs or is archived (`running`, `never_published`, `pipeline_gone`). |

A pipeline in the **observe mode** runs every start as a dry run (`"observed": true`); when its observation has ended the start is 409 `observation_ended` until the pipeline is released ([Dry run and observe mode](pipelines-dry-run.md)).

## Related pages

[Starting a pipeline](pipelines-starting.md); [Cards, lanes and comments](api-cards.md); [Errors and status codes](api-errors.md).
