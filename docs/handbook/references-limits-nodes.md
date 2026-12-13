---
id: references-limits-nodes
title: Numeric limits of nodes, tools, agents and guards
summary: One table per area of the numeric limits of execution nodes, integration nodes, agent tools, agents, guards and the assistant, each with the page that states it.
order: 2515
since: 0.1.0
tags: [limits, nodes, tools, agents, guards, assistant, timeouts, ranges, reference]
---

# Numeric limits of nodes, tools, agents and guards

This is the second page of the limits. [Numeric limits](references-limits.md) holds the limits of data, pipelines, runs, stored data, the board, the API and access. The rows here are limits of single kinds of node, of agents, of guards and of the assistant. A range such as 1 to 120 is the range of the setting; where a row says "by default" the value can be changed. 100,000 characters of a content text and 983040 bytes (960 KiB) are the defaults of the **Content length** and the **Size of a value kept whole**, sizes you set yourself ([Numeric limits](references-limits.md)). The page named in a row has the setting with its exact label and the message at the limit.

## Execution and flow nodes

| What | Limit | Page |
|------|-------|------|
| Timer | 1 to 86400 | [Timer](node-timer.md) |
| Execute Command: output | 64 KiB | [Execute Command](node-code.md) |
| Execute Command: memory | 512 MiB by default | [Execute Command](node-code.md) |
| Code node: script | 100000 characters | [Code](node-script.md) |
| Code node: timeout | 1 to 600 | [Code](node-script.md) |
| If: conditions | 200 conditions | [If](node-if.md) |
| If: levels of groups | 10 levels | [If](node-if.md) |
| If: text of a condition | 500 characters | [If](node-if.md) |
| Switch: cases | Six cases | [Switch](node-switch.md) |
| For Each and Repeat: longest time | 60 minutes by default | [For Each](node-for-each.md) |
| Repeat: most rounds | 1 to 100, default 5 | [Repeat](node-repeat.md) |

## Data and integration nodes

| What | Limit | Page |
|------|-------|------|
| Split List: nesting of an item | 3 levels | [The Split List node](node-split-list.md) |
| Split List: text to split | 100,000 characters | [The Split List node](node-split-list.md) |
| Build Context: sources | 9 | [The Build Context node](node-context.md) |
| Build Context: size limit | 1024 to 983040 bytes | [The Build Context node](node-context.md) |
| Artifact: newest comments read | 1 to 100 | [The Artifact node and the comments of a card](node-artifact.md) |
| Artifact: characters per comment | 20 to the content length | [The Artifact node and the comments of a card](node-artifact.md) |
| Artifact: changes in a list | 40 | [Artifact node: create, change, archive and delete cards](node-artifact-cards.md) |
| Workbench: file name | 200 characters | [The Workbench node](node-workbench.md) |
| HTTP request: timeout | 1 to 120 seconds, default 30 | [HTTP request](node-http.md) |
| HTTP request: size of the answer | 1 MiB by default | [HTTP request](node-http.md) |
| Postgres, SQLite: rows | 1 to 1000, default 100 | [Postgres](node-postgres.md) |
| Postgres, SQLite: rows kept | 960 KiB | [Postgres](node-postgres.md) |
| Postgres: values of a statement | at most 100 values | [Postgres](node-postgres.md) |

## Tools of an agent

