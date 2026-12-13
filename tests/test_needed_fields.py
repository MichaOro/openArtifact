"""The card fields a pipeline needs (ADR-116, addendum 3): what is needed is read from the frozen nodes (the agent's settings with the node's
overrides), a required one stops every start while the card has no value for it, and the execution keeps the values it started with."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.resolve import freeze
from openartifact.agents.schemas import AgentConfig
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import needed_fields
from tests.agent_support import HEADERS, SECURE, make_agent
from tests.helpers import make_task
from tests.test_agent_node import _flow
from tests.test_mcp import _call as mcp_call

FIELDS = [
    {"name": "repository", "label": "Repository", "kind": "text", "max_length": 200},
    {"name": "branch", "label": "Branch", "kind": "text", "max_length": 100},
    {"name": "slug", "label": "Slug", "kind": "text", "max_length": 100},
]
EXTERNAL: dict[str, Any] = {
    "runtime": "claude_code",
    "ext_provider": "anthropic",
    "ext_secret": "ANTHROPIC_KEY",
    "model": "sonnet",
    "push": False,
    "git_secret": "GITHUB_TOKEN",
}


def _frozen_node(agent_settings: dict[str, Any], node_config: dict[str, Any] | None = None) -> Any:
    config = AgentConfig(
        **{"user_prompt": "Go", "inputs": [], **EXTERNAL, **agent_settings}
    ).model_dump()
    agent = {"id": "a1", "name": "Coder", "active": True, "version": 1, "config": config}
    node_config = {"agent_id": "a1", **(node_config or {})}
    return {
        "id": "n1",
        "name": "Review",
        "kind": "agent",
        "config": node_config,
        "agent": freeze(agent, node_config, {}),
    }


def _snapshot(*nodes: dict[str, Any]) -> dict[str, Any]:
    return {"definitions": {"d1": {"nodes": list(nodes)}}}


def _needed(snapshot: dict[str, Any]) -> dict[str, bool]:
    return {n.name: n.required for n in needed_fields.needed_fields(snapshot)}


# ── what is needed ───────────────────────────────────────────────────


def test_the_repository_reference_is_required_and_the_base_reference_is_optional() -> None:
    node = _frozen_node({"repo": "${card.repository}", "base": "${card.branch}"})
    assert _needed(_snapshot(node)) == {"repository": True, "branch": False}


def test_the_branch_reference_is_optional_and_the_override_of_the_node_decides() -> None:
    node = _frozen_node({"repo": "${card.repository}", "branch": "${card.slug}"})
    assert _needed(_snapshot(node)) == {"repository": True, "slug": False}
    assert needed_fields.needed_fields(_snapshot(node))[1].used_by == ["Review: branch"]
    overridden = _frozen_node(
        {"repo": "https://github.com/a/b", "branch": "export-csv"},
        {"overrides": {"branch": "${card.slug}"}, "branch": "${card.slug}"},
    )
    assert _needed(_snapshot(overridden)) == {"slug": False}
    fixed = _frozen_node({"repo": "https://github.com/a/b", "branch": "export-csv"})
    assert _needed(_snapshot(fixed)) == {}


def test_the_target_reference_is_optional_an_empty_field_means_no_target() -> None:
    """ADR-183, 6.2: a reference that resolves to an empty text counts as not set for the target."""
    node = _frozen_node({"repo": "${card.repository}", "target": "${card.target}"})
    assert _needed(_snapshot(node)) == {"repository": True, "target": False}
    assert needed_fields.needed_fields(_snapshot(node))[1].used_by == ["Review: target"]
    fixed = _frozen_node({"repo": "https://github.com/a/b", "target": "integration"})
    assert needed_fields.needed_fields(_snapshot(fixed)) == []
    card = {"repository": "https://github.com/a/b", "target": "  "}
    needed = needed_fields.needed_fields(_snapshot(node))
    assert needed_fields.check(needed, card) == []  # the start is not refused by an empty target


def test_the_target_and_the_branch_fields_are_required_where_the_step_brings_the_target_in() -> (
    None
):
    """ADR-183, 6.2: a merge needs both ends, so an empty or missing field stops the start, where it would otherwise mean no target or a branch of the run's own."""
    node = _frozen_node(
        {
            "repo": "${card.repository}",
            "branch": "${card.slug}",
            "target": "${card.branch}",
            "bring_in": True,
            "push": True,  # a merge is pushed
        }
    )
    assert _needed(_snapshot(node)) == {"repository": True, "slug": True, "branch": True}
    needed = needed_fields.needed_fields(_snapshot(node))
    card = {"repository": "https://github.com/a/b", "slug": "work", "branch": "integration"}
    assert needed_fields.check(needed, card) == []
    ((name, message),) = needed_fields.check(needed, {**card, "branch": ""})
    assert name == "branch" and "The card has no value for branch" in message
    ((name, message),) = needed_fields.check(needed, {**card, "slug": ""})
    assert name == "slug" and "The card has no value for slug" in message
    off = _frozen_node(
        {
            "repo": "${card.repository}",
            "branch": "${card.slug}",
            "target": "${card.branch}",
            "bring_in": False,
        }
    )
    assert _needed(_snapshot(off)) == {"repository": True, "slug": False, "branch": False}


