---
id: node-sqlite-tool
title: SQLite tool
summary: The SQLite tool lets an agent in a guard action ask the application's own data with your read-only statement and values it chooses; the guard action rule, the views, the shape of the answer and the typical messages.
order: 1240
since: 0.1.0
tags: [agent tools, sqlite, guard, views, v_guard, read only, application data, parameters]
---

# SQLite tool

The **SQLite Tool** (group **Agent tools**, stored as the kind `sqlite_tool`) gives an [agent](agent-tools.md) one question to the application's **own data**: the cards, lanes, executions, steps and tool calls that the application keeps. You write one read-only statement and name its parameters; the agent chooses the values. The tool never writes. It exists for **guard actions** only: a guard is a watcher that judges runs, and an agent in a guard action may need facts to judge on ([Guard actions](actions-guard-actions.md)).

## When to use it

- Use it in a guard action when an agent has to look at the history of a run: how many steps failed, how often a tool was called, how many cards a lane holds.
- Use the [SQLite](node-sqlite.md) node when the question is fixed and the guard needs no agent to ask it.
- Use the [OpenArtifact MCP](node-openartifact-tool.md) tool when an agent in an ordinary pipeline should read cards and executions: this tool is refused there.
- Use the [Postgres tool](node-postgres-tool.md) for a database of your own.

## Before you start

Nothing is needed: no secret, no connection. The node must stand in an action of the purpose **For guards**; in an ordinary action the editor answers `A SQLite Tool can only be used in a guard action`. What the views hold and which tables are never readable is the subject of [SQLite](node-sqlite.md), sections "The views" and "What the node is not allowed to do"; the tool follows the same rules.

## Settings, ports and result

<!-- node-reference: sqlite_tool -->
This tool lets an agent read data of the application (runs, steps, tool calls, artifacts, lanes) through the views v_guard\_\*. It never writes.

Found in the + menu under Agent tools.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Tool name | `tool_name` | text, up to 64 characters | empty | Core | The name the model calls it by (letters, digits, \_ and -). Empty: the node's name. |
| Description | `description` | text, several lines, up to the [content length](references-limits.md) | empty | Core | Tells the model what the tool does and when to use it. Name the parameters the query takes below: the first is ?1. |
| Data source | `source` | choice: Application data (`app`) | Application data | Core | Where the query reads (the views v_guard\_\*). |
| Query | `query` | code, up to the [content length](references-limits.md) | empty | Core | One read-only SQL statement on the views of the data source; the parameters go in as ?1, ?2, ... in the order they are declared below. |
| Parameters | `parameters` | text, several lines, up to 5000 characters | empty | Core | One 'name: description' per line; the model fills them. Names: lowercase letters, digits and \_. |
| Blocked tables | `blocked` | text, several lines, up to 2000 characters | empty | Optional | Tables or columns this query may not read, one per line. Secrets, credentials, tokens, providers and settings are always blocked. |
| Max rows | `max_rows` | whole number, 1 to 1000 | 100 | Optional | More rows are left out and the result says it is truncated. |
| Timeout (seconds) | `timeout_seconds` | whole number, 1 to 120 | 30 | Optional | — |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Output | Tool (drawn at the top) | `tool` | always |

**Result**

- The node leaves no result for later nodes.
<!-- /node-reference -->

The statement uses `?1`, `?2` and so on. The **Parameters** are lines `name: description`, numbered in the order of the lines: the first is `?1`. The values of the model are bound by the database, never made part of the text of the query.

## What the agent sees

The tool has the name of **Tool name** or of the node, your **Description** and one parameter of the type `string` for each line of **Parameters**, all required. For the node of the example below:

```json expected=sqlite-tool-offered
{
  "name": "steps_done",
  "description": "Tells how many steps a run has done. Give the id of the run.",
  "parameters": {
    "type": "object",
    "properties": {
      "run": {"type": "string", "description": "The id of the run"}
    },
    "required": ["run"]
  }
}
```

## What comes back

A JSON text: `rows` (a list of objects, one per row, by column name), `row_count` and `truncated`. At most **Max rows** rows (default 100) come back, and as many as fit the result limit of the agent (default 100000 characters, see [Agents and prompts](agents-and-prompts.md), "Limits and cost"); the answer ends at a row, not inside one, and `truncated` is `true` when rows were left out. A refusal or a missing parameter is a text that starts with `Error: `; the step does not fail.

## Example: how far is a run

The agent judges a run. The tool answers one question about it:

```text setting=sqlite-tool.prompt
How many steps has the run e1 done? Use the tool steps_done and answer with the number only.
```

```text setting=sqlite-tool.query
SELECT step_count FROM v_guard_runs WHERE id = ?1
```

```text setting=sqlite-tool.parameters
run: The id of the run
```

The model calls the tool, and the test lets it read a database with one run, `e1`, that has done 3 steps:

```json expected=sqlite-tool-call
{"run": "e1"}
```

```json expected=sqlite-tool-result
{"rows": [{"step_count": 3}], "row_count": 1, "truncated": false}
```

## Reading only

The tool counts as one that reads: a [dry run](agent-tools-writes.md) runs it. The database is opened read-only and the statement is checked by the database, not by looking at its text.

## Typical mistakes

The first row is the answer of the editor when you add the node, the second the reason of the step (the model is never asked); the others are answers the model reads.

| What you see | Why | Cure |
|--------------|-----|------|
| `A SQLite Tool can only be used in a guard action` | The node was added to an ordinary action. | Put it in an action of the purpose **For guards**. |
| `Tool Runs: The query is empty` | **Query** has no text. | Write the statement. |
| `Error: the parameter run is missing` | The model called the tool without the value. | Describe the parameter better. |
| `Error: Not allowed here: tasks cannot be read or done by this node (read-only, only the listed views)` | The statement names a table or a column that is not one of the views. | Use a view `v_guard_*`. |
| `Error: One statement only` | The statement holds a second statement after a `;`. | One statement. |
| `Error: The statement failed (cannot modify v_guard_lanes because it is a view)` | The statement tries to change data. | The tool only reads. |

## Limits

**Max rows** 1 to 1000, default 100; the answer holds as many rows as the result limit of the agent allows (16 KiB where the box has none of its own). **Timeout (seconds)** 1 to 120, default 30. **Blocked tables** (optional) lists more tables or columns the statement may not read.

## Related

[Agent tools](agent-tools.md) · [SQLite](node-sqlite.md) · [Guard actions](actions-guard-actions.md) · [Reading and writing tools](agent-tools-writes.md)
