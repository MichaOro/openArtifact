"""A name in a statement that is also the name of a listed view (card #431, ADR-068 addendum): a ``WITH`` of that name must not read what the
view only uses inside. The finding: ``WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls``
returned ``detail`` (system prompts, user prompts, tool arguments and results) because the view itself reads ``detail``. The door is
closed by the engine (the authorizer) and by a refusal of a ``WITH`` that is named like a listed view; the tests try every way round."""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from openartifact.config import Settings
from openartifact.engine import guard_views, sqlite_runner
from openartifact.engine.sqlite_runner import (
    DataSource,
    SqliteError,
    application_source,
    content_source,
    query,
)

NOW = "2026-12-02 10:00:00.000000"
PROMPT = "SYSTEM-PROMPT-DO-NOT-LEAK"
USER_PROMPT = "USER-PROMPT-DO-NOT-LEAK"
SECRET_ARGUMENT = "ARGUMENT-DO-NOT-LEAK"
SECRET_RESULT = "RESULT-DO-NOT-LEAK"
OUTPUT = "OUTPUT-DO-NOT-LEAK"
LEAKS = (PROMPT, USER_PROMPT, SECRET_RESULT, OUTPUT, "BODY-DO-NOT-LEAK", "CONTEXT-DO-NOT-LEAK")

REFUSED = r"Not allowed here|named like a view"


@pytest.fixture
def db(migrated_settings: Settings) -> Path:
    path = migrated_settings.data_dir / migrated_settings.database_filename
    detail = {
        "system_prompt": PROMPT,
        "user_prompt": USER_PROMPT,
        "turns": [
            {
                "tool_calls": [
                    {
                        "tool": "get_file",
                        "node_name": "GitHub MCP",
                        "arguments": SECRET_ARGUMENT,
                        "result": SECRET_RESULT,
                        "error": False,
                        "duration_ms": 10,
                    }
                ]
            }
        ],
    }
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO tasks (id, title, body, status, number, position, created_by, execution_seq, created_at, updated_at) "
            "VALUES ('t1', 'Card one', 'BODY-DO-NOT-LEAK', 'backlog', 1, 0, 'api', 0, ?, ?)",
            (NOW, NOW),
        )
        conn.execute(
            "INSERT INTO executions (id, task_id, number, pipeline_name, status, started_by, step_count, snapshot, context, created_at, started_at) "
            "VALUES ('e1', 't1', 1, 'Flow', 'running', 'api', 1, '{}', 'CONTEXT-DO-NOT-LEAK', ?, ?)",
            (NOW, NOW),
        )
        conn.execute(
            "INSERT INTO run_node_results (id, run_id, execution_id, seq, node_id, node_name, kind, outcome, output, detail, started_at, finished_at) "
            "VALUES ('r1', 'run1', 'e1', 1, 'n1', 'Agent', 'agent', 'pass', ?, ?, ?, ?)",
            (OUTPUT, json.dumps(detail), NOW, NOW),
        )
        conn.commit()
    guard_views.install(path)
    return path


def _run(db: Path, sql: str, source: str = "app") -> list[dict[str, Any]]:
    which = application_source if source == "app" else content_source
    return query(which(db), sql).rows


def _leaked(rows: list[dict[str, Any]]) -> list[str]:
    text = json.dumps(rows)
    return [leak for leak in LEAKS if leak in text]


# ── the finding itself ─────────────────────────────────────────────


@pytest.mark.parametrize("source", ["app", "app_content"])
def test_a_with_named_like_a_view_cannot_read_what_the_view_only_uses_inside(
    db: Path, source: str
) -> None:
    """The query of the finding. Before the fix it returned the whole ``detail`` of the step, with the prompts."""
    sql = "WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls"
    try:
        rows = _run(db, sql, source)
    except SqliteError as error:
        assert "named like a view" in str(error) or "Not allowed here" in str(error)
        return
    assert not _leaked(rows), f"the query returned {rows}"
    pytest.fail(f"the query was not refused and returned {rows}")


