"""The recipe ``docs/handbook/recipes-postgres.md``: the page is the configuration. The tests that need a database use a real PostgreSQL server
(``OA_TEST_POSTGRES_URL``, or a throwaway docker container; skipped, saying so, when there is neither: ``tests/postgres_support.py``); the front matter
is checked without one. The test builds the definition and the pipeline from the blocks of the page, runs it against the table of the page and
compares the steps, the comment and the table afterwards with the page."""

from __future__ import annotations

import json
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.config import Settings
from tests.handbook_flow_example import Flow, check_flows, step_named
from tests.handbook_recipe_support import (
    Spec,
    Stage,
    build_definition,
    build_recipe_pipeline,
    check_front,
    page,
    secure_client,
    start_and_wait,
    step_data,
    step_output,
)
from tests.helpers import build_pipeline, graph_url, link
from tests.postgres_support import PgDb

STEM = "recipes-postgres"
PATH, TEXT, EXAMPLES = page(STEM)
SPEC: Spec = {
    "Open": ("postgres", {}),
    "Sort": ("script", {}),
    "Close": ("postgres", {}),
    "Note": ("artifact", {"resource": "Comment"}),
}


@pytest.fixture
def api(migrated_settings: Settings, pg: PgDb) -> Generator[TestClient, None, None]:
    """An instance with a token, the operator's allowance for private networks, the secret ``TICKETS_DB`` and the table of the page."""
    for statement in EXAMPLES["tickets"].code.split(";"):
        if statement.strip():
            pg.sql(statement)
    with secure_client(migrated_settings, http_allow_private_networks=True) as client:
        assert client.put("/api/secrets/TICKETS_DB", json={"value": pg.url}).status_code in (
            200,
            201,
        )
        yield client


def _build(client: TestClient) -> tuple[Flow, dict[str, Any]]:
    flow = build_definition(
        client, EXAMPLES["triage"], SPEC, scripts={"Sort": EXAMPLES["sort"].code}, name="Triage"
    )
    pipeline = build_recipe_pipeline(
        client, EXAMPLES["triage-pipeline"], [Stage("Tickets", flow)], {}
    )
    return flow, pipeline


def test_the_front_matter_follows_the_contract() -> None:
    check_front(STEM, 2350, "0.1.0")


def _comments(client: TestClient, made: Any) -> list[str]:
    return [c["body"] for c in client.get(f"/api/tasks/{made.task['id']}/comments").json()]


def _patch(client: TestClient, flow: Flow, node: str, **config: Any) -> None:
    patched = client.patch(
        f"{graph_url(flow.action)}/nodes/{flow.nodes[node]['id']}", json={"config": config}
    )
    assert patched.status_code == 200, patched.text


def test_the_pipeline_of_the_page_reads_processes_and_writes_back(
    api: TestClient, tmp_path: Path, pg: PgDb
) -> None:
    _, pipeline = _build(api)
    made = start_and_wait(api, tmp_path, pipeline, title="Tickets")
    example = EXAMPLES["triage"]
    for name in ("Open", "Sort", "Close"):
        step_output(made, example, name, PATH.name)
    step_data(made, example, "Sort", PATH.name)
    assert check_flows(api, [Flow(example, pipeline, {})], made) >= 1
    rows = pg.sql("SELECT id, status FROM tickets ORDER BY id")
    assert "\n".join(str(row) for row in rows) == EXAMPLES["table-after"].code
    data = step_named(made.run, "Open")["data"]
    assert (data["columns"], data["row_count"], data["truncated"]) == (
        ["id", "title", "priority"],
        3,
        False,
    )
    again = start_and_wait(api, tmp_path, pipeline, title="Tickets again")
    assert step_named(again.run, "Open")["output"] == "[]"
    assert _comments(api, again) == ["Triaged 0 tickets. 0 open tickets, 0 high priority: "]
    assert "`Triaged 0 tickets. 0 open tickets, 0 high priority: `" in TEXT