| What | Limit | Page |
|------|-------|------|
| Name of a tool | 64 characters | [What the agent sees and how often it may call](agent-tools-calls.md) |
| One tool call | 300 seconds | [What the agent sees and how often it may call](agent-tools-calls.md) |
| What the model reads of a tool result | Tool result limit, 100,000 characters unless set, no upper limit | [What the agent sees and how often it may call](agent-tools-calls.md) |
| HTTP Request tool: Max characters | 500 to the content length, default 12000 | [HTTP Request tool](node-http-tool.md) |
| Execute Command tool: timeout | 1 to 600 | [Execute Command tool](node-code-tool.md) |
| MCP Client: timeout | 1 to 300 | [MCP Client](node-mcp-tool.md) |
| MCP Client: pages of tools read | 20 pages | [MCP Client](node-mcp-tool.md) |
| MCP Client: names under Tools | 200 names | [MCP Client](node-mcp-tool.md) |
| Keenable Search: most results | 1 to 10 | [Keenable Search](node-keenable-search.md) |
| Keenable Search: a page read | 50000 characters | [Keenable Search](node-keenable-search.md) |
| Tavily Search: most results | 1 to 20 | [Tavily Search](node-tavily-tool.md) |
| Tavily Search: pages per call | 5 pages | [Tavily Search](node-tavily-tool.md) |
| Hand Over tool: size limit | 1 KiB to 64 KiB | [Hand Over tool](node-handover-tool.md) |
| Hand Over tool: fields | 30 fields | [Hand Over tool](node-handover-tool.md) |

## Agents

| What | Limit | Page |
|------|-------|------|
| Agents | 500 | [Agent messages and limits](agents-mistakes.md) |
| Name of an agent | 100 characters | [Agent messages and limits](agents-mistakes.md) |
| Inputs of an agent | 30 | [Agent messages and limits](agents-mistakes.md) |
| A prompt | 100,000 characters | [Agent messages and limits](agents-mistakes.md) |
| Fields of an answer format | 30 | [Agent messages and limits](agents-mistakes.md) |
| The whole answer kept in the context | 16 KiB | [Agent messages and limits](agents-mistakes.md) |
| Max iterations | 1 to 500 | [What the agent sees and how often it may call](agent-tools-calls.md) |
| Time limit of the node | 1800 s | [Agent messages and limits](agents-mistakes.md) |
| Token budget | 1000 to 10,000,000 | [Agent messages and limits](agents-mistakes.md) |
| Retries of a request | 0 to 4 | [Agent messages and limits](agents-mistakes.md) |
| Request timeout | 1 to 300 s | [Agent messages and limits](agents-mistakes.md) |
| Max turns of Claude Code | 200 | [Agent messages and limits](agents-mistakes.md) |
| Time limit of an external run | 3600 s | [Agent messages and limits](agents-mistakes.md) |

## Guards

| What | Limit | Page |
|------|-------|------|
| Shortest interval | 30 seconds | [Guard messages and limits](guards-mistakes.md) |
| Firings of one guard on one scope in one run | 20 | [Guard messages and limits](guards-mistakes.md) |
| Time a guard may take | 600 seconds | [Guard messages and limits](guards-mistakes.md) |
| Guards in the library | 1,000 | [Guard messages and limits](guards-mistakes.md) |
| Guards attached to one place | 100 | [Guard messages and limits](guards-mistakes.md) |
| Escalation steps | 10 | [Guard messages and limits](guards-mistakes.md) |
| Tests in a condition | 50 | [Guard messages and limits](guards-mistakes.md) |
| Check, held for, quiet after firing | 7 days | [Guard messages and limits](guards-mistakes.md) |
| Firings kept in the state of a run | 100 | [Guard messages and limits](guards-mistakes.md) |

## The assistant

| What | Limit | Page |
|------|-------|------|
| Write calls in one conversation | 30 write calls | [What the assistant may change](assistant-writes.md) |
| Cards in one call of the assistant | 10 cards | [What the assistant may change](assistant-writes.md) |
| Length of a message | 100,000 characters | [Typical messages of the assistant](assistant-mistakes.md) |
| Requests per session | 1 to 500 | [Settings of the assistant](assistant-settings.md) |
| Time limit of a conversation | 1 to 1800 | [Settings of the assistant](assistant-settings.md) |

## Related pages

[Numeric limits](references-limits.md), [Index of node kinds](lookup/lookup-node-index.md), [Settings areas](references-settings.md).
