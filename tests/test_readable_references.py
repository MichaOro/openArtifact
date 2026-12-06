"""The readable form of a reference, ``${node:<name>.field}`` (ADR-082, update of 2026-12-06): the editor shows and inserts it, storage keeps the id. What
the editor forgets to convert (a client of the API, an older page) is converted on the server: when a node is saved, and when a graph is read
as content for the check, a publication and a run. A name that names no node or two says so, it is not "malformed"."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.graph.placements import numbers_of
from openartifact.graph.readable_references import explain, labels_of, resolve, resolve_value
from tests.helpers import connect, graph_url, if_config, kind_of, node, post

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
C = "33333333-3333-4333-8333-333333333333"


def _node(identifier: str, name: str, kind: str = "code", **more: Any) -> dict[str, Any]:
    return {"id": identifier, "kind": kind, "name": name, "label": name, **more}


NODES = [_node(A, "Fetch data"), _node(B, "Fetch"), _node(C, "Check", "http")]


def test_a_name_with_a_space_becomes_the_id_of_its_node() -> None:
    labels = labels_of(NODES)
    assert resolve("a ${node:Fetch data.output} b", labels) == f"a ${{node:{A}.output}} b"
    assert resolve("${node:Fetch data.data.items.0}", labels) == f"${{node:{A}.data.items.0}}"


def test_a_name_that_is_the_start_of_another_name_takes_the_longest_that_fits() -> None:
    labels = labels_of(NODES)
    assert (
        resolve("${node:Fetch.output} ${node:Fetch data.output}", labels)
        == f"${{node:{B}.output}} ${{node:{A}.output}}"
    )


def test_nodes_that_share_a_name_are_told_apart_by_their_number_and_the_bare_name_names_none() -> (
    None
):
    twice = [_node(A, "Same"), _node(B, "Same", "artifact")]
    labels = labels_of(twice)
    assert sorted(labels.values()) == ["Same #1", "Same #2"]
    assert resolve("${node:Same #2.output}", labels) == f"${{node:{B}.output}}"
    assert resolve("${node:Same.output}", labels) == "${node:Same.output}"


def test_an_action_is_called_by_the_name_of_its_definition_with_its_number() -> None:
    placed = [
        _node(A, "x", "action", label="Greet", definition_id="d1"),
        _node(B, "y", "action", label="Greet", definition_id="d1"),
    ]
    labels = labels_of(placed)
    assert labels == {A: "Greet #1", B: "Greet #2"}
    assert resolve("${node:Greet #2.data.who}", labels) == f"${{node:{B}.data.who}}"


def test_what_is_an_id_a_name_that_names_no_node_and_the_other_forms_stay_as_they_are() -> None:
    labels = labels_of(NODES)
    for text in (
        f"${{node:{A}.output}}",
        "${node:Nobody.output}",
        "${(Fetch data).output}",
        "${node.Fetch.output}",
        "${var.x} ${card.title} ${secret:KEY} ${input.who}",
        "no reference at all",
    ):
        assert resolve(text, labels) == text


def test_a_name_inside_a_list_or_an_object_is_resolved_at_any_depth_and_the_shape_stays() -> None:
    labels = labels_of(NODES)
    tree = {
        "type": "group",
        "items": [
            {"left": "${node:Fetch data.output}", "right": 5},
            {"items": ["${node:Check.success}", None, True]},
        ],
    }
    assert resolve_value(tree, labels) == {
        "type": "group",
        "items": [
            {"left": f"${{node:{A}.output}}", "right": 5},
            {"items": [f"${{node:{C}.success}}", None, True]},
        ],
    }


def test_a_file_reference_is_resolved_like_the_others() -> None:
    labels = labels_of(NODES)
    assert resolve("${node:Fetch data.file:report.md}", labels) == f"${{node:{A}.file:report.md}}"


def test_the_message_for_a_name_says_which_name_and_why() -> None:
    twice = [_node(A, "Same"), _node(B, "Same", "artifact"), _node(C, "Other")]
    labels = labels_of(twice)
    ambiguous = explain("${node:Same.output}", labels)
    assert ambiguous is not None
    assert "'Same'" in ambiguous
    assert "Same #1" in ambiguous
    assert "Same #2" in ambiguous
    unknown = explain("${node:Missing node.output}", labels)
    assert unknown is not None
    assert "'Missing node'" in unknown
    assert explain(f"${{node:{A}.output}}", labels) is None  # an id is not this check's business
    assert explain("${(Same).output}", labels) is None
    assert explain("${card.title}", labels) is None


# ── on the server: a node's text is stored with the id, whoever sent it ──────


def _action_with_two_nodes(
    client: TestClient,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    action = post(client, "/api/actions", name="Names")
    trigger = kind_of(client, action, "trigger")
    source = node(
        client,
        action,
        "code",
        name="Agent messages",
        config={"language": "python", "code": "print(1)"},
    )
    target = node(client, action, "if", name="Decide")
    connect(client, action, trigger, "out", source, "in")
    connect(client, action, source, "pass", target, "in")
    return action, trigger, source, target


def _config(client: TestClient, action: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
    found = next(
        n for n in client.get(graph_url(action)).json()["nodes"] if n["id"] == target["id"]
    )
    config: dict[str, Any] = found["config"]
    return config


def test_saving_a_condition_with_a_readable_name_stores_the_id_and_the_check_finds_nothing_malformed(
    client: TestClient,
) -> None:
    action, _, source, target = _action_with_two_nodes(client)
    saved = client.patch(
        f"{graph_url(action)}/nodes/{target['id']}",
        json={"config": if_config("${node:Agent messages.output}", "is not empty")},
    )
    assert saved.status_code == 200, saved.text
    assert (
        _config(client, action, target)["conditions"]["items"][0]["left"]
        == f"${{node:{source['id']}.output}}"
    )
    assert saved.json()["warnings"] == []
    found = client.get(f"{graph_url(action)}/check").json()["findings"]
    assert [f for f in found if "reference" in f["code"]] == []


def test_a_name_that_names_no_node_is_stored_as_typed_and_the_check_says_which_name(
    client: TestClient,
) -> None:
    action, _, _, target = _action_with_two_nodes(client)
    client.patch(
        f"{graph_url(action)}/nodes/{target['id']}",
        json={"config": if_config("${node:Agent mesages.output}", "is not empty")},
    ).raise_for_status()
    assert (
        _config(client, action, target)["conditions"]["items"][0]["left"]
        == "${node:Agent mesages.output}"
    )
    found = [
        f
        for f in client.get(f"{graph_url(action)}/check").json()["findings"]
        if f["node_id"] == target["id"]
    ]
    messages = [f["message"] for f in found if f["level"] == "error"]
    assert any("'Agent mesages'" in m and "malformed" not in m for m in messages), messages


def test_two_nodes_with_the_name_make_the_check_say_so_and_name_both(client: TestClient) -> None:
    action, trigger, source, target = _action_with_two_nodes(client)
    twin = node(
        client,
        action,
        "code",
        name="Agent messages",
        config={"language": "python", "code": "print(2)"},
    )
    connect(client, action, trigger, "out", twin, "in")
    client.patch(
        f"{graph_url(action)}/nodes/{target['id']}",
        json={"config": if_config("${node:Agent messages.output}", "is not empty")},
    ).raise_for_status()
    messages = [
        f["message"]
        for f in client.get(f"{graph_url(action)}/check").json()["findings"]
        if f["level"] == "error"
    ]
    assert any(
        "Agent messages #1" in m and "Agent messages #2" in m and "malformed" not in m
        for m in messages
    ), messages
    # with its number the name names one node, and is stored with its id
    client.patch(
        f"{graph_url(action)}/nodes/{target['id']}",
        json={"config": if_config("${node:Agent messages #2.output}", "is not empty")},
    ).raise_for_status()
    stored = _config(client, action, target)["conditions"]["items"][0]["left"]
    assert stored in (f"${{node:{source['id']}.output}}", f"${{node:{twin['id']}.output}}")
    assert stored.startswith("${node:") and "#" not in stored


def test_a_text_stored_with_a_name_before_this_check_is_read_with_the_id(
    client: TestClient,
) -> None:
    """Content read for the check (and so for a publication and a run) carries the id even where the stored draft still holds the name."""
    action, _, source, target = _action_with_two_nodes(client)
    legacy = if_config("${node:Agent messages.output}", "is not empty")
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as conn:
        conn.execute(
            "UPDATE graph_nodes SET config = ? WHERE id = ?", (json.dumps(legacy), target["id"])
        )
    assert (
        _config(client, action, target)["conditions"]["items"][0]["left"]
        == "${node:Agent messages.output}"
    )  # the draft is as it was written
    found = client.get(f"{graph_url(action)}/check").json()["findings"]
    assert [f for f in found if f["code"].startswith("reference_")] == []
    client.post(f"{graph_url(action)}/publish", json={"acknowledge": True}).raise_for_status()
    version = client.get(f"{graph_url(action)}/versions/1").json()
    frozen = next(n for n in version["nodes"] if n["id"] == target["id"])
    assert (
        frozen["config"]["conditions"]["items"][0]["left"] == f"${{node:{source['id']}.output}}"
    ), "what runs names the node by its id"


# ── one rule, two implementations: the cases the editor's conversion (reference-names.js) is held to too ──

FIXTURE = json.loads(
    (Path(__file__).parent / "js" / "fixtures" / "readable-references.json").read_text(
        encoding="utf-8"
    )
)


def _as_server_nodes(spec: dict[str, Any]) -> list[dict[str, Any]]:
    return [{**n, "label": n.get("definition_name") or n["name"]} for n in spec["nodes"]]


@pytest.mark.parametrize("spec", FIXTURE["cases"], ids=[c["name"] for c in FIXTURE["cases"]])
def test_the_names_and_the_conversion_are_the_ones_the_editor_has(spec: dict[str, Any]) -> None:
    nodes = _as_server_nodes(spec)
    labels = labels_of(nodes)
    assert labels == spec["labels"]
    given = {n["id"]: n["placement_number"] for n in spec["nodes"] if "placement_number" in n}
    assert {i: n for i, n in numbers_of(nodes).items() if i in given} == given, (
        "the numbers the editor is given are the server's"
    )
    for shown, stored in spec["texts"]:
        assert resolve(shown, labels) == stored, shown