def test_an_empty_branch_field_does_not_stop_a_start_and_a_missing_one_does() -> None:
    needed = needed_fields.needed_fields(
        _snapshot(_frozen_node({"repo": "https://github.com/a/b", "branch": "${card.slug}"}))
    )
    assert needed_fields.check(needed, {"slug": ""}) == []  # no value: the run makes its own name
    ((name, message),) = needed_fields.check(needed, {"title": "T"})
    assert name == "slug" and 'The artifact has no field "slug"' in message


def test_the_branch_field_is_required_where_a_missing_branch_fails_the_step() -> None:
    """A branch that must exist has to be named: an empty field stops the start (ADR-183, 6.2); with the default (create) it does not."""
    fail = _frozen_node(
        {"repo": "${card.repository}", "branch": "${card.slug}", "branch_missing": "fail"}
    )
    assert _needed(_snapshot(fail)) == {"repository": True, "slug": True}
    needed = needed_fields.needed_fields(_snapshot(fail))
    ((name, message),) = needed_fields.check(needed, {"repository": "https://x/y", "slug": ""})
    assert name == "slug" and message == "The card has no value for slug (Review: branch)"
    assert needed_fields.check(needed, {"repository": "https://x/y", "slug": "export-csv"}) == []
    create = _frozen_node(
        {"repo": "${card.repository}", "branch": "${card.slug}", "branch_missing": "create"}
    )
    assert _needed(_snapshot(create)) == {"repository": True, "slug": False}
    overridden = _frozen_node(
        {"repo": "${card.repository}", "branch": "${card.slug}"},
        {"overrides": {"branch_missing": "fail"}, "branch_missing": "fail"},
    )
    assert _needed(_snapshot(overridden)) == {"repository": True, "slug": True}
    # a field that another node only wishes for stays needed, and is required as soon as one node requires it
    both = _snapshot(
        create,
        _frozen_node(
            {"repo": "${card.repository}", "branch": "${card.slug}", "branch_missing": "fail"}
        ),
    )
    assert _needed(both)["slug"] is True


def test_the_node_override_decides_not_the_agent_alone() -> None:
    # the agent holds a fixed address (nothing needed); the node points at a card field instead
    agent_only = _frozen_node({"repo": "https://github.com/acme/site"})
    assert _needed(_snapshot(agent_only)) == {}
    overridden = _frozen_node(
        {"repo": "https://github.com/acme/site"},
        {"overrides": {"repo": "${card.mco}"}, "repo": "${card.mco}"},
    )
    assert "mco" in _needed(_snapshot(overridden))
    assert needed_fields.needed_fields(_snapshot(overridden))[0].used_by == ["Review: repo"]


def test_an_agent_with_no_repository_or_a_fixed_one_or_the_internal_runtime_needs_nothing() -> None:
    internal = {
        "id": "n2",
        "name": "Ask",
        "kind": "agent",
        "agent": {
            "runtime": "internal",
            "settings": {"user_prompt": "x ${card.repository}", "repo": "${card.repository}"},
        },
    }
    assert _needed(_snapshot(_frozen_node({}), internal)) == {}


def test_a_field_one_node_needs_and_another_only_wishes_is_needed_and_the_cards_own_names_are_left_out() -> (
    None
):
    first = _frozen_node({"repo": "https://github.com/a/b", "base": "${card.repository}"})
    second = _frozen_node({"repo": "${card.repository}/${card.title}"})
    assert _needed(_snapshot(first, second)) == {"repository": True}
    found = needed_fields.needed_fields(_snapshot(first, second))
    assert found[0].used_by == ["Review: base", "Review: repo"]


# ── what stops a start ───────────────────────────────────────────────


def test_an_empty_required_field_is_a_problem_that_names_it_and_an_empty_optional_one_is_not() -> (
    None
):
    needed = needed_fields.needed_fields(
        _snapshot(_frozen_node({"repo": "${card.repository}", "base": "${card.branch}"}))
    )
    card = {"repository": None, "branch": None}
    assert needed_fields.check(needed, card) == [
        ("repository", "The card has no value for repository (Review: repo)")
    ]
    assert needed_fields.check(needed, {"repository": "https://github.com/a/b", "branch": ""}) == []
    assert needed_fields.check(needed, {"repository": "   ", "branch": None})[0][0] == "repository"


def test_a_field_the_artifact_does_not_have_is_a_problem_even_when_optional() -> None:
    needed = needed_fields.needed_fields(_snapshot(_frozen_node({"base": "${card.branch}"})))
    ((name, message),) = needed_fields.check(needed, {"title": "T"})
    assert name == "branch" and 'The artifact has no field "branch"' in message


