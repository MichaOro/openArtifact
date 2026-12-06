# ADR-068: The SQLite node: read-only data of the application, for guard actions

**Status:** Accepted  
**Date:** 2026-11-25  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-041](041-github-and-postgres-nodes.md) (a node that runs SQL), [ADR-060](060-guards.md) (what a guard action can read)  
**Amended by:** [ADR-130](130-agent-rounds-written-while-they-run.md)  
**Implemented in:** `engine/sqlite_runner.py`, `engine/guard_views.py`, `graph/nodes/sqlite.yaml`, `graph/nodes/sqlite_tool.yaml`, `agents/local_tools.py` (`build_sqlite_tool`), `tests/test_sqlite_node.py`  
**Affected chapters:** guides [execution-nodes](../../guides/execution-nodes.md), [guards](../../guides/guards.md), [extending](../../guides/extending.md)

## 1. Context

A guard that judges whether a run is healthy has to look at data of the application: how long ago the last step was, which tool
calls an agent made, how many artifacts a lane holds. The owner's n8n guards did exactly that (an AI agent reading a database the
guard was given). For the other nodes, the information is in the database of the application, which also holds secrets (credentials,
tokens, provider keys, settings) and the content of every run. A node that runs SQL on it must therefore be safe by construction.
It is for every user, not only for developers; it is never for writing (for that there are the API, MCP and the interface).

## 2. Decision

- **A node "SQLite"** (flow node, menu group *Apps and data* like Postgres) and **a tool "SQLite Tool"** (for an agent, like the Postgres
  Tool) run **one read-only statement**. Both are **guard-only** (`purposes: [guard]`, ADR-067): the "+" menu of a pipeline action does
  not offer them and the server refuses them there.
- **The database enforces it, not the text of the statement.** The file is opened read-only (`mode=ro`, `query_only`). An
  **authorizer** (`sqlite3.set_authorizer`) decides every step the engine takes while it prepares the statement: a `SELECT` is fine;
  `INSERT`, `UPDATE`, `DELETE`, `CREATE`, `DROP`, `ALTER`, `ATTACH`, `PRAGMA`, transactions, `VACUUM`, ... are refused; so are
  `load_extension`, `fts3_tokenizer` and the like as functions. One statement only; values travel as parameters (`?1`, `?2`); a time
  limit interrupts the engine (also a recursive query that never ends); a row limit and a byte limit cut the answer.
- **Only views are read.** A data source lists the views a statement may read (for the application's own database the five
  `v_guard_*` views, see `engine/guard_views.py`: runs, steps, tool calls, artifacts, lanes, without content columns or secrets).
  Naming a table, quoted or in another case, is refused. What a view reads inside is learnt from its definition in the very
  database (`view_reads`), so a `WITH` that is named like a listed view cannot read more than that view does. The views are made again
  at every start (`guard_views.install`), so they follow the tables.
- **A fixed floor no setting lifts:** tables whose name says secret, credential, token, provider, setting or password, and
  columns that hold a password, a key or a hash, can never be read, not even through a view. The author can block **more** (the
  setting *Blocked tables*, `table` or `table.column`, an optional setting), never fewer; a view that reads a blocked column is
  blocked as a whole. A count (`count(*)`, `EXISTS`) of a table that is not denied shows how many rows there are, never what is in
  them (SQLite reports it as a read without a column; it cannot be told from a direct count, so it is allowed).
- **Data sources are registered by name** (`Limits.data_sources`), the node has a choice *Data source* and no field for a path.
  Today there is one, `app`. An extension can register its own SQLite file, with its own list of readable views and its own
  denials; the node needs no change. A manifest lists the choices it offers (`options`).
- **The result is JSON** like the Postgres node's: `rows`, `columns`, `row_count`, `truncated`, and the rows as the output.

## 3. Consequences

