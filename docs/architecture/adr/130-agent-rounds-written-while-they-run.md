# ADR-130: The rounds of an agent step are written while the agent works: the table `run_agent_turns`, two health views and one content view for guards

**Status:** Accepted  
**Date:** 2026-12-02  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-068](068-sqlite-node-for-guard-actions.md) (new views, a second data source, the rule that a view reads only columns that hold no text from outside), [ADR-060](060-guards.md) (the earlier decisions of the guards are readable)  
**Amended by:** —  
**Implemented in:** migration `0102_agent_turns.py`, `models/runs.py` (`AgentTurn`), `engine/agent_turns.py` (`TurnStore`, `TurnLog`, `fit`, `columns_of`, `expand`), `agents/loop.py` (`persist`, `TurnSink`), `agents/runtime.py`, `engine/executors.py`, `engine/storage.py`, `engine/history.py`, `engine/guard_views.py`, `engine/sqlite_runner.py` (`content_source`), `graph/nodes/sqlite.yaml`, `tasks/service.py` and `api/tasks.py` (`agent-turns`), `static/js/execution/*` (Trace), `tests/test_agent_turns.py`, `tests/test_guard_agent_views.py`, `tests/e2e/test_agent_trace_content.py`  
**Affected chapters:** guides [guards](../../guides/guards.md), [execution history](../../guides/execution-history.md), [execution nodes](../../guides/execution-nodes.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

An agent step was written when it ended. A stop, a crash or a restart in the middle lost every round, the Trace could not show the text of the model or the arguments and results of the
calls, and a guard could only see the numbers of the in-memory telemetry (`agent.*`). The owner decided (card #430, child of #246): the rounds are written **while the agent works**; the
Trace shows their content; a guard reads them through views, in two kinds: *health* (numbers, names, the model's cut text) and *content* (text from outside).

## 2. Decision

- **A table, not a step row that grows.** The step has no row before it ends (`run_node_results` is written by the engine at the end of the node), and its sequence number is only known
  then. So the rounds live in `run_agent_turns`, keyed by **execution, node, visit and round** (`ux_run_agent_turns_round`). The *visit* is the n-th time the node's agent ran in the
  execution (a loop, a For Each or a retry runs it again); the writer takes the next free one and the unique index settles a race. The finished step says which visit is its own
  (`detail.turns_visit`).
- **Two writes per round:** when the model has answered (text, tokens, attempts, the calls it asked for as `asked`, the prompts for round 1) and when its tool calls are done (their
  results). The second also runs when a stop or an error interrupts the calls (`finally`). The cost is one small `INSERT` and one `UPDATE` per round, in WAL; a round with no call is one
  write. The agent's own time per round is seconds (a request) so the writes are noise; the guard of cost is the limit below.
- **No second copy.** At the end the step drops `detail.turns` and keeps `turns_visit`; `expand` (`tasks/service.py` `execution_step`) puts the rounds back into `detail.turns` when a
  step is read, so the API and the page see the same shape as before and steps of before the table keep their own `detail.turns`. If a write failed, the step keeps `turns` as it always
  did (`TurnLog.stored`).
- **Cuts and the limit, never silent.** Masked for the secrets of the node (every form, as the step's detail is) before anything is written. Each entry (the model's text, an argument, a
  result, a prompt) is cut at the user's *step output* limit and says so (`text_cut`, `cut` on the call, the note `[truncated: n characters left out]` in the text). The result is stored **as
  the model read it** in that round (cut at the node's tool result limit, with the model's own note, `result_cut`, and `result_chars` for the full length), a result is never above 16 KiB
  anyway. The rounds of one execution together are limited to `RUN_BYTES` (8 MiB): a round that does not fit is written with its numbers only and `omitted: "run_limit"`.
- **Counted and removed with the data of the execution.** `storage_run_data_mib` counts `run_agent_turns.size`; *Empty step data* and deleting the execution remove the rows; the table is
  a visible table in `engine/storage.py`.
- **After a stop or a restart** the rounds up to then are in the table, also those of a step that was never written; the page reads them through
  `GET .../executions/{id}/agent-turns?node_id=&after=` (the Trace of a stopped agent).
- **Guards read views, never the table.** The table has the whole round in `payload` (arguments and results) and, made from it when it is written, plain columns that hold **no text from
  outside**: counts, status, tokens, fingerprints of the arguments (`args_key`, the same hash as the `agent.*` facts), the size of each result, error signs, durations and the first 500
  characters of the model's text (`said`). The **health views** read only those columns:
  `v_guard_agent_turns` (one row per round) and `v_guard_agent_calls` (one per call). `v_guard_tool_calls` follows the finished steps into the table with the same columns; its
  `arguments` column is empty for steps since this ADR (the fingerprint is `args_key`). Reason for plain columns: a `WITH` named like a view reads what that view reads, so a view that
  reads `payload` would hand the arguments and results to a statement that shadows its name.
- **The content view is separate and chosen.** `v_guard_outside_agent_content` (`kind`: `said`, `call`, `output`) holds the full text of the model, the arguments and results and the
  output of the agent step: **text from outside** (a result can try to steer an agent that reads it). It is **not** in the data source `app`; only the data source `app_content`,
  which an author chooses in the *Data source* field of the SQLite node, reads it. The SQLite Tool (an agent asks) offers only `app`. No switch at the guard was added: the choice of the
  source in the action is the explicit, visible act, the actions of a guard are already authored by the owner, and a switch elsewhere would be a second place to forget.
- **The earlier decisions of a guard** (`v_guard_decisions`): the firings already kept in `executions.guard_state` (the last 100: time, guard, scope, event, consequence, outcome, facts as
  text, reason). A guard that checks every five minutes can send its own history with its next question. The text of a *pass* is not stored today (the action's steps are not recorded);
  that is a follow-up.
- **The `agent.*` facts stay** in memory (`engine/telemetry.py`). They could be rebuilt after a restart from the table (rounds, calls, errors, tokens, the last times) but the streaks
  (`agent.repeat`) need the order of the calls, which `v_guard_agent_calls` has; it is not done here.

## 3. Consequences

- A running agent can be looked at in the Trace and read by a guard, and what it did survives a stop. The step's `detail` is smaller by its rounds, the table holds them.
- An author who chooses `app_content` takes text from outside into the action; a model that reads it can be steered by it. The docs say so at the choice.
- A weakness of the existing views, found here and closed by card #431 (ADR-068 addendum): a `WITH` that shadowed `v_guard_tool_calls` read `run_node_results.detail` as a whole (prompts, results).
  The node now reads the views through a layer of internal views, so a `WITH` of that name reads nothing inside, and the statement is refused with a clear message.
