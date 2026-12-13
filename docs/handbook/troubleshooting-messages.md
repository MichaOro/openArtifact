---
id: troubleshooting-messages
title: Index of messages
summary: The most common messages of the application by area, each with a few words on what it means and the page that explains it and has the cure.
order: 2480
since: 0.1.0
tags: [troubleshooting, messages, errors, index, reasons, notes]
---

# Index of messages

This page is a look-up list. Find the message you read, and follow the link to the page that explains it. The messages are written as the application shows them; a word in capitals (`NAME`, `N`, `REASON`) stands for a name, a number or a text that changes, and `...` for the rest of a longer text. The page does not repeat the cures: each linked page has them. A message that is not here is probably in the table of its own chapter, for example [Pipeline messages and limits](pipelines-mistakes.md) or [Messages and limits of executions](executions-mistakes.md).

## Starting

| Message | Page |
|---------|------|
| `Choose a pipeline first` | [Starting a pipeline](pipelines-starting.md) |
| `That pipeline does not exist` | [Starting a pipeline](pipelines-starting.md) |
| `That stage is not part of the pipeline` | [Starting a pipeline](pipelines-starting.md) |
| `That action is not in the stage` | [Starting a pipeline](pipelines-starting.md) |
| `The pipeline has no stages from its trigger on` | [Starting a pipeline](pipelines-starting.md) |
| `The pipeline calls itself` | [Starting a pipeline](pipelines-starting.md) |
| `Pipelines are nested too deeply` | [Starting a pipeline](pipelines-starting.md) |
| `The artifact is already being processed` | [Starting a pipeline](pipelines-starting.md) |
| `The artifact is already queued` | [Starting a pipeline](pipelines-starting.md) |
| `The emergency stop is on: pipeline processing is stopped. Switch it off to start executions.` | [Stop, rerun and delete](executions-control.md) |
| `Emergency stop is on: processing is stopped` | [The pipeline does not start](troubleshooting-starting.md) |
| `The start was refused: the card has no value for a field the pipeline needs. See Needed fields.` | [The pipeline does not start](troubleshooting-starting.md) |
| `inputs and version are for a dry run` | [Starting a pipeline](pipelines-starting.md) |
| `Queued: position N. It starts by itself when a place is free.` | [The pipeline does not start](troubleshooting-starting.md) |
| `Queued: it will take a while until it is your turn` | [The states of an execution](executions-states.md) |
| `Cancelled while queued` | [The states of an execution](executions-states.md) |

## Runs and executions

| Message | Page |
|---------|------|
| `"NAME" failed: REASON` | [Messages and limits of executions](executions-mistakes.md) |
| `"NAME" has no On Pass connection` | [Pipeline messages and limits](pipelines-mistakes.md) |
| `"NAME" has no pipeline chosen` | [Pipeline messages and limits](pipelines-mistakes.md) |
| `The pipeline does not come to an end: more than 1000 steps (Settings > Personal > Execution)` | [The queue and the limits of a run](executions-queue.md) |
| `The execution took longer than its time limit of 5 minutes (Settings > Personal > Execution)` | [The queue and the limits of a run](executions-queue.md) |
| `Interrupted by restart` | [The states of an execution](executions-states.md) |
| `EMERGENCY STOP` | [The states of an execution](executions-states.md) |
| `Internal error` | [The states of an execution](executions-states.md) |
| `The artifact is not being processed` | [Messages and limits of executions](executions-mistakes.md) |
| `The execution is queued or running; stop it first` | [Messages and limits of executions](executions-mistakes.md) |
| `The execution is still queued or running: stop it first` | [Stop, rerun and delete](executions-control.md) |
| `Its pipeline or action no longer exists, so it cannot be rerun` | [Stop, rerun and delete](executions-control.md) |
| `Live updates stopped. Reload the page or sign in again.` | [Messages and limits of executions](executions-mistakes.md) |
| `Executions could not be loaded.` | [Messages and limits of executions](executions-mistakes.md) |
| `The run failed: ...` | [Following a failure](execution-trace-find.md) |
| `Exit code 3` | [Execute Command](node-code.md) |
| `Timeout after 1 s` | [Execute Command](node-code.md) |

## Values and data

| Message | Page |
|---------|------|
| `Field 'a': ${var.token}: variable 'token' is not set` | [Variables and references](variables-and-references.md) |
| `Field 'a': ${card.priority}: the artifact has no field "priority" (it has: title, body, text, number, id)` | [Variables and references](variables-and-references.md) |
| `Field 'a': ${(Nope).output}: no node is named "Nope"` | [Variables and references](variables-and-references.md) |
| `Field 'a': ${(Later).output}: node "Later" has not run yet` | [Variables and references](variables-and-references.md) |
| `Field 'a': ${input.who}: there is no input 'who' here (the inputs are: none)` | [Variables and references](variables-and-references.md) |
| `Field 'a': ${var.cfg.nope}: the variable 'cfg' has no 'nope'` | [Errors of references and their cures](expressions-errors.md) |
| `[output truncated]` | [Sizes and limits of data](passing-data-limits.md) |
| `[response truncated]` | [HTTP request](node-http.md) |
| `Invalid vars: the variables would exceed the limit of 32 KiB` | [Sizes and limits of data](passing-data-limits.md) |
| `The result of the script does not fit: 'data' is longer than 1048576 characters as JSON: put long text in a file or in 'output'` | [Sizes and limits of data](passing-data-limits.md) |
| `The JSON is not valid (line 2, column 14)` | [Carry one JSON object through several nodes](recipes-json-between-nodes.md) |
| `node "Writer" returned no file "hello.txt": it has none in this execution` | [Files](passing-data-files.md) |

