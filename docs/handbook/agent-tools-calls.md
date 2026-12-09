---
id: agent-tools-calls
title: What the agent sees and how often it may call
summary: What a tool looks like to the model (name, description, parameters), how tool names are made, how an agent calls tools in a round, how often it may, what a failed call gives back and what every call leaves in the run.
order: 1202
since: 0.1.0
tags: [agent tools, tool name, description, parameters, tool calls, limits, execution, step, errors]
---

# What the agent sees and how often it may call

This page follows one tool from the node to the model and back: what the model is told, how it calls, what it gets back when the call fails, and what stays in the run afterwards. The limits of the loop are only summarised; the page [Agents and prompts](agents-and-prompts.md), section "Limits and cost", has them in full.

## What the model is told of a tool

With every request the model receives a list of **tools**. Each has three things:

| What | Where it comes from |
|------|---------------------|
| **Name** | The setting **Tool name** of the node, or the name of the node when that is empty. A character other than a letter, digit, `_` or `-` becomes `_` (the node `Web page` is the tool `Web_page`). At most 64 characters. A tool of a server (MCP Client, GitHub MCP, Tavily Search) or of the board (OpenArtifact MCP) has the name the server or the board gives it. |
| **Description** | The setting **Description** of the node. The tools of a server and of the board bring their own description; the node's text is not sent for them. The Hand Over tool and the Keenable tool have a default text. |
| **Parameters** | The parameters of the kind: for Execute Command, Postgres and SQLite the lines of **Parameters** (all text, all required); for the Hand Over tool the **Fields**; for the HTTP Request tool `url` and `method`; for Keenable `mode`, `query`, `url` and `recency`; for the tools of a server what the server declares. |

The description is the **only thing** that tells the model when to use a tool. Write it for the model: what the tool is for, what the parameters mean, what it returns. A tool without a description is called rarely or wrongly.

**When two tools have the same name**, each gets the name of its node in front: two HTTP Request tools both named `page`, in the nodes `Docs` and `News`, are offered as `Docs_page` and `News_page`. The model never sees an ambiguous name.

```text setting=calls.names
Docs: tool name page
News: tool name page
```

```json expected=calls-names
["Docs_page", "News_page"]
```

## How many tools

There is no fixed number. But **every tool is described to the model with every request**, and the whole description costs tokens each time and makes the choice harder for the model. A server that has forty tools (GitHub's) is a long list: choose **Tools to include: selected** and list the few that the task needs. Give an agent the tools of its task and no others.

## How a call goes

1. The model answers with one or more **calls**: a tool name and arguments as JSON.
2. The calls of one answer run **one after another, in the order the model gave them**. Each call is answered with a text.
3. The texts go back to the model, which answers again, with more calls or with its final answer.

A call may take 300 seconds at most, less when the time limit of the agent is nearer. A tool that does not answer by then becomes an answer `Error: the tool NAME did not answer within 300 s`, and the loop goes on.

## How often an agent may call

The limits are a safety net, not a way to hold an agent in check. The defaults of the agent (**Execution limits**): at most 100 requests to the model (**Max iterations**, 1 to 500), no time limit, no token budget. A model that makes the **same call** (same tool, same arguments) again and again gets a note after the result from the third time on: `[System note: You have made exactly this call 3 times in this run; the result has not changed.]` (**Repeated call note after**; it blocks nothing). The same call with the same result eight times **in a row** ends the loop as "no progress". A reached limit does not fail the step: the agent answers once more, **without tools**, from what it found, and the step passes with a note that the answer may be incomplete. With **On limit** set to `fail` the step fails instead. Details and the notes are in [Agents and prompts](agents-and-prompts.md), section "What a reached limit does".

## When a call goes wrong

A failed call **never fails the step**. It is a text for the model, which may react: try again, use another tool or answer with what it has. The text starts with `Error: `. The ones that every tool can give:

| The text the model reads | Why |
|--------------------------|-----|
| `Error: there is no tool named nope` | The model called a name that was not offered (a tool it was not given, one held back because **Allow writes** is off, or one it made up). |
| `Error: the arguments are not valid JSON` | The arguments were not JSON. |
| `Error: the arguments are not a JSON object` | The arguments were JSON, but not an object (`{...}`). |
| `Error: the arguments hold a reference that was not resolved (${var.x}): the call was not made. Use the real value, not the reference.` | The model wrote a reference such as `${var.x}` into an argument that leaves the run. The call is **not** made. |
| `Error: the tool failed (RuntimeError: boom)` | The tool itself broke; the text names the kind of the failure and what it said. |
| `Error: the tool NAME did not answer within 300 s` | The call took too long (above). |

The reasons that a tool gives itself (a refused address, a wrong value) are on the page of the kind. Every answer is cleaned before the model reads it: the values of the secrets the run uses are replaced by `***`, and an answer longer than the limit of the agent is cut with a note. That limit is the agent's **Tool result limit**: 100000 characters unless you set it, with no upper limit; the toolbox keeps up to four bytes for each character of it and never less than 16 KiB (`[cut: the result is longer than 16 KiB]` or `... than N bytes]`), and the model reads the result up to the limit (`[cut for the model: ...]`).

## What a call leaves in the run

Every call is kept, with its arguments and its result, in the step of the agent:

- In the window of the step, the table **Tool calls** has one row per call, with the columns **Turn** (the request of the model), **Tool**, **Arguments**, **Result** and **Took**. A failed call is marked. The arguments are cut at 16 KiB in the record; the result is kept as the model read it (at most the Tool result limit of the agent, and, where the step output limit is smaller, cut there with a note).
- The data of the step (`${(Ask).data.tools}`, the node `Ask` being the agent) lists, for every tool **node** that was used, its `name`, the number of `calls` and the number of `errors`.
- In the flow of the execution a tool node that was used is drawn as used, with `1 call` or `3 calls`, and with `, 1 failed` when a call failed. A tool that was never called shows no calls.
- A tool the agent could not offer as asked (a name the server does not have, a tool held back) is a **note** in the reason of the step: `Note: Tool Hub: create_issue not offered (it changes something and Allow writes is off)`. The step passes.
- The events of a run name the tool node and whether a call worked, never the arguments or the answer.

Nothing of a call is kept in the cards or in the files of the run unless a node of the pipeline writes it there.

## Example: two tools of the same name

Two nodes, `Docs` and `News`, each an [HTTP Request tool](node-http-tool.md) with the tool name `page`. The test replaces the network by a page. The agent has this prompt:

```text setting=calls.prompt
Read the two pages and tell me what they say.
```

The model is offered the two names above. In one answer it makes three calls, which run in this order: `Docs_page` with a good address, `Docs_page` with a reference that has no value, and a tool that does not exist. The second and the third are answered with:

```text expected=calls-unresolved
Error: the arguments hold a reference that was not resolved (${var.x}): the call was not made. Use the real value, not the reference.
```

```text expected=calls-missing
Error: there is no tool named nope
```

The data of the step then lists the one tool **node** that was used, with its two calls, one of them failed (the call of a tool that does not exist belongs to no node):

```json expected=calls-used
[{"name": "Docs", "calls": 2, "errors": 1}]
```

## Related

[Agent tools](agent-tools.md) · [Reading and writing tools](agent-tools-writes.md) · [Which tool for which job](agent-tools-which.md) · [Agents and prompts](agents-and-prompts.md) · [Catching a lazy agent](lazy-agent.md)
