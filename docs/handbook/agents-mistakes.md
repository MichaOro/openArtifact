---
id: agents-mistakes
title: Agent messages and limits
summary: The messages of a failed or doubtful Agent node with what they mean and where the cure is explained, the habits behind most trouble with agents, and all limits of the chapter in one table.
order: 1190
since: 0.1.0
tags: [agent, error, message, limits, troubleshooting]
---

# Agent messages and limits

A failed Agent node says why in its step: a `reason` for people and an `error_kind` for a condition (`${(Ask).error_kind}`). A node that passed can still carry a **note**; read it. This page lists the messages by where they come from. Each row says what to do first and where the page with the whole story is.

## The agent or the node cannot run

These come when the run reaches the node. No request goes to a model.

| Message | Meaning and first cure |
|---|---|
| `No agent is chosen` | The node has no agent. Choose one in **Agent**. |
| `The agent of this node no longer exists` | The agent was deleted (or the node points at an unknown id). Choose another. |
| `Agent "NAME" has no published version` | The agent has only a draft. **Publish** it ([The agents page and the agent editor](agents-definitions.md)). |
| `Agent "NAME" is inactive` | Switch **Active** on. |
| `required input 'NAME' is not mapped` | Give the input a line `NAME = ...` in the node, or make it optional ([Inputs of an agent](agents-inputs.md)). |
| `required input 'NAME' is empty` | The reference in the line gave an empty text. Check the node it reads. |
| `input 'NAME' is not declared by the agent` | The node maps a name the agent does not declare. Remove the line. |
| `Model "M" is not enabled for provider "P"` | Switch the model on, or choose another ([Models and how one is chosen](llm-providers-models.md)). |
| `No provider is set and there is no default provider` | Make a provider the default, or choose one in the agent. |
| `Secret NAME does not exist` | The key of the provider is gone from the secret store ([When a request fails](llm-providers-errors.md)). |

## The model does not answer well

| Message | Meaning and first cure |
|---|---|
| `HTTP 401 ...`, `HTTP 403 ...` | The provider refuses the key. [When a request fails](llm-providers-errors.md). |
| `HTTP 404: not found (check the address and the model)` | A wrong model id or address. |
| `HTTP 429: rate limited ... (gave up after 4 attempts)` | The provider's limit. Wait, use another model, send less. |
| `Timeout after N s` | The model was too slow. Raise **Request timeout** or use a smaller prompt. |
| `Note: the model stopped at its token limit, the answer may be incomplete` | The answer was cut by **Max tokens** or by the model. Raise the limit, or ask for a shorter answer. |

## The loop

| Message | Meaning and first cure |
|---|---|
| `Note: the limit of N iterations was reached: ...` | A limit with **On limit** `wrap_up`. The answer may be incomplete. A narrower task, fewer tools ([The loop of an agent](agents-loop.md)). |
| `The limit of N iterations was reached` | The same with `fail`; the error kind is `iterations_limit`. Also `The token budget of N tokens was reached` (`budget_tokens`), `The time limit of N s was reached` (`budget_time`). |
| `No progress: the same call with the same result 8 times in a row` | The agent asks for the same thing again and again (`stalled`). Give it a better tool or prompt. |
| `Error: the tool NAME did not answer within N s` (to the model) | A tool took too long. The run goes on; the model sees the error. |
| `Note: Tool NAME: X not offered (it changes something and Allow writes is off)` | A tool you named is a write and **Allow writes** is off ([Agents and prompts](agents-and-prompts.md)). |
| `Error: there is no tool named X` (to the model) | The model called a tool it was not offered. |

## The answer

| Message | Meaning and first cure |
|---|---|
| `The answer did not fit the answer format, also after one correction: ...` | `result_invalid`. Describe the fields better in the prompt; use a stronger model ([The answer of an agent](agents-answer.md)). |
| `The agent did not report a result: it answered in text although its answer format asks for the tool report_result` | `result_missing`. The model does not call tools well. |
| `Note: a text does not fit the answer the run keeps, so it is the file answer_NAME.md ...` | Not a failure: read the file `${node:NAME.file:answer_NAME.md}`. |
| `Input card is mapped but no prompt uses it: the agent does not receive it` | A warning when you save the node: the prompt must use `${input.card}`. |

## External agents

| Message | Meaning and first cure |
|---|---|
| `External agents run in a job of the runner: this instance runs without one ...` | Needs the runner ([External coding agents](agents-external.md)). |
| `NAME is not installed yet. Install it in Settings, Personal (Runtimes)` | The program (Claude Code or OpenCode) is not installed. The operator installs it under Settings > Personal > Runtimes. |
| `The runtime Claude Code cannot use tool nodes: ...` | Remove the tool nodes, or use the internal runtime. |

## Habits behind most trouble

- **The prompt does not hold what the agent works on.** The agent answers anyway. [Explicit instead of implicit](explicit-instead-of-implicit.md), [Agents and prompts](agents-and-prompts.md).
- **A pass is taken for work done.** An agent can pass without a tool call or with an empty answer. [Catching a lazy agent](lazy-agent.md).
- **Too many tools.** The description of every tool goes with every request, and the model chooses worse among many.
- **A text answer that a later node must read.** Use an answer format.
- **A card text that is obeyed.** Text from outside can talk an agent into things: put it between markers, say it is to read, and give the agent no tool that writes if it reads from outside.

## Limits of the chapter

| What | Limit |
|---|---|
| Agents | 500 |
| Name of an agent | 100 characters; description 2000 |
| Inputs per agent | 30 |
| Lines of the mapping in a node | 30 |
| A prompt | the content length, 100,000 characters by default |
| Fields of an answer format | 30 |
| A text field of an answer; the whole answer kept in the context | 100,000 characters; 16 KiB (longer texts become files) |
| Output kept in the run context | 4 KiB (a reference reads the whole output; a longer answer is also `output.md`, up to 1 MiB) |
| Max iterations; time limit of the node | 500; 1800 s |
| Token budget | 1000 to 10,000,000 |
| Retries; request timeout | 0 to 4; 1 to 300 s |
| Result of one tool, kept in the step | the Tool result limit of the agent (100,000 characters unless set), at least 16 KiB |
| One tool call without an answer | 5 minutes |
| Max turns of Claude Code; time limit of an external run | 200; 3600 s |

## Related pages

- [Agents and artificial intelligence](agents.md) for the chapter as a whole.
