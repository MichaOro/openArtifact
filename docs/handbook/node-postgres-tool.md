---
id: node-postgres-tool
title: Postgres tool
summary: The Postgres tool lets an agent run your SQL statement on a PostgreSQL database with values it chooses; the parameters, what the agent sees, the shape of the answer, read-only by default, and the typical messages.
order: 1230
since: 0.1.0
tags: [agent tools, postgres, sql, database, parameters, read only, allow changes, secret]
---

# Postgres tool

The **Postgres Tool** (group **Agent tools**, stored as the kind `postgres_tool`) gives an [agent](agent-tools.md) one question to a PostgreSQL database. **You** write the SQL statement and name its parameters; the agent only chooses the values. The model never writes SQL and never sees the connection. Without **Allow changes** the statement runs in a read-only transaction, so the tool cannot change data.

## When to use it

- Use it when the agent needs facts from a database that you can ask with a fixed query: the open tickets of a customer, the stock of an article, the last order.
- Use the [Postgres](node-postgres.md) node when the statement and its values are known before the agent runs; it is simpler and cheaper, because no model decides anything.
- Use the [SQLite tool](node-sqlite-tool.md) for the application's own data in a guard action.
- For a question you cannot fix in advance (any SQL the agent invents), this tool is not the answer by design: give it several narrow tools instead, one per question.

## Before you start

You need a stored secret whose value is the connection URL (`postgresql://user:password@host:5432/db`), and a database role with only the rights the tool needs: for a reading tool a role that can only `SELECT`. The node keeps the name of the secret in **Connection secret**, never the URL. How the URL is written and which parts are allowed is in [Postgres](node-postgres.md), section "Before you start". The database address goes through the guard of outgoing requests; a database in your own network needs the switch **Private network** on the node and the operator's permission ([The guard of outgoing requests](integration-nodes-outgoing-guard.md), and `OPENARTIFACT_LLM_ALLOW_PRIVATE_NETWORKS` for tools).

## Settings, ports and result

<!-- node-reference: postgres_tool -->
Found in the + menu under Agent tools.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Tool name | `tool_name` | text, up to 64 characters | empty | Core | The name the model calls it by (letters, digits, \_ and -). Empty: the node's name. |
| Description | `description` | text, several lines, up to the [content length](references-limits.md) | empty | Core | Tells the model what the tool does and when to use it. Name the parameters the query takes below: the first is $1. |
| Connection secret | `secret` | text, up to 64 characters | empty | Core | The name of a stored secret that holds postgresql://user:password@host:5432/db. |
| Query | `query` | code, up to the [content length](references-limits.md) | empty | Core | One SQL statement; values go in as $1, $2, ... (never ${...}). Stored in plain text, so no passwords. |
| Parameters | `parameters` | text, several lines, up to 5000 characters | empty | Core | One 'name: description' per line; the model fills them. Names: lowercase letters, digits and \_. |
| Allow changes | `allow_write` | on or off | off | Core | Off: the statement runs in a read-only transaction that is rolled back, so any change is refused. On: it may change data and is committed; use a database role with only the privileges it needs. |
| Private network | `allow_private` | on or off | off | Core | The address is on a private or local network. Counts only when the operator allows it too (OPENARTIFACT_LLM_ALLOW_PRIVATE_NETWORKS). |
| Max rows | `max_rows` | whole number, 1 to 1000 | 100 | Core | More rows are left out and the result says it is truncated. |
| Timeout (seconds) | `timeout_seconds` | whole number, 1 to 120 | 30 | Core | — |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Output | Tool (drawn at the top) | `tool` | always |

**Result**

- The node leaves no result for later nodes.
<!-- /node-reference -->

The **Query** is written with `$1`, `$2` and so on. The **Parameters** are lines `name: description` and are numbered in the order of the lines: the first is `$1`. A placeholder without a parameter, or a parameter without a placeholder, is refused (`The query uses $1 but no value is given`, `Value 2 is not used by the query (no $2 in it)`). The model's values are bound by the database driver; they are never made part of the text of the query.

## What the agent sees

