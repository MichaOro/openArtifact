---
id: recipes-postgres
title: "Recipe: read rows from PostgreSQL, process them and write back"
summary: Read the open rows of a PostgreSQL table with a Postgres node, sum them up in a Code node, write the result back with a second Postgres node that may change data, and report it on the card.
order: 2350
since: 0.1.0
tags: [recipe, postgres, database, sql, rows, write back, secret, code]
---

# Recipe: read rows from PostgreSQL, process them and write back

## Problem

A table in your PostgreSQL database holds tickets. Every open ticket should be looked at once: a pipeline reads them, counts the urgent ones, marks them all as `triaged` in the table so that the next run does not read them again, and leaves a short report on the card.

## Wanted result

After one start the table has the status `triaged` for the three tickets that were open, the ticket that was closed is untouched, and the card has the comment `Triaged 3 tickets. 3 open tickets, 2 high priority: 1, 4`.

## Prerequisites

- A PostgreSQL server that the instance can reach, and a database role that may read and update the table. Give the role no more than it needs: the node can change data when you allow it.
- A stored secret named `TICKETS_DB` that holds the connection URL, `postgresql://user:password@host:5432/dbname` (add `?sslmode=require` for TLS). Store it under **Settings > Credentials**; this needs an access token on the instance. The URL is never kept in the node, so it is not in the pipeline or in the history of a run.
- A database on a private or local network (such as `localhost` or `192.168.1.20`) is refused unless the operator allows private networks **and** the node has its switch **Private network** on.
- The node **Code** needs a runner ([The Code node](code-node.md)).

The table of this recipe:

```sql example=tickets app
CREATE TABLE tickets (id int PRIMARY KEY, title text, priority text, status text);
INSERT INTO tickets VALUES
  (1, 'Login is broken', 'high', 'open'),
  (2, 'Slow search', 'normal', 'open'),
  (3, 'Typo on the start page', 'low', 'closed'),
  (4, 'Export fails for large files', 'high', 'open');
```

## Nodes used

| Node | Page | What it does here |
|------|------|-------------------|
| Postgres | node page of the Postgres node (chapter 10) | reads the rows, writes the status back |
| Code | [The Code node](code-node.md) | counts and builds the list of ids |
| Artifact | [Comments and card fields](passing-data-card.md) | writes the report |

## The pipeline

One definition **Triage**, put into a pipeline with one stage **Tickets** and one action:

```text example=triage
Trigger.out -> Open.in
Open.pass -> Sort.in
Sort.pass -> Close.in
Close.pass -> Note.in
Note.pass -> Output.pass
```

```text example=triage-pipeline
Trigger.out -> Tickets.start
Tickets.start -> Triage.in
Triage.pass -> Tickets.end
Tickets.end -> Complete.in
```

## Full configuration

Settings that are not named stay at their defaults.

### The node Open (Postgres): read

**Connection secret** is the name of the stored secret, not the URL. **Query** is one SQL statement; a value goes in as `$1`, never as `${...}`. **Values** has one value per line: the first is `$1`. **Allow changes** stays off: the statement runs in a read-only transaction that is rolled back, so it cannot change anything. **Max rows** is the most rows that are kept (100 by default, at most 1000). **Private network** is on for a database on your own network.

```text setting=triage.Open.secret
TICKETS_DB
```

```text setting=triage.Open.query
SELECT id, title, priority FROM tickets WHERE status = $1 ORDER BY id
```

```text setting=triage.Open.values
open
```

```json setting=triage.Open.allow_private
true
```

```json setting=triage.Open.max_rows
100
```

### The node Sort (Code)

The rows are in `data.rows` of the step **Open**, a list of objects, one per row. The script counts and returns the ids as a text that PostgreSQL can read as a list of numbers:

```python example=sort app
rows = context["nodes"]["Open"]["data"]["rows"]
high = [row["id"] for row in rows if row["priority"] == "high"]
ids = [row["id"] for row in rows]
result = {
    "output": f"{len(rows)} open tickets, {len(high)} high priority: "
    + ", ".join(str(i) for i in high),
    "data": {"ids": "{" + ",".join(str(i) for i in ids) + "}", "count": len(rows)},
}
```

### The node Close (Postgres): write back

The same node, with **Allow changes** on: the statement may change data and is committed. `RETURNING id` makes the update give back the rows it changed.

```text setting=triage.Close.secret
TICKETS_DB
```

```text setting=triage.Close.query
UPDATE tickets SET status = 'triaged' WHERE id = ANY($1::int[]) RETURNING id
```

```text setting=triage.Close.values
${(Sort).data.ids}
```

```json setting=triage.Close.allow_write
true
```

```json setting=triage.Close.allow_private
true
```

### The node Note (Artifact)

Resource **Comment**, operation **Add comment**:

```text setting=triage.Note.operation
Add comment
```

```text setting=triage.Note.text
Triaged ${(Close).data.row_count} tickets. ${(Sort).output}
```

## Example values

The table above, and the connection URL of your database in the secret. The test of this page uses a throwaway PostgreSQL server and a secret of the same name.

## Expected result

The step **Open** returns the rows as a JSON list in its output; the same list is `data.rows`, with the names of the columns (`data.columns`), their number (`data.row_count`) and `data.truncated`, which is `false` when no row was left out:

