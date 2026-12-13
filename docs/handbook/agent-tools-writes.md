---
id: agent-tools-writes
title: Reading and writing tools
summary: Which agent tools only read and which can change something, the switch of each kind (Allow writes, Allow changes, Read only), what a dry run does with a tool, and what holds an agent back when it should not write.
order: 1204
since: 0.1.0
tags: [agent tools, read only, writes, allow writes, allow changes, dry run, safety, effect]
---

# Reading and writing tools

An agent decides **itself** when to call a tool and with which values. So the question "can this tool change something?" is answered **before** the agent runs, in the settings of the node. This page lists, for every kind of tool, what it can change and what holds it back, and what a dry run does with it.

## The rule

A tool is one of these:

- **Reading**: it changes nothing outside the run. A dry run runs it as a real run does.
- **Writing**: it changes something outside the run (a card, a file, a database, a repository). In a [dry run](agents-and-prompts.md) it is **not run**: the model reads `Dry run: NAME was not executed, it changes something. Go on as if it had worked.` and goes on.
- **Mixed**: the node offers many tools and each decides for itself. A tool that the server or the board announces as one that only reads is run in a dry run; every other tool is skipped.

What a kind does not declare counts as writing: the safe side.

## Every kind at a glance

The column **Effect** is what the manifest of the node declares; the column **Switch** says which setting of the node changes it.

| Tool | Effect | Switch | What it does |
|------|--------|--------|--------------|
| **HTTP Request** | `read` | none | Opens pages with `GET` and `HEAD`. It cannot write: there is no other method, no header and no body. |
| **Execute Command Tool** | `write` | **Read only** (`read_only`, an optional setting): `read` | A program can do anything, so the tool counts as writing. Tick **Read only** when the program only reads: a dry run then runs it. |
| **Postgres Tool** | `read` | **Allow changes** (`allow_write`): `write` | Off: a read-only transaction that is rolled back, so the database refuses a change. On: the statement is committed. |
| **SQLite Tool** | `read` | none | Reads the views of the application's own data, in a guard action. |
| **Keenable Search** | `read` | none | Searches and reads pages. |
| **Hand Over Tool** | `none` | none | Hands a document to the run. It changes nothing outside the run, and a dry run runs it. |
| **MCP Client** | `mixed` | **Read tools only** (`read_only`): `read` | Without the switch every tool of the server is offered; one that the server does not announce as read only counts as writing. With the switch only the tools that are announced as read only are offered. |
| **GitHub MCP** | `read` | **Allow writes** (`allow_write`): `mixed` | Off: the connection is held to reading and tools that change something are left out. On: all tools are offered. |
| **OpenArtifact MCP** | `read` | **Allow writes** (`allow_write`): `mixed` | Off: only the tools that read are offered. On: the tools that create, change, move, comment and start are offered too. Nothing deletes. |
| **Tavily Search** | `read` | none | Searches and reads pages. |

## What "not offered" means

For the three tools of a server or the board (MCP Client, GitHub MCP, OpenArtifact MCP) the switch decides which tools the **model is told about**. A tool that is not offered does not exist for the model: if it calls it anyway, the answer is `Error: there is no tool named NAME`. When you named such a tool under **Tools** the step says so, with a note that does not fail the step:

```text expected=writes-note
Note: Tool Board: add_comment not offered (it changes something and Allow writes is off)
```

The wording is the same for GitHub MCP, OpenArtifact MCP and MCP Client, and says "Allow writes" even for the last, which calls its switch **Read tools only**.

## What a dry run does with a tool

A dry run asks the model for real and runs the tools that read for real. For a tool that changes something the model reads:

```text expected=writes-dry
Dry run: add_comment was not executed, it changes something. Go on as if it had worked.
```

The tool is not called, nothing is changed, and no network connection is made by it. The model then goes on as if the call had worked, so a dry run proves the wiring and the prompt, not the result. A tool that is only offered but not called in a dry run still costs its description in every request.

## What does not hold an agent back

The switches say what the **node** offers. What the tool may do is also decided on the other side:

- **GitHub MCP**: the rights of the token. A token that may delete a branch lets the agent delete it, once **Allow writes** is on.
- **Postgres Tool**: the rights of the database role. With **Allow changes** on the statement may change whatever the role may change. Use a role with only the privileges the statement needs.
- **Execute Command Tool**: the container (no network unless allowed, no data of the application), not the **Read only** tick: the tick is your word for a dry run.
- **MCP Client**: what the server does. The announcement `readOnlyHint` is the server's word.

Keep the list of offered tools short, give the agent a token and a role with the rights of the task and no more, and use a dry run once before the first real run of an agent that can write.

## Related

[Agent tools](agent-tools.md) · [Agents and prompts](agents-and-prompts.md), sections "Allow writes" and "Dry run and mock" · [OpenArtifact MCP](node-openartifact-tool.md) · [GitHub MCP](node-github-tool.md) · [Postgres tool](node-postgres-tool.md)
