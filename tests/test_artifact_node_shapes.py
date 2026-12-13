"""The Artifact node has two shapes of settings in one manifest (ADR-154): a node whose ``operation`` has a value is a first-shape node and runs
exactly as before, a node without one is of the second shape (Operator, Resource, ...). The first group of tests holds every configuration that a
real installation had stored (``tests/fixtures/artifact-stored-configs.json``: the distinct configs of the drafts and of every published version,
copied as data; no secret is among them) against the manifest, the effective config, the run and the check."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.comments.schemas import Author
from openartifact.engine import artifact_card_runner
from openartifact.engine.artifact_runner import run_artifact
from openartifact.engine.context import ContextError, NodeIndex, RunContext, RunView
from openartifact.graph import artifact_operations
from openartifact.graph.effects import READ, WRITE, effect_of
from openartifact.graph.node_types import NODE_TYPES
from openartifact.models import NodeKind
from tests.helpers import connect, graph_url, node
from tests.test_artifact_node import _comment
from tests.test_list_nodes import _check, _empty

STORED: list[dict[str, Any]] = json.loads(
    (Path(__file__).parent / "fixtures" / "artifact-stored-configs.json").read_text(
        encoding="utf-8"
    )
)
ARTIFACT = NODE_TYPES[NodeKind.ARTIFACT]
#: The settings of the node before the second shape, and the defaults they had: what the effective config of a node of the first shape holds still.
FIRST_SHAPE_DEFAULTS: dict[str, Any] = {
    "resource": "Comment",
    "operation": "Get comments",
    "target": "This artifact",
    "target_card": "",
    "changes": [],
    "allow_delete": False,
    "limit": 20,
    "max_chars": 100000,  # ADR-142, second pass: it was 800 and 3500
    "max_total": 983040,
    "text": "",
    "on_failure": "fail",
    "retry": None,
}
SECOND_SHAPE = (
    "operator",
    "object",
    "range",
    "count",
    "chars",
    "total",
    "field_name",
    "which_card",
    "card_number",
    "write_as",
    "value",
    "new_card",
    "allow_deleting",
)
OPERATIONS = (
    "Get comments", "Add comment", "Ask the user", "Ask yes or no",
    "Create artifact", "Update artifact", "Archive artifact", "Delete artifact",
)  # fmt: skip


def test_the_real_stored_configs_are_all_there_and_all_of_the_first_shape() -> None:
    assert len(STORED) == 34
    assert all(config.get("operation") in OPERATIONS for config in STORED)
    assert {c["operation"] for c in STORED} == {
        "Get comments", "Add comment", "Ask the user", "Ask yes or no", "Update artifact",
    }  # fmt: skip


@pytest.mark.parametrize("stored", STORED, ids=[str(i) for i in range(len(STORED))])
def test_a_stored_config_is_still_valid_and_keeps_every_value_of_the_first_shape(
    stored: dict[str, Any],
) -> None:
    merged = ARTIFACT.merge_config(None, dict(stored))
    assert merged == {k: v for k, v in stored.items() if v is not None}, (
        "every key and value is accepted as it was stored (a null is no stored value)"
    )
    effective = ARTIFACT.effective_config(stored)
    held = {k: v for k, v in effective.items() if k in FIRST_SHAPE_DEFAULTS}
    assert held == {**FIRST_SHAPE_DEFAULTS, **stored}, (
        "the settings of the first shape come out as the manifest of before gave them"
    )
    assert not artifact_operations.is_new_shape(stored)
    assert not artifact_operations.is_new_shape(effective)


@pytest.mark.parametrize("stored", STORED, ids=[str(i) for i in range(len(STORED))])
async def test_a_stored_config_runs_through_the_first_shape_and_never_asks_the_second(
    stored: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def never(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the second shape was asked to run a node of the first")

    monkeypatch.setattr(artifact_card_runner, "run_card_operation", never)

    class Comments:
        added: list[str]

        def __init__(self) -> None:
            self.added = []

        async def comments(self, ref: str, newest: int | None = None) -> list[Any]:
            return [_comment(1, "one"), _comment(2, "two")]

        async def add(self, ref: str, body: str, author: Any, **more: Any) -> Any:
            self.added.append(body)
            return _comment(3, body)

    class Artifacts:
        calls: list[str]

        def __init__(self) -> None:
            self.calls = []

        async def update(self, ref: str, changes: Any, author: Any, run: Any) -> dict[str, Any]:
            self.calls.append("update")
            return {"number": 1, "title": "T", "url": "u", "lane": "L"}

        def is_deleted(self, task_id: str) -> bool:
            return False

    gateway, artifacts = Comments(), Artifacts()
    view = RunView(
        RunContext({"vars": {}, "inputs": {"resault": "new body"}}), NodeIndex(), "t", "e"
    )
    for config in (stored, ARTIFACT.effective_config(stored)):
        result = await run_artifact(
            config, node_name="N", view=view, gateway=gateway, author_factory=Author,  # type: ignore[arg-type]
            artifacts=artifacts,  # type: ignore[arg-type]
        )  # fmt: skip
        operation = stored["operation"]
        if operation == "Get comments":
            assert result.outcome == "pass" and result.data is not None
            assert [c["body"] for c in result.data["comments"]] == ["one", "two"]
        elif operation in ("Ask the user", "Ask yes or no"):
            assert result.data is not None or result.outcome == "fail"
            if result.outcome == "pass":
                assert result.data is not None and "approval_text" in result.data
        elif operation == "Update artifact":
            assert result.outcome == "pass" and artifacts.calls and artifacts.calls[-1] == "update"
        else:  # Add comment: the text is worked out with the references of the view; one it cannot resolve fails the node, as it always did
            try:
                text = view.render(str(stored["text"])).strip("\r\n")
            except ContextError:
                assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
            else:
                assert result.outcome == "pass" and gateway.added[-1] == text


def test_the_first_shape_keeps_the_conditions_it_had_and_gets_one_more_that_hides_it_from_a_new_node() -> (
    None
):
    described = {s["key"]: s for s in ARTIFACT.describe()["settings"]}
    assert described["target"]["shown_when"] == {
        "setting": "operation",
        "values": ["Update artifact", "Archive artifact"],
    }
    assert described["target_card"]["shown_when"] == {
        "setting": "target",
        "values": ["Another artifact"],
    }
    assert described["changes"]["shown_when"]["values"] == ["Create artifact", "Update artifact"]
    assert described["allow_delete"]["shown_when"]["values"] == ["Delete artifact"]
    assert described["limit"]["shown_when"]["values"] == ["Get comments"]
    assert described["text"]["shown_when"]["values"] == [
        "Add comment", "Ask the user", "Ask yes or no",
    ]  # fmt: skip
    for key in ("resource", "operation"):
        assert described[key]["shown_when"] == {"setting": "operation", "values": list(OPERATIONS)}
    assert (
        described["operation"]["default"] is None and described["resource"]["default"] == "Comment"
    )
    assert described["operation"]["options"] == list(OPERATIONS)


# ── the second shape in the manifest ─────────────────────────────────


def test_every_setting_of_the_second_shape_is_hidden_from_a_node_of_the_first() -> None:
    described = {s["key"]: s for s in ARTIFACT.describe()["settings"]}
    for key in SECOND_SHAPE:
        when = described[key]["shown_when"]
        clauses = [when, *when.get("and", [])]
        assert {"setting": "operation", "values": [None]} in clauses, key


def test_the_resources_the_manifest_offers_are_the_ones_of_the_table_the_run_and_the_check_read() -> (
    None
):
    described = {s["key"]: s for s in ARTIFACT.describe()["settings"]}
    assert described["operator"]["options"] == list(artifact_operations.OFFERED)
    assert described["object"]["options_by"] == {
        "setting": "operator",
        "map": {operator: list(names) for operator, names in artifact_operations.OFFERED.items()},
    }
    assert set(described["object"]["options"]) == {
        n for v in artifact_operations.OFFERED.values() for n in v
    }
    assert list(artifact_operations.OFFERED) == [
        "Get",
        "Create",
        "Update",
        "Remove",
        "Archive",
        "Delete",
        "Start",
        "Wake",
    ]


def test_the_effect_of_a_node_is_read_for_get_and_still_decided_by_the_operation_for_the_first_shape() -> (
    None
):
    assert effect_of("artifact", ARTIFACT.effective_config({})) == READ
    assert effect_of("artifact", {}) == READ
    assert effect_of("artifact", {"operator": "Get", "object": "Body"}) == READ
    assert effect_of("artifact", {"operator": "Delete"}) == WRITE, "unknown is writing"
    assert effect_of("artifact", {"operation": "Add comment", "operator": "Get"}) == WRITE
    assert effect_of("artifact", {"operation": "Get comments"}) == READ
    spec = ARTIFACT.effect or {}
    keys = {s.key for s in ARTIFACT.settings}
    assert spec["when_unset"]["setting"] in keys
    options = next(s for s in ARTIFACT.settings if s.key == "operator").options or ()
    assert set(spec["when_unset"]["reading"]) <= set(options)


def test_a_result_the_node_leaves_has_a_text_in_both_languages() -> None:
    from openartifact import i18n

    paths = [p for p in ARTIFACT.result_data]
    for path in (
        "body",
        "labels",
        "status",
        "lane",
        "parent",
        "pinned",
        "field",
        "value",
        "left_out",
    ):
        assert path in paths, path
    german = i18n.messages("de")
    for path in paths:
        assert f"nodes.artifact.values.data.{path}" in german, path
    for path in ARTIFACT.result_files:
        assert f"nodes.artifact.values.file:{path}" in german, path
    assert ARTIFACT.produces_files


# ── what the settings alone decide ───────────────────────────────────


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({}, None),
        ({"object": "Body"}, None),
        ({"object": "Artifact field"}, "Name the artifact field to read"),
        ({"object": "Artifact field", "field_name": "  "}, "Name the artifact field to read"),
        ({"object": "Artifact field", "field_name": "score"}, None),
        ({"which_card": "Another artifact"}, "Name the other card by its number"),
        (
            {"which_card": "Another artifact", "card_number": "abc"},
            "'abc' is not the number of a card",
        ),
        ({"which_card": "Another artifact", "card_number": "#42"}, None),
        ({"which_card": "Another artifact", "card_number": "${node.A.data.number}"}, None),
        (
            {"object": "Card"},
            "Get is not offered for 'Card': use Body, Title, Comment, Label, Status, Lane, Parent, Artifact field, Pin, Children",
        ),
        (
            {"operator": "Merge"},
            "The operator 'Merge' is not known: use Get, Create, Update, Remove, Archive, Delete, Start, Wake",
        ),
    ],
)
def test_what_the_settings_alone_say_is_wrong_is_said_in_plain_words(
    config: dict[str, Any], message: str | None
) -> None:
    assert artifact_operations.problem(config) == message


def test_the_check_before_publication_says_what_the_run_would_say(client: TestClient) -> None:
    action, trigger, output = _empty(client, "Reader")
    reader = node(client, action, "artifact", name="Reader", config={"object": "Artifact field"})
    connect(client, action, trigger, "out", reader, "in")
    connect(client, action, reader, "pass", output, "pass")
    found = _check(client, action)
    assert [(f["level"], f["code"], f["message"]) for f in found] == [
        ("error", "artifact_invalid", "Name the artifact field to read")
    ]
    client.patch(
        f"{graph_url(action)}/nodes/{reader['id']}",
        json={"config": {"object": "Artifact field", "field_name": "score"}},
    )
    assert _check(client, action) == []
    client.patch(
        f"{graph_url(action)}/nodes/{reader['id']}",
        json={
            "config": {
                "operation": "Add comment",
                "text": "x",
                "object": "Artifact field",
                "field_name": None,
            }
        },
    )
    assert _check(client, action) == [], (
        "a node of the first shape is not asked for the settings of the second"
    )


def test_a_dry_run_names_what_a_node_with_an_operator_it_cannot_read_would_have_done() -> None:
    from openartifact.engine import dry_run

    said = dry_run.would_have(
        {"kind": "artifact", "name": "N", "config": {"operator": "Delete", "object": "Body"}},
        RunView(),
    )
    assert said == "run the artifact operation 'Delete Body'"
