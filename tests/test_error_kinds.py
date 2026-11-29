"""The error kinds of a node result (ADR-112): the registry, the mapping of every failure site, the references, the step and the migration.

The owner's decision (card #188, 2026-11-28): no third output "result missing" on a node; a keyword at the failure (``error_kind``) that an If, a
Switch, a Set or a guard compares as text; a used-up budget is such a keyword, and what to do next is the user's business."""

from __future__ import annotations

import ast
import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any, get_args

import httpx
import pytest

from alembic import command
from openartifact.engine.code_runner import run_code
from openartifact.engine.context import (
    ContextError,
    NodeIndex,
    RunContext,
    RunView,
    parse,
    resolve,
)
from openartifact.engine.error_kinds import (
    ERROR_KINDS,
    KIND_NAMES,
    ErrorKind,
    is_kind,
    kind_for_application_status,
    kind_for_http_status,
)
from openartifact.engine.fields import run_set
from openartifact.engine.github_runner import GithubError, _refusal
from openartifact.engine.http_runner import Exchange, run_http
from openartifact.engine.postgres_runner import PostgresError, _kind_of_sqlstate, parse_connection
from openartifact.engine.results import NodeResult, failed
from openartifact.engine.sqlite_runner import DataSource, SqliteError, run_sqlite
from tests.helpers import alembic_config

ROOT = Path(__file__).resolve().parent.parent
LOCALES = ROOT / "openartifact" / "i18n" / "locales"


# ── the registry ─────────────────────────────────────────────────────────


def test_the_literal_type_and_the_registry_name_the_same_keywords() -> None:
    assert set(get_args(ErrorKind)) == set(ERROR_KINDS) == set(KIND_NAMES)
    assert len(KIND_NAMES) == len(set(KIND_NAMES)), "a keyword is listed once"


def test_every_keyword_has_a_description_and_a_label_in_every_language() -> None:
    for language in ("en", "de"):
        messages = json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8"))
        for kind, description in ERROR_KINDS.items():
            assert description.strip() and "\n" not in description, kind
            assert messages.get(f"error_kinds.{kind}", "").strip(), f"{language}: {kind}"
        assert not {k for k in messages if k.startswith("error_kinds.")} - {
            f"error_kinds.{kind}" for kind in ERROR_KINDS
        }, f"{language} names a keyword the registry has not"


def test_the_keywords_are_plain_lowercase_words() -> None:
    assert all(kind == kind.lower() and kind.replace("_", "").isalpha() for kind in ERROR_KINDS)
    assert is_kind("timeout") and not is_kind("Timeout") and not is_kind("") and not is_kind(None)


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (401, "permission_denied"),
        (403, "permission_denied"),
        (404, "not_found"),
        (410, "not_found"),
        (408, "unavailable"),
        (429, "unavailable"),
        (500, "unavailable"),
        (503, "unavailable"),
        (400, "refused"),
        (409, "refused"),
        (418, "refused"),
    ],
)
def test_an_http_status_maps_to_one_keyword(status: int, kind: str) -> None:
    assert kind_for_http_status(status) == kind


def test_a_request_of_the_application_that_was_refused_for_its_values_is_invalid_input() -> None:
    assert kind_for_application_status(422) == kind_for_application_status(400) == "invalid_input"
    assert kind_for_application_status(404) == "not_found"
    assert kind_for_application_status(409) == "refused"


# ── the result ───────────────────────────────────────────────────────────


def test_a_failure_that_names_no_keyword_is_unknown_and_a_success_has_none() -> None:
    assert NodeResult("fail", reason="x").error_kind == "unknown"
    assert NodeResult("pass").error_kind == ""
    assert NodeResult("pass", error_kind="timeout").error_kind == "", "a success never names one"
    assert failed("slow", kind="timeout").error_kind == "timeout"


