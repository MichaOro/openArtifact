---
id: node-agent
title: The Agent node
summary: Run a published agent in an action, map its inputs, override its prompts, model and limits for this node, attach tools, and read the answer and the data it leaves; with the ports, the settings and the messages of a node that cannot run.
order: 1105
since: 0.1.0
tags: [agent, node, ai, inputs, overrides, tools, answer, model]
---

# The Agent node

The **Agent node** (group AI of the **+** menu) asks a language model, lets it use the tools attached to the node, and leaves the final answer as its output. It runs a **published agent** ([The agents page and the agent editor](agents-definitions.md)); the node adds input values and settings of its own.

## When to use it

- Use it for work that needs reading and judging text: summarise, classify, extract, decide, draft. Not for an exact transformation: the nodes of [Data and transformation nodes](data-nodes.md) do that.
- The node does not know the card: whatever the agent works on must reach its prompt ([Explicit instead of implicit](explicit-instead-of-implicit.md)).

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
| External provider | `ext_provider` | choice: `anthropic`, `opencode`, `openrouter`, `openai`, `anthropic-bearer`, `openai-compatible` | none | Optional | If not set, the value comes from the agent. |
| Model key secret | `ext_secret` | text, up to 64 characters | none | Optional | The NAME of the stored secret that holds the model key, never the key. Empty only for a free OpenCode model. If not set, the value comes from the agent. |
| Model server (gateway) | `ext_gateway` | text, up to 500 characters | none | Optional | If not set, the value comes from the agent. |
| Repository | `repo` | text, up to 500 characters | none | Optional | Repository to clone, as owner/repository (MichaOro/openArtifact) or full https address; empty - none. Takes ${card.NAME} or ${input.NAME}. May hold references. If not set, the value comes from the agent. |
| Base branch | `base` | text, up to 200 characters | none | Optional | The branch a new branch starts from (main when empty). Takes ${card.NAME} or ${input.NAME}. May hold references. If not set, the value comes from the agent. |
| Branch | `branch` | text, up to 200 characters | none | Optional | The branch the run works on; one that exists is continued, empty makes a new one. Takes ${card.NAME} or ${input.NAME}. May hold references. If not set, the value comes from the agent. |
| Missing branch | `branch_missing` | choice: Create from base (`create`), Fail the step (`fail`) | none | Optional | What a run does when the Branch is not there: create it from base, or fail. Failing needs a Branch. Shown only when Branch is set. If not set, the value comes from the agent. |
| Target | `target` | text, up to 200 characters | none | Optional | The branch the work goes back to; fetched with its history, never pushed to, and empty means none. Takes ${card.NAME} or ${input.NAME}. May hold references. If not set, the value comes from the agent. |
| Bring in target | `bring_in` | on or off | none | Optional | Shown only when Target is set. If not set, the value comes from the agent. |
| Push branch | `push` | on or off | none | Optional | If not set, the value comes from the agent. |
| Git credential | `git_secret` | credential of the type `github_pat` | none | Optional | The GitHub token the run clones and pushes with; it is sent only to the host of its credential's GitHub server. Empty - no token (a public repository, read only). If not set, the value comes from the agent. |
| Max turns | `max_turns` | whole number, 1 to 200 | none | Optional | Empty - no limit. Set a number to limit the turns (Claude Code only; OpenCode ends at the time limit). If not set, the value comes from the agent. |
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

1. Choose **+**, group **AI**, **Agent**, and put the node in the chain.
2. In **Agent** choose the agent; the node shows its published version and offers **Open agent**.
3. In **Inputs** give every input of the agent a value, one `name = value` line each ([Inputs of an agent](agents-inputs.md)).
4. Set what only this node should change ("Overrides" below).
5. Connect **Input** to the node before it and **On Pass** to the next one. For tools, drag from the **Tools** port to a tool node.
6. Choose what a failure does under **If the node fails** ("Failure" below).

## Overrides

A setting marked "If not set, the value comes from the agent" is the agent's until the node sets its own: the node window shows it as **Inherited**, a change makes it **Overridden**, and **Use the agent's value for ...** or **Reset all N overrides** goes back. In the stored node an override is a key; `null` resets it.

- When the agent is published again, the settings the node does **not** override follow with the next execution; **Publish** lists the nodes that override a changed one.
- Prompts, model, limits, answer format and runtime settings can be overridden; the version cannot (the node runs the newest published one, frozen when the execution starts). The step lists the overrides it used (`detail.overrides`).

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

- **Output**: the final answer as text, read whole by a later node; also a file ([The answer of an agent](agents-answer.md)).
- **Data**: `model`, `provider`, `usage`, `finish_reason`, `iterations`, `max_iterations`, `limit_reached` (empty, or the limit that ended the work: `iterations`, `time`, `tokens` or `no_progress`), `attempts`, `agent_id` and `agent_version`; with a fallback `fallback_used`; with an answer format its fields; with tools `tools`, one entry per tool node.
- **While it works**: after about half and four fifths of **Max iterations** and after the last round, a short note follows the result (`Progress: round 50 of 100 ...`).
- **Files**: `output.md` (a long answer only), the prompts as sent (made when another node reads them) and `answer_NAME.md` for a long field of an answer format.

## Failure

**Retry on fail** repeats the whole node, tool calls included, so a tool that writes can run twice ([Agent messages and limits](agents-mistakes.md)).

## Messages

A node that cannot run fails with its reason when the run reaches it, and sends no request to a model.

```text expected=err-no-agent
No agent is chosen
```

```text expected=err-not-published
Agent "Draft only" has no published version
```

Others are `Agent "NAME" is inactive`, `The agent of this node no longer exists` and those of [Models and how one is chosen](llm-providers-models.md). The editor warns beforehand when it can (`The agent is inactive: the node will fail.`, `Nothing is published yet: the node will fail.`).

## Limits

- The mapping of the inputs: at most 30 lines (`At most 30 inputs`).
- A prompt of the node: at most the content length, as the agent's.
- Tool nodes on an agent with an external runtime fail the node ([External coding agents](agents-external.md)).

## Related pages

- [Inputs of an agent](agents-inputs.md), [The answer of an agent](agents-answer.md), [The loop of an agent](agents-loop.md).
- [Agents and prompts](agents-and-prompts.md): prompts that name the card, tools that need its number.
