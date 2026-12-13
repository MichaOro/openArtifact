---
id: troubleshooting-agents
title: An agent does not do what it should
summary: What to do when an Agent node fails before it asks the model, passes without doing the work, does not call a tool, loops or hits a limit, gives an answer that does not fit, or when the model server refuses, with the causes in order.
order: 2450
since: 0.1.0
tags: [troubleshooting, agent, tool, loop, limit, answer format, provider, model, error]
---

# An agent does not do what it should

An agent is a model that is given a prompt and, perhaps, tools. When it does not do what you expect, the cause is in one of four places: the setup of the node (before any request goes out), the prompt and the inputs, the tools, or the model server. The register **Trace** of the Agent node shows the prompt it was sent and every round ([The rounds of an agent in the trace](execution-trace-rounds.md)); read it first ([Diagnosing a problem](troubleshooting-diagnose.md)).

## The node fails before the first request

The step fails at once and no request goes to a model. The reason names the thing that is missing:

| Reason | Cause | Cure |
|--------|-------|------|
| `No agent is chosen` / `The agent of this node no longer exists` | The node has no agent, or it was deleted. | Choose an agent in **Agent**. |
| `Agent "NAME" has no published version` | The agent has only a draft. | **Publish** it ([The agents page and the agent editor](agents-definitions.md)). |
| `Agent "NAME" is inactive` | The switch **Active** is off. | Switch it on. |
| `required input 'NAME' is not mapped` / `required input 'NAME' is empty` | The node has no line for a required input, or the line gave an empty text. | Map it in the node, or check the node it reads ([Inputs of an agent](agents-inputs.md)). |
| `Model "M" is not enabled for provider "P"` | The model is not switched on. | Switch it on, or choose another ([Models and how one is chosen](llm-providers-models.md)). |
| `No provider is set and there is no default provider` | Nothing says which server to ask. | Make a provider the default, or choose one in the agent ([Adding a provider](llm-providers-setup.md)). |
| `Secret NAME does not exist` | The key of the provider is gone from the credentials. | Store it again, then **Test** the provider ([When a request fails](llm-providers-errors.md)). |

## The agent passes but did not do the work

The step is green and the answer is empty, vague or about nothing in particular. The causes, in order:

1. **The prompt does not hold what the agent works on.** An input is mapped but no prompt uses it: the agent never receives it. The editor warns when you save the node. Use `${input.NAME}` in the prompt ([Explicit instead of implicit](explicit-instead-of-implicit.md)).
2. **The agent did not use its tools.** In the data of the step the field `tools` is **missing** when no tool was used, and `iterations` is 1. A pass is not proof of work ([Catching a lazy agent](lazy-agent.md)).
3. **The answer was cut.** The step carries `Note: the model stopped at its token limit, the answer may be incomplete`. Raise **Max tokens** or ask for a shorter answer.
4. **A limit ended the loop.** With **On limit** `wrap_up` the step passes with a note that starts `Note: the limit of N iterations was reached`. Read the note.

Check afterwards, with an If node on the data of the step, that the agent did what it had to; the page [Catching a lazy agent](lazy-agent.md) builds that.

## The agent does not call a tool

| What you see | Cause | Cure |
|--------------|-------|------|
| The agent never calls a tool that you attached | The tool is not connected to the **Tools** port of the Agent node. | Draw the connection ([Connections and ports](graph-editor-connections.md)). |
| `Note: Tool NAME: X not offered (it changes something and Allow writes is off)` | The tool changes something and **Allow writes** is off. | Switch **Allow writes** on, only where you want writes ([Agents and prompts](agents-and-prompts.md)). |
| The model answers in text and calls nothing | A model without tool calling cannot use tools. Or there are too many tools: the description of each goes with every request. | Choose a model that supports tools; offer fewer tools ([What the agent sees and how often it may call](agent-tools-calls.md)). |
| `Error: there is no tool named X` (the model sees it) | The model called a name it was not offered: a held-back write, or a name it made up. | Check the tool names the model is told. |
| `The runtime Claude Code cannot use tool nodes: ...` | An external coding agent cannot use the tool nodes of a pipeline. | Remove the tool nodes, or use the internal runtime ([External coding agents](agents-external.md)). |

A single call that goes wrong does not end the run: the model sees `Error: ...` and may try again ([What the agent sees and how often it may call](agent-tools-calls.md), "When a call goes wrong").

## The agent loops or hits a limit

An agent asks the model once for every round, and a round may call tools. Four limits end the loop: **Max iterations**, the **Time limit** of the node, the **Token budget**, and no progress ([The loop of an agent](agents-loop.md)).

| Reason | Kind | What it says |
|--------|------|--------------|
| `The limit of N iterations was reached` | `iterations_limit` | The agent needed more rounds than allowed. |
| `The token budget of N tokens was reached` | `budget_tokens` | It used more tokens than allowed. |
| `The time limit of N s was reached` | `budget_time` | The node ran out of time. |
| `No progress: the same call with the same result 8 times in a row` | `stalled` | The agent asks for the same thing again and again. |

These fail the step only with **On limit** `fail`. With `wrap_up` (the default) the step passes with a note and may be incomplete. The cure is a narrower task, fewer tools, or a better description of the tool so that the agent stops asking for the same thing. Raise a limit only when the work is meant to be long.

## The answer does not fit

An agent with an answer format must report its fields through a tool. Two reasons come from there:

| Reason | Kind | Cure |
|--------|------|------|
| `The answer did not fit the answer format, also after one correction: ...` | `result_invalid` | Describe the fields better in the prompt; try a stronger model ([The answer of an agent](agents-answer.md)). |
| `The agent did not report a result: it answered in text although its answer format asks for the tool report_result` | `result_missing` | The model does not call tools well. Choose another model. |

## The model server refuses or is slow

The reason starts with `HTTP` and the status. Only some failures are tried again: network errors, timeouts and `408`, `429` and `5xx` are; `400`, `401`, `403` and `404` are not ([When a request fails](llm-providers-errors.md)).

| Reason | Cause | Cure |
|--------|-------|------|
| `HTTP 401: the provider did not accept the API key` | A wrong or revoked key. | Change the key under the credentials, then **Test** the provider. |
| `HTTP 403: the provider refused the request (the key has no access)` | The key may not use this model. | Choose another model, or another key. |
| `HTTP 404: not found (check the address and the model)` | A wrong address or a model id the server does not know. | Check the model on the list of models. |
| `HTTP 429: rate limited` | Too many requests or tokens, or a limit of the account. | Wait, send less, use another model. The note adds `(gave up after 4 attempts)`. |
| `Timeout after N s` | The server was too slow. | Raise **Request timeout** or shorten the prompt. |

No other model is tried after a failure. OpenArtifact never changes the model for you ([When a request fails](llm-providers-errors.md), "What OpenArtifact does not do").

## An external coding agent does not start

| Reason | Cause | Cure |
|--------|-------|------|
| `External agents run in a job of the runner: this instance runs without one ...` | The instance has no runner. | The operator sets it up ([External coding agents](agents-external.md)). |
| `NAME is not installed yet. Install it in Settings, Personal (Runtimes)` | The program (Claude Code or OpenCode) is not installed. | The operator installs it under **Settings > Personal > Runtimes**. |

## Related pages

- [Agent messages and limits](agents-mistakes.md): the full table.
- [Index of messages](troubleshooting-messages.md).