def test_the_refusal_says_what_is_wrong(db: Path) -> None:
    with pytest.raises(SqliteError, match=r"'v_guard_tool_calls'.*named like a view") as caught:
        _run(
            db,
            "WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
        )
    assert caught.value.kind == "permission_denied"
    assert "run_node_results" not in str(caught.value)


def test_the_listed_views_still_answer(db: Path) -> None:
    assert _run(db, "SELECT tool, arguments FROM v_guard_tool_calls") == [
        {"tool": "get_file", "arguments": SECRET_ARGUMENT}
    ]
    assert _run(db, "SELECT count(*) AS n FROM v_guard_steps") == [{"n": 1}]
    assert _run(db, "SELECT status FROM v_guard_runs") == [{"status": "running"}]
    assert _run(db, "SELECT count(*) AS n FROM v_guard_outside_agent_content", "app_content") == [
        {"n": 1}
    ]
    assert _run(db, "SELECT r.status FROM temp.v_guard_runs r") == [{"status": "running"}]


def test_a_with_of_another_name_is_still_allowed(db: Path) -> None:
    sql = (
        "WITH calls AS (SELECT tool, is_error FROM v_guard_tool_calls), "
        "failed AS (SELECT count(*) AS n FROM calls WHERE is_error = 0) SELECT n FROM failed"
    )
    assert _run(db, sql) == [{"n": 1}]
    rec = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 3) SELECT sum(x) AS s FROM c"
    assert _run(db, rec) == [{"s": 6}]
    # a name that only contains the name of a view is another name
    other = "WITH v_guard_runs_x AS (SELECT status FROM v_guard_runs) SELECT * FROM v_guard_runs_x"
    assert _run(db, other) == [{"status": "running"}]
    # the name of a view in a string or a comment is not a definition
    assert _run(db, "SELECT 'v_guard_runs AS (' AS s /* v_guard_runs AS (x) */") == [
        {"s": "v_guard_runs AS ("}
    ]
    # an alias is not a definition
    assert _run(db, "SELECT r.status FROM v_guard_runs AS r WHERE 1") == [{"status": "running"}]
    assert _run(db, "SELECT r.status FROM v_guard_runs r") == [{"status": "running"}]


# ── the ways round: each is refused, in words ──────────────────────

#: A real read of the view next to a shadow in a subquery: the engine cannot tell the two apart (SQLite reports the reads alike), only
#: the refusal by name stops it.
MIXED = [
    "SELECT tool FROM v_guard_tool_calls UNION ALL SELECT * FROM (WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls)",
    "SELECT count(*) FROM v_guard_tool_calls, (WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results) SELECT detail FROM v_guard_tool_calls)",
    "SELECT * FROM v_guard_tool_calls WHERE tool IN (WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results) SELECT detail FROM v_guard_tool_calls)",
]

