---
id: node-sqlite
title: SQLite
summary: The SQLite node reads the application's own data (artifacts, lanes, runs, steps, tool calls) through fixed views with one read-only statement, only in a guard action; the views, the refusals, the shape of the rows and the limits.
order: 1050
since: 0.1.0
tags: [sqlite, sql, guard, views, v_guard, read only, application data, rows, lanes]
---

# SQLite

The **SQLite** node (group **Apps and data**, stored as the kind `sqlite`) runs one read-only SQL statement on the **application's own data** and leaves the rows. It is a node for **guard actions** only: a guard is a watcher that decides about a run, and what it decides on is often a question about the data, such as how many cards are in a lane or how often a step failed. The node never writes.

## When to use it

- Use **SQLite** in a guard action to ask the application's own database: cards, lanes, runs, steps, rounds and tool calls of agents, earlier decisions of guards.
- Use [Postgres](node-postgres.md) for a database of your own. SQLite has no connection and no secret.
- Use the card, variable and node references ([Variables and references](variables-and-references.md)) for what a node of the action already knows. The SQLite node is for what only the database has.

A guard action is an action definition of the type **For guards** ([Guard actions](actions-guard-actions.md)). In an ordinary pipeline action the node is refused: `A SQLite can only be used in a guard action`.

## Settings, ports and result

<!-- node-reference: sqlite -->
This node only reads data of the application (runs, steps, tool calls, artifacts, lanes) through the views v_guard\_\*. It never writes.

