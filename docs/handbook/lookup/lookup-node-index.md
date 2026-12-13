---
id: lookup-node-index
title: Index of node kinds
summary: Every kind of node the application has, with its label in the editor, the kind as it is stored, its group in the plus menu, where it may be used and the page that explains it.
order: 2560
since: 0.1.0
tags: [nodes, kinds, labels, groups, lookup, index, menu]
---

# Index of node kinds

A **node** is one box on the canvas of an editor. Each node has a **kind**: the kind decides what the node does, which settings and ports it has and where it may be used. This page lists all kinds the application has, in the order the editor lists them. Use it to find the page of a node you see on a canvas, or to find out under which label a stored kind is shown.

## How to read the table

| Column | Meaning |
|--------|---------|
| Label | The name the editor shows for the kind (the title of the settings window and of the entry in the menu). |
| Stored kind | The word the application stores and the API uses (`kind`). |
| Group | The heading under which the plus menu lists the kind. `(none)` means the kind is not in the menu: it is fixed on the canvas (Trigger, Output, Complete) or made with the plus in the header of a stage (Action). |
| Used in | **Pipeline editor**: on the canvas of a pipeline. **Action editor**: in an action definition between its Trigger and its Output. **Guard actions only**: only in an action definition made for a guard; a pipeline action refuses it. |
| Page | The page of the handbook that explains the kind. |

Two labels differ only in their case: **HTTP request** (the node that makes a call) and **HTTP Request** (the tool of an agent). A label ending in **Tool** or the groups **Agent tools** and **Agent MCP** hold the tools that an agent can call; they hang below an Agent node ([Agent runtimes and tools](../agent-tools.md)).

## The kinds

| Label | Stored kind | Group | Used in | Page |
|-------|-------------|-------|---------|------|
| Trigger | `trigger` | (none) | Pipeline editor and action editor | [The nodes of a pipeline](../pipelines-nodes.md), [The action editor](../actions-editor.md) |
| Stage | `stage` | Structure | Pipeline editor | [The nodes of a pipeline](../pipelines-nodes.md) |
| Action | `action` | (none) | Pipeline editor | [The nodes of a pipeline](../pipelines-nodes.md) |
| Pipeline | `pipeline` | Structure | Pipeline editor | [The nodes of a pipeline](../pipelines-nodes.md) |
| Complete | `complete` | (none) | Pipeline editor | [The nodes of a pipeline](../pipelines-nodes.md) |
| Timer | `timer` | Flow | Action editor, stage and line of the pipeline editor | [Timer](../node-timer.md), [The way through a pipeline](../pipelines-order.md) |
| Output | `output` | (none) | Action editor | [The action editor](../actions-editor.md) |
| Execute Command | `code` | Core | Action editor | [Execute Command](../node-code.md) |
| Code | `script` | Core | Action editor | [Code](../node-script.md) |
| HTTP request | `http` | Core | Action editor | [HTTP request](../node-http.md) |
| If | `if` | Flow | Action editor, stage and line of the pipeline editor | [If](../node-if.md), [The way through a pipeline](../pipelines-order.md) |
| Switch | `switch` | Flow | Action editor, stage and line of the pipeline editor | [Switch](../node-switch.md), [The way through a pipeline](../pipelines-order.md) |
| Agent | `agent` | AI | Action editor | [The Agent node](../node-agent.md) |
| Edit Fields | `set` | Data | Action editor | [The Edit Fields node](../node-set.md) |
| GitHub | `github` | Apps and data | Action editor | [GitHub](../node-github.md) |
| Postgres | `postgres` | Apps and data | Action editor | [Postgres](../node-postgres.md) |
| SQLite | `sqlite` | Apps and data | Guard actions only | [SQLite](../node-sqlite.md) |
| HTTP Request | `http_tool` | Agent tools | Action editor | [HTTP Request tool](../node-http-tool.md) |
| Execute Command Tool | `code_tool` | Agent tools | Action editor | [Execute Command tool](../node-code-tool.md) |
| Postgres Tool | `postgres_tool` | Agent tools | Action editor | [Postgres tool](../node-postgres-tool.md) |
| SQLite Tool | `sqlite_tool` | Agent tools | Guard actions only | [SQLite tool](../node-sqlite-tool.md) |
| Keenable Search | `keenable_search` | Agent tools | Action editor | [Keenable Search](../node-keenable-search.md) |
| Hand Over Tool | `handover_tool` | Agent tools | Action editor | [Hand Over tool](../node-handover-tool.md) |
| MCP Client | `mcp_tool` | Agent MCP | Action editor | [MCP Client](../node-mcp-tool.md) |
| GitHub MCP | `github_tool` | Agent MCP | Action editor | [GitHub MCP](../node-github-tool.md) |
| OpenArtifact MCP | `openartifact_tool` | Agent MCP | Action editor | [OpenArtifact MCP](../node-openartifact-tool.md) |
| Tavily Search | `tavily_tool` | Agent MCP | Action editor | [Tavily Search](../node-tavily-tool.md) |
| Artifact | `artifact` | Data | Action editor | [The Artifact node and the comments of a card](../node-artifact.md) |
| Build Context | `context` | Data | Action editor | [The Build Context node](../node-context.md) |
| Split List | `split_list` | Data | Action editor | [The Split List node](../node-split-list.md) |
| Join List | `join_list` | Data | Action editor | [The Join List node](../node-join-list.md) |
| For Each | `for_each` | Flow | Action editor | [For Each](../node-for-each.md) |
| Repeat | `repeat` | Flow | Action editor | [Repeat](../node-repeat.md) |
| Workbench | `workbench` | Data | Action editor | [The Workbench node](../node-workbench.md) |
| Wait for children | `wait_children` | Flow | Action editor | [Wait for children](../node-wait-children.md) |

## Where the groups are explained

| Group | Chapter |
|-------|---------|
| Structure | [The nodes of a pipeline](../pipelines-nodes.md) |
| AI | [Agents and artificial intelligence](../agents.md) |
| Agent tools, Agent MCP | [Agent runtimes and tools](../agent-tools.md) |
| Apps and data | [Integration nodes](../integration-nodes.md) |
| Core, Flow | [Execution nodes](../execution-nodes.md) |
| Data | [Data and transformation nodes](../data-nodes.md) |

The fixed nodes **Trigger**, **Output** and **Complete** cannot be added or deleted by hand. **Trigger** and **Output** are in every action definition ([The action editor](../actions-editor.md)); **Trigger** and **Complete** are in every pipeline.

## Related pages

[Index of features](lookup-feature-index.md), [Glossary](lookup-glossary.md), [Graph editor](../graph-editor.md), [Working with nodes](../graph-editor-nodes.md).
