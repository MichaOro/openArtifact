"""The views a guard action reads the application's data through (ADR-068): a stable, documented interface, without the columns that
hold content or secrets. The SQLite node reads these and nothing else of the application's own database; a migration that changes
a table behind a view only has to keep the view working, and the views are made again at every start so they follow the tables.

======================  =========================================================================================================
View                    What it holds
======================  =========================================================================================================
``v_guard_runs``        One row per execution: its artifact, pipeline, status, who started it, whether it is a dry run, step count, the times.
``v_guard_steps``       One row per step of an execution (a node that ran): node, kind, outcome, success, tries, port, reason, error kind, the times.
``v_guard_tool_calls``  One row per tool call of an Agent step: the tool, its node, the first 200 characters of the arguments,
                        whether it failed, its duration (only for finished steps).
``v_guard_agent_turns`` One row per round of an Agent step, **also while it works** (card #430): execution, node, visit, round, times and
                        duration, the tries and the status of the last one, whether the request failed, the finish reason, how many tool
                        calls and how many failed, the tokens, and the first 500 characters of what the model wrote.
``v_guard_agent_calls`` One row per tool call of a round: execution, node, visit, round, the tool and its node, the fingerprint of the arguments,
                        the size of the result, whether it failed or was cut, its duration. **No argument and no result** (card #430).
``v_guard_outside_agent_content``  **Text from outside**: the full text of the model, the arguments and results of its tool calls and the
                        output of the agent step, one row each (``kind`` ``said``, ``call``, ``output``). Not part of the data source ``app``:
                        only ``app_content``, which an author chooses on purpose (ADR-130).
``v_guard_decisions``   The earlier decisions of the guards in this execution: number, time, guard, scope, event, consequence, outcome, the
                        facts as text and the reason (the last 100 are kept), and for an action that passed the first 500 characters of what it
                        answered (``reason``, ``reason_cut`` when more was said, card #432).
``v_guard_artifacts``   One row per artifact (card): number, title, lane (the lane's id) and lane_title, parent, where it sits in a pipeline, the times.
``v_guard_lanes``       The lanes of the board in order: id, title, position.
======================  =========================================================================================================
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

#: The views that hold text from outside (arguments and results of tools, what the agent wrote): not readable through the data source ``app``.
CONTENT_VIEWS = frozenset({"v_guard_outside_agent_content"})

VIEWS: dict[str, str] = {
    "v_guard_runs": (
        "SELECT id, task_id, number, pipeline_name, started_stage_name, started_action_name, final_stage_name, "
        "final_action_name, status, started_by, dry_run, step_count, created_at, started_at, finished_at FROM executions"
    ),
    "v_guard_steps": (
        "SELECT id, execution_id, seq, node_id, node_name, kind, outcome, (outcome = 'pass') AS success, attempts, port, exit_code, reason, error_kind, started_at, finished_at "
        "FROM run_node_results"
    ),
    "v_guard_tool_calls": (
        "SELECT n.execution_id AS execution_id, n.id AS step_id, n.node_name AS step_name, n.seq AS step_seq, "
        "t.key AS turn, json_extract(c.value, '$.tool') AS tool, json_extract(c.value, '$.node_name') AS tool_node, "
        "substr(json_extract(c.value, '$.arguments'), 1, 200) AS arguments, "
        "json_extract(c.value, '$.error') AS is_error, json_extract(c.value, '$.duration_ms') AS duration_ms "
        "FROM run_node_results n, json_each(n.detail, '$.turns') t, json_each(t.value, '$.tool_calls') c "
        "WHERE n.kind = 'agent' "
        # the steps since card #430 keep their rounds in run_agent_turns and say which visit is theirs (detail.turns_visit)
        "UNION ALL "
        "SELECT n.execution_id, n.id, n.node_name, n.seq, p.turn - 1, json_extract(c.value, '$.tool'), json_extract(c.value, '$.tool_node'), "
        "NULL, json_extract(c.value, '$.is_error'), json_extract(c.value, '$.duration_ms') "
        "FROM run_node_results n JOIN run_agent_turns p ON p.execution_id = n.execution_id AND p.node_id = n.node_id "
        "AND p.visit = json_extract(n.detail, '$.turns_visit'), json_each(p.calls) c "
        "WHERE n.kind = 'agent'"
    ),
    "v_guard_agent_turns": (
        "SELECT execution_id, node_id, visit, turn, started_at, finished_at, "
        "CAST(ROUND((julianday(finished_at) - julianday(started_at)) * 86400000) AS INTEGER) AS duration_ms, "
        "attempts, http_status, is_error, finish_reason, wrap_up, "
        "json_array_length(calls) AS tool_calls, "
        "(SELECT COUNT(*) FROM json_each(calls) c WHERE json_extract(c.value, '$.is_error')) AS tool_errors, "
        "tokens, prompt_tokens, completion_tokens, cached_tokens, text_chars, said AS text, omitted "
        "FROM run_agent_turns"
    ),
    "v_guard_agent_calls": (
        "SELECT p.execution_id AS execution_id, p.node_id AS node_id, p.visit AS visit, p.turn AS turn, c.key AS call, "
        "json_extract(c.value, '$.tool') AS tool, json_extract(c.value, '$.tool_node') AS tool_node, "
        "json_extract(c.value, '$.args_key') AS args_key, json_extract(c.value, '$.result_chars') AS result_chars, "
        "json_extract(c.value, '$.is_error') AS is_error, json_extract(c.value, '$.cut') AS cut, "
        "json_extract(c.value, '$.duration_ms') AS duration_ms "
        "FROM run_agent_turns p, json_each(p.calls) c"
    ),
    "v_guard_outside_agent_content": (
        # TEXT FROM OUTSIDE (ADR-130): what the agent wrote, what it asked its tools and what they gave back, and what the agent step returned.
        # Only the data source ``app_content`` reads it, and only an author who chooses that source.
        "SELECT execution_id, node_id, visit, turn, 'said' AS kind, NULL AS call, NULL AS tool, NULL AS arguments, NULL AS result, "
        "json_extract(payload, '$.text') AS text FROM run_agent_turns WHERE json_extract(payload, '$.text') IS NOT NULL "
        "UNION ALL "
        "SELECT p.execution_id, p.node_id, p.visit, p.turn, 'call', c.key, json_extract(c.value, '$.tool'), "
        "json_extract(c.value, '$.arguments'), json_extract(c.value, '$.result'), NULL "
        "FROM run_agent_turns p, json_each(p.payload, '$.tool_calls') c "
        "UNION ALL "
        "SELECT execution_id, node_id, NULL, NULL, 'output', NULL, NULL, NULL, NULL, output "
        "FROM run_node_results WHERE kind = 'agent' AND output != ''"
    ),
    "v_guard_decisions": (
        # the guards' own earlier decisions in this execution (the last 100 are kept with it, ``guards/monitor.py``): a guard that checks
        # every five minutes can send its own history with its next question
        "SELECT e.id AS execution_id, CAST(f.key AS INTEGER) + 1 AS number, json_extract(f.value, '$.at') AS at, "
        "json_extract(f.value, '$.guard_id') AS guard_id, json_extract(f.value, '$.guard') AS guard, "
        "json_extract(f.value, '$.scope_type') AS scope_type, json_extract(f.value, '$.scope_name') AS scope_name, "
        "json_extract(f.value, '$.event') AS event, json_extract(f.value, '$.consequence') AS consequence, "
        "json_extract(f.value, '$.outcome') AS outcome, json_extract(f.value, '$.summary') AS summary, "
        "json_extract(f.value, '$.detail') AS detail, substr(json_extract(f.value, '$.reason'), 1, 500) AS reason, "
        "(json_extract(f.value, '$.reason_cut') IS 1 OR COALESCE(length(json_extract(f.value, '$.reason')), 0) > 500) AS reason_cut "
        "FROM executions e, json_each(e.guard_state, '$.firings') f"
    ),
    "v_guard_artifacts": (
        "SELECT id, number, title, status AS lane, "
        "(SELECT title FROM lanes WHERE lanes.key = tasks.status) AS lane_title, parent_id, pipeline_id, stage_id, action_id, created_by, created_at, "
        "updated_at FROM tasks WHERE technical = 0"
    ),
    "v_guard_lanes": "SELECT key AS id, title, position FROM lanes",
}


#: The revision that brought a view: a database at an older revision does not get it (a test that stands in for an old database, or a
#: migration in the middle of the chain, must not meet a view that did not exist then: SQLite checks every view when a table is renamed).
#: A view that is not named here has been there from the start.
SINCE: dict[str, str] = {
    "v_guard_agent_turns": "0102",
    "v_guard_agent_calls": "0102",
    "v_guard_outside_agent_content": "0102",
    "v_guard_decisions": "0102",
}


#: What a view was before a later revision changed it: used when the new select cannot be made yet because the table it reads is not there
#: (a database at an older revision). ``v_guard_tool_calls`` read only the finished steps before the rounds of an agent were written to
#: ``run_agent_turns`` (card #430).
FALLBACK: dict[str, str] = {
    "v_guard_tool_calls": (
        "SELECT n.execution_id AS execution_id, n.id AS step_id, n.node_name AS step_name, n.seq AS step_seq, "
        "t.key AS turn, json_extract(c.value, '$.tool') AS tool, json_extract(c.value, '$.node_name') AS tool_node, "
        "substr(json_extract(c.value, '$.arguments'), 1, 200) AS arguments, "
        "json_extract(c.value, '$.error') AS is_error, json_extract(c.value, '$.duration_ms') AS duration_ms "
        "FROM run_node_results n, json_each(n.detail, '$.turns') t, json_each(t.value, '$.tool_calls') c "
        "WHERE n.kind = 'agent'"
    ),
}


def _revision(conn: sqlite3.Connection) -> str | None:
    """The migration revision of the database, or ``None`` when it has none (a database made without migrations)."""
    try:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    except sqlite3.OperationalError:
        return None
    return str(row[0]) if row else None


def install(path: Path) -> None:
    """Make the views again in the database at ``path`` (after the migrations; a view that cannot be made, because a table is not
    there yet, is left out)."""
    conn = sqlite3.connect(str(path))
    try:
        revision = _revision(conn)
        for name, select in VIEWS.items():
            conn.execute(f"DROP VIEW IF EXISTS {name}")
            if revision is not None and revision < SINCE.get(name, "0000"):
                continue
            for text in (select, FALLBACK.get(name)):
                if text is None:
                    continue
                try:
                    conn.execute(f"CREATE VIEW {name} AS {text}")
                    # SQLite does not look at the tables of a view when it is made: ask it once, or a view of a table that is not there yet
                    # (a database at an older revision) is left behind and breaks the next table rebuild ("error in view ...")
                    conn.execute(f"SELECT * FROM {name} LIMIT 0").fetchall()
                    break
                except sqlite3.OperationalError:
                    conn.execute(f"DROP VIEW IF EXISTS {name}")
        conn.commit()
    finally:
        conn.close()
