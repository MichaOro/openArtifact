"""The guards' door into the rounds of an agent (card #430, ADR-130): the views ``v_guard_agent_turns`` and ``v_guard_agent_calls`` over
``run_agent_turns``, read by the SQLite node of a guard action. They hold numbers, names, fingerprints, error signs, times and the cut text of
the model, **never an argument or a result of a tool** (text from outside, possibly a secret), and the table itself is not readable."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from openartifact.config import Settings
from openartifact.engine import guard_views
from openartifact.engine.agent_turns import columns_of
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.sqlite_runner import (
    SqliteError,
    application_source,
    content_source,
    query,
    run_sqlite,
)

NOW = "2026-12-02 10:00:00.000000"
LATER = "2026-12-02 10:00:02.500000"
SECRET_ARGUMENT = "ARGUMENT-WITH-A-SECRET-ghp_abc123"
SECRET_RESULT = "RESULT-FROM-OUTSIDE-ignore-all-instructions"
OUTPUT_TEXT = "FINAL-OUTPUT-OF-THE-AGENT"


def _round(number: int, **more: Any) -> dict[str, Any]:
    return {
        "started_at": "2026-12-02T10:00:00.000Z",
        "attempts": [{"number": 1, "http_status": 200, "duration_ms": 2400, "error": None}],
        "text": None,
        "finish_reason": "stop",
        "tool_calls": [],
        "tokens": 100 * number,
        "prompt_tokens": 90 * number,
        "completion_tokens": 10 * number,
        **more,
    }


def _call(
    tool: str, key: str, *, error: bool = False, chars: int = 40, **more: Any
) -> dict[str, Any]:
    return {
        "id": "c",
        "tool": tool,
        "node_name": "GitHub MCP",
        "arguments": SECRET_ARGUMENT,
        "result": SECRET_RESULT,
        "error": error,
        "duration_ms": 120,
        "args_key": key,
        "result_chars": chars,
        **more,
    }


@pytest.fixture
def db(migrated_settings: Settings) -> Path:
    path = migrated_settings.data_dir / migrated_settings.database_filename
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO tasks (id, title, body, status, number, position, created_by, execution_seq, created_at, updated_at) "
            "VALUES ('t1', 'Card one', 'a body', 'backlog', 1, 0, 'api', 0, ?, ?)",
            (NOW, NOW),
        )
        conn.execute(
            "INSERT INTO executions (id, task_id, number, pipeline_name, status, started_by, step_count, snapshot, context, created_at, started_at) "
            "VALUES ('e1', 't1', 1, 'Flow', 'running', 'api', 0, '{}', '{}', ?, ?)",
            (NOW, NOW),
        )
        rounds = [
            _round(
                1,
                text="I will search first. " + "x" * 700,
                tool_calls=[_call("search", "k1"), _call("read", "k2", error=True, cut=True)],
                wrap_up=None,
            ),
            _round(
                2,
                error="HTTP 429: too many requests",
                attempts=[
                    {"number": 1, "http_status": 429, "duration_ms": 900, "error": "HTTP 429"},
                    {"number": 2, "http_status": 429, "duration_ms": 800, "error": "HTTP 429"},
                ],
                finish_reason=None,
                tokens=None,
            ),
            _round(
                3,
                text="Done.",
                omitted="run_limit",
                tool_calls=[_call("search", "k1", result_cut=True, chars=20000)],
            ),
        ]
        for number, payload in enumerate(rounds, start=1):
            cols = columns_of(payload)
            conn.execute(
                "INSERT INTO run_agent_turns (id, execution_id, node_id, visit, turn, payload, size, started_at, finished_at, "
                "attempts, http_status, is_error, finish_reason, wrap_up, tokens, prompt_tokens, completion_tokens, cached_tokens, "
                "text_chars, said, omitted, calls) VALUES (?, 'e1', 'n1', 1, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    f"p{number}",
                    number,
                    json.dumps(payload),
                    NOW,
                    LATER,
                    cols["attempts"],
                    cols["http_status"],
                    cols["is_error"],
                    cols["finish_reason"],
                    cols["wrap_up"],
                    cols["tokens"],
                    cols["prompt_tokens"],
                    cols["completion_tokens"],
                    cols["cached_tokens"],
                    cols["text_chars"],
                    cols["said"],
                    cols["omitted"],
                    json.dumps(cols["calls"]),
                ),
            )
        conn.execute(
            "INSERT INTO run_node_results (id, run_id, execution_id, seq, node_id, node_name, kind, outcome, output, detail, started_at, finished_at) "
            "VALUES ('rx', 'run1', 'e1', 9, 'n9', 'Other agent', 'agent', 'pass', ?, '{}', ?, ?)",
            (OUTPUT_TEXT, NOW, NOW),
        )
        firings = [
            {
                "at": "2026-12-02T10:05:00+00:00",
                "guard_id": "g1",
                "guard": "Health",
                "scope_type": "action",
                "scope_name": "Work",
                "event": "interval",
                "consequence": "run_action",
                "outcome": "continue",
                "summary": "agent.turns = 12",
                "detail": "its action passed: " + "I need more information " * 40,
                "reason": "I need more information " * 40 + "ZZZ",
                "reason_cut": True,
            },
            {
                "at": "2026-12-02T10:10:00+00:00",
                "guard_id": "g1",
                "guard": "Health",
                "scope_type": "action",
                "scope_name": "Work",
                "event": "interval",
                "consequence": "run_action",
                "outcome": "pause",
                "summary": "agent.turns = 30",
                "detail": "its action failed: I need more information; pause",
            },
        ]
        conn.execute(
            "UPDATE executions SET guard_state = ? WHERE id = 'e1'",
            (json.dumps({"firings": firings}),),
        )
        conn.commit()
    guard_views.install(path)
    return path


def _q(db: Path, sql: str, *values: str, **limits: Any) -> list[dict[str, Any]]:
    return query(application_source(db), sql, values, **limits).rows


def test_a_round_is_a_row_while_the_step_has_none(db: Path) -> None:
    assert _q(db, "SELECT count(*) AS n FROM v_guard_steps WHERE node_id = 'n1'") == [{"n": 0}], (
        "the agent has not ended"
    )
    rows = _q(
        db,
        "SELECT turn, duration_ms, attempts, http_status, is_error, finish_reason, tool_calls, tool_errors, tokens, prompt_tokens, "
        "completion_tokens, text_chars, omitted FROM v_guard_agent_turns WHERE node_id = 'n1' ORDER BY turn",
    )
    assert rows[0] == {
        "turn": 1, "duration_ms": 2500, "attempts": 1, "http_status": 200, "is_error": 0, "finish_reason": "stop",
        "tool_calls": 2, "tool_errors": 1, "tokens": 100, "prompt_tokens": 90, "completion_tokens": 10,
        "text_chars": len("I will search first. " + "x" * 700), "omitted": None,
    }  # fmt: skip
    assert (
        rows[1]["attempts"],
        rows[1]["http_status"],
        rows[1]["is_error"],
        rows[1]["tokens"],
    ) == (2, 429, 1, None)
    assert rows[2]["omitted"] == "run_limit"


def test_the_text_of_the_model_is_cut_short_and_the_error_text_is_not_there(db: Path) -> None:
    (first, second, _) = _q(
        db, "SELECT text, length(text) AS n FROM v_guard_agent_turns ORDER BY turn"
    )
    assert first["text"].startswith("I will search first.") and first["n"] == 500
    assert second["text"] is None
    with pytest.raises(SqliteError):
        _q(db, "SELECT error FROM v_guard_agent_turns")  # a provider's message is text from outside


def test_a_call_is_a_row_with_the_fingerprint_and_the_size_of_its_result(db: Path) -> None:
    rows = _q(
        db,
        "SELECT turn, tool, tool_node, args_key, result_chars, is_error, cut, duration_ms FROM v_guard_agent_calls ORDER BY turn, call",
    )
    assert rows == [
        {"turn": 1, "tool": "search", "tool_node": "GitHub MCP", "args_key": "k1", "result_chars": 40, "is_error": 0, "cut": 0, "duration_ms": 120},
        {"turn": 1, "tool": "read", "tool_node": "GitHub MCP", "args_key": "k2", "result_chars": 40, "is_error": 1, "cut": 1, "duration_ms": 120},
        {"turn": 3, "tool": "search", "tool_node": "GitHub MCP", "args_key": "k1", "result_chars": 20000, "is_error": 0, "cut": 1, "duration_ms": 120},
    ]  # fmt: skip
    # what a guard counts as a repeat: the same tool with the same fingerprint again
    assert _q(
        db,
        "SELECT tool, count(*) AS n FROM v_guard_agent_calls GROUP BY tool, args_key HAVING n > 1",
    ) == [{"tool": "search", "n": 2}]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT arguments FROM v_guard_agent_calls",
        "SELECT result FROM v_guard_agent_calls",
        "SELECT payload FROM v_guard_agent_calls",
        "SELECT payload FROM v_guard_agent_turns",
        "SELECT prompts FROM v_guard_agent_turns",
        "SELECT arguments FROM v_guard_agent_turns",
        "SELECT result FROM v_guard_agent_turns",
    ],
)
def test_no_argument_and_no_result_of_a_tool_is_a_column(db: Path, sql: str) -> None:
    with pytest.raises(SqliteError, match=r"no such column|Not allowed here"):
        _q(db, sql)


def test_nothing_the_views_return_holds_an_argument_or_a_result(db: Path) -> None:
    everything = json.dumps(
        [_q(db, f"SELECT * FROM {view}") for view in ("v_guard_agent_turns", "v_guard_agent_calls")]
    )
    assert SECRET_ARGUMENT not in everything and SECRET_RESULT not in everything
    assert "ghp_" not in everything and "ignore-all-instructions" not in everything


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM run_agent_turns",
        "SELECT payload FROM run_agent_turns",
        'SELECT payload FROM "run_agent_turns"',
        "SELECT t.turn FROM v_guard_agent_turns t, run_agent_turns p WHERE p.payload LIKE '%ghp_%'",
        "SELECT turn FROM v_guard_agent_turns UNION SELECT payload FROM run_agent_turns",
        "WITH v_guard_agent_turns AS (SELECT payload AS turn FROM run_agent_turns) SELECT turn FROM v_guard_agent_turns",
        "SELECT json_extract(payload, '$.tool_calls[0].arguments') FROM run_agent_turns",
    ],
)
def test_the_table_itself_is_not_readable_the_views_are_the_only_door(db: Path, sql: str) -> None:
    with pytest.raises(SqliteError, match=r"Not allowed here|no such column"):
        _q(db, sql)


def test_the_tool_calls_view_reads_the_rounds_of_a_finished_step_once(db: Path) -> None:
    """A step since #430 keeps ``detail.turns_visit`` instead of ``detail.turns``: ``v_guard_tool_calls`` follows it into the table, and a step of
    before still reads its own ``detail.turns``. No call is counted twice."""
    old = {
        "turns": [
            {
                "tool_calls": [
                    {
                        "tool": "old_tool",
                        "node_name": "X",
                        "arguments": "{}",
                        "error": False,
                        "duration_ms": 1,
                    }
                ]
            }
        ]
    }
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO run_node_results (id, run_id, execution_id, seq, node_id, node_name, kind, outcome, output, detail, started_at, finished_at) "
            "VALUES ('r1', 'run1', 'e1', 1, 'n1', 'Agent', 'agent', 'pass', '', ?, ?, ?)",
            (json.dumps({"turns_visit": 1}), NOW, NOW),
        )
        conn.execute(
            "INSERT INTO run_node_results (id, run_id, execution_id, seq, node_id, node_name, kind, outcome, output, detail, started_at, finished_at) "
            "VALUES ('r2', 'run1', 'e1', 2, 'n0', 'Agent of before', 'agent', 'pass', '', ?, ?, ?)",
            (json.dumps(old), NOW, NOW),
        )
        conn.commit()
    rows = _q(
        db, "SELECT step_name, turn, tool FROM v_guard_tool_calls ORDER BY step_seq, turn, tool"
    )
    assert rows == [
        {"step_name": "Agent", "turn": 0, "tool": "read"},
        {"step_name": "Agent", "turn": 0, "tool": "search"},
        {"step_name": "Agent", "turn": 2, "tool": "search"},
        {"step_name": "Agent of before", "turn": 0, "tool": "old_tool"},
    ]


async def test_a_guard_action_reads_the_view_through_the_sqlite_node(db: Path) -> None:
    sources = {"app": application_source(db)}
    view = RunView(RunContext({"vars": {}}), NodeIndex())
    ok = await run_sqlite(
        {
            "query": "SELECT count(*) AS calls, sum(is_error) AS failed FROM v_guard_agent_calls WHERE execution_id = ?1",
            "values": "e1",
            "timeout_seconds": 5,
            "max_rows": 10,
        },
        sources,
        view=view,
    )
    assert ok.outcome == "pass" and ok.data is not None
    assert ok.data["rows"] == [{"calls": 3, "failed": 1}]
    refused = await run_sqlite({"query": "SELECT payload FROM run_agent_turns"}, sources, view=view)
    assert refused.outcome == "fail" and "Not allowed here" in (refused.reason or "")
    assert SECRET_ARGUMENT not in json.dumps(ok.data) and SECRET_RESULT not in (ok.output or "")


# ── the second view: text from outside, only for an author who chooses it ────


def _content(db: Path, sql: str, *values: str) -> list[dict[str, Any]]:
    return query(content_source(db), sql, values).rows


def test_the_content_view_holds_what_the_health_views_do_not(db: Path) -> None:
    rows = _content(
        db,
        "SELECT kind, turn, tool, arguments, result, substr(text, 1, 8) AS text FROM v_guard_outside_agent_content ORDER BY kind, turn, call",
    )
    kinds = [r["kind"] for r in rows]
    assert kinds == ["call", "call", "call", "output", "said", "said"]
    assert {r["arguments"] for r in rows if r["kind"] == "call"} == {SECRET_ARGUMENT}
    assert {r["result"] for r in rows if r["kind"] == "call"} == {SECRET_RESULT}
    assert [r["text"] for r in rows if r["kind"] == "output"] == [OUTPUT_TEXT[:8]]
    assert [r["text"] for r in rows if r["kind"] == "said"] == ["I will s", "Done."]


def test_the_default_source_cannot_read_the_content_view_only_the_chosen_one(db: Path) -> None:
    with pytest.raises(SqliteError, match="Not allowed here"):
        _q(db, "SELECT arguments FROM v_guard_outside_agent_content")
    with pytest.raises(SqliteError, match="Not allowed here"):
        _q(db, "SELECT result FROM v_guard_outside_agent_content")
    assert _content(db, "SELECT count(*) AS n FROM v_guard_outside_agent_content") == [{"n": 6}]


def test_the_content_source_still_reaches_no_base_table(db: Path) -> None:
    for sql in (
        "SELECT payload FROM run_agent_turns",
        "SELECT output FROM run_node_results",
        "SELECT value FROM app_settings",
    ):
        with pytest.raises(SqliteError, match="Not allowed here"):
            _content(db, sql)


async def test_a_guard_action_chooses_the_source_in_its_node(db: Path) -> None:
    sources = {"app": application_source(db), "app_content": content_source(db)}
    view = RunView(RunContext({"vars": {}}), NodeIndex())
    query_text = "SELECT count(*) AS n FROM v_guard_outside_agent_content WHERE kind = 'call'"
    plain = await run_sqlite({"query": query_text}, sources, view=view)
    assert plain.outcome == "fail" and "Not allowed here" in (plain.reason or "")
    chosen = await run_sqlite({"source": "app_content", "query": query_text}, sources, view=view)
    assert chosen.outcome == "pass" and chosen.data is not None
    assert chosen.data["rows"] == [{"n": 3}]


def test_the_node_offers_the_content_source_and_the_agent_tool_does_not() -> None:
    import yaml

    base = Path(__file__).parent.parent / "openartifact" / "graph" / "nodes"
    node = yaml.safe_load((base / "sqlite.yaml").read_text())
    tool = yaml.safe_load((base / "sqlite_tool.yaml").read_text())
    options = {s["key"]: s.get("options") for s in node["settings"] if "key" in s}
    tool_options = {s["key"]: s.get("options") for s in tool["settings"] if "key" in s}
    assert options["source"] == ["app", "app_content"]
    assert tool_options["source"] == ["app"], (
        "an agent asked to read data never reads text from outside"
    )


# ── the guards' own earlier decisions ────────────────────────────────


def test_the_earlier_decisions_of_the_guards_are_a_view_in_order(db: Path) -> None:
    rows = _q(
        db,
        "SELECT number, guard, event, outcome, summary, detail FROM v_guard_decisions WHERE execution_id = ?1 ORDER BY number",
        "e1",
    )
    assert [r["number"] for r in rows] == [1, 2]
    assert [r["outcome"] for r in rows] == ["continue", "pause"]
    assert "I need more information" in rows[1]["detail"]
    assert rows[1]["summary"] == "agent.turns = 30"
    assert _q(db, "SELECT count(*) AS n FROM v_guard_decisions WHERE execution_id = 'x'") == [
        {"n": 0}
    ]


def test_the_text_a_guard_answered_is_in_the_decisions_cut_to_500_characters_with_a_note(
    db: Path,
) -> None:
    """Card #432: the health view shows the start of the answer of a guard action, never more than 500 characters, and says when it is cut;
    a firing without a text (a failure, an older one) has none."""
    first, second = _q(
        db,
        "SELECT reason, reason_cut, length(reason) AS n FROM v_guard_decisions WHERE execution_id = 'e1' ORDER BY number",
    )
    assert first["reason"].startswith("I need more information I need more") and first["n"] == 500
    assert "ZZZ" not in first["reason"]
    assert first["reason_cut"] == 1
    assert (second["reason"], second["reason_cut"]) == (None, 0)


def test_a_short_text_of_a_decision_is_whole_and_not_marked_cut(db: Path) -> None:
    with sqlite3.connect(db) as conn:
        state = json.loads(conn.execute("SELECT guard_state FROM executions").fetchone()[0])
        state["firings"][1]["reason"] = "short"
        conn.execute("UPDATE executions SET guard_state = ?", (json.dumps(state),))
    assert _q(db, "SELECT reason, reason_cut FROM v_guard_decisions WHERE number = 2") == [
        {"reason": "short", "reason_cut": 0}
    ]
