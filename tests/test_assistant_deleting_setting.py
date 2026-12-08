"""The assistant does not set an Artifact node to delete a card (ADR-157): the operator Delete of the second shape, the operation Delete artifact of the first
and the switches that allow deleting are the user's to set in the editor. MCP deletes nothing and the assistant may do nothing it cannot, so both ways to write
the settings of a node (``add_node``, ``update_node``) refuse them in plain words; Archive is allowed, as MCP archives. The user's own saving of the same
settings through the node route of the editor is not affected."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.assistant import registry
from openartifact.graph import artifact_operations
from tests.helpers import graph_url, node
from tests.test_assistant_tools_graph_edit import action, api, llm, ok, refused

__all__ = ["action", "api", "llm"]

SET_YOURSELF = "set this yourself in the editor"

#: Every way the settings could say that the node deletes a card (the second shape's operator, the first shape's operation, and each switch).
DELETING: list[tuple[str, dict[str, Any]]] = [
    ("operator", {"operator": "Delete", "object": "Card"}),
    ("operator", {"operator": " delete "}),
    ("operation", {"operation": "Delete artifact", "resource": "Artifact"}),
    ("operation", {"operation": "delete artifact"}),
    ("allow_deleting", {"allow_deleting": True}),
    ("allow_deleting", {"allow_deleting": "true"}),
    ("allow_delete", {"allow_delete": True}),
    ("allow_delete", {"allow_delete": 1}),
]


def _nodes(api: TestClient, graph: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = api.get(graph_url(graph)).json()["nodes"]
    return found


def _artifact(api: TestClient, graph: dict[str, Any]) -> dict[str, Any]:
    return next(n for n in _nodes(api, graph) if n["kind"] == "artifact")


# ── add_node ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(("key", "config"), DELETING)
def test_add_node_does_not_make_a_node_that_deletes_a_card(
    api: TestClient, action: dict[str, Any], key: str, config: dict[str, Any]
) -> None:
    before = _nodes(api, action)
    text = refused(
        api,
        "add_node",
        {"graph": "Triage", "kind": "artifact", "name": "Away", "config": config},
        SET_YOURSELF,
    )
    assert f"'{key}'" in text and "delete a card" in text
    assert _nodes(api, action) == before, "nothing was saved"


def test_add_node_makes_the_nodes_that_archive_and_the_ones_that_do_not_allow_deleting(
    api: TestClient, action: dict[str, Any]
) -> None:
    ok(
        api,
        "add_node",
        {
            "graph": "Triage",
            "kind": "artifact",
            "name": "Tidy",
            "config": {"operator": "Archive", "object": "Card"},
        },
    )
    ok(
        api,
        "add_node",
        {
            "graph": "Triage",
            "kind": "artifact",
            "name": "Tidy old",
            "config": {"operation": "Archive artifact", "resource": "Artifact"},
        },
    )
    ok(
        api,
        "add_node",
        {
            "graph": "Triage",
            "kind": "artifact",
            "name": "Switched off",
            "config": {
                "operator": "Update",
                "object": "Title",
                "value": "x",
                "allow_deleting": False,
            },
        },
    )
    assert [n["name"] for n in _nodes(api, action) if n["kind"] == "artifact"] == [
        "Tidy",
        "Tidy old",
        "Switched off",
    ]


def test_another_kind_of_node_is_not_looked_at(api: TestClient, action: dict[str, Any]) -> None:
    """The rule is about the Artifact node: a setting of another kind that happens to be named like the operator is not its business."""
    answer = ok(
        api,
        "add_node",
        {
            "graph": "Triage",
            "kind": "code",
            "name": "Script",
            "config": {"language": "sh", "code": "echo delete"},
        },
    )
    assert answer["node"]["kind"] == "code"


# ── update_node ──────────────────────────────────────────────────────


@pytest.mark.parametrize(("key", "config"), DELETING)
def test_update_node_does_not_turn_a_node_into_one_that_deletes_a_card(
    api: TestClient, action: dict[str, Any], key: str, config: dict[str, Any]
) -> None:
    ok(
        api,
        "add_node",
        {
            "graph": "Triage",
            "kind": "artifact",
            "name": "Away",
            "config": {"operator": "Archive", "object": "Card"},
        },
    )
    before = _artifact(api, action)
    text = refused(
        api, "update_node", {"graph": "Triage", "node": "Away", "config": config}, SET_YOURSELF
    )
    assert f"'{key}'" in text
    assert _artifact(api, action) == before, "the node is as it was"


def test_update_node_changes_the_rest_of_a_node_the_user_set_to_delete(
    api: TestClient, action: dict[str, Any]
) -> None:
    """A node the user made delete is the user's: the assistant may still rename it, move it or change another setting. It only does not set the deleting."""
    made = node(
        api,
        action,
        "artifact",
        name="Away",
        config={
            "operator": "Delete",
            "object": "Card",
            "allow_deleting": True,
            "which_card": "Another artifact",
            "card_number": "5",
        },
    )
    ok(api, "update_node", {"graph": "Triage", "node": "Away", "config": {"card_number": "6"}})
    ok(api, "update_node", {"graph": "Triage", "node": "Away", "name": "Away 2"})
    config = _artifact(api, action)["config"]
    assert (made["id"], config["operator"], config["allow_deleting"], config["card_number"]) == (
        _artifact(api, action)["id"],
        "Delete",
        True,
        "6",
    )