FAILURES: dict[str, tuple[str, dict[str, Any], str, str]] = {
    "no secret": (
        "Open",
        {"secret": ""},
        "No secret with the connection URL is set",
        "credentials_missing",
    ),
    "unknown secret": (
        "Open",
        {"secret": "NOT_STORED"},
        "Secret NOT_STORED does not exist",
        "credentials_missing",
    ),
    "private": (
        "Open",
        {"allow_private": False},
        "The address is not allowed (private network address)",
        "refused",
    ),
    "no query": ("Open", {"query": ""}, "The query is empty", "invalid_input"),
    "unused value": (
        "Open",
        {"query": "SELECT id FROM tickets"},
        "Value 1 is not used by the query (no $1 in it)",
        "invalid_input",
    ),
    "column": (
        "Open",
        {"query": "SELECT idd FROM tickets WHERE status = $1"},
        '42703: column "idd" does not exist',
        "not_found",
    ),
    "table": (
        "Open",
        {"query": "SELECT id FROM ticket WHERE status = $1"},
        '42P01: relation "ticket" does not exist',
        "not_found",
    ),
    "read only": (
        "Close",
        {"allow_write": False},
        "25006: cannot execute UPDATE in a read-only transaction "
        "(the node is read-only: turn on 'Allow changes' to write)",
        "permission_denied",
    ),
    "value": (
        "Close",
        {"values": "abc"},
        '22P02: malformed array literal: "abc"',
        "refused",
    ),
}


@pytest.mark.parametrize("name", list(FAILURES))
def test_the_failures_the_page_quotes_are_the_messages_of_the_application(
    name: str, api: TestClient, tmp_path: Path, pg: PgDb
) -> None:
    node, config, reason, kind = FAILURES[name]
    flow, pipeline = _build(api)
    _patch(api, flow, node, **config)
    made = start_and_wait(api, tmp_path, pipeline, title="Tickets", status="failed")
    assert made.run["note"] == f'"Triage" failed: {reason}'
    assert [s["error_kind"] for s in made.run["node_results"] if s["outcome"] == "fail"] == [kind]
    assert f"`{reason}`" in TEXT and f"`{kind}`" in TEXT
    assert pg.sql("SELECT count(*) FROM tickets WHERE status = 'triaged'") == [(0,)]


def test_a_refused_login_names_neither_the_user_nor_the_password(
    api: TestClient, tmp_path: Path, pg: PgDb
) -> None:
    pg.sql(f"CREATE ROLE {pg.role} LOGIN PASSWORD 'right-password'")
    assert api.put(
        "/api/secrets/TICKETS_DB", json={"value": pg.url_as(pg.role, "wrong-password")}
    ).status_code in (200, 201)
    _, pipeline = _build(api)
    made = start_and_wait(api, tmp_path, pipeline, title="Tickets", status="failed")
    reason = "Could not connect to the database: the user or the password was refused"
    assert made.run["note"] == f'"Triage" failed: {reason}'
    kind = [s["error_kind"] for s in made.run["node_results"] if s["outcome"] == "fail"]
    assert kind == ["unavailable"]
    assert f"`{reason}`" in TEXT
    assert pg.role not in json.dumps(made.run) and "wrong-password" not in json.dumps(made.run)


def test_a_result_that_is_cut_does_not_fail_and_is_marked(
    api: TestClient, tmp_path: Path, pg: PgDb
) -> None:
    flow, pipeline = _build(api)
    _patch(api, flow, "Open", max_rows=2)
    made = start_and_wait(api, tmp_path, pipeline, title="Tickets")
    assert step_named(made.run, "Open")["data"]["truncated"] is True
    comment = "Triaged 2 tickets. 2 open tickets, 1 high priority: 1"
    assert _comments(api, made) == [comment]
    assert f"`{comment}`" in TEXT
    assert pg.sql("SELECT id FROM tickets WHERE status = 'open'") == [(4,)]


def test_the_database_can_count_instead_of_the_code_node(
    api: TestClient, tmp_path: Path, pg: PgDb
) -> None:
    own = EXAMPLES["count"]
    spec: Spec = {"Count": ("postgres", {}), "Note": ("artifact", {"resource": "Comment"})}
    flow = build_definition(api, own, spec, name="Count")
    pipeline = build_pipeline(api, stages=1, stage_name="Tickets")
    link(api, pipeline, pipeline["stages"][0][1], flow.action)
    made = start_and_wait(api, tmp_path, pipeline, title="Tickets")
    assert check_flows(api, [Flow(own, pipeline, {})], made) == 1
    assert pg.sql("SELECT count(*) FROM tickets WHERE status = 'open'") == [(3,)], "nothing changed"


def test_a_value_with_a_quote_is_only_a_text(api: TestClient, tmp_path: Path, pg: PgDb) -> None:
    flow, pipeline = _build(api)
    _patch(api, flow, "Open", values="x' OR '1'='1")
    made = start_and_wait(api, tmp_path, pipeline, title="Tickets")
    assert step_named(made.run, "Open")["output"] == "[]"
    assert pg.sql("SELECT count(*) FROM tickets") == [(4,)]
    assert "`x' OR '1'='1`" in TEXT