def test_no_failure_is_made_without_naming_its_keyword() -> None:
    """The mapping is complete when no site makes a failed result without a keyword: ``failed(...)`` takes it as a required keyword (mypy checks
    that too), and a direct ``NodeResult("fail", ...)`` or one whose outcome is chosen at run time names ``error_kind``. A failure site that is new and
    unmapped fails here, not later in a condition that reads an empty keyword."""
    offenders: list[str] = []
    for path in sorted((ROOT / "openartifact").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
            name = getattr(call.func, "id", None) or getattr(call.func, "attr", None)
            keywords = {k.arg for k in call.keywords}
            if name == "failed" and path.name != "results.py" and "kind" not in keywords:
                offenders.append(f"{path.relative_to(ROOT)}:{call.lineno} failed() without kind=")
            if name == "NodeResult" and call.args and "error_kind" not in keywords:
                first = call.args[0]
                dynamic = not isinstance(first, ast.Constant)  # an outcome chosen at run time
                failing = isinstance(first, ast.Constant) and first.value == "fail"
                holds_fail = any(
                    isinstance(c, ast.Constant) and c.value == "fail" for c in ast.walk(first)
                )
                if failing or (dynamic and holds_fail):
                    offenders.append(f"{path.relative_to(ROOT)}:{call.lineno} NodeResult fail")
    assert not offenders, "name the keyword of the failure: " + "; ".join(offenders)


# ── the mapping per kind of node ───────────────────────────────────────


async def test_the_code_node_names_a_script_that_failed_a_timeout_and_a_value_that_cannot_be_used() -> (
    None
):
    assert (await run_code("sh", "exit 3", 10, 65536)).error_kind == "script_failed"
    protocol = '\'{"ok": false, "reason": "nope"}\''
    assert (await run_code("sh", f"echo {protocol}", 10, 65536)).error_kind == "script_failed"
    assert (await run_code("sh", "sleep 5", 1, 65536)).error_kind == "timeout"
    assert (await run_code("sh", "   ", 10, 65536)).error_kind == "invalid_input"
    assert (await run_code("sh", "true", 10, 65536)).error_kind == ""


async def test_the_http_node_names_what_went_wrong_with_the_request() -> None:
    empty = await run_http({"url": ""}, response_limit_bytes=1000, allow_private_networks=False)
    assert empty.error_kind == "invalid_input"
    private = await run_http(
        {"url": "http://127.0.0.1:9/"}, response_limit_bytes=1000, allow_private_networks=False
    )
    assert private.error_kind == "refused", "an address the node may not reach"
    closed = await run_http(
        {"url": "http://127.0.0.1:9/", "timeout_seconds": 5},
        response_limit_bytes=1000,
        allow_private_networks=True,
    )
    assert closed.error_kind == "unavailable", "nothing listens there"


async def test_the_http_node_maps_the_status_it_does_not_accept() -> None:
    from tests.test_http_runner import _Handler  # the small local server of the HTTP node tests

    class Stub(_Handler):
        def _answer(self) -> None:
            status = int(self.path.strip("/") or 200)
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = _answer  # noqa: N815

        def log_message(self, *args: Any) -> None:
            pass

    from http.server import ThreadingHTTPServer
    from threading import Thread

    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        for status, kind in [(404, "not_found"), (401, "permission_denied"), (503, "unavailable")]:
            result = await run_http(
                {"url": f"http://127.0.0.1:{port}/{status}"},
                response_limit_bytes=1000,
                allow_private_networks=True,
            )
            assert (result.outcome, result.error_kind) == ("fail", kind), status
        ok = await run_http(
            {"url": f"http://127.0.0.1:{port}/204"},
            response_limit_bytes=1000,
            allow_private_networks=True,
        )
        assert (ok.outcome, ok.error_kind) == ("pass", "")
    finally:
        server.shutdown()
        server.server_close()


def test_the_edit_fields_node_names_a_setting_it_cannot_use() -> None:
    assert run_set({"fields": ""}, RunView()).error_kind == "invalid_input"
    assert run_set({"fields": "a = ${var.missing}"}, RunView()).error_kind == "invalid_input"
    assert run_set({"fields": "a = 1"}, RunView()).error_kind == ""


async def test_the_sqlite_node_names_a_source_that_is_not_there_and_a_statement_that_cannot_run(
    tmp_path: Path,
) -> None:
    assert (await run_sqlite({"source": "nope", "query": "select 1"}, {})).error_kind == "not_found"
    database = tmp_path / "x.db"
    sqlite3.connect(database).close()
    source = DataSource("db", "db", database, frozenset({"t"}))
    empty = await run_sqlite({"source": "db", "query": ""}, {"db": source})
    assert empty.error_kind == "invalid_input"
    two = await run_sqlite({"source": "db", "query": "select 1; select 2"}, {"db": source})
    assert two.error_kind == "invalid_input"
    assert SqliteError("x").kind == "refused", "an unnamed refusal is a refusal"


@pytest.mark.parametrize(
    ("code", "kind"),
    [
        ("28P01", "permission_denied"),
        ("42501", "permission_denied"),
        ("25006", "permission_denied"),
        ("42P01", "not_found"),
        ("3D000", "not_found"),
        ("08006", "unavailable"),
        ("57P01", "unavailable"),
        ("23505", "refused"),
        ("42601", "refused"),
        ("", "refused"),
    ],
)
def test_a_postgres_error_maps_by_its_sqlstate(code: str, kind: str) -> None:
    assert _kind_of_sqlstate(code) == kind


def test_a_connection_url_that_cannot_be_used_is_invalid_input() -> None:
    with pytest.raises(PostgresError) as raised:
        parse_connection("not a url")
    assert raised.value.kind == "invalid_input"


@pytest.mark.parametrize(
    ("status", "headers", "kind"),
    [
        (401, {}, "permission_denied"),
        (403, {}, "permission_denied"),
        (403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1"}, "unavailable"),
        (404, {}, "not_found"),
        (302, {}, "refused"),
        (422, {}, "refused"),
        (502, {}, "unavailable"),
    ],
)
def test_the_github_node_maps_a_refusal_by_its_status(
    status: int, headers: dict[str, str], kind: str
) -> None:
    got = Exchange(status, httpx.Headers(headers), "{}", False)
    error = _refusal(got, {"operation": "Get issue", "repository": "a/b"}, RunView())
    assert isinstance(error, GithubError) and error.kind == kind


def test_a_github_setting_that_cannot_be_used_is_invalid_input() -> None:
    assert GithubError("The repository is not set").kind == "invalid_input"


# ── the references ───────────────────────────────────────────────────────


def _failed_entry(kind: str) -> dict[str, Any]:
    return {
        "name": "Ask",
        "kind": "agent",
        "success": False,
        "outcome": "fail",
        "port": "fail",
        "exit_code": None,
        "output": "",
        "reason": "x",
        "data": None,
        "attempts": 1,
        "duration_ms": 1,
        "error_kind": kind,
        "at": "2026-11-28T10:00:00Z",
    }


_INDEX = NodeIndex.of_graphs(
    [{"name": "A", "nodes": [{"id": "n1", "name": "Ask", "kind": "agent"}]}]
)


@pytest.mark.parametrize(
    "spelling", ["node.Ask.error_kind", "(Ask).error_kind"], ids=["by name", "in parentheses"]
)
def test_every_spelling_of_a_reference_reads_the_error_kind(spelling: str) -> None:
    context = RunContext({"nodes": {"Ask": _failed_entry("result_missing")}})
    assert resolve(parse(spelling), context, _INDEX) == "result_missing"


def test_a_context_stored_before_the_error_kind_reads_the_empty_text() -> None:
    entry = _failed_entry("x")
    del entry["error_kind"]
    context = RunContext({"nodes": {"Ask": entry}})
    assert resolve(parse("node.Ask.error_kind"), context, _INDEX) == ""
    with pytest.raises(ContextError):  # a field that is not one still fails
        resolve(parse("node.Ask.nothing"), context, _INDEX)


def test_the_recorded_entry_carries_the_keyword_and_a_success_carries_none() -> None:
    context = RunContext()
    node = {"id": "n1", "name": "Ask", "kind": "agent"}
    context.record(node, failed("slow", kind="timeout"), "fail")
    assert context.nodes["Ask"]["error_kind"] == "timeout"
    context.record(node, NodeResult("pass"), "pass")
    assert context.nodes["Ask"]["error_kind"] == ""


# ── the migration ──────────────────────────────────────────────────────


def test_migration_0080_adds_the_column_with_the_views_installed_and_goes_down(
    at_revision: Callable[[str], Path],
) -> None:
    path = at_revision("0079")
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "INSERT INTO run_node_results (id, run_id, seq, node_id, kind, outcome, started_at, finished_at) "
            "VALUES ('s1', 'r1', 1, 'n1', 'code', 'fail', '2026-01-01', '2026-01-01')"
        )
        conn.execute("CREATE VIEW v_guard_steps AS SELECT id, outcome FROM run_node_results")
    command.upgrade(alembic_config(), "0080")
    with sqlite3.connect(path) as conn:
        columns = {r[1]: r for r in conn.execute("PRAGMA table_info(run_node_results)")}
        assert "error_kind" in columns and columns["error_kind"][3] == 1, "NOT NULL"
        assert conn.execute("SELECT error_kind FROM run_node_results").fetchall() == [("",)], (
            "a step recorded before: no keyword"
        )
        conn.execute("UPDATE run_node_results SET error_kind = 'timeout'")
    command.downgrade(alembic_config(), "0079")
    with sqlite3.connect(path) as conn:
        assert "error_kind" not in {
            r[1] for r in conn.execute("PRAGMA table_info(run_node_results)")
        }
        assert conn.execute("SELECT id FROM run_node_results").fetchall() == [("s1",)]
    command.upgrade(alembic_config(), "0080")


def test_the_guard_view_of_the_steps_carries_the_keyword() -> None:
    from openartifact.engine.guard_views import VIEWS

    assert "error_kind" in VIEWS["v_guard_steps"]
