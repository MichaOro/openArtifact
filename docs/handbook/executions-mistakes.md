---
id: executions-mistakes
title: Messages and limits of executions
summary: The exact messages the pages and interfaces of executions show, each with its cause and cure, and every number that limits a list, a delete, a run or what is stored.
order: 1780
since: 0.1.0
tags: [messages, errors, limits, executions, queue, delete, rerun, stop, cures]
---

# Messages and limits of executions

The messages are written as the application shows them. A message that says why a **node** failed is the reason of its step; those are in the chapters of the nodes ([Failures and their kinds](execution-nodes-failures.md)). The messages that refuse a start are in [Starting a pipeline](pipelines-starting.md).

## Messages of the list and the page of one execution

| Message | Where | Cause and cure |
|---------|-------|----------------|
| `Executions could not be loaded.` (with **Retry**) | The list | The request failed. Press **Retry**; what is shown stays. |
| `More executions could not be loaded.` | The list | The next page failed. Press **Load more** again. |
| `status: unknown NAME (use done, failed, queued, running, stopped, waiting)` | `GET /api/executions` (`422`) | A status that does not exist. Use one of the six. |
| `limit must be between 1 and 200` | `GET /api/executions` (`422`) | Ask for 1 to 200 at a time. |
| `The list may have changed. Reload it` | The list | The live connection was lost for a while. Press it. |
| `Live updates stopped. Reload the page or sign in again.` | Any page | The event stream was refused, usually an expired sign-in. |
| `The flow could not be loaded.` / `The page could not be loaded.` | The page of one execution | Press **Retry**. |
| `This execution does not exist` / `This execution was deleted.` | The page of one execution | The execution is gone. Go back. |
| `The output could not be loaded. Close and open it to try again.` | The panel | The output of a step could not be read. |
| `The run context could not be loaded. Close and open the block to try again.` | The register **Context** | The same for the context. |

## Messages of stopping, deleting and rerunning

| Message | Code | Cause and cure |
|---------|------|----------------|
| `The artifact is not being processed` | `409` | **Stop processing** on a card with no run. Nothing to stop. |
| `It is no longer running (it just ended or was just started). The list was refreshed.` | page | The execution ended before you confirmed. |
| `The execution is queued or running; stop it first` | `409` `running` | A delete of an execution that has not ended. Stop it, then delete. |
| `Execution not found` | `404` | The id does not exist (any more). A delete of such an id counts as done. |
| `The execution is still queued or running: stop it first` | `409` `running` | A rerun of an execution that has not ended. |
| `Its pipeline or action no longer exists, so it cannot be rerun` | `409` `pipeline_gone` | The pipeline was deleted. |
| `"NAME" has never been published: a rerun runs the published version, so publish it first` | `409` `never_published` | Publish it. |
| `The artifact is already queued` | `409` `queued` | A second start of a queued card. Stop the queued one first. |
| `The system did not end this execution: there is nothing to acknowledge` | `409` `not_uncontrolled` | Only executions with an `end_cause` can be acknowledged. |

## Messages of a run that ends

| Note of the execution | Cause and cure |
|-----------------------|----------------|
| `"NAME" failed: REASON` | The action `NAME` failed; open its flow, the node under it carries the reason ([The page of one execution](executions-detail.md)). |
| `The pipeline does not come to an end: more than 1000 steps (Settings > Personal > Execution)` | A loop without an end, or a long pipeline. Fix the loop or raise **Steps per execution** ([The queue and the limits of a run](executions-queue.md)). |
| `The execution took longer than its time limit of 5 minutes (Settings > Personal > Execution)` | Raise **Time limit per execution**, or set it to 0. |
| `Interrupted by restart` | The application restarted. Rerun it ([Live updates and monitoring](executions-monitoring.md)). |
| `EMERGENCY STOP` | The emergency stop aborted it. |
| `Internal error` | Something unexpected broke. Rerun; if it repeats, look at the log of the application. |

## Messages of the retention rules

| Message | Cause and cure |
|---------|----------------|
| `Complete every condition (a value is missing).` | A condition has no value. Fill it or remove it. |
| `Notify needs the action that deletes: the rule is executed when it has deleted something.` | Add **Delete the execution**. |
| `The rules could not be loaded.` / `The rules could not be saved. Please try again.` | The request failed. Try again. |

## The numbers

| What | Number |
|------|--------|
| Executions per page of the list | 50 (up to 200 through the interface) |
| Executions of one card in `GET /api/tasks/ID/executions` | 100 by default, 1 to 500, no paging |
| Ids in one `POST /api/executions/delete` | 1 to 500 |
| Executions kept per card, without any setting | the newest 50 |
| Steps of one execution | 1000 by default (10 to 100,000) |
| Steps in the run read of a card (`GET /api/runs`) | the newest 200; the execution page has all |
| Stored output of one step | at most 960 Ki characters by default (the size of a value kept whole), cut and marked beyond |
| Stored output of one execution | at most 1024 Ki characters in all by default |
| The run context as shown and as a Code node reads it | 64 KiB in all, 4 KiB of the output of one node (a reference reads the whole output) |
| The rounds of agents of one execution | 8 MiB in all, then only numbers ([The rounds of an agent in the trace](execution-trace-rounds.md)) |
| Retention rules | 20 rules, 50 conditions each, 4 levels of groups |

## Related pages

- [Executions and monitoring](executions.md).
- [Pipeline messages and limits](pipelines-mistakes.md).