- A health check can be a Code node or an Agent (with the tool) that reads the views, or a plain query with a rule on the result.
  The events of a running agent step (tool calls, times) are only in the views for a finished step until the event log (card #100)
  is written during the run.
- The views are an interface that is documented and kept stable: a migration that changes a table behind a view keeps the view
  working. Changing a view's columns is a change of the interface.
- Safe by construction does not mean harmless: a long query can still cost time (the limit bounds it), and a view shows titles and
  numbers of every artifact. The author of the guard action decides what leaves the action (it is a normal action).

## Addendum (2026-12-02, card #430, ADR-130): views for a running agent, text from outside, the guards' decisions

- **Health views.** `v_guard_agent_turns` (one row per round of an agent step, also while it works) and `v_guard_agent_calls` (one row per tool call) hold numbers, names, the
  fingerprint of the arguments (`args_key`), the size of each result, error signs, times and the first 500 characters of the model's text. **No argument and no result of a tool.** They
  read plain columns of `run_agent_turns`, never its `payload`: a `WITH` named like a view reads what that view reads, so a view on the payload would give a shadowing statement
  everything. `v_guard_tool_calls` reads the rounds of finished steps from the table too (its `arguments` column is empty for them).
- **Content view, separate.** `v_guard_outside_agent_content` holds the full text, the arguments and the results of the calls and the output of the agent step. It is **text from
  outside** and can try to steer an agent that reads it. It is not in the data source `app`; the second data source `app_content` has it, chosen by the author in the *Data source*
  field of the SQLite node (a guard that checks whether the agent did its job needs the output). The SQLite Tool offers only `app`. Neither source reaches a base table.
- **`v_guard_decisions`:** the earlier decisions of the guards in the execution (time, guard, scope, event, consequence, outcome, facts as text, reason), from the firings kept in
  `executions.guard_state`.

## Addendum (2026-12-02, card #431): a `WITH` named like a view, and the layer of views

- **The finding.** The check "what a listed view reads inside" (`view_reads`) allowed a `WITH` that carries the name of a view to read what that view reads, because SQLite
  reports the reads of a `WITH` with the name of the `WITH`, exactly as it reports the reads inside a view of that name. `WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results)
  SELECT * FROM v_guard_tool_calls` returned `detail` (system and user prompts, tool arguments and results), in both data sources. Only a name tells the two apart, so the name had
  to be one a statement cannot know.
- **The decision: the boundary is in the database connection, not in the text of the statement.** For every connection the node makes (see `engine/sqlite_runner.py`, `expose`),
  each listed view is made again in the *temporary* schema as an **internal view** under a random name (`i` and 24 hex digits, new for every connection, never in a message) and
  the listed name becomes a thin temporary view `SELECT * FROM <internal>`. The authorizer then allows a read of a base table only with the innermost view being an internal view and
  only for the columns that view reads (found by preparing it once with a recording authorizer); a read of an internal view only from its own listed view; a read of a listed view only
  from the temporary schema, so the file's own view (`main.<view>`) is not readable from a statement. A `WITH` named like a listed view is reported with the listed name, which is allowed to
  read nothing inside: the statement of the finding is refused by the engine ("Not allowed here: run_node_results ..."), in every spelling, and so is a shadow next to a real read of the view.
  The temporary views live in the connection only (the file is opened read-only and stays byte for byte as it was).
- **Why not only a refusal by name, and why not an authorizer alone.** A text check must understand all of SQLite's spellings (quotes, comments, `MATERIALIZED`, a column list) and
  any mistake is a hole; an authorizer on the old names cannot separate a view from a `WITH` at all (event for event the same, also for a copy of the view's definition with `json_each(detail, '$')`).
  The layer makes the engine the judge. Besides it, a **clear refusal by name** stays (`shadowed_names`): a `WITH` (any name the statement defines) that is named like a listed view is refused
  with "'name' is named like a view of this data source ...", before the connection is opened; it is the message, no longer the lock (the tests switch it off and the engine still refuses).
- **`EXPLAIN` is not available** in the node: the plan of a statement names the internal views, whose names are the only secret of the layer. Other ways were tested one by one (aliases, `main.`/`temp.`,
  `sqlite_master`, `sqlite_temp_master`, `json_each`/`json_tree` over columns, recursive CTEs, upper and lower case, comments, `ATTACH`, `DETACH`, `PRAGMA` and the `pragma_*` table functions,
  `load_extension`, `readfile`, `writefile`, `fts3_tokenizer`, `RETURNING`, several statements, triggers, `CREATE` and `DROP`, `VACUUM INTO`); each is refused, in words (tests: `tests/test_sqlite_shadow.py`).
- **Left as it was:** `v_guard_tool_calls` still gives `arguments` (first 200 characters) of the steps from before card #430, that is a column of the view and meant. A count (`count(*)`, `EXISTS`) of a base
  table shows how many rows there are; that stays (see above). A statement that names a view with `main.` is refused now (it was allowed before): use the plain name.

## Addendum (2026-12-02, card #432): the text of an action that passed is kept with its firing

- **What is kept.** When the guard's own action passes, the firing keeps `reason`: the output of the last node of the action that wrote anything (its reason when it wrote no output),
  whole from the engine, cut by the monitor at 2000 characters (`REASON_KEPT`) with `reason_cut: true`; nothing is cut without that mark. A node's secrets are masked in its output
  before it gets here, as in every step. A failing action keeps what it had (`detail`: "its action failed: ...; fallback"); it gets no `reason`. `detail` (300 characters) is unchanged.
- **Limits.** The last 100 firings are kept per execution as before, so a guard history holds at most 100 x 2000 characters. The activity entry of the card carries the same fields and
  shows the first 240 characters with an ellipsis.
- **Health view.** `v_guard_decisions` has `reason` (the first 500 characters, the length of the model text in `v_guard_agent_turns`) and `reason_cut` (1 when the text is cut anywhere).
  It is the result of the guard's own evaluation, not the work of an agent; an action that quotes an agent's content in its answer puts that content there on its author's decision.
  There is no second, full-text view: the stored text is already limited to 2000 characters. No migration: `guard_state` is JSON.
