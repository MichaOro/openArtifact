"""``GET /api/{pipelines,actions}/{id}/contracts``: the contracts of every definition a graph places, in one request (ADR-083 add. 2).

Each entry is what ``GET .../contract`` answers for that definition, a missing definition is not in the answer, the graph is found as the
single endpoint finds it, and the statements do not grow with the number of placements.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.helpers import graph_url, node, post
from tests.perf_budget_support import perf_api, sql_counter  # noqa: F401  (fixtures)
from tests.test_action_contract import _declare, _greeting_action

WHO = {"name": "who", "type": "text", "required": True}
OUT = {"name": "greeting", "type": "list", "value": "${var.greeting}"}


def _place(
    client: TestClient, pipeline: dict[str, Any], definition: dict[str, Any], kind: str
) -> dict[str, Any]:
    where: dict[str, Any] = {}
    if kind == "action":  # only actions belong to a stage; a called pipeline stands alone
        where["stage_id"] = node(client, pipeline, "stage", name="Stage")["id"]
    placed = node(client, pipeline, kind, x=24, y=48, **where)
    response = client.patch(
        f"{graph_url(pipeline)}/nodes/{placed['id']}", json={"definition_id": definition["id"]}
    )
    assert response.status_code == 200, response.text
    return placed


def _pipeline_with(client: TestClient, definitions: list[dict[str, Any]]) -> dict[str, Any]:
    pipeline = post(client, "/api/pipelines", name="Flow")
    for each in definitions:
        _place(client, pipeline, each, "action")
    return pipeline


def test_every_entry_equals_the_single_contract_of_its_definition(perf_api: TestClient) -> None:  # noqa: F811
    published = _greeting_action(perf_api, [WHO], [OUT])
    perf_api.post(f"/api/actions/{published['id']}/publish", json={"acknowledge": True})
    _declare(
        perf_api, published, [WHO, {"name": "more", "type": "text"}], None
    )  # a draft that differs
    draft_only = _greeting_action(perf_api, [WHO], None)
    child = post(perf_api, "/api/pipelines", name="Child")
    pipeline = _pipeline_with(perf_api, [published, draft_only])
    _place(perf_api, pipeline, child, "pipeline")
    answer = perf_api.get(f"/api/pipelines/{pipeline['id']}/contracts")
    assert answer.status_code == 200, answer.text
    found = answer.json()
    assert set(found) == {published["id"], draft_only["id"], child["id"]}
    for definition, kind in ((published, "actions"), (draft_only, "actions"), (child, "pipelines")):
        single = perf_api.get(f"/api/{kind}/{definition['id']}/contract").json()
        assert found[definition["id"]] == single
    assert found[published["id"]]["draft_changed"] is True
    assert found[draft_only["id"]]["running"] == "draft"


def test_a_definition_that_is_gone_is_not_in_the_answer(perf_api: TestClient) -> None:  # noqa: F811
    kept = _greeting_action(perf_api, [WHO], [OUT])
    gone = _greeting_action(perf_api, [WHO], [OUT])
    pipeline = _pipeline_with(perf_api, [kept, gone])
    perf_api.delete(graph_url(gone)).raise_for_status()
    found = perf_api.get(f"/api/pipelines/{pipeline['id']}/contracts").json()
    assert set(found) == {kept["id"]}


def _point_node_at(settings: Any, node_id: str, definition_id: str) -> None:
    """Write ``definition_id`` into the node as stored data can hold it: the API refuses a definition of the other kind (``_link``)."""
    path = settings.database_url.split("///", 1)[1]
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "UPDATE graph_nodes SET definition_id = ? WHERE id = ?", (definition_id, node_id)
        )


def test_a_definition_of_the_other_kind_than_its_node_claims_is_not_in_the_answer(
    perf_api: TestClient,  # noqa: F811
    migrated_settings: Any,
) -> None:
    """An action node whose definition is a pipeline (and the reverse): the single endpoint is 404 for the pair, so the batch omits it."""
    action = _greeting_action(perf_api, [WHO], [OUT])
    child = post(perf_api, "/api/pipelines", name="Child")
    other = post(perf_api, "/api/pipelines", name="Other")
    mismatched = _pipeline_with(perf_api, [action])
    wrong_action_node = _place(perf_api, mismatched, action, "action")
    wrong_pipeline_node = _place(perf_api, mismatched, child, "pipeline")
    _point_node_at(migrated_settings, wrong_action_node["id"], child["id"])
    _point_node_at(migrated_settings, wrong_pipeline_node["id"], action["id"])
    # the node that is still right (the first action) keeps ``action`` in the answer; ``child`` is claimed by an action node only
    assert perf_api.get(f"/api/actions/{child['id']}/contract").status_code == 404
    assert perf_api.get(f"/api/pipelines/{action['id']}/contract").status_code == 404
    found = perf_api.get(f"/api/pipelines/{mismatched['id']}/contracts").json()
    assert found == {action["id"]: perf_api.get(f"/api/actions/{action['id']}/contract").json()}
    alone = post(perf_api, "/api/pipelines", name="Alone")
    only_wrong = _place(perf_api, alone, action, "action")
    _point_node_at(migrated_settings, only_wrong["id"], other["id"])
    assert perf_api.get(f"/api/pipelines/{alone['id']}/contracts").json() == {}


def test_a_graph_without_placements_answers_an_empty_object(perf_api: TestClient) -> None:  # noqa: F811
    pipeline = post(perf_api, "/api/pipelines", name="Empty")
    action = post(perf_api, "/api/actions", name="Plain")
    assert perf_api.get(f"/api/pipelines/{pipeline['id']}/contracts").json() == {}
    assert perf_api.get(f"/api/actions/{action['id']}/contracts").json() == {}


def test_the_graph_is_found_as_the_single_endpoint_finds_it(perf_api: TestClient) -> None:  # noqa: F811
    """A graph of the other kind and an unknown id are 404 for both, the batch included."""
    action = post(perf_api, "/api/actions", name="Plain")
    pipeline = post(perf_api, "/api/pipelines", name="Flow")
    for wrong in (
        f"/api/pipelines/{action['id']}",
        f"/api/actions/{pipeline['id']}",
        "/api/pipelines/nothing",
    ):
        assert perf_api.get(f"{wrong}/contract").status_code == 404
        assert perf_api.get(f"{wrong}/contracts").status_code == 404


def test_the_batch_needs_the_token_like_the_single_endpoint(perf_api: TestClient) -> None:  # noqa: F811
    pipeline = post(perf_api, "/api/pipelines", name="Flow")
    base = f"/api/pipelines/{pipeline['id']}"
    bare = {"Authorization": "", "X-API-Key": ""}
    single = perf_api.get(f"{base}/contract", headers=bare).status_code
    assert single in (401, 403)
    assert perf_api.get(f"{base}/contracts", headers=bare).status_code == single


def test_the_statements_do_not_grow_with_the_placements(
    perf_api: TestClient,  # noqa: F811
    sql_counter: Callable[[str], int],  # noqa: F811
) -> None:
    definitions = [_greeting_action(perf_api, [WHO], [OUT]) for _ in range(3)]
    pipeline = _pipeline_with(perf_api, definitions)
    path = f"/api/pipelines/{pipeline['id']}/contracts"
    few = sql_counter(path)
    for _ in range(27):
        definitions.append(_greeting_action(perf_api, [WHO], [OUT]))
        _place(perf_api, pipeline, definitions[-1], "action")
    assert len(perf_api.get(path).json()) == 30
    assert sql_counter(path) == few == 4


def _child_with_a_linked_node(client: TestClient) -> dict[str, Any]:
    """A pipeline that itself places an action: reading its contract reads the definition that node links to."""
    child = post(client, "/api/pipelines", name="Child")
    _place(client, child, _greeting_action(client, [WHO], [OUT]), "action")
    return child


@pytest.mark.slow(reason="builds 30 placed pipelines that each link an action: about 100 requests")
def test_the_statements_do_not_grow_with_the_linked_nodes(
    perf_api: TestClient,  # noqa: F811
    sql_counter: Callable[[str], int],  # noqa: F811
) -> None:
    """Placed definitions whose own nodes link to other definitions cost the same statements, for 3 and for 30."""
    pipeline = post(perf_api, "/api/pipelines", name="Flow")
    path = f"/api/pipelines/{pipeline['id']}/contracts"
    plain = sql_counter(path)
    for count in (3, 27):
        for _ in range(count):
            _place(perf_api, pipeline, _child_with_a_linked_node(perf_api), "pipeline")
        if count == 3:
            assert len(perf_api.get(path).json()) == 3
            few = sql_counter(path)
    assert len(perf_api.get(path).json()) == 30
    assert sql_counter(path) == few
    assert few > plain  # the linked nodes do cost a statement: this test sees it


def _store_content(settings: Any, definition_id: str, content: str) -> None:
    """Write ``content`` into the published version of ``definition_id`` as a damaged row can hold it: the API never stores such content."""
    path = settings.database_url.split("///", 1)[1]
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "UPDATE graph_versions SET content = ? WHERE graph_id = ?", (content, definition_id)
        )


def _published_action(client: TestClient) -> dict[str, Any]:
    action = _greeting_action(client, [WHO], [OUT])
    client.post(
        f"/api/actions/{action['id']}/publish", json={"acknowledge": True}
    ).raise_for_status()
    return action


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        pytest.param("{not json", "JSONDecodeError", id="content_that_does_not_parse"),
        pytest.param('{"edges": []}', "KeyError", id="content_whose_contract_cannot_be_derived"),
    ],
)
def test_a_definition_whose_contract_cannot_be_made_is_left_out_and_the_others_are_answered(
    perf_api: TestClient,  # noqa: F811
    migrated_settings: Any,
    caplog: pytest.LogCaptureFixture,
    damage: str,
    reason: str,
) -> None:
    first = _published_action(perf_api)
    broken = _published_action(perf_api)
    last = _published_action(perf_api)
    pipeline = _pipeline_with(perf_api, [first, broken, last])
    _store_content(migrated_settings, broken["id"], damage)
    with caplog.at_level("WARNING"):
        answer = perf_api.get(f"/api/pipelines/{pipeline['id']}/contracts")
    assert answer.status_code == 200, answer.text
    found = answer.json()
    assert set(found) == {first["id"], last["id"]}
    for definition in (first, last):
        assert (
            found[definition["id"]]
            == perf_api.get(f"/api/actions/{definition['id']}/contract").json()
        )
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert broken["id"] in message
    assert reason in message
    assert damage not in message  # no content of the definition in the log