```text expected=triage step=Open
[{"id": 1, "title": "Login is broken", "priority": "high"}, {"id": 2, "title": "Slow search", "priority": "normal"}, {"id": 4, "title": "Export fails for large files", "priority": "high"}]
```

The step **Sort**:

```text expected=triage step=Sort
3 open tickets, 2 high priority: 1, 4
```

```json expected-data=triage step=Sort
{"ids": "{1,2,4}", "count": 3}
```

The step **Close** returns what `RETURNING id` gave back:

```text expected=triage step=Close
[{"id": 1}, {"id": 2}, {"id": 4}]
```

The card has the comment:

```text expected=triage comments
Triaged 3 tickets. 3 open tickets, 2 high priority: 1, 4
```

And the table, read afterwards with `SELECT id, status FROM tickets ORDER BY id`, is:

```text example=table-after app
(1, 'triaged')
(2, 'triaged')
(3, 'closed')
(4, 'triaged')
```

Start the pipeline again and the step **Open** returns `[]`: nothing is open. The Code node then gets an empty list and the comment reads `Triaged 0 tickets. 0 open tickets, 0 high priority: `. The pipeline does not stop on an empty result; add an If node after **Open** if it should (`${(Open).data.row_count}` is the number).

## When it fails

The note of a failed run reads `"Triage" failed: ` and then the reason of the step that failed. The reason of a database error starts with the five-character code of PostgreSQL. Each message below was produced by the test of this page.

| What you see | Kind | Cause | What to do |
|--------------|------|-------|------------|
| `No secret with the connection URL is set` | `credentials_missing` | The setting **Connection secret** is empty. | Write the name of the stored secret. |
| `Secret NOT_STORED does not exist` | `credentials_missing` | No secret has that name. | Store it under **Settings > Credentials**. |
| `Could not connect to the database: the user or the password was refused` | `unavailable` | The URL of the secret has a wrong user or password. The message names neither. | Correct the secret. |
| `The address is not allowed (private network address)` | `refused` | The database is on a private network and the node's switch **Private network** is off, or the operator has not allowed private networks. | Switch it on; ask the operator for the setting. |
| `The query is empty` | `invalid_input` | The field **Query** has no text. | Write the statement. |
| `Value 1 is not used by the query (no $1 in it)` | `invalid_input` | **Values** has a line that the query does not use. | Remove the line or use `$1`. |
| `42703: column "idd" does not exist` | `not_found` | A column name is wrong. | Correct the query. |
| `42P01: relation "ticket" does not exist` | `not_found` | The table name is wrong. | Correct the query. |
| `25006: cannot execute UPDATE in a read-only transaction (the node is read-only: turn on 'Allow changes' to write)` | `permission_denied` | A statement that changes data runs in a node with **Allow changes** off. Nothing was changed. | Switch **Allow changes** on in that node, and only there. |
| `22P02: malformed array literal: "abc"` | `refused` | A value cannot be turned into the type the query expects. | Check what the earlier node hands over (here `${(Sort).data.ids}`). |

Two things do not fail and are easy to miss:

- **A result that is cut.** More rows than **Max rows** are left out, and the node still passes. `data.truncated` is then `true` and the output has only the rows that were kept. With **Max rows** 2 the whole pipeline of this page triages two tickets and says so in the comment (`Triaged 2 tickets. 2 open tickets, 1 high priority: 1`), and the third stays open. Put an If node after the read that stops when `${(Open).data.truncated}` is `true`, or raise **Max rows** (at most 1000).
- **A write that is tried again.** If you switch **Retry on fail** on for a node that changes data, a statement can be done twice. Retry the read, not the write ([When a node or an action fails](actions-failures.md)).

A value reaches the database as a bound value, never pasted into the statement: a text like `x' OR '1'='1` in **Values** is only a text and matches no status. Put every value into **Values** and write `$1` in the query.

## Another way

**Let the database count.** The node **Code** only counts. When you need nothing but numbers, one query does it and the pipeline needs one node less (and no runner):

```text example=count
Trigger.out -> Count.in
Count.pass -> Note.in
Note.pass -> Output.pass
```

```text setting=count.Count.secret
TICKETS_DB
```

```text setting=count.Count.query
SELECT count(*) AS total, count(*) FILTER (WHERE priority = 'high') AS high FROM tickets WHERE status = $1
```

```text setting=count.Count.values
open
```

```json setting=count.Count.allow_private
true
```

```text setting=count.Note.operation
Add comment
```

```text setting=count.Note.text
${(Count).data.rows.0.total} open tickets, ${(Count).data.rows.0.high} high priority
```

```text expected=count comments
3 open tickets, 2 high priority
```

The query returns one row, and `data.rows.0` is that row. Use the database for counts, sums and groups, and for filters: it reads only what you need, so **Max rows** is never in the way. Use the Code node when the work is not SQL (text, dates, the shape of the result) or when it needs rows from two different sources.

**An agent asks the questions.** An agent can be given a **Postgres Tool**: one function that runs a query you wrote with parameters you declare, and that reads unless **Allow changes** is on ([Agents and prompts](agents-and-prompts.md)). Use it when the question is not known in advance and a person phrases it; the query itself stays yours, the agent only fills in its parameters. For a fixed job like this one, the nodes are cheaper and the same every time.

## Related pages

[The Code node](code-node.md), [Passing JSON from node to node](recipes-json-between-nodes.md), [Handle failures](recipes-error-paths.md), [Worked examples and solution recipes](recipes.md).