Found in the + menu under Apps and data.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Data source | `source` | choice: Application data (`app`), Outside agent text (`app_content`) | Application data | Core | Application data is the app's own database (views v_guard\_\*). Outside agent text also reads what agents wrote and their tools returned; that is text from outside and can steer an agent. |
| Query | `query` | code, up to the [content length](references-limits.md) | empty | Core | One read-only SQL statement on the views of the data source; values go in as ?1, ?2, ... (never ${...}). Anything that changes data is refused by the database itself. |
| Values | `values` | text, several lines, up to the [content length](references-limits.md) | empty | Core | One value per line (the first is ?1, the second ?2). ${node...} and ${var...} insert earlier results, no secrets. May hold references. |
| Blocked tables | `blocked` | text, several lines, up to 2000 characters | empty | Optional | Tables or columns this query may not read, one per line. Secrets, credentials, tokens, providers and settings are always blocked. |
| Max rows | `max_rows` | whole number, 1 to 1000 | 100 | Optional | More rows are left out and the result says it is truncated. |
| Timeout (seconds) | `timeout_seconds` | whole number, 1 to 120 | 30 | Optional | — |
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Continue (`continue`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Continue goes on through On Pass and keeps the error as data. Error output goes on through On Fail, which shows only then. |
| Retry on fail | `retry` | retry rule | none | Optional | Tries this node again when it fails; the run does not start over. A write that is tried again (HTTP, Postgres, GitHub) can happen twice. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.

**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | On Pass | `pass` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |

**Result**

- The node leaves an output and data that later nodes can refer to.
- Keys of its data that the editor suggests when you write a reference to it: `rows`, `columns`, `row_count`, `truncated`. Which of them a run really leaves can depend on the settings; the text of the page says it per setting.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

The result of the node is more than the list above shows. See "What the node leaves".

## The views

The statement reads **views**, never tables. A view is a fixed, documented selection of the data, without the columns that hold content or secrets. A statement that names a table is refused.

| View | One row per |
|------|-------------|
| `v_guard_artifacts` | Artifact (card): `number`, `title`, `lane` (the id of the lane), `lane_title`, `parent_id`, where it sits in a pipeline, the times. |
| `v_guard_lanes` | Lane of the board, in order: `id`, `title`, `position`. |
| `v_guard_runs` | Execution: its artifact, the pipeline, `status`, who started it, whether it is a dry run, `step_count`, the times. |
| `v_guard_steps` | Step of an execution (a node that ran): node, kind, `outcome`, `success`, tries, port, `reason`, `error_kind`, the times. |
| `v_guard_tool_calls` | Tool call of an agent step: the tool, its node, the first 200 characters of the arguments, whether it failed, the duration. |
| `v_guard_agent_turns` | Round of an agent step, also while it works: times, tries, the finish reason, tool calls and failed ones, tokens, the first 500 characters of what the model wrote. |
| `v_guard_agent_calls` | Tool call of a round, with a fingerprint of the arguments and the size of the result, but no argument and no result. |
| `v_guard_decisions` | Earlier decision of the guards in this execution: guard, event, consequence, outcome and reason (the last 100). |
| `v_guard_outside_agent_content` | Text that comes from outside: what the model wrote, the arguments and the results of its tools, the output of the step. Only with the data source **Outside agent text**. |

The data source **Application data** (`app`, the default) offers all views but the last. **Outside agent text** (`app_content`) adds `v_guard_outside_agent_content`. That text comes from a model or from a web page and can steer an agent that reads it, so choose it on purpose. In the data source **Application data** a statement on that view fails with `Not allowed here: ...`.

## What the node is not allowed to do

The database itself refuses, not a check of the text. Whatever the statement does, the file is opened read-only.

- Only `SELECT`. A change, a `PRAGMA`, `ATTACH`, a transaction and `EXPLAIN` are refused.
- Only the views above. Whatever a view reads inside stays inside.
- Never the tables or columns whose names say secret, credential, token, provider, setting, password, session or security, or a key or a hash. **Blocked tables** adds more, one `table` or `table.column` per line, and can never lift the rule.
- One statement, bound values, a time limit.

## Step by step

1. Make an action definition of the type For guards ([Guard actions](actions-guard-actions.md)) and add **SQLite** from the group Apps and data.
2. Write the **Query**. Put every value in as `?1`, `?2`, ... never as `${...}`.
3. Write the **Values**, one per line: the first is `?1`. References such as `${(Node).output}` work there, secrets do not.
4. Connect **On Pass** and use the rows in the nodes after it.

## What the node leaves

| What | Content |
|------|---------|
| Output | The rows as JSON text: a list of objects keyed by column. |
| `data.rows` | The same list, as data. |
| `data.columns` | The column names; a name used twice gets `_2` for the later one. |
| `data.row_count` | The number of rows kept. |
| `data.truncated` | `true` when more rows were there than **Max rows** or the byte limit keep. |

A `BLOB` is shown as `<N bytes>`. Numbers and text are as they are.

## Example: count the cards of each lane

```text example=sqlite-count
Trigger.out -> Count.in
Count.pass -> Output.pass
```

```text setting=sqlite-count.Count.query
SELECT lane, count(*) AS cards FROM v_guard_artifacts GROUP BY lane ORDER BY lane
```

```text expected=sqlite-count step=Count
[{"lane": "backlog", "cards": 2}, {"lane": "done", "cards": 1}]
```

With a value, the same shape for one lane:

```text example=sqlite-lane
Trigger.out -> Lane.in
Lane.pass -> Output.pass
```

```text setting=sqlite-lane.Lane.query
SELECT title FROM v_guard_artifacts WHERE lane = ?1 ORDER BY number
```

```text setting=sqlite-lane.Lane.values
done
```

```text expected=sqlite-lane step=Lane
[{"title": "Card three"}]
```

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `A SQLite can only be used in a guard action` | The node is in a pipeline action. | Use a guard action. |
| `Not allowed here: tasks cannot be read or done by this node (read-only, only the listed views)` | The statement names a table, or a table or column that is always blocked. The name is the one it refused (`permission_denied`). | Read the view instead. |
| `Not allowed here: a change or another kind of statement cannot be read or done by this node (read-only, only the listed views)` | A change, `PRAGMA` and the like. | Only `SELECT`. |
| `Not allowed here: EXPLAIN is not available in this node` | `EXPLAIN` is refused. | Run the statement itself. |
| `Not allowed here: 'v_guard_runs' is named like a view of this data source; a WITH (or any name the statement defines) must have another name` | A `WITH` uses the name of a view. | Name it differently. |
| `One statement only` | Two statements in **Query** (`invalid_input`). | Keep one. |
| `The query is empty` | **Query** has no text (`invalid_input`). | Write it. |
| `Line 1 of the blocked list is not 'table' or 'table.column'` | A line of **Blocked tables** is not a name (`invalid_input`). | Write `table` or `table.column`. |
| `The statement took longer than 1 s` | The time limit is up (`timeout`). | Make the statement cheaper or raise **Timeout (seconds)**. |

When the data source cannot be opened, the reason is `The data source 'app' cannot be opened` (`unavailable`).

## Limits

**Max rows** 1 to 1000, default 100. The rows kept are at most the size of a value kept whole as JSON (960 KiB by default, a setting: [Numeric limits](references-limits.md); the run context holds only a part of it and a reference reads the rest from the step), and the first row is always kept whole (up to 1,048,576 characters; a bigger one fails and says so), so rows with texts of 100,000 characters are readable. When more rows match, `truncated` is `true`. **Timeout (seconds)** 1 to 120, default 30. The query and the values are at most 100000 characters each.

Related pages: [Guard actions](actions-guard-actions.md), [Postgres](node-postgres.md), [Variables and references](variables-and-references.md), [Failures and their kinds](execution-nodes-failures.md).
