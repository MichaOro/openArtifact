---
id: execution-trace-limits
title: What the trace keeps and hides
summary: How secrets are kept out of a trace, what is cut and where each cut is marked, how long steps, rounds, activity and the change log are kept, what is never recorded, and how to copy a trace out as text or data.
order: 1840
since: 0.1.0
tags: [privacy, secrets, masking, limits, retention, export, copy, trace, cut]
---

# What the trace keeps and hides

A trace is useful because it holds real values, and that is also its danger. This page says what is hidden, what is cut, how long each record lives and how to take a trace out of the application. It collects what the other pages of the chapter only mention.

## Secrets are hidden

A secret (a stored credential, see [Variables and references](variables-and-references.md)) is replaced by `***` in every record that could show it:

| Record | What happens |
|--------|--------------|
| The result of a node that used a secret (HTTP, GitHub, Postgres, Execute Command) | The result is searched for the value and the value is replaced by `***`, in the output and in the reason. This is a safety net, not a promise: a node that may read a secret can always hand it on on purpose ([Passing data between nodes](passing-data.md)). |
| The rounds of an agent | Texts, arguments, results and prompts are masked for the secrets of the node, in every written form of the value, before anything is written. |
| The prompts left as files by an agent | The references are filled in and the secrets masked. |
| The change log of a definition | The value under a key that names a secret (`secret`, `password`, `token`, `api_key`, `authorization`, `credential`, `private_key`) is stored as `***`; and the log holds names, never values. |

The API key of a model provider is never part of a step, a snapshot or the log. A pipeline that has a secret written as plain text in a setting cannot be published ([Draft, versions and publishing](pipelines-versions.md)); keep it in the credential store and refer to it.

What is **not** masked: the text a user or a model typed (a card's body, a comment) and what a node made from it. Do not paste a secret there.

## What is cut, and how you see it

| What | Limit | How a cut shows |
|------|-------|-----------------|
| The output of one step | 960 Ki characters (the size of a value kept whole, **Settings > Personal > Execution**), or your lower limit **Longest stored output of a step** | `output_truncated` on the step and the line `Output cut at the limit of a step` |
| All stored outputs of one execution | 1024 Ki characters (the size of a value kept whole and 64 Ki, at least 1024 Ki), or your lower limit | The oldest outputs no later node maps become a note; an output a later node maps keeps its latest step whole ([Sizes and limits of data](passing-data-limits.md)) |
| One entry of an agent round (text, argument, result, prompt) | the limit of a step output | The text ends in `[truncated: N characters left out]`; a call says `cut` |
| All rounds of one execution | 8 MiB | A round keeps only its numbers and says `The text and the calls of this round were not kept: the limit for the rounds of this execution was reached` |
| The run context (what the register **Context** and a Code node's `context.json` show) | 64 KiB; 4 KiB of the output of one node | The oldest results lose output, then data, then the whole entry; `truncated` marks it. A reference to `.output` still reads the whole output ([Variables, expressions and run context](expressions-context.md)) |
| The steps in the run read of a card | the newest 200 (`node_results_truncated`) | The execution has all of them |
| A value in the activity and the change log | 80 characters | It ends in `…` |
| Entries of the activity of a card | 500 | The oldest are removed when a newer one is written |
| Entries of the change log of a definition | 500 | The same |

A cut is never silent. The first two limits are yours to set in **Settings > Personal**, tab **Data storage** ([What is kept and for how long](executions-retention.md)).

## What is not recorded

- No prices and no cost per run: only the tokens the provider reported.
- No streaming: an answer of a model arrives as a whole; there are no partial texts.
- No view of the application's own log: that log belongs to the operator and is not part of the pages.
- No arguments or results in the live events: `agent.tool_call` and `agent.turn` carry names, counts, states and times only.
- The files a node made for later nodes are listed with their path, size and checksum, never shown as text, and they are gone when the execution ends.

## How long it is kept

| Record | Kept until |
|--------|-----------|
| An execution, its steps, its context, its rounds | The execution is deleted: by hand, by a retention rule, by **Executions kept per artifact** (50 per card by default) or by the data limits. Emptying step data keeps the execution and its steps and removes their heavy text. |
| The activity of a card | 500 entries; with the card. Retention never touches it. |
| The change log of a definition | 500 entries; it stays when the definition is deleted. |
| Notifications and live events | Not stored. A page that is closed does not get them and a reload does not bring them back. |

## Copy a trace out

There is no button that exports a whole execution, but everything can be taken out.

- **Copy** buttons on the **Output** and **Data** of a step copy the whole text however far the block has scrolled (`Copied`; `Copying is not possible here` when the browser refuses). The window **Show error** has one too.
- The execution as data: `GET /api/tasks/ID/executions/EXECUTION` gives all steps with their outputs and the context in one JSON document. With an access token, a program reads it like this:

```text
curl -H "Authorization: Bearer TOKEN" http://HOST:PORT/api/v1/artifacts/12/executions/EXECUTION
```

- The rounds of an agent are the `turns` in `detail` of the step: `GET .../steps/STEP`.
- The activity and the change log are `GET .../activity` and `GET /api/pipelines/ID/changes`, 200 entries at a time.

## Related pages

- [Reading the steps of an execution](execution-trace-steps.md) and [The rounds of an agent in the trace](execution-trace-rounds.md).
- [Messages and limits of executions](executions-mistakes.md).
