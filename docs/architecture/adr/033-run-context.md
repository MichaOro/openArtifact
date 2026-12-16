# ADR-033: Run context

**Status:** Accepted  
**Date:** 2026-11-22  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-021](021-execution-nodes-as-executors.md), [ADR-025](025-execution-history-and-retention.md)  
**Amended by:** [ADR-174](174-a-reference-to-the-output-of-a-node-is-the-whole-output.md), [ADR-035](035-artifact-types-and-card-parameters.md), [ADR-037](037-agent-harness.md), [ADR-039](039-edit-fields-switch-rules-and-run-limits.md), [ADR-044](044-artifact-fields.md), [ADR-072](072-result-contract.md), [ADR-082](082-references-by-id-and-the-publish-check.md), [ADR-083](083-inputs-and-outputs-of-actions.md)  
**Implemented in:** migration 0028 (`executions.context`); `engine/context.py`, `engine/runner.py` (`_record`), `engine/executors.py`, `engine/http_runner.py`, `engine/code_runner.py`, `engine/schemas.py`, `graph/node_types.py`, `graph/repository.py`; `static/js/tasks/context-block.js`  
**Affected chapters:** [05.01](../arc42/05-building-block-view/05.01-domain-model.md), [05.06](../arc42/05-building-block-view/05.06-execution-engine-internals.md), [06.06](../arc42/06-runtime-view/06.06-start-of-an-execution.md), [12](../arc42/12-glossary.md); guides [execution nodes](../../guides/execution-nodes.md), [execution history](../../guides/execution-history.md), [security](../../guides/security.md), [concepts](../../guides/concepts.md), [integration](../../guides/integration.md), [API reference](../../guides/api-reference.md)

## 1. Title

A context per run: variables and the results of the nodes that ran, readable by later nodes.

## 2. Context

Nodes of an action ran independently: a later node could not use what an earlier one produced. Branching on a value
(If/Switch nodes), card parameters and an agent all need a place where a run keeps values, and a way for a node to read
them without a scripting language.

## 3. Decision

- **Storage.** `executions.context` (JSON text, default `{}`, deferred) is the only copy. The live run reads and writes it
  through `pipeline_runs.execution_id`; deleting the execution (by hand, retention, clear, policy, artifact FK cascade)
  deletes the context. A new start opens a new execution and so begins empty. `recover()` does not touch it: the
  context of an interrupted run stays readable.
- **Shape.** `{"vars": {name: value}, "nodes": {key: {name, kind, outcome, port, exit_code, output, reason, data, at,
  truncated?}}}`. Per node only the compact facts and the output cut to 4 KiB (the whole output stays in
  `run_node_results`, the single place for it); the whole context at most 64 KiB, the variables alone at most 32 KiB.
  When the context grows too large the oldest node results lose their output, then their data, then are dropped;
  variables are never dropped, a write that does not fit fails the writing node with that reason.
- **Writing.** The engine records every executed node (Code, HTTP, timer) with a single `UPDATE` of the execution row
  that also counts the step, in the transaction of the step record, from the already masked result. A Code node's result
  protocol (last stdout line, JSON with `ok`) may carry `"vars": {name: value}`: names `[a-z][a-z0-9_]{0,63}`, JSON values
  nested at most 3 levels, at most 100 per node; only a passing node's variables count; an invalid one fails the node
  with "Invalid vars: ...". The line must fit the 8 KiB tail the protocol is read from.
- **Node keys.** The key of a node is its name with characters outside `A-Za-z0-9_-` replaced by `_`. Names are not
  unique. A reference resolves to the node of the frozen snapshot that has that name; two different nodes with the same
  name make it fail with "ambiguous node name" (both are listed). A node that ran several times keeps its latest result.
- **References** (one module, `engine/context.py`; no expressions): `${node.NAME.output|exit_code|outcome|reason|data}`,
  `${node.NAME.data.key.sub.0}`, `${var.name}`. Text as it is, anything else as compact JSON. Allowed in an HTTP node's URL
  path and query (percent-encoded, never scheme or host), header values and body. A Code node's text is never
  interpolated; the whole context is the read-only file `context.json` in its temporary working directory. Context and
  secret references are replaced in one pass: a replaced value is never scanned again, so a response that contains
  `${secret:X}` stays that text. An unresolvable reference fails the node with a reason that names it.
- **Visibility.** The execution detail (`GET .../executions/{id}`, `/api/v1`, MCP `get_execution`) and
  `GET .../executions/{id}/context` carry the context; lists do not; a run read has `context_size`. Saving an HTTP node
  returns `warnings` about ambiguous, unknown or malformed references (it is saved anyway).

## 4. Consequences

- Cost: one UPDATE of one row per executed node, no additional query; at most 64 KiB written per node. The context counts
  toward the retention budget: with the default of 50 executions per artifact an execution holds at most about 1 MiB of
  step output plus 64 KiB of context.