def test_the_value_is_worth_what_the_references_inside_it_resolve_to() -> None:
    needed = needed_fields.needed_fields(_snapshot(_frozen_node({"repo": "${card.repository}"})))
    card = {"repository": "${card.slug}", "slug": ""}
    assert (
        needed_fields.check(needed, card)[0][0] == "repository"
    )  # nothing is left after resolving
    card = {"repository": "https://github.com/${card.slug}", "slug": "acme/site"}
    assert needed_fields.check(needed, card) == []
    assert needed_fields.values_of(needed, card) == {"repository": "https://github.com/acme/site"}
    circle = {"repository": "${card.repository}"}
    ((_, message),) = needed_fields.check(needed, circle)
    assert "does not resolve" in message


# ── every way to start ───────────────────────────────────────────────


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(
        _create_app(migrated_settings.model_copy(update=SECURE)),
        headers={**HEADERS, "Accept": "application/json, text/event-stream"},
    ) as client:
        assert client.put("/api/artifact-fields", json={"fields": FIELDS}).status_code == 200
        yield client


def _pipeline(api: TestClient, **settings: Any) -> dict[str, Any]:
    agent = make_agent(api, **EXTERNAL, **settings)
    return _flow(api, agent)


def test_a_start_without_the_repository_is_refused_with_the_field_named_on_every_path(
    api: TestClient,
) -> None:
    pipeline = _pipeline(api, repo="${card.repository}")
    task = make_task(api)
    body = {"pipeline_id": pipeline["id"]}
    message = "The card has no value for repository (Ask: repo)"

    refused = api.post(f"/api/tasks/{task['id']}/run", json=body)
    assert refused.status_code == 422
    assert refused.json() == {
        "detail": message,
        "code": "needed_fields",
        "fields": ["repository"],
    }
    via_v1 = api.post(f"/api/v1/artifacts/{task['id']}/run", json=body)
    assert via_v1.status_code == 422 and via_v1.json()["detail"] == message
    failed, text = mcp_call(api, "start_processing", artifact=task["id"], pipeline=pipeline["id"])
    assert failed and message in text
    assert api.get("/api/runs").json() == []  # nothing was started


def test_a_dry_run_is_not_stopped_by_an_empty_field(api: TestClient) -> None:
    pipeline = _pipeline(api, repo="${card.repository}")
    task = make_task(api)
    response = api.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], "dry_run": True}
    )
    assert response.status_code == 201, response.text


def test_the_needed_fields_endpoint_tells_what_the_card_has_for_each(api: TestClient) -> None:
    pipeline = _pipeline(api, repo="${card.repository}", base="${card.branch}")
    task = make_task(api)
    url = f"/api/tasks/{task['id']}/needed-fields?pipeline_id={pipeline['id']}"
    assert api.get(url).json() == [
        {
            "name": "repository",
            "required": True,
            "used_by": ["Ask: repo"],
            "defined": True,
            "empty": True,
        },
        {
            "name": "branch",
            "required": False,
            "used_by": ["Ask: base"],
            "defined": True,
            "empty": True,
        },
    ]
    api.patch(f"/api/tasks/{task['id']}", json={"fields": {"repository": "https://github.com/a/b"}})
    assert [(f["name"], f["empty"]) for f in api.get(url).json()] == [
        ("repository", False),
        ("branch", True),
    ]
    assert api.get(f"/api/tasks/nope/needed-fields?pipeline_id={pipeline['id']}").status_code == 404


def test_the_needed_fields_of_a_pipeline_are_told_before_there_is_a_card(api: TestClient) -> None:
    pipeline = _pipeline(api, repo="${card.repository}", base="${card.branch}")
    answer = api.get(f"/api/pipelines/{pipeline['id']}/needed-fields")
    assert answer.status_code == 200, answer.text
    assert answer.json() == [
        {
            "name": "repository",
            "required": True,
            "used_by": ["Ask: repo"],
            "defined": True,
            "empty": True,
        },
        {
            "name": "branch",
            "required": False,
            "used_by": ["Ask: base"],
            "defined": True,
            "empty": True,
        },
    ], "the same answer as for a card that has no value yet"
    missing = api.get("/api/pipelines/nope/needed-fields")
    assert missing.status_code == 422, missing.text  # as for a card


def test_the_run_keeps_the_values_it_started_with_even_when_the_card_is_edited_meanwhile(
    api: TestClient,
) -> None:
    pipeline = _pipeline(api, repo="${card.repository}", base="${card.branch}")
    task = make_task(api)
    url = "https://github.com/acme/site"
    api.patch(f"/api/tasks/{task['id']}", json={"fields": {"repository": url}})
    run = _run_started(api, task, pipeline)
    api.patch(f"/api/tasks/{task['id']}", json={"fields": {"repository": "https://github.com/x/y"}})
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        (text,) = db.execute(
            "SELECT snapshot FROM executions WHERE id = ?", (run["execution_id"],)
        ).fetchone()
    assert json.loads(text)["needed_fields"] == {"repository": url, "branch": ""}


def _run_started(api: TestClient, task: dict[str, Any], pipeline: dict[str, Any]) -> dict[str, Any]:
    response = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]
