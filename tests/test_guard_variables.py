"""The one list of the values a guard action gets as ``${var.guard_*}`` (ADR-177 §5.5, ``guards/variables.py``): the engine names the facts by
it, so the list and what ``_GuardHooks.run_body`` gives can never differ; the guard schema answer carries it for the editor."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Generator, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine.context import RunContext, RunView
from openartifact.engine.limits import RunLimits
from openartifact.engine.runner import _GuardHooks
from openartifact.engine.telemetry import RunTelemetry
from openartifact.guards import variables
from openartifact.guards.monitor import Monitor
from openartifact.rules.catalog import GUARD

LANE_ID = "3f0c2a8e-1b7d-4c5e-9a6f-0d2e4b6c8a10"
#: The list as the editor's tests read it (tests/js: the explorer and the suggestions of a guard action).
FIXTURE = Path(__file__).parent / "fixtures" / "guard-variables.json"


class _Hooks:
    async def persist(self, state: str) -> None:
        return None


class _Engine:
    """Stands for the engine: what the guard action would be walked with is kept, nothing is walked."""

    def __init__(self) -> None:
        self.view: RunView | None = None

    async def _run_definition(
        self, definition_id: str, definition: Mapping[str, Any], walk: Any, view: RunView
    ) -> tuple[bool, str]:
        self.view = view
        return True, "seen"


def _full_facts() -> dict[str, Any]:
    """Every fact a firing can have, from the code that makes them: the scope's (with a cost), a run variable, every agent fact (an agent did a
    turn and called a tool) and a lane of the board."""
    at = datetime(2026, 12, 12, 12, tzinfo=UTC)
    telemetry = RunTelemetry()
    telemetry.record("turn", {"state": "finished", "tokens": 12}, at - timedelta(seconds=30))
    telemetry.record(
        "tool_call",
        {"state": "finished", "ok": False, "tool": "http", "args_key": "k"},
        at - timedelta(seconds=10),
    )
    monitor = Monitor(
        [],
        cast(Any, _Hooks()),
        variables=lambda: {"count": 3},
        agent=lambda: telemetry.facts(at),
    )
    asyncio.run(monitor.enter("stage", "S", "Stage"))
    monitor.add_cost(0.5)
    (scope,) = monitor.active()
    facts = monitor.facts(scope, None, at)
    facts[f"lane.{LANE_ID}"] = (
        2  # what the board adds when the condition names a lane (runner.py `board`)
    )
    return facts


def _given(facts: Mapping[str, Any]) -> dict[str, Any]:
    """The variables ``run_body`` puts into the copy of the run's context for these facts."""
    engine = _Engine()
    walk = SimpleNamespace(
        snapshot={"guard_definitions": {"body": {"nodes": [], "edges": []}}},
        context=RunContext({"vars": {"count": 3}}),
        execution_id="exec-1",
        task_id="task-1",
        dry_run=False,
        limits=RunLimits(),  # the sizes of the run, in effect while the guard's action runs (ADR-178)
    )
    hooks = _GuardHooks(cast(Any, engine), cast(Any, walk))
    assert asyncio.run(hooks.run_body({"name": "Judge", "definition_id": "body"}, facts)) == (
        True,
        "seen",
    )
    assert engine.view is not None
    assert walk.context.vars == {"count": 3}  # the copy got them, the run's own context did not
    return {k: v for k, v in engine.view.context.vars.items() if k != "count"}


def test_every_name_run_body_makes_from_a_full_set_of_facts_is_in_the_list() -> None:
    facts = _full_facts()
    assert {"cost", "agent.turns", "agent.since_tool_call", f"lane.{LANE_ID}", "var.count"} <= set(
        facts
    )  # the facts are full: the ones that exist only sometimes are there
    given = _given(facts)
    lane = "guard_lane_" + LANE_ID.replace("-", "_")
    assert given[lane] == 2
    assert given["guard_name"] == "Judge" and given["guard_execution"] == "exec-1"
    assert given["guard_task"] == "task-1" and given["guard_cost"] == 0.5
    assert "guard_var_count" not in given  # a run variable is not given again
    families = [v.name for v in variables.VARIABLES if v.family]
    unlisted = [n for n in given if n not in variables.NAMES and not n.startswith(tuple(families))]
    assert unlisted == []
    # and the list promises nothing the engine does not give: each fixed name is made from these facts
    assert sorted(variables.NAMES - set(given)) == []


def test_the_list_names_a_value_for_every_fact_the_guard_schema_has() -> None:
    for spec in GUARD.fields:
        name = variables.variable_of(spec.key)
        if spec.key == "var.":
            assert name is None  # a result field is a run variable already
            continue
        assert name is not None and variables.is_guard_variable(name), spec.key
    by_name = {v.name: v for v in variables.VARIABLES}
    assert (
        by_name["guard_firing"].field == "guard.runs"
    )  # the times this guard fired; guard_runs is the rounds of the scope
    assert by_name["guard_runs"].label == "Rounds of the scope"
    assert (by_name["guard_elapsed"].type, by_name["guard_elapsed"].unit) == ("number", "seconds")
    assert by_name["guard_last_status"].type == "text"
    assert by_name["guard_cost"].when == "cost"
    assert by_name["guard_agent_turns"].when == "agent"
    assert by_name["guard_agent_since_tool_call"].when == "agent_tool_call"
    assert (by_name["guard_lane_"].when, by_name["guard_lane_"].family) == ("lane", "lanes")
    assert [v.when for v in variables.VARIABLES[:10]] == [
        "always"
    ] * 10  # the ones always there first


def test_a_guard_variable_is_a_fixed_name_or_a_name_of_the_agent_or_lane_family() -> None:
    assert variables.is_guard_variable("guard_runs")
    assert variables.is_guard_variable("guard_lane_backlog")
    assert variables.is_guard_variable("guard_agent_something_new")
    assert not variables.is_guard_variable("guard_nonsense")
    assert not variables.is_guard_variable("runs")


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings)) as made:
        yield made


def test_the_guard_schema_answer_carries_the_list_and_the_others_have_none(
    client: TestClient,
) -> None:
    guard = client.get("/api/rules/schemas/guard")
    assert guard.status_code == 200, guard.text
    assert guard.json()["variables"] == variables.to_data()
    assert guard.json()["variables"][0] == {
        "name": "guard_name",
        "type": "text",
        "label": "Name of the guard",
        "when": "always",
        "field": None,
        "unit": None,
        "family": None,
    }
    listed = {s["purpose"]: s["variables"] for s in client.get("/api/rules/schemas").json()}
    assert listed["guard"] == variables.to_data()
    assert listed["retention"] == []


def test_the_fixture_of_the_editor_tests_is_the_live_list(client: TestClient) -> None:
    live = client.get("/api/rules/schemas/guard").json()["variables"]
    if os.environ.get("UPDATE_FIXTURES"):
        FIXTURE.write_text(json.dumps(live, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == live, (
        "run with UPDATE_FIXTURES=1 to write it again"
    )