## Agents and providers

| Message | Page |
|---------|------|
| `No agent is chosen` | [Agent messages and limits](agents-mistakes.md) |
| `Agent "NAME" has no published version` | [Agent messages and limits](agents-mistakes.md) |
| `Agent "NAME" is inactive` | [Agent messages and limits](agents-mistakes.md) |
| `required input 'NAME' is not mapped` | [Agent messages and limits](agents-mistakes.md) |
| `Model "M" is not enabled for provider "P"` | [Agent messages and limits](agents-mistakes.md) |
| `No provider is set and there is no default provider` | [Agent messages and limits](agents-mistakes.md) |
| `Secret NAME does not exist` | [Agent messages and limits](agents-mistakes.md) |
| `HTTP 401: the provider did not accept the API key` | [When a request fails](llm-providers-errors.md) |
| `HTTP 404: not found (check the address and the model)` | [When a request fails](llm-providers-errors.md) |
| `HTTP 429: rate limited` | [When a request fails](llm-providers-errors.md) |
| `Timeout after N s` | [Agent messages and limits](agents-mistakes.md) |
| `The limit of 2 iterations was reached` | [The loop of an agent](agents-loop.md) |
| `No progress: the same call with the same result 8 times in a row` | [The loop of an agent](agents-loop.md) |
| `The answer did not fit the answer format, also after one correction: ...` | [Agent messages and limits](agents-mistakes.md) |
| `Note: the model stopped at its token limit, the answer may be incomplete` | [When a request fails](llm-providers-errors.md) |
| `Error: there is no tool named X` | [Agent messages and limits](agents-mistakes.md) |

## The editor and publishing

| Message | Page |
|---------|------|
| `Stages connect to stages; actions are reached from inside a stage` | [Connections and ports](graph-editor-connections.md) |
| `A stage cannot be connected to itself` | [Connections and ports](graph-editor-connections.md) |
| `Only a tool node attaches to Tools` | [Connections and ports](graph-editor-connections.md) |
| `That change is not allowed.` | [Saving, drafts and the check](graph-editor-saving.md) |
| `The change could not be saved.` | [Saving, drafts and the check](graph-editor-saving.md) |
| `The editor could not be loaded.` | [Saving, drafts and the check](graph-editor-saving.md) |
| `The draft was changed by` | [Saving, drafts and the check](graph-editor-saving.md) |
| `Nothing changed since version N: there is nothing new to publish` | [Pipeline messages and limits](pipelines-mistakes.md) |
| `Nothing is published yet: there is no version to go back to` | [Pipeline messages and limits](pipelines-mistakes.md) |
| `This would not start:` | [Dry run and observe mode](pipelines-dry-run.md) |
| `Give the guard a name.` | [Guard messages and limits](guards-mistakes.md) |

## Calls to the outside

| Message | Page |
|---------|------|
| `The address is not allowed (private network address)` | [The guard of outgoing requests](integration-nodes-outgoing-guard.md) |
| `The address is not allowed (cloud metadata address)` | [The guard of outgoing requests](integration-nodes-outgoing-guard.md) |
| `The host name 'NAME' could not be resolved (getaddrinfo: ...)` | [The guard of outgoing requests](integration-nodes-outgoing-guard.md) |
| `Only http and https addresses are allowed` | [HTTP request](node-http.md) |
| `HTTP 404 is not an accepted status (200-299)` | [HTTP request](node-http.md) |
| `The connection failed (ConnectError)` | [HTTP request](node-http.md) |
| `Secret SHOP_TOKEN does not exist` | [HTTP request](node-http.md) |
| `GitHub refused the token (HTTP 401)` | [GitHub, reading operations](node-github-read.md) |
| `Not found, or the token has no access: acme/nothing` | [GitHub, reading operations](node-github-read.md) |
| `Create comment is off: turn on 'Allow comments' on the node` | [GitHub, writing operations](node-github-write.md) |
| `The query is empty` | [Postgres](node-postgres.md) |
| `Could not connect to the database: the user or the password was refused` | [Postgres](node-postgres.md) |
| `The sandbox runner is not reachable: Execute Command and the Code node need it (see the security guide)` | [Execute Command](node-code.md) |
| `This node asks for network access, which the instance does not allow (OPENARTIFACT_CODE_NETWORK_ALLOWED)` | [Execute Command](node-code.md) |

## Related pages

- [Diagnosing a problem](troubleshooting-diagnose.md): how to read a failure when the message is not enough.
- [Failures and their kinds](execution-nodes-failures.md): the keyword (`error_kind`) a failed step carries.
