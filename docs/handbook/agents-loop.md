---
id: agents-loop
title: The loop of an agent
summary: How an Agent node asks, calls tools and asks again, what ends the loop (an answer, a limit, no progress, a failed request, a stop), which limit fails the step with which error kind, and how to test it in a pipeline.
order: 1140
since: 0.1.0
tags: [agent, loop, rounds, tools, limits, iterations, token budget, stalled, stop, error kind]
---

# The loop of an agent

An agent node is a loop. The model is asked; if its answer calls tools, the tools run, their results go back, and the model is asked again; the loop ends when the model answers without a tool call. An agent without tool nodes makes one request and is done. This page says what ends the loop and what each way of ending looks like in the step. The numbers (defaults and ranges of the limits) are in the table of [Agents and prompts](agents-and-prompts.md), section "Limits and cost", and are not repeated here.

## One round

1. The node sends the prompts, the descriptions of the tools and everything said so far. A model has no memory: **every request sends the whole conversation again**.
2. The model answers with text, or with one or more **tool calls**.
3. Every tool call of the answer runs, one after the other. Its result is added to the conversation, cut to what the model may read ([Agents and prompts](agents-and-prompts.md), section "The context grows with every tool result").
4. A call that fails (an unknown tool, a refusal, a timeout) does not fail the node. It goes back as a text that starts with `Error:`, and the model may try something else. A tool that does not answer is stopped after 5 minutes (or the time left) and becomes `Error: the tool NAME did not answer within N s`.
5. The node asks again.

A tool that cannot be used at all (a server that refuses the token, a tool whose settings do not agree) fails the node **before** the first request, with the name of the tool in the reason.

## What ends the loop

| What happens | What the step shows |
|---|---|
| The model answers without a tool call | The answer is the output. The normal end. `finish_reason` is `stop`. |
| With an answer format: the model reports an answer that fits | The checked fields are the data ([The answer of an agent](agents-answer.md)). |
| A limit is reached: **Max iterations**, the **Time limit** of the node, the **Token budget** | **On limit** decides: `wrap_up` (default) makes one more request without tools and the step **passes** with a note that the answer may be incomplete; `fail` ends the step at once. |
| **No progress**: the same call with the same result 8 times in a row | The same, with the limit named `stalled` / no progress. |
| A request fails for good after tools ran (the model could not answer a long prompt) | One more request from a shorter conversation; the node fails only when that fails too, with both reasons. |
| A tool or the setup of a tool cannot be used at all | The node fails before the first request. |
| The run is stopped | The request or the wait ends at once and the run is `stopped`. Nothing is asked after the stop. |

**Max iterations** counts the requests the node makes when it has tools. It is a safety net, not a plan: a healthy agent ends by answering. The **Repeat note after** setting adds a line for the model from the n-th identical call; it blocks nothing.

## The error kinds of a limit

With **On limit** = `fail` the step fails with a reason and an **error kind**, which a later node can read as `${(Ask).error_kind}` in an If or a Switch:

| Limit | `error_kind` | Reason |
|---|---|---|
| **Max iterations** | `iterations_limit` | `The limit of 2 iterations was reached` |
| **Token budget** | `budget_tokens` | `The token budget of 1000 tokens was reached` |
| **Time limit** of the node | `budget_time` | `The time limit of 1 s was reached` (the number is yours) |
| No progress | `stalled` | `No progress: the same call with the same result 8 times in a row` |

(With `wrap_up` the same limits end the step as a pass; the note starts `Note: the limit of 2 iterations was reached: ...` and is in [Agents and prompts](agents-and-prompts.md).)

## Example: a budget that stops the run

An agent **Reader** has the user prompt `Read the card with get_artifact and tell me its title.`, the setting **Token budget** 1000, **On limit** `fail`, and a tool node **Board** (OpenArtifact MCP, tools `get_artifact` only). The action is Trigger, **Ask** (the Agent node), Output. The first answer of the model calls the tool and uses 1100 tokens, so the budget is gone after one round:

```text expected=err-budget
The token budget of 1000 tokens was reached
```

The step has the error kind `budget_tokens` and the node asked the model once. With **On limit** = `wrap_up` the same run asks once more, without tools, and passes with a note.

## Example: the same call again and again

The same agent without a budget, and a model that keeps asking for card 1 and gets the same result. From the 3rd identical call the model reads the note `[System note: You have made exactly this call 3 times in this run; the result has not changed.]` after the result; at the 8th call in a row with the same result the loop gives up asking for tools. With **On limit** = `fail`:

```text expected=err-stalled
No progress: the same call with the same result 8 times in a row
```

With the default `wrap_up` the model is asked for its answer without tools, and the step passes:

```text expected=note-stalled
Note: no progress: the same call with the same result 8 times in a row was reached: this answer was written without tools from what the agent had found by then and may be incomplete
```

## Reading what happened

Open the step ([What the execution shows of an agent](agents-run.md)): the number of `iterations`, the tool calls of every round with their arguments and results, and the note or reason of the limit. A step that passed with a note is not a clean pass: read the note.

## Limits

- At most 500 iterations, at most 1800 seconds for the node, a token budget of at most 10,000,000.
- A tool result is read by the model up to the **Tool result limit** (default 100,000 characters, no upper limit); the step keeps the result as the model read it.
- The limits judge numbers, not the health of a run. A rule that stops an agent by what it does is a guard (a later chapter).

## Related pages

- [The Agent node](node-agent.md) and [The answer of an agent](agents-answer.md).
- [Catching a lazy agent](lazy-agent.md): when an agent passes without having worked.
