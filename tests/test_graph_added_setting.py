"""A setting added to a kind that already has nodes, and the mark "changed since publication" (ADR-153).

A published version stores the effective config of its nodes (what they hold plus the default of every setting), and the mark compares the
draft with it. A setting that a kind gains later is therefore in the draft and not in the published version, so every draft that holds a node of
the kind would show as changed until it is published again, although nothing that runs is different. A setting marked ``omit_unset`` is left
out of the effective config while the node holds no value for it: the mark stays what it was, and the code that reads the setting takes
its default itself (``NodeType.value_of``).
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.graph.manifest import NodeManifest, SettingSpec
from openartifact.graph.node_types import NODE_TYPES, Setting, build
from openartifact.models import NodeKind
from tests.helpers import graph_url
from tests.test_execution_nodes import _definition
from tests.test_graph_versions import _publish, _read


def _gain(monkeypatch: pytest.MonkeyPatch, **spec: Any) -> None:
    """The kind ``code`` as an update of the application would have it: one more setting (not stored by any node yet)."""
    clone = copy.copy(NODE_TYPES[NodeKind.CODE])
    extra = Setting.of(
        {"key": "added", "label": "Added", "type": "text", "stored_in": "config", **spec}
    )
    clone.settings = (*clone.settings, extra)
    monkeypatch.setitem(NODE_TYPES, NodeKind.CODE, clone)


def test_a_setting_that_a_kind_gains_marks_every_draft_of_the_kind_as_changed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    action = _definition(client, "code", code="echo one")
    _publish(client, action)
    assert _read(client, action)["draft_changed"] is False
    _gain(monkeypatch)
    assert _read(client, action)["draft_changed"] is True, (
        "the draft has the new key (null), the published version has not"
    )


def test_a_setting_that_is_left_out_while_unset_does_not_mark_the_draft(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    action = _definition(client, "code", code="echo one")
    _publish(client, action)
    _gain(monkeypatch, omit_unset=True)
    seen = _read(client, action)
    assert seen["draft_changed"] is False
    node = next(n for n in client.get(graph_url(action)).json()["nodes"] if n["kind"] == "code")
    assert "added" not in node["config"], "the effective config leaves it out"
    assert node["config"]["code"] == "echo one"


def test_such_a_setting_is_a_change_once_it_holds_a_value_and_none_again_when_it_is_cleared(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    action = _definition(client, "code", code="echo one")
    _publish(client, action)
    _gain(monkeypatch, omit_unset=True)
    url = f"{graph_url(action)}/nodes/{action['node']['id']}"
    done = client.patch(url, json={"config": {"added": "x"}})
    assert done.status_code == 200, done.text
    assert _read(client, action)["draft_changed"] is True
    node = next(n for n in client.get(graph_url(action)).json()["nodes"] if n["kind"] == "code")
    assert node["config"]["added"] == "x"
    done = client.patch(url, json={"config": {"added": None}})
    assert done.status_code == 200, done.text
    assert _read(client, action)["draft_changed"] is False, "null resets the key: it is not stored"


def test_a_setting_with_a_default_that_is_left_out_is_still_offered_with_its_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _gain(monkeypatch, omit_unset=True, default="fallback")
    kind = NODE_TYPES[NodeKind.CODE]
    assert "added" not in kind.effective_config({"code": "x"})
    assert kind.effective_config({"added": "mine"})["added"] == "mine"
    assert kind.value_of({"code": "x"}, "added") == "fallback"
    assert kind.value_of({"added": "mine"}, "added") == "mine"
    assert {s["key"]: s["default"] for s in kind.describe()["settings"]}["added"] == "fallback"
    assert "omit_unset" not in next(s for s in kind.describe()["settings"] if s["key"] == "added")


def test_the_settings_of_the_shipped_kinds_are_filled_in_as_before() -> None:
    kind = NODE_TYPES[NodeKind.CODE]
    assert set(kind.effective_config({})) == {s.key for s in kind.config_settings}


def test_only_a_setting_of_the_config_can_be_left_out() -> None:
    with pytest.raises(ValueError, match=r"omit_unset belongs to a setting stored in config"):
        SettingSpec(key="a", label="A", type="text", omit_unset=True)
    spec = NodeManifest.model_validate(
        {
            "schema": 1,
            "kind": "probe",
            "label": "Probe",
            "settings": [
                {
                    "key": "a",
                    "label": "A",
                    "type": "text",
                    "stored_in": "config",
                    "omit_unset": True,
                }
            ],
        }
    )
    (only,) = build(spec, {}, []).settings
    assert only.omit_unset is True
