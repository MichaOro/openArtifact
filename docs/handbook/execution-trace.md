---
id: execution-trace
title: Execution trace and activity
summary: What OpenArtifact records while a run works and when a card or a definition changes, the words step, round, activity and change log, the pages of this chapter, and where to look first.
order: 1800
since: 0.1.0
tags: [trace, activity, change log, steps, rounds, history, privacy, chapter]
---

# Execution trace and activity

When something went wrong you want to know what happened, in what order, and who did it. OpenArtifact records three different things for that, and this chapter keeps them apart. [Executions and monitoring](executions.md) is about the execution as a whole; this chapter is about what is written inside it and around it.

## The words of this chapter

| Word | What it is |
|------|-----------|
| Step | One node that ran in an execution, with its outcome, output, reason and times. Steps in the order they ran are the **path** of the execution. |
| Pass | One time through a node that ran more than once (a loop, a For Each, a retry). |
| Round | One request of an agent to its model, with the tool calls it asked for. |
| Trace | The register **Trace** of the flow page: the rounds of an Agent node, newest first. In this handbook "the trace of an execution" is the steps plus these rounds. |
| Run context | The variables and the latest result of each node, as the run holds them. |
| Activity | The record of what changed on a card and who did it, in the tab **History** of the card. |
| Change log | The record of what changed in a pipeline, an action definition, a guard or an agent, in its tab **Changes**. |
| Channel | How a change came in: the browser (`user`), the program interface (`api`), the MCP server (`mcp`), a run, the system or the assistant. |

## The pages of this chapter

- [Reading the steps of an execution](execution-trace-steps.md): every field of a step, the path, passes, times, the context and how to get it all as data.
- [The rounds of an agent in the trace](execution-trace-rounds.md): the register **Trace**, its lines, **Prompt, estimated**, search, the live pill and its limits.
- [The activity of a card and the change log of a definition](execution-trace-activity.md): what each records, who did it, which channels exist, and the filters.
- [What the trace keeps and hides](execution-trace-limits.md): secrets as `***`, what is cut, how long things are kept, and how to copy a trace out.
- [Following a failure](execution-trace-find.md): a walk through a failed run, from the list to the reason.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Find the step that failed and read its reason | [Following a failure](execution-trace-find.md) |
| Know what a field of a step means (`port`, `attempts`, `error_kind`) | [Reading the steps of an execution](execution-trace-steps.md), section "What a step holds" |
| See what an agent asked its model, round by round | [The rounds of an agent in the trace](execution-trace-rounds.md) |
| Understand the line `Prompt, estimated` | [The rounds of an agent in the trace](execution-trace-rounds.md), section "The request line" |
| Find out who moved a card or changed its stage | [The activity of a card and the change log of a definition](execution-trace-activity.md) |
| See who changed a pipeline and how | [The activity of a card and the change log of a definition](execution-trace-activity.md), section "The change log of a definition" |
| Be sure a secret does not show in a trace | [What the trace keeps and hides](execution-trace-limits.md) |
| Copy a whole execution out as data | [What the trace keeps and hides](execution-trace-limits.md), section "Copy a trace out" |
| Know how long a trace is kept | [What the trace keeps and hides](execution-trace-limits.md), section "How long it is kept" |
