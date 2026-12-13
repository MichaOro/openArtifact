---
id: assistant-start
title: Starting a pipeline from the assistant
summary: How the assistant starts a pipeline on a card only after your confirmation in the window, once per confirmation and only a published version, what the answer says, and the rule that it never runs a draft, also not as a dry run.
order: 1950
since: 0.1.0
tags: [assistant, start_pipeline, confirm, confirmation, dry run, dry_run_graph, published, draft, queue]
---

# Starting a pipeline from the assistant

A start runs a pipeline with real rights: it may write to systems, send requests and use a model. That is why the assistant has no free hand here. It starts a pipeline only when **you** confirm it in the window, and only a **published** version. This page explains the confirmation, the start tool and the dry-run rule. Every other way to start is on [Starting a pipeline](pipelines-starting.md).

## Prerequisites

- The tool `start_pipeline` is switched on and **Allow writes** is on ([Settings of the assistant](assistant-settings.md)).
- The pipeline has a **published version** ([Draft, versions and publishing](pipelines-versions.md)).
- The card exists and no run works on it.

## The confirmation

The confirmation is **not text**. It is a one-start token that the application keeps in memory for the conversation, and only the application sets it, after a click of yours. No tool of the assistant can give, read or pass on a token, so a text in a card, a file, a comment or the output of an execution cannot make one.

1. You ask: "Start the pipeline on card 12."
2. The assistant calls `start_pipeline`. Without a token it starts nothing and answers "A start needs the user's confirmation: ask the user to confirm in the window". The conversation ends.
3. The window shows a block "The assistant wants to start a pipeline." with the card and the pipeline and two buttons, **Confirm** and **Decline**.
4. **Confirm** sends a short message ("Yes, start it.") with a flag, and the application gives the new run of the conversation **one** token before its first request to the model. The block shows "Starting, one moment." and then "Started: execution {execution} of {pipeline}." or "Not started: {reason}".
5. **Decline** sends "No, do not start it." and gives no token. The block shows "You declined the start."

Rules of the token:

- It is for **exactly one start**. It is used up by the first attempt, also when the start is refused for another reason: one confirmation, one try.
- It belongs to **that conversation**. A token of another conversation does not work.
- It ends with the **run it was given to**, after at most ten minutes, and when the application restarts. A click of long ago starts nothing.
- A message you type yourself carries no token. If you write "yes, start it" instead of pressing **Confirm**, the assistant asks again.
- The check comes first: without a token the answer is the same for an unknown card as for a known one.

## The start tool

`start_pipeline` takes `artifact` (the number of the card) and optionally `pipeline` (id, URL name or name), `stage` (needs the pipeline) and `action` (needs the stage). Without them it starts with what the card has: its own pipeline, stage and action, as **Start processing** does. It goes through the same call as the board tool `start_processing`, so the rules of a start are the same: a card that is already processed, the limit of executions at the same time, the emergency stop and the observe mode ([Starting a pipeline](pipelines-starting.md)). Like every tool that changes something it counts toward the write limit.

The answer has `started`, `queued`, `queue_position`, `artifact`, `pipeline`, `version` (the published number that runs), `execution`, `run_id`, `status`, `dry_run` (false), `observed` and `started_by`. When the limit of executions at the same time is reached the start is **queued** (`queued: true` with its `queue_position`) and begins by itself. The execution is recorded as started by `mcp`: the history has no separate origin for the assistant.

### Only a published version

A pipeline that was never published would run as its draft, unchecked work with real rights. So it is refused:

`"NAME" has never been published: only a published version is started. Ask the user to publish it; to check the draft use check_graph`

Publish the pipeline yourself ([Draft, versions and publishing](pipelines-versions.md)), then ask again. Other refusals keep the text of the start: for example an unknown pipeline is "Unknown pipeline 'NAME'. Available: ...", a card without a pipeline "The card has no pipeline: name one", and a stage or action without its parent "A stage or an action needs a pipeline".

## The dry-run rule

The tool `dry_run_graph` runs a **published** pipeline, or an action definition by itself, as a dry run: nodes that write are skipped ([Dry run and observe mode](pipelines-dry-run.md)). It needs no confirmation, but it is a tool that changes nothing outside, still offered only with **Allow writes**.

The assistant **never runs a draft**, also not as a dry run. A dry run still lets nodes that only read do their work (for example a GET request or a Code node marked as read only), and a deceived assistant could otherwise write such a node into a draft and run it without a click. So it refuses a draft and also a pipeline that was never published, because that would run the draft:

`A draft is not run by the assistant: use check_graph to verify it; the user tries a draft in the editor.`

Verify a draft with `check_graph`, and try it yourself with **Start dry run** in the editor.

## Related pages

[Starting a pipeline](pipelines-starting.md); [What the assistant may change](assistant-writes.md); [Typical messages of the assistant](assistant-mistakes.md).