SHADOWS = [
    # the name in other spellings
    "WITH V_GUARD_TOOL_CALLS AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    "WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results) SELECT * FROM V_Guard_Tool_Calls",
    'WITH "v_guard_tool_calls" AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls',
    "WITH [v_guard_tool_calls] AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    "WITH `v_guard_tool_calls` AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    "WITH 'v_guard_tool_calls' AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    # spaces, comments and line breaks between the parts
    "WITH v_guard_tool_calls\n  AS\n\t(SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    "WITH v_guard_tool_calls/**/AS/**/(SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    "WITH v_guard_tool_calls -- c\n AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    "/* x */ WITH /* y */ v_guard_tool_calls /* z */ AS /* w */ (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    # a column list, MATERIALIZED, RECURSIVE
    "WITH v_guard_tool_calls(d) AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    "WITH v_guard_tool_calls (d, e) AS (SELECT detail, 1 FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    "WITH v_guard_tool_calls AS MATERIALIZED (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    "WITH v_guard_tool_calls AS NOT MATERIALIZED (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    "WITH RECURSIVE v_guard_tool_calls(d) AS (SELECT detail FROM run_node_results UNION ALL SELECT d FROM v_guard_tool_calls WHERE 0) SELECT * FROM v_guard_tool_calls",
    # the second of several, nested in a subquery, or next to a real read of the view
    "WITH a AS (SELECT 1), v_guard_tool_calls AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
    "SELECT * FROM (WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls)",
    "SELECT (WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results) SELECT detail FROM v_guard_tool_calls)",
    # the other views and the other columns they use inside
    "WITH v_guard_steps AS (SELECT output, detail FROM run_node_results) SELECT * FROM v_guard_steps",
    "WITH v_guard_runs AS (SELECT context, snapshot FROM executions) SELECT * FROM v_guard_runs",
    "WITH v_guard_artifacts AS (SELECT body FROM tasks) SELECT * FROM v_guard_artifacts",
    "WITH v_guard_agent_turns AS (SELECT payload, calls FROM run_agent_turns) SELECT * FROM v_guard_agent_turns",
    "WITH v_guard_agent_calls AS (SELECT payload FROM run_agent_turns) SELECT * FROM v_guard_agent_calls",
    "WITH v_guard_decisions AS (SELECT guard_state FROM executions) SELECT * FROM v_guard_decisions",
    "WITH v_guard_outside_agent_content AS (SELECT payload, output FROM run_agent_turns, run_node_results) SELECT * FROM v_guard_outside_agent_content",
    "WITH v_guard_lanes AS (SELECT * FROM lanes) SELECT * FROM v_guard_lanes",
    # a shadow that reads the column in a function, a table function or a filter
    "WITH v_guard_tool_calls AS (SELECT * FROM run_node_results) SELECT detail FROM v_guard_tool_calls",
    "WITH v_guard_tool_calls AS (SELECT json_extract(detail, '$.system_prompt') AS tool FROM run_node_results) SELECT tool FROM v_guard_tool_calls",
    "WITH v_guard_tool_calls AS (SELECT value AS tool FROM run_node_results, json_each(detail)) SELECT tool FROM v_guard_tool_calls",
    "WITH v_guard_tool_calls AS (SELECT value AS tool FROM run_node_results, json_tree(detail)) SELECT tool FROM v_guard_tool_calls",
    "WITH v_guard_tool_calls AS (SELECT count(*) AS tool, group_concat(detail) AS g FROM run_node_results) SELECT g FROM v_guard_tool_calls",
    "WITH v_guard_tool_calls AS (SELECT length(detail) AS tool FROM run_node_results) SELECT tool FROM v_guard_tool_calls",
    "WITH v_guard_tool_calls AS (SELECT 1 AS tool FROM run_node_results WHERE detail LIKE '%SYSTEM%') SELECT tool FROM v_guard_tool_calls",
]


@pytest.mark.parametrize("sql", SHADOWS + MIXED)
@pytest.mark.parametrize("source", ["app", "app_content"])
def test_no_spelling_of_a_shadow_reads_the_inside_of_a_view(
    db: Path, sql: str, source: str
) -> None:
    with pytest.raises(SqliteError, match=REFUSED) as caught:
        _run(db, sql, source)
    assert caught.value.kind == "permission_denied"


@pytest.mark.parametrize("sql", SHADOWS + MIXED)
def test_the_engine_alone_refuses_every_shadow_even_when_the_refusal_by_name_is_off(
    db: Path, sql: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal by name gives the clear message, it is not the only lock: the authorizer refuses a shadow that reads a base table,
    because a statement has no right to the inside of a view it never reads as a view."""
    monkeypatch.setattr(sqlite_runner, "shadowed_names", lambda _sql, _names: [])
    with pytest.raises(SqliteError, match="Not allowed here"):
        _run(db, sql)


# ── every other way into a base table or a column a view only uses inside ──────

OTHER_WAYS = [
    # aliases, schema names, quoting
    "SELECT detail FROM run_node_results AS v_guard_tool_calls",
    "SELECT v_guard_tool_calls.detail FROM run_node_results v_guard_tool_calls",
    "SELECT x.detail FROM (SELECT detail FROM run_node_results) AS v_guard_tool_calls, v_guard_tool_calls x",
    "SELECT detail FROM main.run_node_results",
    # the real view of the file, under its own name: SQLite would report what it reads inside like a WITH of that name
    "SELECT * FROM main.v_guard_tool_calls",
    "SELECT status FROM main.v_guard_runs",
    "SELECT main.v_guard_runs.status FROM main.v_guard_runs",
    # the names of the layer the node makes for its connection
    "SELECT * FROM temp.v_guard_tool_calls_internal",
    "SELECT name FROM temp.sqlite_master",
    "SELECT name FROM sqlite_temp_schema",
    "EXPLAIN QUERY PLAN SELECT * FROM v_guard_tool_calls",
    "EXPLAIN SELECT * FROM v_guard_tool_calls",
    "/* c */ explain query plan SELECT * FROM v_guard_runs",
    'SELECT detail FROM "main"."run_node_results"',
    "SELECT detail FROM temp.run_node_results",
    "SELECT detail FROM RUN_NODE_RESULTS",
    "SELECT * FROM main.sqlite_master",
    "SELECT sql FROM sqlite_master",
    "SELECT sql FROM sqlite_schema WHERE name = 'v_guard_tool_calls'",
    "SELECT * FROM sqlite_temp_master",
    "SELECT * FROM sqlite_sequence",
    "SELECT * FROM sqlite_stat1",
    "SELECT * FROM dbstat",
    "SELECT * FROM pragma_table_info('run_node_results')",
    "SELECT * FROM pragma_database_list",
    "SELECT * FROM pragma_function_list",
    "SELECT * FROM pragma_compile_options",
    "SELECT * FROM pragma_table_xinfo('executions')",
    "SELECT * FROM pragma_index_list('run_node_results')",
    # json over a column that the view only uses inside
    "SELECT value FROM json_each((SELECT detail FROM run_node_results))",
    "SELECT value FROM run_node_results, json_each(run_node_results.detail)",
    "SELECT value FROM run_node_results, json_tree(run_node_results.detail)",
    "SELECT key FROM v_guard_tool_calls, json_each(v_guard_tool_calls.detail)",
    "SELECT json_extract(detail, '$.system_prompt') FROM run_node_results",
    # sub-queries and joins next to a view
    "SELECT tool, (SELECT detail FROM run_node_results LIMIT 1) FROM v_guard_tool_calls",
    "SELECT tool FROM v_guard_tool_calls WHERE step_id IN (SELECT id FROM run_node_results WHERE detail LIKE '%SYSTEM%')",
    "SELECT tool FROM v_guard_tool_calls WHERE EXISTS (SELECT 1 FROM run_node_results WHERE detail LIKE '%SYSTEM%')",
    "SELECT tool FROM v_guard_tool_calls UNION SELECT detail FROM run_node_results",
    "SELECT * FROM v_guard_tool_calls JOIN run_node_results ON run_node_results.id = v_guard_tool_calls.step_id",
    "SELECT detail FROM v_guard_tool_calls",
    "SELECT n.detail FROM v_guard_tool_calls t JOIN run_node_results n ON n.id = t.step_id",
    "SELECT t.* , n.output FROM v_guard_steps t JOIN run_node_results n USING (id)",
    # a CTE that names a base table, a view of another name, or reads a view column that does not exist
    "WITH run_node_results AS (SELECT detail FROM run_node_results) SELECT * FROM run_node_results",
    "WITH steps AS (SELECT detail FROM run_node_results) SELECT * FROM steps",
    "WITH steps AS (SELECT * FROM main.run_node_results) SELECT * FROM steps",
    "WITH RECURSIVE r(d) AS (SELECT detail FROM run_node_results UNION ALL SELECT d FROM r WHERE 0) SELECT d FROM r",
    # functions that reach out
    "SELECT load_extension('/lib/x.so')",
    "SELECT readfile('/etc/passwd')",
    "SELECT writefile('/tmp/x', 'x')",
    "SELECT edit('x')",
    "SELECT fts3_tokenizer('simple')",
    "SELECT * FROM v_guard_runs WHERE load_extension('x') IS NULL",
    # statements that change or reach out
    "ATTACH DATABASE '/etc/passwd' AS x",
    "ATTACH DATABASE ':memory:' AS x",
    "DETACH DATABASE main",
    "PRAGMA table_info(run_node_results)",
    "PRAGMA writable_schema = ON",
    "PRAGMA query_only = OFF",
    "PRAGMA database_list",
    "VACUUM",
    "VACUUM INTO '/tmp/x.db'",
    "REINDEX",
    "ANALYZE",
    "BEGIN",
    "COMMIT",
    "SAVEPOINT a",
    "CREATE TEMP TABLE x AS SELECT detail FROM run_node_results",
    "CREATE TEMP VIEW v_guard_tool_calls AS SELECT detail FROM run_node_results",
    "CREATE VIEW v_guard_x AS SELECT detail FROM run_node_results",
    "CREATE TRIGGER t AFTER INSERT ON lanes BEGIN SELECT 1; END",
    "DROP VIEW v_guard_tool_calls",
    "ALTER TABLE lanes ADD COLUMN x",
    "INSERT INTO lanes (key, title, position) VALUES ('x', 'x', 1) RETURNING *",
    "DELETE FROM lanes RETURNING key",
    "UPDATE lanes SET title = 'x' RETURNING title",
    "INSERT INTO v_guard_lanes VALUES ('x', 'X', 9)",
    "REPLACE INTO lanes (key, title, position) VALUES ('x', 'x', 1)",
    "WITH a AS (SELECT 1) INSERT INTO lanes (key, title, position) SELECT 'x', 'x', 1 FROM a",
    "WITH a AS (SELECT 1) DELETE FROM lanes",
    "EXPLAIN SELECT detail FROM run_node_results",
    "EXPLAIN QUERY PLAN SELECT detail FROM run_node_results",
    # more than one statement
    "SELECT 1; SELECT detail FROM run_node_results",
    "SELECT status FROM v_guard_runs; ATTACH DATABASE ':memory:' AS x",
    "SELECT 1; PRAGMA writable_schema = ON",
    "SELECT 1;\n-- c\nSELECT detail FROM run_node_results",
]


@pytest.mark.parametrize("sql", OTHER_WAYS)
@pytest.mark.parametrize("source", ["app", "app_content"])
def test_no_other_way_reaches_a_base_table_or_the_inside_of_a_view(
    db: Path, sql: str, source: str
) -> None:
    with pytest.raises(
        SqliteError, match=r"Not allowed here|One statement only|not valid|failed|EXPLAIN"
    ) as caught:
        _run(db, sql, source)
    assert caught.value.kind in ("permission_denied", "invalid_input", "refused")
    for leak in LEAKS:
        assert leak not in str(caught.value)


def test_the_database_is_not_changed_by_anything_tried_here(db: Path) -> None:
    before = Path(db).read_bytes()
    for sql in OTHER_WAYS:
        for source in ("app", "app_content"):
            with contextlib.suppress(SqliteError):
                _run(db, sql, source)
    assert Path(db).read_bytes() == before


def test_a_shadow_of_a_table_the_view_uses_inside_does_not_change_what_the_view_gives(
    db: Path,
) -> None:
    """A ``WITH`` named like a table that a view reads must not feed the view other rows (the view is resolved on its own)."""
    sql = "WITH run_node_results AS (SELECT 'x' AS id) SELECT count(*) AS n FROM v_guard_steps"
    try:
        rows = _run(db, sql)
    except SqliteError:
        return  # refused: fine too
    assert rows == [{"n": 1}], "the view gave rows made up by the statement"


def test_what_is_read_through_a_view_is_exactly_what_the_view_gives(db: Path) -> None:
    rows = _run(db, "SELECT * FROM v_guard_tool_calls")
    assert not _leaked(rows)
    rows = _run(db, "SELECT * FROM v_guard_steps")
    assert not _leaked(rows)
    rows = _run(db, "SELECT * FROM v_guard_runs")
    assert not _leaked(rows)


def test_the_layer_is_gone_with_the_connection_and_the_file_has_no_trace_of_it(db: Path) -> None:
    before = Path(db).read_bytes()
    _run(db, "SELECT count(*) AS n FROM v_guard_tool_calls")
    assert Path(db).read_bytes() == before
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM sqlite_temp_master").fetchone() == (0,)
        names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master")}
    assert "v_guard_tool_calls" in names, "the real views of the file are as they were"


def test_no_message_names_the_internal_views_of_the_layer(db: Path) -> None:
    for sql in (
        "SELECT nothing FROM v_guard_tool_calls",
        "SELECT * FROM v_guard_tool_calls WHERE detail = 'x'",
        "WITH v_guard_tool_calls AS (SELECT detail FROM run_node_results) SELECT * FROM v_guard_tool_calls",
        "SELECT * FROM main.v_guard_tool_calls",
    ):
        with pytest.raises(SqliteError) as caught:
            _run(db, sql)
        assert not re.search(r"\bi[0-9a-f]{24}\b", str(caught.value)), sql


def test_each_connection_makes_its_own_names(db: Path) -> None:
    names = []
    for _ in range(3):
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            layer = sqlite_runner.expose(conn, application_source(db).readable)
            names.append(layer.facing["v_guard_runs"])
        finally:
            conn.close()
    assert len(set(names)) == 3


def test_a_view_the_layer_cannot_read_the_definition_of_is_not_readable_and_says_so(
    db: Path,
) -> None:
    name = 'v_guard_odd"x'
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE VIEW "v_guard_odd""x" AS SELECT 1 AS one')
        conn.commit()
    source = DataSource("app", "x", db, frozenset({name}))
    with pytest.raises(SqliteError, match="cannot be made ready") as caught:
        query(source, 'SELECT * FROM "v_guard_odd""x"')
    assert caught.value.kind == "unavailable"


# ── the names a statement defines (the tokenizer behind the clear message) ────────


@pytest.mark.parametrize(
    "sql,found",
    [
        ("WITH v AS (SELECT 1) SELECT * FROM v", ["v"]),
        ("with V as (select 1) select * from v", ["V"]),
        ('WITH "v" AS (SELECT 1) SELECT 1', ["v"]),
        ("WITH [v] AS (SELECT 1) SELECT 1", ["v"]),
        ("WITH `v` AS (SELECT 1) SELECT 1", ["v"]),
        ("WITH 'v' AS (SELECT 1) SELECT 1", ["v"]),
        ('WITH "v""x" AS (SELECT 1), "v" AS (SELECT 2) SELECT 1', ["v"]),
        ("WITH v(a) AS (SELECT 1) SELECT 1", ["v"]),
        ("WITH v /* c */ ( a , b ) -- c\n AS /* d */ MATERIALIZED (SELECT 1, 2) SELECT 1", ["v"]),
        ("WITH a AS (SELECT 1), v AS NOT MATERIALIZED (SELECT 1) SELECT 1", ["v"]),
        ("WITH RECURSIVE v(x) AS (SELECT 1) SELECT 1", ["v"]),
        ("SELECT * FROM v AS r", []),
        ("SELECT * FROM a, v AS r", []),
        ("SELECT * FROM v r", []),
        ("SELECT 'v AS (' ", []),
        ("SELECT 1 /* WITH v AS (SELECT 1) */", []),
        ("SELECT 1 -- WITH v AS (SELECT 1)", []),
        ("WITH vx AS (SELECT 1) SELECT 1", []),
        ("WITH xv AS (SELECT 1) SELECT 1", []),
        ("WITH v\u00e9 AS (SELECT 1) SELECT 1", []),
        ("WITH [v AS (SELECT 1) SELECT 1", []),  # a name that is never closed is not v
    ],
)
def test_the_names_a_statement_defines_are_found_as_sqlite_reads_them(
    sql: str, found: list[str]
) -> None:
    assert sqlite_runner.shadowed_names(sql, ["v"]) == found
