---
id: agents-run
title: What the execution shows of an agent
summary: Where to open the step of an Agent node and what it holds (the answer, the prompts as sent, the inputs, every round with its tool calls, the attempts and the tokens), how tool nodes show in the flow, and what is not recorded.
order: 1150
since: 0.1.0
tags: [agent, step, execution, history, tool calls, tokens, trace, prompts as sent]
---

# What the execution shows of an agent

When an agent did something you did not expect, do not guess: open its step. The execution keeps what the node sent, what came back, and what the tools did. This page lists what is there. The trace of a whole execution is the subject of a later chapter; here is only what belongs to an Agent node.

## Where to find it

Open the card, then its history (or the flow of the execution), and click the step of the Agent node. While the agent still runs, the panel of the selected node has the register **Trace**, which shows the rounds as they happen (the newest at the top, **Show more rounds** for the earlier ones). The finished step has the whole story.

## What the step holds

| Part | What it is |
|---|---|
| The answer | The output of the node, up to the limit the step keeps (Settings > Personal > Data storage), cut visibly beyond it. |
| Model, provider | What was used (`data.model`, `data.provider`) and the version of the agent (`data.agent_version`). |
| Tokens | The numbers the provider reported ([Tokens in When a request fails](llm-providers-errors.md)). |
| **Request (prompts, inputs, attempts)** | Opens what was really sent. |
| The note or the reason | A limit that was reached, a tool that was not offered, a file that was made. |

**Request (prompts, inputs, attempts)** holds:

- **User prompt as sent** and **System prompt as sent**: the prompts after every reference was replaced. This answers "what did the agent see?".
- **Inputs**: every input with its **Source** and its **Value**, and whether it was mapped, a default or from the artifact.
- **Tool calls**: for every round the **Tool**, its **Arguments**, its **Result** and how long it **Took**.
- **Attempts**: every try of a request with its duration, HTTP status, error and the time it then waited.
- The settings in effect (limits, model, temperature) and the overrides of the node.

The same step is available as data: `GET /api/tasks/ID/executions/ID/steps/ID` gives the step with its `detail`, whose keys are `agent`, `provider`, `model`, `overrides`, `settings`, `inputs`, `system_prompt`, `user_prompt`, `attempts`, `usage`, `finish_reason`, `duration_ms` and `turns` (the rounds). Lists of steps do not carry the detail.

## The rounds

Each round of the loop is one entry of `turns`: the start of the answer text, the `finish_reason`, the tokens of the request, the `tool_calls` and the attempts. A tool call has its `tool`, `arguments` and `result` (as the model read it, at most the Tool result limit of the agent), `error` (true when the result is an error), `duration_ms`, the tool node it went to (`node_id`, `node_name`) and, for a call made again and again, a `hint` and `repeats`.

```json expected-data=turn-keys step=Ask
["args_key", "arguments", "duration_ms", "error", "id", "node_id", "node_name", "result", "result_chars", "result_cut", "tool"]
```

The same shows in the **Trace**, where each model request also has a line **Prompt, estimated**: the prompt split into **fixed** (the prompts), **tools** (the descriptions of the tools), **history** (what was said so far) and **results** (what the tools returned, and how many were **cut**). The parts are estimates (about four characters make a token) and are marked `~`. This is where the cost of a run shows: every round sends everything again ([The loop of an agent](agents-loop.md)).

**Cached tokens.** When the provider reports how many prompt tokens it read from its own cache, the request line shows **cached N**; the header adds the total and its share of the prompt. OpenArtifact does not switch caching on and sends nothing different for it. A provider that says nothing shows no number, never a 0.

## The tool nodes in the flow

In the flow of an execution, a tool node the agent used is **green** when all its calls went well and **red** when at least one failed; the badge counts the calls (`9 calls, 1 failed`). A tool the agent never called stays dim and dashed. The step keeps a summary per tool node in `data.tools`:

```json expected-data=tools-data step=Ask
[{"calls": 1, "errors": 0, "name": "Board"}]
```

(each entry also holds the `node` id.)

## Files of the node

An Agent node leaves files for later nodes when they ask: `user_prompt.md` and `system_prompt.md` (the prompts as sent, since 0.5.0) and `output.md` and `answer_NAME.md` for a long answer ([The answer of an agent](agents-answer.md)). The step shows their names, sizes and the start of the checksum, never their text. The files live as long as the execution.

## What is not recorded

- **Costs.** There are no prices and no cost per run: only tokens. (External agents report a cost if the CLI does: [External coding agents](agents-external.md).)
- **Streaming.** The answer arrives as a whole; there are no partial texts.
- **The key.** The API key is never part of the step, the snapshot or the log.
- The prompts are **not** in the run context. A prompt may be as long as the content length (100,000 characters by default) and the context holds only 64 KiB for everything.
- The detail of a step is deleted with its execution.

## Related pages

- [Agents and prompts](agents-and-prompts.md), section "Read a run": the same panel used to find the wrong card.
- [The loop of an agent](agents-loop.md) and [When a request fails](llm-providers-errors.md).
