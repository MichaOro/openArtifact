---
id: node-postgres
title: Postgres
summary: The Postgres node runs one SQL statement on a database whose connection URL is a stored secret, read-only unless you allow changes; parameters, the shape of the rows, limits and typical messages.
order: 1040
since: 0.1.0
tags: [postgres, postgresql, sql, database, query, rows, secret, connection url, read only]
---

# Postgres

The **Postgres** node (group **Apps and data**, stored as the kind `postgres`) runs one SQL statement on a PostgreSQL database and leaves the rows. By default it can only read. A statement that changes data runs only when you turn on **Allow changes**.

## When to use it

- Use **Postgres** to read from or write to a database of your own: count tickets, look up a customer, record a result.
- Use [SQLite](node-sqlite.md) for the application's own data. That node reads only, and only in a guard action.
- Use [HTTP request](node-http.md) for a service that has a web address. A web address does not reach a database.
- An agent can be given a Postgres tool to ask its own questions (the tools of an agent have their own chapter). This node runs the statement you wrote, once.

## Before you start

You need a **secret** whose value is the connection URL, in the form `postgresql://user:password@host:5432/db`. Add `?sslmode=require` for TLS. Store it once (the pages on credentials explain how); the node keeps only the **name** of the secret in **Connection secret**, never the URL. Use a database role with only the rights the node needs: for a reading node, a role that can only `SELECT`.

The connection URL may hold only host, port, database, user, password, `sslmode` and `sslrootcert=system`. One host only, no socket, no `options` or `service`. A `@` in the password is written `%40`.

The database address goes through the same guard as an HTTP request ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)). A database on your own network needs the setting **Private network** on the node **and** the operator's permission for private networks.

## Settings, ports and result

<!-- node-reference: postgres -->
Found in the + menu under Apps and data.

**Settings**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Connection secret | `secret` | text, up to 64 characters | empty | Core | The name of a stored secret that holds postgresql://user:password@host:5432/db (add ?sslmode=require for TLS). The URL is never kept in the node. |
| Query | `query` | code, up to the [content length](references-limits.md) | empty | Core | One SQL statement; values go in as $1, $2, ... (never ${...}). Stored in plain text, so no passwords. |
| Values | `values` | text, several lines, up to the [content length](references-limits.md) | empty | Core | One value per line (the first is $1, the second $2); the database converts the text to the type the query expects, and NULLIF($1, '') gives a NULL. ${node...} and ${var...} insert earlier results, no secrets. May hold references. |
| Allow changes | `allow_write` | on or off | off | Core | Off: the statement runs in a read-only transaction that is rolled back, so any change is refused. On: it may change data and is committed; use a database role with only the privileges it needs. |
| Private network | `allow_private` | on or off | off | Advanced | The database is on a private or local network. Counts only when the operator allows it too (OPENARTIFACT_HTTP_ALLOW_PRIVATE_NETWORKS). |
| Max rows | `max_rows` | whole number, 1 to 1000 | 100 | Core | More rows are left out and the result says it is truncated. |
| Timeout (seconds) | `timeout_seconds` | whole number, 1 to 120 | 30 | Core | — |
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

## Step by step

1. Add **Postgres** from the group Apps and data and connect it.
2. Write the name of the secret in **Connection secret**.
3. Write the **Query**: one statement. Put every value in as `$1`, `$2`, ... and never as `${...}`: the editor refuses a reference in the query text, so a value can never become a part of the SQL.
4. Write the **Values**, one per line: the first line is `$1`, the second `$2`. References such as `${card.title}` and `${(Node).output}` work in the values, secrets do not.
5. Leave **Allow changes** off to read. Turn it on for `INSERT`, `UPDATE`, `DELETE` and the like.
6. Connect **On Pass**; choose **If the node fails** for the failing case.

## What the node leaves

| What | Content | Read as |
|------|---------|---------|
| Output | The rows as JSON text: a list of objects, one per row, keyed by column. | `${(Find).output}` |
| `data.rows` | The same list, as data. | `${(Find).data.rows}` |
| `data.columns` | The names of the columns in order. A name used twice gets `_2`, `_3` for the later ones. | |
| `data.row_count` | The number of rows kept. For a statement that returns no rows (with **Allow changes**) the number of rows it changed. | `${(Find).data.row_count}` |
| `data.truncated` | `true` when more rows were there than the node keeps. | |

The values are plain JSON: numbers, text and `true`/`false` as they are, null as null. A decimal number (`numeric`) is text, so that no digit is lost. A date and a time are ISO text. `bytea` is `\x` and hex, an array a list, JSON a JSON value, anything else (a UUID, an interval, an address) its text.

## Example: read the open tickets

The table of the example, in the database:

```sql
CREATE TABLE tickets (id int PRIMARY KEY, title text, status text);
INSERT INTO tickets VALUES (1, 'Login is broken', 'open'), (2, 'Slow search', 'open'), (3, 'Typo', 'closed');
```

```text example=pg-read
Trigger.out -> Find.in
Find.pass -> Output.pass
```

```text setting=pg-read.Find.secret
TICKETS_DB
```

```text setting=pg-read.Find.query
SELECT id, title FROM tickets WHERE status = $1 ORDER BY id
```