The tool has the name of **Tool name** or of the node, your **Description** and one parameter of the type `string` for each line of **Parameters**, all of them required. For the node of the example below:

```json expected=postgres-tool-offered
{
  "name": "tickets_by_status",
  "description": "Lists the tickets that have a status: id and title, oldest first.",
  "parameters": {
    "type": "object",
    "properties": {
      "status": {"type": "string", "description": "open or closed"}
    },
    "required": ["status"]
  }
}
```

## What comes back

The answer is a JSON text: `rows` (a list of objects, one per row, with the names of the columns), `row_count` and `truncated`. At most **Max rows** rows come back, and as many as fit the result limit of the agent (default 100000 characters, see [Agents and prompts](agents-and-prompts.md), "Limits and cost"); the answer ends at a row, not inside one, more are left out and `truncated` is `true`. For a statement that returns no rows (with **Allow changes**) `row_count` is the number of rows changed. A missing parameter or an error of the database is a text that starts with `Error: ` and does not fail the step.

## Example: the open tickets

The secret `TICKETS_DB` holds the connection URL. The agent has this prompt:

```text setting=postgres-tool.prompt
List the open tickets, one per line: the number and the title.
```

The query and the parameter of the tool:

```text setting=postgres-tool.query
SELECT id, title FROM tickets WHERE status = $1 ORDER BY id
```

```text setting=postgres-tool.parameters
status: open or closed
```

The model chooses the value. The test replaces the database by a stand-in that answers these two rows, and checks that the database got the query as written and the value as its first parameter:

```json expected=postgres-tool-call
{"status": "open"}
```

```json expected=postgres-tool-result
{"rows": [{"id": 1, "title": "Login is broken"}, {"id": 2, "title": "Search is slow"}], "row_count": 2, "truncated": false}
```

## Reading and writing

**Allow changes** is off by default: the statement runs in a read-only transaction that is rolled back, and the database itself refuses a change. The tool then counts as reading: a dry run runs it. With **Allow changes** on, the tool counts as one that **changes something**: the statement is committed, and in a [dry run](agent-tools-writes.md) it is not run (`Dry run: tickets_by_status was not executed, it changes something. Go on as if it had worked.`). Use a database role with only the privileges the statement needs.

## Typical mistakes

A text of the first four rows is the reason of the step (the model is never asked); the others are answers the model reads.

| What you see | Why | Cure |
|--------------|-----|------|
| `Tool Tickets: No secret with the connection URL is set` | **Connection secret** is empty. | Write the name of the secret. |
| `Tool Tickets: The secret TICKETS_DB is not available` | No stored secret of that name, or it is switched off. | Store it. |
| `Tool Tickets: The query is empty` | **Query** has no text. | Write the statement. |
| `Tool Tickets: The query uses $1 but no value is given` | A placeholder has no parameter. | Add a line under **Parameters**. |
| `Error: the parameter status is missing` | The model called the tool without that parameter. | Describe the parameter better. |
| `Error: 25006: cannot execute UPDATE in a read-only transaction (the node is read-only: turn on 'Allow changes' to write)` | The statement changes data and **Allow changes** is off. | Turn it on, if the agent should write. |
| `Error: 42P01: relation "nothing" does not exist` and other messages of the database | The database says no; the code before the colon is the SQL state. | Read the message. |
| `Error: Timeout after 30 s` | The statement ran longer than **Timeout (seconds)**. | Raise the timeout (up to 120) or make the statement cheaper. |

More messages about the connection are in [Postgres](node-postgres.md), section "Typical mistakes". The URL, user and password never appear in a message.

## Limits

**Max rows** 1 to 1000, default 100; the answer holds as many rows as the result limit of the agent allows (16 KiB where the box has none of its own). **Timeout (seconds)** 1 to 120, default 30. At most 30 parameters; at most 100000 characters of query.

## Related

[Agent tools](agent-tools.md) · [Postgres](node-postgres.md) · [What the agent sees and how often it may call](agent-tools-calls.md) · [Reading and writing tools](agent-tools-writes.md)