- `context.json` exists only in the node's temporary directory (tmpfs `/tmp`), written just before the script starts and
  removed with the directory; nothing persistent is written to disk.
- Context values are text from outside (responses, script output): references paste them literally, nothing evaluates
  them. A node that reads a secret can still put it into a variable on purpose; masking covers the value as the node
  returns it, like everywhere else (ADR-024).
- The context lives in the execution row, so every way of deleting an execution (or its artifact) removes it and,
  with `auto_vacuum = FULL` (ADR-005, update of 2026-11-22), gives its space back to the file system.
- Follow-ups: editor autocomplete for references, the If/Switch nodes, card parameters, the agent, resuming a stopped run
  with its context.

## Addendum (2026-11-26): the result contract

Every node entry in the context has the same core, `success` (derived from `outcome`), `attempts` and `duration_ms` among it, and the references `${(Node).success}`, `.attempts` and `.duration_ms` read them: [ADR-072](072-result-contract.md). A context stored before it answers (`success` from `outcome`, `attempts` 1).

## Addendum (2026-12-03): `${now}`, the time of the evaluation (card #448)

A reference of its own kind, `${now}`, gives the time at which the text that holds it is evaluated: UTC, ISO 8601 to the second, with `Z` (`2026-12-03T09:15:00Z`; the fraction of a second is cut, not rounded). It is the first reference with no name and no path.

- **Not frozen.** Nothing of it is stored in the run context: `engine/context.py` `resolve` asks `engine/clock.py` every time, so two nodes of one run, or one node in two rounds of a loop, see two times. A value that has to stay is stored by a node (an Edit Fields node `started = ${now}`) and read as `${var.started}`.
- **One clock, replaceable.** `engine/clock.py` `utcnow()` is the only place the engine reads the time for a reference; a test replaces it (`monkeypatch.setattr(clock, "utcnow", ...)`), so no test depends on the real time.
- **Where it works.** In every setting that reads references (If, Set, HTTP, Agent *Inputs*, ...), by the same rules as the other references: not in the scheme or host of a URL, percent-encoded in a URL path or query, and never in the source of a Code node (references are settings, never code; a script reads the time with `datetime`).
- **Not in a prompt of an agent**, as no node result or variable is (ADR-064): the prompt is refused when published (`agents/render.py`), the time goes in through the *Inputs* mapping (`when = ${now}`).
- **The check before publishing** knows it (`graph/preflight.py`): no finding for `${now}`, a `reference_malformed` error for `${now.x}`. The editor offers `now` after `${` as a complete entry with the clock icon (`static/js/editor/reference-completion.js`).
- **For the If node.** A condition of type Date & Time compares `${now}` as written, without a change of zone (card #445).

## Addendum (2026-12-15): time formats for `${now}` and safe Workbench file names

`${now}` alone stays as it is (ISO 8601, UTC, `Z`). `${now:date}` gives `2026-12-15`, and `${now:PATTERN}` formats the same UTC time with the codes `%Y %m %d %H %M %S %f %L %%` (standard strftime meaning: `%m` is the month, `%M` the minute; `%f` microseconds, `%L` milliseconds; any other character is taken as typed). The allowed set is one table, `engine/clock.py` `FORMAT_CODES` and `NAMED_FORMATS`, read by the engine (`format_now`) and by `parse` (so the check before publishing and the save-time check report an unknown code, such as `%h` or `%ms`, as a malformed reference that names the code and lists the allowed ones). A run that meets one fails with the same message; nothing is guessed. The editor offers `now` and `now:date` and its help names the pattern form; it needs no list, the server decides. The format may hold any character except `}`; the file-name rule (`runtime/file_paths.py`) is not loosened.

- **Safe Workbench name.** `engine/file_names.py` `SafeName` makes the *File name* of the Workbench node's Add (Remove and Read name a file that is there and stay as they were) safe after the references are resolved: every character of a value outside letters, digits, `.`, `_`, `-` and space becomes `_` (a `/` of a value too, so a value never makes a folder or a `..`; the one exception is a value that is exactly the path of a file that is in the Workbench, which `${loop.item.path}` over its files needs to rewrite each file under its own name, ADR-123); the same for the characters of the template itself except its own `/`. The last part is cut to `MAX_NAME_CHARS` (100, the segment limit of `file_paths`), keeping an ending the template ends with. What was changed is said in the step's note (`reason`), never with the value. `RunView.render` got the parameter `value_filter` for this. `check_path` is unchanged and still runs on the result.
- **Not touched.** The Code node's output files, the Artifact node's file names and *Hand over as* keep the strict check and fail on a bad name; they take a name the owner writes or a script returns, which is not the same concept.