```text setting=pg-read.Find.values
open
```

The output is the two open tickets:

```text expected=pg-read step=Find
[{"id": 1, "title": "Login is broken"}, {"id": 2, "title": "Slow search"}]
```

And the data, with `row_count` 2:

```json expected-data=pg-read step=Find
{"columns": ["id", "title"], "row_count": 2, "rows": [{"id": 1, "title": "Login is broken"}, {"id": 2, "title": "Slow search"}], "truncated": false}
```

## Example: change data

With **Allow changes** on, the statement runs in a transaction that is committed when it succeeds. This node closes all open tickets. No row comes back, so `row_count` says how many were changed:

```text example=pg-write
Trigger.out -> Close.in
Close.pass -> Output.pass
```

```text setting=pg-write.Close.secret
TICKETS_DB
```

```text setting=pg-write.Close.query
UPDATE tickets SET status = 'closed' WHERE status = $1
```

```text setting=pg-write.Close.values
open
```

```json expected-data=pg-write step=Close
{"columns": [], "row_count": 2, "rows": [], "truncated": false}
```

With **Allow changes** off, the same node fails. The reason carries the SQL state of the database and the cure:

```text example=pg-readonly
Trigger.out -> Close.in
Close.pass -> Output.pass
```

```text setting=pg-readonly.Close.secret
TICKETS_DB
```

```text setting=pg-readonly.Close.query
UPDATE tickets SET status = 'closed' WHERE status = $1
```

```text setting=pg-readonly.Close.values
open
```

```text expected-error=pg-readonly step=Close
25006: cannot execute UPDATE in a read-only transaction (the node is read-only: turn on 'Allow changes' to write)
```

## How read and write differ

| | **Allow changes** off (default) | **Allow changes** on |
|---|---|---|
| Transaction | Read only, always rolled back. The database refuses any change. | Committed when the statement succeeds. |
| Rows | Read one by one; reading stops, and the statement is cancelled, at **Max rows** or the byte limit. | The statement runs to the end; the answer is kept up to the limits. |
| Dry run | Runs for real. | Skipped ([Dry run and observe mode](pipelines-dry-run.md)). |

Only one statement runs: a text with two statements is refused by the database. A **Retry on fail** repeats a statement that changes data.

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `No secret with the connection URL is set` | **Connection secret** is empty (`credentials_missing`). | Write the name of the secret. |
| `Secret TICKETS_DB does not exist` | No secret of that name (`credentials_missing`). | Store it. |
| `Put values in with $1, $2 and the Values list; a ${...} reference is never made part of the query text` | A `${...}` stands in **Query**. The editor refuses it when you save. | Move the value to **Values**. |
| `${secret:NAME} cannot be used in this setting: a secret is not a value of the run` | A secret in **Values**. | Keep secrets out of values. |
| `The query is empty` | **Query** has no text (`invalid_input`). | Write the statement. |
| `The query uses $2 but only 1 value is given` | A placeholder has no line in **Values**. | Add the line. |
| `Value 2 is not used by the query (no $2 in it)` | A line in **Values** has no placeholder. | Remove the line or use `$2`. |
| `The connection URL must look like postgresql://user:password@host/db` | The secret holds something else. | Store a URL that starts with `postgresql://`. |
| `The connection URL uses 'options', which is not accepted (allowed: host, port, dbname, user, password, sslmode, sslrootcert)` | A parameter that is not allowed. | Take it out. |
| `The connection URL has more than one '@': write an '@' in the user name or the password as %40` | An `@` in the password. | Write `%40`. |
| `The address is not allowed (private network address)` | The database is on a private address and **Private network** or the operator's permission is missing (`refused`). | See above. |
| `Could not connect to the database: the user or the password was refused` | Also: `the database does not exist`, `the connection was refused`, `the connection timed out`, `the TLS negotiation failed (check sslmode)`, `the connection failed` (`unavailable`). | Check the URL and the database. |
| `42P01: relation "nothing" does not exist` | The database says no. The code before the colon is the SQL state (`not_found` for a missing table, column or function). | Read the message of the database. |
| `Timeout after 30 s` | The statement ran longer than **Timeout (seconds)**; the text can end with `: the statement was stopped` (`timeout`). | Raise the timeout (up to 120) or make the statement cheaper. |

The URL, the user, the password and the address never appear in a message.

## Limits

**Max rows** 1 to 1000, default 100. The rows kept are at most the size of a value kept whole as JSON (960 KiB by default, a setting: [Numeric limits](references-limits.md); the run context holds only a part of it and a reference reads the rest from the step), and the first row is always kept whole (up to 4 MiB; a bigger one fails and says so), so rows with texts of 100,000 characters are readable. When more rows match, `truncated` is `true`. **Timeout (seconds)** 1 to 120, default 30: it covers the look-up, the connection and the statement, and the database gets the same limit as its statement time. The query and the values are at most 100000 characters each, and at most 100 values.

Related pages: [SQLite](node-sqlite.md), [The guard of outgoing requests](integration-nodes-outgoing-guard.md), [HTTP request](node-http.md), [Failures and their kinds](execution-nodes-failures.md).
