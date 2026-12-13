---
id: node-agent
title: The Agent node
summary: Run a published agent in an action, map its inputs, override its prompts, model and limits for this node, attach tools, and read the answer and the data it leaves; with the ports, the settings and the messages of a node that cannot run.
order: 1105
since: 0.1.0
tags: [agent, node, ai, inputs, overrides, tools, answer, model]
---

# The Agent node

The **Agent node** (group AI of the **+** menu) asks a language model, lets it use the tools attached to the node, and leaves the final answer as its output. It runs a **published agent** ([The agents page and the agent editor](agents-definitions.md)); the node itself adds only the values of the inputs and, when you want, settings of its own.

## When to use it

- Use it for work that needs reading and judging text: summarise, classify, extract, decide, draft.
- Do not use it for an exact transformation: the nodes of [Data and transformation nodes](data-nodes.md) do that cheaply and identically.
- The node does not know the card of its run: whatever the agent works on must reach its prompt ([Explicit instead of implicit](explicit-instead-of-implicit.md)).

## Before you start

- A **provider** with a model that is switched on ([LLM providers and models](llm-providers.md)), or an agent that uses an external runtime ([External coding agents](agents-external.md)).
- A **published** agent that is **active**.

## Settings

<!-- node-reference: agent settings -->
**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Agent | `agent_id` | text, up to 36 characters | empty | Core | The agent this node runs (managed under Agents). |
| Inputs | `inputs` | text, several lines, up to the [content length](references-limits.md) | empty | Core | One 'name = value' per line for the inputs the agent declares. The value is text and may hold ${node.NAME.output}, ${node.NAME.data.key}, ${var.name} or ${card.name}; no secrets. May hold references. |
| Use system prompt | `system_prompt_enabled` | on or off | none | Core | If not set, the value comes from the agent. |
| System prompt | `system_prompt` | text, several lines, up to the [content length](references-limits.md) | none | Optional | May hold references. If not set, the value comes from the agent. |
| User prompt | `user_prompt` | text, several lines, up to the [content length](references-limits.md) | none | Optional | May hold references. If not set, the value comes from the agent. |
| Runtime | `runtime` | choice: `internal`, `claude_code`, `opencode` | none | Optional | Where the agent runs: Internal is OpenArtifact itself; Claude Code and OpenCode are coding-agent CLIs that run in a runner job. Settings of another runtime must stay empty. If not set, the value comes from the agent. |
| External provider | `ext_provider` | choice: `anthropic`, `opencode`, `openrouter`, `openai` | none | Optional | If not set, the value comes from the agent. |
| Model key secret | `ext_secret` | text, up to 64 characters | none | Optional | The NAME of the stored secret that holds the model key, never the key. Empty only for a free OpenCode model. If not set, the value comes from the agent. |
| Model server (gateway) | `ext_gateway` | text, up to 500 characters | none | Optional | If not set, the value comes from the agent. |
| Repository | `repo` | text, up to 500 characters | none | Optional | The repository the run clones (a plain https address); empty - no repository. May point at a card field (${card.NAME}), which the pipeline then needs. May hold references. If not set, the value comes from the agent. |
| Base branch | `base` | text, up to 200 characters | none | Optional | The branch the run starts from (main when empty); the run works on a new branch. May point at a card field. May hold references. If not set, the value comes from the agent. |
| Branch | `branch` | text, up to 200 characters | none | Optional | The name of the new branch; empty - a name of its own. May hold references. If not set, the value comes from the agent. |
| Push branch | `push` | on or off | none | Optional | If not set, the value comes from the agent. |
| Git credential | `git_secret` | credential of the type `github_pat` | none | Optional | The GitHub token the run clones and pushes with; it is sent only to the host of its credential's GitHub server. Empty - no token (a public repository, read only). If not set, the value comes from the agent. |
| Max turns | `max_turns` | whole number, 1 to 200 | none | Optional | How many turns the CLI may take (Claude Code only; OpenCode has no such limit and ends at the time limit). If not set, the value comes from the agent. |
| Bare mode | `bare` | on or off | none | Optional | No hooks, MCP servers, plugins or CLAUDE.md of the repository run. Keep it on for a repository you do not trust. If not set, the value comes from the agent. |
| Time limit (seconds) | `timeout_seconds` | whole number, 1 to 3600 | none | Optional | If not set, the value comes from the agent. |
| Provider | `provider_id` | text, up to 36 characters | none | Optional | If not set, the value comes from the agent. |
| Model | `model` | text, up to 200 characters | none | Optional | If not set, the value comes from the agent. |
| Fallback provider | `fallback_provider_id` | text, up to 36 characters | none | Optional | Empty - the main model's provider. If not set, the value comes from the agent. |
| Fallback model | `fallback_model` | text, up to 200 characters | none | Optional | The model that may take over when the main one fails. An empty text clears the agent's. If not set, the value comes from the agent. |
| Temperature | `temperature` | number, 0 to 2 | none | Optional | If not set, the value comes from the agent. |
| Max tokens | `max_tokens` | whole number, 1 to 8192 | none | Optional | If not set, the value comes from the agent. |
| Request timeout (seconds) | `request_timeout_seconds` | whole number, 1 to 300 | none | Optional | If not set, the value comes from the agent. |
| Time limit (seconds) | `total_timeout_seconds` | whole number, 1 to 1800 | none | Optional | If not set, the value comes from the agent. |
| Retries | `retries` | whole number, 0 to 4 | none | Optional | If not set, the value comes from the agent. |
| Max iterations | `max_iterations` | whole number, 1 to 500 | none | Optional | A safety net, not a goal (default 100). At the limit the agent writes its answer from what it has found, without tools. If not set, the value comes from the agent. |
| Token budget | `token_budget` | whole number, 1000 to 10000000 | none | Optional | The most tokens all requests of one run may use. Not set - no budget; at the budget the agent answers from what it has. If not set, the value comes from the agent. |
| Repeat note after | `repeat_hint_after` | whole number, 0 to 1000 | none | Optional | From which identical call in a run the model reads a system note after the result (not set: 3, 0: no note); it blocks nothing. If not set, the value comes from the agent. |
| On limit | `on_limit` | choice: `wrap_up`, `fail` | none | Optional | What a reached limit does. Wrap up writes the answer from what the agent found; Fail ends the step with the error kind budget_tokens, budget_time, iterations_limit or stalled. If not set, the value comes from the agent. |
| Tool result limit | `tool_result_chars` | whole number, from 500 | none | Optional | How many characters of one tool result the model reads (default 100000, no upper limit); older results are shortened more. The step keeps the result. If not set, the value comes from the agent. |
| Answer format | `answer_format` | list of fields | none | Optional | The shape of the final answer. The model reports these fields through a tool and the server checks them; they become the node's data. If not set, the value comes from the agent. |
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Continue (`continue`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Continue goes on through On Pass and keeps the error as data. Error output goes on through On Fail, which shows only then. |
| Retry on fail | `retry` | retry rule | none | Optional | Tries this node again when it fails; the run does not start over. A write that is tried again (HTTP, Postgres, GitHub) can happen twice. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.
<!-- /node-reference -->

## Ports and result

<!-- node-reference: agent ports -->
**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Input | Tools (drawn at the bottom) | `tools` | always |
| Output | On Pass | `pass` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |
<!-- /node-reference -->

<!-- node-reference: agent result -->
**Result**

- The node leaves an output and data that later nodes can refer to.
- Keys of its data that the editor suggests when you write a reference to it: `model`, `usage.total_tokens`, `finish_reason`, `iterations`. Which of them a run really leaves can depend on the settings; the text of the page says it per setting.
- Files it leaves under a fixed name: `output.md`, `system_prompt.md`, `user_prompt.md`.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## Step by step

1. In the action editor choose **+**, group **AI**, **Agent**, and put the node between the nodes before and after it.
2. In **Agent** choose the agent. The node shows its published version and offers **Open agent**. A node without an agent fails.
3. In **Inputs** give every input of the agent a value, one `name = value` line each ([Inputs of an agent](agents-inputs.md)).
4. Set what only this node should change, if anything ("Overrides" below).
5. Connect **Input** to the node before it and **On Pass** to the next one. For tools, drag from the **Tools** port at the bottom of the node to the port of a tool node.
6. Choose what a failure does under **If the node fails** ("Failure" below).

## Overrides

A setting marked "If not set, the value comes from the agent" in the table is the agent's until the node sets its own. In the node window such a setting is **Inherited** and shows the agent's value; a change makes it **Overridden**; **Use the agent's value for ...** or **Reset all N overrides** goes back. In the stored settings of the node an override is a key; setting it to `null` resets it.

- When the agent is published again, the settings the node does **not** override follow with the next execution; **Publish** lists the nodes that override a changed setting.
- The prompts, the model, the limits, the answer format and the runtime settings can be overridden. The version cannot: the node runs the newest published one, frozen when the execution starts.
- The step lists the overrides the node used (`detail.overrides`).

## Example: summarise the card

The agent **Summarise** has one input `card` and this user prompt:

```text setting=node-agent.agent.user_prompt
Summarise the card titled "${input.card}" in one sentence.
```

The action has the nodes Trigger, **Ask** (an Agent node) and Output:

```text example=node-agent
Trigger.out -> Ask.in
Ask.pass -> Output.pass
```

The node maps the input to the title of the card:

```text setting=node-agent.Ask.inputs
card = ${card.title}
```

On the card **Release plan** the model receives:

```text expected=node-agent-prompt
Summarise the card titled "Release plan" in one sentence.
```

Later nodes read the answer as `${(Ask).output}` and these keys as `${(Ask).data.KEY}`:

```text expected=node-agent-output step=Ask
A plan to release the product.
```

```json expected-data=node-agent-data step=Ask
{"agent_version": 1, "attempts": 1, "finish_reason": "stop", "iterations": 1, "model": "small", "provider": "Local", "usage": {"completion_tokens": 7, "prompt_tokens": 11, "total_tokens": 18}}
```

## What the node leaves

- **Output**: the final answer as text. A later node reads all of it; it is also a file ([The answer of an agent](agents-answer.md)).
- **Data**: `model`, `provider`, `usage` (the tokens), `finish_reason`, `iterations`, `max_iterations` (the limit that applied), `limit_reached` (empty, or which limit ended the work: `iterations`, `time`, `tokens` or `no_progress`), `attempts`, `agent_id` and `agent_version`; with a fallback also `fallback_used`; with an answer format also its fields; with tools also `tools`, one entry per tool node with its calls and errors.
- **While it works**: after about half and four fifths of **Max iterations**, and after the last round, a short note follows the result (`Progress: round 50 of 100 ...`); a limit of 2 or less has none.
- **Files**: `output.md` (only for a long answer), `user_prompt.md` and `system_prompt.md` (the prompts as sent, made when another node reads them), and `answer_NAME.md` for a long field of an answer format.

## Failure

**Retry on fail** repeats the whole node, requests and tool calls included, so a tool that writes can run twice. A failed node leaves a `reason` and an `error_kind` a later node can test ([Agent messages and limits](agents-mistakes.md)).

## Messages

A node that cannot run does not stop the start of the execution: it fails with its reason when the run reaches it, and no request is sent to a model.

```text expected=err-no-agent
No agent is chosen
```

```text expected=err-not-published
Agent "Draft only" has no published version
```

Others of this family are `Agent "NAME" is inactive`, `The agent of this node no longer exists`, and the provider and model messages of [Models and how one is chosen](llm-providers-models.md). The editor warns beforehand when it can (`The agent is inactive: the node will fail.`, `Nothing is published yet: the node will fail.`).

## Limits

- The mapping of the inputs: at most 30 lines (`At most 30 inputs`).
- A prompt of the node: at most the content length, as the agent's.
- Tool nodes attached to an agent with an external runtime fail the node ([External coding agents](agents-external.md)).

## Related pages

- [Inputs of an agent](agents-inputs.md), [The answer of an agent](agents-answer.md), [The loop of an agent](agents-loop.md).
- [Agents and prompts](agents-and-prompts.md) for prompts that name the card and tools that need its number.