def test_update_node_may_take_the_deleting_away_again(
    api: TestClient, action: dict[str, Any]
) -> None:
    node(
        api,
        action,
        "artifact",
        name="Away",
        config={"operator": "Delete", "object": "Card", "allow_deleting": True},
    )
    ok(
        api,
        "update_node",
        {"graph": "Triage", "node": "Away", "config": {"allow_deleting": False}},
    )
    ok(
        api,
        "update_node",
        {
            "graph": "Triage",
            "node": "Away",
            "config": {"operator": "Archive", "allow_deleting": None},
        },
    )
    config = _artifact(api, action)["config"]
    assert config["operator"] == "Archive" and not config.get("allow_deleting")


# ── every way the assistant can write a node ─────────────────────────


def test_only_two_tools_of_the_assistant_write_the_settings_of_a_node_and_both_are_closed() -> None:
    """A tool that takes ``config`` writes node settings. If another one is added, this fails until the rule is applied to it too."""
    writing = sorted(
        tool.name
        for tool in (*registry.ASSISTANT_WRITE_TOOLS, *registry.ASSISTANT_READ_TOOLS)
        if "config" in tool.parameters.get("properties", {})
    )
    assert writing == ["add_node", "update_node"]


def test_the_refusal_is_one_function_of_the_operations_table_for_both_tools() -> None:
    assert artifact_operations.sets_deleting({"operator": "Delete"}) == "operator"
    assert artifact_operations.sets_deleting({"operation": "Delete artifact"}) == "operation"
    assert artifact_operations.sets_deleting({"allow_deleting": True}) == "allow_deleting"
    assert artifact_operations.sets_deleting({"allow_delete": True}) == "allow_delete"
    for harmless in (
        {},
        {"operator": "Archive"},
        {"operation": "Archive artifact"},
        {"allow_deleting": False},
        {"allow_deleting": None},
        {"allow_delete": 0},
        {"card_number": "Delete"},
    ):
        assert artifact_operations.sets_deleting(harmless) is None, harmless


# ── the user ─────────────────────────────────────────────────────────


def test_the_user_saves_the_same_settings_through_the_editors_route(
    api: TestClient, action: dict[str, Any]
) -> None:
    """The rule is in the assistant's tools only: the node route of the editor and of the API takes the settings, as the user chooses them."""
    made = node(
        api,
        action,
        "artifact",
        name="Away",
        config={"operator": "Delete", "object": "Card", "allow_deleting": True},
    )
    assert made["config"]["operator"] == "Delete" and made["config"]["allow_deleting"] is True
    old = node(
        api,
        action,
        "artifact",
        name="Away old",
        config={"operation": "Delete artifact", "resource": "Artifact", "allow_delete": True},
    )
    assert old["config"]["operation"] == "Delete artifact" and old["config"]["allow_delete"] is True
    changed = api.patch(
        f"{graph_url(action)}/nodes/{made['id']}", json={"config": {"allow_deleting": False}}
    )
    assert changed.status_code == 200 and changed.json()["config"]["allow_deleting"] is False
    again = api.patch(
        f"{graph_url(action)}/nodes/{made['id']}", json={"config": {"allow_deleting": True}}
    )
    assert again.status_code == 200 and again.json()["config"]["allow_deleting"] is True
    listed = {n["name"]: n["config"] for n in _nodes(api, action) if n["kind"] == "artifact"}
    assert listed["Away"]["operator"] == "Delete" and listed["Away old"]["allow_delete"] is True
